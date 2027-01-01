"""Telegraphy: text from the keyboard becomes morse at the radio.

keyer.py plays the characters on RTS or DTR of a serial port. Whether that may happen is up to tx.py:
it holds the PTT meanwhile and watches SWR, band limits, time and antenna as with every transmission.
"""

import asyncio
import json
import logging
import math
import re
import sys
import time
import unicodedata
from pathlib import Path

from .device import check_port, valid_port
from .hamlib import RigError
from .keyer import CODES, TOKEN
from .tasks import end, gone

log = logging.getLogger("easyrig.cw")
MODES = ("CW", "CWR")
SPEEDS, HANG = (5, 50), (50, 3000)  # words per minute; milliseconds before the radio goes back to receive
LEAD = 0.08  # seconds from PTT to the first element, relays need some time
LONGEST = 500  # characters that may wait
KEYED = re.compile(r"(?:<[A-Z]{2}>|[A-Z0-9 .,?/=+@:'()\"!#-]){0,8}")  # what the page has made of keying by hand, # is no letter
UMLAUTS = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS", "’": "'", "–": "-", "„": '"', "“": '"', "”": '"', "\n": " ", "\t": " "})


def clean(text):
    """As it can be sent; None if there is something in it for which there is no morse code."""
    text = str(text).replace("ß", "SS").upper().translate(UMLAUTS)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = " ".join(text.split())
    if any(p != " " and (p[1:-1] if len(p) > 1 else p) and any(c not in CODES for c in (p[1:-1] if len(p) > 1 else p)) for p in TOKEN.findall(text)):
        return None
    return text


def within(value, limits, usual):
    try:
        return int(max(limits[0], min(limits[1], float(value))))
    except (TypeError, ValueError):
        return usual


def check_texts(raw):
    """What a user keeps: speed, time until receive and his texts for F1 to F9 (empty: the usual one)."""
    texts = []
    for entry in (raw.get("texts") or [])[:9]:
        name, text = " ".join(str(entry.get("name") or "").split())[:14], " ".join(str(entry.get("text") or "").split())[:200]
        plain = text
        for word in ("{MYCALL}", "{CALL}", "{RST}", "{NAME}", "{MYNAME}", "{MYQTH}", "{MYLOC}"):
            plain = plain.replace(word, "")
        if clean(plain) is None:
            raise ValueError("cw_char")
        texts.append({"name": name, "text": text})
    return {"texts": texts, "speed": within(raw.get("speed"), SPEEDS, 20), "hang": within(raw.get("hang"), HANG, 300)}


def check_marks(msg, seen):
    """([[seconds, 1 or 0], ...], how late it is there); down and up take turns and nothing lies far ahead."""
    raw, now = msg.get("marks"), float(msg["now"])
    if not isinstance(raw, list) or len(raw) > 20 or not math.isfinite(now) or now < 0:
        raise ValueError("invalid")
    marks = [[float(at), 1 if down else 0] for at, down in raw]
    for (at, down), (before, was) in zip(marks, [seen, *marks]):
        if not before <= at <= now + 1 or down == was:  # a dah at the slowest speed takes 0.72 seconds
            raise ValueError("invalid")
    return marks, now


def check_settings(raw):
    port, line = valid_port(raw.get("port")), raw.get("line")
    if port and not port.startswith("/dev/"):
        raise ValueError("port")
    if line not in ("rts", "dtr"):
        raise ValueError("invalid")
    return {"port": port, "line": line}


class Cw:
    """Also the "output" of tx.py: start, stop, alive, put and level."""

    first = True  # tx.py: the key has to come up before the PTT goes

    def __init__(self, config, sim, rig, tx, changed):
        self.config, self.sim, self.rig, self.tx, self.changed = config, sim, rig, tx, changed
        self.state = {"status": "unset", "on": False, "user": "", "text": "", "sent": 0, "speed": 20, "hand": False, "lines": []}
        self._proc = self._reader = self._task = self._who = self._ending = None
        self._lock, self._heard, self._ready, self._hang, self._turn, self._before = asyncio.Lock(), 0.0, False, 0.3, 0, 0
        self.level = 0.0
        # Keying by hand: what waits for the PTT, whose that is, the last mark, how many messages, and until when nothing is taken.
        self._waiting, self._starter, self._mark, self._count, self._deaf, self._closing = [], None, (0.0, 0), 0, 0.0, False

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def start_task(self):
        self._task = asyncio.ensure_future(self._run())

    async def close(self):
        await end(self._task)
        await self._end_keyer()

    async def restart(self):
        """With new settings. A radio that is in CW leaves that mode for a moment, or the key would stay off until somebody changes it."""
        await self.close()
        self._put(status="offline")
        self.start_task()
        until = time.monotonic() + 3
        while self.state["status"] == "offline" and self.rig.state["status"] == "online" and time.monotonic() < until:
            await asyncio.sleep(0.05)
        async with self._lock:
            return await self.connect()

    # -- the program that keys --------------------------------------------

    def _order(self, **order):
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.stdin.write(json.dumps(order).encode() + b"\n")
            except (OSError, RuntimeError):
                pass

    def alive(self):
        return self._ready and self._proc is not None and self._proc.returncode is None and time.monotonic() - self._heard < 1.5

    async def _begin_keyer(self):
        """Returns an error word or ''."""
        conf = self.config["keyer"]
        port = "-" if self.sim else conf["port"]
        if not self.sim:
            check_port(port)
        await self._end_keyer()
        self._proc = proc = await asyncio.create_subprocess_exec(sys.executable, "-I", str(Path(__file__).with_name("keyer.py")), port, conf["line"],
                                                                 stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            word = (await asyncio.wait_for(proc.stdout.readline(), 10)).decode().split()
        except asyncio.TimeoutError:
            word = []
        if word != ["ready"]:
            await self._end_keyer()
            return word[1] if len(word) == 2 else "busy"
        self._ready, self._heard, self._turn = True, time.monotonic(), 0
        self._reader = asyncio.ensure_future(self._listen(proc))
        return ""

    async def _end_keyer(self):
        proc, self._proc, self._ready = self._proc, None, False
        reader, self._reader = self._reader, None
        await end(reader)
        if proc and proc.returncode is None:
            await gone(proc)  # the system closes the port and with that both lines go off

    async def _listen(self, proc):
        while True:
            line = (await proc.stdout.readline()).decode().split()
            if not line:
                return
            self._heard = time.monotonic()
            if len(line) != 3 or int(line[2]) != self._turn or not self.state["on"]:
                continue
            if self.state["hand"] and line[0] in ("at", "idle"):
                self.level = 1.0 if line[0] == "at" else 0.0
                if line[0] == "idle":
                    self._wind_up(self._count)
            elif line[0] == "at":
                self.level = 1.0
                self._put(sent=self._before + int(line[1]) + 1)
            elif line[0] == "idle":
                self.level = 0.0
                self._before += int(line[1])
                self._put(sent=self._before)
                self._wind_up(self._before)
            else:
                asyncio.ensure_future(self.tx.release(why="keyer"))

    def _wind_up(self, known):
        if self._ending:
            self._ending.cancel()
        self._ending = asyncio.ensure_future(self._finish(known))

    async def _finish(self, known):
        await asyncio.sleep(self._hang)
        if self.state["on"] and known == (self._count if self.state["hand"] else len(self.state["text"])):
            self._ending = None  # stop() must not cancel what calls it
            self._closing = True  # keying that comes now belongs to the next transmission
            try:
                await self.tx.release(self._who)
            finally:
                self._closing = False

    async def _run(self):
        """Keep the port open: opening it can key the radio for a moment."""
        while True:
            try:
                wanted = self.sim or bool(self.config["keyer"]["port"])
                if self._ready and (self._proc is None or self._proc.returncode is not None):
                    await self._end_keyer()  # unplugged
                if not wanted:
                    self._put(status="unset")
                elif self._ready:
                    self._order()
                    self._put(status="online")
                    if not self.alive() and not self.state["on"]:
                        await self._end_keyer()
                elif self._safe():
                    word = await self._begin_keyer()
                    self._put(status=word or "online")
                    if word:
                        await asyncio.sleep(4)
                else:
                    self._put(status="wait" if self.rig.state["status"] == "online" else "offline")
            except asyncio.CancelledError:
                raise
            except Exception as err:
                log.warning("keyer: %s", err)
                self._put(status="busy" if str(err) != "cable" else "cable")
                await asyncio.sleep(4)
            await asyncio.sleep(0.3)

    def _safe(self):
        """In other modes the key line has no effect."""
        r = self.rig.state
        return self.sim or r["status"] == "online" and not r["ptt"] and all(v and v["mode"] not in MODES for v in self.rig.sending())

    async def connect(self):
        """Somebody works in CW already: leave that mode for the moment of opening."""
        if self.state["status"] != "wait":
            return ""
        r = self.rig.state
        mode, width = r["mode"], r["width"]
        other = next((m for m in ("USB", "LSB", "AM") if m in self.rig.caps["modes"]), "")
        if not other or mode not in MODES:
            return "cw_port"
        word = await self.rig.command({"cmd": "mode", "value": other, "stay": True})
        if word:
            return word
        try:
            await asyncio.sleep(0.4)
            try:
                await self.rig.refresh()
            except (RigError, OSError, RuntimeError, AttributeError):
                return "offline"
            until = time.monotonic() + 8
            while self._safe() and not self._ready and time.monotonic() < until and self.state["status"] in ("wait", "online"):
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.4)
        finally:
            await self.rig.command({"cmd": "mode", "value": mode, "stay": True})
            if width in self.rig.caps["widths"].get(mode, []):
                await self.rig.command({"cmd": "width", "value": width})
        return "" if self._ready else "cw_port"

    # -- for tx.py ----------------------------------------------------------

    async def start(self, dry=False):
        """dry: test mode, the line must not move."""
        if not self.alive():
            raise OSError("no keyer")
        self._order(dry=dry)

    async def stop(self):
        """Key up at once, whatever the reason."""
        self._turn += 1
        self._order(halt=self._turn)
        self.level = 0.0
        ending, self._ending = self._ending, None
        if ending:
            ending.cancel()
        self._who = None
        if self.state["on"]:
            s = self.state
            done = s["text"][:s["sent"]].strip()
            lines = [*s["lines"], {"at": int(time.time()), "user": s["user"], "text": done}][-20:] if done else s["lines"]
            self._put(on=False, user="", text="", sent=0, hand=False, lines=lines)

    def put(self, data):
        pass

    # -- commands -------------------------------------------------------------

    async def send(self, who, user, msg):
        text = clean(msg.get("text", ""))
        if text is None:
            return "cw_char"
        if not text:
            return ""
        async with self._lock:
            speed = within(msg.get("speed"), SPEEDS, 20)
            if self.state["on"] and self.state["hand"] and self._who is who:
                await self.tx.release(who)  # a text ends keying by hand
            if self.state["on"]:
                if self._who is not who:
                    return "transmitting"
                if len(self.state["text"]) - self.state["sent"] + len(text) > LONGEST:
                    return "cw_long"
            else:
                if len(text) > LONGEST:
                    return "cw_long"
                if self.state["status"] != "online":
                    return "cw_port"
                word = await self.tx.press(who, user, cw=self)
                if word:
                    return word
                self._who, self._before = who, 0
                self._put(on=True, user=user, text="", sent=0)
                await asyncio.sleep(LEAD)
            self._hang = within(msg.get("hang"), HANG, 300) / 1000
            if not self.state["on"] or self._who is not who:
                return ""  # stopped meanwhile
            self._order(speed=speed)
            more = (" " if self.state["text"] else "") + text
            self._put(text=self.state["text"] + more, speed=speed)
            self._order(add=more)
            return ""

    async def key(self, who, user, msg):
        """Keyed by hand in the browser. The first of it has to wait for the PTT."""
        if time.monotonic() < self._deaf:
            self._deaf = time.monotonic() + 0.8  # refused: until he pauses
            return ""
        going = self.state["on"] and self._who is who and self.state["hand"] and not self._closing
        busy = bool(self._waiting)
        if busy and self._starter is not who or not busy and self.state["on"] and not going and not (self._closing and self._who is who):
            return self._refuse("transmitting")
        try:
            marks, now = check_marks(msg, self._mark if going or busy else (0.0, 0))
        except (ValueError, TypeError, KeyError):
            return self._refuse("invalid") if going or busy else ""  # the rest of something that was stopped
        text = str(msg.get("text") or "")
        near = msg.get("near") is True  # set by app.py
        entry = (marks, now, text if KEYED.fullmatch(text) else "")
        if marks:
            self._mark = tuple(marks[-1])
        if going and not busy:
            self._feed(who, *entry, near)
            return ""
        if not busy and not marks:
            return ""
        self._waiting.append(entry)
        if busy:
            return ""
        self._starter = who
        word = "cw_port"
        try:
            async with self._lock:
                if self.state["status"] == "online":
                    word = await self.tx.press(who, user, cw=self)
                if not word:
                    speed = within(msg.get("speed"), SPEEDS, 20)
                    self._who, self._before = who, 0
                    # A pause between two words must not end the transmission.
                    self._hang = max(within(msg.get("hang"), HANG, 300) / 1000, 8 * 1.2 / speed)
                    self._put(on=True, user=user, text="", sent=0, speed=speed, hand=True)
                    await asyncio.sleep(LEAD)
                    if self.state["on"] and self._who is who:
                        for entry in self._waiting:
                            self._feed(who, *entry, near)
        finally:
            self._waiting, self._starter = [], None
        return self._refuse(word) if word else ""

    def _refuse(self, word):
        self._deaf = time.monotonic() + 0.8
        return word

    def _feed(self, who, marks, now, text, near):
        if marks:
            self._count += 1  # a letter that was recognised does not make it longer
        if marks and self._ending:
            self._ending.cancel()
            self._ending = None
        self.tx.audio(who, b"")
        if marks or now:
            self._order(marks=marks, now=now, near=near)
        if text:
            whole = (self.state["text"] + text)[-LONGEST:]
            self._put(text=whole, sent=len(whole))

    async def command(self, who, user, msg):
        kind = msg.get("cmd")
        if kind == "send":
            return await self.send(who, user, msg)
        if kind == "key":
            return await self.key(who, user, msg)
        if kind == "beat":
            self.tx.audio(who, b"")  # the page is still there
            return ""
        if kind == "speed":
            if self.state["on"] and self._who is who:
                speed = within(msg.get("value"), SPEEDS, 20)
                self._order(speed=speed)
                self._put(speed=speed)
            return ""
        if kind == "hang":
            if self.state["on"] and self._who is who:
                self._hang = within(msg.get("value"), HANG, 300) / 1000
            return ""
        if kind == "connect":
            return await self.connect()
        return "invalid"
