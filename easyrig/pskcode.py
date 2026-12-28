"""PSK31 and its relatives as sound: text to phase changes and phase changes to text.

One tone, whose phase changes with every step. BPSK: 180 degrees is a 0, no change a 1. QPSK: four changes that carry
each bit twice, so that errors can be corrected. Frequent letters have short codes, two zeros end each of them.
The mapping of QPSK follows fldigi (GPL 3), so that both understand each other.
"""

import array
import cmath
import collections
import math
import operator

RATE = 16000
MODES = {"BPSK31": (31.25, 1), "BPSK63": (62.5, 1), "BPSK125": (125, 1), "QPSK31": (31.25, 2), "QPSK63": (62.5, 2)}  # steps per second, bits
CODES = [int(x, 16) for x in (
    "2ab 2db 2ed 377 2eb 35f 2ef 2fd 2ff ef 1d 36f 2dd 1f 375 3ab 2f7 2f5 3ad 3af 35b 36b 36d 357 37b 37d 3b7 355 35d 3bb 2fb 37f "
    "1 1ff 15f 1f5 1db 2d5 2bb 17f fb f7 16f 1df 75 35 57 1af b7 bd ed ff 177 15b 16b 1ad 1ab 1b7 f5 1bd 1ed 55 1d7 2af "
    "2bd 7d eb ad b5 77 db fd 155 7f 1fd 17d d7 bb dd ab d5 1dd af 6f 6d 157 1b5 15d 175 17b 2ad 1f7 1ef 1fb 2bf 16d "
    "2df b 5f 2f 2d 3 3d 5b 2b d 1eb bf 1b 3b f 7 3f 1bf 15 17 5 37 7b 6b df 5d 1d5 2b7 1bb 2b5 2d7 3b5").split()]
_n = 0x3bd  # above 127 simply the next numbers without two zeros in a row that end with 1
while len(CODES) < 256:
    if _n & 1 and "00" not in bin(_n):
        CODES.append(_n)
    _n += 1
BYTES = {code: i for i, code in enumerate(CODES)}
POLY = (0x17, 0x19)  # what becomes of the last five bits in QPSK
PAIRS = [sum((bin(p & i).count("1") & 1) << k for k, p in enumerate(POLY)) for i in range(32)]
QUARTER = (1, 1j, -1, -1j)


def encode(text):
    """Bytes for sending. Letters beyond ASCII as in Western Europe, others cannot be sent."""
    return text.encode("latin-1", "strict")


def bits(byte):
    return bin(CODES[byte])[2:] + "00"


class Modulator:
    """The change from one phase to the next is as soft as it can be, that keeps the signal narrow."""

    def __init__(self, freq, mode, reverse=False):
        baud, self.order = MODES[mode]
        self.freq, self.reverse, self.length = freq, reverse, int(RATE / baud)
        self.shape = [0.5 + 0.5 * math.cos(math.pi * i / self.length) for i in range(self.length)]
        self.now, self.phase, self.last = 1 + 0j, 0.0, 0

    def _step(self, change):
        """One step with this change of the phase; 0 lets the signal fade out."""
        old = self.now
        new = self.now = (old or 1 + 0j) * change
        w, begun = 2 * math.pi * self.freq / RATE, self.phase
        self.phase = (begun + w * self.length) % (2 * math.pi)
        a, b, c, d, cos, sin = old.real, old.imag, new.real, new.imag, math.cos, math.sin
        return array.array("h", [int(32000 * ((a * s + c * (1 - s)) * cos(begun + w * i) - (b * s + d * (1 - s)) * sin(begun + w * i))) for i, s in enumerate(self.shape)])

    def bit(self, value):
        if self.order == 1:
            return self._step(1 if value else -1)
        self.last = (self.last << 1 | value) & 31
        turn = 2 + PAIRS[self.last]  # 180 degrees and so many quarters more
        return self._step(QUARTER[(-turn if self.reverse else turn) & 3])

    def byte(self, value):
        return sum((self.bit(int(b)) for b in bits(value)), array.array("h"))

    def begin(self, seconds=1.0):
        """Reversals, so that others can tune in. Comes up softly."""
        self.now = 0j
        out = self._step(1)
        for _ in range(int(seconds * RATE / self.length)):
            out += self.bit(0)
        return out

    def end(self):
        """A steady tone, or zeros in QPSK until everybody has the last letter, then down softly."""
        out = array.array("h")
        for _ in range(int(0.75 * RATE / self.length) if self.order == 1 else 70):
            out += self._step(1) if self.order == 1 else self.bit(0)
        return out + self._step(0)


def sound(text, freq, mode, reverse=False):
    wave = Modulator(freq, mode, reverse)
    return wave.begin() + sum((wave.byte(b) for b in encode(text)), array.array("h")) + wave.end()


class Viterbi:
    """The most likely bits behind the pairs of QPSK."""

    DEPTH = 24

    def __init__(self):
        self.score, self.ways = [0.0] * 16, collections.deque(maxlen=self.DEPTH + 8)
        self.fresh = 0

    def feed(self, likes):
        """likes: how much the step looked like pair 0, 1, 2 and 3. Returns the bits that are certain by now."""
        score, new, way = self.score, [0.0] * 16, 0
        for state in range(16):  # the last four bits
            one, two = state >> 1, state >> 1 | 8
            a, b = score[one] + likes[PAIRS[one << 1 | state & 1]], score[two] + likes[PAIRS[two << 1 | state & 1]]
            if b > a:
                new[state], way = b, way | 1 << state
            else:
                new[state] = a
        top = max(new)
        self.score = [v - top for v in new]
        self.ways.append(way)
        self.fresh += 1
        if len(self.ways) < self.ways.maxlen or self.fresh < 8:
            return []
        self.fresh, state, out = 0, self.score.index(max(self.score)), []
        for i in range(len(self.ways) - 1, -1, -1):
            if i < 8:
                out.append(state & 1)
            state = state >> 1 | (self.ways[i] >> state & 1) << 3
        return out[::-1]


class Demodulator:
    """Reads one signal. Follows small errors of the frequency by itself, up to a quarter (QPSK: an eighth) of the speed."""

    def __init__(self, freq, mode, reverse=False):
        self.baud, self.order = MODES[mode]
        self.reverse, length = reverse, int(RATE / self.baud)
        self.hop, self.width = length // 8, length // 2  # eight looks per step
        self.window = [0.5 - 0.5 * math.cos(2 * math.pi * (i + 0.5) / self.width) for i in range(self.width)]
        self.taps = [0.5 + 0.5 * math.cos(math.pi * k / 5.2) if abs(k) < 5.2 else 0.0 for k in range(-5, 6)]
        self.rest, self.turn = array.array("h"), 1 + 0j
        self.track = collections.deque([0j] * 11, maxlen=11)
        self.clock, self.energy, self.count, self.next = 0j, 1.0, 0, 0
        self.wheel = [cmath.exp(-2j * math.pi * k / 8) for k in range(8)]
        self.before, self.lean, self.quick, self.quality, self.shift = 0j, 0j, 0j, 0.0, 0
        self.steps = collections.deque(maxlen=32)  # for the picture: the last changes of phase
        self.viterbi = Viterbi() if self.order == 2 else None
        self.tune(freq)

    def tune(self, freq):
        self.freq, w = freq, 2 * math.pi * freq / RATE
        self.cos = [a * math.cos(w * i) for i, a in enumerate(self.window)]
        self.sin = [a * math.sin(w * i) for i, a in enumerate(self.window)]
        self.advance = cmath.exp(-1j * w * self.hop)
        self.lean = complex(abs(self.lean), 0)

    def feed(self, samples):
        """Returns [(byte, quality)]; quality is near 0 in noise and near 1 with a clean signal."""
        data, out, mul, taps, track = self.rest + samples, [], operator.mul, self.taps, self.track
        hop, width, cos, sin, wheel = self.hop, self.width, self.cos, self.sin, self.wheel
        at = 0
        while at + width <= len(data):
            piece = data[at:at + width]
            at += hop
            track.append(complex(sum(map(mul, piece, cos)), -sum(map(mul, piece, sin))) * self.turn)
            self.turn *= self.advance
            y = sum(map(mul, track, taps))
            power = y.real * y.real + y.imag * y.imag
            self.clock += (power * wheel[self.count & 7] - self.clock) * 0.008
            self.energy += (power - self.energy) * 0.008
            if self.count == self.next:
                self.next += 8
                self._symbol(y, out)
                if abs(self.clock) > 0.06 * self.energy:
                    best = (-cmath.phase(self.clock) / (2 * math.pi) * 8 - self.next) % 8
                    self.next += 1 if 0.8 < best < 4 else -1 if 4 <= best < 7.2 else 0
            self.count += 1
        self.turn /= abs(self.turn)
        self.rest = data[at:]
        return out

    def _symbol(self, y, out):
        step, self.before = y * self.before.conjugate(), y
        size = abs(step)
        if not size:
            return
        step /= size
        turned = step * step if self.order == 1 else (step * step) ** 2
        self.lean += (turned - self.lean) * 0.05
        self.quick += (turned - self.quick) * 0.15
        self.quality = min(abs(self.lean), abs(self.quick) + 0.12)  # the quick one notices sooner that the signal is over
        step *= cmath.exp(-1j * cmath.phase(self.lean) / (2 * self.order))
        self.steps.append(step)
        if self.order == 1:
            self._bit(step.real > 0, out)
            return
        if self.reverse:
            step = step.conjugate()
        # The pairs 0, 1, 2 and 3 turn by 180, 270, 0 and 90 degrees.
        for bit in self.viterbi.feed((-step.real, -step.imag, step.real, step.imag)):
            self._bit(bit, out)

    def _bit(self, bit, out):
        self.shift = (self.shift << 1 | bool(bit)) & 0xFFFF
        if not self.shift & 3:
            byte = BYTES.get(self.shift >> 2)
            self.shift = 0
            if byte is not None:
                out.append((byte, self.quality))

    def offset(self):
        """How many Hertz the signal lies beside, None without a signal."""
        return cmath.phase(self.lean) / (2 * self.order) * self.baud / (2 * math.pi) if self.quality > 0.5 else None
