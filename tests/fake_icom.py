"""An IC-7300 at the end of a virtual serial line: answers CI-V commands and sends its spectrum scope."""

import os
import pty
import threading
import time
import tty

OK, BAD = b"\xfb", b"\xfa"
POINTS, PART = 475, 50
CARRIER = 14205000


def bcd(number, size):
    """Little endian, two digits in each byte."""
    digits = "%0*d" % (size * 2, number)
    return bytes(int(digits[i:i + 2], 16) for i in range(size * 2 - 2, -1, -2))


def number(data):
    return int("".join("%02x" % b for b in reversed(data)) or 0)


class FakeIcom:
    def __init__(self, address=0x94, scope=True):
        self.address, self.scope = address, scope  # scope: does the port pass on the spectrum at all?
        self.freq, self.other, self.mode, self.ptt = 14200000, 7100000, 1, 0
        self.half, self.shown, self.output, self.centre = 25000, False, False, False
        self.levels, self.funcs, self.heard, self.buffer = {}, {}, [], b""
        self.master, slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(slave)
        self.slave, self.port, self.lock, self.alive = slave, os.ttyname(slave), threading.Lock(), True
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._stream, daemon=True).start()

    def close(self):
        self.alive = False
        os.close(self.slave)

    def _write(self, to, body):
        with self.lock:
            os.write(self.master, b"\xfe\xfe" + bytes([to, self.address]) + body + b"\xfd")

    def _serve(self):
        while self.alive:
            try:
                self.buffer += os.read(self.master, 512)
            except OSError:
                return
            while b"\xfd" in self.buffer:
                frame, self.buffer = self.buffer.split(b"\xfd", 1)
                frame = frame[frame.rfind(b"\xfe\xfe") + 2:]
                if len(frame) > 2 and frame[0] == self.address:
                    self.heard.append(frame[2:].hex())
                    self._write(frame[1], self._answer(frame[2], frame[3:]))

    def _answer(self, command, data):
        head = bytes([command])
        if command == 0x03:
            return head + bcd(self.freq, 5)
        if command in (0x00, 0x05):
            self.freq = number(data)
            return OK
        if command == 0x04:
            return head + bytes([self.mode, 1])
        if command == 0x06:
            self.mode = data[0]
            return OK
        if command == 0x25 and data:
            if len(data) > 1:
                setattr(self, "other" if data[0] else "freq", number(data[1:]))
                return OK
            return head + data + bcd(self.other if data[0] else self.freq, 5)
        if command == 0x26 and data:
            if len(data) > 1:
                self.mode = data[1]
                return OK
            return head + data + bytes([self.mode, 0, 1])
        if command == 0x19:
            return head + b"\x00" + bytes([self.address])
        if command == 0x1C and data[:1] == b"\x00":
            if len(data) > 1:
                self.ptt = data[1]
                return OK
            return head + b"\x00" + bytes([self.ptt])
        if command == 0x0F:
            return head + b"\x00" if not data else OK
        if command == 0x14 and data:
            if len(data) > 1:
                self.levels[data[0]] = data[1:]
                return OK
            return head + data + self.levels.get(data[0], b"\x01\x28")
        if command == 0x15 and data:
            return head + data + (b"\x01\x20" if data[0] == 2 else b"\x00\x00")
        if command == 0x16 and data:
            if len(data) > 1:
                self.funcs[data[0]] = data[1:]
                return OK
            return head + data + self.funcs.get(data[0], b"\x00")
        if command == 0x1A and data[:1] == b"\x03":
            return head + b"\x03\x31" if len(data) == 1 else OK
        if command == 0x27 and data:
            return self._scope(head, data)
        if command == 0x07:
            return OK
        return BAD

    def _scope(self, head, data):
        what, value = data[0], data[1:]
        if what == 0x10 and value:
            self.shown = bool(value[0])
        elif what == 0x11 and value:
            self.output = bool(value[0])
        elif what == 0x14 and len(value) > 1:
            self.centre = value[1] == 0
        elif what == 0x15 and len(value) > 1:
            self.half = number(value[1:])
        else:
            return head + data + b"\x00"
        return OK

    def _stream(self):
        """In eleven parts as over USB: first the frequencies, then the points. A carrier on 14.205 MHz above the noise."""
        while self.alive:
            time.sleep(0.05)
            if not (self.scope and self.shown and self.output):
                continue
            at = (CARRIER - self.freq + self.half) / (2 * self.half) * POINTS
            line = bytes(140 if abs(i - at) < 1.5 else 20 + i % 5 for i in range(POINTS))
            total = 1 + -(-POINTS // PART)
            try:
                self._write(0xE0, bytes([0x27, 0, 0, 1, int(str(total), 16), 0]) + bcd(self.freq, 5) + bcd(self.half, 5) + b"\x00")
                for i in range(total - 1):
                    self._write(0xE0, bytes([0x27, 0, 0, int(str(i + 2), 16), int(str(total), 16)]) + line[i * PART:(i + 1) * PART])
            except OSError:
                return
