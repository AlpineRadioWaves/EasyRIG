"""VARA HF and VARA FM over the sound card, with the free program xara (MIT licence).

It is the version of https://github.com/CowboyPilot/xara, which continues the work of x0rro. It
offers the same two TCP ports as VARA, and Pat talks to them. EasyRIG sits in between and reads
along, so that the page can show how good the connection is. To transmit it has to ask EasyRIG.

python3 -m easyrig.vara FOLDER downloads it for this computer.
"""

import asyncio
import contextlib
import hashlib
import io
import logging
import os
import platform
import re
import shutil
import socket
import struct
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from . import pat
from .audio import Output
from .device import NoDevice
from .keying import Keying
from .tasks import end, gone

log = logging.getLogger("easyrig.vara")
VERSION = "1.3.0"
URL = "https://github.com/CowboyPilot/xara/releases/download/v%s/" % VERSION
FILES = {
    "x86_64": ("xara-1.3.0-x86_64-unknown-linux-gnu.tar.xz", "32e76a9f67e3eca0ebf37cab94d07b9c3949042c0315c4dbe76154a54a2b44a9"),
    "aarch64": ("xara-1.3.0-aarch64-unknown-linux-gnu.tar.xz", "04f3c4f9bc9e7b57d903b067d929b34e01838c1ea851fa92a1eafcbcdfc77f0b"),
    "armv7l": ("xara-1.3.0-armv7-unknown-linux-gnueabihf.tar.xz", "61c154be792be3347401d5032490bd20fd7f2a29e98be975b4a53959ae77e06c"),
}
HF = {500: 250, 2300: 1150, 2750: 1375}  # bandwidth -> half of it, in Hz
FM = {"narrow": 6500, "wide": 8000}
CENTRE = 1500
LOWEST = -30  # dB, more is not possible with xara
CALL = re.compile(r"(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,7}(-(\d{1,2}|[RTXL]))?")


def check_settings(raw):
    drive = int(raw.get("drive") if raw.get("drive") is not None else -10)
    if not LOWEST <= drive <= 0:
        raise ValueError("invalid")
    return {"enabled": bool(raw.get("enabled")), "drive": drive, "licence": bool(raw.get("licence"))}


def width_of(modes):
    """The kind of channel from the list of Winlink; None if it is something else."""
    word = modes.upper()
    if word.startswith("VARA FM"):
        return "wide" if "WIDE" in word else "narrow"
    found = re.fullmatch(r"VARA(?: (500|2300|2750))?", word)
    return int(found.group(1) or 2300) if found else None


# -- the program --------------------------------------------------------------


def find(folder):
    for place in (os.environ.get("EASYRIG_XARA"), folder):
        path = Path(place or "/nonexistent") / ("xara-" + VERSION)
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def wanted():
    machine = {"amd64": "x86_64", "arm64": "aarch64", "armv8l": "armv7l"}.get(platform.machine().lower(), platform.machine().lower())
    if machine == "aarch64" and struct.calcsize("P") == 4:
        machine = "armv7l"
    if platform.system() != "Linux" or machine not in FILES:
        raise NoDevice("noxara")
    return FILES[machine]


async def fetch(folder):
    """Get, check and store the program. Returns its path."""
    name, checksum = wanted()
    try:
        data = await pat.download(URL + name)
    except pat.PatError:
        raise NoDevice("xara")

    def store():
        if hashlib.sha256(data).hexdigest() != checksum:
            raise NoDevice("xara")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as tar:
            content = next(tar.extractfile(m).read() for m in tar if m.isfile() and m.name.count("/") == 1 and m.name.endswith("/xara"))
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".xara-")
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        os.chmod(tmp, 0o755)
        target = folder / ("xara-" + VERSION)
        os.replace(tmp, target)
        for old in folder.glob("xara-*"):
            if old != target:
                old.unlink()
        return target

    folder = Path(folder)
    try:
        return await asyncio.get_running_loop().run_in_executor(None, store)
    except (OSError, StopIteration, RuntimeError, tarfile.TarError, EOFError, ImportError) as err:
        log.error("xara: %s", err)
        raise NoDevice("xara")


# -- the modem ----------------------------------------------------------------


def port_pair():
    """Two free ports in a row, as VARA has them for commands and data."""
    for _ in range(100):
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0))
            port = a.getsockname()[1]
            if port < 65000 and port % 10 != 9:  # for ARDOP Pat finds the second one by adding one to the last digit
                try:
                    b.bind(("127.0.0.1", port + 1))
                    return port
                except OSError:
                    pass
    raise NoDevice("xara")


class Modem:
    """The modem for one connection."""
    name = "xara"

    def __init__(self, kind, conf, width, call, folder, audio, tx, rig, status, fail):
        """status(**news): what the page shows about the connection. fail(why): it cannot go on."""
        self.fm = kind == "varafm"
        self.kind, self.conf, self.channel, self.call, self.folder = kind, conf, width, call, Path(folder)
        self.audio, self.tx, self.rig, self.status, self.fail = audio, tx, rig, status, fail
        self.modes, self.tone = (("PKTFM", "FM"), 0) if self.fm else (("PKTUSB", "USB"), CENTRE)
        self.half = FM[width] if self.fm else HF[width]
        self.width = 0 if self.fm else 2400 if width < 2750 else 2700
        self.keying, self.port, self._modem = Keying(rig, self._key), 0, 0
        self._process, self._servers, self._tasks, self._held, self._over, self._used = None, [], [], False, False, 0
        self._last = ""
        self._control, self._ours = None, 0  # the way to the modem, and how many of its answers are for us

    async def check(self):
        if not CALL.fullmatch(self.call):
            raise NoDevice("call")
        if not self.audio.device:
            raise NoDevice("sound")
        if not find(self.folder):
            await fetch(self.folder)

    def pat(self, work):
        return {self.kind: {"addr": "127.0.0.1:%d" % self.port, **({} if self.fm else {"bandwidth": self.channel}), "ptt_ctrl": False}}

    def sound(self):
        return ["--audio", "alsa", "--capture", self.audio.device, "--playback", self.audio.device]

    def program(self):
        return find(self.folder)

    def arguments(self):
        return ["--call", self.call, *(["--fm", self.channel] if self.fm else ["--hf", str(self.channel)]), *self.sound(), "--radio", "--drive-db", str(self.conf["drive"]),
                "--ptt", "rigctld:127.0.0.1:%d" % self.keying.port, "--ptt-lead-ms", "50", "--ptt-max-s", "20", "--addr", "127.0.0.1", "--port", str(self._modem), "--kiss-port", "off",
                "--waveform", "legacy", *(["--registered"] if self.conf["licence"] else [])]

    async def begin(self):
        self._held = True
        await self.audio.hold()  # the modem needs the sound card for itself, a few milliseconds decide here
        await self.keying.start()
        self._modem, self.port = port_pair(), 0
        env = {k: v for k, v in os.environ.items() if not k.startswith("EASYRIG")}
        try:
            self._process = await asyncio.create_subprocess_exec(str(self.program()), *self.arguments(), cwd="/", env={**env, "LC_ALL": "C", "XDG_CONFIG_HOME": "/nonexistent"},  # no settings but ours
                                                                 stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except OSError as err:
            log.error("%s: %s", self.name, err)
            raise NoDevice(self.name)
        self._tasks = [asyncio.ensure_future(self._read())]
        for _ in range(100):
            if self._process.returncode is not None:
                break
            if await self._ready():
                break
            await asyncio.sleep(0.1)
        if self._process.returncode is not None or not await self._between():
            log.error("%s: %s", self.name, self._last)
            raise NoDevice("sound" if re.search(r"snd_|ALSA|audio|playback|capture", self._last) else self.name)

    async def _ready(self):
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", self._modem)
            writer.close()
            return True
        except OSError:
            return False

    async def _read(self):
        while True:
            line = await self._process.stdout.readline()
            if not line:
                break
            self._last = line.decode("utf-8", "replace").strip() or self._last
            log.debug("%s: %s", self.name, self._last)
            self._said(self._last)
        if not self._over:
            await self.tx.modem_key(False)
            if self.port:
                log.error("%s: %s", self.name, self._last)
                self.fail("md_" + self.name)

    def _said(self, line):
        """A line of its output."""

    LOUD, ANSWER = "DRIVELEVEL %d", re.compile("OK|WRONG")

    def loudness(self):
        """The level for the sound that it sends, as this modem counts it."""
        return self.conf["drive"]

    def drive(self, level):
        """Also in the middle of a connection. The answer is not for Pat, who has not asked."""
        self.conf = {**self.conf, "drive": level}
        if self._control and not self._control.is_closing():
            self._control.write((self.LOUD % self.loudness()).encode() + b"\r")
            self._ours += 1

    # -- between Pat and the modem ------------------------------------------

    async def _between(self):
        for _ in range(20):
            pair, servers = port_pair(), []
            try:
                for offset in (0, 1):
                    servers.append(await asyncio.start_server(lambda r, w, n=offset: self._pass(r, w, n), "127.0.0.1", pair + offset))
                self.port, self._servers = pair, servers
                return True
            except OSError:
                for server in servers:
                    server.close()
        return False

    async def _pass(self, reader, writer, offset):
        """offset 0: commands, 1: the data."""
        task = asyncio.current_task()
        self._tasks.append(task)
        try:
            back, out = await asyncio.open_connection("127.0.0.1", self._modem + offset)
        except OSError:
            writer.close()
            return

        if not offset:
            self._control, self._ours = out, 0

        async def carry(source, target, look=None):
            rest = b""
            with contextlib.suppress(OSError, ConnectionError):
                while True:
                    data = await source.read(65536)
                    if not data:
                        break
                    if look:
                        *lines, rest = (rest + data).split(b"\r")
                        data = b""
                        for line in lines:
                            word = line.decode("latin-1").strip()
                            if self._ours and self.ANSWER.fullmatch(word):
                                self._ours -= 1
                                continue
                            look(word)
                            data += line + b"\r"
                    target.write(data)
                    await target.drain()
            target.close()

        both = [asyncio.ensure_future(carry(reader, out)), asyncio.ensure_future(carry(back, writer, None if offset else self.heard))]
        try:
            await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
        finally:
            await end(*both)
            writer.close()
            out.close()

    def heard(self, line):
        """What the modem tells about the connection."""
        found = re.fullmatch(r"BITRATE \((\d+)\)\s+(\d+) bps (TX|RX)", line)
        if found:
            self.status(level=int(found.group(1)), bps=int(found.group(2)), way=found.group(3).lower())
        elif re.fullmatch(r"SN -?\d+(\.\d+)?", line):
            self.status(sn=round(float(line[3:]), 1))
        elif line in ("BUSY ON", "BUSY OFF"):
            self.status(busy=line == "BUSY ON")

    # -- transmitting ---------------------------------------------------------

    async def _key(self, on):
        self._used = time.monotonic()
        return await self.tx.modem_key(on and not self._over)

    async def finish(self, calm):
        """calm: the goodbye may still go out."""
        until = time.monotonic() + 8
        while calm and self._process and self._process.returncode is None and time.monotonic() < until and (self.rig.keyed or time.monotonic() - self._used < 2):
            await asyncio.sleep(0.1)
        self._over = True
        quiet = await self.tx.modem_key(False)
        process, self._process = self._process, None
        if process and process.returncode is None:
            await gone(process)
        self.keying.stop()
        for server in self._servers:
            server.close()
        await end(*self._tasks)
        if self._held:
            self.audio.free()
        return quiet


if __name__ == "__main__":
    if not find(Path(sys.argv[1])):
        try:
            asyncio.run(fetch(sys.argv[1]))
        except NoDevice as err:
            sys.exit("xara: " + str(err))
