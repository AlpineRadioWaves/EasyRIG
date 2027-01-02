"""PACTOR modems of SCS, from the PTC-II to the PXdragon.

During a connection Pat talks to the modem. Here is the rest: which modem is there, its settings,
and to silence it. That matters, because such a modem keys the transmitter by itself and goes on
calling even when the program that told it to is gone.
"""

import asyncio
import fcntl
import json
import logging
import os
import re
import select
import socket
import struct
import sys
import termios
import time
import tty

from . import bluetooth
from .device import NoDevice, check_port, valid_port

log = logging.getLogger("easyrig.pactor")
# name, highest level, usual baud rate; the PTC-II family finds it out by itself, the DR-9400 has this one at USB, whatever it says itself (measured)
MODELS = {
    "ptc2": ("PTC-II", 3, 57600), "ptc2e": ("PTC-IIe", 3, 57600), "ptc2ex": ("PTC-IIex", 3, 57600), "ptc2pro": ("PTC-IIpro", 3, 57600),
    "ptc2usb": ("PTC-IIusb", 3, 115200), "ptc3usb": ("PTC-IIIusb", 3, 115200),
    "dr7400": ("P4dragon DR-7400", 4, 829440), "dr7800": ("P4dragon DR-7800", 4, 829440), "dr9400": ("PXdragon DR-9400", 4, 2000000),
}
BAUDS = (115200, 829440, 2000000, 57600, 38400, 19200, 9600)
# lowest and highest level in mV, from the manuals; with the DR-9400 like the other dragons
LIMITS = {"ptc2": (10, 1000), "dr7400": (30, 6000), "dr7800": (30, 6000), "dr9400": (30, 6000)}
CHANNEL = 31  # as Pat uses it
CENTRE = 1500  # Hz, middle of the tones; this far below the channel the radio is tuned in USB
WIDTH = {1: 500, 2: 500, 3: 2400, 4: 2400}  # Hz on the air
AIR = "bt:"  # in front of the address of a Bluetooth device
NET = 3000  # the TCP port of the DR-9400, it cannot be changed there
DEAF = 8  # seconds without an answer over the network or Bluetooth: the line is gone
# What the modem carries at each speed level of PACTOR-1 to -4, in bit/s: what is left for the user, without compression
RATES = ((51.2, 128), (76.8, 162.1, 332.8, 588.8), (76.8, 247.5, 588.8, 1186.1, 2039.5, 2722.1), (46.9, 85.3, 147.2, 300.8, 433.1, 1096.5, 2199.5, 3304.5, 4407.5, 5512.5))
STATUS = 254  # channel of the hostmode where the modem tells about the connection; "G3" asks for everything it knows
EVERY, PATIENCE = 1.5, 0.7  # seconds from one question to the next, and for an answer
AGAIN = b"\xaa\xaa\xaa\x55"  # the modem has not understood it
NAMES = re.compile(rb"PTC-?\s?(?:III|II)\w*|P[4X]\s?dragon[^\r\n]{0,20}|DR-?\d{4}|SCS[^\r\n]{0,30}", re.I)


def limits(model):
    return LIMITS.get(model, (30, 3000))


def remote(port):
    """Over the network or Bluetooth, and not with a cable that ends here."""
    return bool(port) and not port.startswith("/")


def _port(text):
    port = str(text or "").strip()
    if port[:3].lower() == AIR:
        if not bluetooth.ADDRESS.fullmatch(port[3:].upper()):
            raise ValueError("port")
        return AIR + port[3:].upper()
    port = valid_port(port)
    if remote(port) and not 1 <= int(port.rsplit(":", 1)[1]) <= 65535:
        raise ValueError("port")
    return port


def check_settings(raw):
    def number(key, low, high, usual):
        value = int(raw.get(key) or usual)
        if not low <= value <= high:
            raise ValueError("invalid")
        return value

    model = str(raw.get("model") or "")
    if model and model not in MODELS:
        raise ValueError("invalid")
    level, (low, high) = number("level", 1, 4, 3), limits(model)
    return {"enabled": bool(raw.get("enabled")), "model": model, "port": _port(raw.get("port")), "baud": number("baud", 2400, 3_000_000, MODELS[model][2] if model else 57600),
            "level": min(level, MODELS[model][1]) if model else level, "psk": number("psk", low, high, 140), "fsk": number("fsk", low, high, 60),
            "jack": raw.get("jack") is not False}  # connected to RTTY/DATA of an FTDX10 or FTDX101, see rig.modem_sound()


def script(conf):
    """What the modem is told before each connection, besides what Pat tells it. In mV, peak to peak."""
    return "MYLevel %(level)d\nPSKAmpl %(psk)d\nFSKAmpl %(fsk)d\n" % conf


class Modem:
    """The modem for one connection; see packet.Modem for the one without a box."""

    modes = ("PKTUSB", "USB")
    tone = CENTRE

    def __init__(self, conf, folder):
        self.conf, self.folder, self.half = conf, folder, WIDTH[conf["level"]] // 2
        self.width = 2 * self.half

    async def check(self):
        # The modem may just have been switched on: twice, because its greeting takes a moment.
        if not (await silence(self.conf["port"], self.conf["baud"]) or await silence(self.conf["port"], self.conf["baud"])):
            raise NoDevice("silent")

    def pat(self, work):
        (work / "modem.txt").write_text(script(self.conf))
        return {"pactor": {"path": self.conf["port"], "baudrate": self.conf["baud"], "custom_init_script": str(work / "modem.txt")}}

    async def begin(self):
        remember(self.folder, self.conf)

    async def finish(self, calm):
        """Also after a normal end: Pat may have gone in the middle of something. False: the modem does not answer."""
        quiet = await silence(self.conf["port"], self.conf["baud"], True) or await silence(self.conf["port"], self.conf["baud"], True)
        forget(self.folder)
        return quiet


class LineModem(Modem):
    """The same with EasyRIG in between, at a cable, over the network or Bluetooth.

    One line stays open from the beginning to the end, because the modem has only one to give. Pat gets a virtual
    serial port, and between its questions EasyRIG asks for level and speed of the connection. If the line breaks the modem goes on by itself: then gone is set and cut() is called, and whoever
    has lent the radio has to keep it quiet until the modem answers again.
    """

    TRIES = 15  # after the line has broken, 2 seconds apart

    def __init__(self, conf, folder, cut, status=lambda **news: None):
        super().__init__(conf, folder)
        self._status = status
        self.gone, self._cut, self._line, self._bridge = False, cut, None, None

    async def check(self):
        self._line = await _thread(open_line, self.conf["port"], self.conf["baud"])
        if not (await self._hush(False) or await self._hush(False)):
            self._drop()
            raise NoDevice("silent")

    async def _hush(self, awake):
        try:
            if not self._line:
                self._line = await _thread(open_line, self.conf["port"], self.conf["baud"])
            return await _thread(_quieten, self._line, awake)
        except (NoDevice, OSError) as err:
            log.warning("the modem at %s: %s", self.conf["port"], err)
            self._drop()
            return False

    def _drop(self):
        line, self._line = self._line, None
        if line:
            line.close()

    def pat(self, work):
        self._bridge = Bridge(self._line, self._lost, self._status)
        return {"pactor": {**super().pat(work)["pactor"], "path": self._bridge.path, "baudrate": 115200}}

    def _lost(self):
        log.error("the line to the modem at %s is gone", self.conf["port"])
        self.gone = True
        self._cut("md_gone")

    async def finish(self, calm):
        if self._bridge:
            self._bridge.stop()
        if self.gone:
            self._drop()
        quiet = False
        for turn in range(self.TRIES):
            quiet = await self._hush(True)
            if quiet:
                break
            await asyncio.sleep(2 if self.gone or turn else 0.2)
        self._drop()
        if quiet:
            forget(self.folder)  # else the next start of EasyRIG tries again
        return quiet


# -- frames of the CRC hostmode, which Pat uses -------------------------------


def frame(channel, code, text):
    data = bytes([channel, code, len(text) - 1]) + text
    data += struct.pack("<H", _crc(data))
    return b"\xaa\xaa" + data.replace(b"\xaa", b"\xaa\x00")


def unframe(data):
    """Channel, code and the rest of one whole frame, without the checksum. None: it is not whole, or something else."""
    if len(data) < 6 or data[:2] != b"\xaa\xaa":
        return None
    body = data[2:].replace(b"\xaa\x00", b"\xaa")
    return body[:-2] if len(body) > 3 and _crc(body[:-2]) == int.from_bytes(body[-2:], "little") else None


def told(text, top=False):
    """What the modem says about the connection, for the page; None as long as there is none.

    The speed levels count from 0, as the manual of the PTC-II says. It does not know PACTOR-4 yet; top: there this modem counts from 1.
    """
    if len(text) < 3 or not 1 <= text[1] & 7 <= len(RATES):
        return None
    level = text[1] & 7
    rates = RATES[level - 1]
    speed = min(len(rates), text[2] + (0 if top and level == 4 else 1))
    return {"pactor": level, "speed": speed, "steps": len(rates), "bps": round(rates[speed - 1]), "way": "tx" if text[0] & 8 else "rx"}


def _crc(data):
    """CRC-16 as in X.25, the lowest bit first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def _thread(work, *args):
    return asyncio.get_running_loop().run_in_executor(None, work, *args)


class Line:
    """A serial port with any baud rate. Everything here blocks, so it runs in a thread."""

    def __init__(self, path, baud):
        check_port(path)
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except PermissionError:
            raise NoDevice("rights")
        except OSError as err:
            raise NoDevice("busy" if err.errno == 16 else "cable")
        try:
            try:
                fcntl.ioctl(self.fd, termios.TIOCEXCL)
            except OSError:
                pass
            a = termios.tcgetattr(self.fd)
            a[0] = a[1] = a[3] = 0
            a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            a[4] = a[5] = termios.B9600
            a[6][termios.VMIN], a[6][termios.VTIME] = 0, 0
            termios.tcsetattr(self.fd, termios.TCSANOW, a)
            self.speed(baud)
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except (termios.error, OSError):
            os.close(self.fd)
            raise NoDevice("silent")

    def speed(self, baud):
        usual = getattr(termios, "B%d" % baud, None)
        if usual is not None:
            a = termios.tcgetattr(self.fd)
            a[4] = a[5] = usual
            termios.tcsetattr(self.fd, termios.TCSANOW, a)
        elif sys.platform == "darwin":
            fcntl.ioctl(self.fd, 0x80085402, struct.pack("=Q", baud))  # IOSSIOSPEED
        else:
            data = bytearray(44)  # struct termios2: four flags, line, 19 characters, two speeds
            fcntl.ioctl(self.fd, 0x802C542A, data)  # TCGETS2
            flags = struct.unpack_from("=I", data, 8)[0] & ~0o10017 | 0o10000  # CBAUD away, BOTHER instead
            struct.pack_into("=I", data, 8, flags)
            struct.pack_into("=II", data, 36, baud, baud)
            fcntl.ioctl(self.fd, 0x402C542B, bytes(data))  # TCSETS2

    def coded(self, data):
        """As it goes over this line."""
        return data

    def take(self):
        """What is there just now. Raises BlockingIOError for nothing, and NoDevice if the line is gone."""
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            raise
        except OSError:
            data = b""
        if not data:
            raise NoDevice("cable")
        return data

    def write(self, data):
        data, until = self.coded(data), time.monotonic() + 2
        while data:
            if time.monotonic() > until or not select.select([], [self.fd], [], 1)[1]:
                raise NoDevice("silent")
            data = data[os.write(self.fd, data):]

    def read(self, quiet=0.3, most=1.5):
        """Everything that comes until it has been quiet for a while."""
        found, until = b"", time.monotonic() + most
        while time.monotonic() < until and select.select([self.fd], [], [], min(quiet if found else most, max(0, until - time.monotonic())))[0]:
            try:
                found += self.take()
            except BlockingIOError:
                pass
        return found

    def close(self):
        os.close(self.fd)


class Far(Line):
    """The same over the network or Bluetooth, where there is no baud rate.

    Behind the TCP port of a modem there may be a telnet server, which doubles the byte 255 and asks what it may do.
    It gives itself away with its first two bytes.
    """

    WILL, WONT, DO, DONT, IAC = 251, 252, 253, 254, 255
    WANTED = {0, 1, 3}  # binary, echo, no "go ahead"

    def __init__(self, port):
        if port.startswith(AIR):
            self._socket, self._telnet = bluetooth.dial(port[3:]), False
        else:
            self._telnet = None
            self._socket = self._call(port)
        self._rest, self._told = b"", set()
        self._socket.setblocking(False)
        self.fd = self._socket.fileno()

    def _call(self, port):
        host, number = port.rsplit(":", 1)
        for turn in range(5):
            try:
                s = socket.create_connection((host, int(number)), 4)
            except OSError as err:
                log.info("%s: %s", port, err)
                raise NoDevice("net")
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "TCP_USER_TIMEOUT"):
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, int(DEAF * 1000))
            # It takes one caller at a time, and may not have noticed yet that the last one is gone.
            try:
                first = s.recv(2, socket.MSG_PEEK) if select.select([s], [], [], 0.4)[0] else None
                if first != b"":
                    if first and len(first) > 1:  # known before anything is written
                        self._telnet = first[0] == self.IAC and self.WILL <= first[1] < self.IAC
                    return s
            except OSError:
                pass
            s.close()
            time.sleep(0.6)
        raise NoDevice("busy")

    def coded(self, data):
        return data.replace(b"\xff", b"\xff\xff") if self._telnet else data

    def take(self):
        data = self._rest + super().take()
        if self._telnet is None:
            self._telnet = len(data) > 1 and data[0] == self.IAC and data[1] >= self.WILL and data[1] != self.IAC
        if not self._telnet:
            return data
        out, at, self._rest = b"", 0, b""
        while at < len(data):
            sign = data.find(b"\xff", at)
            if sign < 0:
                out += data[at:]
                break
            out += data[at:sign]
            verb = data[sign + 1] if sign + 1 < len(data) else None
            if verb == self.IAC:
                out, at = out + b"\xff", sign + 2
            elif verb is None or verb >= self.WILL and sign + 2 >= len(data):
                self._rest = data[sign:]  # the end comes with the next piece
                break
            elif verb >= self.WILL:
                self._agree(verb, data[sign + 2])
                at = sign + 3
            elif verb == 250:  # a longer message, up to IAC SE
                end = data.find(b"\xff\xf0", sign)
                if end < 0:
                    self._rest = data[sign:] if len(data) - sign < 500 else b""
                    break
                at = end + 2
            else:
                at = sign + 2
        return out

    def _agree(self, verb, option):
        """Everything as it is, without a special meaning of line ends."""
        if verb in (self.WONT, self.DONT) or (verb, option) in self._told:
            return
        self._told.add((verb, option))
        yes = option in self.WANTED
        answer = (self.DO if yes else self.DONT) if verb == self.WILL else (self.WILL if yes and option != 1 else self.WONT)
        try:
            os.write(self.fd, bytes([self.IAC, answer, option]))
        except OSError:
            pass

    def close(self):
        self._socket.close()


def open_line(port, baud):
    return Far(port) if remote(port) else Line(port, baud)


class Bridge:
    """A virtual serial port for Pat, at the other end the line to the modem.

    Each question in the CRC hostmode carries a bit that changes with every new one; with the same bit as before the modem
    repeats its last answer. So EasyRIG always puts two questions of its own between those of Pat, and Pat notices nothing.
    If Pat then wants its last answer once more, which it often does, the modem does not have it any more, and it comes from here.
    """

    def __init__(self, line, lost, status=lambda **news: None):
        self.line, self._lost, self._asked = line, lost, None
        self._status, self._question, self._answer, self._bit = status, b"", b"", 0  # of Pat, and what has come back
        # _mine: our own questions are under way; _later: what Pat wants meanwhile
        self._calling, self._mine, self._later, self._next, self._top = False, None, b"", 0.0, False
        self._last, self._between = b"", False  # the last answer to Pat, and whether we have asked something since
        self._pty, self._held = os.openpty()  # held until Pat has opened it, without anybody it would count as gone
        tty.setraw(self._held)
        os.set_blocking(self._pty, False)
        self.path, self._loop = os.ttyname(self._held), asyncio.get_running_loop()
        self._out = {self.line.fd: b"", self._pty: b""}
        self._loop.add_reader(self._pty, self._from_pat)
        self._loop.add_reader(self.line.fd, self._from_modem)
        self._clock = asyncio.ensure_future(self._watch())

    def _send(self, fd, data):
        waiting, self._out[fd] = self._out[fd], self._out[fd] + data
        if not waiting:
            self._flush(fd)

    def _flush(self, fd):
        try:
            self._out[fd] = self._out[fd][os.write(fd, self._out[fd]):]
        except BlockingIOError:
            pass
        except OSError:
            self._out[fd] = b""
            if fd == self.line.fd:
                self._broken()
            return
        if self._out[fd]:
            self._loop.add_writer(fd, self._flush, fd)
        else:
            self._loop.remove_writer(fd)

    def _from_pat(self):
        try:
            data = os.read(self._pty, 4096)
        except BlockingIOError:
            return
        except OSError:  # Pat has gone
            self._loop.remove_reader(self._pty)
            return
        if self._held is not None:
            os.close(self._held)
            self._held = None
        if self._mine:
            self._later += data
        else:
            self._pass(data)

    def _pass(self, data):
        if not b"\xaa\xaa".startswith(self._question[:2]) or unframe(self._question):
            self._question = b""  # plain text, or the same once more
        self._question, self._answer = self._question + data, b""
        whole = unframe(self._question)
        if whole:
            bit, word = whole[1] & 0x80, whole[3:]
            if bit == self._bit and self._between:
                self._send(self._pty, self._last)
                return
            self._bit, self._between = bit, False
            if whole[0] == CHANNEL and whole[1] & 1 and word.startswith(b"C "):
                self._calling = True
            elif whole[1] & 1 and word in (b"D", b"DD", b"JHOST0"):
                self._calling = False
        self._asked = self._asked or time.monotonic()
        self._send(self.line.fd, self.line.coded(data))

    def _ask(self):
        """Our own question, the first and the second one; the same again if there was no answer."""
        turn, tries, _, _ = self._mine
        if tries > 2:  # Pat will find out what is wrong
            log.warning("the modem does not tell the speed")
            self._calling = False
            self._done()
            return
        self._mine = [turn, tries + 1, b"", self._loop.call_later(PATIENCE, self._ask)]
        self._send(self.line.fd, self.line.coded(frame(STATUS, 1 | self._bit ^ (0 if turn else 0x80), b"G3")))

    def _answered(self, data):
        self._mine[2] += data
        whole = unframe(self._mine[2])
        if not whole and self._mine[2] != AGAIN:
            return
        self._mine[3].cancel()
        if not whole:
            self._ask()
            return
        if whole[:2] == bytes([STATUS, 7]):
            text = whole[3:]
            self._top = self._top or len(text) > 2 and text[1] & 7 == 4 and text[2] > 9
            news = told(text, self._top)
            if news:
                self._status(**news)
        else:  # an old firmware that does not know this question
            self._calling = False
        if self._mine[0]:
            self._done()
        else:
            self._mine = [1, 0, b"", None]
            self._ask()

    def _done(self):
        self._mine, self._next, later, self._later, self._between = None, time.monotonic() + EVERY, self._later, b"", True
        if later:
            self._pass(later)

    def _from_modem(self):
        try:
            data = self.line.take()
        except BlockingIOError:
            return
        except NoDevice:
            self._broken()
            return
        if self._mine:
            if data:
                self._answered(data)
            return
        self._asked = None
        if data:
            self._send(self._pty, data)
            self._answer += data
            if self._answer == AGAIN:
                self._question = self._answer = b""
            elif unframe(self._answer):
                self._last, self._question, self._answer = self._answer, b"", b""
                if self._calling and time.monotonic() > self._next:
                    self._mine = [0, 0, b"", None]
                    self._ask()

    async def _watch(self):
        """The modem answers everything at once. If it does not, nobody can stop it any more."""
        while True:
            await asyncio.sleep(0.5)
            if self._asked and time.monotonic() - self._asked > DEAF:
                self._broken()
                return

    def _broken(self):
        if self.line:
            self.stop()
            self._lost()

    def stop(self):
        """The line itself stays open."""
        if not self.line:
            return
        self._clock.cancel()
        if self._mine and self._mine[3]:
            self._mine[3].cancel()
        for fd in (self.line.fd, self._pty):
            self._loop.remove_reader(fd)
            self._loop.remove_writer(fd)
        for fd in (self._pty, self._held):
            if fd is not None:
                os.close(fd)
        self.line = None


def _wake(line, tries, most=1.0):
    """ENTER until the prompt comes, like somebody at a terminal. True if it did.

    After switching on, a modem with automatic baud rate waits for ENTER or ESC and measures them. Anything else as the
    first character may make it settle on a wrong baud rate, and then it stays deaf until it is switched off and on.
    """
    said = b""
    for _ in range(tries):
        line.write(b"\r")
        said = (said + line.read(0.4, most))[-400:]
        if b"cmd:" in said:
            line.read(0.2, 0.3)
            return True
    if said:
        log.warning("no prompt, the modem said: %r", said[-120:])
    return False


def _standby(line):
    """From whatever the modem is doing to its prompt, at once and without a word to the other side."""
    # Nobody knows which of the two counters is next, and a wrong one is only answered with the old reply.
    for code in (0x01, 0x81):
        line.write(frame(CHANNEL, code, b"DD"))
        line.read(0.1, 0.3)
    for code in (0x01, 0x81):
        line.write(frame(0, code, b"JHOST0"))
        line.read(0.1, 0.3)
    line.write(b"\r\x1bDD\r")  # ESC, because without it this would be text during a connection
    line.read(0.2, 0.5)
    line.write(b"\r")
    return b"cmd:" in line.read(0.2, 0.8)


def _quieten(line, awake):
    if not awake and _wake(line, 2, 0.4):  # no hostmode; there may still be a connection
        line.write(b"DD\r")
        if b"cmd:" in line.read(0.2, 0.8):
            return True
    return _standby(line) or _standby(line)


def _silence(port, baud, awake):
    line = open_line(port, baud)
    try:
        return _quieten(line, awake)
    finally:
        line.close()


def _probe(port, baud):
    """Find the modem at this port. Nothing is transmitted."""
    # The name of the USB port or of the Bluetooth device, and only this one is reached over the network.
    dragon = port.endswith(":%d" % NET) or re.search(r"PXdragon.*9400", bluetooth.NAMES.get(port[3:], "") if port.startswith(AIR) else port, re.I)
    speeds = [baud] if remote(port) else list(dict.fromkeys([*([2_000_000] if dragon else []), baud, *BAUDS]))
    # First only ENTER, at all baud rates. Then the harder way, in case a program has left the modem in hostmode.
    for speed, rouse in [(s, lambda line, s=s: _wake(line, 4 if s == baud else 2)) for s in speeds] + [(s, _standby) for s in speeds]:
        try:
            line = open_line(port, speed)
        except NoDevice as err:
            if str(err) == "silent" and speed != baud:
                continue  # this adapter cannot do that baud rate
            raise
        try:
            if not rouse(line):
                continue
            line.write(b"VERsion\r")
            text = line.read(0.4, 2)
            names = [n.decode("latin-1").strip() for n in NAMES.findall(text)]
            lines = [" ".join("".join(chr(c) if 32 <= c < 127 else " " for c in part).split()) for part in re.split(rb"[\r\n]+", text)]
            lines = [part for part in lines if part and part.lower() not in ("version", "cmd:")]
            net = {}
            if dragon:
                line.write(b"net ip\r")
                net = {kind.decode().lower(): address.decode() for kind, address in re.findall(rb"\b(w?lan)\s*:\s*(\d+\.\d+\.\d+\.\d+)", line.read(0.4, 2), re.I) if address != b"0.0.0.0"}
            # It pretends to be a PTC-IIpro, for old programs.
            return {"baud": speed, "net": net, "name": MODELS["dr9400"][0] if dragon else max(names, key=len) if names else "", "text": lines[:6]}
        finally:
            line.close()
    raise NoDevice("silent")


async def probe(port, baud):
    return await asyncio.get_running_loop().run_in_executor(None, _probe, port, baud)


async def silence(port, baud, awake=False):
    """True if the modem has answered with its prompt. awake: it was just working, and now every moment counts."""
    try:
        return await asyncio.get_running_loop().run_in_executor(None, _silence, port, baud, awake)
    except (NoDevice, OSError) as err:
        log.error("the modem cannot be silenced: %s", err)
        return False


# -- a terminal for trying the modem -------------------------------------------


class Terminal:
    """The plain line to the modem for the web page: what is typed goes there, what it says comes back."""

    def __init__(self, line):
        self.line, self._said = line, asyncio.Queue()
        self._loop = asyncio.get_running_loop()
        self._loop.add_reader(self.line.fd, self._ready)

    def _ready(self):
        try:
            data = self.line.take()
        except BlockingIOError:
            return
        except NoDevice:
            self._loop.remove_reader(self.line.fd)  # the cable has been pulled
            self._said.put_nowait(b"")
            return
        if data:
            self._said.put_nowait(data)

    async def read(self):
        """The next piece; empty when the modem is gone."""
        return await self._said.get()

    def signals(self):
        """Which lines the modem holds up, for example {"CTS": True, "DSR": False}; empty if this port has none."""
        try:
            bits = struct.unpack("i", fcntl.ioctl(self.line.fd, termios.TIOCMGET, bytes(4)))[0]
        except OSError:
            return {}
        return {name: bool(bits & bit) for name, bit in (("CTS", termios.TIOCM_CTS), ("DSR", termios.TIOCM_DSR))}

    async def write(self, data):
        await self._loop.run_in_executor(None, self.line.write, data)

    async def close(self):
        """Whatever has been started there ends: back to the prompt, off the air."""
        self._loop.remove_reader(self.line.fd)
        try:
            await self.write(b"\r\x1bDD\r")
            await asyncio.sleep(0.2)
        except (NoDevice, OSError):
            pass
        self.line.close()


async def terminal(port, baud):
    return Terminal(await _thread(open_line, port, baud))


# -- after a crash ------------------------------------------------------------


def remember(folder, conf):
    """There is a connection now. Whoever starts EasyRIG again after a crash finds this note."""
    (folder / "pactor-active").write_text(json.dumps({"port": conf["port"], "baud": conf["baud"]}))


def forget(folder):
    (folder / "pactor-active").unlink(missing_ok=True)


_running = []


async def _chase(folder, conf):
    for _ in range(5):
        if await silence(conf["port"], conf["baud"]):
            forget(folder)
            return
        await asyncio.sleep(3)


async def recover(folder):
    note = folder / "pactor-active"
    if note.exists():
        try:
            conf = json.loads(note.read_text())
            log.warning("the last connection was not ended properly, silencing the modem")
            if remote(conf["port"]):  # may take a while or not be there, so nothing waits for it
                _running.append(asyncio.ensure_future(_chase(folder, conf)))
                return
            await silence(conf["port"], conf["baud"])
        except (ValueError, KeyError):
            pass
        forget(folder)
