"""The signals of FT8, FT4 and FT2: from text to sound and from sound to text.

The programs of WSJT-X do the difficult part: ft8code and ft4code turn a message into tones, jt9 decodes.
FT2 is FT4 at twice the speed with the same code and sync. Stretched to twice its length it is an FT4
signal at half the frequency, so the decoder for FT4 reads it as well.
"""

import array
import asyncio
import functools
import itertools
import math
import operator
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path

RATE = 16000  # of the sound in EasyRIG
WORK = 12000  # of the decoder


class Mode:
    def __init__(self, name, slot, symbol, tones, bt, start, listen, stretch, flag, period):
        self.name, self.slot = name, slot  # length of a period in seconds
        self.symbol, self.count, self.bt = symbol, tones, bt  # seconds per symbol, symbols per message
        self.start = start  # when the signal starts within the period
        self.listen = listen  # when decoding starts
        self.stretch, self.flag, self.period = stretch, flag, period  # for jt9
        self.length = tones * symbol


MODES = {
    "FT8": Mode("FT8", 15.0, 0.16, 79, 2.0, 0.5, 13.5, 1, "-8", "15"),
    "FT4": Mode("FT4", 7.5, 0.048, 105, 1.0, 0.5, 6.0, 1, "-5", "7"),
    "FT2": Mode("FT2", 3.75, 0.024, 105, 1.0, 0.1, 2.95, 2, "-5", "7"),
}
# Where the others are, in kHz. FT2 is new, its places may still change.
DIAL = {
    "FT8": {"160 m": 1840, "80 m": 3573, "60 m": 5357, "40 m": 7074, "30 m": 10136, "20 m": 14074, "17 m": 18100, "15 m": 21074, "12 m": 24915, "10 m": 28074,
            "6 m": 50313, "4 m": 70154, "2 m": 144174, "70 cm": 432174},
    "FT4": {"80 m": 3575, "40 m": 7047.5, "30 m": 10140, "20 m": 14080, "17 m": 18104, "15 m": 21140, "12 m": 24919, "10 m": 28180, "6 m": 50318, "2 m": 144170},
    "FT2": {"80 m": 3582, "40 m": 7062, "30 m": 10144, "20 m": 14084, "17 m": 18108, "15 m": 21144, "12 m": 24923, "10 m": 28184},
}


def available():
    return all(shutil.which(name) for name in ("jt9", "ft8code", "ft4code"))


def fox_decoder():
    """The program that reads SuperFox, built by install.sh; None if it is not there."""
    path = Path(os.environ.get("EASYRIG_SUPERFOX", "/opt/easyrig/superfox")) / "sfrx"
    return path if os.access(path, os.X_OK) else None


# -- sending ----------------------------------------------------------------

def parse_tones(text, mode):
    """The tones from the answer of ft8code or ft4code, which prints them in groups below a headline."""
    line = text.rstrip().splitlines()[-1] if text.strip() else ""
    tones = [int(c) for c in re.sub(r"\D", "", line)]
    return tones if len(tones) == mode.count else None


async def tones_of(message, mode):
    """None if the message cannot be sent like this."""
    proc = await asyncio.create_subprocess_exec("ft8code" if mode.name == "FT8" else "ft4code", message, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    text = (await asyncio.wait_for(proc.communicate(), 10))[0].decode("ascii", "replace")
    # The program marks a message with a star that the others would read differently, for example a text that is too long.
    line = next((v for v in text.splitlines() if re.match(r"\s*1\. ", v)), "")
    return None if not line or re.search(r"\s\*\s+\d+\.", line) else parse_tones(text, mode)


@functools.lru_cache(maxsize=3)
def _pulse(bt, n):
    k = math.pi * math.sqrt(2 / math.log(2)) * bt
    return [(math.erf(k * (t + 0.5)) - math.erf(k * (t - 0.5))) / 2 for t in ((i - 1.5 * n + 0.5) / n for i in range(3 * n))]


def sound(tones, mode, hertz, rate=RATE):
    """The signal as 16 bit samples, hertz is its lowest tone."""
    n = round(mode.symbol * rate)
    pulse, step = _pulse(mode.bt, n), 2 * math.pi / n
    first, base = [p * step for p in pulse], 2 * math.pi * hertz / rate
    parts, known = [], {}
    padded = [tones[0], *tones, tones[-1]]
    for before, now, after in zip(padded, padded[1:], padded[2:]):
        key = (before, now, after)
        if key not in known:
            # What is left of the pulse before, the middle of this one and the beginning of the next.
            known[key] = [base + before * a + now * b + after * c for a, b, c in zip(first[2 * n:], first[n:2 * n], first[:n])]
        parts.append(known[key])
    phase = itertools.accumulate(itertools.chain.from_iterable(parts))
    out = array.array("h", [int(32000 * math.sin(p)) for p in phase])
    ramp = n // 8
    for i in range(ramp):  # no clicks
        soft = (1 - math.cos(math.pi * i / ramp)) / 2
        out[i] = int(out[i] * soft)
        out[-1 - i] = int(out[-1 - i] * soft)
    return out


# -- receiving --------------------------------------------------------------

class Resampler:
    """From 16 kHz to up/down of it, piece by piece."""

    def __init__(self, up, down, taps=24):
        self.up, self.down, self.taps = up, down, taps
        cut, size, middle = 0.92 / max(up, down), up * taps, (up * taps - 1) / 2
        window = [0.42 - 0.5 * math.cos(2 * math.pi * i / (size - 1)) + 0.08 * math.cos(4 * math.pi * i / (size - 1)) for i in range(size)]
        filt = [w * (math.sin(math.pi * cut * (i - middle)) / (math.pi * (i - middle)) if i != middle else cut) * up for i, w in enumerate(window)]
        self.phases = [filt[p::up][::-1] for p in range(up)]
        self.rest, self.at = array.array("h", bytes(2 * (taps - 1))), 0

    def feed(self, samples):
        data = self.rest + samples
        out, at, last = array.array("h"), self.at, (len(data) - self.taps + 1) * self.up
        mul, limit = operator.mul, 32767
        while at < last:
            start, phase = divmod(at, self.up)
            value = int(sum(map(mul, self.phases[phase], data[start:start + self.taps])))
            out.append(limit if value > limit else -limit if value < -limit else value)
            at += self.down
        used = len(data) - self.taps + 1
        self.rest, self.at = data[used:], at - used * self.up
        return out


def resampler(mode):
    return Resampler(3, 4) if mode.stretch == 1 else Resampler(3, 2)


def write_wav(path, samples):
    data = array.array("h", samples)
    if sys.byteorder == "big":
        data.byteswap()
    raw = data.tobytes()
    Path(path).write_bytes(b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, WORK, WORK * 2, 2, 16) + b"data" + struct.pack("<I", len(raw)) + raw)


def parse_line(line, mode, early=0.0):
    """One line of jt9: time, dB, DT, frequency, message."""
    m = re.match(r"\s*\d+\s+(-?\d+)\s+(-?\d+\.\d+)\s+(\d+)\s+[~+:]\s+(.*)", line)
    if not m:
        return None
    text = re.sub(r"\s{2,}.*$", "", m.group(4).strip())  # behind it stand remarks of the decoder such as "a1" or "? a3"
    if not text:
        return None
    db, late, hertz = int(m.group(1)), float(m.group(2)), int(m.group(3))
    if mode.stretch == 2:  # the reference bandwidth is stretched, too
        db, late, hertz = db + 3, late / 2, hertz * 2
    return {"db": db, "dt": round(late + (0.5 / mode.stretch) - mode.start - early, 1), "hz": hertz, "text": text}


async def decode(folder, samples, mode, early=0.0, depth=3, hertz=1500, call="", grid="", his_call="", his_grid="", progress=0):
    """All messages in the sound of one period (at WORK samples per second). early: seconds it starts before the period."""
    folder = Path(folder)
    write_wav(folder / "period.wav", samples)
    command = ["jt9", mode.flag, "-p", mode.period, "-d", str(depth), "-L", str(200 // mode.stretch), "-H", str(3000 // mode.stretch), "-f", str(hertz // mode.stretch),
               "-a", str(folder), "-t", str(folder), "-Q", str(progress)]
    for option, value in (("-c", call), ("-G", grid[:4]), ("-x", his_call), ("-g", his_grid[:4])):
        if value:
            command += [option, value]
    proc = await asyncio.create_subprocess_exec(*command, str(folder / "period.wav"), cwd=str(folder), stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        text = (await asyncio.wait_for(proc.communicate(), 14))[0].decode("ascii", "replace")
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    found = {}
    for line in text.splitlines():
        got = parse_line(line, mode, early)
        if got and got["text"] not in found:
            found[got["text"]] = got
    return sorted(found.values(), key=lambda g: g["hz"])


async def decode_fox(folder, samples, start):
    """The one wide signal of a SuperFox. Returns (messages, (callsign, signature) or None)."""
    folder, size = Path(folder), 15 * WORK
    path = folder / time.strftime("%y%m%d_%H%M%S.wav", time.gmtime(start))  # the program takes the time from the name
    write_wav(path, array.array("h", samples[:size]) + array.array("h", bytes(2 * max(0, size - len(samples)))))
    proc = await asyncio.create_subprocess_exec(str(fox_decoder()), "750", "100", str(path), cwd=str(folder), stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        text = (await asyncio.wait_for(proc.communicate(), 10))[0].decode("ascii", "replace")
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    finally:
        path.unlink(missing_ok=True)
    found, signed = {}, None
    for line in text.splitlines():
        got = parse_line(line, MODES["FT8"])
        if not got:
            continue
        mark = re.fullmatch(r"\$VERIFY\$ ([A-Z0-9/]{2,13}) (\d{6})", got["text"])
        if mark:
            signed = mark.groups()
        else:
            found.setdefault(got["text"], got)
    return list(found.values()), signed
