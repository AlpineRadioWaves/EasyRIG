"""The levels of a PACTOR modem for the web page: read them, change them, and send a test signal to set them by.

The test signal is the unproto mode of the modem: "U 1" sends FSK and "U 3" PSK, without a station on the other side.
The modem keys the radio itself, so it only gets the radio lent, with the same protections as during a connection.
"""

import asyncio
import logging
import re
import time

from . import pactor
from .device import NoDevice

log = logging.getLogger("easyrig.ptlevel")
LONGEST = 10  # seconds of test signal
DEAF = 4  # seconds until the modem must have keyed the radio
COMMANDS, SIGNAL = {"fsk": b"FSKA", "psk": b"PSKA"}, {"fsk": b"U 1", "psk": b"U 3"}
HALF = 250  # Hz, both signals are narrower than that to either side
MODES = ("PKTUSB", "USB")
# "AFSK TX AUDIO OUTPUT LEVEL (PEAK-TO-PEAK, mV): 60"
VALUE = re.compile(rb"(?:LEVEL|AMPL)[^\r\n]*?[:=]\s*(\d+)\s*[\r\n]", re.I)
CALL = re.compile(r"[A-Z0-9]{3,8}(-\d{1,2})?")


class Levels:
    def __init__(self, conf, folder, call, rig, tx, changed, line=None):
        """changed(state) is called with everything the page shows. line: instead of the serial port."""
        self.conf, self.folder, self.call, self.rig, self.tx, self.changed, self.line = conf, folder, call, rig, tx, changed, line
        low, high = pactor.limits(conf["model"])
        self.state = {"fsk": conf["fsk"], "psk": conf["psk"], "low": low, "high": high, "tune": "", "left": 0, "error": "", "read": False}
        self._why, self._task, self._own, self._sent = "", None, not line, False

    def _put(self, **news):
        if any(self.state[k] != v for k, v in news.items()):
            self.state.update(news)
            self.changed(self.state)

    async def open(self):
        if self._own:
            if not await pactor.silence(self.conf["port"], self.conf["baud"]) and not await pactor.silence(self.conf["port"], self.conf["baud"]):
                raise NoDevice("silent")
            self.line = await pactor.terminal(self.conf["port"], self.conf["baud"])
        await self.rig.hush(False)
        for kind in COMMANDS:
            value = await self._read(kind)
            if value is not None:
                self.state[kind] = value
        self.state["read"] = True
        self.changed(self.state)

    # -- talking to the modem -------------------------------------------------

    async def _say(self, text):
        """While it sends, everything without ESC would be text to be sent."""
        await self.line.write((b"\x1b" if self.state["tune"] else b"") + text + b"\r")

    async def _heard(self, wanted, most):
        said, until = b"", time.monotonic() + most
        while (left := until - time.monotonic()) > 0:
            try:
                data = await asyncio.wait_for(self.line.read(), left)
            except asyncio.TimeoutError:
                break
            if not data:
                raise NoDevice("cable")
            said += data
            found = wanted.search(said)
            if found:
                return found
        return None

    async def _read(self, kind):
        for _ in range(2):
            await self._heard(re.compile(rb"(?!)"), 0.1)  # whatever is left from before
            await self._say(COMMANDS[kind])
            found = await self._heard(VALUE, 1.2)
            if found:
                return int(found[1])
        return None

    async def set(self, kind, value):
        """Give the modem a new value and ask it what it has made of it."""
        if kind not in COMMANDS:
            raise ValueError("invalid")
        value = max(self.state["low"], min(self.state["high"], int(value)))
        await self._say(COMMANDS[kind] + b" %d" % value)
        now = await self._read(kind)
        self._put(**{kind: value if now is None else now}, error="" if now == value else "pt_value")

    # -- the test signal ------------------------------------------------------

    async def tune(self, kind):
        if kind not in SIGNAL:
            raise ValueError("invalid")
        await self.stop()
        try:
            word = await self._begin(kind)
        except (NoDevice, OSError):
            word = "md_silent"
        if word:
            await self._quiet()
            self._put(error=word, tune="", left=0)
            return
        self._task = asyncio.ensure_future(self._watch())

    def _stopped(self, why):
        self._why = "stop_" + why if why else "stopped"

    async def _begin(self, kind):
        rig, call = self.rig, self.call.split("/")
        call = max(call, key=len)
        if not CALL.fullmatch(call):
            return "wl_call"
        dial = rig.state["freq"]
        low, high = dial + pactor.CENTRE - HALF, dial + pactor.CENTRE + HALF
        word = self.tx.may_lend(low, high)
        if word:
            return word
        mode = next((m for m in MODES if m in rig.caps["modes"]), None)
        word = rig.state["mode"] != mode and await rig.command({"cmd": "mode", "value": mode, "stay": True})
        if word:
            return word
        word = rig.state["split"] and await rig.command({"cmd": "split", "value": False})
        if word:
            return word
        word = self.conf.get("jack", True) and await rig.modem_sound(True)
        word = word or await self.tx.lend(dial, low, high, self._stopped, MODES)
        if word:
            return word
        self._why = ""
        if self._own:
            pactor.remember(self.folder, self.conf)
        await self._say(b"MYcall " + call.encode())
        self._sent = True
        await self._say(SIGNAL[kind])
        log.info("test signal %s on %d Hz", kind, dial)
        self._put(tune=kind, left=LONGEST, error="")
        return ""

    async def _watch(self):
        begun, keyed, why = time.monotonic(), False, ""
        try:
            while True:
                gone = time.monotonic() - begun
                keyed = keyed or self.rig.state["ptt"]
                if self._why or gone >= LONGEST or not keyed and gone > DEAF:
                    why = self._why or ("" if keyed else "pt_key")
                    break
                self._put(left=max(1, round(LONGEST - gone)))
                await asyncio.sleep(0.05)
        finally:
            back = asyncio.ensure_future(self._quiet())
            while not back.done():  # whoever is in a hurry has to wait for this
                try:
                    await asyncio.shield(back)
                except asyncio.CancelledError:
                    pass
            loud = back.result()
            self._put(tune="", left=0, error=loud or why)

    async def _quiet(self):
        """Off the air, and everything as it was. Returns an error word if the modem goes on."""
        word = ""
        if self._sent:
            for text in (b"\x1bD\r", b"\x1bDD\r", b"\r\x1bDD\r"):
                try:
                    await self.line.write(text)
                except (NoDevice, OSError):
                    word = "md_silent"
                    break
                for _ in range(15):
                    if not self.rig.state["ptt"]:
                        break
                    await asyncio.sleep(0.05)
            if self.rig.state["ptt"]:
                await self.rig.hush(True)  # it cannot be reached, or does not listen
        self._sent = False
        await self.tx.take_back()
        for _ in range(40):
            if not self.rig.state["ptt"]:
                break
            await asyncio.sleep(0.05)
        else:
            word = "pt_loud"
        await self.rig.modem_sound(False)
        if not word:
            await self.rig.hush(False)
        if self._own and not word:
            pactor.forget(self.folder)
        return word

    async def stop(self):
        if self._task and not self._task.done():
            self._why = self._why or "stopped"
            await asyncio.wait({self._task})
            self._put(error="" if self.state["error"] == "stopped" else self.state["error"])
        self._task = None

    async def close(self):
        await self.stop()
        line, self.line = self.line, None
        if line and self._own:
            await line.close()


class Invented:
    """The modem of the simulation. It keys the invented radio and nothing else."""

    def __init__(self, rig, conf):
        self.rig, self.level, self._said, self._text = rig, {"FSKA": conf["fsk"], "PSKA": conf["psk"]}, asyncio.Queue(), b""
        self.on = ""

    async def read(self):
        return await self._said.get()

    async def write(self, data):
        self._text += data
        *lines, self._text = self._text.split(b"\r")
        for line in lines:
            word, _, value = line.replace(b"\x1b", b"").decode().strip().partition(" ")
            if word in self.level:
                self.level[word] = int(value or self.level[word])
                self._said.put_nowait(b"\r\nTX AUDIO LEVEL (PEAK-TO-PEAK, mV): %d\r\n" % self.level[word])
            elif word == "U" and self.rig._link:
                self.on = "FSKA" if value == "1" else "PSKA"
                self.rig._link.voice = lambda: self.level[self.on] / (280 if self.on == "FSKA" else 640) if self.on else 0.0
                self.rig._link.ptt = True
            elif word in ("D", "DD") and self.on and self.rig._link:
                self.on, self.rig._link.ptt = "", False
            self._said.put_nowait(b"cmd: ")

    async def close(self):
        await self.write(b"DD\r")
