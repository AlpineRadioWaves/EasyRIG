"""Space weather for the page FUNKWETTER, straight from the NOAA Space Weather Prediction Center.

Nothing is fetched in the background: only when somebody opens the page and what is known is old.
Every source stands alone; if one is missing, only its values are missing.
"""

import asyncio
import json
import logging
import math
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import aiohttp

from . import __version__

log = logging.getLogger("easyrig.weather")
BASE = "https://services.swpc.noaa.gov"
KEEP = 6 * 3600  # seconds, after that a value that cannot be renewed is no longer shown
AGAIN = 60  # seconds after a failure
MOST = 6_000_000  # bytes
# name: (path, seconds until it is asked again)
SOURCES = {
    "sun": ("/text/daily-solar-indices.txt", 1800), "earth": ("/text/daily-geomagnetic-indices.txt", 1800), "outlook": ("/text/27-day-outlook.txt", 7200),
    "wind": ("/products/summary/solar-wind-speed.json", 600), "field": ("/products/summary/solar-wind-mag-field.json", 600),
    "xray": ("/json/goes/primary/xray-flares-latest.json", 600), "protons": ("/json/goes/primary/integral-protons-plot-6-hour.json", 1200),
    "electrons": ("/json/goes/primary/integral-electrons-6-hour.json", 1200), "euv": ("/json/goes/primary/euvs-6-hour.json", 1800),
    "power": ("/text/aurora-nowcast-hemi-power.txt", 1200), "oval": ("/json/ovation_aurora_latest.json", 1800),
}
BANDS = (("80m-40m", (3.65, 7.1)), ("30m-20m", (10.12, 14.2)), ("17m-15m", (18.1, 21.2)), ("12m-10m", (24.93, 28.5)))
SUN = "https://sdo.gsfc.nasa.gov/assets/img/latest/"
# the pictures of the Solar Dynamics Observatory: name at NASA, and if there is a film of the last 48 hours
WAVES = {"193": ("0193", True), "304": ("0304", True), "171": ("0171", True), "094": ("0094", True), "hmi": ("HMIIC", False)}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


# -- what NOAA sends ----------------------------------------------------------

def parse_sun(text):
    """Per day: solar flux and sunspot number."""
    rows = re.findall(r"^\s*(\d{4})[ \t]+(\d\d)[ \t]+(\d\d)\s+(-?\d+)\s+(-?\d+)", text, re.M)
    days = {"-".join(r[:3]): {"flux": int(r[3]) if int(r[3]) > 0 else None, "ssn": int(r[4]) if int(r[4]) >= 0 else None} for r in rows}
    if not days:
        raise ValueError("no days")
    return days


def parse_earth(text):
    """Per day: planetary A index and the Kp values so far. Missing ones are -1, sometimes without a space in between."""
    days = {}
    for y, m, d, a, values in re.findall(r"^\s*(\d{4})[ \t]+(\d\d)[ \t]+(\d\d)\s.*?(-?\d+)((?:\s*-?\d\.\d\d){8})\s*$", text, re.M):
        days["%s-%s-%s" % (y, m, d)] = {"a": int(a), "kp": [v for v in map(float, re.findall(r"-?\d\.\d\d", values)) if v >= 0]}
    if not days:
        raise ValueError("no days")
    return days


def parse_outlook(text):
    rows = re.findall(r"^\s*(\d{4})[ \t]+([A-Z][a-z]{2})[ \t]+(\d\d)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", text, re.M)
    if not rows:
        raise ValueError("no days")
    return {"%s-%02d-%s" % (y, MONTHS.index(m) + 1, d): {"flux": int(f), "kp": int(k)} for y, m, d, f, _, k in rows}


def last_flux(text, energy):
    return [r["flux"] for r in json.loads(text) if r["energy"] == energy and r["flux"] is not None and r["flux"] >= 0][-1]


def parse_euv(text):
    """The end of a long list, so it may begin in the middle of an entry. In microwatts per square metre."""
    for part in reversed(re.findall(r'\{(?:[^{}]|\{[^{}]*\})*\}', text)):
        row = json.loads(part)
        if str(row.get("line")) == "304" and (row.get("value") or 0) > 0:
            return row["value"] * 1e6
    raise ValueError("no 304")


def parse_oval(text):
    """How far the aurora reaches towards the equator: north and south, with a chance of 10 % or more."""
    north, south = [], []
    for _, lat, chance in json.loads(text)["coordinates"]:
        if chance >= 10 and abs(lat) >= 30:
            (north if lat > 0 else south).append(abs(lat))
    return {"north": min(north, default=None), "south": min(south, default=None)}


PARSERS = {
    "sun": parse_sun, "earth": parse_earth, "outlook": parse_outlook, "euv": parse_euv, "oval": parse_oval,
    "wind": lambda t: float(json.loads(t)[-1]["proton_speed"]), "field": lambda t: float(json.loads(t)[-1]["bz_gsm"]),
    "xray": lambda t: re.fullmatch(r"[ABCMX]\d+(\.\d+)?", json.loads(t)[-1]["current_class"]).group(0),
    "protons": lambda t: last_flux(t, ">=10 MeV"), "electrons": lambda t: last_flux(t, ">=2 MeV"),
    "power": lambda t: dict(zip(("north", "south"), map(int, re.findall(r"^\d{4}-\S+\s+\S+\s+(\d+)\s+(\d+)\s*$", t, re.M)[-1]))),
}


def place(locator):
    """Middle of a Maidenhead square as (latitude, longitude)."""
    if not re.fullmatch(r"[A-Ra-r]{2}\d\d([A-Xa-x]{2}(\d\d)?)?", locator or ""):
        return None
    s = locator.upper()
    lon, lat, size = (ord(s[0]) - 65) * 20 - 180 + int(s[2]) * 2, (ord(s[1]) - 65) * 10 - 90 + int(s[3]), 1
    if len(s) > 4:
        size = 1 / 24
        lon, lat = lon + (ord(s[4]) - 65) * 2 * size, lat + (ord(s[5]) - 65) * size
    return lat + size / 2, lon + size


def ionosphere(text, where):
    """foF2 and MUF for 3000 km in MHz at the grid point next to the station.

    foF2 follows from the density of the F2 layer, the factor for 3000 km from its height (Shimazaki).
    """
    lat, lon = where
    best = min(json.loads(text)["features"], key=lambda f: (f["geometry"]["coordinates"][1] - lat) ** 2 + (
        ((f["geometry"]["coordinates"][0] - lon + 180) % 360 - 180) * math.cos(math.radians(lat))) ** 2)["properties"]
    critical = 8.98e-6 * math.sqrt(best["NmF2"])
    return {"fof2": critical, "muf": critical * 1490 / (best["hmF2"] + 176)}


# -- what it means --------------------------------------------------------------

def zenith_noon(lat, now):
    """Angle of the sun from straight above at local noon, in degrees."""
    declination = -23.44 * math.cos(math.radians(360 / 365.25 * (now.timetuple().tm_yday + 10)))
    return min(90.0, abs(lat - declination))


def absorption(mhz, zenith, spots):
    """What the D layer takes from one long hop by day, in dB, after ITU-R P.533."""
    sun = max(0.0, math.cos(math.radians(0.881 * zenith))) ** 1.3
    return 5 * 677.2 * sun * (1 + 0.0067 * max(0, spots)) / ((mhz + 1.2) ** 1.98 + 10.2)


def flare(xray):
    """Points off by day, for the bands below 10 MHz and those above."""
    if not xray or xray[0] not in "MX":
        return 0, 0
    return (2, 2) if xray[0] == "X" else (2, 1) if float(xray[1:]) >= 5 else (1, 0)


def points(mhz, muf, kp, loss=0.0, flares=(0, 0)):
    """0 to 2 for one band: well below the MUF 2, just below 1; less for absorption, flares and storms."""
    p = 2 if mhz <= 0.85 * muf else 1 if mhz <= muf else 0
    p -= 2 if loss > 60 else 1 if loss > 25 else 0
    p -= flares[0 if mhz < 10 else 1]
    p -= 2 if kp >= 6.67 else 1 if kp >= 4.67 else 0
    return max(0, p)


def rate(day, night, kp, zenith, spots, xray):
    """[band, day, night] with good, fair, poor or None if the MUF is not known."""
    word = lambda total: "good" if total >= 3 else "fair" if total >= 1 else "poor"
    return [[name, day and word(sum(points(f, day, kp, absorption(f, zenith, spots), flare(xray)) for f in pair)),
             night and word(sum(points(f, night, kp) for f in pair))] for name, pair in BANDS]


def storm(kp):
    """quiet, unsettled, active or G1 to G5, as NOAA does it from the Kp index."""
    n = int(kp + 0.34)  # 4.67 is 5-, that is already 5
    return "quiet" if n < 3 else "unsettled" if n < 4 else "active" if n < 5 else "G%d" % min(5, n - 4)


def noise(kp):
    """A rough estimate, not a measurement."""
    return ("S0-S1", "S0-S1", "S1-S2", "S2-S3", "S3-S4", "S4-S6", "S6-S9", "> S9", "> S9", "> S9")[min(9, int(kp + 0.34))]


class Sun:
    """The latest pictures of the sun. Asked for only when somebody looks at them, and passed on from here:
    this way no browser has to talk to another server."""

    def __init__(self):
        self._folder = None  # goes away with the program
        self._made, self._tried, self._locks = {}, {}, {}  # name of the file: monotonic time

    @staticmethod
    def source(wave, film):
        name, films = WAVES[wave]
        if film and not films:
            raise KeyError(wave)
        return ("mpeg/latest_1024_%s.mp4" if film else "latest_512_%s.jpg") % name

    async def file(self, wave, film=False):
        """Where the picture or film lies, or None. An older one is better than none, but not for ever."""
        path = self.source(wave, film)
        name = path.rsplit("/", 1)[-1]
        self._folder = self._folder or tempfile.TemporaryDirectory(prefix="easyrig-sun-")
        target = Path(self._folder.name) / name
        async with self._locks.setdefault(name, asyncio.Lock()):
            now = time.monotonic()
            if not (name in self._made and now - self._made[name] < (3600 if film else 600)) and not (name in self._tried and now - self._tried[name] < AGAIN):
                try:
                    await self._load(SUN + path, target, film)
                    self._made[name] = time.monotonic()
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
                    log.warning("sun: %s", str(err)[:200] or type(err).__name__)
                    self._tried[name] = time.monotonic()
            return target if name in self._made and time.monotonic() - self._made[name] < KEEP else None

    @staticmethod
    async def _load(url, target, film):
        part = target.with_suffix(".part")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180 if film else 25), trust_env=True, headers={"User-Agent": "EasyRIG/" + __version__}) as http, http.get(url) as answer:
                if answer.status != 200:
                    raise ValueError("status %d" % answer.status)
                size = 0
                with open(part, "wb") as out:
                    async for piece in answer.content.iter_chunked(65536):
                        size += len(piece)
                        if size > (80_000_000 if film else MOST):
                            raise ValueError("too long")
                        out.write(piece)
                with open(part, "rb") as made:
                    head = made.read(12)
                if not (head[4:8] == b"ftyp" if film else head[:3] == b"\xff\xd8\xff"):
                    raise ValueError("neither picture nor film")
                changed = answer.headers.get("Last-Modified")
            part.replace(target)
            if changed:  # so the browser hears when NASA made it
                try:
                    at = parsedate_to_datetime(changed).timestamp()
                    os.utime(target, (at, at))
                except (TypeError, ValueError, OverflowError):
                    pass
        finally:
            part.unlink(missing_ok=True)


class Weather:
    def __init__(self, config):
        self.config = config
        self._known, self._tried = {}, {}  # name: (time, value); name: time of the last failure
        self._lock = None

    async def _load(self, http, path, tail=0):
        headers = {"Range": "bytes=-%d" % tail, "Accept-Encoding": "identity"} if tail else {}
        async with http.get(BASE + path, headers=headers) as answer:
            if answer.status not in (200, 206):
                raise ValueError("status %d" % answer.status)
            raw = b""
            async for part in answer.content.iter_chunked(65536):
                raw += part
                if len(raw) > MOST:
                    raise ValueError("too long")
            return raw.decode("utf-8", "replace")

    def _fresh(self, name, seconds):
        now = time.monotonic()
        return (name in self._known and now - self._known[name][0] < seconds) or (name in self._tried and now - self._tried[name] < AGAIN)

    async def _get(self, name, seconds, load):
        if self._fresh(name, seconds):
            return
        try:
            self._known[name] = (time.monotonic(), await load())
            self._tried.pop(name, None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as err:
            log.warning("%s: %s", name, str(err)[:200] or type(err).__name__)
            self._tried[name] = time.monotonic()

    async def _source(self, http, name):
        path = SOURCES[name][0]
        text = await self._load(http, path, 20000 if name == "euv" else 0)
        return await asyncio.get_running_loop().run_in_executor(None, PARSERS[name], text)

    async def _layer(self, http, where, moment):
        """The map of the ionosphere nearest to this moment. There is one every ten minutes, at five past and so on."""
        error = None
        for back in (0, 10, 20, 40, 60):
            at = moment - timedelta(minutes=back)
            at = at.replace(minute=at.minute // 10 * 10 + 5, second=0, microsecond=0)
            try:
                text = await self._load(http, at.strftime("/products/glotec/geojson_2d_urt/glotec_icao_%Y%m%dT%H%M%SZ.geojson"))
                return await asyncio.get_running_loop().run_in_executor(None, ionosphere, text, where)
            except ValueError as err:
                error = err
        raise error

    @staticmethod
    def moments(lon, now):
        """Now, the last local noon and the last local midnight; the maps come with a delay of about 20 minutes."""
        ready = now - timedelta(minutes=35)
        found = {"now": ready}
        for name, hour in (("noon", 12), ("midnight", 0)):
            at = ready.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=hour - lon / 15 + 24)
            while at > ready:
                at -= timedelta(days=1)
            found[name] = at
        return found

    async def report(self, now=None):
        self._lock = self._lock or asyncio.Lock()
        now, where = now or datetime.now(timezone.utc), place(self.config["station"]["locator"])
        async with self._lock:  # two pages at once ask only once
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), trust_env=True, headers={"User-Agent": "EasyRIG/" + __version__}) as http:
                jobs = [self._get(name, seconds, lambda name=name: self._source(http, name)) for name, (_, seconds) in SOURCES.items()]
                layers = {}
                if where:
                    for name, at in self.moments(where[1], now).items():
                        key = layers[name] = (name, where, "" if name == "now" else at.date().isoformat())
                        jobs.append(self._get(key, 1800 if name == "now" else 86400, lambda at=at: self._layer(http, where, at)))
                await asyncio.gather(*jobs)
            old = time.monotonic()
            for key in [k for k, (at, _) in self._known.items() if old - at > (86400 if isinstance(k, tuple) else KEEP) or (isinstance(k, tuple) and k not in layers.values())]:
                del self._known[key]
        return self._sum_up(now, where, {name: self._known.get(key, (0, None))[1] for name, key in layers.items()})

    def _sum_up(self, now, where, layers):
        known = {name: self._known[name][1] for name in SOURCES if name in self._known}
        if not known:
            return None
        sun, earth, outlook = known.get("sun", {}), known.get("earth", {}), known.get("outlook", {})
        today = now.date().isoformat()
        last = lambda days, key: next((days[d][key] for d in sorted(days, reverse=True) if days[d][key] is not None), None)
        full = [d for d in sorted(earth) if d < today and earth[d]["a"] >= 0 and len(earth[d]["kp"]) == 8]
        kps = [v for d in sorted(earth) for v in earth[d]["kp"]]
        kp, spots = kps[-1] if kps else None, last(sun, "ssn") if sun else None
        side = "south" if where and where[0] < 0 else "north"
        layer = lambda name, key: (layers.get(name) or {}).get(key)
        rounded = lambda v, n: None if v is None else round(v, n)
        first = now.date() - timedelta(days=13)
        trend = []
        for n in range(41):
            d = (first + timedelta(days=n)).isoformat()
            entry = {"day": d, "flux": (sun.get(d) or {}).get("flux"), "kp": max((earth.get(d) or {}).get("kp") or [], default=None),
                     "flux_f": (outlook.get(d) or {}).get("flux") if d >= today else None, "kp_f": (outlook.get(d) or {}).get("kp") if d >= today else None}
            trend.append(entry)
        while trend and all(v is None for k, v in trend[-1].items() if k != "day"):
            trend.pop()
        return {
            "at": int(time.time() - min(time.monotonic() - self._known[name][0] for name in known)), "place": bool(where), "today": today,
            "bands": rate(layer("noon", "muf"), layer("midnight", "muf"), kp or 0, zenith_noon(where[0], now) if where else 0, spots or 0, known.get("xray")),
            "ssn": spots, "flux": last(sun, "flux") if sun else None, "a": earth[full[-1]]["a"] if full else None, "kp": kp,
            "storm": storm(kp) if kp is not None else None, "noise": noise(kp) if kp is not None else None,
            "wind": rounded(known.get("wind"), 0), "bz": rounded(known.get("field"), 1), "xray": known.get("xray"), "euv": rounded(known.get("euv"), 0),
            "protons": rounded(known.get("protons"), 2), "electrons": rounded(known.get("electrons"), 0),
            "fof2": rounded(layer("now", "fof2"), 1), "muf": rounded(layer("now", "muf"), 1),
            "power": (known.get("power") or {}).get(side), "oval": (known.get("oval") or {}).get(side), "trend": trend,
        }
