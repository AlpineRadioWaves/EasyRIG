"""Keeps the transceiver connected, reads its state and carries out commands.

Version 0.1 is receive only: there is deliberately no command here that keys the
transmitter (no PTT, no tune, no Morse, no voice memory).
"""

import asyncio
import json
import logging
import os
import random
import re
import socket
import time
from pathlib import Path

from . import hamlib
from .bands import BY_NAME, band_of
from .hamlib import RigError
from .tasks import end

log = logging.getLogger("easyrig.rig")

LEVELS = ("MICGAIN", "COMP", "RF", "RFPOWER", "IF", "NOTCHF")
WHOLE = ("IF", "NOTCHF")
FUNCS = ("COMP", "MN")
FTDX10 = 1042
METERS = ("RFPOWER_METER_WATTS", "RFPOWER_METER", "ALC", "COMP_METER", "SWR")
VOICE_STEPS = [300, 400, 600, 850, 1100, 1200, 1500, 1650, 1800, 1950, 2100, 2200, 2300, 2400, 2500, 2600,
               2700, 2800, 2900, 3000, 3200, 3500, 4000]
NARROW_STEPS = [50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 600, 800, 1200, 1400, 1700, 2000, 2400,
                3000, 3200, 3500, 4000]


def web_caps(caps):
    """Only what the page shows: a control the radio does not have must not appear."""
    widths = {}
    for mode in caps["modes"]:
        steps = set(caps["widths"].get(mode, []))
        if mode in caps["free"]:
            steps |= set(VOICE_STEPS if mode in ("USB", "LSB") else NARROW_STEPS)
        if len(steps) > 1:
            widths[mode] = sorted(steps)
    return {
        "modes": caps["modes"], "bands": caps["bands"], "widths": widths,
        "levels": {k: v for k, v in caps["set"].items() if k in LEVELS and v["max"] > v["min"]},
        "funcs": [f for f in FUNCS if f in caps["funcs"]],
        "smeter": "STRENGTH" in caps["get"],
        "meters": [m for m in METERS if m in caps["get"]],
        "vfos": len(caps["vfos"]) == 2, "copy": caps["copy"] and len(caps["vfos"]) == 2, "both": caps["both"],
    }


class NoRadio(Exception):
    """The reason is a word that the page translates: hamlib, cable, rights or silent."""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SimLink:
    """Stands in for rigctld and behaves like an FTDX10 on receive."""

    def __init__(self):
        self.vfo = "VFOA"
        self.data = {"VFOA": [14205000, "USB", 2400], "VFOB": [14225000, "USB", 2400]}
        self.level = {"MICGAIN": 0.45, "COMP": 0.35, "RF": 1.0, "RFPOWER": 0.8, "IF": 0, "NOTCHF": 1000}
        self.func = {"COMP": 1, "MN": 0}
        self.s = -15.0

    def close(self):
        pass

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
            narrow = {"CW": 500, "CWR": 500, "RTTY": 500, "PKTUSB": 3000, "PKTLSB": 3000, "AM": 9000, "FM": 16000}
            now[2] = int(arg[1]) if int(arg[1]) > 0 else narrow.get(arg[0], 2400)
        elif name == "get_vfo":
            return {"VFO": self.vfo}
        elif name == "set_vfo":
            self.vfo = arg[0]
        elif name == "get_vfo_info":
            f, m, w = self.data[arg[0]]
            return {"Freq": str(f), "Mode": m, "Width": str(w)}
        elif name == "vfo_op" and arg[0] == "CPY":
            self.data["VFOB" if self.vfo == "VFOA" else "VFOA"] = list(now)
        elif name == "get_ptt":
            return {"PTT": "0"}
        elif name == "get_level" and arg[0] == "STRENGTH":
            self.s = max(-48, min(18, self.s + random.uniform(-6, 6) - (self.s + 14) * 0.15))
            return {"": str(round(self.s))}
        elif name == "get_level" and arg[0] in self.level:
            return {"": str(self.level[arg[0]])}
        elif name == "set_level":
            self.level[arg[0]] = float(arg[1])
        elif name == "get_func" and arg[0] in self.func:
            return {"": str(self.func[arg[0]])}
        elif name == "set_func":
            self.func[arg[0]] = int(arg[1])
        else:
            raise RigError(-11)
        return {}


class Rig:
    def __init__(self, config, sim=False):
        self.config, self.sim = config, sim
        self.caps, self.state, self.changed = None, {}, asyncio.Event()
        self._link = self._proc = self._task = None
        self._missing, self._dirty = set(), False
        self._reset("offline")

    # -- life cycle -------------------------------------------------------

    def _reset(self, status, error=""):
        conf = self.config["rig"]
        name = "Yaesu FTDX10" if self.sim else (conf["maker"] + " " + conf["name"]).strip()
        self.state = {"status": status, "error": error, "sim": self.sim, "name": name, "caps": None,
                      "freq": 0, "band": "", "mode": "", "width": 0, "vfo": "A", "other": None, "ptt": False,
                      "s": None, "meters": {}, "levels": {}, "funcs": {}}
        self._note()

    def _note(self):
        self.changed.set()

    def _put(self, key, value):
        if self.state.get(key) != value:
            self.state[key] = value
            self._note()

    def start(self):
        self._task = asyncio.ensure_future(self._run())

    async def stop(self):
        task, self._task = self._task, None
        await end(task)
        await self._hang_up()
        if self._dirty:
            self.config.save()
            self._dirty = False

    async def restart(self):
        await self.stop()
        self._reset("connecting")
        self.start()

    async def _hang_up(self):
        if self._link:
            self._link.close()
            self._link = None
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()

    async def _run(self):
        while True:
            try:
                if not self.sim and not self.config["rig"]["model"]:
                    self._reset("unset")
                    return
                await self._connect()
                await self._poll()
            except asyncio.CancelledError:
                raise
            except Exception as err:  # whatever happens to the radio, the server keeps running
                log.warning("radio: %s", err)
                await self._hang_up()
                self._reset("offline", str(err) if isinstance(err, NoRadio) else "silent")
            await asyncio.sleep(5)

    async def _connect(self):
        if self.sim:
            raw = json.loads((Path(__file__).parent / "sim_ftdx10.json").read_text())
            self._link = SimLink()
        else:
            conf = self.config["rig"]
            raw = await hamlib.model_caps(conf["model"])
            if not raw["modes"]:
                raise NoRadio("hamlib")
            if conf["port"].startswith("/dev/"):
                if not os.path.exists(conf["port"]):
                    raise NoRadio("cable")
                if not os.access(conf["port"], os.R_OK | os.W_OK):
                    raise NoRadio("rights")
            port = free_port()
            args = [hamlib.tool("rigctld"), "-m", str(conf["model"]), "-T", "127.0.0.1", "-t", str(port)]
            if conf["port"]:
                args += ["-r", conf["port"]]
            if conf["baud"]:
                args += ["-s", str(conf["baud"])]
            if conf["civ"]:
                args += ["-c", conf["civ"]]
            self._proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            self._link = await self._wait_for(port)
            asyncio.ensure_future(self._drain(self._proc))
        self.caps, self._missing = web_caps(raw), set()

    async def _wait_for(self, port):
        until = time.monotonic() + 20
        while time.monotonic() < until:
            if self._proc.returncode is not None:
                text = (await self._proc.stderr.read()).decode(errors="replace").strip()
                lines = [ln for ln in text.splitlines() if "error" in ln.lower()] or text.splitlines()
                raise RuntimeError(lines[-1].strip() if lines else "rigctld stopped")
            try:
                return await hamlib.Rigctld.connect("127.0.0.1", port)
            except (OSError, asyncio.TimeoutError):
                await asyncio.sleep(0.2)
        raise RuntimeError("rigctld does not start")

    @staticmethod
    async def _drain(proc):
        while await proc.stderr.read(4096):
            pass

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

    async def _poll(self):
        slow = [("level", n) for n in self.caps["levels"]] + [("func", n) for n in self.caps["funcs"]]
        turn = 0
        freq = await self._link.ask("get_freq")  # an error here means: no contact with the radio
        self._put("freq", int(float(freq["Frequency"])))
        await self._read_mode()
        for kind, name in slow:
            await self._read_slow(kind, name)
        self._put("caps", self.caps)
        self._put("status", "online")
        failures = 0
        while True:
            begun = time.monotonic()
            value = await self._get("get_freq", "Frequency")
            failures = 0 if value else failures + 1
            if failures >= 5:
                raise RuntimeError("no answer from the radio")
            if value:
                self._put("freq", int(float(value)))
                self._put("band", band_of(self.state["freq"]))
            await self._read_mode()
            ptt = await self._get("get_ptt", "PTT")
            self._put("ptt", ptt not in (None, "0"))
            if self.state["ptt"]:
                await self._read_meters()
            elif self.caps["smeter"]:
                value = await self._get("get_level STRENGTH")
                self._put("s", None if value is None else int(float(value)))
                self._put("meters", {})
            if slow:
                await self._read_slow(*slow[turn % len(slow)])
            if turn % 8 == 0 and self.caps["vfos"]:
                await self._read_vfo()
            self._remember()
            turn += 1
            await asyncio.sleep(max(0.05, 0.2 - (time.monotonic() - begun)))

    async def _read_mode(self):
        if "get_mode" in self._missing:
            return
        try:
            got = await self._link.ask("get_mode")
        except RigError:
            return
        self._put("mode", got.get("Mode", ""))
        self._put("width", int(float(got.get("Passband") or 0)))

    def _own_comp(self, name):
        """Hamlib 4.7.2 sends the FTDX10 "PR;" for the speech processor, the radio wants "PR0;"."""
        return name == "COMP" and not self.sim and self.config["rig"]["model"] == FTDX10

    async def _read_slow(self, kind, name):
        if kind == "func" and self._own_comp(name):
            answer = await self._get("send_cmd PR0;", "Reply")
            value = {"PR01;": "0", "PR02;": "1"}.get(answer)  # 1 = off, 2 = on
        else:
            value = await self._get("get_%s %s" % (kind, name))
        if value is None:
            return
        value = bool(int(value)) if kind == "func" else (int(float(value)) if name in WHOLE else round(float(value), 3))
        box = self.state[kind + "s"]
        if box.get(name) != value:
            self._put(kind + "s", {**box, name: value})

    async def _read_vfo(self):
        vfo = await self._get("get_vfo", "VFO")
        if vfo in ("VFOA", "VFOB"):
            self._put("vfo", vfo[-1])
        if self.caps["both"]:
            other = "VFOB" if self.state["vfo"] == "A" else "VFOA"
            if "vfo_info" not in self._missing:
                try:
                    got = await self._link.ask("get_vfo_info " + other)
                    self._put("other", {"freq": int(float(got["Freq"])), "mode": got.get("Mode", "")})
                except (RigError, KeyError, ValueError):
                    self._missing.add("vfo_info")
                    self._put("other", None)

    async def _read_meters(self):
        found = {}
        for name in self.caps["meters"]:
            if name == "RFPOWER_METER" and "RFPOWER_METER_WATTS" in found:
                continue
            value = await self._get("get_level " + name)
            if value is not None:
                found[name] = round(float(value), 2)
        self._put("meters", found)

    def _remember(self):
        """Keep the last frequency of each band for the band buttons."""
        band = self.state["band"]
        if band and not self.state["ptt"]:
            now = {"freq": self.state["freq"], "mode": self.state["mode"]}
            if self.config["band_memory"].get(band) != now:
                self.config["band_memory"][band] = now
                self._dirty = True

    def save_memory(self):
        if self._dirty:
            self._dirty = False
            self.config.save()

    # -- commands ---------------------------------------------------------

    async def command(self, msg):
        """Carry out one command from the page. Returns an error word or ''."""
        if self.state["status"] != "online" or not self._link:
            return "offline"
        if self.state["ptt"]:
            return "transmitting"  # somebody works at the radio itself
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
            await ask("set_freq %d" % freq)
            self._put("freq", freq)
        elif kind == "band":
            if msg["value"] not in caps["bands"]:
                return "invalid"
            _, _, _, freq, voice = BY_NAME[msg["value"]]
            memory = self.config["band_memory"].get(msg["value"]) or {}
            mode = memory.get("mode") or (voice if self.state["mode"] in ("USB", "LSB") else "")
            await ask("set_freq %d" % (memory.get("freq") or freq))
            if mode in caps["modes"] and mode != self.state["mode"]:
                await ask("set_mode %s -1" % mode)
            self._put("freq", memory.get("freq") or freq)
            self._put("band", msg["value"])
        elif kind == "mode":
            if msg["value"] not in caps["modes"]:
                return "invalid"
            await ask("set_mode %s -1" % msg["value"])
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
            await ask("set_level %s %s" % (name, int(round(value)) if name in WHOLE else "%.3f" % value))
            self._put("levels", {**self.state["levels"], name: int(round(value)) if name in WHOLE else round(value, 3)})
        elif kind == "func":
            if msg["name"] not in caps["funcs"]:
                return "invalid"
            if self._own_comp(msg["name"]):
                await ask("send_cmd PR0%d;" % (2 if msg["value"] else 1))
                await self._read_slow("func", "COMP")
                if self.state["funcs"].get("COMP") != bool(msg["value"]):
                    return "refused"
            else:
                await ask("set_func %s %d" % (msg["name"], bool(msg["value"])))
                self._put("funcs", {**self.state["funcs"], msg["name"]: bool(msg["value"])})
        elif kind == "vfo":
            if not caps["vfos"] or msg["value"] not in ("A", "B"):
                return "invalid"
            await ask("set_vfo VFO" + msg["value"])
            await self._read_vfo()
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
    port = str(raw.get("port") or "")
    if port and not re.fullmatch(r"/dev/[A-Za-z0-9_./:+-]{1,200}|[A-Za-z0-9.-]{1,100}:\d{1,5}", port) or ".." in port:
        raise ValueError("port")
    baud = int(raw.get("baud") or 0)
    if not 0 <= baud <= 4_000_000:
        raise ValueError("baud")
    civ = str(raw.get("civ") or "").strip().lower().replace("0x", "").rstrip("h")
    if civ and not re.fullmatch(r"[0-9a-f]{1,2}", civ):
        raise ValueError("civ")
    return {"model": model, "maker": known["maker"], "name": known["name"], "port": port, "baud": baud,
            "civ": "0x" + civ.zfill(2) if civ else ""}
