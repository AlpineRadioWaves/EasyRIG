"""How likely a station on short wave can be reached at this hour.

The calculation is done by VOACAP, the program behind the estimates of Winlink Express as well, in its
version for Linux (voacapl). It knows the average ionosphere of a month, not the conditions of today.
Nobody knows the antenna of the other side, so both count as 0 dBi.
"""

import asyncio
import json
import logging
import math
import os
import shutil
import tempfile
import time
from pathlib import Path

import aiohttp

from . import __version__
from .tasks import gone, over

log = logging.getLogger("easyrig.reach")
CYCLE = "https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json"
# Smoothed sunspot numbers as NOAA forecast them in December 2026, for stations without the internet.
SPOTS = ((2026.96, 80.9), (2027.04, 81.4), (2027.46, 76.8), (2028.04, 57.8), (2029.04, 32.9), (2030.04, 16.6))
NEED = {"pactor": 36, "varahf": 38, "packet": 40, "ardop": 41}  # signal to noise in 1 Hz that mail needs to flow, in dB
NARROW = 32  # the same for VARA with 500 Hz
SLOWER = 36  # and for ARDOP with up to 500 Hz
NEAR = 30  # km, below that the ionosphere does not matter
MOST = 11  # frequencies on one card


def program():
    """The program and the folder with its data."""
    base = Path(os.environ.get("EASYRIG_VOACAP", "/opt/easyrig/voacap"))
    found, data = base / "bin" / "voacapl", base / "share" / "voacapl" / "itshfbc"
    return (found, data) if found.is_file() and data.is_dir() else None


def way(a, b):
    """Distance in km and direction in degrees."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    d = lon2 - lon1
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d / 2) ** 2
    turn = math.degrees(math.atan2(math.sin(d) * math.cos(lat2), math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(d)))
    return round(12742 * math.asin(min(1, math.sqrt(h)))), round(turn) % 360


def need(modem, width=None):
    return NARROW if modem == "varahf" and width == 500 else SLOWER if modem == "ardop" and width in (200, 500) else NEED[modem]


def spots_then(moment):
    """The forecast that comes with EasyRIG."""
    year = moment.tm_year + moment.tm_yday / 366
    before = SPOTS[0]
    for point in SPOTS:
        if year < point[0]:
            part = max(0, (year - before[0]) / max(1e-6, point[0] - before[0]))
            return before[1] + part * (point[1] - before[1])
        before = point
    return before[1]


def _where(value, plus, minus):
    return "%.2f%s" % (abs(value), plus if value >= 0 else minus)


def cards(home, jobs, watts, spots, moment):
    """The input of VOACAP. jobs: (place, need, [MHz])"""
    hour = moment.tm_hour or 24
    lines = ["LINEMAX    9999       number of lines-per-page", "COEFFS    CCIR", "TIME      %5d%5d%5d%5d" % (hour, hour, 1, 1), "MONTH      %4d %5.2f" % (moment.tm_year, moment.tm_mon),
             "SUNSPOT   %5.1f" % spots, "LABEL     EASYRIG             GATEWAY", "FPROB      1.00 1.00 1.00 0.00"]
    lines += ["ANTENNA   %5d%5d%5d%5d%10.3f[%-21s]%5.1f%10.4f" % (n, n, 2, 30, 0, "default/isotrope", 0, power) for n, power in ((1, watts / 1000), (2, 0))]
    for place, needed, freqs in jobs:
        spot = "%6s%10s%10s%10s" % (_where(home[0], "N", "S"), _where(home[1], "E", "W"), _where(place[0], "N", "S"), _where(place[1], "E", "W"))
        lines += ["CIRCUIT   " + spot + "  S     0", "SYSTEM       1. 145. 3.00  90. %4.1f 3.00 0.10" % needed,
                  "FREQUENCY " + "".join("%5.2f" % f for f in [*freqs, *[0] * (MOST - len(freqs))]), "METHOD       20    0", "EXECUTE"]
    return "\n".join([*lines, "QUIT", ""])


def results(text):
    """Per job the reliability in percent and the signal to noise ratio in dB, in the order of the frequencies."""
    found, snr = [], []
    for line in text.splitlines():
        words = line.split()
        if len(words) < 3 or words[-1] not in ("SNR", "REL"):
            continue
        values = [None if w == "-" else float(w) for w in words[1:-1]]  # the first one is for the MUF
        if words[-1] == "SNR":
            snr = values
        else:
            found.append([None if r is None or s is None else (round(100 * r), round(s)) for r, s in zip(values, snr)])
    return found


class Reach:
    def __init__(self):
        self._known, self._basis, self._spots, self._lock = {}, None, (0, None), None

    async def spots(self, moment):
        """The forecast of NOAA for this month; without the internet that of last time or our own."""
        at, days = self._spots
        if time.monotonic() - at > (7 * 86400 if days else 3600) or not at:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), trust_env=True, headers={"User-Agent": "EasyRIG/" + __version__}) as http:
                    async with http.get(CYCLE) as answer:
                        if answer.status == 200:
                            days = {str(r["time-tag"])[:7]: float(r["predicted_ssn"]) for r in json.loads(await answer.text())}
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError, TypeError) as err:
                log.warning("sunspots: %s", str(err)[:200] or type(err).__name__)
            self._spots = (time.monotonic(), days)
        value = (days or {}).get(time.strftime("%Y-%m", moment), spots_then(moment))
        return round(min(250.0, max(0.0, value)), 1)

    async def rate(self, home, rows, watts, moment=None):
        """rows: (place, kHz, need). For each (percent, dB) or None. Without the program there is nothing at all."""
        tool, moment = program(), moment or time.gmtime()
        if not tool or not home:
            return None
        self._lock = self._lock or asyncio.Lock()
        async with self._lock:
            basis = (tuple(home), watts, moment[:4], await self.spots(moment))
            if basis != self._basis:
                self._known, self._basis = {}, basis
            keys = [None if not place or not 1600 <= khz <= 30000 or way(home, place)[0] < NEAR else (tuple(place), needed, round(min(29.99, khz / 1000), 2)) for place, khz, needed in rows]
            groups = {}
            for key in {k for k in keys if k and k not in self._known}:
                groups.setdefault(key[:2], []).append(key[2])
            jobs = [(place, needed, sorted(freqs)[n:n + MOST]) for (place, needed), freqs in groups.items() for n in range(0, len(freqs), MOST)]
            if jobs:
                found = await self._run(tool, cards(home, jobs, watts, basis[3], moment))
                if len(found) != len(jobs):
                    log.error("VOACAP: %d of %d results", len(found), len(jobs))
                    return None
                for (place, needed, freqs), values in zip(jobs, found):
                    self._known.update({(place, needed, f): v for f, v in zip(freqs, values)})
            return [self._known.get(k) if k else None for k in keys]

    async def _run(self, tool, text):
        work = Path(tempfile.mkdtemp(prefix="reach-"))
        process = None
        try:
            (work / "in.dat").write_text(text, "ascii")
            process = await asyncio.create_subprocess_exec(str(tool[0]), "--run-dir=%s" % work, str(tool[1]), "in.dat", "out.txt", cwd=str(work),
                                                           stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await over(process, 60)
            return results((work / "out.txt").read_text("ascii", "replace"))
        except (OSError, asyncio.TimeoutError) as err:
            log.error("VOACAP: %s", err or "timeout")
            return []
        finally:
            if process and process.returncode is None:
                await gone(process)
            shutil.rmtree(work, ignore_errors=True)
