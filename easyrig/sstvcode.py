"""Pictures as sound: the modes of slow scan television, making the tones and reading them. Needs numpy.

1200 Hz marks the beginning of a line, 1500 Hz is black and 2300 Hz is white. A header (VIS) in front tells the mode, and
behind the picture some programs send their callsign (FSK ID). Every mode is described once, as the pieces of one unit
(a line, or two lines that share their colours); sender and receiver both work from that.
"""

import collections
import math
import re

import numpy as np

RATE = 16000
SYNC, BLACK, WHITE = 1200, 1500, 2300
LEADER, BREAK, BIT = 0.3, 0.01, 0.03  # seconds of the header
ID_BIT = 0.022
CENTRE = 1900.0


class Mode:
    """parts: ("tone", Hz, ms) or ("scan", colour, ms). rows: how many rows of the picture one unit has."""

    def __init__(self, name, vis, width, height, parts, rows=1, first=0.0):
        self.name, self.vis, self.width, self.height, self.parts, self.rows, self.first = name, vis, width, height, parts, rows, first / 1000
        self.syncs, self.scans, at = [], [], 0.0
        for kind, what, ms in parts:
            if kind == "scan":
                self.scans.append((what, at, ms / 1000))
            elif what == SYNC:
                self.syncs.append((at, ms / 1000))
            at += ms / 1000
        self.length = at
        self.units = height // rows
        self.seconds = self.first + self.units * self.length
        self.rgb = any(s[0] == "G" for s in self.scans)


def _martin(scan):
    gap = ("tone", BLACK, 0.572)
    return [("tone", SYNC, 4.862), gap, ("scan", "G", scan), gap, ("scan", "B", scan), gap, ("scan", "R", scan), gap]


def _scottie(scan):
    gap = ("tone", BLACK, 1.5)
    return [gap, ("scan", "G", scan), gap, ("scan", "B", scan), ("tone", SYNC, 9.0), gap, ("scan", "R", scan)]


def _pd(scan):
    return [("tone", SYNC, 20.0), ("tone", BLACK, 2.08), ("scan", "Y0", scan), ("scan", "V", scan), ("scan", "U", scan), ("scan", "Y1", scan)]


def _robot36():
    begin = [("tone", SYNC, 9.0), ("tone", BLACK, 3.0)]
    return [*begin, ("scan", "Y0", 88.0), ("tone", BLACK, 4.5), ("tone", CENTRE, 1.5), ("scan", "V", 44.0),
            *begin, ("scan", "Y1", 88.0), ("tone", WHITE, 4.5), ("tone", CENTRE, 1.5), ("scan", "U", 44.0)]


_robot72 = [("tone", SYNC, 9.0), ("tone", BLACK, 3.0), ("scan", "Y0", 138.0), ("tone", BLACK, 4.5), ("tone", CENTRE, 1.5), ("scan", "V", 69.0),
            ("tone", WHITE, 4.5), ("tone", CENTRE, 1.5), ("scan", "U", 69.0)]

MODES = {m.name: m for m in (
    Mode("Martin M1", 44, 320, 256, _martin(146.432)), Mode("Martin M2", 40, 320, 256, _martin(73.216)),
    Mode("Scottie S1", 60, 320, 256, _scottie(138.24), first=9.0), Mode("Scottie S2", 56, 320, 256, _scottie(88.064), first=9.0), Mode("Scottie DX", 76, 320, 256, _scottie(345.6), first=9.0),
    Mode("Robot 36", 8, 320, 240, _robot36(), 2), Mode("Robot 72", 12, 320, 240, _robot72),
    Mode("PD50", 93, 320, 256, _pd(91.52), 2), Mode("PD90", 99, 320, 256, _pd(170.24), 2), Mode("PD120", 95, 640, 496, _pd(121.6), 2),
    Mode("PD160", 98, 512, 400, _pd(195.584), 2), Mode("PD180", 96, 640, 496, _pd(183.04), 2))}
BY_VIS = {m.vis: m for m in MODES.values()}


def seconds(mode, call=""):
    """How long a transmission takes."""
    return 0.1 + 2 * LEADER + BREAK + 10 * BIT + MODES[mode].seconds + (len(_id_bits(call)) * ID_BIT if call else 0) + 0.1


# -- colours: the way of BT.601 with values from 16 to 235, as these modes have it ---------

def to_yuv(rgb):
    r, g, b = (rgb[..., i].astype(np.float32) for i in range(3))
    return (16 + 0.256789 * r + 0.504129 * g + 0.097906 * b, 128 + 0.439215 * r - 0.367789 * g - 0.071426 * b, 128 - 0.148223 * r - 0.290992 * g + 0.439215 * b)


def to_rgb(y, v, u):
    y, v, u = 1.164383 * (y - 16), v - 128, u - 128
    return np.stack([y + 1.596027 * v, y - 0.391762 * u - 0.812968 * v, y + 2.017232 * u], -1)


# -- sending ------------------------------------------------------------------

def _id_bits(call):
    """The callsign behind the picture as MMSSTV does it: characters of 6 bits, the lowest first."""
    codes = [ord(c) - 0x20 for c in call.upper() if 0x20 < ord(c) < 0x60][:12]
    check = 0
    for c in codes:
        check ^= c
    return [code >> i & 1 for code in (0x20, 0x2A, *codes, 0x01, check) for i in range(6)]


class _Wave:
    """Tones without a jump of the phase, and without losing parts of a sample."""

    def __init__(self):
        self.phase, self.time, self.count = 0.0, 0.0, 0
        self.beside = lambda: 0  # Hz, only for the invented stations

    def make(self, seconds, values):
        """values: the frequencies that share these seconds equally."""
        begin, self.time = self.time, self.time + seconds
        end = int(self.time * RATE)
        at = (np.arange(self.count, end) + 0.5) / RATE
        self.count = end
        values = np.asarray(values, np.float64)
        hz = values[np.clip(((at - begin) / seconds * len(values)).astype(int), 0, len(values) - 1)]
        phase = self.phase + np.cumsum(hz + self.beside()) * (2 * math.pi / RATE)
        if len(phase):
            self.phase = phase[-1] % (2 * math.pi)
        return np.sin(phase)


def pieces(mode, rgb, call="", beside=None):
    """The transmission piece by piece (float, -1 to 1). rgb: rows, columns, 3 (0 to 255)."""
    m, wave = MODES[mode], _Wave()
    if beside:
        wave.beside = beside
    code = [m.vis >> i & 1 for i in range(7)]
    head = [wave.make(0.1, [0])]
    for sec, hz in ((LEADER, 1900), (BREAK, 1200), (LEADER, 1900), (BIT, 1200), *((BIT, 1100 if b else 1300) for b in (*code, sum(code) % 2)), (BIT, 1200)):
        head.append(wave.make(sec, [hz]))
    if m.first:
        head.append(wave.make(m.first, [SYNC]))
    yield np.concatenate(head)
    rgb = np.asarray(rgb)
    if not m.rgb:
        y, v, u = to_yuv(rgb)
    for unit in range(m.units):
        row, out = unit * m.rows, []
        for kind, what, ms in m.parts:
            if kind == "tone":
                values = [what]
            else:
                if what in "RGB":
                    line = rgb[row, :, "RGB".index(what)]
                elif what[0] == "Y":
                    line = y[row + int(what[1])]
                else:
                    line = (v if what == "V" else u)[row:row + m.rows].mean(0)
                values = BLACK + np.clip(line, 0, 255) * ((WHITE - BLACK) / 255)
            out.append(wave.make(ms / 1000, values))
        yield np.concatenate(out)
    if call:
        yield np.concatenate([wave.make(ID_BIT, [1900 if bit else 2100]) for bit in _id_bits(call)])
    yield wave.make(0.1, [0])


# -- receiving --------------------------------------------------------------

_n = np.arange(-40, 41)
FILTER, WIDE = (np.sinc(2 * half / RATE * _n) * np.hamming(81) * 2 * half / RATE for half in (850, 1300))  # what is left on both sides of the centre
FRAME, HOP = 480, 80  # to look for the header: 30 ms, every 5 ms
TONES = np.arange(800, 2201, 25)
FAR = 10  # so many steps of 25 Hz beside the frequency the header is still found
_grid = np.exp(-2j * math.pi * TONES[:, None] * np.arange(FRAME) / RATE) * np.hanning(FRAME)
CALL = re.compile(r"(?:[A-Z0-9]{1,4}/)?(?:[A-Z]{1,2}|\d[A-Z]|[A-Z]\d)\d{1,4}[A-Z]{1,4}(?:/[A-Z0-9]{1,4})?$")


class Track:
    """The sound turned into something from which the mean frequency of any stretch can be read at once."""

    def __init__(self, off=0.0, count=0, shape=FILTER):
        """off: so far beside the frequency is the signal that shall be read. count: number of the first sample."""
        self.centre = self.mix = CENTRE + off
        self.shape = shape
        self.sums, self.size = np.zeros(RATE * 30, np.complex128), 1  # only the first size of them are filled
        self.tail, self.count, self.start, self.last = np.zeros(80), count, count, 0j

    def feed(self, samples):
        x = np.concatenate([self.tail, samples])
        self.tail = x[-80:]
        turned = x * np.exp(-2j * math.pi * self.mix / RATE * (np.arange(len(x)) + self.count - 80))
        z = np.convolve(turned, self.shape, "valid")
        self.count += len(samples)
        steps = z * np.conj(np.concatenate([[self.last], z[:-1]]))
        self.last = z[-1]
        size = self.size + len(steps)
        if size > len(self.sums):
            self.sums = np.concatenate([self.sums[:self.size], np.zeros(size, np.complex128)])
        self.sums[self.size:size] = self.sums[self.size - 1] + np.cumsum(steps)
        self.size = size

    @property
    def end(self):
        return self.start + self.size - 1

    def forget(self, before):
        """What is older is not needed any more."""
        n = int(before) - self.start
        if n > 10 * RATE:
            self.sums[:self.size - n] = self.sums[n:self.size] - self.sums[n]
            self.size, self.start = self.size - n, self.start + n

    def hz(self, begin, end):
        """The frequency between two moments (arrays, in samples); the filter delays by 40 samples."""
        n = self.size - 1
        a, b = (np.clip(np.asarray(v, np.float64) + 40 - self.start, 0, n) for v in (begin, end))

        def at(x):
            i = np.minimum(x.astype(np.int64), n - 1)
            return self.sums[i] + (self.sums[i + 1] - self.sums[i]) * (x - i)
        return self.centre + np.angle(at(b) - at(a)) * (RATE / (2 * math.pi))


class Header:
    """Finds the header. Several numbers of it lie on top of each other, so it is found far below what can be heard."""

    def __init__(self):
        self.rest, self.count, self.rows = np.zeros(0), 0, np.zeros((0, len(TONES)))
        self.first = 0  # number of the oldest row
        self.done = 0
        self.best = None

    def feed(self, samples):
        """Yields (sample at which the picture begins, mode, how far beside the frequency)."""
        x = np.concatenate([self.rest, samples])
        n = (len(x) - FRAME) // HOP + 1
        if n <= 0:
            self.rest = x
            return []
        frames = np.lib.stride_tricks.sliding_window_view(x, FRAME)[::HOP][:n]
        power = np.abs(frames @ _grid.T) ** 2
        power /= power.sum(1, keepdims=True) + 1e-9
        self.rest, self.rows = x[n * HOP:], np.concatenate([self.rows, power])
        found = []
        # Row r is the sound from sample r * HOP on. The start bit begins with row s: the leader is before, 9 bits and the stop bit follow, each 6 rows.
        last = self.first + len(self.rows) - 1 - 54
        begin = max(self.done, self.first + 66)
        if last >= begin:
            s = np.arange(begin, last + 1) - self.first
            self.done = last + 1
            for off in range(-FAR, FAR + 1):
                at = lambda rows, hz: self.rows[rows, (hz - 800) // 25 + off]  # noqa: E731
                lead = sum(at(s - d, 1900) for d in (6, 12, 18, 24, 30, 36, 42, 48, 54)) / 9
                zeros, ones = (np.stack([at(s + 6 * k, hz) for k in range(1, 9)]) for hz in (1300, 1100))
                score = (lead * 2 + at(s, 1200) + at(s + 54, 1200) + np.maximum(zeros, ones).mean(0) * 2) / 6
                fits = (at(s, 1200) > 0.12) & (at(s + 54, 1200) > 0.12) & (lead > 0.16) & (np.maximum(zeros, ones).min(0) > 0.10)
                for i in np.nonzero(fits & (score > 0.24))[0]:
                    bits = (ones[:, i] > zeros[:, i]).astype(int)
                    mode = BY_VIS.get(sum(int(b) << k for k, b in enumerate(bits[:7])))
                    if mode and bits.sum() % 2 == 0 and (not self.best or score[i] > self.best[0]):
                        self.best = (score[i], int(s[i]) + self.first, mode.name, off * 25)
        if self.best and self.done > self.best[1] + 12:  # no better place close to it
            _, row, name, off = self.best
            found.append((row * HOP + int(10 * BIT * RATE), name, off))
            self.best = None
        keep = max(0, len(self.rows) - 140)
        self.rows, self.first = self.rows[keep:], self.first + keep
        return found


class Picture:
    """One picture that is being received. Its lines are drawn as they come; how fast the clock of the sender runs shows more
    clearly with every line, so at the end everything is drawn once more."""

    def __init__(self, track, mode, start, off=0.0):
        self.track, self.mode, self.start, self.off = track, MODES[mode], start + MODES[mode].first * RATE, float(off)
        m = self.mode
        self.rgb = np.zeros((m.height, m.width, 3), np.uint8)
        self.units, self.late, self.skew, self.level = 0, 0.0, 0.0, []
        self.reach, self.noise = 40, 0.0
        self.edges = np.linspace(0, 1, m.width + 1)

    def _place(self, unit, late=None, skew=None):
        return self.start + (self.late if late is None else late) + unit * self.mode.length * RATE * (1 + (self.skew if skew is None else skew))

    def ready(self):
        """Is the next unit complete?"""
        return self.units < self.mode.units and self.track.end - 60 >= self._place(self.units + 1) + 0.004 * RATE

    def _depth(self, at):
        """How much there is a line mark at these moments, 0 to 1."""
        long = self.mode.syncs[0][1] * RATE
        hz = self.track.hz(at, at + long) - self.off
        return np.clip((1480 - hz) / 280, 0, 1) * np.clip((hz - 950) / 150, 0, 1)

    def _fit(self, last=False):
        """Moves the picture and changes the speed until the marks lie where they belong."""
        m, count = self.mode, self.units
        units, step = np.arange(count), m.length * RATE
        for wide, fine in ((True, 16), (False, 2)) if last or count < 24 else ((False, 6),):
            most = 0.0015 if wide else 0.03 / max(count * m.length, 1)  # as far as the clocks of two sound cards differ
            grid = fine / max(count * step, 1)
            skews = self.skew + np.arange(-math.ceil(most / grid), math.ceil(most / grid) + 1) * grid if count > 8 else np.array([0.0])
            lates = self.late + np.arange(-320, 321, fine) if wide else self.late + np.arange(-40, 41, fine)
            pick = units if count <= 90 else np.unique(np.linspace(0, count - 1, 90).astype(int))
            base = self.start + pick[None, None] * step * (1 + skews[:, None, None]) + lates[None, :, None]
            total = sum(self._depth(base + at * RATE).sum(-1) for at, _ in m.syncs)
            if total.max() < 0.15 * len(pick) * len(m.syncs):
                return
            top = total >= total.max() * 0.985
            i, k = np.nonzero(top)
            weight = total[top] - total.max() * 0.98
            self.skew, self.late = float((skews[i] * weight).sum() / weight.sum()), float((lates[k] * weight).sum() / weight.sum())

        self._listen(pick)

    def _listen(self, units):
        """From the marks: how far beside the frequency, and how much noise there is."""
        at, long = self._place(units) + self.mode.syncs[0][0] * RATE, self.mode.syncs[0][1] * RATE
        hz = self.track.hz(at + 0.1 * long, at + 0.9 * long)
        short = self.track.hz(at[:, None] + np.arange(8, long - 16, 8), at[:, None] + np.arange(8, long - 16, 8) + 8)
        self.noise = float(np.median(np.abs(short - np.median(hz))))

    def next(self):
        """Draws the next unit. Returns (number of the first row, the rows)."""
        n = self.units
        self.units += 1
        begin = self._place(n)
        mark = np.mean([self._depth(np.array([begin + at * RATE]))[0] for at, _ in self.mode.syncs])
        self.level.append(float(mark - self._depth(begin + np.arange(0.2, 0.95, 0.05) * self.mode.length * RATE).mean()))
        if self.units in (4, 8, 12, 16, 20) or not self.units % 12:
            self._fit()
        rows = self._draw(n)
        first = n * self.mode.rows
        self.rgb[first:first + self.mode.rows] = rows
        return first, rows

    def _draw(self, unit):
        m, begin = self.mode, self._place(unit)
        scan = {}
        for name, at, long in m.scans:
            edges, dot = begin + (at + self.edges * long) * RATE, long * RATE / m.width
            more = max(0, min(self.noise / 28, 9) - dot) / 2  # with much noise neighbours are mixed a little
            # Not into the tones beside the line: the filter mixes them with its last points.
            rim = 12 if name in "VU" else 5
            low, high = np.minimum(np.maximum(edges[:-1] - more, edges[0] + rim), edges[-1] - rim - dot), np.maximum(np.minimum(edges[1:] + more, edges[-1] - rim), edges[0] + rim + dot)
            hz = self.track.hz(low, high) - self.off
            scan[name] = np.clip((hz - BLACK) * (255 / (WHITE - BLACK)), 0, 255)
        if m.rgb:
            return np.stack([scan["R"], scan["G"], scan["B"]], -1)[None].round().astype(np.uint8)
        if m.name == "Robot 36":  # the colours have half the time, neighbours belong together
            for name in "VU":
                scan[name] = np.repeat(scan[name].reshape(-1, 2).mean(1), 2)
        return np.stack([np.clip(to_rgb(scan["Y%d" % i], scan["V"], scan["U"]), 0, 255).round().astype(np.uint8) for i in range(m.rows)])

    def lost(self):
        """Nobody sends any more: no marks for a long time."""
        many = max(8, math.ceil(12 / self.mode.length))
        return len(self.level) >= many and sum(self.level[-many:]) < many * 0.06

    def finish(self):
        """The picture once more, with all that is known now. Returns how many rows belong to it."""
        for n in range(self.units - 4):  # the signal ended before the picture did: no marks from there on
            if self.level[n] < 0.3 and sum(self.level[n:]) < 0.05 * (self.units - n):
                self.units = n
                break
        if self.units > 3:
            self._fit(True)
        for n in range(self.units):
            self.rgb[n * self.mode.rows:(n + 1) * self.mode.rows] = self._draw(n)
        self.rgb[self.units * self.mode.rows:] = 0
        return self.units * self.mode.rows

    def end(self):
        return self._place(self.mode.units)


def read_id(track, begin, off=0.0):
    """The callsign behind the picture, or ''."""
    step, count = ID_BIT * RATE, int((track.end - 45 - begin) / (ID_BIT * RATE))
    if count < 24:
        return ""
    for shift in range(0, int(step), 32):
        at = begin + shift + np.arange(count) * step
        bits = (track.hz(at + 0.15 * step, at + 0.85 * step) - off < 2000).astype(int)
        for i in range(0, count - 24):
            if bits[i:i + 6].tolist() != [0, 1, 0, 1, 0, 1]:  # 0x2A
                continue
            codes = [int(sum(b << k for k, b in enumerate(bits[j:j + 6]))) for j in range(i + 6, count - 5, 6)]
            if 1 not in codes[:14]:
                continue
            end = codes.index(1)
            call, check = "".join(chr(c + 0x20) for c in codes[:end]), 0
            for c in codes[:end]:
                check ^= c
            # Not every program sends the sum: then there is no tone any more behind the end.
            behind = track.hz(at[i:] + 0.15 * step, at[i:] + 0.85 * step)[6 * (end + 2):6 * (end + 3)] - off
            whole = bits[max(0, i - 6):i].tolist() == [0, 0, 0, 0, 0, 1] and int((np.minimum(abs(behind - 1900), abs(behind - 2100)) < 60).sum()) < 4
            if CALL.match(call) and (whole or codes[end + 1:end + 2] == [check]):
                return call
    return ""


class Tuner:
    """Reads from the line marks, wherever in a picture, which mode this is and how far beside the frequency.

    The marks are the lowest tone and come again after exactly one line. So for every mode the last seconds are laid on top of
    each other line by line: only with the right length one place remains where the tone is low in all of them."""

    LONG = 9.0  # seconds that are looked at
    KINDS = [(m.name, m.length / (2 if m.name == "Robot 36" else 1), m.syncs[0][1]) for m in MODES.values()]

    def __init__(self, count=0):
        self.track, self.looked, self.found = Track(0, count, WIDE), count, None
        self.raw, self.wild = np.zeros(0), 0

    def feed(self, samples):
        """True after a new look: found is (mode, Hz beside, number of lines) or None."""
        self.track.feed(samples)
        self.raw = np.concatenate([self.raw, samples])
        if self.track.end - self.looked < 0.7 * RATE:
            return False
        self.looked = self.track.end
        self.raw = self.raw[-12 * RATE:]
        self.track.forget(self.track.end - 12 * RATE)
        before, self.found = self.found, self._look()
        if before and self.found and (before[0] != self.found[0] or abs(before[1] - self.found[1]) > 60) and not self.wild:
            self.found, self.wild = before, 1  # once can be a mistake, at the end of a picture for example
        else:
            self.wild = 0
        return True

    def _exact(self, begins, mark, about):
        """The tone of the marks. The noise does not push it to one side, because it is taken from the spectrum of all of them."""
        n = int(mark * RATE * 0.9)
        at = begins.round().astype(int) - (self.track.end - len(self.raw))
        parts = np.stack([self.raw[a:a + n] for a in at if a >= 0 and a + n <= len(self.raw)])
        tones = about + np.arange(-160, 161, 4)
        power = (np.abs(parts @ np.exp(-2j * math.pi * np.arange(n)[:, None] * tones[None] / RATE)) ** 2).sum(0)
        k = int(power[1:-1].argmax()) + 1
        left, top, right = power[k - 1:k + 2]
        return float(tones[k] + 2 * (left - right) / (left - 2 * top + right or 1))

    def _look(self):
        long = min(self.LONG, (self.track.end - 60 - self.track.start - 80) / RATE)
        if long < 1.8:
            return None
        first, step = self.track.end - 60 - long * RATE, RATE / 1000
        at = first + np.arange(int(long * 1000) - 25) * step
        tones, best = {}, None
        for mark in {k[2] for k in self.KINDS}:  # the mean tone over the length of a mark, every millisecond
            wide = min(mark, 0.012) * RATE * 0.85
            tones[mark] = self.track.hz(at, at + wide)
        for name, line, mark in self.KINDS:
            hz, count = tones[mark], int(long / line)
            if count < 4:
                continue
            count = min(count, 24)
            places = np.arange(int(line * 1000))
            rows = hz[np.minimum(len(hz) - 1, (len(hz) - 1 - (np.arange(1, count + 1)[:, None] * line * 1000) + places[None]).round().astype(int).clip(0))]
            middle = np.median(rows, 0)
            low = int(middle.argmin())
            spread = float(np.median(np.abs(rows[:, low] - middle[low])))
            others = float(np.median(middle))
            behind = float(middle[(low + int(mark * 1000) + 1) % len(middle)])
            depth = min(others - middle[low], (behind - middle[low]) * 1.6)
            sure = depth / (spread + 25)
            away = np.abs((places - low + len(places) // 2) % len(places) - len(places) // 2) > mark * 1000 + 4
            if middle[away].min() < middle[low] + 120:
                continue  # several marks: the lines are shorter than these
            if depth > 230 and spread < 70 and 750 < middle[low] < 1650 and (not best or sure > best[0]):
                best = (sure, name, float(middle[low]), count, low, line, mark)
        if not best or best[0] < 4:
            return None
        _, name, about, count, low, line, mark = best
        begins = first + (len(at) - 1 - np.arange(1, count + 1) * line * 1000 + low) * step
        return name, self._exact(begins, mark, about) - SYNC, count


class Receiver:
    """Sound in, events out: ("begin", mode, off), ("rows", first, rows), ("end", picture, rows, callsign), ("tune", mode, off) or ("tune", "", 0)."""

    BACK = 20  # seconds of sound that are kept to begin a picture with

    def __init__(self):
        self.track, self.header, self.picture, self.wait, self.tuner = Track(), Header(), None, None, Tuner()
        self.old, self.count = collections.deque(), 0  # the sound of the last seconds: (number of the first sample, samples)
        self.told, self.same, self.refused, self.missed = None, 0, "", 0

    def _track(self, off, since):
        """The sound from there on, read around another frequency."""
        track = None
        for first, samples in self.old:
            if first + len(samples) > since:
                track = track or Track(off, first)
                track.feed(samples)
        self.track = track or Track(off, self.count)
        return self.track

    def turn(self, hz):
        """The radio was tuned, from now on everything sounds hz higher. A picture goes on as if nothing had happened."""
        self.track.mix += hz
        self.old.clear()
        self.tuner, self.same = Tuner(self.count), 0

    def _tuned(self):
        """After a new look of the tuner."""
        found, out = self.tuner.found, []
        if found:
            self.same = self.same + 1 if self.told and self.told[0] == found[0] and abs(self.told[1] - found[1]) < 60 else 1
            self.missed, self.told = 0, found
            p = self.picture
            if p and p.mode.name == found[0]:
                now = found[1] - (self.track.mix - self.track.centre)  # as it was before somebody tuned
                if abs(now - p.off) < p.reach:
                    p.off, p.reach = p.off + (now - p.off) * (0.3 if p.reach == 40 and p.units > 12 else 1), 40
            out.append(("tune", found[0], found[1]))
            # The beginning was missed, but the marks tell everything that is needed.
            if not self.picture and not self.wait and self.same >= 3 and found[2] >= 5 and self.refused != found[0]:
                out += self.start(found[0], found[1])
        elif self.told:
            self.missed += 1
            if self.missed > 3:
                self.told, self.same, self.refused = None, 0, ""
                out.append(("tune", "", 0))
        return out

    def feed(self, samples):
        samples = np.asarray(samples, np.float64)
        self.old.append((self.count, samples))
        self.count += len(samples)
        while self.old[0][0] < self.count - self.BACK * RATE:
            self.old.popleft()
        self.track.feed(samples)
        out = self._tuned() if self.tuner.feed(samples) else []
        for at, mode, off in self.header.feed(samples):
            if self.wait:
                out += self._over()
            if self.picture:  # somebody else begins
                out += self._end()
            self.picture, self.refused = Picture(self._track(off, at - RATE), mode, at, off), ""
            out.append(("begin", mode, off))
        p = self.picture
        while p and p.ready():
            out.append(("rows", *p.next()))
            if p.units == p.mode.units or p.lost():
                out += self._end(p.units == p.mode.units)
                p = self.picture
        if self.wait and self.track.end > self.wait[1] + 2.9 * RATE:
            out += self._over()
        if not self.picture and not self.wait:
            self.track.forget(self.track.end - 20 * RATE)
        return out

    def _end(self, whole=False):
        p, self.picture = self.picture, None
        self.tuner, self.same = Tuner(self.count), 0  # what comes now is something new
        rows = p.finish()
        if whole:  # the callsign may follow
            self.wait = (p, p.end(), rows)
            return []
        self.refused = p.mode.name  # until the signal is gone for a while
        # Somebody came in late: then the picture ends before all lines are there, and the callsign is somewhere behind it.
        behind = p._place(p.units) - 2 * RATE
        return [("end", p, rows, read_id(self.track, behind, p.off) if self.track.end - behind < 60 * RATE else "")]

    def _over(self):
        (p, at, rows), self.wait = self.wait, None
        return [("end", p, rows, read_id(self.track, at, p.off))]

    def start(self, mode, off=None):
        """Without a header: the mode is known, the marks show where the lines begin. Goes back as far as there was sound."""
        known = off is not None or self.told and self.told[0] == mode
        off = off if off is not None else self.told[1] if known else 0.0
        out = self._over() if self.wait else self._end() if self.picture else []
        self.refused = ""
        self._track(off, 0)
        m = MODES[mode]
        step, sync = m.length * RATE, m.syncs[0][0] * RATE
        back = min(8, int((self.track.end - self.track.start - 100) / step))
        begin = self.track.end - 60 - back * step
        p = Picture(self.track, mode, begin - m.first * RATE, off)
        p.reach = 40 if known else 500  # nothing told how far beside it is
        if back > 2:
            at = np.arange(0, step, 16)
            depth = p._depth(begin + at[None] + np.arange(back - 1)[:, None] * step).mean(0)
            p.start = begin + at[int(depth.argmax())] - sync
            if mode == "Robot 36":  # every other line has the other colour, a short tone in it tells which
                tone = p.start + 0.1007 * RATE + np.arange(back - 1) * step
                if np.median(self.track.hz(tone, tone + 0.0031 * RATE)) - off > CENTRE:
                    p.start -= step / 2
            if p.start < self.track.start + 40:
                p.start += step
        self.picture = p
        return [*out, ("begin", mode, off)]

    def stop(self):
        if self.picture:
            self.refused = self.picture.mode.name  # not the same one again at once
        return self._over() if self.wait else self._end() if self.picture else []
