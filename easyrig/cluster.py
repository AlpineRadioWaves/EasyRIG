"""DX cluster: one telnet connection for everybody, the latest spots stay in memory."""

import asyncio
import collections
import datetime
import logging
import random
import re
import time

from .bands import band_of
from .countries import country
from .reach import way
from .tasks import end
from .weather import place

log = logging.getLogger("easyrig.cluster")
KEEP = 1000
RETRY = (10, 30, 60, 300)  # seconds; nodes throw out whoever comes back too often
PAUSE = 5  # seconds between two own spots
TWICE = 2  # so often in a row the node has ended it soon after the login: somebody else is there with this callsign
TAKEN = re.compile(r"already (connected|logged)|bumped|another (instance|connection|session)|duplicate (login|connection)", re.I)  # or it says so
QUIET = 900  # seconds without a word: the connection is dead
CALL = r"[A-Z0-9/]{3,15}"
LIVE = re.compile(r"DX de\s+(%s)(?:-\d+)?(?:-#)?:?\s+(\d+(?:\.\d+)?)\s+(%s)\s+(.*?)\s*(\d{4})Z" % (CALL, CALL), re.I)
OLD = re.compile(r"^\s*(\d+(?:\.\d+)?)\s+(%s)\s+(\d{1,2}-[A-Z][a-z]{2}-\d{4})\s+(\d{4})Z\s*(.*?)\s*<(%s)(?:-\d+)?(?:-#)?>" % (CALL, CALL), re.I)
FT8 = (1840, 3573, 5357, 7074, 10136, 14074, 18100, 21074, 24915, 28074, 50313, 50323, 70154, 144174)
FT4 = (3575, 7047.5, 10140, 14080, 18104, 21140, 24919, 28180, 50318, 144170)
# Below these (kHz) morse is usual, then digital modes, then voice.
PLAN = {"160 m": (1838, 1843), "80 m": (3570, 3600), "60 m": (5354, 5354), "40 m": (7040, 7060), "30 m": (10130, 10151), "20 m": (14070, 14101), "17 m": (18095, 18111),
        "15 m": (21070, 21151), "12 m": (24915, 24931), "10 m": (28070, 28190), "6 m": (50100, 50100), "2 m": (144100, 144110)}
DIGITAL = re.compile(r"\b(FT8|FT4|FT2|RTTY|PSK\d*|JT65|JT9|JS8|MSK144|Q65|WSPR|FST4W?|OLIVIA|SSTV|VARAC|MFSK\d*|DIGI)\b", re.I)


def mode_of(khz, text):
    """CW, PHONE or a digital mode by name; spots do not say it, so the comment and the band plan have to do."""
    found = DIGITAL.search(text)
    if found:
        return found.group(1).upper()
    if re.search(r"\b(SSB|USB|LSB|FM|AM|PHONE|VOICE)\b", text, re.I):
        return "PHONE"
    if re.search(r"\bCW\b|\bWPM\b", text, re.I):
        return "CW"
    for name, places in (("FT8", FT8), ("FT4", FT4)):
        if any(0 <= khz - p <= 3 for p in places):
            return name
    cw, digital = PLAN.get(band_of(khz * 1000), (0, 0))
    return "CW" if khz < cw else "DIGI" if khz < digital else "PHONE"


# Where the call areas of large countries are, about: a station there may also live elsewhere.
AREAS = {
    "United States": {1: (43.5, -71.5), 2: (42.5, -75), 3: (40.3, -77), 4: (34.5, -82.5), 5: (32.5, -96), 6: (37, -120), 7: (43.5, -114), 8: (40.8, -82.8), 9: (41, -88.5), 0: (42, -97)},
    "Canada": {1: (45, -63), 2: (47.5, -72), 3: (45.5, -79), 4: (51, -98), 5: (52, -106), 6: (53, -114), 7: (51, -121), 9: (46.5, -66.5)},
    "Australia": {1: (-35.3, 149.1), 2: (-32.5, 147), 3: (-37, 145), 4: (-23, 146), 5: (-32, 136), 6: (-27, 121), 7: (-42, 146.5), 8: (-20, 133)},
    "Japan": {1: (36, 139.6), 2: (35, 137.3), 3: (34.8, 135.5), 4: (34.7, 133), 5: (33.7, 133.5), 6: (32.5, 130.8), 7: (39.3, 140.7), 8: (43.3, 142.8), 9: (36.5, 136.7), 0: (37, 138.3)}}
WIDE = ("United States", "Canada", "Australia", "Brazil", "China", "European Russia", "Asiatic Russia", "Argentina", "India", "Greenland", "Antarctica", "Kazakhstan", "Alaska")
SQUARE = re.compile(r"(<[^<>]*>\s*)?(?<![A-Z0-9/-])([A-R]{2}\d{2}(?:[A-X]{2})?)(?![A-Z0-9/-])", re.I)


def locate(call, there, text):
    """(latitude, longitude, how) as far as it is known: "grid" from the remark, "area" from the call, or nothing."""
    if there.get("lat") is None:
        return None
    found = sorted(((bool(m[1]), m[2]) for m in SQUARE.finditer(text) if not re.fullmatch(r"[A-R]{2}73", m[2], re.I)), key=lambda f: not f[0])  # JO20<ES>IO83: the second is that of the station
    for _, square in found:
        spot = place(square)
        if spot and way(spot, (there["lat"], there["lon"]))[0] < (4000 if there["name"] in WIDE else 900):
            return (*spot, "grid")
    digit = re.search(r"\d", re.sub(r"^\d", "", call.split("/")[0]))
    # W1ABC/4 is in the fourth area.
    moved = re.search(r"/(\d)(/|$)", call)
    area = AREAS.get(there["name"], {}).get(int(moved[1] if moved else digit[0]) if moved or digit else None)
    return (*area, "area") if area else None


def make_spot(de, khz, call, text, when):
    khz, de, call = float(khz), de.upper(), call.upper()
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())[:120]
    here, there = country(de) or {}, country(call) or {}
    return {"de": de, "khz": khz, "call": call, "text": text, "time": int(when), "band": band_of(khz * 1000), "mode": mode_of(khz, text),
            "country": there.get("name", ""), "code": there.get("code", ""), "flag": there.get("flag", ""), "to": there.get("cont", ""), "by": here.get("cont", ""),
            "lat": there.get("lat"), "lon": there.get("lon"), "at": locate(call, there, text)}


def parse(line, now=None):
    """A spot from a line of the node, live or from its list of older ones; None for everything else."""
    now = now or time.time()
    found = LIVE.search(line)
    if found:
        de, khz, call, text, clock = found.groups()
        day = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    else:
        found = OLD.search(line)
        if not found:
            return None
        khz, call, date, clock, text, de = found.groups()
        try:
            day = datetime.datetime.strptime(date.title(), "%d-%b-%Y").replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            return None
    if int(clock[:2]) > 23 or int(clock[2:]) > 59 or not re.search(r"\d", call):
        return None
    when = day.replace(hour=int(clock[:2]), minute=int(clock[2:]), second=0, microsecond=0).timestamp()
    if when > now + 3600:
        when -= 86400  # just after midnight
    return make_spot(de, khz, call, text, when)


def check_settings(raw, old):
    host, call = str(raw.get("host") or "").strip().lower(), str(raw.get("call") or "").strip().upper()
    if not re.fullmatch(r"[a-z0-9.-]{1,200}", host):
        raise ValueError("dx_host")
    if call and not re.fullmatch(r"[A-Z0-9/]{3,12}(-\d{1,2})?", call):
        raise ValueError("call")
    port = int(raw.get("port") or 0)
    if not 0 < port < 65536:
        raise ValueError("dx_host")
    same = (host, call) == (old["host"], old["call"])
    password = str(raw.get("password") or "")
    if re.search(r"[\r\n]", password):
        raise ValueError("invalid")
    age = int(raw.get("age") or old.get("age") or 15)
    if not 1 <= age <= 1440:
        raise ValueError("invalid")
    return {"age": age, "enabled": bool(raw.get("enabled")), "host": host, "port": port, "call": call, "password": password[:100] or (old["password"] if same else "")}


class SpotError(Exception):
    """The word is translated by the page."""


def check_spot(khz, call, text):
    """What goes to the node is one line, so nothing in it may begin another one."""
    try:
        khz = float(str(khz).replace(",", "."))
    except ValueError:
        raise SpotError("dx_khz")
    call, text = str(call or "").strip().upper(), " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    if not 100 <= khz <= 250_000_000:
        raise SpotError("dx_khz")
    if not re.fullmatch(CALL, call) or not re.search(r"\d", call) or not re.search(r"[A-Z]", call):
        raise SpotError("call")
    return round(khz, 1), call, text.encode("latin-1", "replace").decode("latin-1")[:30]


class Cluster:
    def __init__(self, config, sim, changed):
        self.config, self.sim, self.changed = config, sim, changed
        self.spots, self.fresh, self._number = collections.deque(maxlen=KEEP), [], 0
        self._task, self._seen = None, collections.deque(maxlen=300)
        self.state = {}
        self._taken = False  # the node has said that this callsign is there already
        self._as, self._send, self._last = "", None, -PAUSE  # logged in with this callsign
        self._reset()

    def _reset(self, status="connecting", error=""):
        c = self.config["cluster"]
        invented = self.sim and not c["enabled"]
        self.state = {"enabled": c["enabled"] or invented, "status": status if c["enabled"] else "online" if invented else "unset", "error": error,
                      "name": "Simulation" if invented else c["host"], "age": c["age"], "as": self.expected() if self.sim else self._as}
        self.changed.set()

    def expected(self):
        """Who sends the spots: the club, if there is one, or else the station."""
        c = self.config["club"]
        return re.sub(r"-\d+$", "", c["call"] if c["on"] and c["call"] else self.config["station"]["call"])

    def login(self):
        return self.config["cluster"]["call"] or self.expected()

    async def spot(self, khz, call, text):
        """Announce a station. Tells whether the node has passed it on."""
        khz, call, text = check_spot(khz, call, text)
        if self.state["status"] != "online":
            raise SpotError("dx_offline")
        me = self.expected()
        if not me:
            raise SpotError("dx_call")
        if self.sim:  # never leaves this computer, even if a real node is connected
            self.add(make_spot(me, khz, call, text, time.time()))
            return "sim"
        if self._as != me:
            raise SpotError("dx_who")
        if time.monotonic() - self._last < PAUSE:
            raise SpotError("dx_wait")
        if not self._send:
            raise SpotError("dx_offline")
        self._last, before = time.monotonic(), self._number
        self._send(("DX %.1f %s %s" % (khz, call, text)).strip())
        for _ in range(50):
            await asyncio.sleep(0.1)
            if any(s["id"] > before and s["call"] == call and s["de"] == me for s in list(self.spots)[-50:]):
                return "seen"
        return "sent"

    def start(self):
        self._reset()
        if self.config["cluster"]["enabled"]:
            self._task = asyncio.ensure_future(self._run())
        elif self.sim:
            self._task = asyncio.ensure_future(self._invent())

    async def stop(self):
        task, self._task = self._task, None
        await end(task)

    async def restart(self):
        await self.stop()
        self.spots.clear()
        self._seen.clear()
        self.start()

    def add(self, spot):
        key = (spot["de"], spot["call"], spot["khz"], spot["time"])
        if key in self._seen:
            return
        self._seen.append(key)
        self._number += 1
        spot["id"] = self._number
        self.spots.append(spot)
        self.fresh.append(spot)
        self.changed.set()

    def latest(self):
        return sorted(self.spots, key=lambda s: (s["time"], s["id"]), reverse=True)

    # -- the node ---------------------------------------------------------

    async def _run(self):
        tries = thrown = 0  # thrown: how often the node has ended it soon after the login
        while True:
            self._taken, closed = False, False
            begun, writer = time.monotonic(), None
            try:
                c = self.config["cluster"]
                call = self.login()
                if not call:
                    self._reset("offline", "dx_call")
                    return
                reader, writer = await asyncio.wait_for(asyncio.open_connection(c["host"], c["port"]), 20)
                await self._talk(reader, writer, call, c["password"])
            except asyncio.CancelledError:
                raise
            except Exception as err:  # whatever the other side does, the station keeps running
                log.warning("cluster: %s", err or type(err).__name__)
                closed = bool(self._as) and isinstance(err, ConnectionError) and str(err) != "silence"
            finally:
                self._as, self._send = "", None
                if writer:
                    writer.close()
            lasted = time.monotonic() - begun > 600
            thrown = 0 if lasted else thrown + closed
            self._reset("offline", "dx_twice" if thrown >= TWICE or closed and self._taken else "dx_offline")
            tries = 0 if lasted else tries + 1
            await asyncio.sleep(RETRY[min(tries, len(RETRY)) - 1] if tries else RETRY[0])

    async def _talk(self, reader, writer, call, password):
        rest, logged_in, asked, begun = "", False, False, time.monotonic()

        def send(text):
            writer.write(text.encode("latin-1", "replace") + b"\r\n")

        while True:
            try:
                raw = await asyncio.wait_for(reader.read(4096), QUIET if logged_in and asked else 6)
            except asyncio.TimeoutError:
                if logged_in and asked:
                    raise ConnectionError("silence")
                if time.monotonic() - begun > 60:
                    raise ConnectionError("no login")
                raw = None  # some nodes wait without a question
            if raw == b"":
                raise ConnectionError("closed by the node")
            if raw:
                raw = re.sub(rb"\xff[\xfb-\xfe].|\xff[\xf0-\xfa]", b"", raw)  # telnet options
                rest += raw.decode("utf-8", "replace").replace("\r", "\n").replace("\x07", "")
                *lines, rest = rest.split("\n")
                for line in lines:
                    spot = parse(line)
                    if spot:
                        self.add(spot)
                        if self.state["status"] != "online":
                            self._reset("online")
                    elif logged_in and TAKEN.search(line):
                        self._taken = True
                rest = rest[-500:]
            if not logged_in and (raw is None or re.search(r"(login|call(sign)?|enter your call.*)\s*[:>]?\s*$", rest, re.I)):
                send(call)
                logged_in, rest = True, ""
                self._as, self._send = re.sub(r"-\d+$", "", call.upper()), send
            elif logged_in and password and re.search(r"password\s*:?\s*$", rest, re.I):
                send(password)
                password, rest = "", ""
            elif logged_in and not asked and (raw is None or re.search(r">\s*$", rest) or self.state["status"] == "online"):
                asked = True
                self._reset("online")
                send("show/dx 100")

    # -- simulation -------------------------------------------------------

    async def _invent(self):
        """Spots that nobody has sent; the calls belong to nobody as far as possible."""
        rnd = random.Random()
        prefixes = "OE DL F EA I G PA SM LA OH SP OK UR S5 9A YU LZ SV W K VE JA HL VK ZL PY LU CE ZS 5Z CN VU HS EP A6 4X TA CU EA8 KH6 KL7 C9 3B8".split()
        places = [("CW", 1000, 38000, ""), ("PHONE", 125000, 330000, ""), ("FT8", 74000, 74000, "FT8 -%d dB"), ("FT4", 80000, 80000, "FT4 -%d dB")]
        bands = {"80 m": 3500, "40 m": 7000, "20 m": 14000, "15 m": 21000, "10 m": 28000}
        remarks = ["", "", "CQ", "tnx qso 73", "59 in EU", "loud", "up 2", "CQ NA", "good signal", "JO20<TR>JN87", "SOTA OE/NO-001", "SOTA DM/BW-042", "SOTA W7A/MN-001"]

        def one(age=0):
            name, start = rnd.choice(list(bands.items()))
            kind, low, high, text = rnd.choice(places)
            hz = start * 1000 + rnd.randrange(low, high + 1, 100)
            if start < 14000 and kind == "PHONE":
                hz = start * 1000 + rnd.randrange(80000, 195000, 500)
            call, de = (rnd.choice(prefixes) + str(rnd.randrange(10)) + "Q" + "".join(rnd.choice("ABCDEFGHKLMNPRSTUVWXYZ") for _ in range(2)) for _ in range(2))
            comment = text % rnd.randrange(1, 24) if text else ("CW " if kind == "CW" else "") + rnd.choice(remarks)
            self.add(make_spot(de, hz / 1000, call, comment, time.time() - age))

        for age in range(80, 0, -1):
            one(age * 20)
        while True:
            await asyncio.sleep(rnd.uniform(1, 5))
            one()
