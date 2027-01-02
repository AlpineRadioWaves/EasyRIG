"""ARDOP over the sound card, with the free program ardopcf (MIT licence), see ardop/README.md.

It is connected like the modem for VARA: Pat talks to it through EasyRIG, which reads along. ardopcf tells on the same way
when it wants to transmit, and the radio is keyed here, where the same protections apply as for a voice.
"""

import asyncio
import os
import re
from pathlib import Path

from . import vara
from .device import NoDevice
from .tasks import end

WIDTHS = {200: 100, 500: 250, 1000: 500, 2000: 1000}  # bandwidth -> half of it, in Hz
CENTRE, VERSION = vara.CENTRE, "1.0.4.1.3"
LEAD = 240  # ms of tone in front of each frame, until the radio really transmits; usual are 120, but here the command goes over the CAT


def check_settings(raw):
    drive = int(raw.get("drive") if raw.get("drive") is not None else -10)
    if not -30 <= drive <= 0:
        raise ValueError("invalid")
    return {"enabled": bool(raw.get("enabled")), "drive": drive}


def width_of(modes):
    """The bandwidth from the list of Winlink; None if it is something else. A few tell none, they get along with 500 Hz."""
    found = re.fullmatch(r"ARDOP(?: (200|500|1000|2000))?", modes.upper().strip())
    return int(found.group(1) or 500) if found else None


def find(folder=None):
    for place in (os.environ.get("EASYRIG_ARDOP"), folder):
        path = Path(place or "/nonexistent") / "ardopcf"
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


class Modem(vara.Modem):
    """The modem for one connection."""
    name = "ardop"

    def __init__(self, conf, width, call, folder, audio, tx, rig, status, fail):
        super().__init__("varahf", conf, 2300, call, folder, audio, tx, rig, status, fail)
        self.kind, self.channel, self.half, self.width = "ardop", width, WIDTHS[width], 2400
        self._want, self._news, self._keyer, self._up = False, asyncio.Event(), None, False

    async def check(self):
        if not vara.CALL.fullmatch(self.call):
            raise NoDevice("adcall")
        if not self.audio.device:
            raise NoDevice("sound")
        if not self.program():
            raise NoDevice("noardop")

    def program(self):
        return find(self.folder)

    def pat(self, work):
        return {"ardop": {"addr": "127.0.0.1:%d" % self.port, "arq_bandwidth": {"Forced": False, "Max": self.channel}, "connect_requests": 10, "ptt_ctrl": False, "beacon_interval": 0, "cwid_enabled": False}}

    ANSWER = re.compile(r"DRIVELEVEL now \d+")

    def loudness(self):
        return max(1, round(100 * 10 ** (self.conf["drive"] / 20)))  # percent

    def arguments(self):
        return ["--nologfile", "--hostcommands", "CONSOLELOG 4;LEADER %d;DRIVELEVEL %d;ARQBW %dMAX" % (LEAD, self.loudness(), self.channel), str(self._modem), self.audio.device, self.audio.device]

    async def begin(self):
        self._keyer = asyncio.ensure_future(self._work())
        await super().begin()

    async def _ready(self):
        return self._up  # it takes one connection only, so it cannot be tried

    def _said(self, line):
        self._up = self._up or " listening on port" in line and line.startswith("ardopcf")

    def heard(self, line):
        """What the modem tells."""
        if line in ("PTT TRUE", "PTT FALSE"):
            self._want = line == "PTT TRUE"
            self._news.set()
        elif line in ("BUSY TRUE", "BUSY FALSE"):
            self.status(busy=line == "BUSY TRUE")
        elif line.startswith("NEWSTATE "):
            self.status(way={"ISS": "tx", "IRS": "rx"}.get(line.split()[1], ""))

    async def _work(self):
        """The button, one after the other: the radio may still be busy with the last one. Only what the modem wants now counts."""
        while True:
            await self._news.wait()
            self._news.clear()
            await self._key(self._want)

    async def finish(self, calm):
        quiet = await super().finish(calm)
        await end(self._keyer)
        if self.rig.keyed:  # it was just on its way
            quiet = await self.tx.modem_key(False)
        return quiet
