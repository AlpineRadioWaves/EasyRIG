"""Operating JS8: what the others write, messages that take several periods, and answers that go by themselves.

The signals are read and made by js8_worker.py, the texts by js8text.py. Every transmission goes through tx.py, so all protections apply
here, too. What is sent by itself, answers, the beacon and what is passed on for others, is off until somebody switches it on. It ends when he leaves, when nobody has
touched the page for an hour, and when EasyRIG starts anew.
"""

import array
import asyncio
import itertools
import json
import logging
import math
import random
import re
import sys
import time
from pathlib import Path

from . import js8_worker, js8box, js8text
from .bands import band_of
from .ftx import RATE, WORK, Resampler
from .js8text import FAST, FIRST, LAST, NORMAL, SLOW, TURBO, ULTRA
from .level import scaled
from .tasks import end

log = logging.getLogger("easyrig.js8")
KEEP, CHUNK, LOW, HIGH = 300, 640, 200, 3000
WATCH = 3600  # seconds after which somebody has to touch something again, or nothing is sent by itself any more
BEACON = 900  # seconds between two beacons
AGAIN = 60  # seconds in which the same question of the same station is answered only once
PATIENCE = 3  # seconds without the page of whoever is sending
LONGEST = 40  # frames of one message
HOLD = 180  # seconds after which an answer is no longer worth sending
OFF = {"auto": False, "beacon": False, "relay": False, "next": 0}
UNSURE = 0.17  # below this JS8Call marks a frame as doubtful
DIAL = {"160 m": 1843.5, "80 m": 3578, "60 m": 5353, "40 m": 7078, "30 m": 10130, "20 m": 14078, "17 m": 18104, "15 m": 21078, "12 m": 24922, "10 m": 28078, "6 m": 50318, "2 m": 144178}


class Speed:
    def __init__(self, period, symbol, delay, early, ready):
        self.period, self.symbol, self.delay = period, symbol, delay  # seconds; samples per tone at WORK; when the signal starts
        self.early, self.ready = early, ready  # how long before the period the sound for the decoder starts, and when it is complete
        self.length, self.width = 79 * symbol / WORK, 8 * WORK / symbol


SPEEDS = {SLOW: Speed(30, 3840, 0.5, 1.0, 27.4), NORMAL: Speed(15, 1920, 0.5, 0.5, 14.1), FAST: Speed(10, 1200, 0.2, 0.6, 9.2), TURBO: Speed(6, 600, 0.1, 0.6, 5.2),
          ULTRA: Speed(4, 384, 0.1, 0.6, 3.4)}


def check_settings(raw):
    speed, info = int(raw["speed"]), js8text.clean(str(raw.get("info") or ""))
    if speed not in SPEEDS:
        raise ValueError("invalid")
    if info is None or len(info) > 60:
        raise ValueError("js8_char")
    return {"speed": speed, "hz": max(LOW, min(HIGH - round(SPEEDS[speed].width), int(raw["hz"]))), "info": info}


base = js8box.base


def is_station(word):
    """A callsign one can pass something on to: no group, and no "20M" or "599"."""
    return bool(js8text.is_call(word) and not word.startswith("@") and re.search(r"[A-Z].*[0-9]", word))


def way(de, text):
    """Where a text came along: (the text alone, [the station we heard, ..., the one who wrote it])."""
    back = re.findall(r"\s(?:\*DE\*|VIA)\s([A-Z0-9/]{3,11})(?![A-Z0-9/])", " " + text)
    return re.sub(r"(^|\s)(?:\*DE\*|VIA)\s[A-Z0-9/]{3,11}(?![A-Z0-9/])", "", text).strip(), [de, *reversed(back)]


def order(text):
    """A command at the beginning of a text that somebody has passed on: (command, the rest)."""
    for name in sorted(map(str.strip, js8text.COMMANDS), key=len, reverse=True):
        if len(name) > 1 and text.startswith(name) and (len(text) == len(name) or name.endswith((":", "?")) or text[len(name)] == " "):
            return name, text[len(name):].strip()
    return "", text


def sound(tones, speed, hertz):
    """The signal as 16 bit samples at RATE, hertz is its lowest tone."""
    n, step, phase, out = SPEEDS[speed].symbol * RATE // WORK, 2 * math.pi / RATE, 0.0, array.array("h")
    for tone in tones:
        turn = step * (hertz + tone * RATE / n)
        out.extend([int(32000 * math.sin(phase + turn * i)) for i in range(n)])
        phase = (phase + turn * n) % (2 * math.pi)
    ramp = n // 16
    for i in range(ramp):  # no clicks
        soft = (1 - math.cos(math.pi * i / ramp)) / 2
        out[i] = int(out[i] * soft)
        out[-1 - i] = int(out[-1 - i] * soft)
    return out


class Reader:
    """Puts the frames of a message together. A message stays on its frequency, one frame in each period."""

    def __init__(self):
        self.messages, self.open, self.number = [], [], 0

    def message(self, now, hz, speed, db, **more):
        self.number += 1
        new = {"id": self.number, "time": now, "hz": round(hz), "speed": speed, "db": db, "de": "", "to": "", "cmd": "", "value": "", "grid": "", "text": "", "sent": False, "done": False,
               "lost": False, "ok": None, "band": "", "via": "", "came": "", **more}
        self.messages = (self.messages + [new])[-KEEP:]
        return new

    def frame(self, period, now, speed, row):
        """Returns the message this frame belongs to, or None."""
        what = js8text.read(row["frame"], row["bits"])
        if what["kind"] == js8text.UNKNOWN:
            return None
        near = max(10, WORK / SPEEDS[speed].symbol)
        entry = next((o for o in self.open if o["speed"] == speed and abs(o["hz"] - row["hz"]) <= near and period > o["period"]), None)
        if row["bits"] & FIRST and entry:
            self._close(entry, lost=True)
            entry = None
        if not entry:
            if row["sure"] < UNSURE:
                return None  # nothing before it speaks for it
            entry = {"speed": speed, "hz": row["hz"], "period": period, "raw": "", "m": self.message(now, row["hz"], speed, row["db"], lost=not row["bits"] & FIRST)}
            self.open.append(entry)
        m = entry["m"]
        if period > entry["period"] + 1:
            entry["raw"] += " … "
            m["lost"] = True
        entry.update(hz=row["hz"], period=period)
        m.update(db=max(m["db"], row["db"]), hz=round(row["hz"]))
        if what["kind"] == js8text.TEXT:
            entry["raw"] += what["text"]
            if not m["de"]:  # a text without address begins with the callsign
                head = re.match(r"\s*([A-Z0-9/]{3,11}):\s*", entry["raw"])
                if head and js8text.is_call(head[1]):
                    m["de"], entry["raw"] = head[1], entry["raw"][head.end():]
        else:
            if what["de"] and what["de"] != "<....>":
                m["de"] = what["de"]
            for key in ("to", "cmd", "value", "grid"):
                m[key] = what[key].strip() or m[key]
        m["text"] = entry["raw"].strip()
        if row["bits"] & LAST:
            self._close(entry)
        return m

    def _close(self, entry, lost=False):
        self.open.remove(entry)
        m = entry["m"]
        m.update(done=True, lost=m["lost"] or lost)
        if js8text.COMMANDS.get(" " + m["cmd"], js8text.COMMANDS.get(m["cmd"])) in js8text.CHECKED and m["text"]:
            body, _, mark = m["text"].rpartition(" ")
            m["ok"] = bool(body) and js8text.checksum(body) == mark
            if m["ok"]:
                m["text"] = body

    def tidy(self, speed, period):
        """Messages that did not go on. Returns them."""
        old = [o for o in self.open if o["speed"] == speed and period > o["period"] + 2]
        for entry in old:
            self._close(entry, lost=True)
        return [o["m"] for o in old]


class Js8:
    def __init__(self, config, sim, rig, audio, sender, changed, present, gain, measure):
        self.config, self.sim, self.rig, self.audio, self.sender, self.changed = config, sim, rig, audio, sender, changed
        self.present, self.gain, self.measure, self.level = present, gain, measure, None  # present(user): is a page of this user open?
        self.reader, self.fresh, self.heard = Reader(), {}, {}
        self._tasks, self._sending, self._proc, self._lock = [], None, None, asyncio.Lock()
        self._buffer, self._end = array.array("h"), 0.0
        self._cut, self._who, self._beat, self._touched, self._band, self._next = False, None, 0.0, 0.0, "", 0.0
        self._answered, self._later = {}, []  # what was answered when; answers that wait: (since, text, to)
        self.world = World() if sim else None
        self.box = js8box.Box(Path(config.dir) / "js8box.json" if getattr(config, "dir", None) else None)
        saved = config["js8"]
        self.state = {"possible": sim or js8_worker.available(), "on": False, **{k: saved[k] for k in ("speed", "hz", "info")}, "call": "", "grid": "", "sending": "", "part": 0, "parts": 0, "to": "",
                      "user": "", **OFF, "box": self.box.changes, "late": None, "note": "", "stations": []}

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def span(self):
        """Lowest frequency and width of what we send, for the limits of the band."""
        return self.state["hz"], SPEEDS[self.state["speed"]].width

    async def stop(self):
        self.cut()
        await end(self._sending)
        await self.receive(False)

    # -- commands --------------------------------------------------------------

    async def command(self, who, user, msg, call, grid):
        """Returns an error word or ''."""
        kind, value = msg.get("cmd"), msg.get("value")
        if not self.state["possible"]:
            return "js8_none"
        if kind == "beat":
            if who is self._who:
                self._beat = time.monotonic()
            return ""
        self._touched = time.time()
        if not self.state["sending"] and not self._alive():
            self._put(call=call, grid=grid[:4])
        if kind == "awake":  # somebody has opened the page or moves the mouse there
            return ""
        try:
            return await getattr(self, "_do_" + str(kind))(who, user, value, msg) or ""
        except ValueError as err:
            return "js8_char" if str(err) == "js8_char" else "invalid"
        except (AttributeError, TypeError, KeyError):
            log.info("js8 command: %s", str(msg)[:200])
            return "invalid"

    async def _do_set(self, who, user, value, msg):
        if self.state["sending"]:
            return "transmitting"
        keys = ("speed", "hz", "info")
        self._put(**check_settings({**{k: self.state[k] for k in keys}, **{k: v for k, v in value.items() if k in keys}}))
        self.config["js8"] = {k: self.state[k] for k in keys}
        self.config.save()

    def _alive(self):
        """Is anything sent without somebody pressing a button?"""
        return any(self.state[k] for k in ("auto", "beacon", "relay"))

    async def _do_send(self, who, user, value, msg):
        text, to, via = js8text.clean(str(value or "")), str(msg.get("to") or "").upper(), str(msg.get("via") or "").upper()
        if text is None:
            return "js8_char"
        if to and not js8text.is_call(to):
            return "call"
        if text and via and to:
            if not is_station(via) or not is_station(to) or base(via) == base(to):
                return "call"
            return self._begin("%s>%s %s" % (via, to, text), via, user, who, show={"to": to, "via": via, "text": text})
        return self._begin(text, to, user, who) if text else ""

    async def _do_store(self, who, user, value, msg):
        """Leave a message with another station, or keep it here, until the one it is for fetches it."""
        text, at, to = js8text.clean(str(value.get("text") or "")), str(value.get("at") or "").upper().strip(), str(value.get("to") or "").upper().strip()
        if not text:
            return "js8_char" if text is None else "invalid"
        if not is_station(at) or not is_station(to) or base(at) == base(to):
            return "call"
        if base(at) == base(self.state["call"]):
            return "" if self._keep("held", self.state["call"], to, text) else "js8_box"
        return self._begin("MSG TO:%s %s" % (to, text), at, user, who)

    def owns(self, row, call, admin):
        """May this user see and remove it? What waits for others was heard by everybody."""
        return admin or row["kind"] == "held" or base(row["to"]) == base(call)

    async def _do_box(self, who, user, value, msg):
        """Read or remove. msg["call"] and msg["admin"] come from EasyRIG itself, not from the page."""
        row = next((r for r in self.box.rows if r["id"] == int(value["id"])), None)
        if not row:
            return ""
        if not self.owns(row, msg["call"], msg["admin"]):
            return "admin"
        if value["do"] == "remove":
            self.box.remove(row["id"])
        elif row["kind"] == "in":
            self.box.done(row["id"])
        self._put(box=self.box.changes)

    def _keep(self, *row):
        kept = self.box.put(*row)
        self._put(box=self.box.changes)
        return kept

    async def _do_halt(self, who, user, value, msg):
        """Everybody may stop."""
        self.cut()
        await self.sender.release(self)

    async def _do_auto(self, who, user, value, msg):
        return self._by_itself("auto", bool(value), user)

    async def _do_beacon(self, who, user, value, msg):
        self._next = time.time()
        word = self._by_itself("beacon", bool(value), user)
        self._put(next=round(self._next) if self.state["beacon"] else 0)
        return word

    async def _do_relay(self, who, user, value, msg):
        return self._by_itself("relay", bool(value), user)

    async def _do_ask(self, who, user, value, msg):
        """One beacon now: who hears me?"""
        return self._begin("HB " + self.state["grid"], "", user, who, self._quiet())

    def _by_itself(self, what, on, user):
        if on:
            word = self._may()
            if word:
                return word
            self._band = self.rig.state["band"]
        self._put(**{what: on}, note="", **({"user": user} if on else {}))
        return ""

    def _may(self):
        if not self.state["call"]:
            return "ft_call"
        word = self.sender.refusal(data=True)
        return "" if word == "transmitting" else word

    def cut(self):
        """Somebody or something else ended the transmission. Then nothing goes by itself any more, either."""
        self._cut = True
        self._put(**OFF)

    def gone(self, who):
        if who is self._who:
            self._cut = True

    # -- sending -----------------------------------------------------------------

    def _begin(self, text, to, user, who, hz=None, show=None, mark=0):
        """who: the page it comes from, None if it goes by itself. show: how the chat shows it. mark: what is fetched from the mailbox with it."""
        s = self.state
        if s["sending"] or self._sending and not self._sending.done():
            return "transmitting"
        word = self._may()
        if word:
            return word
        parts = js8text.frames(text, s["call"], s["grid"], to, s["speed"])
        if not parts or len(parts) > LONGEST:
            return "js8_long" if parts else "invalid"
        self._cut, self._who, self._beat = False, who, time.monotonic()
        self._put(sending=text, part=0, parts=len(parts), to=to, user=user if who else s["user"], note="")
        self._sending = asyncio.ensure_future(self._transmit(parts, text, to, user, who, hz or s["hz"], {"to": to, "text": text, **(show or {})}, mark))
        return ""

    async def _transmit(self, parts, text, to, user, who, hz, show, mark):
        s, name = self.state, self.state["speed"]
        speed, note, shown = SPEEDS[name], "", None
        try:
            tones = [await self._tones(name, bits, frame) for frame, bits in parts]
            now = time.time()
            start = now // speed.period * speed.period
            if now > start + speed.delay - 0.15:
                start += speed.period  # too late for this one
            for i, one in enumerate(tones):
                wave = await asyncio.get_running_loop().run_in_executor(None, sound, one, name, hz)
                # The button takes a moment, and the fast speeds begin right after the full second.
                await self._until(start - 0.35, who)
                word = "" if self._cut else self._allowed(user, who)
                if self._cut or word:
                    note = word
                    break
                word = await self.sender.press(self, user, data=True, power=self.config["tx"].get("js8", 50), least=math.ceil(speed.length) + 2)
                if word:
                    note = word
                    break
                if not shown:
                    shown = self.reader.message(time.time(), hz, name, None, de=s["call"], **show, sent=True, band=band_of(self.rig.tx_freq()) or "")
                    self._show(shown)
                self._put(part=i + 1)
                lag = time.time() - start - speed.delay
                wave = wave[int(lag * RATE):] if lag > 0 else array.array("h", bytes(2 * int(-lag * RATE))) + wave
                try:
                    if not await self._play(wave, who):
                        break
                finally:
                    await self.sender.release(self)
                start += speed.period
            else:
                if mark:
                    self.box.done(mark)
                    self._put(box=self.box.changes)
                if self.sim:
                    self.world.told(text, to, s["call"], name, hz, start)
        except (OSError, RuntimeError) as err:
            log.warning("sending: %s", err)
            note = "js8_none"
        finally:
            if shown:
                shown.update(done=True, lost=s["part"] < len(parts) or self._cut)
                self._show(shown)
            self._who = None
            self._put(sending="", part=0, parts=0, to="", note=note)

    async def _until(self, when, who):
        while not self._cut and time.time() < when:
            if who and time.monotonic() - self._beat > PATIENCE:
                self._cut = True
            await asyncio.sleep(min(0.1, max(0.005, when - time.time())))

    async def _play(self, samples, who):
        """Pass the sound on in time. False if it has been cut off."""
        loop, level = asyncio.get_running_loop(), self.level if self.level and self.level.active() else None
        begun, sent, last = loop.time(), 0, None
        if level:
            level.begin("js8")
        while sent < len(samples) and not self._cut:
            if who and time.monotonic() - self._beat > PATIENCE:
                self._cut = True  # whoever wrote it cannot stop it any more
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

    def _allowed(self, user, who):
        """Why sending ends without anybody having touched a button."""
        if not self.present(user):
            return "ft_alone"
        if who is None and time.time() - self._touched > WATCH:
            return "js8_watch"
        if who is None and self.rig.state["band"] != self._band:
            return "ft_moved"
        return ""

    def _quiet(self):
        """For the beacon: a free place between 500 and 1000 Hz, there the others look for it."""
        taken = [m["hz"] for m in self.reader.messages if time.time() - m["time"] < 120]
        free = [hz for hz in range(500, 950, 10) if all(abs(hz - t) > 60 for t in taken)]
        return random.choice(free or range(500, 950, 10))

    async def _alone(self):
        """Answers, the beacon, and what is passed on."""
        while True:
            await asyncio.sleep(0.2)
            s = self.state
            if not self._alive():
                self._later.clear()
                continue
            if s["sending"] or any(o["m"]["to"] == s["call"] for o in self.reader.open):
                continue  # somebody is just writing to us, that would be lost
            word = self._allowed(s["user"], None) or self._may()
            if word:
                self._put(**OFF, note=word)
            elif self._later:
                since, text, to, show, mark = self._later.pop(0)
                if time.time() - since < HOLD:
                    self._begin(text, to, s["user"], None, show=show, mark=mark)
            elif s["beacon"] and time.time() >= self._next:
                if not self._begin("HB " + s["grid"], "", s["user"], None, self._quiet()):
                    self._next = time.time() + BEACON
                    self._put(next=round(self._next))

    def _came(self, m):
        """A message is complete: note where it came from, and what it says about ours."""
        s, me = self.state, base(self.state["call"])
        if m["sent"] or not m["done"] or m["lost"] or not me or not m["de"]:
            return
        ours = next((x for x in reversed(self.reader.messages) if x["sent"] and x["done"] and not x["lost"] and time.time() - x["time"] < WATCH and (x["via"] == m["de"] or not x["via"] and x["to"] == m["de"])), None)
        if m["cmd"] == ">" and ours and ours["via"] == m["de"] and base(m["to"]) == base(ours["to"]) and m["text"].endswith("*DE* " + s["call"]) and not ours["came"]:
            ours["came"] = "passed"
            self._show(ours)
        if base(m["to"]) != me:
            return
        if m["cmd"] == ">":
            first = re.match(r"([A-Z0-9/]{3,11})[> ]", m["text"] + " ")
            if first and is_station(first[1]):
                return  # for somebody else, see _reply
            text, path = way(m["de"], m["text"])
            if len(path) > 1:
                m.update(via=path[0], de=path[-1], cmd="", text=text)
                if text == "ACK" or text.startswith("ACK "):
                    ours = next((x for x in reversed(self.reader.messages) if x["sent"] and x["via"] == path[0] and x["to"] == path[-1] and x["came"] != "there"), None)
                    if ours:
                        ours["came"] = "there"
                        self._show(ours)
        elif m["cmd"] == "ACK" and ours and ours["text"].startswith("MSG "):
            ours["came"] = "there"
            self._show(ours)

    def _reply(self, m):
        """What goes out by itself after this message: (text, to, how the chat shows it, number in the mailbox), or None.

        Only what goes to our own callsign is answered. m is as it was heard, before _came.
        """
        s = self.state
        if not m["done"] or m["lost"] or not s["call"] or base(m["to"]) != base(s["call"]) or not is_station(m["de"]):
            return None
        cmd, text, path, passed = m["cmd"], m["text"], [m["de"]], m["cmd"] == ">"
        if cmd in ("MSG", "MSG TO:", "QUERY", "QUERY CALL", ">") and not m["ok"]:
            return None
        if passed:
            first = re.match(r"([A-Z0-9/]{3,11})(?:>|\s+)(.*)", text + " ")
            if first and is_station(first[1]):
                if not s["relay"] or base(first[1]) == base(s["call"]) or not first[2].strip():
                    return None
                on = "%s *DE* %s" % (first[2].strip(), m["de"])
                return "%s>%s" % (first[1], on), first[1], {"text": on}, 0
            text, path = way(m["de"], text)
            if text == "ACK" or text.startswith("ACK "):
                return None
            cmd, text = order(text)
        answer, mark = self._words(cmd, text, path[-1], m, path)
        if not answer and passed and s["auto"] and cmd not in ("MSG", "MSG TO:"):
            answer = "ACK"
        if not answer:
            return None
        if len(path) > 1:
            return "%s>%s %s" % (path[0], ">".join(path[1:]), answer), path[0], {"to": path[-1], "via": path[0], "text": answer}, mark
        return answer, path[0], None, mark

    def _words(self, cmd, text, who, m, path):
        """The answer to a command and what of the mailbox goes with it. Puts into the mailbox what belongs there, whether it is answered or not."""
        s, via = self.state, path[0] if len(path) > 1 else ""
        if cmd == "MSG":
            fetched = re.fullmatch(r"(.+?) FROM ([A-Z0-9/]{3,11})( NEXT MSG ID \d+(?: \+\d+)?)?", text)
            if fetched and is_station(fetched[2]):
                kept = self._keep("in", fetched[2], s["call"], fetched[1], who)
            else:
                kept = self._keep("in", who, s["call"], text, via)
            return "ACK" if kept and s["auto"] else "", 0
        if cmd == "MSG TO:":
            to, _, rest = text.strip().partition(" ")
            return "ACK" if s["relay"] and is_station(to) and self._keep("held", who, to, rest, via) else "", 0
        if not s["auto"]:
            return "", 0
        if cmd in ("QUERY MSGS", "QUERY MSGS?"):
            rows = self.box.waiting(who)
            return ("YES MSG ID %d%s" % (rows[0]["id"], " +%d" % (len(rows) - 1) if len(rows) > 1 else "") if rows else "NO"), 0
        if cmd == "QUERY":
            wanted = re.match(r"MSG (\d{1,9})\b", text)
            rows = self.box.waiting(who)
            row = next((r for r in rows if wanted and r["id"] == int(wanted[1])), None)
            if not row:
                return "", 0
            rest = [r for r in rows if r is not row]
            return "MSG %s FROM %s%s" % (row["text"], row["de"], " NEXT MSG ID %d%s" % (rest[0]["id"], " +%d" % (len(rest) - 1) if len(rest) > 1 else "") if rest else ""), row["id"]
        if cmd == "QUERY CALL":
            asked = re.match(r"([A-Z0-9/]{3,11})", text)
            x = next((x for x in s["stations"] if asked and base(x["call"]) == base(asked[1])), None)
            return ("YES %+03d (%dM)" % (x["db"], (time.time() - x["time"]) // 60) if x else ""), 0
        if cmd in ("?", "SNR?"):
            return "SNR %+03d" % max(-30, min(30, m["db"])), 0
        if cmd == "GRID?":
            return ("GRID %s" % s["grid"] if s["grid"] else ""), 0
        if cmd == "INFO?":
            return ("INFO %s" % s["info"] if s["info"] else ""), 0
        if cmd == "HEARING?":
            return " ".join(["HEARING", *[x["call"] for x in s["stations"] if x["call"] != who and time.time() - x["time"] < 1800][:4]]), 0
        return "", 0

    # -- receiving -----------------------------------------------------------------

    async def receive(self, on):
        if on == self.state["on"]:
            return
        self._put(on=on)
        if on:
            self._buffer, self._end = array.array("h"), 0.0
            self._tasks = [asyncio.ensure_future(t) for t in (self._listen(), self._alone(), *map(self._periods, SPEEDS))]
            await self.measure()
        else:
            self._put(**OFF)
            tasks, self._tasks = self._tasks, []
            await end(*tasks)
            await self._quit()

    async def _listen(self):
        queue, change = self.audio.listen(), Resampler(3, 4)
        try:
            while True:
                channels, data = await queue.get()
                if self.world:  # invented messages need no decoder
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
                if len(self._buffer) > 36 * WORK:
                    del self._buffer[:3 * WORK]
        finally:
            if self.world and self.audio.scene == self.world.scene:
                self.audio.scene = None
            await self.audio.leave(queue)

    async def _periods(self, name):
        speed = SPEEDS[name]
        while True:
            number = int((time.time() - speed.ready) // speed.period) + 1
            await asyncio.sleep(max(0.01, number * speed.period + speed.ready - time.time()))
            try:
                await self._period(name, number)
            except (OSError, RuntimeError, ValueError, asyncio.IncompleteReadError) as err:
                log.warning("decoder: %s", err or type(err).__name__)
                await self._quit()
                await asyncio.sleep(2)

    async def _period(self, name, number):
        speed, start = SPEEDS[name], number * SPEEDS[name].period
        if self.world:
            found = self.world.heard(name, number)
        else:
            # The buffer ends at self._end; a little later than that in truth, because sound cards deliver in pieces.
            first = len(self._buffer) - round((self._end - 0.05 - start + speed.early) * WORK)
            piece = self._buffer[max(0, first):]
            if first < 0:
                piece = array.array("h", bytes(-2 * first)) + piece
            piece = piece[:speed.period * WORK]
            if not any(piece[::997]):
                return
            if sys.byteorder == "big":
                piece.byteswap()
            raw = piece.tobytes()
            found = await self._ask(b"D" + js8_worker.ORDER.pack(name, LOW, HIGH, self.state["hz"], len(raw)) + raw)
            for row in found:
                row["dt"] = round(row["dt"] - speed.early, 2)
        self._take(name, number, start, found)

    def _take(self, name, number, start, found):
        band, news = band_of(self.rig.state["freq"]) or "", self.reader.tidy(name, number)
        for row in sorted(found, key=lambda r: r["hz"]):
            m = self.reader.frame(number, start, name, row)
            if not m:
                continue
            m["band"] = m["band"] or band
            if m not in news:
                news.append(m)
            if m["de"] and js8text.is_call(m["de"]) and not m["de"].startswith("@"):
                old = self.heard.get(m["de"], {})
                self.heard[m["de"]] = {"call": m["de"], "grid": (m["grid"] if len(m["grid"]) == 4 else "") or old.get("grid", ""), "db": row["db"], "hz": m["hz"], "speed": name, "time": start, "band": band}
        if found:
            self._put(late=sorted(r["dt"] for r in found)[len(found) // 2])  # many stations far off: our own clock is wrong
        for m in news:
            if m["cmd"] == "GRID" and re.match(r"[A-R]{2}\d\d", m["text"]) and m["de"] in self.heard:
                self.heard[m["de"]]["grid"] = m["text"][:4]
            self._show(m)
        self._put(stations=sorted((x for x in self.heard.values() if x["band"] == band and time.time() - x["time"] < 3600), key=lambda x: -x["time"])[:60])
        for m in news:
            key, reply = (m["de"], m["cmd"], m["text"]), self._reply(m)
            self._came(m)
            if reply and time.time() - self._answered.get(key, 0) > AGAIN:
                self._answered = {**{k: v for k, v in self._answered.items() if time.time() - v < AGAIN}, key: time.time()}
                self._later = [*self._later, (time.time(), *reply)][-5:]

    def _show(self, message):
        self.fresh[message["id"]] = message
        self.changed.set()

    # -- the process with the modem ---------------------------------------------------

    async def _ask(self, request):
        async with self._lock:
            if not self._proc or self._proc.returncode is not None:
                self._proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.js8_worker", cwd=str(Path(__file__).parent.parent),
                                                                  stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            proc = self._proc
            try:
                proc.stdin.write(request)
                line = await asyncio.wait_for(proc.stdout.readline(), 20)
            except (asyncio.TimeoutError, asyncio.CancelledError):  # its answer would be taken for that to the next request
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
                raise
            if not line:
                raise RuntimeError("the modem has ended")
            return json.loads(line)

    async def _tones(self, speed, bits, frame):
        if self.sim:
            return invented_tones(frame, speed)
        tones = await self._ask(b"E" + js8_worker.TONES.pack(speed, bits, frame.encode()))
        if not tones:
            raise RuntimeError("no tones")
        return tones

    async def _quit(self):
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None and not self.state["sending"]:
            proc.kill()
            await proc.wait()


# -- an invented band for the simulation -------------------------------------------------

def invented_tones(frame, speed):
    """Looks like the real thing in the waterfall, but means nothing."""
    rnd = random.Random(frame)
    sync = [[4, 2, 5, 6, 1, 3, 0]] * 3 if speed == NORMAL else [[0, 6, 2, 3, 5, 4, 1], [1, 5, 0, 2, 3, 6, 4], [2, 5, 0, 6, 4, 1, 3]]
    data = [rnd.randrange(8) for _ in range(58)]
    return sync[0] + data[:29] + sync[1] + data[29:] + sync[2]


class World:
    """Stations that do not exist. They talk to each other, call CQ and answer us."""

    CAST = [("DL1QUV", "JO31", 1510, -8), ("F5QXA", "JN18", 890, -13), ("SM0QQT", "JO89", 1790, -17), ("EA3QLL", "JN11", 2105, -19), ("G4QXU", "IO91", 655, -21)]
    TALK = [("DL1QUV", "", "CQ CQ CQ JO31"), ("F5QXA", "", "HB JN18"), ("SM0QQT", "G4QXU", "HW CPY?"), ("G4QXU", "SM0QQT", "FB OLOF, RIG IS 20 W AND A DIPOLE"), ("EA3QLL", "", "CQ CQ CQ JN11"),
            ("SM0QQT", "G4QXU", "NICE SIGNAL TONIGHT, 73"), ("F5QXA", "@ALLCALL", "WX SUNNY, 12 C")]

    def __init__(self):
        self.rnd, self.plan, self.at, self.cache = random.Random(8), {}, 0, {}

    def _queue(self, call, to, text, speed, first):
        hz, db = next((h, d) for c, _, h, d in self.CAST if c == call)
        grid = next(g for c, g, *_ in self.CAST if c == call)
        for i, (frame, bits) in enumerate(js8text.frames(text, call, grid, to, speed)):
            self.plan.setdefault((speed, first + i), []).append({"db": db + self.rnd.randrange(-1, 2), "bits": bits, "dt": 0.1, "hz": hz, "sure": 0.9, "frame": frame})
        return first + i

    def _ahead(self, number):
        """Always knows a little of what comes, so that the waterfall shows it."""
        if not self.at:
            self.at = number
        while self.at <= number + 1:
            call, to, text = self.TALK[self.at % len(self.TALK)]
            self._queue(call, to, text, NORMAL, self.at)
            self.at += 2
        for key in [k for k in self.plan if k[1] * SPEEDS[k[0]].period < time.time() - 60]:
            del self.plan[key]

    def heard(self, speed, number):
        if speed == NORMAL:
            self._ahead(number)
        return self.plan.get((speed, number), [])

    def told(self, text, to, me, speed, hz, start):
        """We have sent something: whoever it was for answers."""
        at, known = round(start / SPEEDS[speed].period), {c: (g, d) for c, g, _, d in self.CAST}
        if to in known and text.startswith(to + ">"):  # one station passes it on, and the other one answers the same way
            target, _, rest = text[len(to) + 1:].partition(" ")
            at = self._queue(to, target, "%s>%s *DE* %s" % (target, rest, me), speed, at)
            if target in known:
                back = self._queue(target, to, "%s>%s ACK" % (to, me), speed, at + 1)
                self._queue(to, me, "%s>ACK *DE* %s" % (me, target), speed, back + 1)
            return
        call = to if to in known else "DL1QUV" if text.startswith("CQ") else "F5QXA" if text.startswith("HB") else ""
        if not call:
            return
        grid, db = known[call]
        words = {"SNR?": "SNR %+03d" % db, "GRID?": "GRID " + grid, "INFO?": "INFO FTDX10, 20 W, DIPOLE", "HEARING?": "HEARING G4QXU SM0QQT", "STATUS?": "STATUS IDLE", "QUERY MSGS": "YES MSG ID 7",
                 "QUERY MSG 7": "MSG MEET ON 40M AT 0900Z FROM G4QXU"}
        answer = words.get(text) or ("HEARTBEAT SNR %+03d" % db if text.startswith("HB") else "SNR %+03d" % db if text.startswith("CQ") else "ACK" if text.startswith("MSG ") else "TNX, ALL COPIED. HOW IS WX?")
        self._queue(call, me, answer, speed, at)

    def scene(self, begin, count):
        """The sound of all of them, as if from the radio."""
        noise = [self.rnd.gauss(0, 260) for _ in range(count)]
        for (speed, number), rows in list(self.plan.items()):
            s = SPEEDS[speed]
            at = int((begin - number * s.period - s.delay) * RATE)
            size = int(s.length * RATE)
            if at + count <= 0 or at >= size:
                continue
            for row in rows:
                key = (speed, row["frame"], row["hz"])
                if key not in self.cache:
                    if len(self.cache) > 12:
                        self.cache.pop(next(iter(self.cache)))
                    self.cache[key] = sound(invented_tones(row["frame"], speed), speed, row["hz"])
                wave, loud = self.cache[key], 10 ** (row["db"] / 20) * 0.25
                for i in range(max(0, -at), min(count, size - at)):
                    noise[i] += wave[at + i] * loud
        return array.array("h", [int(max(-32000, min(32000, v))) for v in noise])
