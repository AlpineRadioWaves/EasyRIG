"""SteppIR controllers SDA 100 and SDA 2000 on their socket "Data Out".

After "Transceiver interface operation" by SteppIR and the app of OE4JHW:
https://github.com/AlpineRadioWaves/UltraBeam-SteppIR-App

"?A<CR>" asks for the status. Answer and command have eleven bytes:
@ A 0, three bytes frequency in units of 10 Hz (highest first), activity, direction, command, 0, <CR>
"""

import asyncio
import time

ASK = b"?A\r"
DIRECTIONS = (0x00, 0x40, 0x80, 0x20)  # normal, 180 degrees, both ways, 3/4 wave (only vertical antennas)
BAUDS = (19200, 9600, 4800, 2400, 1200)
MOVE, REMOTE, HOME = b"1", b"R", b"S"  # REMOTE switches AUTOTRACK on, HOME retracts and switches it off
PAUSE = 0.15  # seconds between two commands, SteppIR asks for at least 0.1


def command(khz, direction, what):
    return b"@A\0" + (khz * 100).to_bytes(3, "big") + bytes([0, DIRECTIONS[direction]]) + what + b"0\r"


def frames(buf):
    """Complete answers and the rest that is still open."""
    found = []
    while True:
        i = buf.find(b"@A\0")
        if i < 0:
            return found, buf[-2:]
        buf = buf[i:]
        if len(buf) < 11:
            return found, buf
        if buf[10] == 0x0D:
            found.append(buf[:11])
            buf = buf[11:]
        else:
            buf = buf[1:]


def status(d):
    """khz and dir are None while the controller still works on a command: then they are not valid."""
    if d[6] == 0xFF:
        return {"khz": None, "dir": None, "moving": True, "track": bool(d[7] & 4)}
    return {"khz": round(int.from_bytes(d[3:6], "big") / 100), "dir": {0x40: 1, 0x80: 2, 0x20: 3}.get(d[7] & 0xE0, 0),
            "moving": bool(d[6] & 0xFC or d[7] & 8), "track": bool(d[7] & 4)}


class SimPort:
    """A controller that needs four seconds for each move."""

    TIME = 4

    def __init__(self, received):
        self.khz, self.dir, self.since, self.track = 14200, 0, 0, True
        self._received = received

    def setup(self, *line):
        pass

    def close(self):
        pass

    async def write(self, data, gap):
        if data == ASK:
            busy = 0x3D if time.monotonic() - self.since < self.TIME else 1
            out = b"@A\0" + (self.khz * 100).to_bytes(3, "big") + bytes([busy, DIRECTIONS[self.dir] | (4 if self.track else 0)]) + b"05\r"
            asyncio.get_running_loop().call_later(0.02, self._received, out)
        for d in frames(data)[0]:
            if d[8:9] == REMOTE:
                self.track = True
            elif d[8:9] == HOME:
                self.khz, self.track, self.since = 0, False, time.monotonic()
            elif d[8:9] == MOVE and self.track:
                self.khz, self.dir, self.since = int.from_bytes(d[3:6], "big") // 100, DIRECTIONS.index(d[7]), time.monotonic()
