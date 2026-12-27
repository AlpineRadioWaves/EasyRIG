"""What the transceiver and the rotator have in common: Hamlib's server process and staying connected."""

import asyncio
import logging
import os
import re
import socket
import time

from . import hamlib
from .tasks import end

log = logging.getLogger("easyrig.device")


class NoDevice(Exception):
    """The reason is a word that the page translates: hamlib, cable, rights, busy or silent."""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_port(port):
    if port.startswith("/dev/"):
        if not os.path.exists(port):
            raise NoDevice("cable")
        if not os.access(port, os.R_OK | os.W_OK):
            raise NoDevice("rights")


def valid_port(text):
    port = str(text or "")
    if port and not re.fullmatch(r"/dev/[A-Za-z0-9_./:+-]{1,200}|[A-Za-z0-9.-]{1,100}:\d{1,5}", port) or ".." in port:
        raise ValueError("port")
    return port


class Device:
    title = "device"

    def __init__(self, config, sim, changed=None):
        self.config, self.sim = config, sim
        self.state, self.changed = {}, changed or asyncio.Event()
        self._link = self._proc = self._task = None
        self._reset("offline")

    # What differs: _reset(status, error), _wanted(), _connect(), _poll()

    def _note(self):
        self.changed.set()

    def _put(self, key, value):
        if self.state.get(key) != value:
            self.state[key] = value
            self._note()

    def start(self):
        self._task = asyncio.ensure_future(self._run())

    async def stop(self):
        task, self._task = self._task, None
        await end(task)
        await self._hang_up()

    async def restart(self):
        await self.stop()
        self._reset("connecting")
        self.start()

    def _pause(self):
        """Seconds until the next attempt after a lost connection."""
        return 5

    async def _hang_up(self):
        if self._link:
            self._link.close()
            self._link = None
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()

    async def _run(self):
        while True:
            try:
                if not self._wanted():
                    self._reset("unset")
                    return
                await self._connect()
                await self._poll()
            except asyncio.CancelledError:
                raise
            except Exception as err:  # whatever happens to the device, the server keeps running
                log.warning("%s: %s", self.title, err)
                await self._hang_up()
                self._reset("offline", str(err) if isinstance(err, NoDevice) else "silent")
            await asyncio.sleep(self._pause())

    async def _launch(self, name, conf, *extra):
        """Start rigctld or rotctld for this device and connect to it."""
        path = hamlib.tool(name)
        if not path:
            raise NoDevice("hamlib")
        check_port(conf["port"])
        port = free_port()
        args = [path, "-m", str(conf["model"]), "-T", "127.0.0.1", "-t", str(port)]
        if conf["port"]:
            args += ["-r", conf["port"]]
        if conf["baud"]:
            args += ["-s", str(conf["baud"])]
        self._proc = await asyncio.create_subprocess_exec(
            *args, *extra, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        self._link = await self._wait_for(port)
        asyncio.ensure_future(self._drain(self._proc))

    async def _wait_for(self, port):
        until = time.monotonic() + 20
        while time.monotonic() < until:
            if self._proc.returncode is not None:
                text = (await self._proc.stderr.read()).decode(errors="replace").strip()
                lines = [ln for ln in text.splitlines() if "error" in ln.lower()] or text.splitlines()
                raise RuntimeError(lines[-1].strip() if lines else "Hamlib stopped")
            try:
                return await hamlib.Rigctld.connect("127.0.0.1", port)
            except (OSError, asyncio.TimeoutError):
                await asyncio.sleep(0.2)
        raise RuntimeError("Hamlib does not start")

    @staticmethod
    async def _drain(proc):
        while await proc.stderr.read(4096):
            pass
