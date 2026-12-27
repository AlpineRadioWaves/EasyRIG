"""A GS-232A rotator and an UltraBeam RCU-01 at the end of virtual serial lines."""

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
    def __init__(self):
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
                os.write(self.master, b"+0%03d+0000\r\n" % round(self.az))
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
                self.khz, self.since = 0, time.monotonic()
            elif com == 3:
                self.khz, self.since = d[0] | d[1] << 8, time.monotonic()
                self.dir = d[2]
            else:
                result = 1
            os.write(self.master, pack(seq, result, out))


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
                    self.mails.append((to, email.message_from_bytes(raw[:-3], policy=email.policy.default).get_content()))
                    say("250 ok")
                else:
                    say("250 ok")
        except OSError:
            pass
        finally:
            peer.close()
