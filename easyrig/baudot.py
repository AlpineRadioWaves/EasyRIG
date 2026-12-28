"""RTTY as sound: text to tones and tones to text.

Mark and space are two tones. A character is a start bit (space), five bits and one and a half stop bits (mark).
Which of the two tones is the lower one depends on the sideband: on the air mark is always the higher frequency.
"""

import array
import collections
import itertools
import math
import operator
import unicodedata

RATE = 16000
BAUDS, SHIFTS = (45.45, 50, 75), (170, 200, 425, 450, 850)
# The five bits as a number, first bit lowest. Figures as radio amateurs use them.
LETTERS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\x0eMXV\x0f"
FIGURES = "\x003\n- \x0787\r$4',!:(5\")2#6019?&\x0e./;\x0f"
FIGS, LTRS, SPACE = 27, 31, 4
SAME = {"=": "-", "+": "&", "@": " AT ", "–": "-", "—": "-", "’": "'", "„": '"', "“": '"', "”": '"', "Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS", "\t": " ", "<": "(", ">": ")", "%": " PCT "}
KNOWN = set(LETTERS + FIGURES) - set("\0\x07\x0e\x0f\r")


class Encoder:
    """Characters to codes, with the shifts. After a space many receivers go back to letters, so the shift is sent again."""

    def __init__(self):
        self.figures = None

    def codes(self, char):
        if char == "\n":
            self.figures = False
            return [8, 2, LTRS]  # carriage return, line feed
        if char == " ":
            self.figures = None if self.figures else self.figures
            return [SPACE]
        table, shift = (LETTERS, LTRS) if char in LETTERS else (FIGURES, FIGS)
        out = [] if self.figures == (shift == FIGS) else [shift]
        self.figures = shift == FIGS
        return out + [table.index(char)]


class Modulator:
    """Sound without a jump in phase; changes from one tone to the other take a quarter of a bit, that keeps the signal narrow."""

    def __init__(self, mark, space, baud, stops=1.5):
        self.tones, self.bit, self.stops, self.phase, self.owed, self.last = (space, mark), RATE / baud, stops, 0.0, 0.0, 1

    def _bit(self, value, length=1.0):
        self.owed += self.bit * length
        count = int(self.owed)
        self.owed -= count
        before, now = (2 * math.pi * self.tones[v] / RATE for v in (self.last, value))
        self.last = value
        ramp = int(self.bit / 4) if before != now else 0
        steps = [now + (before - now) * (0.5 + 0.5 * math.cos(math.pi * (i + 0.5) / ramp)) for i in range(ramp)] + [now] * (count - ramp)
        track = list(itertools.accumulate(itertools.chain([self.phase], steps)))
        self.phase = track[-1] % (2 * math.pi)
        return track[1:]

    def code(self, code):
        """One character."""
        track = self._bit(0)
        for i in range(5):
            track += self._bit(code >> i & 1)
        track += self._bit(1, self.stops)
        return array.array("h", [int(32000 * math.sin(p)) for p in track])

    def steady(self, seconds):
        """Only the mark tone."""
        return array.array("h", [int(32000 * math.sin(p)) for p in self._bit(1, seconds * RATE / self.bit)])


HOP = 8  # samples


class Demodulator:
    """Tones to text. The strength of both tones over the length of a bit decides, fading of one of them is balanced."""

    def __init__(self, mark, space, baud):
        self.baud, self.length = baud, RATE / baud / HOP  # of a bit, in hops
        self.rest, self.clock = array.array("h"), 0
        self.sums = [0.0] * 4
        self.track = collections.deque([(0.0,) * 4] * 200, maxlen=200)  # running sums
        self.values, self.first = [], 0  # decision for every hop, and the number of the first
        self.high, self.noise, self.figures = [1.0, 1.0], [1.0, 1.0], False
        self.looked, self.quality, self.before, self.offsets = 0, 0.0, 0.0, 0.0
        self.tune(mark, space)

    def tune(self, mark, space):
        """The tables begin again after a second, so whole Hertz fit in."""
        self.mark, self.space = round(mark), round(space)
        self.tables = []
        for hertz in (self.mark, self.space):
            for wave in (math.cos, math.sin):
                turn = [wave(2 * math.pi * (hertz * i % RATE) / RATE) for i in range(RATE)]
                self.tables.append([turn[i:i + HOP] for i in range(0, RATE, HOP)])

    def feed(self, samples):
        """Returns [(character, quality)]; quality is about 0.5 in noise and near 1 with a clean signal."""
        data, mul = self.rest + samples, operator.mul
        n, (mc, ms, sc, ss), track, width = self.clock, self.tables, self.track, int(self.length + 0.5)
        a, b, c, d = self.sums
        size = len(data) // HOP * HOP
        for at in range(0, size, HOP):
            piece = data[at:at + HOP]
            a += sum(map(mul, piece, mc[n]))
            b += sum(map(mul, piece, ms[n]))
            c += sum(map(mul, piece, sc[n]))
            d += sum(map(mul, piece, ss[n]))
            n += 1
            if n == RATE // HOP:
                n = 0
            track.append((a, b, c, d))
            old = track[-1 - width]
            self._decide(math.hypot(a - old[0], b - old[1]), math.hypot(c - old[2], d - old[3]))
        self.clock, self.rest, self.sums = n, data[size:], [a, b, c, d]
        if max(map(abs, self.sums)) > 1e12:  # stay exact
            self.sums = [0.0] * 4
            self.track = collections.deque([tuple(x - y for x, y in zip(t, (a, b, c, d))) for t in track], maxlen=200)
        return self._read()

    def _decide(self, mark, space):
        """How much the bit that ends now is mark (positive) or space, whatever the difference in strength of the two tones."""
        high, noise = self.high, self.noise
        for i, v in ((0, mark), (1, space)):
            high[i] += (v - high[i]) * (0.05 if v > high[i] else 0.0012)  # fast up, slowly down within some characters
            noise[i] += (v - noise[i]) * (0.05 if v < noise[i] else 0.0008)
        floor = min(noise)
        m, s = max(0.0, high[0] - floor), max(0.0, high[1] - floor)
        x, y = max(0.0, min(mark, high[0]) - floor), max(0.0, min(space, high[1]) - floor)
        self.values.append((x * m - y * s - 0.25 * (m * m - s * s), abs(mark * mark - space * space) / (mark * mark + space * space + 1e-9)))

    def _read(self):
        """Find characters. A whole frame has to fit: start bit, five bits that are clearly the one or the other, stop bit."""
        out, values, bit = [], self.values, self.length
        reach = [int(bit * (k + 1) + 0.5) for k in range(7)]  # where the sums over the bits end, seen from the beginning of the start bit

        def fit(at):
            v = [values[at + r][0] for r in reach]
            return (sum(map(abs, v[1:6])) - v[0] + v[6]) if v[0] < 0 < v[6] else -1.0
        end, slack = len(values) - reach[6] - int(bit) - 2, int(0.6 * bit)
        at = self.looked
        while at < end:
            if not (values[at + reach[0]][0] < 0 < values[at + reach[6]][0]) or values[at][0] < 0:
                at += 1
                continue
            # Somewhere near it fits best; if it gets better all the time the beginning lies still further on.
            best = max(range(at, min(at + slack, end + int(bit))), key=fit)
            frame = [values[best + r] for r in reach]
            code = sum((frame[k + 1][0] > 0) << k for k in range(5))
            quality = sum(q for _, q in frame) / 7
            gone = quality < self.quality - 0.25  # a good signal has just ended, what follows is noise
            self.quality += (quality - self.quality) * (0.5 if gone else 0.25)
            char = (FIGURES if self.figures else LETTERS)[code]
            if code in (FIGS, LTRS):
                self.figures = code == FIGS
            else:
                if code in (SPACE, 2, 8):
                    self.figures = False
                out.append((char, min(quality, self.quality) if gone else self.quality))
            at = best + int(6.8 * bit)  # into the stop bit
        cut = max(0, at - 5)
        del values[:cut]
        self.looked = at - cut
        return out

    def offset(self):
        """How many Hertz the signal lies beside mark and space, from how fast the phase of the stronger tone turns; None without a signal."""
        if self.quality < 0.75:
            return None
        half = int(self.length / 2)
        now, middle, old = self.track[-1], self.track[-1 - half], self.track[-1 - 2 * half]
        best = None
        for i in (0, 2):
            p, q = complex(middle[i] - old[i], old[i + 1] - middle[i + 1]), complex(now[i] - middle[i], middle[i + 1] - now[i + 1])
            if best is None or abs(p) * abs(q) > best[0]:
                best = abs(p) * abs(q), p, q
        turn = best[2] * best[1].conjugate()
        return math.atan2(turn.imag, turn.real) / (2 * math.pi) * RATE / HOP / half


def clean(text):
    """As it can be sent; None if there is something in it that the code does not have."""
    text = "".join(SAME.get(c, c) for c in str(text).replace("\r", "").replace("ß", "SS").upper())
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))  # accents
    return text if all(c in KNOWN for c in text) else None


def sound(text, mark, space, baud, lead=4):
    """A whole text, for tests and the simulation."""
    encoder, wave, out = Encoder(), Modulator(mark, space, baud), array.array("h")
    out += wave.steady(0.1)
    for code in [LTRS] * lead + [c for char in text for c in encoder.codes(char)]:
        out += wave.code(code)
    return out + wave.steady(0.2)
