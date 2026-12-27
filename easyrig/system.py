"""Restart, power off and a terminal for the computer EasyRIG runs on.

Only where install.sh has set this up, so neither in the simulation nor on a Mac. The web server has no
rights for any of it: it creates an empty file or connects to a socket, systemd does the rest as root.
"""

import asyncio
import os
import socket
import struct
from pathlib import Path

ACTIONS = ("reboot", "poweroff")
MODEL = Path("/proc/device-tree/model")
HEAT = Path("/sys/class/thermal/thermal_zone0/temp")


class System:
    def __init__(self):
        # Set by the systemd unit; without it nobody would react.
        self.requests = Path(os.environ["EASYRIG_SYSTEM"]) if os.environ.get("EASYRIG_SYSTEM") else None
        self.socket = Path("/run/easyrig-terminal.sock")

    def info(self):
        """None where the tab does not belong."""
        if not self.requests:
            return None
        parts = [socket.gethostname()]
        try:
            parts.insert(0, MODEL.read_text().strip("\0 \n"))  # Raspberry Pi 4 Model B Rev 1.4
        except OSError:
            pass
        try:
            parts.append("%d °C" % round(int(HEAT.read_text()) / 1000))
        except (OSError, ValueError):
            pass
        return {"name": ", ".join(parts), "terminal": self.socket.exists()}

    def ask(self, action):
        if action not in ACTIONS or not self.requests:
            raise ValueError("invalid")
        (self.requests / action).touch()

    async def terminal(self):
        """Reader and writer of a new session. Raises OSError."""
        return await asyncio.wait_for(asyncio.open_unix_connection(str(self.socket)), 10)


def characters(data):
    """Pack what has been typed; long text in several pieces."""
    return b"".join(struct.pack(">cH", b"d", len(part)) + part for part in (data[i:i + 4096] for i in range(0, len(data), 4096)))


def size(columns, rows):
    return struct.pack(">cHHH", b"s", 4, min(500, max(2, int(columns))), min(300, max(1, int(rows))))
