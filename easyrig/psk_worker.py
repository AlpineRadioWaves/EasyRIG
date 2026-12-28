"""Reads all PSK signals in the sound at once, in a process of its own so that nothing else has to wait.

In: frames of one letter, the length (4 bytes) and the data; "A" sound (16 bit, 16000 per second), "M" the mode.
Out: a line of JSON with all signals whenever something is new.
"""

import array
import cmath
import json
import math
import struct
import sys
import time

from .pskcode import MODES, RATE, Demodulator
from .psktext import Reader

LOW, HIGH, MOST = 250, 2950, 24
SIZE = 2048  # points of the spectrum, at half the rate
SURE, WEAK = 0.45, 0.3
_wheels = {}


def fft(x):
    n = len(x)
    if n == 1:
        return x
    even, odd = fft(x[::2]), fft(x[1::2])
    wheel = _wheels.get(n)
    if not wheel:
        wheel = _wheels[n] = [cmath.exp(-2j * math.pi * k / n) for k in range(n // 2)]
    odd = [a * b for a, b in zip(odd, wheel)]
    return [a + b for a, b in zip(even, odd)] + [a - b for a, b in zip(even, odd)]


class Signal:
    def __init__(self, number, hz, mode):
        self.number, self.machine, self.reader = number, Demodulator(hz, mode), Reader()
        self.text, self.age, self.silent, self.letters, self.wrong = "", 0.0, 0.0, 0, 0


class Browser:
    def __init__(self, mode="BPSK31", reverse=False):
        self.window = [0.5 - 0.5 * math.cos(2 * math.pi * i / SIZE) for i in range(SIZE)]
        self.number, self.new, self.most = 0, False, MOST
        self.choose(mode, reverse)

    def choose(self, mode, reverse=False):
        self.mode, self.reverse, self.baud = mode, reverse, MODES[mode][0]
        self.signals, self.half, self.mean, self.refused, self.time, self.kept = [], [], None, [], 0.0, []
        self.new = True

    def feed(self, samples):
        self.time += len(samples) / RATE
        for s in self.signals:
            self._read(s, samples)
        self.half += [a + b for a, b in zip(samples[::2], samples[1::2])]
        if len(self.half) >= SIZE * 2:  # twice a second
            self._look()
            self.half = []
            self._sort()

    def _read(self, s, samples):
        s.age += len(samples) / RATE
        s.silent = 0.0 if s.machine.quality > SURE else s.silent + len(samples) / RATE
        text = "".join(s.reader.feed(byte) for byte, quality in s.machine.feed(samples) if quality > SURE)
        if text:
            s.letters += len(text)
            s.text = " ".join((s.text + text).split(" ")).replace("\n", " ")[-90:]
            self.new = True

    def _look(self):
        """The spectrum, averaged over some seconds."""
        power = [abs(v) ** 2 for v in fft([a * w for a, w in zip(self.half[-SIZE:], self.window)])[:SIZE // 2]]
        self.mean = power if not self.mean else [m + (p - m) * 0.2 for m, p in zip(self.mean, power)]

    def candidates(self):
        """Where the power is, in Hertz, the strongest first."""
        step = RATE / 2 / SIZE
        half = max(2, round(self.baud * 0.6 / step))
        first, last, mean = int(LOW / step), int(HIGH / step), self.mean
        total = sum(mean[first - half:first + half + 1])
        wide = {}
        for i in range(first, last):
            wide[i] = total
            total += mean[i + half + 1] - mean[i - half]
        floor = sorted(wide.values())[len(wide) // 3]
        found = []
        for i in sorted(wide, key=wide.get, reverse=True):
            if wide[i] < 2.5 * floor or len(found) >= MOST:
                break
            if all(abs(i - j) > 1.9 * half for j in found):
                found.append(i)
        out = []
        for i in found:
            around = range(max(1, i - half), i + half + 1)
            weight = [max(0.0, mean[k] - floor / (2 * half + 1)) for k in around]
            if sum(weight):
                hz = sum(k * w for k, w in zip(around, weight)) / sum(weight) * step
                if all(abs(hz - o) > 0.9 * self.baud for o in out):  # not the edge of a stronger one
                    out.append(hz)
        return out

    def _shadow(self, s):
        """The same signal once more: at the same place, or the edge of a strong one beside it."""
        for o in self.signals:
            apart = abs(o.machine.freq - s.machine.freq)
            if o is not s and (apart < self.baud and (o.machine.energy, -o.number) > (s.machine.energy, -s.number) or apart < 2.2 * self.baud and o.machine.energy > (1.5 if s.text[-6:] == o.text[-6:] else 12) * s.machine.energy):
                return True
        return False

    def _sort(self):
        """New signals begin, those that ended or are none go."""
        near = self.baud * 0.7
        for s in list(self.signals):
            off = s.machine.offset()
            if off is not None and abs(off) > 0.02 * self.baud:
                s.machine.tune(s.machine.freq + off)
            twin = self._shadow(s)
            if twin or s.silent > (25 if s.letters > 3 else 4) or (s.age > 12 and not s.letters):
                self.signals.remove(s)
                if s.letters > 3 and not twin:
                    self.kept.append((self.time, s))
                else:
                    self.refused.append((self.time, s.machine.freq))
                self.new = True
        self.refused = [(t, hz) for t, hz in self.refused if self.time - t < 8]
        self.kept = [(t, s) for t, s in self.kept if self.time - t < 60][-MOST:]
        if self.time < 2:
            return
        found = self.candidates()
        for s in self.signals:  # half the speed beside looks right to the decoder, but it reads nonsense
            middle = min(found, key=lambda hz: abs(hz - s.machine.freq), default=0)
            s.wrong = s.wrong + 1 if 0.3 * self.baud < abs(middle - s.machine.freq) < 0.8 * self.baud else 0
            if s.wrong > 4:
                s.machine, s.reader, s.text, s.letters, s.wrong, self.new = Demodulator(middle, self.mode, self.reverse), Reader(), "", 0, 0, True
        for hz in found:
            if len(self.signals) >= self.most:
                break
            if any(abs(s.machine.freq - hz) < near for s in self.signals) or any(abs(r - hz) < near / 2 for _, r in self.refused):
                continue
            old = next((k for k in self.kept if abs(k[1].machine.freq - hz) < near), None)
            if old:  # the same station again, or the other one of a QSO
                self.kept.remove(old)
                old[1].silent = 0.0
                old[1].machine = Demodulator(hz, self.mode, self.reverse)
                self.signals.append(old[1])
                continue
            self.number += 1
            s = Signal(self.number, hz, self.mode)
            s.machine = Demodulator(hz, self.mode, self.reverse)
            self.signals.append(s)

    def report(self):
        """[[number, Hertz, heard just now?, text]], lowest first; None if nothing is new."""
        if not self.new:
            return None
        self.new = False
        rows = [(s, True) for s in self.signals if s.letters > 3] + [(s, False) for _, s in self.kept]
        return [[s.number, round(s.machine.freq), now, s.text.strip()] for s, now in sorted(rows, key=lambda r: r[0].machine.freq)]


def main():
    read, browser, last, busy, since = sys.stdin.buffer.read, Browser(), 0.0, 0.0, 0.0
    while True:
        head = read(5)
        if len(head) < 5:
            return
        kind, size = struct.unpack("<cI", head)
        data = read(size)
        if kind == b"M":
            browser.choose(**json.loads(data))
            last = busy = since = 0.0
        else:
            begun = time.monotonic()
            browser.feed(array.array("h", data))
            busy += time.monotonic() - begun
            if browser.time - since > 5:  # a slow computer reads fewer signals, but never falls behind
                load, busy, since = busy / (browser.time - since), 0.0, browser.time
                if load > 0.8:
                    browser.most = max(4, len(browser.signals) - 3)
                    del browser.signals[browser.most:]
                elif load < 0.5:
                    browser.most = min(MOST, browser.most + 1)
        if kind == b"M" or browser.time - last > 0.5:
            last, rows = browser.time, browser.report()
            if rows is not None:
                print(json.dumps(rows), flush=True)


if __name__ == "__main__":
    main()
