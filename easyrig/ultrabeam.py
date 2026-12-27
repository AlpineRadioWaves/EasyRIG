"""UltraBeam antenna with the RCU-01 controller (and the RCU-06, which speaks the same protocol).

Protocol and rules come from UltraBeam-RCU-01-Controller by OE4JHW:
https://github.com/AlpineRadioWaves/UltraBeam-RCU-01-Controller

The elements never start to move while the radio transmits. After connecting they stay
where they are until the frequency of the radio changes.
"""

import asyncio
import fcntl
import logging
import os
import struct
import termios
import time

from .device import NoDevice, check_port, valid_port
from .tasks import end

log = logging.getLogger("easyrig.ultrabeam")
STX, ETX, DLE = 0xF5, 0xFA, 0xF6
RANGES = {"20": (13900, 54000), "40": (6900, 54000)}  # kHz: 6-20 m and 6-40 m
STEPS = (0, 25, 50, 100)  # kHz, 0 = at once
NUDGES = (-100, -50, -25, 25, 50, 100)  # kHz, by hand
MOST = 1000  # kHz, largest offset
# Two stop bits, RTS, pause per byte. DTR is always on, it switches the controller to this protocol.
VARIANTS = ((True, True, 0), (False, True, 0), (True, True, 0.005), (True, False, 0))


def checksum(data):
    c = 0x55
    for b in data:
        c = ((c ^ b) + 1) & 0xFF
    return c


def pack(seq, com, dat=b""):
    body = bytes([seq, com]) + bytes(dat)
    body += bytes([checksum(body)])
    out = bytearray([STX])
    for b in body:
        out += bytes([DLE, b & 0x7F]) if b in (STX, ETX, DLE) else bytes([b])
    return bytes(out + bytes([ETX]))


class Decoder:
    """Yields (seq, com, data) for every valid packet."""

    def __init__(self):
        self.buf, self.esc = None, False

    def feed(self, data):
        found = []
        for b in data:
            if b == STX:
                self.buf, self.esc = bytearray(), False
            elif self.buf is None:
                continue
            elif b == ETX:
                p, self.buf = bytes(self.buf), None
                if len(p) >= 3 and checksum(p[:-1]) == p[-1]:
                    found.append((p[0], p[1], p[2:-1]))
            elif b == DLE:
                self.esc = True
            else:
                self.buf.append(b | 0x80 if self.esc else b)
                self.esc = False
                if len(self.buf) > 200:
                    self.buf = None
        return found


class SerialPort:
    def __init__(self, path, received):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
        except OSError:
            pass
        self._received = received
        asyncio.get_running_loop().add_reader(self.fd, self._read)

    def setup(self, stop2, rts):
        a = termios.tcgetattr(self.fd)
        a[0] = a[1] = a[3] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL | (termios.CSTOPB if stop2 else 0)
        a[4] = a[5] = termios.B19200
        a[6][termios.VMIN], a[6][termios.VTIME] = 0, 0
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        try:
            for bit, on in ((termios.TIOCM_DTR, True), (termios.TIOCM_RTS, rts)):
                fcntl.ioctl(self.fd, termios.TIOCMBIS if on else termios.TIOCMBIC, struct.pack("i", bit))
        except OSError:
            pass  # a virtual port has no such lines

    def _read(self):
        try:
            data = os.read(self.fd, 512)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            asyncio.get_running_loop().remove_reader(self.fd)  # unplugged; the next request fails
        self._received(data)

    async def write(self, data, gap):
        for part in ([bytes([b]) for b in data] if gap else [data]):
            until = time.monotonic() + 2
            while part:
                try:
                    part = part[os.write(self.fd, part):]
                except BlockingIOError:
                    if time.monotonic() > until:
                        raise OSError("port is stuck")
                    await asyncio.sleep(0.01)
            if gap:
                await asyncio.sleep(gap)

    def close(self):
        asyncio.get_running_loop().remove_reader(self.fd)
        os.close(self.fd)


class SimPort:
    """A controller that needs four seconds for each move."""

    TIME = 4

    def __init__(self, received):
        self.khz, self.dir, self.since = 14200, 0, 0
        self._dec, self._received = Decoder(), received

    def setup(self, stop2, rts):
        pass

    def close(self):
        pass

    async def write(self, data, gap):
        for seq, com, d in self._dec.feed(data):
            t, result, out = time.monotonic() - self.since, 0, b""
            if com == 1:
                out = struct.pack("<BBBHBBBBBBB", 32, 1, 0, self.khz, 0, self.dir, 0, 0, 7 if t < self.TIME else 0, 14, 54)
            elif com == 2:
                self.khz, self.since = 0, time.monotonic()
            elif com == 3 and len(d) in (2, 3):
                khz = d[0] | d[1] << 8
                if 6900 <= khz <= 54000:
                    self.khz, self.since = khz, time.monotonic()
                    self.dir = d[2] if len(d) == 3 else self.dir
                else:
                    result = 2
            elif com == 10:
                out = struct.pack("<HH", 60, int(min(1, t / self.TIME) * 60))
            else:
                result = 1
            asyncio.get_running_loop().call_later(0.02, self._received, pack(seq, result, out))


class Ultrabeam:
    def __init__(self, config, sim, rig, changed):
        self.config, self.sim, self.rig, self.changed = config, sim, rig, changed
        self._task = self._port = None
        self._seq, self._gap, self._replies, self._busy = 0, 0, asyncio.Queue(), asyncio.Lock()
        self._dec = Decoder()
        self._reset("offline")

    def _reset(self, status, error=""):
        conf = self.config["antenna"]
        self.state = {"enabled": conf["enabled"], "status": status, "error": error, "khz": 0, "dir": 0, "moving": False, "progress": None,
                      "follow": conf["follow"], "offset": conf["offset"], "offset_on": conf["offset_on"], "note": "", "range": list(RANGES[conf["range"]])}
        self._hold, self._base, self._done = True, None, None  # move only after the radio changed its frequency
        self._shift = 0  # by hand since the antenna last followed the radio
        self._goal = 0
        self._seen = (0, 0.0)
        self._free = self._pause = self._gone = 0.0
        self.changed.set()

    def _put(self, key, value):
        if self.state.get(key) != value:
            self.state[key] = value
            self.changed.set()

    def start(self):
        self._task = asyncio.ensure_future(self._run())

    async def stop(self):
        task, self._task = self._task, None
        await end(task)
        self._close()

    async def restart(self):
        await self.stop()
        self._reset("connecting")
        self.start()

    def _close(self):
        port, self._port = self._port, None
        if port:
            port.close()

    async def _run(self):
        while True:
            try:
                if not self.config["antenna"]["enabled"]:
                    self._reset("unset")
                    return
                await self._connect()
                await self._poll()
            except asyncio.CancelledError:
                raise
            except Exception as err:
                log.warning("UltraBeam: %s", err)
                self._close()
                self._reset("offline", str(err) if isinstance(err, NoDevice) else "silent")
            await asyncio.sleep(5)

    # -- protocol ---------------------------------------------------------

    def _received(self, data):
        for packet in self._dec.feed(data):
            self._replies.put_nowait(packet)

    async def request(self, com, dat=b"", timeout=1.0, tries=2):
        """Send a packet and wait for the answer with the same number."""
        async with self._busy:
            self._seq = (self._seq + 1) & 0x7F
            for _ in range(tries):
                while not self._replies.empty():
                    self._replies.get_nowait()
                if not self._port:
                    raise OSError("not connected")
                await self._port.write(pack(self._seq, com, dat), self._gap)
                until = time.monotonic() + timeout
                while True:
                    try:
                        seq, code, data = await asyncio.wait_for(self._replies.get(), max(0.001, until - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if seq == self._seq:
                        return code, data
        return None

    async def _read(self, tries=1):
        got = await self.request(1, tries=tries)
        if not got or got[0] or len(got[1]) < 7:
            return False
        d = got[1] + bytes(12 - min(12, len(got[1])))  # the old controller may report less
        self._put("khz", d[3] | d[4] << 8)
        self._put("dir", d[6] & 15)
        self._put("moving", d[9] != 0)
        progress = None
        if d[9] and len(got[1]) >= 12:  # only described for the RCU-06
            more = await self.request(10, tries=1)
            if more and more[0] == 0 and len(more[1]) >= 4:
                progress = min(100, round((more[1][2] | more[1][3] << 8) * 100 / 60))
        self._put("progress", progress)
        return True

    async def _connect(self):
        """Open the port and try the variants; this only reads the status."""
        conf = self.config["antenna"]
        if self.sim:
            self._port = SimPort(self._received)
        else:
            if not conf["port"]:
                raise NoDevice("cable")
            check_port(conf["port"])
            try:
                self._port = SerialPort(conf["port"], self._received)
            except OSError:
                raise NoDevice("busy")
        best = conf["variant"]
        for n in sorted(range(len(VARIANTS)), key=lambda i: i != best):
            stop2, rts, self._gap = VARIANTS[n]
            self._port.setup(stop2, rts)
            if not self.sim:
                await asyncio.sleep(1.5)  # the controller needs time to switch over
            for _ in range(2):
                if await self._read():
                    if conf["variant"] != n:
                        conf["variant"] = n
                        self.config.save()
                    self._put("status", "online")
                    return
        raise NoDevice("silent")

    async def _poll(self):
        lost = 0
        while True:
            await asyncio.sleep(0.5)
            lost = 0 if await self._read() else lost + 1
            if lost >= 5:
                raise NoDevice("silent")
            if not lost:
                await self._follow()

    # -- following the radio ----------------------------------------------

    def _transmitting(self):
        return self.rig.state["status"] == "online" and self.rig.state["ptt"]

    def _target(self, khz):
        """Where the antenna belongs for this frequency; with ice on it that is somewhere else."""
        low, high = self.state["range"]
        return max(low, min(high, khz + (self.state["offset"] if self.state["offset_on"] else 0)))

    async def _follow(self):
        """Move the antenna when the radio changed its frequency by more than the chosen step."""
        now, r, conf = time.monotonic(), self.rig.state, self.config["antenna"]
        low, high = self.state["range"]
        if r["status"] != "online":
            self._gone = self._gone or now
            self._put("note", "norig" if conf["follow"] else "")
            return
        if self._gone and now - self._gone > 30:
            self._hold, self._base = True, None  # the radio was away for longer
        self._gone = 0
        khz = round(self.rig.tx_freq() / 1000)
        if khz != self._seen[0]:
            self._seen = (khz, now)
        if r["ptt"]:
            self._free = now
        if not conf["follow"]:
            self._put("note", "range" if not low <= khz <= high else "retracted" if not self.state["khz"] else "")
            return
        if not self.state["khz"]:
            note = "retracted"
        elif not low <= khz <= high:
            note = "range"
        elif not self.rig.knows_ptt():
            note = "noptt"
        elif r["ptt"]:
            note = "tx"
        else:
            note = ""
        if note:
            self._put("note", note)
            return
        step = max(conf["step"], 1)
        near = abs(self._target(khz) - self.state["khz"]) < step
        if self._hold:
            if self._base is None:
                self._base = khz
            if near:
                self._hold = False
            elif khz == self._base:
                self._put("note", "wait")
                return
        self._put("note", "")
        # The frequency has to rest for a moment, also after transmitting.
        if now - max(self._seen[1], self._free) < (1.0 if conf["step"] else 0.5) or now < self._pause:
            return
        if self._hold:
            self._hold, self._done = False, None
        # Compared with the frequency last followed: what was set by hand stays until the radio moves on.
        if self._done is not None and abs(khz - self._done) < step:
            return
        if self._done is None and near:
            self._done = khz + self.state["khz"] - self._target(khz)
            return
        # Noted before, because somebody can switch the offset off while the controller answers.
        before, self._done, self._shift = (self._done, self._shift), khz, 0
        if await self._set(self._target(khz)):
            self._pause = now + 10
            if (self._done, self._shift) == (khz, 0):
                self._done, self._shift = before

    # -- commands ---------------------------------------------------------

    async def _move(self, com, dat=b""):
        if self._transmitting():
            return "ant_tx"
        got = await self.request(com, dat)
        if got is None:
            return "ant_offline"
        if got[0]:
            return "ant_refused"
        await self._read()
        return ""

    async def _set(self, khz, direction=None):
        low, high = self.state["range"]
        if not low <= khz <= high:
            return "ant_range"
        error = await self._move(3, struct.pack("<HB", khz, self.state["dir"] if direction is None else direction))
        if not error:
            self._goal = khz
        return error

    def _in_range(self):
        """The frequency of the radio in kHz, None if the antenna does not cover it."""
        khz = round(self.rig.tx_freq() / 1000) if self.rig.state["status"] == "online" else 0
        return khz if self.state["range"][0] <= khz <= self.state["range"][1] else None

    async def _nudge(self, by):
        """A little up or down. With the offset switched on it stays for all other frequencies, too."""
        if not self.state["khz"]:
            return "ant_retracted"
        khz, offset = self._in_range(), self.state["offset"] + by
        fixed = self.state["offset_on"]
        if fixed and abs(offset) > MOST:
            return "ant_range"
        # Several clicks in a row count from where the antenna is going, not from where it is at the moment.
        now = self._goal if self.state["moving"] and self._goal else self.state["khz"]
        error = await self._set(khz + offset if fixed and khz else now + by)
        if error:
            return error
        if fixed:
            self._keep(offset, True)
        else:
            self._shift += by
        if khz:
            self._hold, self._done = False, khz  # stays until the radio moves on
        return ""

    def _keep(self, offset, on):
        self.config["antenna"].update(offset=offset, offset_on=on)
        self.config.save()
        self._put("offset", offset)
        self._put("offset_on", on)

    def _offset(self, on):
        """Switched on, it takes over what was just set by hand. Switched off, the antenna goes back to the radio."""
        if on == self.state["offset_on"]:
            return
        if on:
            self._keep(max(-MOST, min(MOST, self._shift)), True)
            self._shift = 0
            return
        moved = self.state["offset"]
        self._keep(0, False)
        if moved and self.state["follow"]:
            self._hold, self._done = False, 0  # far away from any frequency, so it moves as soon as it may
        else:
            self._shift = moved

    async def command(self, msg):
        try:
            if msg["cmd"] == "follow":
                self.config["antenna"]["follow"] = bool(msg["value"])
                self.config.save()
                self._hold, self._base, self._done = True, None, None
                self._put("follow", bool(msg["value"]))
                return ""
            if self.state["status"] != "online":
                return "ant_offline"
            if msg["cmd"] == "offset":
                self._offset(bool(msg["value"]))
                return ""
            if msg["cmd"] == "nudge":
                return await self._nudge(msg["value"]) if msg["value"] in NUDGES else "invalid"
            if msg["cmd"] == "dir":
                if msg["value"] not in (0, 1, 2):
                    return "invalid"
                if not self.state["khz"]:
                    return "ant_retracted"
                return await self._set(self.state["khz"], msg["value"])
            if msg["cmd"] == "tune":  # to the frequency of the radio, now
                if self.rig.state["status"] != "online":
                    return "offline"
                khz = self._in_range()
                if khz is None:
                    return "ant_range"
                error = await self._set(self._target(khz))
                if not error:
                    self._hold, self._done, self._shift = False, khz, 0
                return error
            if msg["cmd"] == "retract":
                self._shift = 0
                return await self._move(2)
        except (KeyError, TypeError, ValueError):
            pass
        except OSError:
            return "ant_offline"
        return "invalid"


def check_settings(raw, sim):
    enabled, port = bool(raw.get("enabled")), "" if sim else valid_port(raw.get("port"))
    if enabled and not sim and not port.startswith("/dev/"):
        raise ValueError("port")
    if raw.get("range") not in RANGES or raw.get("step") not in STEPS:
        raise ValueError("invalid")
    return {"enabled": enabled, "port": port, "range": raw["range"], "step": raw["step"]}
