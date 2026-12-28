"""Operating RTTY: what is received as text, sending text with two tones, and an invented band for the simulation. The rest is in textmode.py."""

import array
import random
import statistics
import time

from .baudot import BAUDS, LTRS, RATE, SHIFTS, Demodulator, Encoder, Modulator, clean, sound
from .textmode import HIGH, LOW, LOWER, MODES, TextMode
from . import textmode

SQUELCH = 0.7  # quality below which nothing is written


def check_texts(raw):
    return textmode.check_texts(raw, clean, "rtty_char")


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


class Rtty(TextMode):
    key, fields, wanted = "rtty", ("baud", "shift", "reverse", "afc", "low"), MODES
    clean = staticmethod(clean)

    def __init__(self, *args):
        super().__init__(*args)
        self._fine = (0, 0)  # after a click on a signal: how often it is still corrected, and until when
        self.world = World(self.tones) if self.sim else None
        self.state.update(mark=0, space=0)
        self._machine, self._known, self._held, self._looked, self._offs = None, None, "", 0.0, []
        self._placed()

    def tones(self):
        """(mark, space) in the sound: on the air mark is the higher one, in the lower sideband that turns round."""
        s = self.state
        low, high = s["low"], s["low"] + s["shift"]
        return (low, high) if (self.rig.state["mode"] in LOWER) != s["reverse"] else (high, low)

    def _placed(self):
        mark, space = self.tones()
        self._put(mark=mark, space=space)

    def _pause(self):
        self._machine = None

    def _told(self, text):
        self.world.told(text, self.state["low"])

    def check(self, new, msg):
        new["low"] = max(LOW, min(HIGH - int(new["shift"]), round(float(new["low"]))))
        self._fine = (3, time.monotonic() + 20) if msg.get("fine") else (0, 0)
        return check_settings(new)

    async def _do_mode(self, who, user, value, msg):
        """What was just heard in the radio's own RTTY mode stays in the same place."""
        modes = self.rig.caps["modes"] if self.rig.caps else []
        wanted = next((m for m in self.wanted if m in modes), None)
        if wanted and self.rig.state["mode"] in ("RTTY", "RTTYR"):  # there the radio shows the frequency of mark
            mark = self.state["low"] if wanted in LOWER else -self.state["low"] - self.state["shift"]
            word = await self.rig.command({"cmd": "freq", "value": self.rig.state["freq"] + mark})
            if word:
                return word
        return await super()._do_mode(who, user, value, msg)

    def _hear(self, samples, now):
        s = self.state
        wanted = (s["mark"], s["space"], s["baud"])
        if not self._machine or self._known[2] != wanted[2] or abs(self._known[0] - wanted[0]) + abs(self._known[1] - wanted[1]) > 80:  # another signal: what is known about the old one does not count
            self._machine, self._held = Demodulator(*wanted), ""
            self._offs = []
        elif self._known != wanted:
            self._machine.tune(*wanted[:2])
            self._offs = []
        self._known = wanted
        for char, quality in self._machine.feed(samples):
            if quality < SQUELCH:
                self._held = (self._held + char)[-4:] if quality > 0.6 else ""  # the first characters of a signal, before it is sure
            elif char not in "\r\0\7":
                self._write(False, self._held.translate({13: None, 0: None, 7: None}) + char)
                self._held = ""
        self._put(signal=self._machine.quality >= SQUELCH)
        off = self._machine.offset()
        self._offs = self._offs + [off] if off is not None else self._offs[1:]
        if now - self._looked < 0.4:
            return
        # A single value is off quite often, the middle one of ten is right to about one Hertz.
        self._looked, off, self._offs = now, middle(self._offs), []
        self._put(off=off)
        if off is None or abs(off) < 2:
            return
        times, until = self._fine
        if times and now < until:
            self._fine = (times - 1, until)
        elif s["afc"]:
            off = max(-3, min(3, off))  # follows slowly, somebody else beside it must not pull it away
        else:
            return
        self._put(low=max(LOW, min(HIGH - s["shift"], s["low"] + off)))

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
            elif self._live and time.monotonic() - self._touched < textmode.QUIET:
                encoder.figures = False
                yield wave.code(LTRS)  # keeps the others in step
            else:
                break
        yield wave.steady(0.12)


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
