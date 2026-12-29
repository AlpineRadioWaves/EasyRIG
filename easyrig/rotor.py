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


class ByHand:
    """Is somebody turning at the control box? The wind also moves the antenna a little, so it has to stay clearly away from
    where it stood, and for a while."""

    ANGLE, WAIT = 6, 3.0

    def __init__(self):
        self._rest = self._since = None

    def check(self, az, moved, own, now):
        if self._rest is None or own or not moved:
            self._rest, self._since = az, None
        elif apart(az, self._rest) < self.ANGLE:
            self._since = None
        elif self._since is None:
            self._since = now
        return self._since is not None and now - self._since >= self.WAIT


class SimRotor:
    """Turns with 6 degrees a second at the highest speed and never through its end stop, like a real one."""

    def __init__(self, stop, overlap=0):
        self.overlap = overlap  # so far it can go on after a full turn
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
            at = self.at + self.stop
            return {"Azimuth": str(at if self.stop == 0 else turn(at)), "Elevation": "0"}
        if name == "set_pos":
            to = float(arg[0]) - self.stop
            self.to = to if 360 <= to <= 360 + self.overlap else turn(to)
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
        self._elevation, self._low, self._high, self._raw = 0.0, 0.0, 360.0, None
        self.state = {"enabled": conf["enabled"], "status": status, "error": error, "name": (conf["maker"] + " " + conf["name"]).strip(),
                      "az": None, "target": None, "moving": False, "hand": False, "stop": conf["stop"], "overlap": conf["overlap"], "over": False, "beam": conf["beam"], "park": conf.get("park"),
                      "speed": conf.get("speed"), "speeds": None}  # speeds: from and to, None if this controller has no command for it
        self._note()

    def _wanted(self):
        conf = self.config["rotor"]
        return conf["enabled"] and bool(conf["model"])

    async def _connect(self):
        conf = self.config["rotor"]
        if self.sim:
            self._link = SimRotor(conf["stop"], conf["overlap"])
            self._high = 360.0 + conf["overlap"]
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
        for wait in (0.5, 1, 2, 0):
            try:
                got = await self._link.ask("dump_caps")
                break
            except RigError:
                await asyncio.sleep(wait)
        else:
            return
        found = re.search(r"\bSPEED\((\d+)\.\.(\d+)/", got.get("Set level", ""))
        if not found or int(found[1]) >= int(found[2]):
            return
        low, high = int(found[1]), int(found[2])
        # From here on it is shown: one lost command on the way must not take it away.
        self._put("speeds", [low, high])
        speed = self.config["rotor"].get("speed")
        if speed is None:
            return
        for wait in (0.5, 1, 0):
            try:
                await self._link.ask("set_level SPEED %d" % max(low, min(high, speed)))
                break
            except RigError:
                await asyncio.sleep(wait)

    async def _poll(self):
        still, last, failures, by_hand = 0.0, None, 0, ByHand()
        while True:
            try:
                got = await self._link.ask("get_pos")
                raw = float(got["Azimuth"])
                az = turn(raw + self.config["rotor"]["offset"])
                self._elevation = float(got.get("Elevation") or 0)
                self._raw, failures = raw, 0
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
            self._put("over", self._beyond() > 0 and raw >= 360)
            self._put("status", "online")
            target = self.state["target"]
            # Reached, or it has not moved for a while: turned off, blocked or stopped at the box.
            if target is not None and now - self._asked > 1.5 and (apart(az, target) <= 2 and not moved or now - max(still, self._asked) > 12):
                self._put("target", None)
            self._put("moving", moved)
            self._put("hand", by_hand.check(az, moved, self.state["target"] is not None, now))
            await asyncio.sleep(0.4 if moved or self.state["target"] is not None else 1)

    def _beyond(self):
        """Degrees the rotator can go on after a full turn. Only a controller that counts from its end stop can be told to."""
        conf = self.config["rotor"]
        return conf["overlap"] if turn(conf["stop"] - conf["offset"]) == 0 else 0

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
                if self._beyond() and self._raw is not None and az + 360 <= min(self._high, 360 + self._beyond()) and abs(az + 360 - self._raw) < abs(az - self._raw):
                    az += 360  # a little further through the stop's heading instead of nearly a full turn back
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
            "port": port, "baud": whole("baud", 0, 4_000_000), "stop": whole("stop", 0, 359), "overlap": whole("overlap", 0, 180), "offset": whole("offset", -180, 180),
            "beam": whole("beam", 10, 180), "park": None if raw.get("park") in (None, "") else whole("park", 0, 360) % 360,
            "speed": None if raw.get("speed") in (None, "") else whole("speed", 0, 1000)}
