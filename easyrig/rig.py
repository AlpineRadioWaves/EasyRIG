"""Keeps the transceiver connected, reads its state and carries out commands.

The page cannot key the transmitter through command(). Only key() does that, and only tx.py
calls it, because the protections are there.
"""

import asyncio
import errno
import json
import logging
import random
import re
import termios
import time

from . import civ, hamlib, power, sculan
from .bands import BY_NAME, band_of
from .device import Device, NoDevice, check_port, valid_port
from .files import settle
from .hamlib import RigError
from .tasks import end

log = logging.getLogger("easyrig.rig")

LEVELS = ("MICGAIN", "COMP", "RF", "RFPOWER", "IF", "NOTCHF", "CWPITCH", "NR", "NB")
WHOLE = ("IF", "NOTCHF", "CWPITCH")
FUNCS = ("COMP", "MN", "NR", "NB", "ANF", "BC")
AUTO_NOTCH = ("ANF", "BC")  # the radio looks for the tone itself; Kenwood calls it beat cancel
# The equalizer for the microphone, which Hamlib does not know: command, off, on. Only what the manuals say.
MIC_EQ = {1042: ("PR1", "1", "2"), 1040: ("PR1", "1", "2"), 1044: ("PR1", "1", "2"), 1035: ("PR1", "1", "2"), 1036: ("PR1", "0", "1"),  # Yaesu FTDX10, FTDX101, FT-991, FT-891
          2041: ("EQT0", "0", "1"), 2039: ("EQT0", "0", "1")}  # Kenwood TS-890S, TS-990S
HOPE = 45  # seconds after the call to wake up in which a radio may still be starting
SSB, SSB_WIDTH = ("USB", "LSB"), 3000  # Hz, the usual width
WIDE = 3000  # Hz for FT8 and PSK
FTDX10, FTDX101 = 1042, (1040, 1044)
# Menu items of some Yaesus for SSB: transmit audio from the rear, and there from USB. With that the front
# microphone is off, so both only change while EasyRIG transmits.
SSB_AUDIO = {FTDX10: ("EX010113", "EX010114"), **dict.fromkeys(FTDX101, ("EX010111", "EX010112"))}
# The same for DATA: microphone or rear, which jack at the rear, and RPORT GAIN, how strongly the radio amplifies it.
SSB_REAR = {FTDX10: (*SSB_AUDIO[FTDX10], "EX010115"), **{m: (*SSB_AUDIO[m], "EX010113") for m in FTDX101}}
DATA_AUDIO = {FTDX10: ("EX010415", "EX010416", "EX010417"), **dict.fromkeys(FTDX101, ("EX010413", "EX010414", "EX010415"))}
# Radios with a second receiver that hears the VFO B while the first one hears the VFO A. Those that only
# have it for another band (IC-9700, TS-2000, FTX-1) are not among them.
TWO_RECEIVERS = {1040, 1044, 1032, 1029, 1030, 1050, 1002, 1003, 1024, 1004, 1025,  # Yaesu FTDX101, FTDX5000, FT-2000, FTDX9000, FT-1000
                 3078, 3092, 3056, 3075,  # Icom IC-7610, IC-7760, IC-7800, IC-785x
                 2039, 2029, 2043, 2047, 16008}  # Kenwood TS-990S, Elecraft K3, K3S, K4, Ten-Tec Orion
RECEIVERS = {"A": "01", "B": "10", "AB": "00"}  # FTDX101, command FR: main and sub, 0 = receive, 1 = mute
MOST_ANTS = {3068: 2, 1037: 3}  # Icom IC-9100: the others belong to one band each; Yaesu FTDX3000: Hamlib names one too many
NO_ANTS = {3070, 2019, 2020}  # Icom IC-7100 and two handhelds: the band decides
RX_ANT = {3026, 3027, 3047, 3057, 3056, 3062, 3063, 3075, 3078}  # Icom with a connector only for receiving, on or off for each antenna
ANT5_RX = {1029, 1030, 1032}  # Yaesu FT-2000, FTDX9000, FTDX5000: number 5 is the one only for receiving
LETTER = {"VFOA": "A", "Main": "A", "MainA": "A", "VFOB": "B", "Sub": "B", "MainB": "B"}
METERS = ("RFPOWER_METER_WATTS", "RFPOWER_METER", "ALC", "COMP_METER", "SWR")
VOICE_STEPS = [300, 400, 600, 850, 1100, 1200, 1500, 1650, 1800, 1950, 2100, 2200, 2300, 2400, 2500, 2600,
               2700, 2800, 2900, 3000, 3200, 3500, 4000]
NARROW_STEPS = [50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 600, 800, 1200, 1400, 1700, 2000, 2400,
                3000, 3200, 3500, 4000]

# In front of the receiver, where the manuals differ from the usual names or from the list in Hamlib.
PREAMPS = {1032: ("IPO1", "AMP1", "AMP2"), 3081: ("", "INT", "EXT"), 3090: ("", "ON")}  # Yaesu FTDX5000, Icom IC-9700 (EXT: on the mast), IC-905
ONE_ON_VHF = (1051, 3085, 3070)  # FTX-1, IC-705, IC-7100: from 144 MHz on their preamp is only on or off


def front_end(caps, model):
    """Preamplifier and attenuator: level of Hamlib -> [value, name] of each position. An empty name means off."""
    found, yaesu = {}, model // 1000 == 1
    steps = caps.get("preamp") or []
    if steps and "PREAMP" in caps["set"] and "PREAMP" in caps["get"]:
        one = len(steps) == 1
        names = PREAMPS.get(model) or (("IPO", "AMP") if one else ("IPO", "AMP1", "AMP2", "AMP3")) if yaesu else PREAMPS.get(model) or (("", "ON") if one else ("", "1", "2", "3"))
        found["PREAMP"] = [list(pair) for pair in zip([0, *steps], names)]
    steps = caps.get("att") or []
    if steps and "ATT" in caps["set"] and "ATT" in caps["get"]:
        found["ATT"] = [[0, ""], *([value, str(value)] for value in steps)]
    return found


def antennas(caps, model):
    """[[number, name as at the radio]] of the connectors that can be chosen."""
    numbers = [] if model in NO_ANTS else [n for n in caps.get("ants") or [] if n <= MOST_ANTS.get(model, 5)]
    names = {3: "ANT3/RX"} if model in FTDX101 else {5: "ANT RX"} if model in ANT5_RX else {}
    return [[n, names.get(n, "ANT%d" % n)] for n in numbers] if len(numbers) > 1 else []


def check_connectors(raw, numbers, bands):
    """Names and allowed bands of the antenna connectors, from the page or a file."""
    found = {}
    for n in numbers:
        one = raw.get(str(n)) or {}
        name, on = " ".join(str(one.get("name") or "").split()), one.get("bands")
        if len(name) > 12 or not name.isprintable() or on is not None and (not isinstance(on, list) or any(b not in BY_NAME for b in on)):
            raise ValueError("invalid")
        found[str(n)] = {"name": name, "bands": None if on is None or bands and set(bands) <= set(on) else [b for b in BY_NAME if b in on]}
    return found


def check_all_connectors(raw):
    return {str(int(model)): check_connectors(each, [int(n) for n in each if n in ("1", "2", "3", "4", "5")], []) for model, each in list(raw.items())[:50]}


def web_caps(caps, model=0):
    """Only what the page shows: a control the radio does not have must not appear."""
    widths = {}
    for mode in caps["modes"]:
        steps = set(caps["widths"].get(mode, []))
        if mode in caps["free"]:
            steps |= set(VOICE_STEPS if mode in ("USB", "LSB") else NARROW_STEPS)
        if len(steps) > 1:
            widths[mode] = sorted(steps)
    levels = {k: v for k, v in caps["set"].items() if k in LEVELS}
    for name, v in levels.items():
        if v["max"] <= v["min"] and name not in WHOLE:
            levels[name] = {"min": 0.0, "max": 1.0, "step": 0.01}  # Hamlib does not know the steps, but these always go from 0 to 1
    if model // 1000 == 1 and 0 < levels.get("NR", {}).get("step", 0) < 0.1:
        levels["NR"] = {**levels["NR"], "min": levels["NR"]["step"]}  # Yaesu counts from 1 to 15
    pair = caps["vfos"] if len(caps["vfos"]) == 2 else []
    funcs = [f for f in FUNCS if f in caps["funcs"] and not (f == "BC" and "ANF" in caps["funcs"])] + (["MICEQ"] if model in MIC_EQ else [])
    return {
        "modes": caps["modes"], "bands": caps["bands"], "widths": widths,
        "levels": {k: v for k, v in levels.items() if v["max"] > v["min"]},
        "funcs": funcs, "front": front_end(caps, model), "front_vhf": model in ONE_ON_VHF,
        "ants": antennas(caps, model), "ant_rx": model in RX_ANT,
        "smeter": "STRENGTH" in caps["get"],
        "scope": "SPECTRUM" in caps["funcs"],  # sends its spectrum over the same line, see civ.py
        "meters": [m for m in METERS if m in caps["get"]],
        "vfos": bool(pair), "pair": pair, "copy": caps["copy"] and bool(pair), "both": caps["both"],
        "split": bool(pair and caps.get("split")), "dual": bool(pair and model in TWO_RECEIVERS), "watch": "DUAL_WATCH" in caps["funcs"],
        # Whether both receivers can be switched on and off from here, not only by the split.
        "receivers": bool(pair and model in TWO_RECEIVERS and (model in FTDX101 or "DUAL_WATCH" in caps["funcs"])),
    }


class SimLink:
    """Stands in for rigctld and offers what the chosen model can do."""

    def __init__(self, caps):
        self.caps = caps
        band = next((b for b in ("20 m", *caps["bands"]) if b in caps["bands"]), None)
        freq, mode = (BY_NAME[band][3], BY_NAME[band][4]) if band else (14205000, "USB")
        freq = 14205000 if band == "20 m" else freq
        mode = mode if mode in caps["modes"] else (caps["modes"] or ["USB"])[0]
        self.a, self.b = caps["pair"] or ("VFOA", "VFOB")
        self.vfo, self.split, self.both = self.a, False, False
        self.data = {self.a: [freq, mode, self._width(mode)], self.b: [freq + 20000, mode, self._width(mode)]}
        start = {"MICGAIN": 0.45, "COMP": 0.35, "RF": 1.0, "RFPOWER": 0.8, "IF": 0, "NOTCHF": 1000, "CWPITCH": 600, "NR": 0.533, "NB": 5}
        self.level = {k: max(v["min"], min(v["max"], start[k])) for k, v in caps["levels"].items()}
        self.level.update({k: 0 for k in caps["front"]})
        self.ant, self.ant_rx = {self.a: 1, self.b: 1}, 0
        self.func = {f: int(f == "COMP") for f in caps["funcs"]}
        self.s, self.ptt, self.voice, self.usb, self.rear, self.rear_ssb = -15.0, False, lambda: 0.0, True, 10, 50  # rear: RPORT GAIN

    def _width(self, mode):
        want = {"CW": 500, "CWR": 500, "RTTY": 500, "PKTUSB": 3000, "PKTLSB": 3000, "AM": 9000, "FM": 16000}.get(mode, 2400)
        steps = self.caps["widths"].get(mode)
        return min(steps, key=lambda w: abs(w - want)) if steps else want

    def close(self):
        pass

    async def ask_vfo(self, command):
        _, vfo, freq = command.split()  # only set_freq so far
        self.data[vfo][0] = int(freq)

    async def ask(self, command, timeout=0):
        await asyncio.sleep(0.002)
        name, *arg = command.split()
        now = self.data[self.vfo]
        if name == "get_freq":
            return {"Frequency": str(now[0])}
        if name == "set_freq":
            now[0] = int(arg[0])
        elif name == "get_mode":
            return {"Mode": now[1], "Passband": str(now[2])}
        elif name == "set_mode":
            now[1] = arg[0]
            now[2] = int(arg[1]) if int(arg[1]) > 0 else self._width(arg[0])
        elif name == "get_vfo":
            return {"VFO": self.vfo}
        elif name == "set_vfo":
            self.vfo = arg[0]
        elif name == "get_vfo_info":
            f, m, w = self.data[arg[0]]
            return {"Freq": str(f), "Mode": m, "Width": str(w)}
        elif name == "get_ant" and self.caps["ants"]:
            return {"AntCurr": "ANT%d" % self.ant[self.vfo], "Option": str(self.ant_rx)}
        elif name == "set_ant" and self.caps["ants"]:
            self.ant[self.vfo], self.ant_rx = int(arg[0]), int(arg[1])
            if not self.caps["dual"]:
                self.ant = dict.fromkeys(self.ant, int(arg[0]))
        elif name == "vfo_op" and arg[0] == "CPY":
            self.data[self.b if self.vfo == self.a else self.a] = list(now)
        elif name == "set_split_vfo":
            self.split = arg[0] == "1"
        elif name == "get_split_vfo":
            return {"Split": str(int(self.split)), "TX VFO": self.b if self.split else self.vfo}
        elif name == "get_ptt":
            return {"PTT": "1" if self.ptt else "0"}
        elif name == "set_ptt":
            self.ptt = arg[0] == "1"
        elif name == "get_level" and arg[0] in self.caps["meters"]:
            strong = self.rear / 10 if now[1].startswith("PKT") else 1
            loud, band = self.voice() * strong if self.ptt else 0.0, band_of(self.data[self.b if self.split else self.vfo][0])
            full = min(1.0, loud * 4)  # the rest only moves the ALC
            # On 160 m the simulated antenna does not fit, so that the stop can be tried.
            return {"": str({"RFPOWER_METER_WATTS": 100 * self.level.get("RFPOWER", 1) * full, "RFPOWER_METER": self.level.get("RFPOWER", 1) * full, "ALC": max(0, loud - 0.25),
                             "COMP_METER": loud * 12 if self.func.get("COMP") else 0, "SWR": 1.0 if loud < 0.02 else 4.6 if band == "160 m" else 1.3 + random.uniform(0, 0.1)}[arg[0]])}
        elif name == "power2mW":
            return {"Power mW": "25000" if arg[2] == "AM" else "100000"}
        elif name == "get_level" and arg[0] == "STRENGTH":
            self.s = max(-48, min(18, self.s + random.uniform(-6, 6) - (self.s + 14) * 0.15))
            return {"": str(round(self.s))}
        elif name == "get_level" and arg[0] in self.level:
            return {"": str(self.level[arg[0]])}
        elif name == "set_level":
            self.level[arg[0]] = float(arg[1])
        elif name == "get_func" and arg[0] in self.func:
            return {"": str(self.func[arg[0]])}
        elif name == "set_func" and arg[0] in self.func:
            self.func[arg[0]] = int(arg[1])
        else:
            raise RigError(-11)
        return {}


class Rig(Device):
    title = "radio"

    def __init__(self, config, sim=False):
        self.caps, self._missing, self._dirty, self._moved = None, set(), False, 0.0
        self.keyed = False  # EasyRIG itself transmits
        self._refused = {}  # preamplifier or attenuator: when to ask for it again
        self._off = self._called = False  # simulated radio is off; EasyRIG has switched it on and waits for it
        self._hope = 0.0  # until then it may still be starting
        self._turning, self._work, self._seen = "", None, None  # "on" or "off" while it is being switched; the radio that has answered
        self.restore, self.unkeyed = [], 0  # menu items to set back; how often the radio denied that it transmits
        self.readings = 0  # how often the meters were read
        self.max_power = lambda: 1.0
        self._loud = None  # the power before hush()
        self.locked = lambda: False  # while a modem uses the radio it has to stay where it is
        self._mark = config.dir / "transmitting"  # still there after a crash: the radio may be stuck
        self._jack, self._modem = config.dir / "modem-sound", False  # the note: DATA listens to the jack and not to USB; a modem needs that now
        self._watched = None  # how to switch the second receiver off again
        self.scope = None  # civ.Line, as long as the spectrum comes from the radio
        super().__init__(config, sim)

    # -- life cycle -------------------------------------------------------

    def _reset(self, status, error=""):
        conf = self.config["rig"]
        if error == "silent" and power.possible(conf) and self._met():
            error = "off" if not self._called else "" if time.monotonic() < self._hope else "wake"
        name = (conf["maker"] + " " + conf["name"]).strip() if conf["model"] or not self.sim else "Yaesu FTDX10"
        self.state = {"status": status, "error": error, "sim": self.sim, "name": name, "caps": None,
                      "freq": 0, "band": "", "mode": "", "width": 0, "vfo": "A", "other": None, "split": False, "tx": "A", "rx": "", "ptt": False,
                      "s": None, "meters": {}, "levels": {}, "funcs": {}, "front": {}, "watts": None, "watts_top": None, "rear": None, "rear_ssb": None,
                      "ant": None, "ant_tx": None, "ant_rx": None, "ants": [], "power": self._power()}
        self._power_of = None
        self._note()

    async def stop(self):
        work, self._work = self._work, None
        await end(work)  # it may be switching the radio on just now
        self._turning = ""
        await self._quit()

    async def _quit(self):
        await super().stop()
        self.save_memory()

    # -- switching the radio on and off ---------------------------------------

    def _power(self):
        """What the switch shows: can, whether EasyRIG has switched this radio on before (proven), and what is going on just now."""
        conf = self.config["rig"]
        if not (power.possible(conf) or self.sim):
            return None
        return {"proven": self.sim or self._proven(), "busy": self._turning or ("on" if time.monotonic() < self._hope else "")}

    def _proven(self):
        try:
            return (self.config.dir / "rig-power").read_text().strip() == "%(model)s %(port)s" % self.config["rig"]
        except OSError:
            return False

    def _prove(self):
        """It has worked: from now on it is safe to switch this radio off remotely."""
        log.info("the radio has been switched on")
        try:
            (self.config.dir / "rig-power").write_text("%(model)s %(port)s\n" % self.config["rig"])
        except OSError as err:
            log.warning("%s", err)

    def _met(self):
        """No answer is no surprise if this radio has answered before."""
        conf = self.config["rig"]
        return self._seen == (conf["model"], conf["port"], conf["baud"]) or self._proven()

    async def _switch(self, on):
        if (self.state.get("power") or {}).get("busy"):
            return "busy_power"
        if not self.state.get("power"):
            return "invalid"
        if on:
            if self.state["status"] == "online":
                return ""
            self._turning = "on"
        else:
            if self.state["status"] != "online":
                return "offline"
            if self.state["ptt"] or self.keyed:
                return "transmitting"
            if self.locked():
                return "tx_lent"
            try:
                if not self.sim:
                    await self._link.ask("set_powerstat 0")
            except (RigError, OSError, ConnectionError) as err:
                log.info("switching off: %s", err)
                if isinstance(err, RigError):
                    return "refused"
            self._turning = "off"
        self._hope, self._called = 0.0, False
        self._put("power", self._power())
        self._work = asyncio.ensure_future(self._turn(on))
        return ""

    async def _turn(self, on):
        """In the background: it takes up to half a minute."""
        conf, loop, gone = dict(self.config["rig"]), asyncio.get_running_loop(), []
        try:
            await self._quit()
            self._reset("connecting")
            if self.sim:
                await asyncio.sleep(2)
                self._off = not on
            elif on:
                baud = conf["baud"] or (await hamlib.model_caps(conf["model"]))["baud"]
                try:
                    heard = await loop.run_in_executor(None, power.wake, conf, baud, lambda: bool(gone))
                    log.info("the radio was called, %s", "it answers" if heard else "no answer yet")
                finally:
                    gone.append(True)
            else:
                await asyncio.sleep(3)
        except asyncio.CancelledError:
            raise  # whoever stops this goes on by himself
        except Exception:
            log.exception("switching")
        # Whether it is on now is only decided by the ordinary connection. It may still be starting.
        self._turning, self._work, self._called, self._hope = "", None, on, time.monotonic() + HOPE if on else 0
        self._reset("connecting" if on else "offline", "" if on else "off")
        self.start()

    def knows_ptt(self):
        """Some radios do not tell whether they transmit."""
        return "get_ptt" not in self._missing

    def wants_scope(self):
        c = self.config["sdr"]
        return c["enabled"] and c["source"] == "rig"

    def _wanted(self):
        return self.sim or bool(self.config["rig"]["model"])

    async def _connect(self):
        conf = self.config["rig"]
        if self._off:
            raise NoDevice("off")
        if self.sim:
            raw = hamlib.sim_radio(conf["model"] or FTDX10)["caps"]
            self._link = SimLink(web_caps(raw, conf["model"] or FTDX10))
        else:
            raw = await hamlib.model_caps(conf["model"])
            if not raw["modes"]:
                raise NoDevice("hamlib")
            speed = conf["baud"] or raw["baud"]
            if self.wants_scope() and "SPECTRUM" in raw["funcs"] and conf["port"].startswith("/dev/") and hasattr(termios, "B%d" % speed):
                check_port(conf["port"])
                try:
                    self.scope = civ.Line(conf["port"], speed, int(conf["civ"] or "0", 0))
                except (OSError, termios.error) as err:
                    raise NoDevice("busy" if getattr(err, "errno", 0) == errno.EBUSY else "cable")
                conf = {**conf, "port": self.scope.port}
            await self._launch("rigctld", conf, *(["-c", conf["civ"]] if conf["civ"] else []))
        self.caps, self._missing, self._watched = web_caps(raw, conf["model"] or FTDX10), set(), None
        self._refused = {}

    # -- reading ----------------------------------------------------------

    async def _get(self, command, key=""):
        """Read one value; what the radio does not support is not asked again."""
        if command in self._missing:
            return None
        try:
            return (await self._link.ask(command)).get(key)
        except RigError as err:
            if err.code in (-1, -4, -11):  # invalid, not implemented, not available
                self._missing.add(command)
            return None

    # -- split ------------------------------------------------------------

    def name(self, letter):
        return self.caps["pair"]["AB".index(letter)]

    def sending(self):
        """Frequency, mode and width of the VFO that transmits; None instead if the radio does not tell them.

        Both VFOs if it is not clear which one it would be.
        """
        s = self.state
        own = {"freq": s["freq"], "mode": s["mode"], "width": s["width"]}
        if not s["split"]:
            return [own]
        return [s["other"]] if s["tx"] != s["vfo"] else [own, s["other"]]

    def tx_freq(self):
        """The antenna has to fit where the radio transmits."""
        return (self.sending()[0] or self.state)["freq"]

    def ears(self):
        """What the listener gets: "stereo" with both receivers, otherwise the channel of the one in use, None without a second receiver."""
        if not self.caps or not self.caps["dual"]:
            return None
        if self.state["split"] or self.state["rx"] == "AB":
            return "stereo"
        return "AB".index(self.state["rx"] or self.state["vfo"])

    def main_ear(self):
        """The channel of the receiver on whose frequency we work, while both are heard."""
        return 0 if self.state["split"] else "AB".index(self.state["vfo"])

    async def _read_receivers(self):
        """Which of the two receivers are on: A, B or AB."""
        if not self.caps["receivers"]:
            return ""
        if self.sim:
            found = "AB" if self._link.both else self.state["vfo"]
        elif self.config["rig"]["model"] in FTDX101:
            now = await self._get("send_cmd FR;", "Reply") or ""
            found = next((k for k, v in RECEIVERS.items() if now == "FR%s;" % v), "")
        else:
            found = "AB" if await self._get("get_func DUAL_WATCH") == "1" else self.state["vfo"]
        self._put("rx", found)
        return found

    async def _set_receivers(self, want):
        """want: A, B or AB. If only one stays on, it is also the one in use."""
        if self.sim:
            self._link.both = want == "AB"
        elif self.config["rig"]["model"] in FTDX101:
            await self._menu("FR", RECEIVERS[want])
        else:
            await self._link.ask("set_func DUAL_WATCH %d" % (want == "AB"))
        if want != "AB" and want != self.state["vfo"]:
            await self._link.ask("set_vfo " + self.name(want))
            await self._read_vfo(want)
        self._put("rx", want)

    async def refresh(self):
        """Read again what decides about where we transmit: somebody may have turned a knob a moment ago."""
        ask = self._link.ask
        if not self.sim:
            await ask("set_cache 50")  # usually Hamlib repeats answers for up to a second
        try:
            if self.caps["vfos"]:
                await self._read_vfo(quick=True)
            self._put("freq", int(float((await ask("get_freq"))["Frequency"])))
            self._put("band", band_of(self.state["freq"]))
            await self._read_mode()
            if self.guarded():
                await self._read_antenna()
        finally:
            if not self.sim:
                await ask("set_cache 500")

    async def _set_split(self, on):
        ask, s = self._link.ask, self.state
        if on:
            if s["vfo"] != "A":
                await ask("set_vfo " + self.name("A"))
                await self._read_vfo("A")
                self._put("freq", int(float((await ask("get_freq"))["Frequency"])))
                self._put("band", band_of(s["freq"]))
                await self._read_mode()
            # A VFO B on another band is a leftover, the antenna may not even fit there.
            if s["other"] and band_of(s["other"]["freq"]) != band_of(s["freq"]):
                if self.caps["copy"]:
                    await ask("vfo_op CPY")
                else:
                    await self._link.ask_vfo("set_freq %s %d" % (self.name("B"), s["freq"]))
        await ask("set_split_vfo %d %s" % (on, self.name("B" if on else "A")))
        if self.caps["dual"]:
            try:
                await self._second_receiver(on)
            except RigError as err:  # split works without it, the right ear stays silent
                log.info("second receiver: %s", err)
        self._put("split", on)
        self._put("tx", "B" if on else s["vfo"])
        await self._read_vfo()

    async def _second_receiver(self, on):
        """Both have to receive in split. Afterwards they are as they were before."""
        if not self.caps["receivers"]:
            return
        if on:
            now = await self._read_receivers()
            if now != "AB":
                self._watched = now
                await self._set_receivers("AB")
        elif self._watched:
            before, self._watched = self._watched, None
            await self._set_receivers(before)

    async def wide(self):
        """FT8 and PSK need the whole 3 kHz: open the filter, and with the FTDX10 and FTDX101 the roofing filter as well.
        A narrower one would hide most of the stations. Whoever wants it narrow can still set it afterwards."""
        try:
            steps = (self.caps or {}).get("widths", {}).get(self.state["mode"], [])
            if steps and self.state["width"] < WIDE:
                await self.command({"cmd": "width", "value": next((w for w in steps if w >= WIDE), steps[-1])})
            model = self.config["rig"]["model"]
            if self.sim or not self._link or model not in (FTDX10, *FTDX101):
                return
            item = "RF1" if model != FTDX10 and self.state["vfo"] == "B" else "RF0"  # main or sub
            now = await self._get("send_cmd %s;" % item, "Reply") or ""
            if now[:3] == item and now[3:4] in tuple("34589A"):  # below 3 kHz; the radio answers with 6 to A, older ones with 1 to 5
                await self._link.ask("send_raw ; %s2;%s;" % (item, item))
        except (RigError, OSError, AttributeError) as err:
            log.warning("filter: %s", err)

    # -- transmitting: only for tx.py --------------------------------------

    async def _menu(self, item, value):
        """Set something with a CAT command of the radio and read it back.

        send_cmd would wait two seconds for one answer per semicolon, send_raw takes the first one.
        """
        want = item + value + ";"
        for _ in range(2):  # the first answer can be a late one to something else
            got = (await self._link.ask("send_raw ; %s%s;" % (want, item))).get("Send raw answer", "")
            if got.split(";")[0] + ";" == want:
                return
        raise RigError(-9)

    # -- the scope of the radio, whose picture comes through the SCU-LAN10 --------

    def scope_model(self):
        """Can the scope be set from here?"""
        return not self.sim and self.state["status"] == "online" and self.config["rig"]["model"] in sculan.MODEL

    async def scope_mode(self, which):
        """center, cursor or fix of the receiver 0 or 1, or ''."""
        if not self.scope_model() or self.keyed or which and self.config["rig"]["model"] not in FTDX101:
            return ""
        got = re.match(r"SS%d6([0-9AB])" % which, await self._get("send_cmd SS%d6;" % which, "Reply") or "")
        return sculan.mode_of(got[1]) if got else ""

    async def set_scope(self, which, what, value):
        """what: 5 the span, 6 the mode. Only the picture changes, nothing of receiving and transmitting."""
        if not self.scope_model():
            return "sdr_lan_cat"
        if self.keyed or self.state["ptt"]:
            return "transmitting"
        which = which if self.config["rig"]["model"] in FTDX101 else 0
        try:
            if what == "6":
                got = re.match(r"SS%d6([0-9AB])" % which, await self._get("send_cmd SS%d6;" % which, "Reply") or "")
                if not got:
                    return "refused"
                value = sculan.setting_for(value, got[1])
            await self._menu("SS%d%s" % (which, what), value + "0000")
        except RigError:
            return "refused"
        except (OSError, ConnectionError):
            return "offline"
        return ""

    async def key(self, on):
        """Switch the transmitter. Raises an exception if the radio does not follow."""
        ask = self._link.ask
        if on:
            self.restore, self.keyed, self.unkeyed = [], True, 0
            self._mark.write_text("[]")
            if not self.sim and all(v and v["mode"] in ("USB", "LSB") for v in self.sending()):
                for item in SSB_AUDIO.get(self.config["rig"]["model"], ()):
                    now = await self._get("send_cmd %s;" % item, "Reply")
                    if now == item + "0;":
                        self.restore.append(now)
                        self._mark.write_text(json.dumps(self.restore))
                        asyncio.get_running_loop().run_in_executor(None, settle, self._mark)
                        await self._menu(item, "1")
            await ask("set_ptt 1")
            self.unkeyed = 0
            self._put("ptt", True)
            return
        for attempt in range(4):
            try:
                await ask("set_ptt 0", timeout=3)
                if "get_ptt" in self._missing or (await ask("get_ptt", timeout=3)).get("PTT") in ("0", "2"):  # 2: the microphone at the radio
                    break
            except RigError:
                pass
            if attempt == 3:
                raise RuntimeError("the radio stays on transmit")
            await asyncio.sleep(0.1)
        self.keyed = False
        self._put("ptt", False)
        try:
            for command in self.restore:
                await self._menu(command[:-2], command[-2])
        except RigError as err:  # it receives, that is what counts; the next connection tries again
            log.warning("cannot set the audio source back: %s", err)
            return
        self.restore = []
        self._mark.unlink(missing_ok=True)

    async def _recover(self):
        """EasyRIG or the connection broke down while transmitting: the first thing is to stop that."""
        if self._mark.exists():
            log.warning("the last transmission was not ended properly, switching to receive")
            try:
                self.restore = [c for c in json.loads(self._mark.read_text()) if c[:-2] in sum(SSB_AUDIO.values(), ())]
            except ValueError:
                self.restore = []
            await self.key(False)

    def _pause(self):
        return 0.3 if self._mark.exists() else 2 if time.monotonic() < self._hope else 5  # possibly still transmitting: hurry

    async def _hang_up(self):
        if self.keyed and self._link:
            try:
                await asyncio.wait_for(self.key(False), 5)
            except (Exception, asyncio.CancelledError) as err:
                log.error("cannot switch to receive: %s", err)
        self.keyed = False
        await super()._hang_up()
        if self.scope:
            self.scope.close()
            self.scope = None

    async def _poll(self):
        slow = [("level", n) for n in self.caps["levels"]] + [("func", n) for n in self.caps["funcs"]] + [("front", n) for n in self.caps["front"]]
        turn = 0
        await self._recover()
        freq = await self._link.ask("get_freq")  # an error here means: no contact with the radio
        self._put("freq", int(float(freq["Frequency"])))
        await self._read_mode()
        await self._read_watts()
        self.name_antennas()
        await self._read_antenna()
        for kind, name in slow:
            await self._read_slow(kind, name)
        self._put("caps", self.caps)
        self._put("status", "online")
        self._seen = tuple(self.config["rig"][k] for k in ("model", "port", "baud"))
        if self._called:
            self._called, self._hope = False, 0.0
            self._prove()
        self._put("power", self._power())
        failures = 0
        while True:
            begun = time.monotonic()
            value = await self._get("get_freq", "Frequency")
            failures = 0 if value else failures + 1
            if failures >= 5:
                raise RuntimeError("no answer from the radio")
            # While transmitting in split some radios answer with the other frequency. The one that counts has been checked before.
            if value and not (self.keyed and self.state["split"]):
                self._put("freq", int(float(value)))
                self._put("band", band_of(self.state["freq"]))
            if not self.keyed:
                await self._read_mode()
                await self._read_watts()
            was = self.keyed
            ptt = await self._get("get_ptt", "PTT")
            if self.keyed and was:
                # Only what the protections need, as often as possible.
                self.unkeyed = self.unkeyed + 1 if ptt == "0" else 0
                await self._read_meters()
                turn += 1
                if self.state["split"] and turn % 10 == 0 and (self.sim or self.config["rig"]["maker"] == "Yaesu"):
                    await self._read_vfo()  # these tell both frequencies reliably while transmitting
                await asyncio.sleep(0.02)
                continue
            if self.keyed != was:
                continue  # switched in this moment, the answer may be old
            self._put("ptt", ptt not in (None, "0"))
            if self.state["ptt"]:
                await self._read_meters()
            elif self.caps["smeter"]:
                value = await self._get("get_level STRENGTH")
                self._put("s", None if value is None else int(float(value)))
                self._put("meters", {})
            brisk = self.locked() and not self.state["ptt"]  # a modem listens only for moments, so the signal is what counts
            if slow and not (brisk and turn % 4):
                await self._read_slow(*slow[turn // 4 % len(slow) if brisk else turn % len(slow)])
            if turn % 8 == 0 and self.caps["vfos"]:
                await self._read_vfo()
                await self._read_receivers()
            if turn % 4 == 2:
                await self._read_antenna()
            if turn % 40 == 1:
                await self._read_rear()
                if self._jack.exists() and not self._modem and not self.state["ptt"]:
                    await self.modem_sound(False)  # did not work before, or EasyRIG broke down meanwhile
            self._remember()
            turn += 1
            await asyncio.sleep(max(0.03, (0.06 if self.locked() else 0.2) - (time.monotonic() - begun)))

    async def _read_mode(self):
        if "get_mode" in self._missing:
            return
        try:
            got = await self._link.ask("get_mode")
        except RigError:
            return
        self._put("mode", got.get("Mode", ""))
        self._put("width", int(float(got.get("Passband") or 0)))

    # -- the antenna connectors -----------------------------------------------

    def _model(self):
        return self.config["rig"]["model"] or FTDX10

    def name_antennas(self):
        """What the page shows, also after a change of the settings."""
        if self.caps:
            own = self.config["connectors"].get(str(self._model()), {})
            self._put("ants", [{"n": n, "label": label, "name": own.get(str(n), {}).get("name", ""), "bands": own.get(str(n), {}).get("bands")} for n, label in self.caps["ants"]])

    def guarded(self):
        """Is there a connector on which not every band may be used for transmitting?"""
        return any(a["bands"] is not None for a in self.state["ants"])

    def connector_allowed(self, band):
        """May be transmitted on this band with the antenna in use? If the radio does not tell which one that is: no."""
        if not self.guarded():
            return True
        now = next((a for a in self.state["ants"] if a["n"] == self.state["ant_tx"]), None)
        return bool(now) and (now["bands"] is None or band in now["bands"])

    async def _read_antenna(self):
        if not self.caps["ants"]:
            return
        s, option = self.state, None
        if self.config["rig"]["model"] in FTDX101 and not self.sim:  # each receiver has its own, and Hamlib only tells that of the one in use
            both = {}
            for letter, digit in (("A", "0"), ("B", "1")):
                if letter in (s["vfo"], s["tx"]):
                    got = re.fullmatch(r"AN%s([1-3])\d?;" % digit, await self._get("send_cmd AN%s;" % digit, "Reply") or "")
                    both[letter] = int(got[1]) if got else None
            now, sends = both.get(s["vfo"]), both.get(s["tx"])
        elif self.sim:
            link = self._link
            now, sends, option = [link.ant[link.a if letter == "A" else link.b] for letter in (s["vfo"], s["tx"])] + [link.ant_rx]
        elif "get_ant 0" in self._missing:
            return
        else:
            try:
                answer = await self._link.ask("get_ant 0")
            except RigError as err:
                if err.code in (-1, -4, -11):
                    self._missing.add("get_ant 0")
                answer = {}
            got = re.fullmatch(r"ANT([1-5])", answer.get("AntCurr", ""))
            now = sends = int(got[1]) if got else None
            option = answer.get("Option")
        self._put("ant", now)
        self._put("ant_tx", sends)
        self._put("ant_rx", str(option) == "1" if self.caps["ant_rx"] and option is not None else None)

    async def _set_antenna(self, number, receive):
        """receive: the additional connector only for receiving, which some Icoms switch on and off."""
        if self.config["rig"]["model"] in FTDX101 and not self.sim:
            item = "AN" + ("1" if self.state["vfo"] == "B" else "0")
            for attempt in range(2):  # as in _menu(), but the radio answers with one more digit than it was told
                got = (await self._link.ask("send_raw ; %s%d;%s;" % (item, number, item))).get("Send raw answer", "")
                if re.match(r"%s%d\d?;" % (item, number), got):
                    break
                if attempt:
                    raise RigError(-9)
        else:
            await self._link.ask("set_ant %d %d" % (number, bool(receive)))
        await self._read_antenna()

    async def _read_rear(self):
        """How the radio takes the sound for DATA: its RPORT GAIN, and whether it listens to the USB cable at all."""
        model = self.config["rig"]["model"] if self.config["rig"]["model"] or not self.sim else FTDX10
        self._put("rear", await self._read_source(DATA_AUDIO.get(model), "rear"))
        voice = await self._read_source(SSB_REAR.get(model), "rear_ssb")
        self._put("rear_ssb", voice and voice["gain"])  # the source changes by itself while EasyRIG transmits

    async def modem_sound(self, on, force=False):
        """REAR SELECT of an FTDX10 or FTDX101 for DATA: on, the jack RTTY/DATA with a PACTOR modem, else USB as for everything else.

        Returns an error word or ''. If setting it back does not work now, _poll() tries again, also after a crash.
        """
        if not on and not self._modem and not self._jack.exists() and not force:
            return ""  # was not switched by us
        self._modem = on
        if self.state["status"] != "online" or not self._link:
            return "offline"
        try:
            await self._read_rear()
            if self.state["rear"] is None:  # another radio, or nothing that looks like these menu items
                self._jack.unlink(missing_ok=True)
                return ""
            if on:
                self._jack.write_text("")
                await asyncio.get_running_loop().run_in_executor(None, settle, self._jack)
            if self.sim:
                self._link.usb = not on
            else:
                await self._menu(DATA_AUDIO[self.config["rig"]["model"]][1], "0" if on else "1")
            await self._read_rear()
            if not on:
                self._jack.unlink(missing_ok=True)
            return ""
        except (RigError, OSError, RuntimeError, AttributeError) as err:
            log.warning("cannot switch the audio source for DATA: %s", err)
            return "rear"

    async def hush(self, on):
        """The lowest power there is, also while it transmits: for a modem that keys the radio and does not listen any more."""
        limits = (self.caps or {}).get("levels", {}).get("RFPOWER")
        if not limits or self.state["status"] != "online" or not self._link or on == (self._loud is not None):
            return
        value, self._loud = (limits["min"], self.state["levels"].get("RFPOWER")) if on else (self._loud, None)
        if value is None:
            return
        log.warning("power %s", "to the minimum, the modem cannot be reached" if on else "as before")
        try:
            await self._do({"cmd": "level", "name": "RFPOWER", "value": value})
            if on and self._modem:
                await self.modem_sound(False)  # without its sound there is nothing to send
        except (RigError, OSError, RuntimeError) as err:
            log.error("cannot set the power: %s", err)

    async def usb_sound(self):
        """Before anything that sends its sound over USB. Only where a modem at the other jack is known to EasyRIG."""
        modem = self.config["modems"]["pactor"]
        if not self._modem and not (self.state["rear"] or {}).get("usb", True) and modem["enabled"] and modem.get("jack", True):
            await self.modem_sound(False, True)

    async def _read_source(self, items, name):
        found = None
        if items and self.sim:
            found = {"gain": getattr(self._link, name), "usb": self._link.usb or name == "rear_ssb"}
        elif items:
            source, jack, gain = [re.fullmatch(item + r"(\d+);", await self._get("send_cmd %s;" % item, "Reply") or "") for item in items]
            # Only if all three look as they should. Another firmware could have something else at these places.
            if source and jack and gain and source[1] in ("0", "1") and jack[1] in ("0", "1") and len(gain[1]) == 3 and int(gain[1]) <= 100:
                found = {"gain": int(gain[1]), "usb": source[1] == jack[1] == "1"}
        return found

    async def _read_watts(self):
        """What the full power setting means in watts: "watts" in this mode on this band, "watts_top" without the limits of AM.

        The newer Yaesus take the power in watts, there the step of the setting tells it; the table of Hamlib is wrong for
        the FTDX10. With all others it comes from that table.
        """
        about, limits = (self.state["band"], self.state["mode"]), self.caps["levels"].get("RFPOWER")
        if not limits or about == self._power_of or not self.state["freq"]:
            return
        self._power_of = about
        steps = round(1 / limits["step"]) if limits.get("step") else 0
        if self.config["rig"]["maker"] == "Yaesu" and steps in (100, 200):
            now = top = steps
        else:
            now, top = [round(int(float(await self._get("power2mW 1.0 %d %s" % (self.state["freq"], mode), "Power mW") or 0)) / 1000, 1) for mode in (self.state["mode"], "USB")]
        self._put("watts", now or top or None)
        self._put("watts_top", top or now or None)

    def _own_comp(self, name):
        """Hamlib 4.7.2 sends the FTDX10 "PR;" for the speech processor, the radio wants "PR0;"."""
        return name == "COMP" and not self.sim and self.config["rig"]["model"] == FTDX10

    def _own_func(self, name):
        """(command, off, on) for what is switched past Hamlib, else None."""
        if name == "MICEQ" and not self.sim:
            return MIC_EQ[self.config["rig"]["model"]]
        return ("PR0", "1", "2") if self._own_comp(name) else None

    def _width_for(self, mode):
        """What to ask for in a new mode: from another one to SSB the usual width, between USB and LSB the one in use, else that of the radio (-1)."""
        steps = self.caps["widths"].get(mode, [])
        if mode not in SSB or not steps:
            return -1
        return min(steps, key=lambda w: abs(w - (self.state["width"] if self.state["mode"] in SSB and self.state["width"] else SSB_WIDTH)))

    async def _read_front(self, name, now=False):
        if not now and time.monotonic() < self._refused.get(name, 0):
            return
        value = await self._get("get_level " + name)
        if value is None:  # perhaps only on this band; Hamlib takes long to find that out, so do not ask all the time
            self._refused[name] = time.monotonic() + 30
        value = None if value is None else int(float(value))
        if self.state["front"].get(name) != value:
            self._put("front", {**self.state["front"], name: value})

    async def _read_slow(self, kind, name):
        if kind == "front":
            return await self._read_front(name)
        own = kind == "func" and self._own_func(name)
        if own:
            if name == "MICEQ" and self.state["mode"] not in ("USB", "LSB", "AM", "AMN", "FM", "FMN"):
                return  # some radios answer with an error then
            answer = await self._get("send_cmd %s;" % own[0], "Reply")
            value = {own[0] + own[1] + ";": "0", own[0] + own[2] + ";": "1"}.get(answer)
        else:
            value = await self._get("get_%s %s" % (kind, name))
        if value is None:
            return
        value = bool(int(value)) if kind == "func" else (int(float(value)) if name in WHOLE else round(float(value), 3))
        box = self.state[kind + "s"]
        if box.get(name) != value:
            self._put(kind + "s", {**box, name: value})

    async def _read_vfo(self, chosen="", quick=False):
        """chosen: the one just selected, for radios that do not tell. quick: the other one only if it transmits."""
        vfo = LETTER.get(await self._get("get_vfo", "VFO"), chosen if "get_vfo" in self._missing else "")
        if vfo:
            self._put("vfo", vfo)
        if self.caps["split"] and "get_split_vfo" not in self._missing:
            try:
                got = await self._link.ask("get_split_vfo")
                self._put("split", got.get("Split") == "1")
                self._put("tx", LETTER.get(got.get("TX VFO"), "B") if self.state["split"] else self.state["vfo"])
            except RigError as err:
                if err.code in (-1, -4, -11):
                    self._missing.add("get_split_vfo")
        if not self.state["split"]:
            self._put("tx", self.state["vfo"])
        if self.caps["both"] and (self.state["split"] or not quick):
            other = self.name("B" if self.state["vfo"] == "A" else "A")
            if "vfo_info" not in self._missing:
                try:
                    got = await self._link.ask("get_vfo_info " + other)
                    self._put("other", {"freq": int(float(got["Freq"])), "mode": got.get("Mode", ""), "width": int(float(got.get("Width") or 0))})
                except (RigError, KeyError, ValueError):
                    self._missing.add("vfo_info")
                    self._put("other", None)

    async def _read_meters(self):
        found = {}
        for name in sorted(self.caps["meters"], key=lambda n: n != "SWR"):
            if name == "RFPOWER_METER" and "RFPOWER_METER_WATTS" in found:
                continue
            value = await self._get("get_level " + name)
            if value is not None:
                found[name] = round(float(value), 2)
        self.state["meters"] = found  # also when nothing has changed: tx.py counts the readings
        self.readings += 1
        self._note()

    def _remember(self):
        """Keep the last frequency of each band for the band buttons."""
        band = self.state["band"]
        # A command may have changed the frequency since the band was read: it must not become the memory of the band before.
        if band and band == band_of(self.state["freq"]) and not self.state["ptt"]:
            now = {"freq": self.state["freq"], "mode": self.state["mode"]}
            if self.config["band_memory"].get(band) != now:
                self.config["band_memory"][band] = now
                self._dirty, self._moved = True, time.monotonic()
        if self._dirty and not self.state["ptt"] and time.monotonic() - self._moved > 5:
            self.save_memory()

    def save_memory(self):
        if self._dirty:
            self._dirty = False
            self.config.save()

    # -- commands ---------------------------------------------------------

    async def command(self, msg):
        """Carry out one command from the page. Returns an error word or ''."""
        if msg["cmd"] == "power":
            return await self._switch(msg.get("value") is True)
        if self.state["status"] != "online" or not self._link:
            return "offline"
        power_of_modem = self.locked() and msg["cmd"] == "level" and msg.get("name") == "RFPOWER"
        if power_of_modem and self._loud is not None:
            return "tx_lent"  # the modem cannot be reached and may still be sending: it has to stay quiet
        if self.state["ptt"] and not power_of_modem and not (self.keyed and msg["cmd"] == "level" and msg.get("name") in ("MICGAIN", "COMP", "RFPOWER")) and not (self.keyed and msg["cmd"] == "rear") and not (self.keyed and msg["cmd"] == "func" and msg.get("name") == "MICEQ"):
            return "transmitting"
        if self.locked() and msg["cmd"] not in ("level", "func", "notch", "front"):
            return "tx_lent"
        if msg["cmd"] == "level" and msg.get("name") == "RFPOWER":
            self._loud = None  # somebody has chosen it
        try:
            return await self._do(msg) or ""
        except RigError as err:
            log.info("command %s refused: %s", msg, err)
            return "refused"
        except (ValueError, TypeError, KeyError):
            return "invalid"
        except (OSError, ConnectionError):
            return "offline"

    async def _do(self, msg):
        ask, caps, kind = self._link.ask, self.caps, msg["cmd"]
        if kind == "freq":
            freq = int(msg["value"])
            if not 10_000 <= freq <= 100_000_000_000:
                return "invalid"
            vfo = msg.get("vfo", self.state["vfo"])
            if caps["vfos"] and vfo != self.state["vfo"]:  # the one not in use: set it without switching
                if vfo not in ("A", "B") or not self.state["other"]:
                    return "invalid"
                await self._link.ask_vfo("set_freq %s %d" % (self.name(vfo), freq))
                self._put("other", {**self.state["other"], "freq": freq})
            else:
                if self.state["split"] and band_of(freq) != band_of(self.state["freq"]):
                    await self._set_split(False)  # otherwise it would still transmit on the old band
                await ask("set_freq %d" % freq)
                self._put("freq", freq)
                self._put("band", band_of(freq))
        elif kind == "band":
            if msg["value"] not in caps["bands"]:
                return "invalid"
            _, _, _, freq, voice = BY_NAME[msg["value"]]
            if self.state["split"] and msg["value"] != self.state["band"]:
                await self._set_split(False)
            memory = self.config["band_memory"].get(msg["value"]) or {}
            if band_of(memory.get("freq") or 0) != msg["value"]:
                memory = {}  # up to 0.60.2 a frequency of another band could get in here
            mode = memory.get("mode") or (voice if self.state["mode"] in ("USB", "LSB") else "")
            await ask("set_freq %d" % (memory.get("freq") or freq))
            if mode in caps["modes"] and (mode != self.state["mode"] or msg["value"] != self.state["band"]):  # some radios bring a mode of their own with the band
                await ask("set_mode %s %d" % (mode, self._width_for(mode)))
                await ask("set_freq %d" % (memory.get("freq") or freq))  # see below
            self._put("freq", memory.get("freq") or freq)
            self._put("band", msg["value"])
        elif kind == "mode":
            if msg["value"] not in caps["modes"]:
                return "invalid"
            freq = self.state["freq"]
            await ask("set_mode %s %d" % (msg["value"], -1 if msg["value"] == self.state["mode"] else self._width_for(msg["value"])))
            if msg.get("stay") is True and freq:  # some radios move with the mode, an FTDX101D for example by 700 Hz between USB and DATA
                await ask("set_freq %d" % freq)
            await self._read_mode()
        elif kind == "width":
            mode, width = self.state["mode"], int(msg["value"])
            if width not in caps["widths"].get(mode, []):
                return "invalid"
            await ask("set_mode %s %d" % (mode, width))
            self._put("width", width)
        elif kind == "level":
            name, limits = msg["name"], caps["levels"][msg["name"]]
            value = min(limits["max"], max(limits["min"], float(msg["value"])))
            if name == "RFPOWER":
                value = min(value, max(limits["min"], limits["max"] * self.max_power()))
            await ask("set_level %s %s" % (name, int(round(value)) if name in WHOLE else "%.3f" % value))
            self._put("levels", {**self.state["levels"], name: int(round(value)) if name in WHOLE else round(value, 3)})
        elif kind == "front":
            name, value = msg["name"], int(msg["value"])
            if value not in [v for v, _ in caps["front"][name]]:
                return "invalid"
            try:
                await ask("set_level %s %d" % (name, value))
            finally:
                # Some Icoms switch the other one off, and a radio may not take every position on every band.
                for each in caps["front"]:
                    await self._read_front(each, True)
        elif kind == "ant":
            if int(msg["value"]) not in [n for n, _ in caps["ants"]] or self.state["ant"] is None:
                return "invalid"
            await self._read_antenna()  # the option must stay as it is at the radio
            await self._set_antenna(int(msg["value"]), self.state["ant_rx"])
        elif kind == "antrx":
            if not caps["ant_rx"] or self.state["ant"] is None:
                return "invalid"
            await self._read_antenna()
            await self._set_antenna(self.state["ant"], msg["value"] is True)
        elif kind == "rear":
            name, items = ("rear_ssb", SSB_REAR) if msg.get("for") == "ssb" else ("rear", DATA_AUDIO)
            if self.state[name] is None:
                return "invalid"
            value = max(0, min(100, int(msg["value"])))
            if self.sim:
                setattr(self._link, name, value)
            else:
                await self._menu(items[self.config["rig"]["model"]][2], "%03d" % value)  # reads it back as well
            self._put(name, value if name == "rear_ssb" else {**self.state["rear"], "gain": value})
        elif kind == "func":
            if msg["name"] not in caps["funcs"]:
                return "invalid"
            own = self._own_func(msg["name"])
            if own:
                await self._menu(own[0], own[2 if msg["value"] else 1])  # reads it back as well
                self._put("funcs", {**self.state["funcs"], msg["name"]: bool(msg["value"])})
            else:
                await ask("set_func %s %d" % (msg["name"], bool(msg["value"])))
                self._put("funcs", {**self.state["funcs"], msg["name"]: bool(msg["value"])})
        elif kind == "notch":
            # One switch for both: the radio looks for the tone, or the frequency is set by hand, or neither.
            auto = next((f for f in AUTO_NOTCH if f in caps["funcs"]), None)
            want = {"auto": auto, "manual": "MN" if "MN" in caps["funcs"] else None, "off": ""}[msg["value"]]
            if want is None:
                return "invalid"
            both = [f for f in (auto, "MN") if f in caps["funcs"]]
            for name in sorted(both, key=lambda f: f == want):  # first off, then on
                if self.state["funcs"].get(name) != (name == want):
                    await ask("set_func %s %d" % (name, name == want))
            self._put("funcs", {**self.state["funcs"], **{f: f == want for f in both}})
        elif kind == "vfo":
            if not caps["vfos"] or msg["value"] not in ("A", "B") or self.state["split"]:
                return "invalid"  # in split A receives and B transmits
            if caps["receivers"] and self.state["rx"] != "AB":
                try:
                    await self._set_receivers(msg["value"])  # otherwise the other one would be in use, but silent
                except RigError as err:
                    log.info("receivers: %s", err)
            await ask("set_vfo " + self.name(msg["value"]))
            await self._read_vfo(msg["value"])
        elif kind == "rx":
            if not caps["receivers"] or msg["value"] not in RECEIVERS or self.state["split"]:
                return "invalid"
            await self._set_receivers(msg["value"])
        elif kind == "split":
            if not caps["split"]:
                return "invalid"
            await self._set_split(bool(msg["value"]))
            if self.state["split"] != bool(msg["value"]):
                return "refused"
        elif kind == "copy":
            if not caps["copy"]:
                return "invalid"
            await ask("vfo_op CPY")
            await self._read_vfo()
        else:
            return "invalid"


def check_settings(raw, models):
    """Validate the radio settings that come from the page."""
    model = int(raw.get("model") or 0)
    known = next((m for m in models if m["id"] == model), None)
    if not known:
        raise ValueError("model")
    port = valid_port(raw.get("port"))
    baud = int(raw.get("baud") or 0)
    if not 0 <= baud <= 4_000_000:
        raise ValueError("baud")
    address = str(raw.get("civ") or "").strip().lower().replace("0x", "").rstrip("h")
    if address and not re.fullmatch(r"[0-9a-f]{1,2}", address):
        raise ValueError("civ")
    return {"model": model, "maker": known["maker"], "name": known["name"], "port": port, "baud": baud,
            "civ": "0x" + address.zfill(2) if address else ""}
