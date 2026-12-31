"""Receive audio: one source, any number of listeners. 16 kHz, 16 bit.

Mono, except in split at a radio with two receivers: then the left ear hears VFO A and the right one VFO B.
"""

import array
import asyncio
import json
import logging
import math
import random
import re
import shutil
import sys
import time

from .tasks import end, gone, over

log = logging.getLogger("easyrig.audio")
RATE = 16000
CHUNK = 640  # samples, 40 ms


def parse_cards(text):
    """Read the output of `arecord -l`."""
    cards = []
    for m in re.finditer(r"^\w+ \d+: (\S+) \[(.*?)\], \w+ (\d+): .*?\[(.*?)\]", text, re.M):
        cards.append({"id": "plughw:CARD=%s,DEV=%s" % (m.group(1), m.group(3)), "name": m.group(2)})
    return cards


def parse_mac(text):
    """The names of the inputs from `system_profiler SPAudioDataType -json`."""
    groups = json.loads(text).get("SPAudioDataType") or []
    names = [item["_name"] for group in groups for item in group.get("_items") or [] if item.get("coreaudio_device_input")]
    return [{"id": "mac:" + name, "name": name} for name in dict.fromkeys(names)]


async def list_devices(sim=False):
    """In the simulation nothing is opened, the choice can only be tried."""
    found = await _list_devices(sim)
    return found or ([{"id": "sim:codec", "name": "USB Audio CODEC (Simulation)"}, {"id": "sim:other", "name": "USB PnP Sound Device (Simulation)"}] if sim else [])


async def _list_devices(sim):
    if not shutil.which("arecord"):
        if sim and shutil.which("system_profiler"):
            try:
                proc = await asyncio.create_subprocess_exec("system_profiler", "SPAudioDataType", "-json", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                return parse_mac((await asyncio.wait_for(proc.communicate(), 10))[0].decode(errors="replace"))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, asyncio.TimeoutError) as err:
                log.info("sound cards: %s", err)
        return []
    proc = await asyncio.create_subprocess_exec("arecord", "-l", env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 10)
    except asyncio.TimeoutError:
        out = b""
    finally:
        await gone(proc)
    return parse_cards(out.decode(errors="replace"))


def sim_loop(seconds=8):
    """A few seconds of noise with something that looks like speech."""
    rnd = random.Random(4)
    data = array.array("h")
    level, target, pitch = 0.0, 0.0, 130.0
    formants = (500.0, 1500.0, 2400.0)
    phases = [0.0] * 22
    for n in range(seconds * RATE):
        if n % 1600 == 0:
            target = rnd.choice((0.0, 0.5, 0.8, 1.0))
            pitch = rnd.uniform(105, 160)
            formants = (rnd.uniform(350, 750), rnd.uniform(1000, 1900), rnd.uniform(2200, 2700))
            weights = [sum(math.exp(-((k * pitch - f) / 160) ** 2) / (i + 1) for i, f in enumerate(formants)) for k in range(1, 23)]
        level += (target - level) * 0.002
        value = 0.0
        for k in range(22):
            if weights[k] > 0.03:
                phases[k] += 2 * math.pi * (k + 1) * pitch / RATE
                value += weights[k] * math.sin(phases[k])
        data.append(int(max(-1, min(1, value * level * 0.16 + rnd.gauss(0, 0.012))) * 32000))
    if sys.byteorder == "big":
        data.byteswap()
    return data.tobytes()


class Output:
    """Transmit audio to the sound card of the radio, only while EasyRIG transmits."""

    def __init__(self, sim, device, ahead=False):
        """ahead: the sound comes from this computer a little early, so it can wait here instead of being dropped."""
        self.sim, self.device, self.level, self._proc = sim, device, 0.0, None
        self.limit = RATE * 2 if ahead else CHUNK * 8

    async def start(self, lead=bytes(CHUNK * 4)):
        """lead: 80 ms of silence against gaps."""
        if self.sim:
            return
        self._proc = await asyncio.create_subprocess_exec(
            "aplay", "-q", "-D", self.device, "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", str(RATE),
            "--period-size=%d" % (CHUNK // 2), "--buffer-size=%d" % (CHUNK * 4), "-",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        self._proc.stdin.write(lead)

    def alive(self):
        return self.sim or (self._proc is not None and self._proc.returncode is None)

    def put(self, data):
        samples = array.array("h", data[:len(data) // 2 * 2])
        self.level = max(self.level * 0.8, max((abs(v) for v in samples), default=0) / 32768)
        # What does not get through at once is dropped, or the voice would come later and later.
        if self._proc and self._proc.returncode is None and self._proc.stdin.transport.get_write_buffer_size() < self.limit:
            self._proc.stdin.write(data)

    async def finish(self, longest=3):
        """Play what is still waiting, then end. False if the sound card did not take it."""
        proc, good = self._proc, self.sim
        if proc and proc.returncode is None:
            proc.stdin.close()
            try:
                good = await over(proc, longest) == 0
            except asyncio.TimeoutError:
                pass
        await self.stop()
        return good

    async def stop(self):
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            await gone(proc)


class AudioHub:
    """Starts the source with the first listener and stops it after the last."""

    def __init__(self, sim=False):
        self.sim, self.device, self.error = sim, "", ""
        self._listeners, self._task, self._loop_data = set(), None, None
        self.ears = lambda: None  # see Rig.ears()
        self._held = False  # a modem has the sound card at the moment
        self.scene = None  # simulation: the sound of an invented FT8 band

    async def configure(self, device):
        if device != self.device:
            self.device = device
            if self._task:
                await self._stop()
                self._start()

    async def hold(self):
        """Give the sound card away; whoever listens hears nothing until it is free again."""
        self._held, self.error = True, "modem"
        await self._stop()

    def free(self):
        self._held, self.error = False, ""
        if self._listeners and not self._task:
            self._start()

    def listen(self):
        queue = asyncio.Queue(maxsize=25)
        self._listeners.add(queue)
        if not self._task or self._task.done():
            self._start()
        return queue

    async def leave(self, queue):
        self._listeners.discard(queue)
        if not self._listeners:
            await self._stop()

    async def close(self):
        self._listeners.clear()
        await self._stop()

    def _start(self):
        if self._held:
            return
        self._task = asyncio.ensure_future(self._run_sim() if self.sim else self._run_alsa())

    async def _stop(self):
        task, self._task = self._task, None
        await end(task)

    def _mix(self, data):
        """Two channels in, out comes what the listeners shall hear: number of channels, samples."""
        ears = self.ears()
        if ears == "stereo":
            return 2, data
        both = array.array("h", data)
        return 1, both[1 if ears == 1 else 0::2].tobytes()

    def _send(self, data):
        for queue in self._listeners:
            if queue.full():
                queue.get_nowait()  # a slow connection loses audio, it must not lag behind
            queue.put_nowait(data)

    async def _run_sim(self):
        loop = asyncio.get_running_loop()
        if self._loop_data is None:
            self._loop_data = await loop.run_in_executor(None, sim_loop)
        size, pos, due = CHUNK * 2, 0, loop.time()
        while True:
            data = self._loop_data[pos:pos + size]
            if self.scene:
                data = (await loop.run_in_executor(None, self.scene, time.time(), CHUNK)).tobytes()
                self._send((1, data))
            elif self.ears() is None:
                self._send((1, data))
            else:  # the second receiver hears somebody else
                far = (pos + len(self._loop_data) // size // 2 * size) % (len(self._loop_data) // size * size)
                left, right = array.array("h", data), array.array("h", self._loop_data[far:far + size])
                both = array.array("h", bytes(size * 2))
                both[0::2], both[1::2] = left, right
                self._send(self._mix(both.tobytes()))
            pos = (pos + size) % (len(self._loop_data) // size * size)
            due += CHUNK / RATE
            await asyncio.sleep(max(0, due - loop.time()))

    async def _run_alsa(self):
        while True:
            if not self.device:
                self.error = "no_device"
                await asyncio.sleep(1)
                continue
            proc, channels = None, 1 if self.ears() is None else 2
            try:
                proc = await asyncio.create_subprocess_exec(
                    "arecord", "-q", "-D", self.device, "-t", "raw", "-f", "S16_LE", "-c", str(channels), "-r", str(RATE),
                    "--period-size=%d" % (CHUNK // 2), "--buffer-size=%d" % (CHUNK * 4),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                while channels == (1 if self.ears() is None else 2):
                    data = await proc.stdout.readexactly(CHUNK * 2 * channels)
                    self.error = ""
                    self._send((1, data) if channels == 1 else self._mix(data))
                continue  # another radio has been chosen
            except asyncio.IncompleteReadError:
                note = (await proc.stderr.read()).decode(errors="replace").strip()
                self.error = "device"
                log.warning("audio input %s stopped: %s", self.device, note[-300:])
            except OSError as err:
                self.error = "device"
                log.warning("audio input: %s", err)
            finally:
                if proc and proc.returncode is None:
                    await gone(proc)
            await asyncio.sleep(3)
