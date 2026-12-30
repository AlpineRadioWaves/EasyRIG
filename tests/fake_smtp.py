"""A mail server on this computer. kind: "tls" (encrypted from the start), "plain" (STARTTLS) or "silent"."""

import socket
import ssl
import threading


class FakeSmtp:
    def __init__(self, kind, cert, login=b"235 ok", offers=b"PLAIN", hangs_up=False):
        self.kind, self.login, self.said, self.offers, self.hangs_up = kind, login, [], offers, hangs_up
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(*cert)
        self.door = socket.create_server(("127.0.0.1", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self.door.close()

    def _run(self):
        while True:
            try:
                line = self.door.accept()[0]
            except OSError:
                return
            threading.Thread(target=self._talk, args=(line,), daemon=True).start()

    def _talk(self, line):
        line.settimeout(8)
        try:
            safe = self.kind == "tls"
            if safe:
                line = self.context.wrap_socket(line, server_side=True)
            if self.kind == "silent":
                line.recv(1000)
                return
            line.sendall(b"220 test\r\n")
            read, data = line.makefile("rb"), False
            while True:
                text = read.readline().strip()
                word = text.upper()[:8]
                if data:
                    data = text != b"."
                    if not data:
                        line.sendall(b"250 ok\r\n")
                    continue
                if not text:
                    return
                self.said.append((safe, text.decode("latin-1")))
                if word.startswith(b"EHLO"):
                    line.sendall(b"250-test\r\n" + (b"250-AUTH " + self.offers + b"\r\n" if safe else b"250-STARTTLS\r\n") + b"250 OK\r\n")
                elif word == b"STARTTLS":
                    line.sendall(b"220 go\r\n")
                    line, safe = self.context.wrap_socket(line, server_side=True), True
                    read = line.makefile("rb")
                elif word.startswith(b"AUTH"):
                    if word.startswith(b"AUTH LOG"):
                        line.sendall(b"334 UGFzc3dvcmQ6\r\n")
                        self.said.append((safe, read.readline().strip().decode("latin-1")))
                    line.sendall(self.login + b"\r\n")
                    if self.hangs_up:
                        return
                elif word == b"DATA":
                    data = True
                    line.sendall(b"354 go\r\n")
                else:
                    line.sendall(b"250 ok\r\n")
        except OSError as err:
            self.said.append((False, repr(err)))
        finally:
            line.close()
