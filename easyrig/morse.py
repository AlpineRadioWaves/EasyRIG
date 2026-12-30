"""Reading morse from sound: finds the tone, how fast it is keyed, and the most likely text.

Not every dot is judged for itself. For the last seconds every way of cutting the sound into dots, dashes and gaps
is compared, only those that give characters count, and the one that fits best is the text. So a short crackle or a
hole in a dash does not spoil a character, and what was read before can still become better for some seconds.

Runs as a program of its own, because it calculates for some hundredths of a second without a break; see cwread.py.
"""

import json
import math
import re
import struct
import sys

import numpy as np

from .keyer import CODES

RATE = 16000
STEP = 40  # samples of the sound for one of the tone
FINE = RATE // STEP  # so many of them in a second
LOW, HIGH = 250, 1300  # Hz where a tone is looked for
NEAR = 60  # Hz beside the tone where it is looked for again
SPAN = 12.0  # seconds that are read together
SLOW, FAST = 6, 48  # words per minute
SPEEDS = np.geomspace(SLOW, FAST, 43)
LETTERS = {**{c: p for p, chars in ((-2.2, "E"), (-2.5, "TNRA"), (-2.8, "ISODC"), (-3.3, "QLMUKHGWF"), (-3.6, "PBYV57934"), (-4, "XJZ0126 8?/="))
              for c in chars}}  # roughly how often they come on the bands
CLEAR = 3.5  # so far a tone has to stand out of what is beside it
TRY = (16, 22, 12, 30, 19, 26, 9, 38)  # words per minute
GOOD, ENOUGH = 10.3, 9.5  # how well the text has to fit, first and later; an undisturbed signal has 11.5
SIGNS = {"+": "<AR>", "(": "<KN>"}


def _tree():
    codes = {code: char for char, code in CODES.items() if char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789./?=,-+(@"}
    codes["...-.-"] = "<SK>"
    codes[".-..."] = "<AS>"
    nodes = sorted({code[:i] for code in codes for i in range(len(code) + 1)}, key=lambda c: (len(c), c))
    at = {code: i for i, code in enumerate(nodes)}
    parents = np.array([[at[n[:-1]] if n and n[-1] == sign else -1 for n in nodes] for sign in ".-"])
    chars = [SIGNS.get(codes.get(n, ""), codes.get(n, "")) for n in nodes]
    prior = np.array([LETTERS.get(c, -5.5) if c else -np.inf for c in chars])
    return parents, chars, prior


PARENT, CHARS, PRIOR = _tree()
DOTS, DASHES = np.flatnonzero(PARENT[0] >= 0), np.flatnonzero(PARENT[1] >= 0)


def _length(ratio, spread):
    """How well a length fits, with the logarithm of length / wanted."""
    return -0.5 * (ratio / spread) ** 2 - math.log(spread)


def envelope(tone, wpm):
    """The strength of the tone, smoothed as far as this speed allows."""
    size = max(3, int(1.2 / wpm * FINE * 0.8) | 1)
    window = np.hanning(size + 2)[1:-1]
    return np.abs(np.convolve(tone, window / window.sum(), "same")), size


def judge(tone, wpm):
    """For every step how much speaks for key down (above zero) or up; and how far the tone stands out of the noise."""
    size, smooth = len(tone), envelope(tone, wpm)
    level, width = smooth
    # The upper and the lower level, followed through fading.
    block = max(8, int(FINE * 1.2 / wpm * 4))
    count = max(1, size // block)
    parts = np.array_split(level, count)
    high = np.array([np.percentile(p, 92) for p in parts])
    low = np.array([np.percentile(p, 12) for p in parts])
    # A pause between two words must not pull it down: the strongest nearby counts, those further away less.
    fall = np.array([1, 0.8, 0.45, 0.3])
    high = np.array([max(high[j] * fall[abs(i - j)] for j in range(max(0, i - 3), min(count, i + 4))) for i in range(count)])
    noise = max(1e-9, float(np.median(low)) * 1.25)
    top = float(np.percentile(level, 95))
    high = np.maximum(high, np.maximum(0.1 * top, min(2.5 * noise, 0.5 * top)))
    middles = (np.arange(count) + 0.5) * size / count
    up = np.interp(np.arange(size), middles, high)
    base = np.minimum(noise, 0.5 * up)
    spread = np.maximum(base * 0.6, 0.13 * up)
    gain = (up - base) * (level - (up + base) * 0.52) / spread ** 2
    return np.clip(gain, -5, 5) / width * 1.8, top / noise


def pieces(gain):
    """Where the key may have gone down or up: the steps between them, and what speaks for "down" up to each."""
    down = gain > 0
    edges = np.concatenate([[0], np.flatnonzero(down[1:] != down[:-1]) + 1, [len(gain)]])
    total = np.concatenate([[0.0], np.cumsum(gain)])
    return edges, total[edges], bool(down[0])


def speed(gain):
    """The speed that fits the lengths of the marks and gaps best, or None."""
    edges, _, first = pieces(gain)
    lengths = np.diff(edges) / FINE
    marks = lengths[(0 if first else 1)::2]
    gaps = lengths[(1 if first else 0)::2][1:-1]
    marks, gaps = marks[(marks > 0.012) & (marks < 0.7)], gaps[(gaps > 0.012) & (gaps < 0.7)]
    if len(marks) < 5:
        return None, 0
    dot = 1.2 / SPEEDS[:, None]

    def fit(values, wanted):
        ratio = np.log(values[None, :] / dot)
        each = [math.log(share) - 0.5 * ((ratio - math.log(n)) / 0.22) ** 2 for n, share in wanted]
        return np.logaddexp(np.logaddexp.reduce(each), -7).sum(axis=1)

    score = fit(marks, ((1, 0.55), (3, 0.45))) + 0.8 * (fit(gaps, ((1, 0.65), (3, 0.27), (7, 0.08))) if len(gaps) else 0)
    best = int(score.argmax())
    return float(SPEEDS[best]), len(marks)


def read(gain, wpm):
    """The text, [(end of the gap behind it in steps, character with a blank at the end of a word), …], and how well it fits."""
    edges, total, _ = pieces(gain)
    count, nodes, dot = len(edges), len(CHARS), 1.2 / wpm * FINE
    on, off = np.full((count, nodes), -np.inf), np.full((count, nodes), -np.inf)
    on_from, off_from = np.zeros((count, nodes), int), np.zeros((count, nodes), int)
    root_from, root_word = np.zeros((count, 2), int), np.zeros(count, bool)
    off[0, 0] = 0.0
    begin = 0
    for k in range(1, count):
        while edges[k] - edges[begin] > dot * 14 and begin < k - 1:
            begin += 1
        span = np.arange(begin, k)
        lengths = np.log(np.maximum(edges[k] - edges[begin:k], 1) / dot)
        heard = total[k] - total[begin:k]
        # key down from j to k
        for sign, places, wanted in ((0, DOTS, 0.0), (1, DASHES, math.log(3))):
            value = off[begin:k][:, PARENT[sign][places]] + (heard + _length(lengths - wanted, 0.24))[:, None]
            best = value.argmax(axis=0)
            on[k, places] = value[best, np.arange(len(places))]
            on_from[k, places] = span[best]
        # key up from j to k: inside of a character
        value = on[begin:k] + (_length(lengths, 0.3) - heard)[:, None]
        best = value.argmax(axis=0)
        off[k] = value[best, np.arange(nodes)]
        off_from[k] = span[best]
        # or behind one
        ends = on[begin:k] + PRIOR
        node = ends.argmax(axis=1)
        ends = ends[np.arange(len(span)), node] - heard
        letter = ends + _length(lengths - math.log(3), 0.3) - 0.4
        word = ends + np.where(lengths > math.log(7), -math.log(0.4), _length(lengths - math.log(7), 0.4)) - 1.1
        both = np.maximum(letter, word)
        j = int(both.argmax())
        stay = off[k - 1, 0] - (total[k] - total[k - 1]) - 0.02  # nothing is sent
        if both[j] >= stay:
            off[k, 0], root_from[k], root_word[k] = both[j], (span[j], node[j]), word[j] > letter[j]
        else:
            off[k, 0], root_from[k] = stay, (k - 1, 0)
    # The end may be anywhere, also inside of a character.
    out, k, best_score = [], count - 1, 0.0
    tail = on[k] + np.where(np.isfinite(PRIOR), PRIOR, -6)
    node = int(tail.argmax())
    inside = tail[node] > off[k].max()
    best_score = float(max(tail[node], off[k].max()))
    if not inside:
        node = int(off[k].argmax())
        if node:
            inside, k = True, int(off_from[k, node])
    if inside and CHARS[node]:
        out.append((math.inf, CHARS[node]))
    while k > 0:
        if inside:
            sign = 0 if PARENT[0][node] >= 0 else 1
            k, node = int(on_from[k, node]), int(PARENT[sign][node])
            if node:
                k = int(off_from[k, node])
            else:
                inside = False
        else:
            before, last = root_from[k]
            if last:
                out.append((int(edges[k]), CHARS[last] + " " * bool(root_word[k])))
                inside, node = True, int(last)
            k = int(before)
    return out[::-1], best_score


class Reader:
    """Sound in, text out. tune() chooses the tone; it is followed as long as it stays near."""

    def __init__(self, pitch=600):
        self.pitch = pitch  # where the tone should be
        self.tone = float(pitch)  # where it is read
        self.fixed = False  # chosen by somebody, not the strongest one
        self.wpm, self.quality, self.off = None, 0.0, None
        self._bad, self._turn = 0, 0
        self._read = False  # there was text on this tone: whoever sends there may only be listening
        self._sound = np.zeros(int(SPAN * RATE), np.float32)
        self._bend = np.zeros(int(SPAN * RATE), np.float32)  # how much higher the tone was then, because the radio has been tuned since
        self._since, self._other = 0, None  # samples since it was tuned; where the tone is if it moved the other way
        self._filled, self._new, self._start = 0, 0, 0  # samples: heard, not read yet; _start: where the text that is kept ends
        self._lost = 0
        self.tail = ""

    def tune(self, hz=None):
        """A certain tone, or the strongest one."""
        self.fixed = hz is not None
        self._go(float(hz if self.fixed else self.pitch))

    def _go(self, hz):
        self.tone, self.wpm, self._lost, self._read = hz, None, 0, False
        self._start = max(self._start, self._filled - int(3 * RATE))

    def clear_all(self):
        self._filled = self._new = self._start = self._lost = 0
        self._sound[:] = self._bend[:] = 0
        self._since, self._other = 0, None
        self.wpm, self.off, self.quality, self.tail = None, None, 0.0, ""

    def _spectrum(self, seconds):
        """How strong the tones are in their strong moments."""
        part = self._sound[-int(seconds * RATE):]
        size = 4096
        window = np.hanning(size)
        rows = [np.abs(np.fft.rfft(part[i:i + size] * window)) for i in range(0, len(part) - size + 1, size // 2)]
        # The strong moments count: a tone that is keyed is away most of the time.
        rows = np.sort(np.array(rows), axis=0)
        level = rows[-max(1, len(rows) // 3):].mean(axis=0)
        hz = np.fft.rfftfreq(size, 1 / RATE)
        return hz, level

    @staticmethod
    def _stands_out(hz, level, place, power):
        """How far a tone is above what is beside it; the filter of the radio may cut off everything further away."""
        away = np.abs(hz - place)
        return power / (float(np.median(level[(away > 25) & (away < 130)])) + 1e-9)

    @staticmethod
    def _peak(hz, level, low, high):
        places = np.flatnonzero((hz >= low) & (hz <= high))
        i = int(places[level[places].argmax()])
        a, b, c = np.log(level[i - 1:i + 2] + 1e-12)
        bend = a - 2 * b + c
        return float(hz[i] + (0.5 * (a - c) / bend if bend < 0 else 0) * hz[1]), float(level[i])

    def feed(self, samples):
        """samples: 16 bit numbers. Returns what is certain now; .tail is what still may change."""
        samples = np.asarray(samples, np.float32) / 32768
        self._sound = np.concatenate([self._sound[len(samples):], samples])
        self._bend = np.concatenate([self._bend[len(samples):], np.zeros(len(samples), np.float32)])
        self._filled += len(samples)
        self._since += len(samples)
        self._new += len(samples)
        if self._new < RATE // 4 or self._filled < RATE:
            return ""
        self._new = 0
        return self._look()

    def _look(self):
        if self._since < 0.4 * RATE:  # just tuned: the tone should be where it was moved to
            return self._text()
        hz, level = self._spectrum(min(3.0, self._since / RATE, self._filled / RATE))
        place, power = self._peak(hz, level, self.tone - NEAR, self.tone + NEAR)
        there = self._stands_out(hz, level, place, power) > CLEAR
        if self._other and self._since > 0.8 * RATE:
            other, self._other = self._other, None
            if not there and LOW < other < HIGH:
                place, power = self._peak(hz, level, other - 25, other + 25)
                if self._stands_out(hz, level, place, power) > CLEAR:
                    self.forget()
                    self.tone, there = place, True
        if not self.fixed:
            best, most = self._peak(hz, level, LOW, HIGH)
            # Another one has to be much stronger, or the old one gone for some time.
            if abs(best - self.tone) > NEAR and (most > 4 * power and not (self._read and self._lost < 32) or not there and self._lost > (32 if self._read else 6)) and self._stands_out(hz, level, best, most) > CLEAR:
                self._go(best)
                place, there = best, True
        if there:
            self.tone += (place - self.tone) * (1 if self.wpm is None else 0.5)
        self.off = round(self.tone - self.pitch) if there else None
        self._lost = 0 if there else self._lost + 1
        return self._text()

    def _candidates(self, tone):
        """Speeds that are worth trying: what the marks look like, the one until now, and in turn all others while there is none."""
        found = []
        for guess in (self.wpm,) if self.wpm else (28, 14):
            fits = speed(judge(tone, guess)[0])[0]
            if fits and abs(math.log(fits / guess)) > 0.15:
                fits = speed(judge(tone, fits)[0])[0] or fits
            if fits:
                found.append(fits)
        if self.wpm:
            found.append(self.wpm)
        else:
            self._turn += 1
            found += [TRY[(self._turn * 2 + i) % len(TRY)] for i in range(2)]
        return [w for i, w in enumerate(found) if all(abs(math.log(w / other)) > 0.03 for other in found[:i])]

    def _text(self):
        size = min(self._filled, len(self._sound))
        size -= size % STEP
        sound = self._sound[-size:]
        bend = self._bend[-size:]
        turns = np.cumsum(self.tone + bend) if bend[0] != bend[-1] else (self.tone + bend[0]) * np.arange(size)
        mixed = sound * np.exp(-2j * np.pi / RATE * turns)
        window = np.hanning(STEP * 2 + 2)[1:-1]
        padded = np.concatenate([np.zeros(STEP // 2, complex), mixed, np.zeros(STEP, complex)])
        shape = np.lib.stride_tricks.sliding_window_view(padded, STEP * 2)[::STEP][:size // STEP]
        tone = shape @ window / window.sum()
        begin = self._filled - size
        first = max(0, (self._start - begin) // STEP)  # what is kept already is not read again
        best = None
        # A station that has just begun: the noise before it must not count, or it takes seconds until it is believed.
        for begun in (first,) if self.wpm else (first, max(first, len(tone) - int(2.2 * FINE))):
            for wpm in self._candidates(tone[begun:] if begun > first else tone):
                gain, clear = judge(tone, wpm)
                text, score = read(gain[begun:], wpm)
                quality = score / max(1, len(gain) - begun) * FINE * 1.2 / wpm
                if best is None or quality > best[0] + 0.3:
                    best = quality, wpm, gain, text, begun
            if best[0] >= GOOD:
                break
        self.quality, wpm, gain, text, first = best
        marks = int((np.diff((gain[first:] > 0).astype(int)) == 1).sum())
        if self.wpm and marks < 6:
            wpm = self.wpm  # too little to tell another speed
        words = "".join(char for _, char in text).split()
        crackle = len(words) > (2 if self.wpm else 0) and sum(set(w) <= set("EIT") or set(w) <= set("EISH5") for w in words) > 0.6 * len(words)
        if self.quality < (GOOD if self.wpm is None else ENOUGH) or self.wpm is None and marks < 4 or crackle:
            self._bad += 1
            if self._bad > 6:
                self.wpm = None
            # The station has ended: what was read last counts, apart from what the noise may have added.
            rest, self.tail = self.tail, ""
            if rest and not crackle:
                self._start = self._filled
                return re.sub(r"(?:(?<= )|^)(?:[EIT]+ *)+$", "", rest)
            self._start = max(self._start, self._filled - int(6 * RATE))
            return ""
        self._bad, self.wpm, self._read = 0, wpm, True
        # Certain is what lies far enough back, up to the end of a character.
        safe = len(gain) - first - int(FINE * 1.2 / self.wpm * 24)
        done = [(end, char) for end, char in text if end <= safe]
        self.tail = "".join(char for _, char in text[len(done):])
        if done:
            self._start = begin + (first + done[-1][0]) * STEP
        return "".join(char for _, char in done)

    def shift(self, by):
        """The radio was tuned: from now on every tone is that much higher. What was heard before still counts."""
        there = self.tone + by
        if not LOW - 100 < there < HIGH + 100:
            self.forget()
            self.tone = float(self.pitch)
            return
        self._other = self.tone - by if self._since > RATE else None
        self._bend -= by
        self.tone, self._since = there, 0
        self.off = None if self.off is None else round(self.tone - self.pitch)

    def drop(self):
        """Somebody has cleared the window."""
        self._start, self.tail = self._filled, ""

    def forget(self):
        """Something else is heard from now on. Returns what was still open."""
        rest, tone, fixed = self.tail, self.tone, self.fixed
        self.clear_all()
        self.tone, self.fixed = tone, fixed
        return rest

    def state(self):
        return {"wpm": round(self.wpm) if self.wpm else None, "off": self.off, "tone": round(self.tone), "tail": self.tail}


def main():
    """Reads (kind, length, data): A sound, T {"pitch", "tone", "forget", "shift", "drop"}; writes lines of JSON."""
    read, reader, told = sys.stdin.buffer.read, Reader(), None
    while True:
        head = read(5)
        if len(head) < 5:
            return
        kind, size = struct.unpack("<cI", head)
        data, text = read(size), ""
        if kind == b"A":
            text = reader.feed(np.frombuffer(data, "<i2"))
        elif kind == b"T":
            wanted = json.loads(data)
            if "pitch" in wanted:
                reader.pitch = wanted["pitch"]
            if wanted.get("forget"):
                rest = reader.forget()
                text = "" if wanted.get("quiet") else rest
            if "shift" in wanted:
                reader.shift(wanted["shift"])
            if wanted.get("drop"):
                reader.drop()
            if "tone" in wanted:
                reader.tune(wanted["tone"])
        now = reader.state()
        if text or now != told:
            told = now
            sys.stdout.write(json.dumps({**now, "text": text}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
