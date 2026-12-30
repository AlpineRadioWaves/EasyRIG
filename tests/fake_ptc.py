"""A PTC-IIpro at the end of a virtual serial line: prompt, CRC hostmode and a link to somebody.

remote(connected) gets a function to send with and returns what is called with each block of data.
"""

import os
import re
import termios
import threading

from easyrig.pactor import CHANNEL, _crc
from fake_devices import Line


class FakeModem(Line):
    BANNER = b"\r\nSCS PTC-IIpro\r\nBIOS: 1.60, Version: 4.0\r\nPACTOR-III LICENSE: OK\r\n"

    def __init__(self, remote=None, fresh=False, only=0):
        self.only = only  # the one baud rate it understands
        self.fresh, self.deaf = fresh, False  # fresh: just switched on, the first character tells the baud rate
        self.host, self.buffer, self.commands, self.linked, self.waiting = False, b"", [], False, b""
        self.remote, self.peer, self.dd, self.last, self.reply, self.echo = remote, None, 0, None, b"", True
        self.level, self.key, self.sent = {"FSKA": 60, "PSKA": 140}, lambda on: None, ""  # sent: the test signal, "1" or "3"
        super().__init__()

    def say(self, data):
        os.write(self.master, data)

    def got(self, data):
        if self.fresh and data:
            self.fresh, self.deaf = False, data[0] not in b"\r\x1b"
            data = data[1:]
            if not self.deaf:
                threading.Timer(0.5, self.say, [self.BANNER + b"\r\ncmd: "]).start()
        if self.deaf or self.only and termios.tcgetattr(self.master)[5] != getattr(termios, "B%d" % self.only):
            return
        self.buffer += data
        while self.buffer:
            if self.host:
                if not self._frame():
                    return
            else:
                line, sep, rest = self.buffer.partition(b"\r")
                if not sep:
                    return
                self.buffer = rest
                self._line(re.sub(rb"[^ -~]", b"", line.split(b"\xaa\xaa")[-1]).decode().strip() if b"\xaa" not in line else "")

    def _line(self, text):
        self.heard.append(text)
        word = text.upper()
        if word == "JHOST4":
            self.host, self.last = True, None
            return
        if word == "DD":
            self._drop()
            self._signal("")
        elif word == "D":
            self._signal("")
        elif word.startswith("U "):
            self._signal(word[2:])
        elif word[:4] in self.level:
            if word[5:]:
                self.level[word[:4]] = min(2000, int(word[5:]))
            self.say(b"\r\n%s TX AUDIO LEVEL (PEAK-TO-PEAK, mV): %d\r\n" % (word[:4].encode(), self.level[word[:4]]))
        if word.startswith("VER"):
            self.say(b"\r" + text.encode() + self.BANNER)
        elif word.startswith("BAD"):
            self.say(b"\r*** ERROR: UNKNOWN COMMAND\r\n")
        self.say(b"\rcmd: ")

    def _signal(self, kind):
        if kind != self.sent:
            self.sent = kind
            self.key(bool(kind))

    def _drop(self):
        self.dd += 1
        self.linked = False
        if self.peer:
            self.peer(None)
            self.peer = None

    def _frame(self):
        start = self.buffer.find(b"\xaa\xaa")
        if start < 0:
            self.buffer = b""
            return False
        body, at = b"", start + 2
        while at < len(self.buffer):
            byte = self.buffer[at]
            if byte == 0xAA:
                if at + 1 >= len(self.buffer):
                    return False
                at += 1
            body += bytes([byte])
            at += 1
            if len(body) >= 3 and len(body) == 3 + body[2] + 1 + 2:
                break
        else:
            return False
        self.buffer = self.buffer[at:]
        if _crc(body[:-2]) != int.from_bytes(body[-2:], "little"):
            self.say(b"\xaa\xaa\xaa\x55")
            return True
        channel, code, text = body[0], body[1], body[3:-2]
        self._answer(self._do(channel, code & 1, text) if (channel, code, text) else b"")
        return True

    def _answer(self, data):
        if data is None:
            return
        data += _crc(data).to_bytes(2, "little")
        self.say(b"\xaa\xaa" + data.replace(b"\xaa", b"\xaa\x00"))

    def _do(self, channel, command, text):
        done = bytes([channel, 0])
        if not command:
            if self.linked and self.peer:
                self.peer(text)
            return done
        word = text.decode("latin-1")
        if word not in ("G", "L"):
            self.commands.append(word)
        if word == "JHOST0":
            self.host = False
            self.say(b"\rcmd: ")
            return None
        if word == "L":
            state = 4 if self.linked else 0
            return bytes([channel, 1]) + b"0 0 0 0 0 %d\0" % state
        if word == "G" and channel == 255:
            return bytes([255, 1]) + (bytes([CHANNEL + 1]) if self.waiting else b"") + b"\0"
        if word == "G":
            block, self.waiting = self.waiting[:256], self.waiting[256:]
            return bytes([channel, 7, len(block) - 1]) + block if block else done
        if word.startswith("C "):
            def deliver(data):
                self.waiting += data

            def link():
                if self.remote:
                    self.peer = self.remote(deliver, self._gone)
                    self.linked = True
            threading.Timer(1.2, link).start()
        elif word in ("D", "DD"):
            self._drop()
            self.dd -= word == "D"
        return done

    def _gone(self):
        self.linked = False
