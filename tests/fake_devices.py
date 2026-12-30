"""A GS-232A rotator and controllers of Ultrabeam and SteppIR at the end of virtual serial lines."""

import base64
import email.policy
import email
import socket
import ssl
import os
import pty
import re
import struct
import threading
import time
import tty
import termios

from easyrig.ultrabeam import Decoder, pack


class Line:
    def __init__(self):
        self.heard = []
        self.master, self._slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(self._slave)
        self.port = os.ttyname(self._slave)
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        os.close(self._slave)

    def _serve(self):
        while True:
            try:
                self.got(os.read(self.master, 512))
            except OSError:
                return


class FakeRotator(Line):
    def __init__(self, kind="A"):
        self.kind, self.speed = kind, None
        self.az, self.to, self.buffer = 90.0, None, b""
        super().__init__()

    def got(self, data):
        self.buffer += data
        while re.search(rb"[\r\n]", self.buffer):
            line, self.buffer = re.split(rb"[\r\n]", self.buffer, maxsplit=1)
            text = line.decode().strip()
            if not text:
                continue
            self.heard.append(text)
            if self.to is not None:
                self.az += max(-40, min(40, self.to - self.az))
            if text == "C2":
                os.write(self.master, (b"AZ=%03d  EL=000\r\n" if self.kind == "B" else b"+0%03d+0000\r\n") % round(self.az))
            elif re.fullmatch("X[1-4]", text):
                self.speed = int(text[1])
            elif text.startswith("W"):
                self.to = float(text[1:4])
            elif text == "S":
                self.to = None


class FakeUltrabeam(Line):
    """Like the old controller it reports only eleven bytes and does not know command 10."""

    def __init__(self):
        self.khz, self.dir, self.since, self.dec = 14200, 0, 0.0, Decoder()
        super().__init__()

    def got(self, data):
        for seq, com, d in self.dec.feed(data):
            result, out = 0, b""
            if com != 1:
                self.heard.append((com, d))
            if com == 1:
                out = struct.pack("<BBBHBBBBBB", 32, 1, 0, self.khz, 0, self.dir, 0, 0, 7 if time.monotonic() - self.since < 0.5 else 0, 14)
            elif com == 2:
                self.since = time.monotonic()  # it goes on telling the last frequency
            elif com == 3:
                self.khz, self.since = d[0] | d[1] << 8, time.monotonic()
                self.dir = d[2]
            else:
                result = 1
            os.write(self.master, pack(seq, result, out))


class FakeRcu06(Line):
    """Twelve bytes, limits of its own (14 to 52 MHz), more bits beside the direction, sometimes slow."""

    def __init__(self):
        self.khz, self.dir, self.since, self.deaf, self.asked, self.dec = 14200, 0, 0.0, 0, set(), Decoder()
        super().__init__()

    def got(self, data):
        for seq, com, d in self.dec.feed(data):
            result, out = 0, b""
            self.asked.add(com)
            if com == 1:
                busy = 5 if time.monotonic() - self.since < 1.5 else 0
                out = bytes([41, 4, 0, self.khz & 255, self.khz >> 8, 0, 0x30 | self.dir, 0, 0, busy, 14, 52, 9, 9])
            elif com == 2:
                self.khz, self.since = 0, time.monotonic()
            elif com == 3:
                self.heard.append(d)
                if self.deaf:
                    self.deaf -= 1
                    continue
                if 14000 <= d[0] | d[1] << 8 <= 52999:
                    self.khz, self.dir, self.since = d[0] | d[1] << 8, d[2], time.monotonic()
                else:
                    result = 2
            elif com == 10:
                out = bytes([0x84, 3, 30, 0])
            os.write(self.master, pack(seq, result, out))


class FakeSteppir(Line):
    """After the description by SteppIR: fixed baud rate, answers in two pieces, commands take effect later."""

    def __init__(self, baud=termios.B4800):
        self.hz, self.dir, self.since, self.invalid = 14_200_000, 0, 0.0, 0.0
        self.track, self.stubborn, self.baud, self.buffer = False, False, baud, b""
        super().__init__()

    def got(self, data):
        if termios.tcgetattr(self._slave)[4] != self.baud:
            self.buffer = b""
            return
        self.buffer += data
        while self.buffer:
            size = 3 if self.buffer[:1] == b"?" else 11
            if len(self.buffer) < size:
                return
            d, self.buffer = self.buffer[:size], self.buffer[size:]
            now = time.monotonic()
            if d == b"?A\r":
                busy = 0xFF if now < self.invalid else 0x3C if now - self.since < 1 else 1
                answer = b"@A\0" + (0 if busy == 0xFF else self.hz // 10).to_bytes(3, "big") + bytes([busy, self.dir | (4 if self.track else 0)]) + b"05\r"
                os.write(self.master, answer[:5])
                time.sleep(0.02)
                os.write(self.master, answer[5:])
                continue
            assert d[:3] == b"@A\0" and d[6] == 0 and d[9:] == b"0\r", d
            self.heard.append(d)
            self.invalid = now + 0.4
            threading.Timer(0.3, self.obey, (d,)).start()

    def obey(self, d):
        what = d[8:9]
        if what == b"R":
            self.track = True
        elif what == b"S":
            self.hz, self.track, self.since = 0, False, time.monotonic()
        elif what == b"1" and self.track and not self.stubborn:
            self.hz, self.dir, self.since = int.from_bytes(d[3:6], "big") * 10, d[7], time.monotonic()


class FakeMail:
    """A small SMTP server with encryption and login; keeps (recipient, text) of every mail."""

    def __init__(self, certs, security):
        self.security, self.mails, self.server, self.port = security, [], None, 0
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(certs.cert, certs.key)

    async def start(self):
        # The TLS layer of asyncio cannot be added later on old Python versions, so this runs in threads.
        listener = socket.create_server(("127.0.0.1", 0))
        self.server, self.port = listener, listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    async def stop(self):
        self.server.close()

    def _accept(self):
        while True:
            try:
                peer, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(peer,), daemon=True).start()

    def _talk(self, peer):
        try:
            safe = self.security == "tls"
            if safe:
                peer = self.tls.wrap_socket(peer, server_side=True)
            lines, login, to = peer.makefile("rb"), False, ""
            say = lambda text: peer.sendall(text.encode() + b"\r\n")
            say("220 test")
            while True:
                line = lines.readline().decode().strip()
                word = line.upper()
                if not line or word == "QUIT":
                    return
                if word.startswith("EHLO"):
                    say("250-test\r\n250 " + ("AUTH PLAIN" if safe else "STARTTLS"))
                elif word == "STARTTLS":
                    say("220 go")
                    peer = self.tls.wrap_socket(peer, server_side=True)
                    lines, safe = peer.makefile("rb"), True
                elif word.startswith("AUTH PLAIN"):
                    login = base64.b64decode(line.split()[2]) == b"\0robot\0mail secret"
                    say("235 ok" if login else "535 no")
                elif word.startswith("RCPT TO"):
                    to = line[line.index("<") + 1:line.index(">")]
                    say("250 ok" if login and safe else "530 login first")
                elif word == "DATA":
                    say("354 go")
                    raw = b""
                    while not raw.endswith(b"\r\n.\r\n"):
                        raw += lines.readline()
                    message = email.message_from_bytes(raw[:-3], policy=email.policy.default)
                    self.files = [(part.get_filename(), part.get_content()) for part in message.iter_attachments()]
                    self.mails.append((to, message.get_body().get_content()))
                    say("250 ok")
                else:
                    say("250 ok")
        except OSError:
            pass
        finally:
            peer.close()


class FakeRtlTcp:
    """An RTL-SDR in the network that hears a carrier on each of the given frequencies."""

    def __init__(self, carriers):
        self.carriers, self.heard, self.tuned = carriers, [], 0
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        try:
            self.server.shutdown(socket.SHUT_RDWR)  # wakes up the thread that waits in accept
        except OSError:
            pass
        self.server.close()

    def _serve(self):
        while True:
            try:
                peer, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._orders, args=(peer,), daemon=True).start()
            threading.Thread(target=self._samples, args=(peer,), daemon=True).start()

    def _orders(self, peer):
        lines = peer.makefile("rb")
        try:
            while True:
                what, value = struct.unpack(">BI", lines.read(5))
                self.heard.append((what, value))
                if what == 1:
                    self.tuned = value
        except (OSError, struct.error):
            pass

    def _samples(self, peer):
        import numpy
        rate, size, begun, count = 2048000, 65536, time.monotonic(), 0
        noise = numpy.random.default_rng(1).normal(0, 1, (size, 2))
        try:
            peer.sendall(b"RTL0" + struct.pack(">II", 5, 29))
            while True:
                n = numpy.arange(count, count + size)
                wave = sum(numpy.exp(2j * numpy.pi * ((f - self.tuned) / rate * n % 1)) for f in self.carriers if abs(f - self.tuned) < rate / 2)
                wave = numpy.zeros(size, complex) + wave * 0.1
                raw = numpy.stack([wave.real, wave.imag], 1) * 127.5 + noise + 127.5
                peer.sendall(raw.clip(0, 255).astype(numpy.uint8).tobytes())
                count += size
                time.sleep(max(0, begun + count / rate - time.monotonic()))
        except OSError:
            pass
