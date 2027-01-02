"""The signals of FT8, FT4 and FT2, and of the slow modes JT9, JT65, FST4 and Q65: from text to sound and from sound to text.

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
import tempfile
import time

from .tasks import gone
from pathlib import Path

RATE = 16000  # of the sound in EasyRIG
WORK = 12000  # of the decoder
SEARCH = 1400  # Hz beside the receive frequency in which FST4 and Q65 are looked for


class Mode:
    def __init__(self, name, slot, symbol, tones, bt, start, listen, stretch, flag, period, spacing=None, kinds=8, sub=""):
        self.name, self.slot = name, slot  # length of a period in seconds
        self.symbol, self.count, self.bt = symbol, tones, bt  # seconds per symbol, symbols per message
        self.start = start  # when the signal starts within the period
        self.listen = listen  # when decoding starts
        self.stretch, self.flag, self.period = stretch, flag, period  # for jt9
        self.length = tones * symbol
        self.spacing = spacing or 1 / symbol  # Hz between two tones
        self.kinds, self.sub = kinds, sub  # how many different tones there are; letter of the kind of Q65
        self.slow = slot >= 15 and name != "FT8"  # jt9 then tells the time from the beginning of the signal
        self.wide = math.ceil(kinds * self.spacing)  # Hz on the air
        self.watch = max(360, 10 * slot)  # seconds after which somebody has to touch something again


def _slow(name, slot, symbol, tones, bt, flag, kinds, spread=1, sub=""):
    """The signal begins after one second, in the short periods after half a second. Shortly after its end everybody decodes."""
    start = 0.5 if slot == 15 or slot == 30 and name == "Q65" else 1.0
    end = start + tones * symbol
    return Mode(name, float(slot), symbol, tones, bt, start, end + min(2.2, 0.45 * (slot - end)), 1, flag, str(slot), spread / symbol, kinds, sub)


MODES = {
    "FT8": Mode("FT8", 15.0, 0.16, 79, 2.0, 0.5, 13.5, 1, "-8", "15"),
    "FT4": Mode("FT4", 7.5, 0.048, 105, 1.0, 0.5, 6.0, 1, "-5", "7", kinds=4),
    "FT2": Mode("FT2", 3.75, 0.024, 105, 1.0, 0.1, 2.95, 2, "-5", "7", kinds=4),
    "JT9": _slow("JT9", 60, 6912 / 12000, 85, 0, "-9", 9),
    "JT65": _slow("JT65", 60, 4096 / 11025, 126, 0, "-6", 66),
}
# These come with periods of different length, Q65 also with its tones more or less far apart.
KINDS = {"FST4": {str(slot): _slow("FST4", slot, size / 12000, 160, 2.0, "-7", 4) for slot, size in ((15, 720), (30, 1680), (60, 3888), (120, 8200))},
         "Q65": {"%d%s" % (slot, sub): _slow("Q65", slot, size / 12000, 85, 0, "-3", 65, 2 ** i, sub)
                 for slot, size in ((15, 1800), (30, 3600), (60, 7200), (120, 16000)) for i, sub in enumerate("ABCDE") if 65 * 2 ** i * 12000 / size < 2000}}
USUAL = {"FST4": "60", "Q65": "60A"}
NAMES = (*MODES, *KINDS)


def mode_of(name, kind=""):
    """kind: which one of those that come in several kinds."""
    return MODES[name] if name in MODES else KINDS[name].get(kind) or KINDS[name][USUAL[name]]


# Where the others are, in kHz. FT2 is new, its places may still change.
DIAL = {
    "FT8": {"160 m": 1840, "80 m": 3573, "60 m": 5357, "40 m": 7074, "30 m": 10136, "20 m": 14074, "17 m": 18100, "15 m": 21074, "12 m": 24915, "10 m": 28074,
            "6 m": 50313, "4 m": 70154, "2 m": 144174, "70 cm": 432174},
    "FT4": {"80 m": 3575, "40 m": 7047.5, "30 m": 10140, "20 m": 14080, "17 m": 18104, "15 m": 21140, "12 m": 24919, "10 m": 28180, "6 m": 50318, "2 m": 144170},
    "JT9": {"160 m": 1839, "80 m": 3572, "40 m": 7078, "30 m": 10140, "20 m": 14078, "17 m": 18104, "15 m": 21078, "12 m": 24919, "10 m": 28078, "6 m": 50312, "4 m": 70104},
    "JT65": {"160 m": 1838, "80 m": 3570, "40 m": 7076, "30 m": 10138, "20 m": 14076, "17 m": 18102, "15 m": 21076, "12 m": 24917, "10 m": 28076, "6 m": 50310, "4 m": 70102,
             "2 m": 144120, "70 cm": 432065, "23 cm": 1296065},
    "FT2": {"80 m": 3582, "40 m": 7062, "30 m": 10144, "20 m": 14084, "17 m": 18108, "15 m": 21144, "12 m": 24923, "10 m": 28184},
}


# FST4 has a place of its own only on 160 m, Q65 only from 6 m on. Elsewhere they go where the other narrow ones are.
DIAL["FST4"] = {**DIAL["JT9"]}
DIAL["Q65"] = {**DIAL["JT9"], "6 m": 50275, "2 m": 144116, "70 cm": 432065, "23 cm": 1296065}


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


async def _ask(*command, cwd=None):
    proc = await asyncio.create_subprocess_exec(*command, cwd=cwd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        return (await asyncio.wait_for(proc.communicate(), 20))[0].decode("ascii", "replace")
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            await gone(proc)
        raise


# JT65: in these of its 126 symbols the tone for synchronising is sent, in the others the message.
SYNC65 = "100110001111110101000101100100011100111101101111000110101011001101010100100000011000000011010010110101010011001001000011111111"


async def _slow_tones(message, mode):
    if mode.name in ("JT9", "JT65"):
        text = await _ask("jt9code" if mode.name == "JT9" else "jt65code", message)
        line = next((v for v in text.splitlines() if re.match(r"\s*1\. ", v)), "")
        # Behind the message stands what the others would read. Whatever does not fit comes out differently.
        if line.split(".", 1)[-1].split()[:2 * len(message.split())] != message.split() * 2:
            return None
        found = [int(v) for v in re.findall(r"\d+", re.split(r"(?i)channel symbols", text)[-1])]
        if mode.name == "JT9":
            return found if len(found) == mode.count else None
        data = iter(found)
        return [0 if c == "1" else next(data) + 2 for c in SYNC65] if len(found) == SYNC65.count("0") else None
    # These two carry the same messages as FT8, whose program tells whether one fits.
    if not await tones_of(message, MODES["FT8"]):
        return None
    if mode.name == "Q65":
        found = [int(v) for v in re.findall(r"\d+", (await _ask("q65code", message)).rpartition("total)")[2])]
        return found if len(found) == mode.count else None
    with tempfile.TemporaryDirectory(prefix="easyrig-fst4-") as folder:  # the program writes a file with the sound as well, but of another length
        text = await _ask("fst4sim", message, "15", "1500", "0.0", "0.1", "1.0", "1", "99", "F", cwd=folder)
    found = [int(c) for line in text.splitlines() if re.fullmatch(r"\s*[0-3]{10}\s*", line) for c in line.strip()]
    return found if len(found) == mode.count else None


async def tones_of(message, mode):
    """None if the message cannot be sent like this."""
    if mode.slow:
        return await _slow_tones(message, mode)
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
    if not mode.bt:  # the older ones change from tone to tone at once
        steps = [2 * math.pi * (hertz + tone * mode.spacing) / rate for tone in tones]
        return _soft(itertools.chain.from_iterable(itertools.repeat(step, n) for step in steps), n)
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
    return _soft(itertools.chain.from_iterable(parts), n)


def _soft(steps, n):
    """From the steps of the phase to the sound, n samples for each symbol."""
    phase = itertools.accumulate(steps)
    out = array.array("h")
    while True:  # in pieces, because five minutes of sound would need a lot of memory otherwise
        piece = [int(32000 * math.sin(p)) for p in itertools.islice(phase, 1 << 16)]
        if not piece:
            break
        out.extend(piece)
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
    m = re.match(r"\s*\d+\s+(-?\d+)\s+(-?\d+\.\d+)\s+(\d+)\s+[~+:`@#]\s+(.*)", line)
    if not m:
        return None
    text = re.sub(r"\s{2,}.*$", "", m.group(4).strip())  # behind it stand remarks of the decoder such as "a1" or "? a3"
    if not text:
        return None
    db, late, hertz = int(m.group(1)), float(m.group(2)), int(m.group(3))
    if mode.stretch == 2:  # the reference bandwidth is stretched, too
        db, late, hertz = db + 3, late / 2, hertz * 2
    if mode.slow:
        return {"db": db, "dt": round(late - early, 1), "hz": hertz, "text": text}
    return {"db": db, "dt": round(late + (0.5 / mode.stretch) - mode.start - early, 1), "hz": hertz, "text": text}


async def decode(folder, samples, mode, early=0.0, depth=3, hertz=1500, call="", grid="", his_call="", his_grid="", progress=0, near=False):
    """All messages in the sound of one period (at WORK samples per second). early: seconds it starts before the period.
    near: FST4 and Q65 only look around hertz, which takes much less time."""
    folder = Path(folder)
    if mode.name in ("FST4", "Q65") and not near:
        hertz = 1600  # the middle of what is searched
    low, high = (max(100, hertz - 100), hertz + 100) if near and mode.name == "FST4" else (200, 3000)
    write_wav(folder / "period.wav", samples)
    command = ["jt9", mode.flag, "-p", mode.period, "-d", str(depth), "-L", str(low // mode.stretch), "-H", str(high // mode.stretch), "-f", str(hertz // mode.stretch),
               "-a", str(folder), "-t", str(folder), "-Q", str(progress)]
    if mode.name == "JT9":
        command += ["-S", "200"]
    elif mode.name in ("FST4", "Q65"):
        command += ["-F", str(100 if near else SEARCH)]
    if mode.sub:
        command += ["-b", mode.sub]
    for option, value in (("-c", call), ("-G", grid[:4]), ("-x", his_call), ("-g", his_grid[:4])):
        if value:
            command += [option, value]
    proc = await asyncio.create_subprocess_exec(*command, str(folder / "period.wav"), cwd=str(folder), stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        text = (await asyncio.wait_for(proc.communicate(), max(14, mode.slot * 0.6)))[0].decode("ascii", "replace")
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if proc.returncode is None:
            await gone(proc)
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
            await gone(proc)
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
