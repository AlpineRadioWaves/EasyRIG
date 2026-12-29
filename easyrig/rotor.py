"""The rotator, through Hamlib's rotctld."""

import asyncio
import re
import time

from . import hamlib
from .device import Device, NoDevice, valid_port
from .hamlib import RigError


def turn(angle):
    return angle % 360


def apart(a, b):
    """Smallest angle between two headings."""
    return abs((a - b + 180) % 360 - 180)


class SimRotor:
    """Turns with 6 degrees a second at the highest speed and never through its end stop, like a real one."""

    def __init__(self, stop):
        self.stop, self.at, self.to, self.then = stop, turn(315 - stop), None, time.monotonic()
        self.speed = 4

    def close(self):
        pass

    def _move(self):
        now, step = time.monotonic(), 1.5 * self.speed * (time.monotonic() - self.then)
        self.then = now
        if self.to is not None:
            way = self.to - self.at
            self.at += max(-step, min(step, way))
            if self.at == self.to:
                self.to = None

    async def ask(self, command, timeout=0):
        self._move()
        name, *arg = command.split()
        if name == "get_pos":
            return {"Azimuth": str(turn(self.at + self.stop)), "Elevation": "0"}
        if name == "set_pos":
            self.to = turn(float(arg[0]) - self.stop)
        elif name == "stop":
            self.to = None
        elif name == "dump_caps":
            return {"Set level": "SPEED(1..4/1)"}
        elif name == "set_level":
            self.speed = int(arg[1])
        else:
            raise RigError(-11)
        return {}


class Rotor(Device):
    title = "rotator"

    def _reset(self, status, error=""):
        conf = self.config["rotor"]
        self._elevation, self._low, self._high = 0.0, 0.0, 360.0
        self.state = {"enabled": conf["enabled"], "status": status, "error": error, "name": (conf["maker"] + " " + conf["name"]).strip(),
                      "az": None, "target": None, "moving": False, "stop": conf["stop"], "beam": conf["beam"], "park": conf.get("park"),
                      "speed": conf.get("speed"), "speeds": None}  # speeds: from and to, None if this controller has no command for it
        self._note()

    def _wanted(self):
        conf = self.config["rotor"]
        return conf["enabled"] and bool(conf["model"])

    async def _connect(self):
        conf = self.config["rotor"]
        if self.sim:
            self._link = SimRotor(conf["stop"])
            await self._speeds()
            return
        known = next((r for r in hamlib.devices()["rotors"] if r["id"] == conf["model"]), None)
        if not known:
            raise NoDevice("hamlib")
        self._low, self._high = known["min"], known["max"]
        await self._launch("rotctld", conf)
        await self._speeds()

    async def _speeds(self):
        """Can the controller turn at different speeds? What was chosen before counts again. As long as nobody has chosen
        anything, it stays as it is set at the controller, because most of them do not tell."""
        try:
            got = await self._link.ask("dump_caps")
        except RigError:
            return
        found = re.search(r"\bSPEED\((\d+)\.\.(\d+)/", got.get("Set level", ""))
        if not found or int(found[1]) >= int(found[2]):
            return
        low, high = int(found[1]), int(found[2])
        self._put("speeds", [low, high])
        speed = self.config["rotor"].get("speed")
        if speed is not None:
            try:
                await self._link.ask("set_level SPEED %d" % max(low, min(high, speed)))
            except RigError:
                self._put("speeds", None)

    async def _poll(self):
        still, last, failures = 0.0, None, 0
        while True:
            try:
                got = await self._link.ask("get_pos")
                az = turn(float(got["Azimuth"]) + self.config["rotor"]["offset"])
                self._elevation = float(got.get("Elevation") or 0)
                failures = 0
            except (RigError, KeyError, ValueError):
                failures += 1
                if failures >= 5 or last is None:
                    raise RuntimeError("no answer from the rotator")
                await asyncio.sleep(1)
                continue
            now = time.monotonic()
            if last is None or apart(az, last) >= 0.5:
                still, moved = now, last is not None
                last = az
            else:
                moved = now - still < 2
            self._put("az", round(az) % 360)
            self._put("status", "online")
            target = self.state["target"]
            # Reached, or it has not moved for a while: turned off, blocked or stopped at the box.
            if target is not None and now - self._asked > 1.5 and (apart(az, target) <= 2 and not moved or now - max(still, self._asked) > 12):
                self._put("target", None)
            self._put("moving", moved)
            await asyncio.sleep(0.4 if moved or self.state["target"] is not None else 1)

    async def command(self, msg):
        if self.state["status"] != "online" or not self._link:
            return "rotor_offline"
        try:
            if msg["cmd"] == "stop":
                await self._link.ask("stop")
                self._put("target", None)
            elif msg["cmd"] == "turn":
                want = float(msg["value"])
                if not 0 <= want <= 360:
                    return "invalid"
                az = turn(want - self.config["rotor"]["offset"])
                # Some controllers count from -180 to 180.
                if az > self._high and az - 360 >= self._low:
                    az -= 360
                if not self._low <= az <= self._high:
                    return "rotor_range"
                await self._link.ask("set_pos %.1f %.1f" % (az, self._elevation))
                self._asked = time.monotonic()
                self._put("target", round(want) % 360)
            elif msg["cmd"] == "speed":
                speed, limits = int(msg["value"]), self.state["speeds"]
                if not limits or not limits[0] <= speed <= limits[1]:
                    return "invalid"
                await self._link.ask("set_level SPEED %d" % speed)
                self._put("speed", speed)
                self.config["rotor"]["speed"] = speed
                self.config.save()
            else:
                return "invalid"
        except RigError:
            return "rotor_refused"
        except (ValueError, TypeError, KeyError):
            return "invalid"
        except (OSError, ConnectionError):
            return "rotor_offline"
        return ""

    _asked = 0.0


def check_targets(raw):
    """The six buttons for directions; an empty one means: choose for me."""
    found = []
    for entry in list(raw)[:6]:
        name, to = " ".join(str(entry.get("name") or "").split())[:12], str(entry.get("to") or "").strip().replace("°", "")
        if bool(name) != bool(to):
            raise ValueError("target")
        if re.fullmatch(r"\d{1,3}", to) and int(to) <= 360:
            to = str(int(to) % 360)
        elif re.fullmatch(r"[A-Ra-r]{2}\d{2}([A-Xa-x]{2}(\d{2})?)?", to):
            to = to[:4].upper() + to[4:].lower()
        elif to:
            raise ValueError("target")
        found.append({"name": name, "to": to})
    return found if any(t["name"] for t in found) else []


def check_settings(raw, rotors, sim):
    def whole(key, low, high):
        value = int(raw.get(key) or 0)
        if not low <= value <= high:
            raise ValueError(key)
        return value

    enabled = bool(raw.get("enabled"))
    model = int(raw.get("model") or 0)
    known = next((r for r in rotors if r["id"] == model), None)
    if enabled and not known:
        raise ValueError("model")
    port = valid_port(raw.get("port"))
    if enabled and not sim and not port:
        raise ValueError("port")
    return {"enabled": enabled, "model": model if known else 0, "maker": known["maker"] if known else "", "name": known["name"] if known else "",
            "port": port, "baud": whole("baud", 0, 4_000_000), "stop": whole("stop", 0, 359), "offset": whole("offset", -180, 180),
            "beam": whole("beam", 10, 180), "park": None if raw.get("park") in (None, "") else whole("park", 0, 360) % 360,
            "speed": None if raw.get("speed") in (None, "") else whole("speed", 0, 1000)}
