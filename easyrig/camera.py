"""One or two cameras to have an eye on the station. A camera only runs while somebody looks; nothing is ever recorded."""

import asyncio
import json
import logging
import os
import re
import struct
import sys
import zipfile
from pathlib import Path

from .tasks import end

log = logging.getLogger("easyrig.camera")
MOST = 2
RATES = (1, 2, 5, 10, 15)
START = {"on": True, "name": "", "size": [640, 480], "fps": 5, "turn": False}
WAIT = 2  # seconds without a viewer until the camera is switched off
LOOK = 5  # seconds between two looks whether one was plugged in
SIMULATED = [{"id": "sim1", "model": "USB Camera (Simulation)", "sizes": [[320, 240], [640, 480], [1280, 720]]}, {"id": "sim2", "model": "HD Webcam (Simulation)", "sizes": [[640, 480], [1280, 720]]}]
NAME = r"sim[12]|/dev/(v4l/by-(id|path)/[A-Za-z0-9_.:+-]{1,200}|video\d{1,3})"


def check_settings(raw):
    """What is set for each camera by its name, also for those that are not plugged in at the moment."""
    found = {}
    for name, c in list((raw.get("cams") or {}).items())[:20]:
        size, fps = [int(v) for v in c.get("size") or START["size"]], int(c.get("fps") or START["fps"])
        if not re.fullmatch(NAME, str(name)) or ".." in name or len(size) != 2 or not 160 <= size[0] <= 1920 or not 90 <= size[1] <= 1200 or fps not in RATES:
            raise ValueError("invalid")
        found[name] = {"on": c.get("on") is True, "name": " ".join(str(c.get("name") or "").split())[:30], "size": size, "fps": fps, "turn": c.get("turn") is True}
    return {"users": raw.get("users") is True, "cams": found}


class Camera:
    """The pictures of one camera for everybody who looks."""

    def __init__(self, hub, name):
        self.hub, self.name = hub, name
        self._viewers, self._task, self._proc, self._idle = set(), None, None, None
        self.error = ""

    def listen(self):
        pictures = asyncio.Queue(maxsize=1)  # who is slow gets fewer pictures, not old ones
        self._viewers.add(pictures)
        if self._idle:
            self._idle.cancel()
            self._idle = None
        if not self._task or self._task.done():
            self._task = asyncio.ensure_future(self._run())
        return pictures

    def leave(self, pictures):
        self._viewers.discard(pictures)
        if not self._viewers and not self._idle:
            self._idle = asyncio.get_running_loop().call_later(WAIT, lambda: asyncio.ensure_future(self._rest()))

    async def _rest(self):
        self._idle = None
        if not self._viewers:
            await self.stop()

    async def stop(self):
        task, self._task = self._task, None
        await end(task)
        await self._kill()

    async def restart(self):
        await self.stop()
        if self._viewers:
            self._task = asyncio.ensure_future(self._run())

    async def _kill(self):
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            proc.stdin.close()  # it switches the camera off and ends
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()

    def _give(self, what):
        for pictures in self._viewers:
            if pictures.full():
                pictures.get_nowait()
            pictures.put_nowait(what)

    async def _run(self):
        while True:
            try:
                await (self._pretend() if self.hub.sim else self._receive())
            except asyncio.CancelledError:
                raise
            except Exception as err:  # whatever happens to a camera, the station keeps running
                word = str(err) if re.fullmatch(r"cam_\w+", str(err)) else "cam_silent"
                log.warning("camera %s: %s", self.name, err or type(err).__name__)
                self._give(word)
            await self._kill()
            await asyncio.sleep(4)

    async def _receive(self):
        conf = self.hub.settings(self.name)
        self._proc = proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "easyrig.camera_worker", cwd=str(Path(__file__).parent.parent),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        proc.stdin.write(json.dumps({"path": self.name, "size": conf["size"], "fps": conf["fps"]}).encode() + b"\n")
        try:
            while True:
                size = struct.unpack(">I", await asyncio.wait_for(proc.stdout.readexactly(4), 20))[0]
                data = await proc.stdout.readexactly(size)
                if data[:1] == b"I":
                    self._give(data[1:])
                elif json.loads(data[1:]).get("error"):
                    raise RuntimeError(json.loads(data[1:])["error"])
        except (asyncio.IncompleteReadError, asyncio.TimeoutError):
            raise RuntimeError("cam_silent") from None

    async def _pretend(self):
        with zipfile.ZipFile(Path(__file__).parent / "simcam.zip") as z:
            films = [z.read(n) for n in sorted(z.namelist()) if n.startswith(self.name)]
        while True:
            for picture in films:
                self._give(picture)
                await asyncio.sleep(1 / self.hub.settings(self.name)["fps"])


class Cameras:
    def __init__(self, config, sim, changed):
        self.config, self.sim, self.changed = config, sim, changed
        self.found, self.running, self.state, self._devices = [], {}, {"cams": []}, None

    def settings(self, name):
        return {**START, **self.config["webcam"]["cams"].get(name, {})}

    async def look(self):
        """Which cameras are there now? They are opened for a moment, but not switched on."""
        if self.sim:
            found = SIMULATED
        else:
            proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.camera_worker", "--list", cwd=str(Path(__file__).parent.parent),
                                                        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                found = json.loads((await asyncio.wait_for(proc.communicate(), 20))[0])
            except (asyncio.TimeoutError, ValueError):
                found = []
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
        # Those somebody has set up come first, so that a third one does not push them out.
        self.found = sorted(found, key=lambda c: c["id"] not in self.config["webcam"]["cams"])[:MOST]
        self.show()

    def show(self):
        """What the page needs for its tab."""
        cams = [{"id": c["id"], "name": s["name"] or c["model"], "turn": s["turn"]} for c in self.found for s in [self.settings(c["id"])] if s["on"]]
        if cams != self.state["cams"]:
            self.state = {"cams": cams}
            self.changed.set()

    async def watch(self):
        """Only the names of the devices are read all the time, that costs nothing."""
        while True:
            try:
                devices = sorted(n for n in os.listdir("/dev") if re.fullmatch(r"video\d+", n)) if not self.sim else ["sim"]
                if devices != self._devices:
                    if self._devices is not None:
                        await asyncio.sleep(2)  # just plugged in: the system is still giving names
                    self._devices = devices
                    await self.look()
            except OSError as err:
                log.warning("camera: %s", err)
            await asyncio.sleep(LOOK)

    def listed(self):
        return {"users": self.config["webcam"]["users"], "cams": [{**c, **self.settings(c["id"])} for c in self.found]}

    async def configure(self, conf):
        self.config["webcam"] = {"users": conf["users"], "cams": {**self.config["webcam"]["cams"], **conf["cams"]}}
        self.config.save()
        self.show()
        for camera in list(self.running.values()):
            await camera.restart()

    def camera(self, name):
        """None if there is no such camera or it is switched off."""
        if name not in [c["id"] for c in self.state["cams"]]:
            return None
        return self.running.setdefault(name, Camera(self, name))

    async def stop(self):
        for camera in self.running.values():
            await camera.stop()
