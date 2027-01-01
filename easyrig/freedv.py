"""Digital voice with FreeDV, RADE V2. The signal is read and made by freedv_worker.py in a process of its own.

Whoever listens gets both sounds side by side, on the left that of the radio and on the right the speech, so the
page can switch between them without a gap, and its waterfall always shows the signal.

Sending is like that with the microphone: a signal is only made of what arrives from the page that holds the button. So a
broken network ends it, and tx.py with all its protections decides about every transmission.
"""

import array
import asyncio
import collections
import json
import logging
import re
import struct
import sys
import time
from pathlib import Path

from . import freedv_worker
from .audio import CHUNK, RATE, sim_loop
from .hamlib import RigError
from .level import scaled
from .tasks import end, gone
from .textmode import MODES

log = logging.getLogger("easyrig.freedv")
NOTHING = {"sync": False, "snr": None, "off": None, "beside": 0, "call": ""}
KEEP = 8  # stations in the list of those heard
POWER = 0.7  # of what is set the meter shows at most: the strength of this signal changes all the time
LAST = 1.0  # seconds that the end of a transmission with the callsign may take
AGAIN = 5  # seconds until a worker that has ended begins again


class FreeDV:
    def __init__(self, sim, rig, audio, sender, changed, level=None, gain=lambda: 0.1, power=lambda: 100):
        """level: Auto-Level; gain: the level set by hand; power: at most so many percent"""
        self.sim, self.rig, self.audio, self.sender, self.changed = sim, rig, audio, sender, changed
        self.level, self.gain, self.power = level, gain, power
        possible = freedv_worker.available()
        self.state = {"on": False, "possible": possible, "sending": False, "heard": [], **NOTHING}
        self._listeners, self._task = set(), None
        self._sim, self._at = None, 0
        self._proc = self._who = self._over = None  # the process; the page that talks; set when the signal is complete
        self._begun, self._sent, self._last, self._before, self._auto, self._turn, self._ready = 0.0, 0, None, None, False, 0, False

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

    # -- sending ------------------------------------------------------------------

    def _order(self, kind, data=b""):
        if self._proc and self._proc.returncode is None:
            self._proc.stdin.write(struct.pack("<cI", kind, len(data)) + data)

    async def press(self, who, user, call):
        """The page of this user holds the button. Returns an error word or ''."""
        call = call.strip().upper()
        if not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            return "call"
        if not self.state["on"] or not self._proc or self._proc.returncode is not None:
            return "fdv_none"
        if self._who:
            return "transmitting"
        self._before = self.rig.state["levels"].get("RFPOWER")
        word = await self.sender.press(who, user, data=MODES, power=self.power(), heard=False)  # he would hear himself
        if word:
            return "fdv_mode" if word == "ft_mode" else word
        self._who, self._over, self._begun, self._sent, self._last = who, asyncio.Event(), time.monotonic(), 0, None
        self._turn += 1
        self._ready = False
        self._order(b"C", b"%d %s" % (self._turn, call.encode()))
        self._auto = bool(self.level and self.level.active())
        if self._auto:
            self.level.begin("freedv", share=POWER)
        self._put(sending=True)
        return ""

    def speech(self, who, data):
        """From the microphone; False if that page does not send in this mode."""
        if who is not self._who or not self._who:
            return False
        if self._over is not None and not self._over.is_set():
            self._order(b"M", data)
        return True

    def _signal(self, data):
        """What the encoder has made goes on the air at once."""
        if not self._who or not self._ready:
            return
        gain = self.level.value() if self._auto and self.level.active() else self.gain()
        self.sender.audio(self._who, scaled(array.array("h", data), gain if self._last is None else self._last, gain))
        self._last = gain
        self._sent += len(data) // 2

    async def release(self, who):
        """The button is let go: the end with the callsign still goes out."""
        if who is not self._who or not who:
            return
        if self.sender.state["on"]:
            self._order(b"E", b"%d" % self._turn)
            try:
                await asyncio.wait_for(self._over.wait(), LAST)
                await asyncio.sleep(max(0, min(LAST, self._begun + self._sent / RATE + 0.25 - time.monotonic())))
            except asyncio.TimeoutError:
                pass
        await self.sender.release(who)
        await self.cut(who)

    async def cut(self, who):
        """It is over, whatever the reason."""
        if who is not self._who or not who:
            return
        self._who = None
        self._order(b"E", b"0")  # the encoder starts anew
        if self._auto:
            self.level.end()
        self._put(sending=False)
        now, before = self.rig.state["levels"].get("RFPOWER"), self._before
        if before is not None and now is not None and now < before - 0.005:
            try:
                await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": before})
            except (RigError, OSError, RuntimeError, AttributeError) as err:
                log.warning("power: %s", err)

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
        self._proc = proc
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
            self._proc = None
            if self._who:
                await self.sender.release(self._who)
                await self.cut(self._who)
            await self.audio.leave(queue)
            await end(reader)
            if proc.returncode is None:
                await gone(proc)

    async def _collect(self, stream, sounds):
        while True:
            kind, size = struct.unpack("<cI", await stream.readexactly(5))
            data = await stream.readexactly(size)
            if kind == b"S":
                self._send(sounds.popleft(), data)
            elif kind == b"T":
                self._signal(data)
            elif kind == b"B":
                self._ready = data == b"%d" % self._turn
            elif kind == b"D":
                if self._over and data == b"%d" % self._turn:
                    self._over.set()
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
