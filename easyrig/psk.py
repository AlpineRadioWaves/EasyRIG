"""Operating PSK31 and its relatives: one signal to work with, a list of all others, and an invented band for the simulation.

The rest is in textmode.py, the signal itself in pskcode.py.
"""

import array
import asyncio
import base64
import json
import logging
import random
import struct
import sys
import time
from pathlib import Path

from . import textmode
from .pskcode import MODES, RATE, Demodulator, Modulator, encode
from .psktext import Reader, clean
from .rtty import World
from .tasks import end
from .textmode import HIGH, LOW, LOWER, TextMode

log = logging.getLogger("easyrig.psk")
SQUELCH = 0.45  # noise stays below 0.35
SOUND = 300  # characters that can be practised at once


def check_texts(raw):
    return textmode.check_texts(raw, clean, "psk_char")


def check_settings(raw):
    mode, hz = raw["mode"], int(raw["hz"])
    if mode not in MODES or not LOW <= hz <= HIGH:
        raise ValueError("invalid")
    return {"mode": mode, "hz": hz, "afc": bool(raw.get("afc"))}


def practice(text, hz, mode):
    """The sound of a text for the loudspeaker of the page, and when each character is over in seconds."""
    wave, ends = Modulator(hz, mode), []
    out = wave.begin(0.3)
    for char in text:
        for byte in encode(char):
            out += wave.byte(byte)
        ends.append(round(len(out) / RATE, 2))
    out += wave.end()
    data = array.array("h", [int(v * 0.3) for v in out[::2]])  # 8000 per second are enough
    if sys.byteorder == "big":
        data.byteswap()
    data = data.tobytes()
    head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1, RATE // 2, RATE, 2, 16, b"data", len(data))
    return {"wav": base64.b64encode(head + data).decode(), "ends": ends, "text": text}


class Psk(TextMode):
    key, fields, wanted = "psk", ("mode", "hz", "afc"), ("PKTUSB", "PKTLSB", "USB", "LSB")
    clean = staticmethod(clean)

    def __init__(self, *args):
        super().__init__(*args)
        self.world = Band(lambda: self.state["mode"]) if self.sim else None
        self.phases, self.signals, self.signals_new = [], [], False  # for the page: the last changes of phase, and the list
        self._machine, self._known, self._reader, self._looked = None, None, Reader(), 0.0
        self._helper = None

    def reverse(self):
        """QPSK sounds different in the lower sideband, there the phase turns the other way."""
        return self.rig.state["mode"] in LOWER

    def check(self, new, msg):
        new["hz"] = max(LOW, min(HIGH, round(float(new["hz"]))))
        return check_settings(new)

    def _pause(self):
        self._machine = None
        self._put(signal=False, off=None)

    def _told(self, text):
        self.world.told(text.upper(), self.state["hz"])

    # -- receiving ------------------------------------------------------------

    async def _monitor(self, on):
        if on and not self.state["on"]:
            self._helper = asyncio.ensure_future(self._browse())
        elif not on:
            helper, self._helper = self._helper, None
            await end(helper)
        await super()._monitor(on)

    def _hear(self, samples, now):
        s = self.state
        wanted = (s["hz"], s["mode"], self.reverse())
        if not self._machine or self._known[1:] != wanted[1:] or abs(self._known[0] - s["hz"]) > 3:
            self._machine, self._reader = Demodulator(*wanted), Reader()
            self._known = wanted
        machine = self._machine
        text = "".join(self._reader.feed(byte) for byte, quality in machine.feed(samples) if quality > SQUELCH)
        if text:
            self._write(False, text)
        if now - self._looked < 0.25:
            return
        self._looked, signal, off = now, machine.quality > SQUELCH, machine.offset()
        beside = machine.freq + off - s["hz"] if off is not None else None
        self._put(signal=signal, off=round(beside) if signal and beside is not None else None)
        self.phases, machine.steps = [[round(p.real, 2), round(p.imag, 2)] for p in machine.steps], type(machine.steps)(maxlen=32)
        self.changed.set()
        if signal and s["afc"] and beside is not None and abs(beside) >= 1:
            machine.tune(machine.freq + max(-1, min(1, off)))
            hz = max(LOW, min(HIGH, round(machine.freq)))
            self._known = (hz, *self._known[1:])
            self._put(hz=hz)

    async def _browse(self):
        """The list of all signals comes from a process of its own."""
        queue, proc, reader = self.audio.listen(), None, None
        try:
            proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.psk_worker", cwd=str(Path(__file__).parent.parent),
                                                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            reader, told = asyncio.ensure_future(self._collect(proc.stdout)), None
            while proc.returncode is None:
                channels, data = await queue.get()
                if self.sender.state["on"]:
                    continue
                if channels == 2:
                    data = array.array("h", data)[self.rig.main_ear()::2].tobytes()
                now = {"mode": self.state["mode"], "reverse": self.reverse()}
                if now != told:
                    told, order = now, json.dumps(now).encode()
                    proc.stdin.write(struct.pack("<cI", b"M", len(order)) + order)
                if proc.stdin.transport.get_write_buffer_size() < 200_000:  # it does not keep up: better a gap than a delay
                    proc.stdin.write(struct.pack("<cI", b"A", len(data)) + data)
        except (OSError, RuntimeError) as err:
            log.warning("list of signals: %s", err)
        finally:
            await self.audio.leave(queue)
            await end(reader)
            if proc and proc.returncode is None:
                proc.kill()
                await proc.wait()
            self.signals, self.signals_new = [], True
            self.changed.set()

    async def _collect(self, lines):
        while True:
            line = await lines.readline()
            if not line:
                return
            self.signals, self.signals_new = json.loads(line), True
            self.changed.set()

    # -- sending ------------------------------------------------------------------

    def _pieces(self):
        s = self.state
        wave = Modulator(s["hz"], s["mode"], self.reverse())
        yield wave.begin()
        while not self._cut:
            if self._queue:
                char = self._queue.popleft()
                self._write(True, char)
                self._put(waiting=len(self._queue))
                self._touched = time.monotonic()
                for byte in encode(char):
                    yield wave.byte(byte)
            elif self._live and time.monotonic() - self._touched < textmode.QUIET:
                yield wave.bit(0)  # keeps the others in step
            else:
                break
        yield wave.end()


# -- an invented band for the simulation -------------------------------------------

class Band(World):
    """Like the one of RTTY, but with more stations, as it is usual for PSK."""

    def __init__(self, mode):
        super().__init__(lambda: (0, 1))
        self.mode, r = mode, random.Random()

        def call(prefix):
            return "%sQ%s" % (prefix, "".join(r.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(2)))
        a, b, c, d, e, f = (call(p) for p in ("DL1", "SP9", "I2", "G4", "EA3", "OH2"))
        self.caller = a
        self.places = [{"low": 1000, "db": 0.14, "says": ["CQ CQ CQ de %s %s %s pse k" % (a, a, a)], "pause": 8.0},
                       {"low": 640, "db": 0.07, "says": ["%s de %s Tnx fer call. Ur rst 599 599. Name Pawel, qth Poznan. Btu %s de %s kn" % (c, b, c, b), "%s de %s R R tnx Pawel. Ur rst 589. Name Luca, qth Milano. Btu kn" % (b, c)], "pause": 2.0},
                       {"low": 1420, "db": 0.03, "says": ["CQ CQ de %s %s k" % (d, d)], "pause": 5.0},
                       {"low": 1835, "db": 0.05, "says": ["CQ CQ CQ de %s %s %s, qth Barcelona, pse k" % (e, e, e)], "pause": 6.0},
                       {"low": 2210, "db": 0.02, "says": ["%s de %s Grüße aus Helsinki, 73 es gl sk" % (a, f), "QRZ? de %s k" % f], "pause": 9.0}]
        for place in self.places:
            place.update(rest=int(r.uniform(0.2, 3) * RATE), at=0)

    def scene(self, begin, count):
        first = self.rnd.randrange(8009)
        out = [self.noise[(first + i * 7919) % 8009] for i in range(count)]
        for place in list(self.places):
            if place["rest"] > 0:
                place["rest"] -= count
                continue
            if not place.get("wave"):  # the next text, made piece by piece
                place["wave"] = self._wave(place, place["says"][place["at"] % len(place["says"])])
                place["at"], place["sound"] = place["at"] + 1, array.array("h")
            over = False
            while len(place["sound"]) < count and not over:
                piece = next(place["wave"], None)
                over = piece is None
                place["sound"] += piece or array.array("h")
            piece, gain = place["sound"][:count], place["db"]
            del place["sound"][:count]
            out[:len(piece)] = [a + gain * b for a, b in zip(out, piece)]
            if over:
                place["wave"], place["rest"] = None, int(place["pause"] * RATE)
                if place.get("once"):
                    self.places.remove(place)
        return array.array("h", [int(max(-32000, min(32000, v))) for v in out])

    def _wave(self, place, text):
        wave = Modulator(place["low"], self.mode())
        yield wave.begin()
        for byte in encode(text + "\n"):
            yield wave.byte(byte)
        yield wave.end()

    def told(self, text, low):
        before = len(self.places)
        super().told(text, low)
        for place in self.places:
            if abs(place["low"] - low) < 200:
                place["wave"] = None
        for place in self.places[before:]:  # his answer
            place["says"] = [" ".join(w if any(c.isdigit() for c in w) else w.capitalize() if w in ("NAME", "JENS", "QTH", "KIEL") else w.lower() for w in s.split()) for s in place["says"]]
