"""WSPR and FST4W: a beacon with little power, the list of whoever has been heard, and reports to WSPRnet.

There are no QSOs here. In some of the periods the station sends callsign, locator and power, in all others it listens. The programs
of WSJT-X do the difficult part. Every transmission goes through tx.py, so all protections apply here, too. The beacon is off until
somebody switches it on. It ends when he leaves the page, when nobody has touched it for an hour, when the radio is tuned
elsewhere, and when EasyRIG starts anew.
"""

import array
import asyncio
import collections
import logging
import math
import random
import re
import shutil
import tempfile
import time
from pathlib import Path

import aiohttp

from . import __version__, ftx
from .bands import band_of
from .countries import country
from .ftx import RATE, WORK, Mode, Resampler, write_wav
from .js8box import base
from .level import scaled
from .tasks import end, gone

log = logging.getLogger("easyrig.beacon")
KEEP, CHUNK, LOW, HIGH = 500, 640, 1400, 1600  # all stations share these 200 Hz
WATCH = 3600  # seconds after which somebody has to touch something again
AWAY = 8  # seconds the page may be gone, for example while it is loaded anew
PERCENT, WATTS = (10, 20, 25, 33, 50), (1, 2, 5, 10, 20, 50)
POWERS = [d for d in range(61) if d % 10 in (0, 3, 7)]  # dBm, others do not fit into the message
DEPTHS = (["-C", "500", "-o", "4", "-d"], ["-C", "500", "-o", "4"], ["-qB"])  # of wsprd, from thorough to quick

MODES = {
    "WSPR": {"120": Mode("WSPR", 120.0, 8192 / WORK, 162, 0, 1.0, 114.5, 1, "", "120", kinds=4)},
    "FST4W": {"120": Mode("FST4W", 120.0, 8200 / WORK, 160, 2.0, 1.0, 114.5, 1, "-W", "120", kinds=4),
              "300": Mode("FST4W", 300.0, 21504 / WORK, 160, 2.0, 1.0, 291.0, 1, "-W", "300", kinds=4)},
}
# Of the radio in kHz; the signals are 1.4 to 1.6 kHz above.
DIAL = {"160 m": 1836.6, "80 m": 3568.6, "60 m": 5364.7, "40 m": 7038.6, "30 m": 10138.7, "20 m": 14095.6, "17 m": 18104.6, "15 m": 21094.6, "12 m": 24924.6, "10 m": 28124.6,
        "6 m": 50293, "4 m": 70091, "2 m": 144489, "70 cm": 432300, "23 cm": 1296500}
WIDTH = 6  # Hz on the air

CALL, GRID = r"[A-Z0-9/]{3,11}", r"[A-R]{2}\d\d"
MESSAGES = (r"(?P<call>%s) (?P<grid>%s) (?P<dbm>\d+)" % (CALL, GRID), r"(?P<call>%s) (?P<dbm>\d+)" % CALL, r"<(?P<call>%s|\.\.\.)> (?P<grid>%s[A-X]{2})(?: (?P<dbm>\d+))?" % (CALL, GRID))


def available():
    return all(shutil.which(name) for name in ("jt9", "wsprd", "wsprcode", "fst4sim"))


def dial(mode, band):
    return 1836.8 if mode == "FST4W" and band == "160 m" else DIAL.get(band)


def read(text):
    """What a message says: callsign, locator and dBm. None if it is no message of a beacon."""
    found = next(filter(None, (re.fullmatch(p, " ".join(text.split()).upper()) for p in MESSAGES)), None)
    if not found:
        return None
    said = {"call": "", "grid": "", "dbm": None, **{k: v for k, v in found.groupdict().items() if v}}
    if said["call"] and said["call"] != "..." and not (re.search(r"\d", said["call"]) and re.search(r"[A-Z]", said["call"])):
        return None
    return {"call": said["call"].replace("...", ""), "grid": said["grid"][:4] + said["grid"][4:].lower(), "dbm": None if said["dbm"] is None else int(said["dbm"])}


def nearest(watts):
    """The power that fits into the message, in dBm."""
    exact = 10 * math.log10(max(watts, 0.001) * 1000)
    return min(POWERS, key=lambda d: abs(d - exact))


def message(mode, call, grid, dbm, turn=0):
    """What to send. A call like OE4JHW/P does not fit together with the locator, both are sent in turn."""
    if "/" not in call:
        return "%s %s %d" % (call, grid[:4].upper(), dbm)
    if turn % 2 and len(grid) >= 6:
        return "<%s> %s%s" % (call, grid[:6].upper(), " %d" % dbm if mode == "WSPR" else "")
    return "%s %d" % (call, dbm)


async def tones_of(text, mode):
    """None if the message cannot be sent like this."""
    with tempfile.TemporaryDirectory(prefix="easyrig-wspr-") as folder:
        if mode.name == "WSPR":
            got = await ftx._ask("wsprcode", text, cwd=folder)
            told = re.search(r"Decoded message:\s*(.*?)\s{2,}", got + "  ")
            found = [int(v) for v in re.findall(r"\b[0-3]\b", got.partition("hannel symbols:")[2].partition("Decoded")[0])]
            if told and "<" not in text and read(told[1]) != read(text):
                return None
        else:
            got = await ftx._ask("fst4sim", text, "120", "1500", "0.0", "0.1", "1.0", "1", "99", "T", cwd=folder)
            found = [int(c) for line in got.splitlines() if re.fullmatch(r"\s*[0-3]{10}\s*", line) for c in line.strip()]
    return found if len(found) == mode.count else None


def parse_wsprd(line, hertz):
    """One line of wsprd: time, dB, DT, MHz, drift, message."""
    m = re.match(r"\s*\d{4}\s+(-?\d+)\s+(-?\d+\.\d+)\s+(\d+\.\d+)\s+(-?\d+)\s+(\S.*)", line)
    said = m and read(m[5])
    return {"db": int(m[1]), "dt": float(m[2]), "freq": round(float(m[3]) * 1e6), "drift": int(m[4]), **said} if said else None


async def decode(folder, samples, mode, start, hertz, depth=0, call="", grid=""):
    """All beacons in the sound of one period (at WORK samples per second). hertz: where the radio is."""
    folder = Path(folder)
    path = folder / time.strftime("%y%m%d_%H%M.wav", time.gmtime(start))
    write_wav(path, samples + array.array("h", bytes(2 * max(0, int(mode.slot * WORK) - len(samples)))))
    if mode.name == "WSPR":
        command = ["wsprd", *DEPTHS[depth], "-a", str(folder), "-f", "%.6f" % (hertz / 1e6)]
    else:
        command = ["jt9", mode.flag, "-p", mode.period, "-f", "1500", "-F", "100", "-L", str(LOW), "-H", str(HIGH), "-d", str(3 - depth), "-a", str(folder), "-t", str(folder)]
        for option, value in (("-c", call), ("-G", grid[:4])):
            command += [option, value] if value else []
    proc = await asyncio.create_subprocess_exec(*command, str(path), cwd=str(folder), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        text = (await asyncio.wait_for(proc.communicate(), mode.slot * 0.75))[0].decode("ascii", "replace")
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            await gone(proc)
        raise
    finally:
        path.unlink(missing_ok=True)
    found = {}
    for line in text.splitlines():
        if mode.name == "WSPR":
            got = parse_wsprd(line, hertz)
        else:
            row = ftx.parse_line(line, mode)
            said = row and read(row["text"])
            got = {"db": row["db"], "dt": row["dt"], "freq": round(hertz + row["hz"]), "drift": 0, **said} if said else None
        if got and LOW - 20 <= got["freq"] - hertz <= HIGH + 20:
            old = found.get((got["call"], got["dbm"]))
            if not old or got["db"] > old["db"]:
                found[got["call"], got["dbm"]] = got
    return sorted(found.values(), key=lambda g: g["freq"])


class Net:
    """Reports to WSPRnet, one after the other, in the same form as WSJT-X does it. What does not get through waits for the next time."""
    URL = "http://wsprnet.org/post/"  # it offers nothing encrypted for that; nothing secret is sent

    def __init__(self, told):
        self.told, self.waiting, self._task = told, collections.deque(maxlen=300), None  # told(number, word): how it went

    @staticmethod
    def code(mode):
        """The number WSPRnet has given to each kind."""
        return "2" if mode.name == "WSPR" else {120.0: "3", 300.0: "5"}[mode.slot]

    def add(self, mode, start, hertz, rows, call, grid, percent, sent, dbm):
        """Once for each period in which we listened. Without anybody heard WSPRnet only learns that we are there."""
        own = {"version": "EasyRIG " + __version__, "rcall": call, "rgrid": grid, "rqrg": "%.6f" % (hertz / 1e6), "mode": self.code(mode)}
        for r in rows:
            self.waiting.append((time.time(), {"function": "wspr", "date": time.strftime("%y%m%d", time.gmtime(start)), "time": time.strftime("%H%M", time.gmtime(start)), "sig": str(r["db"]), "dt": "%.1f" % r["dt"],
                                               "drift": str(r["drift"]), "tqrg": "%.6f" % (r["freq"] / 1e6), "tcall": r["call"], "tgrid": r["grid"], "dbm": str(r["dbm"] or 0), **own}))
        if not rows:
            self.waiting.append((time.time(), {"function": "wsprstat", "tpct": str(percent), "tqrg": "%.6f" % (sent / 1e6), "dbm": str(dbm), **own}))
        if not self._task or self._task.done():
            self._task = asyncio.ensure_future(self._send())

    async def _send(self):
        count, word = 0, ""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as web:
                while self.waiting:
                    since, form = self.waiting[0]
                    if time.time() - since < 3600:
                        async with web.post(self.URL, data=form) as answer:
                            text = await answer.text(errors="replace")
                        if answer.status != 200:
                            raise aiohttp.ClientError("answer %d" % answer.status)
                        if form["function"] == "wspr":
                            if "spot(s) added" in text:
                                count += 1
                            else:
                                word = "ws_refused"
                                log.warning("WSPRnet: %s", " ".join(text.split())[:120])
                    self.waiting.popleft()
                    await asyncio.sleep(0.2)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            word = "ws_net"
            log.warning("WSPRnet cannot be reached: %s", str(err) or type(err).__name__)
        self.told(count, word)

    async def stop(self):
        await end(self._task)


class Beacon:
    def __init__(self, config, sim, rig, audio, sender, changed, seen, gain, measure):
        self.config, self.sim, self.rig, self.audio, self.sender, self.changed = config, sim, rig, audio, sender, changed
        self.seen, self.gain, self.measure, self.level = seen, gain, measure, None  # seen(user): does he have this page open?
        self.rows, self.net = [], Net(self._told)
        self._tasks, self._sending, self._folder = [], None, None
        self._buffer, self._end = array.array("h"), 0.0
        self._cut, self._touched, self._there, self._last = False, 0.0, 0.0, None
        self._tuned, self._home, self._turn, self._depth, self._mine = (0, 0.0), 0, 0, 0, 0  # _mine: the last period in which we were sending
        self.world = World() if sim else None
        saved = {"mode": "WSPR", "kind": "120", "percent": 20, "watts": 5, "hz": 1500, "auto": True, "report": False, **config["wspr"]}
        self.state = {"possible": sim or available(), "on": False, **self._check(saved), "call": "", "grid": "", "beacon": False, "next": 0, "user": "", "sending": "", "text": "", "power": None, "dbm": None,
                      "slot": 120, "kinds": [], "count": 0, "note": "", "late": None, "told": None}
        self._shape()

    @property
    def mode(self):
        return MODES[self.state["mode"]][self.state["kind"]]

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def _shape(self):
        kinds = list(MODES[self.state["mode"]])
        self._put(slot=self.mode.slot, kinds=kinds if len(kinds) > 1 else [])

    @staticmethod
    def _check(raw):
        mode, kind, percent, watts = str(raw["mode"]), str(raw["kind"]), int(raw["percent"]), int(raw["watts"])
        if mode not in MODES or percent not in PERCENT or watts not in WATTS:
            raise ValueError("invalid")
        return {"mode": mode, "kind": kind if kind in MODES[mode] else "120", "percent": percent, "watts": watts, "hz": max(LOW + 10, min(HIGH - 10, int(raw["hz"]))), "auto": bool(raw["auto"]), "report": bool(raw["report"])}

    def span(self):
        """Lowest frequency and width of what we send, for the limits of the band."""
        return (LOW, HIGH - LOW) if self.state["auto"] else (self.state["hz"] - WIDTH / 2, WIDTH)

    async def stop(self):
        self.cut()
        await end(self._sending)
        await self.receive(False)
        await self.net.stop()

    # -- commands --------------------------------------------------------------

    async def command(self, user, msg, call, grid):
        """Returns an error word or ''."""
        kind, value, s = msg.get("cmd"), msg.get("value"), self.state
        if not s["possible"]:
            return "ws_none"
        self._touched, self._last = time.time(), user
        if not s["beacon"] and not s["sending"]:
            self._put(call=call, grid=grid)
        if kind == "awake":  # somebody has opened the page or moves the mouse there
            return ""
        if kind == "halt":  # everybody may stop
            self.cut()
            await self.sender.release(self)
            return ""
        if kind == "beacon":
            return self._switch(bool(value), user)
        if kind != "set" or not isinstance(value, dict):
            return "invalid"
        if s["sending"]:
            return "transmitting"
        keys = ("mode", "kind", "percent", "watts", "hz", "auto", "report")
        try:
            new = self._check({**{k: s[k] for k in keys}, **{k: v for k, v in value.items() if k in keys}})
        except (ValueError, TypeError):
            return "invalid"
        other = (new["mode"], new["kind"]) != (s["mode"], s["kind"])
        if other:
            self._put(beacon=False, next=0)
        elif new["percent"] != s["percent"] and s["beacon"]:
            self._put(next=min(s["next"], self._coming(new["percent"])))
        self._put(**new)
        self._shape()
        self.config["wspr"] = new
        self.config.save()
        if other and s["on"]:
            self._depth = 0
            await self.receive(False)
            await self.receive(True)
        if not new["report"]:
            self.net.waiting.clear()
        return ""

    def _switch(self, on, user):
        if on:
            word = self._may()
            if word:
                return word
            self._home, self._there = self.rig.state["freq"], time.time()
            self._put(note="", user=user, next=self._start(time.time() + 4))
        else:
            self._put(next=0)
        self._put(beacon=on)
        return ""

    def _start(self, when):
        """The beginning of the first period after this moment."""
        return math.ceil(when / self.mode.slot) * int(self.mode.slot)

    def _coming(self, percent):
        """When to send again, so that it is this share of the time in the long run, but not at the same moment as others who began together with us."""
        rest = 100 / percent - 1
        return self._start(time.time()) + max(1, round(random.uniform(0.5 * rest, 1.5 * rest))) * int(self.mode.slot)

    def _may(self):
        s, limit = self.state, self.config["tx"]["seconds"]
        if not s["call"]:
            return "ft_call"
        if not re.match(GRID, s["grid"].upper()):
            return "ws_grid"
        if limit and self.mode.length >= limit:
            return "ft_long"
        word = self.sender.refusal(data=True)
        return "" if word == "transmitting" else word

    def _allowed(self):
        """Why the beacon ends without anybody having touched a button."""
        if self.seen(self.state["user"]):
            self._there = time.time()
        if time.time() - self._there > AWAY:
            return "ws_alone"
        if time.time() - self._touched > WATCH:
            return "js8_watch"
        if abs(self.rig.state["freq"] - self._home) > 20:
            return "ft_moved"
        return ""

    def cut(self):
        """Somebody or something else ended the transmission. Then nothing goes by itself any more, either."""
        self._cut = True
        self._put(beacon=False, next=0)

    # -- sending -----------------------------------------------------------------

    def _power(self):
        """(what the radio has to be set to or None, watts). The message tells the power, so it has to be true."""
        levels, top = ((self.rig.caps or {}).get("levels") or {}).get("RFPOWER"), self.rig.state.get("watts")
        if not levels or not top:
            return None, self.state["watts"]
        most = levels["max"] * self.config["tx"]["powers"]["digi"] / 100
        value = min(most, max(levels.get("min") or 0, self.state["watts"] / top))
        return value, value * top

    def _spot(self):
        """Where nobody was lately."""
        taken = [r["freq"] - r["dial"] for r in self.rows if time.time() - r["time"] < 900]
        places = range(LOW + 15, HIGH - 14)
        return random.choice([hz for hz in places if all(abs(hz - t) > 10 for t in taken)] or places)

    async def _run(self):
        while True:
            await asyncio.sleep(0.2)
            s, freq = self.state, self.rig.state["freq"]
            if freq != self._tuned[0]:
                self._tuned = (freq, time.time())
            watts = self._power()[1]
            dbm = nearest(watts)
            self._put(power=round(watts, 1), dbm=dbm)
            if not s["sending"]:
                self._put(text=message(s["mode"], s["call"], s["grid"], dbm, self._turn) if s["call"] and s["grid"] else "")
            if not s["beacon"] or self._sending and not self._sending.done():
                continue
            word = self._allowed() or self._may()
            if word:
                self._put(beacon=False, next=0, note=word)
            elif time.time() > s["next"]:
                self._put(next=self._start(time.time()))  # the computer was asleep, or another transmission was in the way
            elif time.time() > s["next"] - (15 if self.mode.slot > 200 else 8):
                self._cut = False
                self._sending = asyncio.ensure_future(self._transmit(s["next"]))

    async def _transmit(self, start):
        s, mode, note, before = self.state, self.mode, "", None
        try:
            setting, watts = self._power()
            text = message(mode.name, s["call"], s["grid"], nearest(watts), self._turn)
            tones = invented_tones(text, mode) if self.sim else await tones_of(text, mode)
            if not tones:
                self.cut()
                note = "ws_text"
                return
            hertz = self._spot() if s["auto"] else s["hz"]
            wave = await asyncio.get_running_loop().run_in_executor(None, ftx.sound, tones, mode, hertz - 1.5 * mode.spacing)
            while not self._cut and time.time() < start - 1.2:
                await asyncio.sleep(0.1)
            note = "" if self._cut else self._allowed() or self._may()
            if self._cut or note or not s["beacon"]:
                return
            if self.sender.state["on"] or self.rig.state["ptt"]:
                return  # somebody talks just now; the next one comes
            now = (self.rig.state["levels"] or {}).get("RFPOWER")
            self.sender.turn_to("wspr")
            if setting is not None and now is not None and abs(now - setting) > 0.005:
                note = await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": setting})
                if note:
                    return
                before = now
            await asyncio.sleep(max(0, start - 0.1 - time.time()))
            if self._cut:
                return
            note = await self.sender.press(self, s["user"], data=True, least=math.ceil(mode.length) + 3)
            if note:
                return
            self._put(sending=text, hz=hertz)
            self._mine = start
            lag = time.time() - start - mode.start
            try:
                if await self._play(wave[int(lag * RATE):] if lag > 0 else array.array("h", bytes(2 * int(-lag * RATE))) + wave):
                    self._turn += 1
            finally:
                await self.sender.release(self)
        except (OSError, RuntimeError, asyncio.TimeoutError) as err:
            log.warning("sending: %s", str(err) or type(err).__name__)
            note = "ws_none"
        finally:
            for _ in range(30):  # the radio needs a moment to go back to receive
                if before is None or not self.rig.state["ptt"]:
                    break
                await asyncio.sleep(0.1)
            if before is not None:  # as it was before
                await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": before})
            if note:
                self._put(beacon=False, next=0)
            self._put(sending="", note=note or s["note"], **({"next": self._coming(s["percent"])} if s["beacon"] else {}))

    async def _play(self, samples):
        """Pass the sound on in time. False if it has been cut off."""
        loop, level = asyncio.get_running_loop(), self.level if self.level and self.level.active() else None
        begun, sent, last = loop.time(), 0, None
        if level:
            level.begin("wspr")
        while sent < len(samples) and not self._cut:
            word = self._allowed()
            if word:
                self._put(note=word)
                self.cut()
                break
            gain = level.value() if level and level.active() else self.gain()
            self.sender.audio(self, scaled(samples[sent:sent + CHUNK], gain if last is None else last, gain))
            last = gain
            sent += CHUNK
            await asyncio.sleep(max(0, begun + sent / RATE - 0.25 - loop.time()))
        if level and level.active():
            level.end()
        if not self._cut:
            await asyncio.sleep(max(0, begun + len(samples) / RATE + 0.1 - loop.time()))
        return not self._cut

    # -- receiving --------------------------------------------------------------

    async def receive(self, on):
        if on == self.state["on"]:
            return
        self._put(on=on)
        if on:
            self._buffer, self._end = array.array("h"), 0.0
            self._folder = self._folder or tempfile.mkdtemp(prefix="easyrig-wspr-")  # here the programs remember callsigns
            self._tasks = [asyncio.ensure_future(t) for t in (self._listen(), self._run(), self._periods())]
            await self.measure()
        else:
            self._put(beacon=False, next=0)
            tasks, self._tasks = self._tasks, []
            await end(*tasks)

    async def _listen(self):
        queue, change = self.audio.listen(), Resampler(3, 4)
        try:
            while True:
                channels, data = await queue.get()
                if self.world:  # invented stations need no decoder
                    if not self.audio.scene:
                        self.audio.scene = self.world.scene
                    continue
                samples = array.array("h", data)
                if channels == 2:
                    samples = samples[self.rig.main_ear()::2]
                if self.sender.state["on"]:  # the radio may play what we send ourselves
                    samples = array.array("h", bytes(2 * len(samples)))
                self._buffer += change.feed(samples)
                self._end = time.time()
                if len(self._buffer) > (self.mode.slot + 30) * WORK:
                    del self._buffer[:10 * WORK]
        finally:
            if self.world and self.audio.scene == self.world.scene:
                self.audio.scene = None
            await self.audio.leave(queue)

    async def _periods(self):
        mode = self.mode
        while True:
            start = int((time.time() - mode.listen) // mode.slot + 1) * int(mode.slot)
            if self.world:
                self.world.plan(start, mode)
            await asyncio.sleep(max(0.01, start + mode.listen - time.time()))
            try:
                await self._period(mode, start)
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as err:
                log.warning("decoder: %s", str(err) or "too slow")
                if isinstance(err, asyncio.TimeoutError):
                    self._depth = min(2, self._depth + 1)

    async def _period(self, mode, start):
        s, (hertz, since) = self.state, self._tuned
        usable = self._mine != start and since < start + 8 and self.rig.state["status"] == "online" and self.rig.state["mode"] in ("PKTUSB", "USB")
        if not usable:
            return  # we were sending, or the radio was elsewhere for a while: nobody knows on which frequency somebody was
        if self.world:
            found = self.world.heard(start, hertz)
        else:
            # The buffer ends at self._end; a little later than that in truth, because sound cards deliver in pieces.
            first = len(self._buffer) - round((self._end - 0.05 - start) * WORK)
            piece = self._buffer[max(0, first):]
            if first < 0:
                piece = array.array("h", bytes(-2 * first)) + piece
            if -first > 60 * WORK or not any(piece[::997]):
                return
            found = await decode(self._folder, piece[:int(mode.slot * WORK)], mode, start, hertz, self._depth, s["call"], s["grid"])
        self._heard(mode, start, hertz, found)

    def _heard(self, mode, start, hertz, found):
        s, band = self.state, band_of(hertz) or ""
        found = [r for r in found if not r["call"] or base(r["call"]) != base(s["call"])]
        for r in found:
            land = country(r["call"]) if r["call"] else None
            self.rows.append({**r, "time": start, "dial": hertz, "band": band, "mode": mode.name, "country": land["name"] if land else "", "code": land["code"] if land else ""})
        self.rows = self.rows[-KEEP:]
        self._put(count=s["count"] + len(found), **({"late": sorted(r["dt"] for r in found)[len(found) // 2]} if len(found) > 1 else {}))  # many stations far off: our own clock is wrong
        if s["report"] and not self.sim and s["call"] and re.match(GRID, s["grid"].upper()) and self._last not in self.sender.testing:
            self.net.add(mode, start, hertz, [r for r in found if r["call"]], s["call"], s["grid"], s["percent"] if s["beacon"] else 0, hertz + s["hz"], s["dbm"] or 0)

    def _told(self, count, word):
        self._put(told={"count": count, "time": round(time.time()), "word": word, "waiting": len(self.net.waiting)})


# -- an invented band for the simulation -------------------------------------------------

def invented_tones(text, mode):
    """Looks like the real thing in the waterfall, but means nothing."""
    rnd = random.Random(text)
    return [rnd.randrange(4) for _ in range(mode.count)]


class World:
    STATIONS = (("DL1QUV", "JO31", 23), ("G4XZQ", "IO91", 37), ("EA5QVT", "IM98", 30), ("OH6QKZ", "KP03", 37), ("LA3QMK", "JO59", 23), ("K9QWT", "EN52", 37), ("W4QZX", "EM73", 33), ("UR6QCV", "KN78", 30), ("I2QLK", "JN45", 20),
                ("VK7QGZ", "QE37", 37), ("ZS2QHU", "KF26", 37), ("JA5QTX", "PM63", 40), ("SM0QYF", "JO89", 23), ("F5QVR", "JN18", 27), ("PY2QSU", "GG66", 37))

    def __init__(self):
        self.rnd, self.rows, self.mode, self._at = random.Random(), {}, MODES["WSPR"]["120"], 0.0

    def plan(self, start, mode):
        if start in self.rows and mode is self.mode:
            return
        self.mode = mode
        picked = self.rnd.sample(self.STATIONS, self.rnd.randint(4, 7))
        places = self.rnd.sample(range(1415, 1586, 12), len(picked))
        self.rows = {start: [{"call": c, "grid": g, "dbm": d, "hz": hz, "db": self.rnd.randint(-29, 2), "dt": round(self.rnd.uniform(-0.3, 0.6), 1), "drift": self.rnd.choice((0, 0, 0, 0, -1, 1))} for (c, g, d), hz in zip(picked, places)]}
        for row in self.rows[start]:
            tones, total = invented_tones(row["call"], mode), 0.0
            row["way"] = []
            for tone in tones:
                f = row["hz"] + (tone - 1.5) * mode.spacing
                row["way"].append((total, f))
                total += f * mode.symbol

    def heard(self, start, hertz):
        return [{"call": r["call"], "grid": r["grid"], "dbm": r["dbm"], "db": r["db"], "dt": r["dt"], "drift": r["drift"], "freq": hertz + r["hz"]} for r in sorted(self.rows.get(start, []), key=lambda r: r["hz"])]

    def scene(self, begin, count):
        """The sound of all of them, as if from the radio."""
        noise = [self.rnd.gauss(0, 260) for _ in range(count)]
        begin = self._at if abs(begin - self._at) < 0.3 else begin  # one piece right behind the other, or such narrow signals become broad
        self._at, mode = begin + count / RATE, self.mode
        for start, rows in list(self.rows.items()):
            first = begin - start - mode.start
            if first + count / RATE <= 0 or first >= mode.length:
                continue
            for row in rows:
                loud = 32000 * 10 ** (max(row["db"], -24) / 20) * 0.12 + 40
                for i in range(count):
                    t = first + i / RATE
                    if 0 <= t < mode.length:
                        k = min(len(row["way"]) - 1, int(t / mode.symbol))
                        turns, f = row["way"][k]
                        noise[i] += loud * math.sin(2 * math.pi * ((turns + f * (t - k * mode.symbol)) % 1))
        return array.array("h", [int(max(-32000, min(32000, v))) for v in noise])
