"""Transmitting, and everything that ends it.

The microphone page holds one connection. Transmitting lasts as long as audio arrives there, so a
broken network, a closed page or a crashed browser end it within a second. On top of that come the
stop at high SWR, the maximum time, the band limits, the antenna and the check that the radio
really does what it was told.
"""

import asyncio
import logging
import math
import time

from .audio import Echo, Output, Voice
from .bands import BY_NAME, band_of, edge, tx_band, tx_width
from .config import DEFAULTS, powers_of
from .hamlib import RigError
from .tasks import end

log = logging.getLogger("easyrig.tx")
DATA = ("PKTUSB", "USB")  # for FT8 and the like
MORSE = ("CW", "CWR")
VOICE = ("USB", "LSB", "AM", "AMN", "FM", "FMN")
WHOLE = 2.0  # seconds at most for what has been said but not yet been transmitted
AFTER = 0.04  # seconds from the sound card to the antenna
SILENCE = 1.0  # seconds without audio from the page
PATIENCE = 3.0  # the same for telegraphy, where the page only says that it is still there
BLIND = 3.0  # seconds without a reading of the SWR
RESTS = 4.0  # telegraphy: seconds of keying in which the radio always says that it receives
LONGEST = 12  # seconds that a PACTOR modem transmits without a break


KINDS = tuple(DEFAULTS["tx"]["powers"])  # each has a highest power of its own
PAGES = {**dict.fromkeys(("ft", "rtty", "psk", "js8", "wspr"), "digi"), "sstv": "sstv", "freedv": "freedv", "winlink": "winlink"}


def kind_of(page, mode):
    """What somebody does on this page, in this mode of the radio."""
    mode = mode or ""
    return PAGES.get(page) or ("cw" if mode in MORSE else "am" if mode.startswith("AM") else "fm" if mode.startswith(("FM", "C4FM")) else "digi" if mode.startswith(("PKT", "RTTY")) else "ssb")


def check_settings(raw):
    def number(key, low, high):
        value = float(str(raw.get(key) or 0).replace(",", "."))
        if not low <= value <= high:
            raise ValueError("tx_" + key)
        return value

    bands = [b for b in BY_NAME if b in (raw.get("bands") or [])]
    # 0: no limit. Only when somebody has written it, an empty field is a mistake.
    if raw.get("seconds") in (None, "") or number("seconds", 0, 3600) and number("seconds", 0, 3600) < 10:
        raise ValueError("tx_seconds")
    wanted = powers_of(raw)
    powers = {k: float(str(wanted.get(k) or 0).replace(",", ".")) for k in KINDS}
    if not all(1 <= v <= 100 for v in powers.values()):
        raise ValueError("tx_power")
    powers = {k: int(v) for k, v in powers.items()}
    return {"enabled": bool(raw.get("enabled")), "swr": round(number("swr", 1.5, 5), 1), "seconds": int(number("seconds", 0, 3600)),
            "powers": powers, "power": max(powers.values()), **{k: powers["digi"] for k in ("rtty", "psk", "js8")}, "sstv": powers["sstv"], "freedv": powers["freedv"],  # as older versions know it
            "bands": bands, "limits": bool(raw.get("limits"))}


def self_keys(output):
    return getattr(output, "first", False)


FRESH = 0.4  # seconds that what was read for the button is good for


class Transmitter:
    def __init__(self, config, sim, rig, antenna, sound, changed):
        self.config, self.sim, self.rig, self.antenna, self.sound, self.changed = config, sim, rig, antenna, sound, changed
        self.testing = set()  # users in the test mode: for them everything looks as usual, but the radio is never keyed
        self._count = 0  # of the transmissions; whoever watches one must not go on with the next
        self.meters = {}  # what the page shows them meanwhile
        self._who = self._task = self._output = self._cw = None
        self._heard = self._until = 0
        self._looked = -math.inf  # when it was last read where the radio transmits
        self.ended = None  # called with the one who transmitted when somebody or something else ended it
        self.may = None  # (user, band): is he allowed to transmit there?
        self.echo, self._echo = None, None  # gets the sidetone for the one who sends, see audio.Echo
        self._lock = asyncio.Lock()
        self.state = {}
        self.kind, self._wished = "ssb", None  # what is done just now; the power that was lowered for it: (before, now)
        rig.max_power = lambda: self.config["tx"]["powers"][self.kind] / 100
        self._lent = self._guard = None
        rig.locked = self.lent
        self.reset()

    def reset(self):
        """After a change of the settings."""
        c = self.config["tx"]
        self.state.update({"enabled": c["enabled"], "swr": c["swr"], "seconds": c["seconds"], "powers": c["powers"]})
        for key, value in (("on", False), ("test", False), ("user", ""), ("left", 0), ("stop", None), ("lent", False)):
            self.state.setdefault(key, value)
        self.changed.set()

    def _put(self, **values):
        self.state.update(values)
        self.changed.set()

    # -- the highest power -------------------------------------------------

    def turn_to(self, page):
        """Somebody goes on with something else. Not while the radio transmits: then the limit of that counts."""
        if not self.state["on"] and not self._lent:
            self.kind = kind_of(page, self.rig.state.get("mode"))

    async def fit(self):
        """The power never stands higher than it may be here. Back where more is allowed it is as it was before, unless somebody has changed it."""
        r, limits = self.rig.state, ((self.rig.caps or {}).get("levels") or {}).get("RFPOWER")
        now = (r.get("levels") or {}).get("RFPOWER")
        if not limits or now is None or r["status"] != "online" or r["ptt"] or self.state["on"] or self._lent or not self.config["tx"]["enabled"]:
            return
        most, (before, lowered) = max(limits["min"], limits["max"] * self.rig.max_power()), self._wished or (now, None)
        if lowered is not None and abs(now - lowered) > 0.01:
            before = now  # somebody has chosen another one meanwhile
        value = min(before, most)
        self._wished = (before, value) if value < before - 0.005 else None
        if abs(value - now) > 0.005:
            await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": value})

    # -- may we? ----------------------------------------------------------

    def _band(self):
        """'' if transmitting is allowed on this frequency, else the reason."""
        c = self.config["tx"]
        region = self.config["station"].get("iaru") or 0
        if c["limits"]:
            if region not in (1, 2, 3):
                return "tx_region"
        for r in self.rig.sending():  # in split this is the other VFO
            if not r:
                return "tx_split"
            band = tx_band(r["freq"], r["mode"], tx_width(r["mode"], r["width"]), region) if c["limits"] else band_of(r["freq"])
            if not band or band not in c["bands"]:
                return "tx_band"
        return ""

    def look(self, tone=None):
        """Warn before the signal reaches beyond the band, also when somebody transmits at the radio itself."""
        r, region = self.rig.state, self.config["station"].get("iaru") or 0
        found = set()
        if r["status"] == "online" and region in (1, 2, 3):
            found = {edge(v["freq"], v["mode"], v["width"], region, tone) for v in self.rig.sending() if v}
        # Somebody who only listens to a broadcast station needs no warning.
        self.state["edge"] = next((w for w in ("over", "out", "near") if w in found and (w != "out" or r["ptt"])), "")

    def _antenna(self):
        a = self.antenna.state
        if not a["enabled"] or a["status"] != "online":
            return ""
        low, high = a["range"]
        if a["moving"] or (not a["khz"] and low <= self.rig.tx_freq() / 1000 <= high):
            return "tx_antenna"
        return ""

    def _connector(self):
        """The antenna connector chosen at the radio may be only for some bands, or only for receiving."""
        return "" if self.rig.connector_allowed(band_of(self.rig.tx_freq())) else "tx_ant"

    def refusal(self, data=False, cw=None):
        r = self.rig.state
        if self._lent:
            return "tx_lent"
        if not self.config["tx"]["enabled"]:
            return "tx_off"
        if self.state["stop"]:
            return "tx_locked"
        if r["status"] != "online":
            return "offline"
        if self.state["on"] or r["ptt"]:
            return "transmitting"
        if any(v and v["mode"] not in (MORSE if cw else data if isinstance(data, tuple) else DATA if data else VOICE) for v in self.rig.sending()):
            return "cw_mode" if cw else "ft_mode" if data else "tx_mode"
        if not self.sim and not cw and not self.sound.device:
            return "tx_sound"
        return self._band() or self._connector() or self._antenna()

    def barred(self, user):
        """Some users may not transmit on every band."""
        return "tx_user" if self.may and any(not self.may(user, band_of(v["freq"])) for v in self.rig.sending() if v) else ""

    # -- on and off -------------------------------------------------------

    async def press(self, who, user, data=False, cw=None, kind="", least=15, heard=True):
        """Returns an error word or ''. data: tones from this computer instead of a microphone (or the modes that suit them), cw: what keys (see cw.py), kind: whose highest power counts, see KINDS, least: seconds one piece of data takes, heard: with a sidetone for the one who sends."""
        test = user in self.testing
        if self.state["on"] and self.state["test"] and not test:
            await self.release()  # somebody who only tries something out does not keep others from transmitting
        async with self._lock:
            word = self.refusal(data, cw)
            if word in ("", "tx_mode", "ft_mode", "cw_mode", "tx_band", "tx_split", "tx_ant", "tx_antenna"):  # all that depends on what may have changed a moment ago
                try:
                    if time.monotonic() - self._looked > FRESH:
                        await self.rig.refresh()
                except (RigError, OSError, RuntimeError, AttributeError):
                    return "offline"
                self._looked = -math.inf
                word = self.refusal(data, cw)
            word = word or self.barred(user)
            if word:
                return word
            test = user in self.testing  # he may have ended it meanwhile
            self._echo = Echo() if data and heard else None
            output = cw or (Output(self.sim or test, self.sound.device, True) if data else Voice(self.sim or test, self.sound.device))
            try:
                await (cw.start(test) if cw else output.start())
            except OSError:
                return "cw_port" if cw else "tx_sound"
            if test:
                return self._pretend(who, user, output, cw, max(self.config["tx"]["seconds"], least if data else 0) if self.config["tx"]["seconds"] else math.inf)
            try:
                self.kind = "cw" if cw else kind or ("digi" if data else kind_of("", self.rig.state["mode"]))
                limit = self.rig.max_power()
                levels = self.rig.caps["levels"].get("RFPOWER")
                if levels and self.rig.state["levels"].get("RFPOWER", 1) > levels["max"] * limit + 0.005:
                    await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": levels["max"] * limit})
                if self.sim:
                    self.rig._link.voice = lambda: output.level
                if data:
                    await self.rig.usb_sound()
                self._heard = time.monotonic()
                await self.rig.key(True)
            except (RigError, OSError, RuntimeError, AttributeError) as err:
                log.warning("cannot transmit: %s", err)
                await output.stop()
                if not await self._receive():
                    self._put(stop={"why": "stuck", "swr": None})
                return "refused"
            if isinstance(output, Voice):
                output.open()
            self._who, self._output, self._cw, self._heard, self._count = who, output, cw, time.monotonic(), self._count + 1
            # One message of FT8 takes 12.6 seconds and must fit in, and one frame of JS8, too.
            limit = self.config["tx"]["seconds"]
            self._until = time.monotonic() + max(limit, least if data else 0) if limit else math.inf
            self._put(on=True, user=user, left=limit or None, stop=None)
            log.info("transmitting: %s, %s Hz", user, self.rig.state["freq"])
            self._task = asyncio.ensure_future(self._watch())
            return ""

    def _pretend(self, who, user, output, cw, longest):
        """The test mode: from here on nothing reaches the radio, neither the button nor the sound nor the key."""
        self._who, self._output, self._cw, self._heard = who, output, cw, time.monotonic()
        self._until, self.meters, self._count = self._heard + longest, {}, self._count + 1
        self._put(on=True, test=True, user=user, left=None if longest == math.inf else int(longest), stop=None)
        log.info("test mode, nothing is transmitted: %s", user)
        self._task = asyncio.ensure_future(self._watch_test(user))
        return ""

    async def _watch_test(self, user):
        mine = self._count
        while self.state["on"] and self._count == mine:
            now, s, cw = time.monotonic(), self.rig.state, self._cw
            if now - self._heard > (PATIENCE if cw else SILENCE) or now >= self._until or s["status"] != "online" or user not in self.testing or cw and not cw.alive():
                await self.release()
                return
            loud = self._output.level
            power = (s["levels"].get("RFPOWER") or 1) * min(1, loud * (1 if cw else 1.6))
            shown = {"RFPOWER_METER": round(power, 2), "RFPOWER_METER_WATTS": round(power * (s.get("watts") or 100)), "SWR": 1.2 if loud > 0.02 else 1.0, "ALC": 0.0 if cw else round(max(0, loud - 0.6) / 2, 2), "COMP_METER": 0}
            self.meters = {k: v for k, v in shown.items() if k in self.rig.caps["meters"]}
            left = None if self._until == math.inf else int(self._until - now + 0.999)
            self._put(left=left)
            await asyncio.sleep(0.1)

    async def prepare(self):
        """Somebody is about to press the button: look at the radio meanwhile, that saves the time later. Transmits nothing."""
        async with self._lock:
            begun = time.monotonic()
            if self.refusal() not in ("", "tx_mode", "tx_band", "tx_split", "tx_ant", "tx_antenna"):
                return
            try:
                await self.rig.refresh()
                self._looked = begun
            except (RigError, OSError, RuntimeError, AttributeError):
                pass  # press() finds out

    def audio(self, who, data):
        if who is self._who and self._output:
            self._heard = time.monotonic()
            self._output.put(data)
            if self._echo and self.echo and data:
                self.echo(self.state["user"], self._echo.pack(data))

    async def release(self, who=None, why="", swr=None):
        """End transmitting. Without who, whoever it is. why: tell the page and lock where that matters."""
        # Whoever asks for it may be gone himself in this moment, and half an end would leave the radio transmitting.
        await asyncio.shield(asyncio.ensure_future(self._release(who, why, swr)))

    async def _release(self, who, why, swr):
        if who is not None and who is not self._who:
            return
        if who is not None and not why and isinstance(self._output, Voice):
            # Letting go of the button: what was said before still goes out. STOP and the protections do not wait for that.
            voice, until = self._output, time.monotonic() + WHOLE
            while self._output is voice and time.monotonic() < until and voice.rest() > 0:
                self._heard = time.monotonic()
                await asyncio.sleep(min(0.02, voice.rest() + 0.001))
            if self._output is voice:
                await asyncio.sleep(0 if voice.sim else AFTER)
            if who is not self._who:
                return
        async with self._lock:
            if not self.state["on"]:
                return
            talker, output, test = self._who, self._output, self.state["test"]
            if self._echo and self.echo:
                self.echo(self.state["user"], None)
            self._echo = None
            self._who = self._output = self._cw = None
            if self_keys(output):
                await output.stop()  # the key comes up first, that alone ends the signal
            stuck = not await self._receive()
            await output.stop()
            why = "stuck" if stuck else "" if test else why
            self._put(on=False, test=False, user="", left=0, stop={"why": why, "swr": swr} if why else None)
            log.info("receiving%s", " (%s)" % why if why else "")
        if who is None and self.ended:
            await self.ended(talker)

    async def _receive(self):
        try:
            if self.rig.keyed:
                await self.rig.key(False)
            return True
        except Exception as err:
            log.error("the radio does not switch to receive: %s", err)
            return False

    async def acknowledge(self):
        if self.state["stop"] and not self.state["on"]:
            if self.rig.keyed and not await self._receive():
                return "refused"
            self._put(stop=None)
        return ""

    async def stop(self):
        await self.release()
        await end(self._task)

    # -- a modem that keys the transmitter by itself ------------------------

    def _channel(self, low, high):
        """'' if a signal between these two frequencies may be sent, else the reason."""
        c, region = self.config["tx"], self.config["station"].get("iaru") or 0
        if c["limits"]:
            if region not in (1, 2, 3):
                return "tx_region"
            band = tx_band(low, "USB", high - low, region)
        else:
            band = band_of(low) if band_of(low) == band_of(high) else ""
        return "" if band and band in c["bands"] else "tx_band"

    def may_lend(self, low, high):
        """Before the radio is tuned: what would be in the way."""
        r = self.rig.state
        if not self.config["tx"]["enabled"]:
            return "tx_off"
        if self.state["stop"]:
            return "tx_locked"
        if r["status"] != "online":
            return "offline"
        if self.state["on"] or r["ptt"]:
            return "transmitting"
        if self._lent:
            return "tx_lent"
        return self._channel(low, high)

    async def lend(self, sent, low, high, cut, modes=DATA):
        """The radio transmits on sent, and from now on a modem uses it between low and high.

        cut(why) is called when that has to end at once. Returns an error word or ''.
        """
        async with self._lock:
            word = self.may_lend(low, high)
            if not word:
                try:
                    await self.rig.refresh()
                    self.kind = "winlink"
                    limit = self.rig.max_power()
                    levels = self.rig.caps["levels"].get("RFPOWER")
                    if levels and self.rig.state["levels"].get("RFPOWER", 1) > levels["max"] * limit + 0.005:
                        await self.rig.command({"cmd": "level", "name": "RFPOWER", "value": levels["max"] * limit})
                except (RigError, OSError, RuntimeError, AttributeError):
                    word = "offline"
            word = word or self._moved(sent, modes) or self._connector() or self._antenna()
            if not word:
                self._lent = {"sent": sent, "modes": modes, "low": low, "high": high, "cut": cut}
                self._guard = asyncio.ensure_future(self._watch_modem())
                self._put(lent=True)
            return word

    def lent(self):
        return bool(self._lent)

    async def modem_key(self, on):
        """A modem without a transmitter of its own keys the radio through here. False if it did not work."""
        async with self._lock:
            if not on:
                return await self._receive()
            if not self._lent or self.state["stop"]:
                return False
            try:
                await self.rig.key(True)
                return True
            except (RigError, OSError, RuntimeError, AttributeError) as err:
                log.warning("cannot transmit: %s", err)
                await self._receive()
                return False

    def _moved(self, sent, modes):
        """The modem only stays within its channel as long as the radio does."""
        for r in self.rig.sending():
            if not r or abs(r["freq"] - sent) > 20 or r["mode"] not in modes:
                return "tx_moved"
        return ""

    async def take_back(self):
        self._lent = None
        self._put(lent=False)
        guard, self._guard = self._guard, None
        if guard is not asyncio.current_task():
            await end(guard)
        await self.modem_key(False)

    async def _watch_modem(self):
        """The same protections as for our own transmissions, but the only means is to silence the modem."""
        high, seen, since, fresh = 0, self.rig.readings, None, time.monotonic()
        while self._lent:
            now, rig, why, swr = time.monotonic(), self.rig, "", None
            keyed = rig.state["ptt"]
            since = (since or now) if keyed else None
            if rig.state["status"] == "online":
                fresh = now
            if rig.readings != seen:
                seen, value = rig.readings, rig.state["meters"].get("SWR")
                high = high + 1 if keyed and value is not None and value >= self.config["tx"]["swr"] else 0 if value is not None else high
                if high >= 2:
                    why, swr = "swr", value
            if why:
                pass
            elif now - fresh > BLIND:
                why = "radio"
            elif rig.keyed and rig.unkeyed >= 3:
                why = "radio"
            elif since and now - since > LONGEST:
                why = "stuck"  # PACTOR changes between sending and listening every few seconds
            elif rig.state["status"] == "online" and self._moved(self._lent["sent"], self._lent["modes"]):
                why = "moved"
            elif rig.state["status"] == "online" and self._connector():
                why = "ant"
            elif self._channel(self._lent["low"], self._lent["high"]) or not self.config["tx"]["enabled"]:
                why = "band"
            elif self.antenna.state["enabled"] and self.antenna.state["moving"]:
                why = "antenna"
            if why:
                self._put(stop={"why": why, "swr": swr})  # from now on modem_key() refuses
                if rig.keyed and not await self.modem_key(False):
                    self._put(stop={"why": "stuck", "swr": swr})
                log.warning("the modem is stopped: %s", why)
                self._lent["cut"](why)
                return
            await asyncio.sleep(0.05)

    # -- the protections --------------------------------------------------

    async def _watch(self):
        high, seen, fresh = 0, self.rig.readings, time.monotonic()
        measures = "SWR" in self.rig.caps["meters"]
        sent, mine = None, self._count  # sent: when the radio last said that it transmits
        while self.state["on"] and self._count == mine:
            now, rig = time.monotonic(), self.rig
            why, swr = "", None
            reading = rig.readings
            if reading != seen:
                seen, value = reading, rig.state["meters"].get("SWR")
                if not rig.unkeyed or sent and self._cw and not self._cw.level:
                    sent = now  # a rest in keying is no reason, however long it is
                if value is not None or not measures:
                    fresh = now
                if value is not None and value >= self.config["tx"]["swr"]:
                    high += 1
                elif not self._cw or (value or 0) > 1.05:
                    high = 0  # in telegraphy a reading between two elements says nothing
                if high >= 2:  # twice in a row, a single reading can be wrong
                    why, swr = "swr", value
            if why:
                pass
            elif now - self._heard > (PATIENCE if self._cw else SILENCE):
                why = "lost"
            elif now >= self._until:
                why = "time"
            elif rig.state["status"] != "online" or not rig.keyed:
                why = "radio"
            elif now - fresh > BLIND:
                why = "blind"
            # In telegraphy many radios go to receive in every pause between two words, and some never say that they transmit.
            elif rig.unkeyed >= 3 if not self._cw else sent and now - sent > RESTS:
                why = "radio"  # switched off at the radio itself or by its own protection
            elif self._band() or self.barred(self.state["user"]):
                why = "band"
            elif self._connector():
                why = "ant"
            elif self._cw and not self._cw.alive():
                why = "keyer"
            elif self.antenna.state["enabled"] and self.antenna.state["moving"]:
                why = "antenna"
            if why:
                await self.release(why=why, swr=swr)
                return
            left = None if self._until == math.inf else int(self._until - now + 0.999)
            if left != self.state["left"]:
                self._put(left=left)
            await asyncio.sleep(0.05)

    async def command(self, msg):
        """Everybody may stop, the lock after a stop has to be confirmed."""
        if msg.get("cmd") == "stop":
            if self._lent:
                self._lent["cut"]("")
            await self.release()
            return ""
        if msg.get("cmd") == "ready":
            if not self._lock.locked():
                self._getting = asyncio.ensure_future(self.prepare())  # STOP must not wait for that
            return ""
        if msg.get("cmd") == "ack":
            return await self.acknowledge()
        return "invalid"
