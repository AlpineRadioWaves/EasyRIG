"""Reading telegraphy: passes the sound to morse.py, keeps the text, and puts the radio exactly on a signal."""

import array
import asyncio
import cmath
import json
import logging
import random
import struct
import sys
import time
from pathlib import Path

from .audio import RATE
from .keyer import CODES
from .tasks import end

log = logging.getLogger("easyrig.cwread")
NOTHING = {"wpm": None, "off": None, "tone": None, "tail": ""}
KEEP = 1500  # characters
AGAIN = 5  # seconds until a program that has ended begins again
SILENT = 4  # seconds without a character, then a new line begins
FAR = 80  # Hz: with a greater step of the radio something else is heard
LOWER = ("Icom", "Elecraft")  # with CW they listen below the carrier: what sounds too high is too low on the air


class CwReader:
    def __init__(self, config, sim, rig, audio, sender, changed):
        self.config, self.sim, self.rig, self.audio, self.sender, self.changed = config, sim, rig, audio, sender, changed
        self.state = {"on": False, "sending": False, "text": "", "pitch": 600, "fixed": False, "turned": False, **NOTHING}
        self._task = self._proc = None
        self._freq, self._last, self._moved, self._dirty = None, 0.0, None, False
        self.world = World(rig) if sim else None

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def _write(self, text):
        old, now = self.state["text"], time.monotonic()
        if old and not old.endswith("\n") and now - self._last > SILENT:
            old = old.rstrip() + "\n"
        self._last = now
        text = old + (text.lstrip() if not old or old.endswith("\n") else text)
        self._put(text=text[-KEEP:])

    def _turned(self):
        """Is a higher tone a lower frequency? It depends on the radio, and is corrected if it turns out to be wrong."""
        kept = self.config["cwread"].get("lower", {}).get(self._model())
        usual = self.rig.state.get("name", "").startswith(LOWER) if kept is None else kept
        return usual != (self.rig.state["mode"] == "CWR")

    def _model(self):
        return str(self.config["rig"]["model"] or 0)

    async def receive(self, on):
        if on == self.state["on"]:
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

    async def _run(self):
        while True:
            try:
                await self._work()
            except (OSError, RuntimeError, ValueError, KeyError) as err:
                log.warning("decoder: %s", str(err)[:200] or type(err).__name__)
            self._put(**NOTHING)
            await asyncio.sleep(AGAIN)

    def _order(self, **order):
        if self._proc and self._proc.returncode is None:
            if order.get("forget") and (self.state["text"] or self.state["tail"]):
                self._put(text=(self.state["text"] + self.state["tail"]).rstrip() + "\n", tail="")
                order["quiet"] = True
            data = json.dumps(order).encode()
            self._proc.stdin.write(struct.pack("<cI", b"T", len(data)) + data)

    async def _work(self):
        proc = self._proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.morse", cwd=str(Path(__file__).parent.parent),
                                                                 stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        queue, reader, getting = self.audio.listen(), None, None
        pitch, self._freq = None, self.rig.state["freq"]
        self._put(fixed=False)
        try:
            reader = asyncio.ensure_future(self._collect(proc.stdout))
            while not reader.done():
                getting = asyncio.ensure_future(queue.get())
                await asyncio.wait({getting, reader}, return_when=asyncio.FIRST_COMPLETED)
                if not getting.done():
                    break
                channels, data = getting.result()
                if self.world and not self.audio.scene:
                    self.audio.scene = self.world.scene
                rig = self.rig.state
                if self.sender.state["on"] or rig["ptt"]:  # the sidetone is not received
                    self._dirty = True
                    continue
                wanted = int((rig.get("levels") or {}).get("CWPITCH") or 600)
                if wanted != pitch:
                    pitch = wanted
                    self._order(pitch=pitch, tone=None, forget=True)
                    self._put(pitch=pitch, fixed=False)
                if self._dirty or rig["freq"] and abs(rig["freq"] - (self._freq or 0)) > FAR:
                    self._dirty, self._freq = False, rig["freq"]
                    self._order(forget=True, **({} if self.state["fixed"] else {"tone": None}))
                self._put(turned=self._turned())
                if channels == 2:
                    data = array.array("h", data)[self.rig.main_ear()::2].tobytes()
                if proc.stdin.transport.get_write_buffer_size() < 200000:  # it does not keep up: better a gap than a delay
                    proc.stdin.write(struct.pack("<cI", b"A", len(data)) + data)
            reader.result()
        finally:
            if self.world and self.audio.scene == self.world.scene:
                self.audio.scene = None
            if getting:
                getting.cancel()
            await self.audio.leave(queue)
            await end(reader)
            self._proc = None
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def _collect(self, stream):
        while True:
            line = await stream.readline()
            if not line:
                return
            now = json.loads(line)
            text = now.pop("text")
            if text:
                self._write(text)
            self._put(**now)
            await self._check()

    async def _check(self):
        """After the radio was put on a signal: is it there now, or twice as far away?"""
        if not self._moved or self.state["off"] is None:
            return
        off, until, again = self._moved
        if time.monotonic() > until:
            self._moved = None
        elif abs(self.state["off"]) < 25:
            self._moved = None
        elif again and abs(self.state["off"] - 2 * off) < 30:
            lower = self._turned() == (self.rig.state["mode"] == "CWR")  # the opposite of what was believed
            self.config["cwread"] = {**self.config["cwread"], "lower": {**self.config["cwread"].get("lower", {}), self._model(): lower}}
            self.config.save()
            self._moved = None
            await self._zero()

    async def _zero(self):
        off = self.state["off"]
        if off is None:
            return "cw_nosignal"
        if self.rig.state["mode"] not in ("CW", "CWR"):
            return "cw_mode"
        if abs(off) < 3:
            return ""
        word = await self.rig.command({"cmd": "freq", "value": self.rig.state["freq"] + (-off if self._turned() else off)})
        if not word:
            again = self._moved is None
            self._moved = (off, time.monotonic() + 8, again and abs(off) > 30)
            self._freq = self.rig.state["freq"]
            self._put(fixed=False, off=None)
            self._order(tone=None, forget=True)
        return word

    async def command(self, msg):
        cmd, value = msg["cmd"], msg.get("value")
        if cmd == "zero":
            self._moved = None
            return await self._zero()
        if cmd == "clear":
            self._put(text="")
        elif cmd == "tone":  # a click into the waterfall, or None for the strongest signal
            hz = None if value is None else max(250.0, min(1300.0, float(value)))
            self._moved = None
            self._put(fixed=hz is not None, off=None)
            self._order(tone=hz)
        else:
            return "invalid"
        return ""


class World:
    """For the simulation: a station that calls CQ a little beside the frequency on every band, and one that is weaker."""

    def __init__(self, rig):
        self.rig, self.rnd, self.at, self.places = rig, random.Random(5), None, []
        self.noise = [self.rnd.gauss(0, 420) for _ in range(8009)]
        self.shape = [min(1.0, i / 80) for i in range(80)]

    def _keyed(self, text, wpm):
        """Loudness from 0 to 1 for each sample."""
        dot, out = int(1.2 / wpm * RATE), []
        for char in text:
            for sign in CODES.get(char, ""):
                size = dot if sign == "." else 3 * dot
                out += self.shape + [1.0] * (size - 160) + self.shape[::-1] + [0.0] * dot
            out += [0.0] * (dot * (2 if char in CODES and char != " " else 4))
        return array.array("f", out)

    def scene(self, begin, count):
        freq = self.rig.state["freq"] or 0
        if self.at is None or abs(freq - self.at) > 3000:
            self.at = freq
            self.places = [{"freq": freq + 130, "loud": 5200, "keyed": self._keyed("CQ CQ CQ DE DL5QCW DL5QCW DL5QCW PSE K", 22), "pause": 5 * RATE, "n": 0},
                           {"freq": freq - 210, "loud": 900, "keyed": self._keyed("TEST SP4QRP SP4QRP", 28), "pause": 9 * RATE, "n": 0}]
        first = self.rnd.randrange(8009)
        out = [self.noise[(first + i * 7919) % 8009] for i in range(count)]
        pitch = (self.rig.state.get("levels") or {}).get("CWPITCH") or 600
        way = -1 if self.rig.state["mode"] == "CWR" else 1
        for place in self.places:
            hz = pitch + way * (place["freq"] - freq)
            size, keyed = len(place["keyed"]), place["keyed"]
            start = place["n"] % (size + place["pause"])
            place["n"] += count
            if 100 < hz < 2500:
                turn, now = cmath.exp(2j * cmath.pi * hz / RATE), place.get("phase", 1)
                for i in range(count):
                    if start + i < size and keyed[start + i]:
                        out[i] += place["loud"] * keyed[start + i] * now.imag
                    now *= turn
                place["phase"] = now / abs(now)
        return array.array("h", [int(max(-32000, min(32000, v))) for v in out])
