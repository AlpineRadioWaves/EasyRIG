"""What RTTY and PSK have in common: received text, sending text from the keyboard, the power, and commands of the page.

The tones go through the data mode of the radio like those of FT8, so tx.py with all its protections decides
about every transmission. It ends when the text is over, or when the page that wrote it does not answer any more.
"""

import array
import asyncio
import collections
import logging
import time

from .hamlib import RigError
from .level import scaled
from .tasks import end

log = logging.getLogger("easyrig.textmode")
RATE, CHUNK, AHEAD = 16000, 640, 0.25
LOWER = ("PKTLSB", "LSB", "RTTY")  # here a higher tone is a lower frequency on the air
MODES = ("PKTLSB", "PKTUSB", "LSB", "USB")  # in which it can be sent
KEEP, LONGEST = 6000, 1000  # characters that are kept, and that may wait for sending
PATIENCE, QUIET = 3, 30  # seconds without the page, and without a key being touched in direct typing
ALONE = 600  # seconds without anybody at the station, then the decoder stops
LOW, HIGH = 300, 3000  # Hz of the sound
BLANKS = ("{MYCALL}", "{CALL}", "{RST}", "{NAME}", "{MYNAME}", "{MYQTH}", "{MYLOC}")


def check_texts(raw, clean, word):
    """The texts of a user for F1 to F8; empty: the usual one. word: the error for characters that cannot be sent."""
    texts = []
    for entry in (raw.get("texts") or [])[:8]:
        name, text = " ".join(str(entry.get("name") or "").split())[:14], " ".join(str(entry.get("text") or "").split())[:300]
        plain = text
        for blank in BLANKS:
            plain = plain.replace(blank, "")
        if clean(plain) is None:
            raise ValueError(word)
        texts.append({"name": name, "text": text})
    return {"texts": texts}


class TextMode:
    key = ""  # in the settings and in the messages to the page
    fields = ()  # what the page can set
    wanted = MODES  # the best mode of the radio first

    def __init__(self, config, sim, rig, audio, sender, changed, present, gain, measure):
        self.config, self.sim, self.rig, self.audio, self.sender, self.changed = config, sim, rig, audio, sender, changed
        self.present, self.gain, self.measure = present, gain, measure  # is anybody there? level for sending; read the recording level
        self.text, self.fresh, self.count = collections.deque(), [], 0  # [how many characters there were with these, sent by us?, characters]
        self._task = self._sending = self._who = None
        self._queue, self._cut, self._live, self._beat, self._touched = collections.deque(), False, False, 0.0, 0.0
        self.level = None  # finds the level by itself, only for PSK
        self.world = None
        self.state = {"on": False, **{k: config[self.key][k] for k in self.fields}, "signal": False, "off": None, "sending": False, "live": False, "waiting": 0, "user": "", "note": ""}

    # What differs: clean(text), check(settings), _pieces(), _hear(samples, now), _pause(), _told(text)

    def _placed(self):
        """After a change of the settings or of the mode of the radio."""

    def _pause(self):
        """We transmit ourselves, or receiving ends."""

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    def _keep(self):
        self.config[self.key] = {k: self.state[k] for k in self.fields}
        self.config.save()

    async def stop(self):
        self._cut = True
        await end(self._sending)
        await self.receive(False)

    # -- commands -----------------------------------------------------------

    async def command(self, who, user, msg):
        """Returns an error word or ''."""
        kind, value = msg.get("cmd"), msg.get("value")
        if kind == "beat":
            if who is self._who:
                self._beat = time.monotonic()
            return ""
        try:
            return await getattr(self, "_do_" + str(kind))(who, user, value, msg) or ""
        except (AttributeError, ValueError, TypeError, KeyError):
            log.info("rtty command: %s", str(msg)[:200])
            return "invalid"

    async def _do_set(self, who, user, value, msg):
        """One or some of the settings."""
        if self.state["sending"]:
            return "transmitting"
        self._put(**self.check({**{k: self.state[k] for k in self.fields}, **{k: v for k, v in value.items() if k in self.fields}}, msg))
        self._placed()
        self._keep()

    async def _do_mode(self, who, user, value, msg):
        """To the data mode of the radio."""
        wanted = next((m for m in self.wanted if self.rig.caps and m in self.rig.caps["modes"]), None)
        return await self.rig.command({"cmd": "mode", "value": wanted, "stay": True}) if wanted else self.key + "_mode"

    async def _do_send(self, who, user, value, msg):
        """A text. live: more follows character by character until "over"."""
        text = self.clean(value or "")
        if text is None:
            return self.key + "_char"
        live = msg.get("live") is True
        if not text and not live:
            return ""
        if self.state["sending"]:
            if who is not self._who:
                return "transmitting"
            if len(self._queue) + len(text) > LONGEST:
                return "rtty_long"
            self._queue += text
            self._touched = time.monotonic()
            self._put(waiting=len(self._queue))
            return ""
        if len(text) > LONGEST:
            return "rtty_long"
        if self._sending and not self._sending.done():
            return "transmitting"
        before = self.rig.state["levels"].get("RFPOWER")
        self._put(note="")
        word = await self.sender.press(self, user, data=MODES, power=self.config["tx"].get(self.key, 50))
        if word:
            return self.key + "_mode" if word == "ft_mode" else word
        self._queue, self._cut, self._live, self._who = collections.deque(text), False, live, who
        self._beat = self._touched = time.monotonic()
        self._put(sending=True, live=live, user=user, waiting=len(text))
        self._sending = asyncio.ensure_future(self._transmit(before))

    async def _do_over(self, who, user, value, msg):
        """Direct typing: end when everything has been sent."""
        if who is self._who:
            self._live = False
            self._put(live=False)

    def cut(self):
        """Somebody or something else ended the transmission."""
        self._cut = True

    def gone(self, who):
        if who is self._who:
            self._cut = True

    # -- text -------------------------------------------------------------------

    def _write(self, sent, text):
        self.count += len(text)
        last = self.fresh[-1] if self.fresh else None
        if last and last[1] == sent:
            last[0], last[2] = self.count, last[2] + text
        else:
            self.fresh.append([self.count, sent, text])
        if self.text and self.text[-1][1] == sent and len(self.text[-1][2]) < 200:
            self.text[-1][0], self.text[-1][2] = self.count, self.text[-1][2] + text
        else:
            self.text.append([self.count, sent, text])
        while sum(len(t[2]) for t in self.text) > KEEP:
            self.text.popleft()
        self.changed.set()

    # -- receiving ------------------------------------------------------------

    async def receive(self, on):
        if on == self.state["on"]:
            return
        self._put(on=on, signal=False, off=None)
        if on:
            self._task = asyncio.ensure_future(self._listen())
            await self.measure()
        else:
            task, self._task = self._task, None
            await end(task)

    async def _listen(self):
        queue, seen = self.audio.listen(), time.monotonic()
        try:
            while True:
                channels, data = await queue.get()
                if self.world and not self.audio.scene:
                    self.audio.scene = self.world.scene
                now = time.monotonic()
                if self.present():
                    seen = now
                elif now - seen > ALONE:
                    asyncio.ensure_future(self.receive(False))
                    return
                if self.sender.state["on"]:  # the radio may play what we send ourselves
                    self._pause()
                    continue
                samples = array.array("h", data)
                if channels == 2:
                    samples = samples[self.rig.main_ear()::2]
                self._placed()
                self._hear(samples, now)
        finally:
            if self.world and self.audio.scene == self.world.scene:
                self.audio.scene = None
            self._pause()
            await self.audio.leave(queue)

    # -- sending ------------------------------------------------------------------

    async def _transmit(self, before):
        loop, text = asyncio.get_running_loop(), []
        begun, sent, left, note, last = loop.time(), 0, array.array("h"), "", None
        level = self.level if self.level and self.level.active() else None
        if level:
            level.begin(self.key)
        gain = lambda: level.value() if level and level.active() else self.gain()  # noqa: E731
        self._write(True, "\n")
        try:
            for piece in self._pieces():
                left += piece
                while len(left) >= CHUNK and not self._cut:
                    if time.monotonic() - self._beat > PATIENCE:
                        self._cut, note = True, "rtty_gone"  # whoever wrote it cannot stop it any more
                        break
                    now = gain()
                    self.sender.audio(self, scaled(left[:CHUNK], now if last is None else last, now))
                    last = now
                    del left[:CHUNK]
                    sent += CHUNK
                    await asyncio.sleep(max(0, begun + sent / RATE - AHEAD - loop.time()))
                if self._cut:
                    break
            if not self._cut:
                self.sender.audio(self, array.array("h", [int(v * gain()) for v in left]).tobytes())
                sent += len(left)
                await asyncio.sleep(max(0, begun + sent / RATE + 0.15 - loop.time()))
            text = [t[2] for t in self.text if t[1]][-3:]
        except Exception:
            log.exception("sending")
        finally:
            whole = not self._cut
            if level and level.active():
                level.end()
            await self.sender.release(self)
            self._queue.clear()
            self._who = None
            self._write(True, "\n")
            self._put(sending=False, live=False, waiting=0, user="", note=note)
            await self._power(before)
        if self.sim and whole:
            self._told("".join(text))

    async def _power(self, before):
        """The power that was set before, it is only lower for these modes."""
        now = self.rig.state["levels"].get("RFPOWER")
        if before is not None and now is not None and now < before - 0.005:
            try:
                await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": before})
            except (RigError, OSError, RuntimeError, AttributeError) as err:
                log.warning("power: %s", err)
