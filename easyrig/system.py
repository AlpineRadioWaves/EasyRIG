"""Load, updates, restart, power off and a terminal for the computer EasyRIG runs on.

Only where install.sh has set this up, so neither in the simulation nor on a Mac. The web server has no
rights for any of it: it creates an empty file or connects to a socket, systemd does the rest as root.
"""

import asyncio
import os
import socket
import struct
import time
from pathlib import Path

from .certs import local_addresses
from .update import percent

ACTIONS = ("reboot", "poweroff", "refresh", "upgrade")  # the last two: packages of the system
STATE = Path("/run/easyrig-update")  # written by install.sh
MODEL = Path("/proc/device-tree/model")
HEAT = Path("/sys/class/thermal/thermal_zone0/temp")


class System:
    def __init__(self):
        # Set by the systemd unit; without it nobody would react.
        self.requests = Path(os.environ["EASYRIG_SYSTEM"]) if os.environ.get("EASYRIG_SYSTEM") else None
        self.socket = Path("/run/easyrig-terminal.sock")
        self.state_dir, self._before, self._load = STATE, None, {}
        self.network_dir = os.environ.get("EASYRIG_NETWORK", "/var/lib/easyrig-network")

    def info(self):
        """What this computer offers. On a Mac and in the simulation that is little more than the updates of EasyRIG."""
        parts = [socket.gethostname()]
        try:
            parts.insert(0, MODEL.read_text().strip("\0 \n"))  # Raspberry Pi 4 Model B Rev 1.4
        except OSError:
            pass
        return {"name": ", ".join(parts), "address": next((a for a in local_addresses() if ":" not in a), ""), "installed": self.requests is not None, "terminal": self.socket.exists()}

    def ask(self, action):
        if action not in ACTIONS or not self.requests:
            raise ValueError("invalid")
        (self.requests / action).touch()

    # -- updates of the system --------------------------------------------

    def packages(self):
        def read(name):
            try:
                return (self.state_dir / name).read_text("utf-8", "replace")
            except OSError:
                return ""

        word, count = read("system").strip(), read("packages").strip()
        if self.requests and any((self.requests / a).exists() for a in ("refresh", "upgrade")):
            word = "refresh"
        return {"state": word if word in ("refresh", "upgrade", "failed") else "", "count": int(count) if count.isdigit() else None,
                "progress": percent(self.state_dir / "sysprogress") if word in ("refresh", "upgrade") else None,
                "log": [line[:200] for line in read("system.log").splitlines() if line.strip()][-8:], "restart": Path("/run/reboot-required").exists()}

    def busy(self):
        return self.packages()["state"] in ("refresh", "upgrade")

    # -- load --------------------------------------------------------------

    def load(self):
        """How busy the computer is since the last call; measured only while somebody looks."""
        now = _sample()
        before = self._before
        if before and now["time"] - before["time"] < 1:
            return self._load  # a second page asks at the same moment
        self._before = now
        if not before or now["time"] - before["time"] > 30:
            before = now
        span = (now["time"] - before["time"]) or 1
        total = (now["busy"] - before["busy"] + now["idle"] - before["idle"]) or 1
        self._load = {
            "cpu": round(100 * (now["busy"] - before["busy"]) / total, 1), "cores": os.cpu_count() or 1,
            "own": round(100 * (now["own"] - before["own"]) / span / (os.cpu_count() or 1), 1), "own_memory": now["own_memory"],
            "memory": now["memory"], "disk": now["disk"], "heat": now["heat"], "uptime": now["uptime"], "warn": now["warn"],
            "down": round((now["down"] - before["down"]) / span), "up": round((now["up"] - before["up"]) / span)}
        return self._load

    async def terminal(self):
        """Reader and writer of a new session. Raises OSError."""
        return await asyncio.wait_for(asyncio.open_unix_connection(str(self.socket)), 10)


def _read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def memory():
    """Bytes in use by EasyRIG and everything it has started."""
    return _processes()[1]


def _processes():
    """CPU seconds and memory of EasyRIG and the programs it has started."""
    children, facts = {}, {}
    for path in Path("/proc").glob("[0-9]*/stat"):
        text = _read(path)
        if ")" not in text:
            continue
        number, rest = int(text.split(" ", 1)[0]), text.rsplit(")", 1)[1].split()
        children.setdefault(int(rest[1]), []).append(number)
        # user and system time, also of children that have ended; resident pages
        facts[number] = (sum(int(v) for v in rest[11:15]) / os.sysconf("SC_CLK_TCK"), int(rest[21]) * os.sysconf("SC_PAGE_SIZE"))
    todo, cpu, memory = [os.getpid()], 0.0, 0
    while todo:
        number = todo.pop()
        cpu, memory = cpu + facts.get(number, (0, 0))[0], memory + facts.get(number, (0, 0))[1]
        todo += children.get(number, [])
    return cpu, memory


def _sample():
    ticks = [int(v) for v in (_read("/proc/stat").split("\n", 1)[0].split() or ["cpu"])[1:9]] or [0] * 8
    ram = {k: int(v.split()[0]) * 1024 for k, _, v in (line.partition(":") for line in _read("/proc/meminfo").splitlines()) if v.strip()}
    disk = os.statvfs("/")
    down = up = 0
    for line in _read("/proc/net/dev").splitlines()[2:]:
        name, _, numbers = line.partition(":")
        if name.strip() != "lo" and len(numbers.split()) > 8:
            down, up = down + int(numbers.split()[0]), up + int(numbers.split()[8])
    heat = _read(HEAT).strip()
    warn = []
    # Only a Raspberry Pi tells these: too little voltage now, slowed down now.
    for chip in Path("/sys/class/hwmon").glob("hwmon*"):
        if _read(chip / "name").strip() == "rpi_volt" and _read(chip / "in0_lcrit_alarm").strip() == "1":
            warn.append("volt")
    flags = _read("/sys/devices/platform/soc/soc:firmware/get_throttled").strip()
    try:
        bits = int(flags, 16) if flags else 0
    except ValueError:
        bits = 0
    if bits & 1 and "volt" not in warn:
        warn.append("volt")
    if bits & 0b1110:
        warn.append("slow")
    own, own_memory = _processes()
    return {"time": time.monotonic(), "idle": ticks[3] + ticks[4], "busy": sum(ticks) - ticks[3] - ticks[4], "own": own, "own_memory": own_memory,
            "memory": [ram.get("MemTotal", 0) - ram.get("MemAvailable", 0), ram.get("MemTotal", 0)],
            "disk": [(disk.f_blocks - disk.f_bfree) * disk.f_frsize, (disk.f_blocks - disk.f_bfree + disk.f_bavail) * disk.f_frsize],
            "heat": round(int(heat) / 1000) if heat.lstrip("-").isdigit() else None, "uptime": int(float((_read("/proc/uptime").split() or ["0"])[0])),
            "down": down, "up": up, "warn": warn}


def characters(data):
    """Pack what has been typed; long text in several pieces."""
    return b"".join(struct.pack(">cH", b"d", len(part)) + part for part in (data[i:i + 4096] for i in range(0, len(data), 4096)))


def size(columns, rows):
    return struct.pack(">cHHH", b"s", 4, min(500, max(2, int(columns))), min(300, max(1, int(rows))))
