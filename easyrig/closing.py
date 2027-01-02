"""Before the computer is switched off: the antenna goes in, the rotator to its parking position, the radio off.

The antenna and the rotator at the same time, and the radio last. It goes on even if nobody has the page open any more.
Only when everything has worked the computer follows; otherwise it waits until somebody decides.
"""

import asyncio
import logging
import time

from .rotor import apart
from .tasks import end

log = logging.getLogger("easyrig.closing")
STEPS = ("antenna", "rotor", "radio")
LONGEST = {"antenna": 240, "rotor": 300, "radio": 40}  # seconds
SETTLED = 4  # seconds without moving


class Closing:
    def __init__(self, rig, rotor, antenna, off, changed):
        self.rig, self.rotor, self.antenna, self._off, self.changed = rig, rotor, antenna, off, changed
        self._task, self.state = None, {"word": "", "steps": {}}  # word: run, stuck, off; each step: wait, run, done or failed

    def possible(self):
        """What can be asked for now. park: None if nobody has set a position."""
        ant, rot, rig = self.antenna.state, self.rotor.state, self.rig.state
        return {"antenna": ant["name"] if ant["enabled"] and ant["status"] == "online" and ant["khz"] else "",
                "rotor": rot["enabled"] and rot["status"] == "online", "park": rot["park"],
                "radio": rig["status"] == "online" and bool(rig.get("power")) and not rig["power"]["busy"], "proven": bool((rig.get("power") or {}).get("proven"))}

    def busy(self):
        return self.state["word"] in ("run", "off")

    def begin(self, wanted):
        can = self.possible()
        steps = [s for s in STEPS if s in wanted and can[s] and (s != "rotor" or can["park"] is not None)]
        self._say(word="run", steps={s: "wait" for s in steps})
        self._task = asyncio.ensure_future(self._work(steps))

    async def stop(self):
        """The computer stays on. What moves already moves on."""
        task, self._task = self._task, None
        await end(task)
        self._say(word="", steps={})

    def _say(self, **news):
        self.state = {**self.state, **news}
        self.changed.set()

    def _step(self, step, word):
        self._say(steps={**self.state["steps"], step: word})

    async def _work(self, steps):
        try:
            await asyncio.gather(*(self._do(s) for s in steps if s != "radio"))
            if "radio" in steps and "failed" not in self.state["steps"].values():
                await self._do("radio")
            if "failed" in self.state["steps"].values():
                log.warning("the computer stays on: %s", self.state["steps"])
                self._say(word="stuck")
                return
            self._off()
            self._say(word="off")
        except (ValueError, OSError) as err:
            log.error("cannot switch off: %s", err)
            self._say(word="stuck")

    async def _do(self, step):
        self._step(step, "run")
        good = False
        try:
            good = await asyncio.wait_for(getattr(self, "_" + step)(), LONGEST[step])
        except asyncio.TimeoutError:
            pass
        log.info("%s: %s", step, "done" if good else "failed")
        self._step(step, "done" if good else "failed")

    async def _antenna(self):
        word = await self.antenna.command({"cmd": "retract"})
        if word:
            log.warning("antenna: %s", word)
            return False
        quiet = time.monotonic()
        while time.monotonic() - quiet < SETTLED:
            await asyncio.sleep(0.2)
            if self.antenna.state["status"] != "online":
                return False
            if not self.antenna.resting():
                quiet = time.monotonic()
        return not self.antenna.state["khz"]

    async def _rotor(self):
        park = self.rotor.state["park"]
        word = await self.rotor.command({"cmd": "turn", "value": park})
        if word:
            log.warning("rotator: %s", word)
            return False
        quiet = time.monotonic()
        while time.monotonic() - quiet < SETTLED:
            await asyncio.sleep(0.2)
            if self.rotor.state["status"] != "online":
                return False
            if self.rotor.state["moving"] or self.rotor.state["target"] is not None:
                quiet = time.monotonic()
        return apart(self.rotor.state["az"], park) <= 5

    async def _radio(self):
        word = await self.rig.command({"cmd": "power", "value": False})
        if word:
            log.warning("radio: %s", word)
            return False
        while (self.rig.state.get("power") or {}).get("busy") or self.rig.state["status"] == "online":
            await asyncio.sleep(0.2)
        return True
