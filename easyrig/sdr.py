"""The spectrum around the transceiver's frequency: from an external SDR or from the radio itself.

Without either the page can draw the spots of the DX cluster, then there is nothing to do here.
"""

import asyncio
import json
import logging
import math
import random
import re
import struct
import sys
import time
from pathlib import Path

from . import sculan
from .civ import stretch
from .sdr_worker import COLUMNS, FLOOR, PER_SECOND, STEP
from .tasks import end, gone, over

log = logging.getLogger("easyrig.sdr")
SPANS = [10_000, 20_000, 50_000, 100_000, 200_000, 500_000, 1_000_000, 2_000_000]
USABLE = 0.43  # of the sample rate, to each side; the edges are damped by filters
SOURCES = ("audio", "sdr", "lan", "usb", "rig", "dx")
RADIO = ("lan", "usb")  # the picture of the radio as it is: span and mode are set at the radio
WAIT = 10  # seconds without a viewer until the receiver is switched off
SIMULATED = [{"id": "driver=sdrplay,serial=SIM1", "name": "SDRplay RSP1A (Simulation)"}, {"id": "driver=rtlsdr,serial=SIM2", "name": "RTL-SDR Blog V4 (Simulation)"},
             {"id": "driver=airspyhf,serial=SIM3", "name": "Airspy HF+ Discovery (Simulation)"}]


async def list_devices(sim):
    if sim:
        return {"devices": SIMULATED}
    proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.sdr_worker", "--list", cwd=str(Path(__file__).parent.parent),
                                                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 25)
        return json.loads(out)
    except (asyncio.TimeoutError, ValueError):
        return {"error": "sdr_open", "devices": []}
    finally:
        if proc.returncode is None:
            await gone(proc)


def check_settings(raw, old):
    device = str(raw.get("device") or "").strip()
    source = str(raw.get("source") or ("sdr" if raw.get("enabled") else "audio"))  # older files only know the SDR
    if source not in SOURCES:
        raise ValueError("invalid")
    scope = bool(raw.get("scope", True))
    enabled = scope and source != "audio"  # is there a spectrum besides that of the sound?
    if device.startswith("rtl_tcp="):
        if not re.fullmatch(r"rtl_tcp=[A-Za-z0-9.-]{1,200}:\d{1,5}", device):
            raise ValueError("sdr_address")
    elif device and not re.fullmatch(r"[A-Za-z0-9_]+=[^,=\n]{1,100}(,[A-Za-z0-9_]+=[^,=\n]{1,100}){0,4}", device):
        raise ValueError("invalid")
    if enabled and source == "sdr" and not device:
        raise ValueError("sdr_choose")

    def number(key, low, high):
        value = float(str(raw.get(key) or 0).replace(",", "."))
        if not low <= value <= high:
            raise ValueError("invalid")
        return value

    return {**old, "enabled": enabled, "scope": scope, "source": source, "device": device, "name": " ".join(str(raw.get("name") or "").split())[:80],
            "tap": "if" if raw.get("tap") == "if" else "antenna", "offset": number("offset", -1e6, 1e7), "if_freq": number("if_freq", 0, 1e6),
            "flip": bool(raw.get("flip")), "gain": int(number("gain", -1, 100)) if raw.get("gain") is not None else -1,
            "antenna": str(raw.get("antenna") or "")[:40], "direct": bool(raw.get("direct", True))}


class View:
    """Which part of the band is shown and where the receiver has to be tuned for it."""

    def __init__(self):
        self.centre = self.tuned = None

    def window(self, freq, span, fixed):
        """In the middle of the picture, or standing still until the frequency gets close to the edge."""
        if self.centre is None or not fixed or abs(freq - self.centre) > span * 0.45:
            self.centre = freq
        return self.centre - span / 2

    def order(self, conf, freq, span, rate):
        start = self.window(freq, span, conf["fixed"])
        if conf["tap"] == "if":
            # Behind the mixer of the transceiver its own frequency always lies in the same place.
            middle, sign = conf["if_freq"] * 1000, -1 if conf["flip"] else 1
            ends = sorted((middle + sign * (start - freq), middle + sign * (start + span - freq)))
        else:
            ends = (start + conf["offset"] * 1000, start + span + conf["offset"] * 1000)
        low, high = ends
        narrow = span <= 0.35 * rate
        reach = USABLE * rate if narrow else max(USABLE * rate, span / 2 + 1)
        # Small steps need no new tuning; the middle of the receiver with its false carrier stays outside.
        fits = self.tuned is not None and low >= self.tuned - reach and high <= self.tuned + reach and not (narrow and low < self.tuned < high)
        if not fits:
            self.tuned = round((low + high) / 2 + (rate / 4 if narrow else 0))
        return {"tune": self.tuned, "low": low, "high": high, "flip": conf["tap"] == "if" and conf["flip"], "start": start, "span": span,
                "gain": conf["gain"], "antenna": conf["antenna"]}


class Sdr:
    def __init__(self, config, sim, rig, changed):
        self.config, self.sim, self.rig, self.changed = config, sim, rig, changed
        self._viewers, self._task, self._proc, self._idle = set(), None, None, None
        self.state, self._last = {}, 0.0
        self._reset("ready")

    def _reset(self, status, error=""):
        c = self.config["sdr"]
        self.state = {"enabled": c["enabled"], "scope": c["scope"], "source": c["source"], "status": status if c["enabled"] else "unset", "error": error,
                      "name": {"sdr": c["name"], "rig": self.rig.state.get("name", ""), "lan": "SCU-LAN10", "usb": "FT-710"}.get(c["source"], ""), "span": c["span"],
                      "fixed": c["fixed"], "spans": SPANS[:-1] if c["source"] == "rig" else sculan.SPANS if c["source"] in RADIO else SPANS, "antennas": self.state.get("antennas", []) if status == "connecting" else [], "level": None}
        self.changed.set()

    def _put(self, **values):
        if any(self.state.get(k) != v for k, v in values.items()):
            self.state.update(values)
            self.changed.set()

    # -- viewers ----------------------------------------------------------

    def with_own(self, answer):
        """A receiver in use is not found by the search. Ours is there all the same, so nothing is wrong with it."""
        c = self.config["sdr"]
        if not (c["enabled"] and c["source"] == "sdr" and c["device"] and not c["device"].startswith("rtl_tcp=") and self._proc and self._proc.returncode is None and not self.state["error"]):
            return answer
        found = answer.get("devices", [])
        if any(d["id"] == c["device"] for d in found):
            return answer
        kind = c["device"].split(",")[0]
        hint = answer.get("hint", "")
        return {**answer, "devices": [{"id": c["device"], "name": c["name"] or c["device"]}, *found], "hint": "" if kind == "driver=sdrplay" else hint}

    def listen(self):
        lines = asyncio.Queue(maxsize=4)
        self._viewers.add(lines)
        if self._idle:
            self._idle.cancel()
            self._idle = None
        if not self._task or self._task.done():
            self._task = asyncio.ensure_future(self._run())
        return lines

    def leave(self, lines):
        self._viewers.discard(lines)
        if not self._viewers and not self._idle:
            self._idle = asyncio.get_running_loop().call_later(WAIT, lambda: asyncio.ensure_future(self._rest()))

    async def _rest(self):
        self._idle = None
        if not self._viewers:
            await self.stop()
            self._reset("ready")

    async def stop(self):
        task, self._task = self._task, None
        await end(task)
        await self._kill()

    async def restart(self):
        await self.stop()
        self.state["antennas"] = []
        self._reset("connecting" if self._viewers else "ready")
        if self._viewers:
            self._task = asyncio.ensure_future(self._run())

    async def _kill(self):
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            proc.stdin.close()  # the worker gives the receiver back and ends
            try:
                await over(proc, 4)
            except asyncio.TimeoutError:
                await gone(proc)

    def _show(self, start, span, levels):
        line = struct.pack("<dd", start, span) + levels
        for lines in self._viewers:
            if lines.full():
                lines.get_nowait()
            lines.put_nowait(line)

    def _freq(self):
        return self.rig.state["freq"] or 14_200_000

    # -- the receiver -----------------------------------------------------

    async def _run(self):
        while self.config["sdr"]["enabled"]:
            self._reset("connecting")
            error = ""
            try:
                source = self.config["sdr"]["source"]
                if source == "dx":  # the page draws it
                    self._put(status="online")
                    return
                await (self._simulate() if self.sim else self._from_radio() if source == "rig" else self._from_unit() if source == "lan" else self._from_usb() if source == "usb" else self._receive())
            except asyncio.CancelledError:
                raise
            except Exception as err:  # whatever happens to the receiver, the server keeps running
                log.warning("sdr: %s", err)
                error = str(err) if re.fullmatch(r"sdr_\w+", str(err)) else "sdr_silent"
            await self._kill()
            self._reset("offline", error or "sdr_silent")
            await asyncio.sleep(5)

    async def _receive(self):
        conf = self.config["sdr"]
        self._proc = proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "easyrig.sdr_worker", cwd=str(Path(__file__).parent.parent),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        drain = asyncio.ensure_future(self._drain(proc.stderr))
        proc.stdin.write(json.dumps({"device": conf["device"], "direct": conf["direct"]}).encode() + b"\n")
        steer = None
        try:
            while True:
                size = struct.unpack(">I", await asyncio.wait_for(proc.stdout.readexactly(4), 30))[0]
                data = await proc.stdout.readexactly(size)
                if data[:1] == b"J":
                    said = json.loads(data[1:])
                    if said.get("error"):
                        raise RuntimeError(said["error"])
                    if "antennas" not in said:
                        self._put(level=said)
                        continue
                    self._put(antennas=said["antennas"], spans=[s for s in SPANS if s <= 2 * USABLE * said["rate"]] or SPANS[:1])
                    steer = asyncio.ensure_future(self._steer(proc, said["rate"]))
                else:
                    self._put(status="online", error="")
                    self._show(*struct.unpack("<dd", data[1:17]), data[17:])
        except (asyncio.IncompleteReadError, asyncio.TimeoutError):
            raise RuntimeError("sdr_crashed") from None
        finally:
            await end(steer, drain)

    async def _from_radio(self):
        """The radio sends its own scope as long as somebody looks."""
        ordered, asked, line = None, 0.0, None
        try:
            while True:
                caps, now = self.rig.state.get("caps"), time.monotonic()
                if self.rig.state["status"] == "online" and caps and not caps.get("scope"):
                    raise RuntimeError("sdr_norig")
                if self.rig.scope is not line:
                    line, ordered = self.rig.scope, None
                if line and self.rig.state["status"] == "online":
                    if line.show is None:
                        line.show = self._take
                        self._put(name=self.rig.state["name"])
                    if ordered != self._span() or now - max(line.seen, asked) > 3:
                        if ordered is None:
                            begun = now
                        ordered, asked = self._span(), now
                        line.order(ordered)
                    if now - max(line.seen, begun) > 12 and not self.rig.state["ptt"]:
                        self._put(status="offline", error="sdr_rig")
                else:
                    self._put(status="connecting", error="")
                await asyncio.sleep(0.2)
        finally:
            if line and line is self.rig.scope:
                line.show = None
                line.rest()

    async def _from_unit(self):
        """The scope of a Yaesu through its SCU-LAN10. It shows what the radio shows; span and mode are those of the radio."""
        conf, modes, asked, model = self.config["sculan"], ["", ""], 0.0, [None]
        ours = lambda: sculan.LAYOUTS.get(sculan.MODEL.get(self.config["rig"]["model"]))
        if not conf["host"]:
            raise RuntimeError("sdr_lan")

        def show(body):
            if not model[0]:  # what the radio says, else what makes sense
                known = [sculan.LAYOUTS.get(unit.told("ID", 1e9)[2:]), ours(), *(sculan.LAYOUTS[k] for k in ("0681", "0761", "0800"))]
                model[0] = next((k for k in known if k and sculan.picture(body, k[0])), None)
                if not model[0]:
                    return
            which = 1 if len(model[0]) > 1 and model[0] is ours() and self.rig.state.get("vfo") == "B" else 0  # the receiver in use
            found = sculan.picture(body, model[0][which], modes[which])
            if not found:
                return
            self._as_radio(*found)

        unit = sculan.Unit(show)
        try:
            await unit.open(conf["host"], conf["port"], conf["user"], conf["password"])
            unit.ask("ID;")
            while True:
                now = time.monotonic()
                if now - unit.seen > 8:  # switched off, or the cable at the ACC socket is missing
                    self._put(status="offline", error="sdr_lan_mute")
                if now - unit.seen > 40:
                    raise RuntimeError("sdr_lan_mute")
                if now - asked > 2:
                    asked = now
                    for i in (0, 1):
                        told = unit.told("SS%d6" % i)
                        if told:
                            modes[i] = sculan.mode_of(told[4])
                        elif model[0] and model[0] is ours():
                            modes[i] = await self.rig.scope_mode(i)
                    unit.ask("SS06;", "SS16;")
                await asyncio.sleep(0.2)
        finally:
            unit.close()

    def _as_radio(self, start, span, points, mode):
        if self.state["status"] != "online" or (span, mode != "center") != (self.state["span"], self.state["fixed"]):
            self._put(span=span, fixed=mode != "center")
        self._take(start, span, points)

    async def _from_usb(self):
        """The scope of a FT-710 through its USB cable. It shows what the radio shows; span and mode are those of the radio."""
        self._proc = proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "easyrig.scopeusb", cwd=str(Path(__file__).parent.parent),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        drain, steady = asyncio.ensure_future(self._drain(proc.stderr)), sculan.Steady()
        try:
            while True:
                size = struct.unpack(">I", await asyncio.wait_for(proc.stdout.readexactly(4), 30))[0]
                data = await proc.stdout.readexactly(size)
                if data[:1] == b"J":
                    raise RuntimeError(json.loads(data[1:])["error"])
                found = steady.picture(data[1:])
                if found:
                    self._as_radio(*found)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError):
            raise RuntimeError("sdr_crashed") from None
        finally:
            await end(drain)

    def _take(self, start, span, points):
        if time.monotonic() - self._last < 0.8 / PER_SECOND:
            return
        self._last = time.monotonic()
        self._put(status="online", error="")
        self._show(start, span, stretch(points, COLUMNS))

    @staticmethod
    async def _drain(stream):
        while True:
            line = await stream.readline()
            if not line:
                return
            text = line.decode(errors="replace").strip()
            log.log(logging.WARNING if text.startswith("cannot open") else logging.DEBUG, "sdr: %s", text)

    def _span(self):
        return min(self.state["spans"], key=lambda s: abs(s - self.state["span"]))

    async def _steer(self, proc, rate):
        """Follow the transceiver."""
        view, last = View(), None
        while True:
            order = {**view.order({**self.config["sdr"], "fixed": self.state["fixed"]}, self._freq(), self._span(), rate), "quiet": bool(self.rig.state.get("ptt"))}
            if order != last:
                last = order
                proc.stdin.write(json.dumps(order).encode() + b"\n")
                await proc.stdin.drain()
            await asyncio.sleep(0.05)

    async def _simulate(self):
        """Invented signals that stay where they are, so tuning moves the picture just like the real one."""
        rnd, view, strength = random.Random(), View(), {}
        self._put(antennas=["Antenna A", "Antenna B"] if "sdrplay" in self.config["sdr"]["device"] else [])
        await asyncio.sleep(0.4)
        while True:
            begun = time.monotonic()
            span = self._span()
            start = view.window(self._freq(), span, self.state["fixed"])
            width = span / COLUMNS
            gain = self.config["sdr"]["gain"]
            level = -112 + (0 if gain < 0 else (gain - 50) * 0.3)
            row = [level + rnd.gauss(0, 2.2) + 3 * math.log10(max(width, 10) / 10) for _ in range(COLUMNS)]
            for slot in range(int((start - 3000) // 4000), int((start + span) // 4000) + 1):
                kind = random.Random(slot * 7919)
                if kind.random() > 0.45:
                    continue
                at, power, voice = slot * 4000 + kind.randrange(0, 1000), kind.uniform(8, 48), (slot * 4) % 500 > 70
                now = strength[slot] = strength.get(slot, 0) * 0.7 + 0.3 * rnd.choice((0.25, 0.8, 1, 1))
                for column in range(max(0, int((at - start) / width)), min(COLUMNS, int((at + (2600 if voice else 40) - start) / width) + 1)):
                    top = power * now - (abs((start + column * width - at) / 2600 - 0.25) * 16 + rnd.uniform(0, 7) if voice else 0)
                    row[column] = max(row[column], level + top)
            self._put(status="online", error="", level={"peak": round(-14 if gain < 0 else -40 + gain * 0.42), "stage": 2, "behind": 35})
            self._show(start, span, bytes(max(0, min(255, int((v - FLOOR) / STEP))) for v in row))
            await asyncio.sleep(max(0.01, 1 / PER_SECOND - (time.monotonic() - begun)))

    # -- commands ---------------------------------------------------------

    async def command(self, msg):
        if not self.config["sdr"]["enabled"]:
            return "invalid"
        if self.config["sdr"]["source"] in RADIO and not self.sim:  # the radio has to do it, and the picture tells when it has
            which = 1 if self.rig.state.get("vfo") == "B" else 0
            if msg.get("cmd") == "span" and msg.get("value") in sculan.SPANS:
                return await self.rig.set_scope(which, "5", str(sculan.SPANS.index(msg["value"])))
            if msg.get("cmd") == "fixed":
                return await self.rig.set_scope(which, "6", "cursor" if msg.get("value") else "center")
            return "invalid"
        if msg.get("cmd") == "span" and msg.get("value") in self.state["spans"]:
            self._put(span=msg["value"])
        elif msg.get("cmd") == "fixed":
            self._put(fixed=bool(msg.get("value")))
        elif msg.get("cmd") == "gain" and isinstance(msg.get("value"), (int, float)):  # at once, so that its effect can be seen
            self.config["sdr"]["gain"] = int(max(-1, min(100, msg["value"])))
        else:
            return "invalid"
        self.config["sdr"].update(span=self.state["span"], fixed=self.state["fixed"])
        self.config.save()
        return ""
