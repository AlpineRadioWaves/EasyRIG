"""Everything that talks to Hamlib: model list, abilities of a model, rigctld."""

import asyncio
import functools
import gzip
import json
import os
import re
import shutil
from pathlib import Path

from .bands import BANDS
from .tasks import gone

OWN = "/opt/easyrig/hamlib/bin"
NOT_RADIOS = {"Hamlib", "FLRig", "TRXManager", "N3FJP", "SDR Radio"}


class RigError(Exception):
    """Hamlib answered with an error code."""

    def __init__(self, code):
        super().__init__("Hamlib error %s" % code)
        self.code = code


def tool(name):
    """Prefer the Hamlib that the installer built over the one of the system."""
    own = os.path.join(os.environ.get("EASYRIG_HAMLIB", OWN), name)
    return own if os.access(own, os.X_OK) else shutil.which(name)


async def _output(name, *args):
    path = tool(name)
    if not path:
        return ""
    proc = await asyncio.create_subprocess_exec(path, *args, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 30)
    except asyncio.TimeoutError:
        return ""
    finally:
        await gone(proc)
    return out.decode("utf-8", "replace")


def parse_models(text):
    models = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s{2}(.{22}) (.{23}) (\S+)\s+(\S+)", line)
        if not m:
            continue
        maker, name = m.group(2).strip(), m.group(3).strip()
        if maker and name and maker not in NOT_RADIOS:
            models.append({"id": int(m.group(1)), "maker": maker, "name": name, "status": m.group(5)})
    return sorted(models, key=lambda x: (x["maker"].lower(), natural(x["name"])))


def natural(text):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in re.split(r"(\d+)", text) if p]


async def list_models():
    return parse_models(await _output("rigctl", "-l"))


def _hz(number, unit):
    return int(round(float(number) * {"Hz": 1, "kHz": 1e3, "MHz": 1e6}[unit]))


def parse_caps(text):
    """Turn `rigctl -m N -u` into what the web page needs to know."""
    def words(title):
        m = re.search(r"^%s:[ \t]*(.*)$" % re.escape(title), text, re.M)
        return m.group(1).split() if m else []

    def levels(title):
        found = {}
        for word in words(title):
            m = re.match(r"([A-Z0-9_]+)\((-?[\d.]+)\.\.(-?[\d.]+)/(-?[\d.]+)\)", word)
            if m:
                found[m.group(1)] = {"min": float(m.group(2)), "max": float(m.group(3)), "step": float(m.group(4))}
        return found

    widths, free = {}, []
    part = re.search(r"^Filters:(.*?)^Bandwidths:", text, re.M | re.S)
    for line in (part.group(1) if part else "").splitlines():
        m = re.match(r"\s+(?:([\d.]+) (Hz|kHz|MHz)|(ANY)):\s+(.*)", line)
        if m:
            for mode in m.group(4).split():
                if m.group(3):
                    free.append(mode)
                else:
                    widths.setdefault(mode, set()).add(_hz(m.group(1), m.group(2)))

    ranges = []
    for block in re.findall(r"^RX ranges #\d for [^\n]*\n(.*?)(?=^\S)", text, re.M | re.S):
        ranges += [(int(a), int(b)) for a, b in re.findall(r"(\d+) Hz - (\d+) Hz", block)]
    bands = [b[0] for b in BANDS if any(lo <= b[3] <= hi for lo, hi in ranges)]

    get, put = levels("Get level"), levels("Set level")
    if not put:
        put = {k: v for k, v in get.items() if k in words("Set level")}
    speed = re.search(r"^Serial speed:\s*(\d+)\.\.(\d+)", text, re.M)
    target = " ".join(words("Targetable features") + words("Targetable VFO"))
    return {
        "modes": [m for m in words("Mode list") if m],
        "get": sorted(get),
        "set": put,
        "funcs": sorted(set(words("Set functions"))),
        # Radios with two receivers call them Main and Sub.
        "vfos": next((pair for pair in (["VFOA", "VFOB"], ["Main", "Sub"]) if set(pair) <= set(words("VFO list"))), []),
        "split": any(w[0] in "YE" for w in words("Can set Split VFO")),
        "copy": "CPY" in words("VFO Ops"),
        "both": "FREQ" in target and "MODE" in target,
        "widths": {m: sorted(w) for m, w in widths.items()},
        "free": sorted(set(free)),
        "bands": bands,
        "preamp": [int(w[:-2]) for w in words("Preamp") if re.fullmatch(r"\d+dB", w)],
        "ants": connectors(text),
        "att": [int(w[:-2]) for w in words("Attenuator") if re.fullmatch(r"\d+dB", w)],
        "baud": int(speed.group(2)) if speed else 0,
        "slow": int(speed.group(1)) if speed else 0,
    }


def connectors(text):
    """The numbers of the antenna connectors, if there is more than one and they can be read and switched."""
    if not all(re.search(r"^Can %s Ant:\s*Y" % what, text, re.M) for what in ("get", "set")):
        return []
    found = {int(n) for line in re.findall(r"Antenna list:(.*)", text) for n in re.findall(r"\bANT([1-5])\b", line)}
    return sorted(found) if len(found) > 1 else []


async def model_caps(model):
    return parse_caps(await _output("rigctl", "-m", str(int(model)), "-u"))


@functools.lru_cache(maxsize=1)
def devices():
    """Radios and rotators of Hamlib with their abilities, see tools/make_devices.py.

    The simulation has to work without Hamlib, and asking Hamlib about every rotator would take too long.
    """
    return json.loads(gzip.decompress((Path(__file__).parent / "devices.json.gz").read_bytes()))


def sim_radio(model):
    return next(r for r in devices()["radios"] if r["id"] == model)


class Rigctld:
    """Client for rigctld's extended protocol: every answer ends with RPRT."""

    def __init__(self, reader, writer):
        self._in, self._out, self._lock = reader, writer, asyncio.Lock()

    @classmethod
    async def connect(cls, host, port):
        return cls(*await asyncio.wait_for(asyncio.open_connection(host, port), 3))

    def close(self):
        self._out.close()

    async def ask(self, command, timeout=8):
        """Send one command, return its answer as a dict; plain values are under ''."""
        async with self._lock:
            return await self._ask(command, timeout)

    async def ask_vfo(self, command):
        """Send a command that names its VFO, so that the other one can be set without switching to it."""
        async with self._lock:
            await self._ask("set_vfo_opt 1")
            try:
                return await self._ask(command)
            finally:
                await self._ask("set_vfo_opt 0")

    async def _ask(self, command, timeout=8):
        try:
            self._out.write(("+\\" + command + "\n").encode())
            await self._out.drain()
            result, first = {}, True
            while True:
                raw = await asyncio.wait_for(self._in.readline(), timeout)
                if not raw:
                    raise ConnectionError("rigctld closed the connection")
                line = raw.decode("utf-8", "replace").strip()
                end = re.search(r"RPRT (-?\d+)$", line)
                if end:
                    if int(end.group(1)):
                        raise RigError(int(end.group(1)))
                    if line.startswith("Reply:"):  # send_cmd puts its answer on the same line
                        result["Reply"] = line[6:end.start()].strip("\0 ")
                    return result
                if first:
                    first = False  # the echoed command
                elif ": " in line:
                    key, value = line.split(": ", 1)
                    result[key] = value
                elif line:
                    result[""] = line
        except asyncio.TimeoutError:
            # A late answer would be taken for the next one, so this connection is done.
            self._out.close()
            raise ConnectionError("rigctld does not answer")
