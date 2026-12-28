#!/usr/bin/env python3
"""Does the spectrum of a Yaesu radio arrive from its SCU-LAN10, and does it without the USB cable between the two?

    python3 sculan_test.py              (Windows: py sculan_test.py)

Needs only Python 3.8 or newer, nothing has to be installed. It logs in to the SCU-LAN10, listens for some seconds
and puts what it saw into easyrig-sculan-test.zip: a report, a picture and the raw spectrum. The address, the user name
and the password are not in it. It never transmits and changes nothing at the radio; it only asks for the model, the
frequency and the settings of the scope.

The protocol: https://github.com/CarrierWaveApp/sculan10-protocol (MIT) and the measurements of
https://github.com/PA5DJ/PiSCU-LAN (GPL-3.0). This program is part of EasyRIG, GPL-3.0.
"""

import getpass
import gzip
import io
import locale
import os
import platform
import random
import select
import socket
import struct
import sys
import time
import zipfile
import zlib

CTRL, CAT, AUDIO, SCOPE = 0xFC, 0xFD, 0xFE, 0xFA
PORTS = (CTRL, CAT, AUDIO, SCOPE)
NAMES = {CTRL: "control", CAT: "CAT", AUDIO: "audio", SCOPE: "scope"}
BYE, SETUP, AUTH, ALIVE, INIT, DATA = 0x00, 0x01, 0x03, 0x05, 0x06, 0x07
ANSWER = 0x80
TABLE = bytes((4 * (i // 4) + 6 + (0, 0xFF, 0xFE, 5)[i % 4]) & 0xFF for i in range(8192))
# The same five in every session; the unit does not answer them.
WAKE = [bytes.fromhex(x) for x in ("5a5a0e00000101a0a15e585d595a5b585956", "5a5a0e000001024042bdbbbebab9b8bbbab5", "5a5a0e00000103e0e31c1a1f1b18191a1b14",
                                   "5a5a0e0000010480847b7d787c7f7e7d7c73", "5a5a0e000001052025dadcd9dddedfdcddd2")]
ASK = ("ID;", "FA;", "FB;", "SS05;", "SS06;")  # only questions
MODELS = {"0761": "FTDX10", "0670": "FTDX10", "0681": "FTDX101D", "0682": "FTDX101MP", "0800": "FT-710"}
SPANS = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)  # kHz
ROW = 850
SECONDS = 15

GERMAN = (os.environ.get("LANG") or (locale.getlocale()[0] or "")).lower().startswith(("de", "german"))
TEXTS = {
    "intro": ("Prüft, ob das Spektrum-Scope des Funkgeräts über das SCU-LAN10 ankommt.\nEs wird nicht gesendet und nichts verstellt. Bitte vorher die Yaesu-Software und andere\nProgramme beenden, die das SCU-LAN10 verwenden, und das Funkgerät einschalten.\n",
              "Checks whether the spectrum scope of the radio arrives from the SCU-LAN10.\nNothing is transmitted and nothing is changed. Please close Yaesu's software and all other\nprograms that use the SCU-LAN10 first, and switch on the radio.\n"),
    "host": ("Adresse des SCU-LAN10 [192.168.49.1]: ", "Address of the SCU-LAN10 [192.168.49.1]: "),
    "port": ("Erster UDP-Port [50000]: ", "First UDP port [50000]: "),
    "user": ("Benutzername [defaultuser]: ", "User name [defaultuser]: "),
    "pass": ("Passwort (wird nicht angezeigt) [defaultuser]: ", "Password (not shown) [defaultuser]: "),
    "first": ("\nTest 1: alles angeschlossen wie immer.", "\nTest 1: everything connected as usual."),
    "second": ("\nTest 2: Jetzt bitte NUR das USB-Kabel zwischen Funkgerät und SCU-LAN10 abziehen.\nDas Kabel an der ACC-Buchse und das Netzwerkkabel bleiben. Funkgerät eingeschaltet lassen.\nDann ENTER drücken (oder n und ENTER, um Test 2 auszulassen): ",
               "\nTest 2: Now please unplug ONLY the USB cable between the radio and the SCU-LAN10.\nThe cable at the ACC socket and the network cable stay. Leave the radio switched on.\nThen press ENTER (or n and ENTER to skip test 2): "),
    "wait": ("Warte 10 Sekunden ...", "Waiting 10 seconds ..."),
    "listen": ("Angemeldet, höre %d Sekunden zu ..." % SECONDS, "Logged in, listening for %d seconds ..." % SECONDS),
    "nologin": ("KEINE ANTWORT auf die Anmeldung. Stimmen Adresse, Benutzername und Passwort? Ist ein anderes Programm verbunden?", "NO ANSWER to the login. Are address, user name and password right? Is another program connected?"),
    "yes": ("Das Spektrum kommt an: %.1f Bilder pro Sekunde.", "The spectrum arrives: %.1f lines per second."),
    "empty": ("Es kommen Daten (%.1f pro Sekunde), aber das Spektrum darin ist leer oder steht still.", "Data arrives (%.1f per second), but the spectrum in it is empty or does not move."),
    "no": ("Es kommt KEIN Spektrum an.", "NO spectrum arrives."),
    "done": ("\nFertig. Bitte diese Datei zurückschicken:\n  %s\nDas USB-Kabel nicht vergessen, falls es noch abgezogen ist.", "\nDone. Please send back this file:\n  %s\nDo not forget the USB cable if it is still unplugged."),
}


def say(key, *values):
    text = TEXTS[key][0 if GERMAN else 1]
    print(text % values if values else text, flush=True)


def ask(key, usual, secret=False):
    text = TEXTS[key][0 if GERMAN else 1]
    return (getpass.getpass(text) if secret else input(text)).strip() or usual


# -- packets ----------------------------------------------------------------

def pack(number, channel, kind, body, key=None):
    key = random.randrange(256) if key is None else key
    head = bytes((number & 0xFF, key ^ (number & 0xFF) ^ 0xFC, key ^ channel, key ^ 3, key ^ kind, key, key ^ (len(body) & 0xFF), key ^ 7 ^ (len(body) >> 8)))
    return b"\x5a\x5a" + struct.pack("<H", len(body) + 10) + b"\x00\x01" + head + bytes(b ^ key ^ TABLE[i] for i, b in enumerate(body))


def unpack(data):
    """(kind, body), or None if it is something else."""
    if len(data) < 14 or data[:2] != b"\x5a\x5a":
        return None
    key = data[11]
    size = (data[12] ^ key) | (data[13] ^ key ^ 7) << 8
    if size != len(data) - 14 or size > len(TABLE):
        return None
    mask = TABLE[:size].translate(bytes(i ^ key for i in range(256)))
    return data[10] ^ key, (int.from_bytes(data[14:], "little") ^ int.from_bytes(mask, "little")).to_bytes(size, "little")


class Unit:
    """One session."""

    def __init__(self, host, port):
        self.sockets, self.numbers, self.count, self.session = {}, dict.fromkeys(PORTS, 0), dict.fromkeys(PORTS, 0), None
        self.answers, self.frames, self.turn, self.beat = [], [], 0, None
        for i, channel in enumerate(PORTS):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            s.connect((host, port + i))
            self.sockets[channel] = s

    def send(self, port, channel, kind, body, key=None):
        self.numbers[port] += 1
        try:
            self.sockets[port].send(pack(self.numbers[port], channel, kind, body, key))
        except OSError:
            pass  # nobody there: that shows by the missing answer

    def listen(self, seconds, port=None, kind=None):
        """Collect; returns the body when the wanted answer comes."""
        until = time.monotonic() + seconds
        while True:
            now = time.monotonic()
            if self.beat is not None and now >= self.beat:
                self.beat = now + 1
                for p in PORTS:
                    self.send(p, p, ALIVE, bytes(4))
            if now >= until:
                return None
            for s in select.select(list(self.sockets.values()), [], [], min(until - now, 0.2))[0]:
                here = next(c for c, x in self.sockets.items() if x is s)
                try:
                    got = unpack(s.recv(65536))
                except OSError:
                    continue
                if not got:
                    continue
                self.count[here] += 1
                if here == CAT and got[0] == DATA | ANSWER:
                    self.answers.append(got[1][4:].decode("latin-1").strip("\0"))
                if here == SCOPE and got[0] == DATA | ANSWER:
                    self.frames.append((time.monotonic(), got[1]))
                if here == port and got[0] == kind | ANSWER:
                    return got[1]

    def login(self, user, password):
        for data in WAKE:
            self.numbers[CTRL] += 1
            try:
                self.sockets[CTRL].send(data)
            except OSError:
                pass
        name, word = (x.encode("ascii", "replace")[:32].ljust(33, b"\0") for x in (user, password))
        self.send(CTRL, CTRL, AUTH, b"\x01\x00" + name + word, 0x3A)
        reply = self.listen(4, CTRL, AUTH)
        if not reply or len(reply) < 14:
            return None
        self.session = reply[0]
        return reply

    def open(self):
        """All channels in the order of the original software; the number in a setup names the next channel. Returns what was not answered."""
        sid, silent = bytes((self.session, 0, 0, 0)), []
        for port, channel, kind, more in ((CTRL, CAT, SETUP, b"\x51\xc3\x00\x96\x00\x00"), (CAT, CAT, INIT, b""), (CTRL, AUDIO, SETUP, b"\x52\xc3"), (AUDIO, AUDIO, INIT, b""), (CTRL, SCOPE, SETUP, b"\x53\xc3"), (SCOPE, SCOPE, INIT, b"")):
            self.send(port, channel, kind, sid + more)
            if self.listen(1.5, port, kind) is None:
                silent.append("%s %s" % (NAMES[channel], "setup" if kind == SETUP else "init"))
            self.listen(0.2)
        self.beat = 0
        return silent

    def cat(self, text):
        self.turn += 1
        for _ in range(2):
            self.send(CAT, CAT, DATA, bytes((self.session, 0, 0, 0, self.turn & 0xFF, 0, 0, 0)) + text.encode())

    def close(self):
        self.beat = None
        if self.session is not None:
            self.send(CTRL, CTRL, BYE, bytes((1, self.session)) + bytes(7))
            self.listen(0.3)
        for s in self.sockets.values():
            s.close()


# -- what is in it ------------------------------------------------------------

def whole(body, at):
    return int.from_bytes(body[at:at + 4], "big")


def describe(body):
    """The places that are known, for all models: the report shows which of them make sense."""
    lines = []
    for name, span, middle, left in (("FTDX10", 0xBD6, 0xBE2, 0xBE6), ("FTDX101 MAIN", 3062, 3072, 3076), ("FTDX101 SUB", 3084, 3094, 3098), ("FT-710", 2932, 3040, 3044)):
        code = body[span]
        lines.append("    as %-13s span %s kHz (code %02x), centre %d Hz, left edge %d Hz" % (name + ":", SPANS[code & 15] if code & 15 < 10 else "?", code, whole(body, middle), whole(body, left)))
    return lines


def png(rows):
    """A waterfall in colours: dark blue, purple, yellow. The latest line on top."""
    width = len(rows[0])
    ramp = []
    for i in range(256):
        x = i / 255
        ramp.append(bytes(int(255 * max(0, min(1, v))) for v in (1.7 * x - 0.35, 1.9 * x - 0.8, 0.25 + 1.1 * x if x < 0.5 else 1.35 - 1.1 * x)))
    raw = b"".join(b"\0" + b"".join(ramp[255 - v] for v in row) for row in reversed(rows))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def spread(row):
    ordered = sorted(255 - v for v in row)
    return "lowest %d, middle %d, highest %d" % (ordered[0], ordered[len(ordered) // 2], ordered[-1])


def test(name, host, port, user, password, out):
    """One session; writes its results into the zip file. True if the login worked."""
    report = ["== " + name]
    unit = Unit(host, port)
    try:
        reply = unit.login(user, password)
        if reply is None:
            say("nologin")
            report.append("  no answer to the login")
            return False
        report.append("  login answered: %s" % reply[1:].hex(" "))
        silent = unit.open()
        report.append("  channels without an answer: %s" % (", ".join(silent) or "none"))
        say("listen")
        for text in ASK:
            unit.cat(text)
            unit.listen(0.3)
        begun = time.monotonic()
        unit.frames.clear()
        unit.listen(SECONDS)
        frames, took = unit.frames, time.monotonic() - begun
        report.append("  packets: " + ", ".join("%s %d" % (NAMES[c], unit.count[c]) for c in PORTS))
        seen = list(dict.fromkeys(a for a in unit.answers if not a.startswith("RM")))[:20]
        model = next((MODELS.get(a[2:6], "unknown") for a in seen if a.startswith("ID")), "no answer")
        report.append("  radio: %s; answers: %s" % (model, " ".join(ascii(a) for a in seen) or "none"))
        good = [(at, body) for at, body in frames if len(body) == 4096]
        report.append("  scope: %d lines in %.1f s, sizes %s" % (len(frames), took, sorted({len(b) for _, b in frames})))
        if good:
            bodies = [b for _, b in good]
            gaps = sorted(b[0] - a[0] for a, b in zip(good, good[1:])) or [0]
            report.append("  between two lines: middle %.0f ms, longest %.0f ms" % (1000 * gaps[len(gaps) // 2], 1000 * gaps[-1]))
            moves = len({b[:ROW] for b in bodies}) > len(bodies) // 4 and len(set(bodies[-1][:ROW])) > 3
            for title, at in (("main", 0), ("sub", ROW)):
                report.append("  %s receiver: %s" % (title, spread(bodies[-1][at:at + ROW])))
            report += describe(bodies[-1])
            say("yes" if moves else "empty", len(good) / took)
            mark = name.split()[1].rstrip(":")
            out.writestr("test%s-main.png" % mark, png([b[:ROW] for b in bodies[-400:]]))
            if len(set(bodies[-1][ROW:2 * ROW])) > 3:
                out.writestr("test%s-sub.png" % mark, png([b[ROW:2 * ROW] for b in bodies[-400:]]))
            out.writestr("test%s-raw.gz" % mark, gzip.compress(b"".join(bodies[-250:]), 6))
        else:
            say("no")
        return True
    finally:
        unit.close()
        report.append("")
        out.comment = b"EasyRIG SCU-LAN10 test"
        test.report += report


test.report = []


def main():
    say("intro")
    host, port = ask("host", "192.168.49.1"), int(ask("port", "50000"))
    user, password = ask("user", "defaultuser"), ask("pass", "defaultuser", True)
    memory, path = io.BytesIO(), os.path.join(os.path.expanduser("~"), "easyrig-sculan-test.zip")
    if len(sys.argv) > 1:
        path = sys.argv[1]
    test.report += ["EasyRIG SCU-LAN10 test 1, Python %s, %s" % (platform.python_version(), platform.system()), ""]
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as out:
        say("first")
        if test("Test 1: everything connected", host, port, user, password, out) and ask("second", "").lower() != "n":
            say("wait")
            time.sleep(10)
            test("Test 2: without USB between radio and SCU-LAN10", host, port, user, password, out)
        out.writestr("report.txt", "\n".join(test.report))
    with open(path, "wb") as f:
        f.write(memory.getvalue())
    print("\n" + "\n".join(test.report))
    say("done", path)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print()
    except (OSError, ValueError) as error:
        print("\n%s: %s" % (type(error).__name__, error))
    if platform.system() == "Windows":
        input("ENTER")
