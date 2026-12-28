"""Operating RTTY: what is received as text, sending text with two tones, and an invented band for the simulation.

The tones go through the data mode of the radio like those of FT8, so tx.py with all its protections decides
about every transmission. It ends when the text is over, or when the page that wrote it does not answer any more.
"""

import array
import asyncio
import collections
import logging
import random
import statistics
import time

from .baudot import BAUDS, LTRS, RATE, SHIFTS, Demodulator, Encoder, Modulator, clean, sound
from .hamlib import RigError
from .tasks import end

log = logging.getLogger("easyrig.rtty")
MODES = ("PKTLSB", "PKTUSB", "LSB", "USB")  # in which it can be sent
LOWER = ("PKTLSB", "LSB", "RTTY")  # here the higher tone is the lower frequency on the air
CHUNK, AHEAD = 640, 0.25
SQUELCH = 0.7  # quality below which nothing is written
KEEP, LONGEST = 6000, 1000  # characters that are kept, and that may wait for sending
PATIENCE, QUIET = 3, 30  # seconds without the page, and without a key being touched in direct typing
ALONE = 600  # seconds without anybody at the station, then the decoder stops
LOW, HIGH = 300, 3000  # Hz of the sound


def check_texts(raw):
    """The texts of a user for F1 to F8; empty: the usual one."""
    texts = []
    for entry in (raw.get("texts") or [])[:8]:
        name, text = " ".join(str(entry.get("name") or "").split())[:14], " ".join(str(entry.get("text") or "").split())[:300]
        plain = text
        for word in ("{MYCALL}", "{CALL}", "{RST}", "{NAME}", "{MYNAME}", "{MYQTH}", "{MYLOC}"):
            plain = plain.replace(word, "")
        if clean(plain) is None:
            raise ValueError("rtty_char")
        texts.append({"name": name, "text": text})
    return {"texts": texts}


def check_settings(raw):
    baud, shift, low = float(raw["baud"]), int(raw["shift"]), int(raw["low"])
    if baud not in BAUDS or shift not in SHIFTS or not LOW <= low <= HIGH - shift:
        raise ValueError("invalid")
    return {"baud": baud, "shift": shift, "low": low, "reverse": bool(raw.get("reverse")), "afc": bool(raw.get("afc"))}


def middle(offs):
    """What most of the measurements agree on; None in a pause, where they lie anywhere."""
    if len(offs) < 8:
        return None
    best = statistics.median(offs)
    return round(best) if sum(abs(x - best) < 5 for x in offs) * 2 > len(offs) else None


class Rtty:
    def __init__(self, config, sim, rig, audio, sender, changed, present, gain, measure):
        self.config, self.sim, self.rig, self.audio, self.sender, self.changed = config, sim, rig, audio, sender, changed
        self.present, self.gain, self.measure = present, gain, measure  # is anybody there? level for sending; read the recording level
        self.text, self.fresh, self.count = collections.deque(), [], 0  # [how many characters there were with these, sent by us?, characters]
        self._task = self._sending = self._who = None
        self._queue, self._cut, self._live, self._beat, self._touched = collections.deque(), False, False, 0.0, 0.0
        self._fine = (0, 0)  # after a click on a signal: how often it is still corrected, and until when
        c = config["rtty"]
        self.world = World(self.tones) if sim else None
        self.state = {"on": False, **{k: c[k] for k in ("baud", "shift", "reverse", "afc", "low")}, "mark": 0, "space": 0, "signal": False, "off": None, "sending": False, "live": False, "waiting": 0, "user": "", "note": ""}
        self._place()

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def tones(self):
        """(mark, space) in the sound: on the air mark is the higher one, in the lower sideband that turns round."""
        s = self.state
        low, high = s["low"], s["low"] + s["shift"]
        return (low, high) if (self.rig.state["mode"] in LOWER) != s["reverse"] else (high, low)

    def _place(self):
        mark, space = self.tones()
        self._put(mark=mark, space=space)

    def _keep(self):
        self.config["rtty"] = {k: self.state[k] for k in ("baud", "shift", "reverse", "afc", "low")}
        self.config.save()

    async def stop(self):
        self._cut = True
        await end(self._sending)
        await self._monitor(False)

    # -- commands -----------------------------------------------------------

    async def command(self, who, user, msg):
        """Returns an error word or ''."""
        kind, value = msg.get("cmd"), msg.get("value")
        if kind == "beat":
            if who is self._who:
                self._beat = time.monotonic()
            return ""
        try:
            return await getattr(self, "_do_" + str(kind))(who, user, value, msg) or ""
        except (AttributeError, ValueError, TypeError, KeyError):
            log.info("rtty command: %s", str(msg)[:200])
            return "invalid"

    async def _do_monitor(self, who, user, value, msg):
        await self._monitor(bool(value))

    async def _do_set(self, who, user, value, msg):
        """One or some of baud, shift, low, reverse, afc."""
        if self.state["sending"]:
            return "transmitting"
        new = {k: self.state[k] for k in ("baud", "shift", "reverse", "afc", "low")}
        new.update({k: v for k, v in value.items() if k in new})
        new["low"] = max(LOW, min(HIGH - int(new["shift"]), round(float(new["low"]))))
        self._fine = (3, time.monotonic() + 20) if msg.get("fine") else (0, 0)
        self._put(**check_settings(new))
        self._place()
        self._keep()

    async def _do_mode(self, who, user, value, msg):
        """To the data mode of the radio. What was just heard in its own RTTY mode stays in the same place."""
        modes, now = self.rig.caps["modes"] if self.rig.caps else [], self.rig.state["mode"]
        wanted = next((m for m in MODES if m in modes), None)
        if not wanted:
            return "rtty_mode"
        if now in ("RTTY", "RTTYR"):  # there the radio shows the frequency of mark
            mark = self.state["low"] if wanted in LOWER else -self.state["low"] - self.state["shift"]
            word = await self.rig.command({"cmd": "freq", "value": self.rig.state["freq"] + mark})
            if word:
                return word
        return await self.rig.command({"cmd": "mode", "value": wanted})

    async def _do_send(self, who, user, value, msg):
        """A text. live: more follows character by character until "over"."""
        text = clean(value or "")
        if text is None:
            return "rtty_char"
        live = msg.get("live") is True
        if not text and not live:
            return ""
        if self.state["sending"]:
            if who is not self._who:
                return "transmitting"
            if len(self._queue) + len(text) > LONGEST:
                return "rtty_long"
            self._queue += text
            self._touched = time.monotonic()
            self._put(waiting=len(self._queue))
            return ""
        if len(text) > LONGEST:
            return "rtty_long"
        if self._sending and not self._sending.done():
            return "transmitting"
        before = self.rig.state["levels"].get("RFPOWER")
        self._put(note="")
        word = await self.sender.press(self, user, data=MODES, power=self.config["tx"].get("rtty", 50))
        if word:
            return "rtty_mode" if word == "ft_mode" else word
        self._queue, self._cut, self._live, self._who = collections.deque(text), False, live, who
        self._beat = self._touched = time.monotonic()
        self._put(sending=True, live=live, user=user, waiting=len(text))
        self._sending = asyncio.ensure_future(self._transmit(before))

    async def _do_over(self, who, user, value, msg):
        """Direct typing: end when everything has been sent."""
        if who is self._who:
            self._live = False
            self._put(live=False)

    def cut(self):
        """Somebody or something else ended the transmission."""
        self._cut = True

    def gone(self, who):
        if who is self._who:
            self._cut = True

    # -- text -------------------------------------------------------------------

    def _write(self, sent, text):
        self.count += len(text)
        last = self.fresh[-1] if self.fresh else None
        if last and last[1] == sent:
            last[0], last[2] = self.count, last[2] + text
        else:
            self.fresh.append([self.count, sent, text])
        if self.text and self.text[-1][1] == sent and len(self.text[-1][2]) < 200:
            self.text[-1][0], self.text[-1][2] = self.count, self.text[-1][2] + text
        else:
            self.text.append([self.count, sent, text])
        while sum(len(t[2]) for t in self.text) > KEEP:
            self.text.popleft()
        self.changed.set()

    # -- receiving ------------------------------------------------------------

    async def _monitor(self, on):
        if on == self.state["on"]:
            return
        self._put(on=on, signal=False, off=None)
        if on:
            self._task = asyncio.ensure_future(self._listen())
            await self.measure()
        else:
            task, self._task = self._task, None
            await end(task)

    async def _listen(self):
        queue, s = self.audio.listen(), self.state
        machine, known, seen, held, looked, offs = None, None, time.monotonic(), "", 0.0, []
        try:
            while True:
                channels, data = await queue.get()
                if self.sim and not self.audio.scene:
                    self.audio.scene = self.world.scene
                now = time.monotonic()
                if self.present():
                    seen = now
                elif now - seen > ALONE:
                    asyncio.ensure_future(self._monitor(False))
                    return
                if self.sender.state["on"]:  # the radio may play what we send ourselves
                    machine = None
                    continue
                samples = array.array("h", data)
                if channels == 2:
                    samples = samples[self.rig.main_ear()::2]
                self._place()
                wanted = (s["mark"], s["space"], s["baud"])
                if not machine or known[2] != wanted[2] or abs(known[0] - wanted[0]) + abs(known[1] - wanted[1]) > 80:  # another signal: what is known about the old one does not count
                    machine, held = Demodulator(*wanted), ""
                    offs = []
                elif known != wanted:
                    machine.tune(*wanted[:2])
                    offs = []
                known = wanted
                for char, quality in machine.feed(samples):
                    if quality < SQUELCH:
                        held = (held + char)[-4:] if quality > 0.6 else ""  # the first characters of a signal, before it is sure
                    elif char not in "\r\0\7":
                        self._write(False, held.translate({13: None, 0: None, 7: None}) + char)
                        held = ""
                self._put(signal=machine.quality >= SQUELCH)
                off = machine.offset()
                offs = offs + [off] if off is not None else offs[1:]
                if now - looked < 0.4:
                    continue
                # A single value is off quite often, the middle one of ten is right to about one Hertz.
                looked, off, offs = now, middle(offs), []
                self._put(off=off)
                if off is None or abs(off) < 2:
                    continue
                times, until = self._fine
                if times and now < until:
                    self._fine = (times - 1, until)
                elif s["afc"]:
                    off = max(-3, min(3, off))  # follows slowly, somebody else beside it must not pull it away
                else:
                    continue
                self._put(low=max(LOW, min(HIGH - s["shift"], s["low"] + off)))
        finally:
            if self.world and self.audio.scene == self.world.scene:
                self.audio.scene = None
            await self.audio.leave(queue)

    # -- sending ------------------------------------------------------------------

    def _pieces(self):
        """The sound of the transmission, character by character as it is needed."""
        s = self.state
        encoder, wave = Encoder(), Modulator(s["mark"], s["space"], s["baud"])
        yield wave.steady(0.15)
        yield wave.code(LTRS) + wave.code(LTRS)
        while not self._cut:
            if self._queue:
                char = self._queue.popleft()
                self._write(True, char)
                self._put(waiting=len(self._queue))
                self._touched = time.monotonic()
                yield sum((wave.code(code) for code in encoder.codes(char)), array.array("h"))
            elif self._live and time.monotonic() - self._touched < QUIET:
                encoder.figures = False
                yield wave.code(LTRS)  # keeps the others in step
            else:
                break
        yield wave.steady(0.12)

    async def _transmit(self, before):
        loop, text = asyncio.get_running_loop(), []
        begun, sent, left, note = loop.time(), 0, array.array("h"), ""
        self._write(True, "\n")
        try:
            for piece in self._pieces():
                left += piece
                while len(left) >= CHUNK and not self._cut:
                    if time.monotonic() - self._beat > PATIENCE:
                        self._cut, note = True, "rtty_gone"  # whoever wrote it cannot stop it any more
                        break
                    gain = self.gain()
                    self.sender.audio(self, array.array("h", [int(v * gain) for v in left[:CHUNK]]).tobytes())
                    del left[:CHUNK]
                    sent += CHUNK
                    await asyncio.sleep(max(0, begun + sent / RATE - AHEAD - loop.time()))
                if self._cut:
                    break
            if not self._cut:
                self.sender.audio(self, array.array("h", [int(v * self.gain()) for v in left]).tobytes())
                sent += len(left)
                await asyncio.sleep(max(0, begun + sent / RATE + 0.15 - loop.time()))
            text = [t[2] for t in self.text if t[1]][-3:]
        except Exception:
            log.exception("sending")
        finally:
            whole = not self._cut
            await self.sender.release(self)
            self._queue.clear()
            self._who = None
            self._write(True, "\n")
            self._put(sending=False, live=False, waiting=0, user="", note=note)
            await self._power(before)
        if self.sim and whole:
            self.world.told("".join(text), self.state["low"])

    async def _power(self, before):
        """The power that was set before, it is only lower for RTTY."""
        now = self.rig.state["levels"].get("RFPOWER")
        if before is not None and now is not None and now < before - 0.005:
            try:
                await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": before})
            except (RigError, OSError, RuntimeError, AttributeError) as err:
                log.warning("power: %s", err)


# -- an invented band for the simulation -------------------------------------------

class World:
    """Stations that do not exist: one calls CQ, two talk, and whoever is called answers."""

    def __init__(self, tones):
        self.tones, self.rnd = tones, random.Random()
        a, b, c = ("%sQ%s" % (p, "".join(self.rnd.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(2))) for p in ("DL1", "SP9", "I2"))
        self.caller, self.turn, self.noise = a, {}, [self.rnd.gauss(0, 260) for _ in range(8009)]
        # Lower tone, strength, what is said in turn and the pause after it in seconds.
        self.places = [{"low": 2125, "db": 0.16, "says": ["RYRYRYRY CQ CQ CQ DE %s %s %s PSE K" % (a, a, a)], "pause": 9.0},
                       {"low": 900, "db": 0.07, "says": ["%s DE %s UR RST 599 599 NAME PAWEL PAWEL QTH POZNAN HW? K" % (c, b), "%s DE %s R R TNX PAWEL UR RST 589 589 NAME LUCA LUCA QTH MILANO BTU" % (b, c), "%s DE %s FB LUCA TNX QSO 73 SK" % (c, b)], "pause": 1.5},
                       {"low": 1480, "db": 0.03, "says": ["CQ TEST %s %s CQ" % (c, c)], "pause": 6.0}]
        for place in self.places:
            place.update(sound=array.array("h"), rest=int(self.rnd.uniform(0.2, 1.5) * RATE), at=0)

    def scene(self, begin, count):
        first = self.rnd.randrange(8009)
        out = [self.noise[(first + i * 7919) % 8009] for i in range(count)]
        mark, space = self.tones()
        lower, shift = mark < space, abs(mark - space)
        for place in list(self.places):
            if place["rest"] > 0:
                place["rest"] -= count
                continue
            while len(place["sound"]) < count and place["at"] >= 0:
                low, high = place["low"], place["low"] + 170
                text = "\n" + place["says"][place["at"] % len(place["says"])] + "\n"
                place["sound"] += sound(text, *((low, high) if lower else (high, low)), 45.45, 3)
                place["at"] += 1
                if place.get("once"):
                    place["at"] = -1
            piece, gain = place["sound"][:count], place["db"]
            del place["sound"][:count]
            out[:len(piece)] = [a + gain * b for a, b in zip(out, piece)]
            if len(place["sound"]) < count:
                place["sound"], place["rest"] = array.array("h"), int(place["pause"] * RATE)
                if place.get("once"):
                    self.places.remove(place)
        return array.array("h", [int(max(-32000, min(32000, v))) for v in out])

    def told(self, text, low):
        """Somebody hears us and answers where we are."""
        words = text.split()
        if "DE" not in words or words[-1:] == ["DE"]:
            return
        me = words[len(words) - 1 - words[::-1].index("DE") + 1]
        step = self.turn.get(me, 0)
        if "CQ" in words:
            step = 0
        elif not step and self.caller not in words:
            return
        him = self.caller
        says = ("%s DE %s %s %s KN" % (me, him, him, him), "%s DE %s GE OM TNX FER CALL UR RST 599 599 NAME JENS JENS QTH KIEL KIEL HW? BTU %s DE %s KN" % (me, him, me, him),
                "%s DE %s R R ALL OK TNX FER NICE QSO 73 ES GL %s DE %s SK" % (me, him, me, him))
        if "CQ" not in words and not step:
            step = 1
        if step < len(says):
            self.turn[me] = step + 1
            for place in self.places:
                if abs(place["low"] - low) < 200:
                    place["rest"] = max(place["rest"], 60 * RATE)  # he waits for us now
                    place["sound"] = array.array("h")
            self.places.append({"low": low, "db": 0.16, "says": [says[step]], "pause": 0, "once": True, "sound": array.array("h"), "rest": int(1.2 * RATE), "at": 0})
