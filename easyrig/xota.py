"""Portable stations for the page xOTA: bunkers, parks, summits, towers and nature areas.

Asked only while somebody has the page open, and at most once a minute for everybody together.
SOTA does not allow programs to use its interface without asking first, so summits come from the
DX cluster, as far as the reference is in the comment there.
"""

import asyncio
import datetime
import json
import logging
import re
import time

import aiohttp

from . import __version__
from .bands import band_of
from .cluster import mode_of
from .countries import by_code, country

log = logging.getLogger("easyrig.xota")
PAUSE = 60  # seconds between two questions
OLDEST = 7200  # seconds
MOST = 4_000_000  # bytes
SOURCES = {
    "bota": "https://api.wwbota.org/spots/?age=2",
    "pota": "https://api.pota.app/spot/activator",
    "tota": "https://wwtota.com/api/cluster_live.php",
    "wwff": "https://spots.wwff.co/static/spots.json",
}
PROGRAMS = ("bota", "pota", "sota", "tota", "wwff")
REFERENCE = {"bota": r"B/[A-Z0-9]{1,4}-\d{4}", "pota": r"[A-Z0-9]{1,4}-\d{4,5}", "sota": r"[A-Z0-9]{1,4}/[A-Z]{2}-\d{3}", "tota": r"[A-Z0-9]{2,5}-\d{3,5}", "wwff": r"[A-Z0-9]{1,4}FF-\d{4}"}
SUMMIT = re.compile(r"(?<![A-Z0-9/])" + REFERENCE["sota"] + r"(?!\d)")
VOICE = {"USB": "SSB", "LSB": "SSB", "PHONE": "SSB", "SSB": "SSB", "AM": "AM", "FM": "FM", "CW": "CW"}
# Parts of a country that lie elsewhere or count on their own.
ELSEWHERE = {"US-HI": "KH6AA", "US-AK": "KL7AA", "US-PR": "KP4AA", "US-VI": "KP2AA", "US-GU": "KH2AA", "US-AS": "KH8AA", "US-MP": "KH0AA", "ES-CN": "EA8AA", "ES-IB": "EA6AA", "ES-CE": "EA9AA", "ES-ML": "EA9AA",
             "PT-20": "CU2AA", "PT-30": "CT3AA"}
PREFIXES = {"KP": "KP4"}


def tidy(text, size=120):
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())[:size]


def region(program, ref, call, place=""):
    """The country of the reference; the callsign is only asked if that does not tell."""
    found = None
    if program == "pota":
        found = country(ELSEWHERE[place]) if place in ELSEWHERE else by_code(ref.split("-")[0])
    else:
        prefix = {"bota": lambda: ref[2:].split("-")[0], "sota": lambda: ref.split("/")[0], "wwff": lambda: ref.split("-")[0][:-2], "tota": lambda: ref.split("-")[0][:-1]}[program]()
        prefix = PREFIXES.get(prefix, prefix)
        found = country(prefix + ("AA" if prefix[-1:].isdigit() else "1AA")) if prefix else None
    return found or country(call) or {}


def make(program, call, khz, mode, refs, when, text="", name="", place="", by=""):
    """One entry for the page, or None if it is no usable spot."""
    call, khz, mode, text = str(call or "").strip().upper(), float(khz or 0), str(mode or "").strip().upper(), tidy(text)
    refs = [r for r in dict.fromkeys(str(r or "").strip().upper() for r in refs) if re.fullmatch(REFERENCE[program], r)][:10]
    if not refs or not re.fullmatch(r"[A-Z0-9/]{3,20}", call) or not re.search(r"\d", call) or not 100 < khz < 1_400_000:
        return None
    mode = VOICE.get(mode) or (mode if re.fullmatch(r"[A-Z0-9-]{2,10}", mode) and mode not in ("OTHER", "DATA", "DIGI", "UNKNOWN") else mode if mode in ("DATA", "DIGI") else "")
    if not mode:
        guess = mode_of(khz, text)
        mode = VOICE.get(guess, guess)
    where = region(program, refs[0], call, place)
    return {"program": program, "call": call, "khz": round(khz, 3), "band": band_of(khz * 1000), "mode": mode, "refs": refs, "name": tidy(name, 80), "text": text, "time": int(when), "by": tidy(by, 20),
            "country": where.get("name", ""), "code": where.get("code", ""), "flag": where.get("flag", ""), "cont": where.get("cont", ""), "over": bool(re.search(r"\bQRT\b", text, re.I))}


def stamp(text):
    return datetime.datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()


def read_pota(data, now):
    for s in data:
        yield lambda s=s: make("pota", s["activator"], s["frequency"], s["mode"], [s["reference"]], stamp(s["spotTime"]), s.get("comments"), s.get("name"), s.get("locationDesc") or "", s.get("spotter"))


def read_wwff(data, now):
    for s in data:
        yield lambda s=s: make("wwff", s["activator"], s["frequency_khz"], s["mode"], [s["reference"]], s["spot_time"], s.get("remarks"), s.get("reference_name"), by=s.get("spotter"))


def read_bota(data, now):
    for s in data:
        def one(s=s):
            if s.get("type") == "Test":
                return None
            spots = s.get("references") or []
            spot = make("bota", s["call"], (s.get("freq") or 0) * 1000, s.get("mode"), [r["reference"] for r in spots], stamp(s["time"]), s.get("comment"), (spots[0].get("name") if spots else ""), by=s.get("spotter"))
            if spot and s.get("type") == "QRT":
                spot["over"] = True
            return spot
        yield one


def read_tota(data, now):
    """Only the time of the day in UTC; the mode is the first word of the comment."""
    today = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    for s in data["spots"]:
        def one(s=s):
            hour, minute = map(int, s["time"].split(":")[:2])
            when = today.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
            first, _, rest = tidy(s.get("comment")).partition(" ")
            known = first.upper() in VOICE or re.fullmatch(r"FT\d|RTTY|PSK\d*|JS8|SSTV|DATA|DIGI", first.upper())
            return make("tota", s["call"], s["freq"], first if known else "", [s["ref"]], when - (86400 if when > now + 3600 else 0), rest if known else s.get("comment"))
        yield one


READERS = {"bota": read_bota, "pota": read_pota, "tota": read_tota, "wwff": read_wwff}


def read(program, raw, now):
    """All usable spots of one answer. A single broken entry does not spoil the others."""
    found = []
    for one in READERS[program](json.loads(raw), now):
        try:
            found.append(one())
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    return [s for s in found if s]


def summits(cluster):
    """SOTA activations among the spots of the DX cluster."""
    for s in cluster:
        refs = SUMMIT.findall(s["text"].upper())
        if refs:
            spot = make("sota", s["call"], s["khz"], s["mode"], refs, s["time"], s["text"], by=s["de"])
            if spot:
                yield spot


def newest(spots, now):
    """The latest spot of each station at each place, without those who have finished."""
    latest = {}
    for s in sorted(spots, key=lambda s: s["time"]):
        latest[s["program"], s["call"], s["refs"][0]] = s
    return sorted((s for s in latest.values() if not s["over"] and now - s["time"] < OLDEST), key=lambda s: -s["time"])


class Xota:
    def __init__(self):
        self._spots, self._down, self._asked, self._lock = {}, set(), None, None

    async def _load(self, http, program):
        try:
            async with http.get(SOURCES[program]) as answer:
                if answer.status != 200:
                    raise ValueError("status %d" % answer.status)
                raw = b""
                async for part in answer.content.iter_chunked(65536):
                    raw += part
                    if len(raw) > MOST:
                        raise ValueError("too long")
            self._spots[program] = read(program, raw.decode("utf-8", "replace"), time.time())
            self._down.discard(program)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError, TypeError) as err:
            log.warning("%s: %s", program, str(err)[:200] or type(err).__name__)
            self._down.add(program)  # the old ones stay until they are too old

    async def report(self, cluster):
        self._lock = self._lock or asyncio.Lock()
        async with self._lock:
            if self._asked is None or time.monotonic() - self._asked >= PAUSE - 1:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), trust_env=True, headers={"User-Agent": "EasyRIG/%s (+https://github.com/AlpineRadioWaves/EasyRIG)" % __version__}) as http:
                    await asyncio.gather(*(self._load(http, program) for program in SOURCES))
                self._asked = time.monotonic()
        now = time.time()
        return {"spots": newest([s for spots in self._spots.values() for s in spots] + list(summits(cluster)), now), "down": sorted(self._down)}
