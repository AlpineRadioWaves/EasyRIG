"""The spectrum scope of an Icom radio, read from the same serial line that Hamlib uses.

Hamlib talks to a virtual line, everything it says is passed on to the radio and back. Between that the radio
sends its scope: those frames are taken out here, Hamlib never sees them. Command 27 of the CI-V reference.
"""

import asyncio
import logging
import os
import pty
import termios
import time
import tty

log = logging.getLogger("easyrig.civ")
OWN = 0xE1  # our address; Hamlib is E0, so the answers to our commands can be told apart
MOST = 4096
LIFT = 40  # a step is half a dB as in sdr_worker; the radio gives no absolute level, so the noise is put where it usually is


def bcd(number, size):
    """Little endian, two digits in each byte."""
    digits = "%0*d" % (size * 2, number)
    return bytes(int(digits[i:i + 2], 16) for i in range(size * 2 - 2, -1, -2))


def unbcd(data):
    text = "".join("%02x" % b for b in reversed(data))
    if not text.isdigit():
        raise ValueError("bcd")
    return int(text)


def stretch(points, columns):
    """As many values as the picture is wide."""
    last = len(points) - 1
    out = bytearray(columns)
    for i in range(columns):
        at = i * last / (columns - 1)
        k = int(at)
        out[i] = min(255, LIFT + round(points[k] + (points[min(k + 1, last)] - points[k]) * (at - k)))
    return bytes(out)


class Scope:
    """Puts the parts of a line together. Over USB there are about ten, the first one says which part of the band it is."""

    def __init__(self):
        self.window, self.points, self.next = None, b"", 1

    def part(self, data):
        """data: what follows 27 00. Returns (start, span, points) when a line is complete."""
        if len(data) < 3 or data[0]:  # the second receiver has a scope of its own
            return None
        number, total = unbcd(data[1:2]), unbcd(data[2:3])
        if number == 1:
            if len(data) < 15:
                return None
            a, b = unbcd(data[4:9]), unbcd(data[9:14])
            self.window = (a - b, 2 * b) if data[3] == 0 else (a, b - a)  # centre and half the width, or both edges
            self.points, self.next = data[15:], 1
        if number != self.next or not self.window:
            self.window = None  # a part is missing
            return None
        self.next += 1
        if number > 1:
            self.points += data[3:]
        if number < total:
            return None
        window, self.window = self.window, None
        return (*window, self.points) if len(self.points) > 100 and window[1] > 0 else None


class Line:
    """Between the radio and Hamlib. show(start, span, points) is called for every line of the scope."""

    def __init__(self, port, baud, address=0):
        self.radio = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        self.master = self.slave = None
        try:
            tty.setraw(self.radio)
            mode = termios.tcgetattr(self.radio)
            speed = getattr(termios, "B%d" % baud)
            mode[2] = (mode[2] | termios.CLOCAL | termios.CREAD) & ~getattr(termios, "CRTSCTS", 0)
            mode[4] = mode[5] = speed
            termios.tcsetattr(self.radio, termios.TCSANOW, mode)
            self.master, self.slave = pty.openpty()
            tty.setraw(self.slave)
            os.set_blocking(self.master, False)
        except BaseException:
            self.close()
            raise
        self.port, self.address = os.ttyname(self.slave), address
        self.show, self.seen = None, 0.0  # when the last line of the scope came
        self._scope, self._from, self._to = Scope(), b"", b""
        self._out, self._loop = {self.radio: b"", self.master: b""}, asyncio.get_running_loop()
        self._loop.add_reader(self.radio, self._heard)
        self._loop.add_reader(self.master, self._said)

    def close(self):
        for fd in (self.radio, self.master):
            if fd is not None and hasattr(self, "_loop"):
                self._loop.remove_reader(fd)
                self._loop.remove_writer(fd)
        for fd in (self.radio, self.master, self.slave):
            if fd is not None:
                os.close(fd)
        self.radio = self.master = self.slave = None

    def _read(self, fd):
        try:
            data = os.read(fd, MOST)
        except BlockingIOError:
            return b""
        except OSError:
            data = b""
        if not data:  # unplugged; Hamlib gets no more answers and the usual way of connecting again begins
            self._loop.remove_reader(fd)
        return data

    def _write(self, fd, data=b""):
        waiting = self._out[fd] + data
        try:
            waiting = waiting[os.write(fd, waiting):] if waiting else b""
        except BlockingIOError:
            pass
        except OSError:
            waiting = b""
        if len(waiting) > 16 * MOST:
            waiting = b""  # nobody reads it
        if waiting and not self._out[fd]:
            self._loop.add_writer(fd, self._write, fd)
        elif not waiting and self._out[fd]:
            self._loop.remove_writer(fd)
        self._out[fd] = waiting

    def _said(self):
        """Hamlib to the radio."""
        self._to += self._read(self.master)
        end = self._to.rfind(b"\xfd") + 1
        whole, self._to = self._to[:end], self._to[end:]
        if whole:
            if not self.address and len(whole) > 4 and whole[:2] == b"\xfe\xfe":
                self.address = whole[2]
            self._write(self.radio, whole)
        elif len(self._to) > MOST:
            self._to = b""

    def _heard(self):
        """The radio to Hamlib, without what is ours."""
        self._from += self._read(self.radio)
        *frames, self._from = self._from.split(b"\xfd")
        rest = []
        for frame in frames:
            at = frame.rfind(b"\xfe\xfe")
            body = frame[at + 2:] if at >= 0 else b""
            if len(body) > 4 and body[2:4] == b"\x27\x00":
                self._line(body[4:])
            elif body[:1] != bytes([OWN]) and body[1:2] != bytes([OWN]):  # some lines repeat what was sent
                rest.append(frame + b"\xfd")
        if rest:
            self._write(self.master, b"".join(rest))
        if len(self._from) > MOST:
            self._from = b""

    def _line(self, data):
        try:
            line = self._scope.part(data)
        except ValueError:
            return
        if line:
            self.seen = time.monotonic()
            if self.show:
                self.show(*line)

    def tell(self, *data):
        """One command of the scope."""
        if self.radio is not None and self.address:
            self._write(self.radio, b"\xfe\xfe" + bytes([self.address, OWN, 0x27, *data]) + b"\xfd")

    def order(self, span):
        """Send the scope, with the frequency of the radio in the middle."""
        self.tell(0x10, 1)
        self.tell(0x14, 0, 0)
        self.tell(0x15, 0, *bcd(span // 2, 5))
        self.tell(0x11, 1)

    def rest(self):
        """No longer send it; on the radio itself it stays."""
        self.tell(0x11, 0)
