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
import struct
import sys
import termios
import time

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
NAMES = re.compile(rb"PTC-?\s?(?:III|II)\w*|P[4X]\s?dragon[^\r\n]{0,20}|DR-?\d{4}|SCS[^\r\n]{0,30}", re.I)


def limits(model):
    return LIMITS.get(model, (30, 3000))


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
    return {"enabled": bool(raw.get("enabled")), "model": model, "port": valid_port(raw.get("port")), "baud": number("baud", 2400, 3_000_000, MODELS[model][2] if model else 57600),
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
        """Also after a normal end: Pat may have gone in the middle of something."""
        quiet = await silence(self.conf["port"], self.conf["baud"], True) or await silence(self.conf["port"], self.conf["baud"], True)
        forget(self.folder)
        return quiet


# -- frames of the CRC hostmode, which Pat uses -------------------------------


def frame(channel, code, text):
    data = bytes([channel, code, len(text) - 1]) + text
    data += struct.pack("<H", _crc(data))
    return b"\xaa\xaa" + data.replace(b"\xaa", b"\xaa\x00")


def _crc(data):
    """CRC-16 as in X.25, the lowest bit first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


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

    def write(self, data):
        until = time.monotonic() + 2
        while data:
            if time.monotonic() > until or not select.select([], [self.fd], [], 1)[1]:
                raise NoDevice("silent")
            data = data[os.write(self.fd, data):]

    def read(self, quiet=0.3, most=1.5):
        """Everything that comes until it has been quiet for a while."""
        found, until = b"", time.monotonic() + most
        while time.monotonic() < until and select.select([self.fd], [], [], min(quiet if found else most, max(0, until - time.monotonic())))[0]:
            data = os.read(self.fd, 4096)
            if not data:
                raise NoDevice("cable")
            found += data
        return found

    def close(self):
        os.close(self.fd)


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


def _silence(port, baud, awake):
    line = Line(port, baud)
    try:
        if not awake and _wake(line, 2, 0.4):  # no hostmode; there may still be a connection
            line.write(b"DD\r")
            if b"cmd:" in line.read(0.2, 0.8):
                return True
        return _standby(line) or _standby(line)
    finally:
        line.close()


def _probe(port, baud):
    """Find the modem at this port. Nothing is transmitted."""
    dragon = re.search(r"PXdragon.?9400", port, re.I)  # the name of the USB port
    speeds = list(dict.fromkeys([*([2_000_000] if dragon else []), baud, *BAUDS]))
    # First only ENTER, at all baud rates. Then the harder way, in case a program has left the modem in hostmode.
    for speed, rouse in [(s, lambda line, s=s: _wake(line, 4 if s == baud else 2)) for s in speeds] + [(s, _standby) for s in speeds]:
        try:
            line = Line(port, speed)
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
            # It pretends to be a PTC-IIpro, for old programs.
            return {"baud": speed, "name": MODELS["dr9400"][0] if dragon else max(names, key=len) if names else "", "text": lines[:6]}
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

    def __init__(self, port, baud):
        self.line, self._said = Line(port, baud), asyncio.Queue()
        self._loop = asyncio.get_running_loop()
        self._loop.add_reader(self.line.fd, self._ready)

    def _ready(self):
        try:
            data = os.read(self.line.fd, 4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._loop.remove_reader(self.line.fd)  # the cable has been pulled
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


# -- after a crash ------------------------------------------------------------


def remember(folder, conf):
    """There is a connection now. Whoever starts EasyRIG again after a crash finds this note."""
    (folder / "pactor-active").write_text(json.dumps({"port": conf["port"], "baud": conf["baud"]}))


def forget(folder):
    (folder / "pactor-active").unlink(missing_ok=True)


async def recover(folder):
    note = folder / "pactor-active"
    if note.exists():
        try:
            conf = json.loads(note.read_text())
            log.warning("the last connection was not ended properly, silencing the modem")
            await silence(conf["port"], conf["baud"])
        except (ValueError, KeyError):
            pass
        forget(folder)
