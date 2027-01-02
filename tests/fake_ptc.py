"""A PTC-IIpro at the end of a virtual serial line: prompt, CRC hostmode and a link to somebody.

remote(connected) gets a function to send with and returns what is called with each block of data.
"""

import os
import re
import select
import socket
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
        self.status, self.asked, self.repeated, self.deaf_for = bytes([8, 3, 3, 0]), 0, 0, 0  # status: for G3, None: an old firmware; deaf_for: so many questions without an answer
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
            if word.split()[1:]:
                self.level[word[:4]] = min(2000, int(word.split()[1]))
            self.say(b"\r\n%s TX AUDIO LEVEL (PEAK-TO-PEAK, mV): %d\r\n" % (word[:4].encode(), self.level[word[:4]]))
        if word == "NET IP":
            self.say(b"\r\nlan: 192.168.0.148\r\nwlan: 192.168.0.82\r\n")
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
        if code & 0x80 == self.last:  # the same question again: the last answer, and nothing is done
            self.repeated += 1
        else:
            self.last, self.reply = code & 0x80, self._do(channel, code & 1, text)
        if channel == 254 and self.deaf_for:
            self.deaf_for -= 1
        else:
            self._answer(self.reply)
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
        if channel == 254 and word == "G3":
            self.asked += 1
            return bytes([254, 2]) + b"INVALID COMMAND\0" if self.status is None else bytes([254, 7, len(self.status) - 1]) + self.status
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


class Network:
    """The TCP port of a modem: one caller at a time, either plain or a telnet server."""

    def __init__(self, modem, telnet=False):
        self.modem, self.telnet, self.dead, self.calls, self.doubled = modem, telnet, False, 0, 0  # dead: the radio link to it is broken, nobody is told
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = "127.0.0.1:%d" % self._server.getsockname()[1]
        self._modem = os.open(modem.port, os.O_RDWR | os.O_NOCTTY)
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self._server.close()
        if self._modem is not None:
            os.close(self._modem)
        self._modem = None

    def _serve(self):
        while True:
            try:
                caller, _ = self._server.accept()
            except OSError:
                return
            self.calls += 1
            if self.dead:
                caller.close()
                continue
            if self.telnet:
                caller.sendall(b"\xff\xfb\x03\xff\xfb\x01\xff\xfe\x01\xff\xfd\x00")
            with caller:
                self._talk(caller)

    def _talk(self, caller):
        while True:
            for side in select.select([caller, self._modem], [], [], 0.2)[0]:
                try:
                    data = caller.recv(4096) if side is caller else os.read(self._modem, 4096)
                except OSError:
                    return
                if not data:
                    return
                if self.dead:
                    continue
                if side is caller:
                    if self.telnet:
                        data = re.sub(rb"\xff[\xfb-\xfe].", b"", data, flags=re.S)
                        self.doubled += data.count(b"\xff\xff")
                        data = data.replace(b"\xff\xff", b"\xff")
                    os.write(self._modem, data)
                else:
                    caller.sendall(data.replace(b"\xff", b"\xff\xff") if self.telnet else data)
