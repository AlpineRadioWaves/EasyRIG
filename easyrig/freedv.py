"""Digital voice with FreeDV, RADE V2: receiving. The signal is read by freedv_worker.py in a process of its own.

Whoever listens gets both sounds side by side, on the left that of the radio and on the right the speech, so the
page can switch between them without a gap, and its waterfall always shows the signal.
"""

import array
import asyncio
import collections
import json
import logging
import struct
import sys
import time
from pathlib import Path

from . import freedv_worker
from .audio import CHUNK, sim_loop
from .tasks import end

log = logging.getLogger("easyrig.freedv")
NOTHING = {"sync": False, "snr": None, "off": None, "beside": 0, "call": ""}
KEEP = 8  # stations in the list of those heard
AGAIN = 5  # seconds until a worker that has ended begins again


class FreeDV:
    def __init__(self, sim, rig, audio, sender, changed):
        self.sim, self.rig, self.audio, self.sender, self.changed = sim, rig, audio, sender, changed
        possible = freedv_worker.available()
        self.state = {"on": False, "possible": possible, "sending": False, "heard": [], **NOTHING}
        self._listeners, self._task = set(), None
        self._sim, self._at = None, 0

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def listen(self):
        queue = asyncio.Queue(maxsize=25)
        self._listeners.add(queue)
        return queue

    def leave(self, queue):
        self._listeners.discard(queue)

    async def receive(self, on):
        if on == self.state["on"] or on and not self.state["possible"]:
            return
        self._put(on=on)
        if on:
            self._task = asyncio.ensure_future(self._run())
        else:
            task, self._task = self._task, None
            await end(task)
            self._put(**NOTHING)

    async def stop(self):
        await self.receive(False)

    def _send(self, raw, speech):
        both = array.array("h", bytes(len(raw) * 2))
        both[0::2], both[1::2] = array.array("h", raw), array.array("h", speech)
        both = both.tobytes()
        for queue in self._listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait((2, both))

    async def _run(self):
        while True:
            try:
                await self._work()
            except (OSError, RuntimeError, asyncio.IncompleteReadError, struct.error) as err:
                log.warning("decoder: %s", str(err)[:200] or type(err).__name__)
            self._put(**NOTHING)
            await asyncio.sleep(AGAIN)

    async def _work(self):
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.freedv_worker", cwd=str(Path(__file__).parent.parent),
                                                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        sounds, queue, reader, getting = collections.deque(), self.audio.listen(), None, None
        try:
            reader = asyncio.ensure_future(self._collect(proc.stdout, sounds))
            while not reader.done():
                getting = asyncio.ensure_future(queue.get())
                await asyncio.wait({getting, reader}, return_when=asyncio.FIRST_COMPLETED)
                if not getting.done():
                    break
                channels, data = getting.result()
                if channels == 2:
                    data = array.array("h", data)[self.rig.main_ear()::2].tobytes()
                if self.sim:
                    data = await self._invented(data)
                if self.sender.state["on"] or len(sounds) > 50:  # it does not keep up: better a gap than a delay
                    continue
                sounds.append(data)
                proc.stdin.write(struct.pack("<cI", b"A", len(data)) + data)
            reader.result()
        finally:
            if getting:
                getting.cancel()
            await self.audio.leave(queue)
            await end(reader)
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def _collect(self, stream, sounds):
        while True:
            kind, size = struct.unpack("<cI", await stream.readexactly(5))
            data = await stream.readexactly(size)
            if kind == b"S":
                self._send(sounds.popleft(), data)
            else:
                self._told(json.loads(data))

    def _told(self, now):
        self._put(**now)
        if now["call"] and now["sync"]:
            rows = [r for r in self.state["heard"] if r[0] != now["call"]]
            self._put(heard=[[now["call"], int(time.time()), now["snr"]], *rows][:KEEP])

    # -- an invented station for the simulation ------------------------------------

    async def _invented(self, data):
        if self._sim is None:
            self._sim = await asyncio.get_running_loop().run_in_executor(None, invent, "OE5QTX")
        size = len(data)
        piece = (self._sim + self._sim[:size])[self._at:self._at + size]
        self._at = (self._at + size) % (len(self._sim) // (CHUNK * 2) * CHUNK * 2)
        return piece


def invent(call):
    """Some seconds of a signal in noise, with a pause behind it."""
    np = freedv_worker.np
    sender = freedv_worker.Sender(freedv_worker.Library(), call)
    wave = np.concatenate([sender.feed(sim_loop() * 2), sender.end(), np.zeros(4 * freedv_worker.RATE, np.float32)])
    noise = np.random.default_rng(3).normal(0, 0.03, len(wave) // CHUNK * CHUNK)
    return ((wave[:len(noise)] * 0.12 + noise) * 32000).astype("<i2").tobytes()
