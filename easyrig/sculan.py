"""The spectrum of a Yaesu FTDX10, FTDX101 or FT-710 from its network unit SCU-LAN10.

The unit gets the spectrum through the cable at the ACC socket of the radio. The USB cable of the radio stays at the
computer of EasyRIG, for control and sound. Nothing is transmitted here and no sound is sent.

After https://github.com/CarrierWaveApp/sculan10-protocol (MIT), the measurements of https://github.com/PA5DJ/PiSCU-LAN
(GPL-3.0) and a FTDX101D that was tried with tools/sculan_test.py.
"""

import asyncio
import random
import re
import struct
import time

CTRL, CAT, AUDIO, SCOPE = PORTS = 0xFC, 0xFD, 0xFE, 0xFA
BYE, SETUP, AUTH, ALIVE, INIT, DATA, ANSWER = 0x00, 0x01, 0x03, 0x05, 0x06, 0x07, 0x80
TABLE = bytes((4 * (i // 4) + 6 + (0, 0xFF, 0xFE, 5)[i % 4]) & 0xFF for i in range(8192))
# The same five in every session; the unit does not answer them.
WAKE = [bytes.fromhex(x) for x in ("5a5a0e00000101a0a15e585d595a5b585956", "5a5a0e000001024042bdbbbebab9b8bbbab5", "5a5a0e00000103e0e31c1a1f1b18191a1b14",
                                   "5a5a0e0000010480847b7d787c7f7e7d7c73", "5a5a0e000001052025dadcd9dddedfdcddd2")]
SIZE, ROW, EDGE = 4096, 850, 29  # of a picture; points of a receiver, and how many at each end lie outside the span
SPANS = [1_000, 2_000, 5_000, 10_000, 20_000, 50_000, 100_000, 200_000, 500_000, 1_000_000]
MODES = ("center", "cursor", "fix")
# Where a picture has its span and mode, the frequency in the middle and the one at the left edge. By the number the radio
# answers to ID; for each receiver.
LAYOUTS = {"0761": ((0, 0xBD6, 0xBE2, 0xBE6),), "0681": ((0, 3062, 3072, 3076), (ROW, 3084, 3094, 3098)), "0800": ((0, 2932, 3040, 3044),)}
LAYOUTS["0682"] = LAYOUTS["0681"]
MODEL = {1042: "0761", 1040: "0681", 1044: "0682", 1049: "0800"}  # the numbers of Hamlib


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


def mode_of(setting):
    """From the third character of the answer to SS06;: 0 to 2 in three dimensions, 3 to B as a waterfall in three sizes."""
    n = int(setting, 16)
    return MODES[n if n < 3 else (n - 3) // 3]


def setting_for(mode, before):
    """The other way round. The look the operator has chosen at the radio stays."""
    n, m = int(before, 16), MODES.index(mode)
    return "%X" % (m if n < 3 else 3 + 3 * m + (n - 3) % 3)


def picture(body, layout, mode=""):
    """(first Hz, span, points, mode) of one receiver, or None. mode: as the radio told it, that counts more than the picture."""
    at, span, middle, left = layout
    hz = lambda where: int.from_bytes(body[where:where + 4], "big")
    if len(body) != SIZE or body[span] & 15 >= len(SPANS):
        return None
    wide = SPANS[body[span] & 15]
    if not mode:  # the FTDX101 says 4 in the middle where the FTDX10 says 0
        high = body[span] >> 4
        mode = MODES[min(2, high // 4)] if layout[1] in (0xBD6, 2932) else "center" if high in (0, 3, 4, 5) else "fix" if high >= 8 else "cursor"
    start = hz(middle) - wide // 2 if mode == "center" else hz(left)
    if not 30_000 <= start + wide // 2 <= 75_000_000:
        return None
    return start, wide, bytes(255 - v for v in body[at + EDGE:at + ROW - EDGE]), mode


class Steady:
    """The pictures of a FT-710. It writes span and mode while the picture is on its way, so a new place counts when two in a
    row say the same, and while it transmits it says nothing useful about them."""

    def __init__(self):
        self.place = self._next = None

    def picture(self, body):
        found = picture(body, LAYOUTS["0800"][0])
        if not found:
            return None
        start, span, points, mode = found
        place, before, sends = (start, span, mode), self._next, body[2922] & 0x80
        if not sends or not self.place:
            self._next = place
            if place == before:
                self.place = place
        return self.place and (*self.place[:2], points, self.place[2])


class Unit:
    """One session. show(body) gets every picture."""

    def __init__(self, show):
        self.show, self.ways, self.numbers, self.session = show, {}, dict.fromkeys(PORTS, 0), None
        self.waiting, self.answers, self.seen, self.turn, self._beat = {}, {}, 0.0, 0, None

    def _send(self, port, channel, kind, body, key=None):
        self.numbers[port] += 1
        self.ways[port].sendto(pack(self.numbers[port], channel, kind, body, key))

    def got(self, port, data):
        if port == AUDIO:
            return  # the sound comes from the USB cable
        found = unpack(data)
        if not found or not found[0] & ANSWER:
            return
        kind, body = found[0] & ~ANSWER, found[1]
        wanted = self.waiting.pop((port, kind), None)
        if wanted and not wanted.done():
            wanted.set_result(body)
        if port == SCOPE and kind == DATA and len(body) == SIZE:
            self.seen = time.monotonic()
            self.show(body)
        elif port == CAT and kind == DATA:  # only if the USB cable is at the unit
            for text in re.findall(r"[A-Z]{2}[0-9A-F]{1,9}(?=;)", body[4:].decode("latin-1")):
                self.answers[text[:2] if text[:2] != "SS" else text[:4]] = (time.monotonic(), text)

    async def _ask(self, port, channel, kind, body, seconds, key=None):
        self.waiting[port, kind] = answer = asyncio.get_running_loop().create_future()
        self._send(port, channel, kind, body, key)
        try:
            return await asyncio.wait_for(answer, seconds)
        except asyncio.TimeoutError:
            return None

    async def open(self, host, port, user, password):
        """Raises RuntimeError with a word for the page."""
        loop = asyncio.get_running_loop()
        try:
            for i, channel in enumerate(PORTS):
                self.ways[channel], _ = await asyncio.wait_for(loop.create_datagram_endpoint(lambda c=channel: _Port(self, c), remote_addr=(host, port + i)), 8)
        except (OSError, asyncio.TimeoutError):
            raise RuntimeError("sdr_lan") from None
        for data in WAKE:
            self.numbers[CTRL] += 1
            self.ways[CTRL].sendto(data)
        name, word = (x.encode("ascii", "replace")[:32].ljust(33, b"\0") for x in (user, password))
        reply = None
        for _ in range(2):
            reply = reply or await self._ask(CTRL, CTRL, AUTH, b"\x01\x00" + name + word, 3, 0x3A)
        if not reply or len(reply) < 14 or any(reply[4:8]):
            raise RuntimeError("sdr_lan")  # a wrong password is not answered either
        self.session = reply[:4]
        # In the order of the original software; the number in a setup names the next channel.
        for where, channel, kind, more in ((CTRL, CAT, SETUP, b"\x51\xc3\x00\x96\x00\x00"), (CAT, CAT, INIT, b""), (CTRL, AUDIO, SETUP, b"\x52\xc3"), (AUDIO, AUDIO, INIT, b""), (CTRL, SCOPE, SETUP, b"\x53\xc3"), (SCOPE, SCOPE, INIT, b"")):
            await self._ask(where, channel, kind, self.session + more, 0.3 if where == AUDIO else 1.5)
            await asyncio.sleep(0.05)
        self.seen = time.monotonic()
        self._beat = asyncio.ensure_future(self._alive())

    async def _alive(self):
        while True:
            for port in PORTS:
                self._send(port, port, ALIVE, bytes(4))
            await asyncio.sleep(1)

    def ask(self, *commands):
        """Only questions. The answers are in self.answers a moment later."""
        for text in commands:
            self.turn = self.turn + 1 & 0xFFFF
            for _ in range(2):  # as the original does it, a packet may get lost
                self._send(CAT, CAT, DATA, self.session + struct.pack("<HH", self.turn, 0) + text.encode())

    def told(self, what, seconds=6):
        at, text = self.answers.get(what, (0, ""))
        return text if at and time.monotonic() - at < seconds else ""

    def close(self):
        if self._beat:
            self._beat.cancel()
        if self.session and CTRL in self.ways:
            self._send(CTRL, CTRL, BYE, b"\x01" + self.session[:1] + bytes(7))  # else the next one has to wait
        for way in self.ways.values():
            way.close()
        self.ways = {}


class _Port(asyncio.DatagramProtocol):
    def __init__(self, unit, channel):
        self.unit, self.channel = unit, channel

    def datagram_received(self, data, home):
        self.unit.got(self.channel, data)

    def error_received(self, err):
        pass  # nobody there: that shows by the missing answer


def check_settings(raw, old):
    """Address and login of the unit. A stored password only goes to the unit it was entered for."""
    host, user = str(raw.get("host") or "").strip(), str(raw.get("user") or "").strip()
    port = int(raw.get("port") or 50000)
    if host and not re.fullmatch(r"[A-Za-z0-9.-]{1,200}", host) or not 0 < port < 65533 or len(user) > 32 or not user.isascii():
        raise ValueError("invalid")
    word = str(raw.get("password") or "")
    if len(word) > 32 or not word.isascii():
        raise ValueError("invalid")
    return {"host": host, "port": port, "user": user, "password": word or (old["password"] if (host, user) == (old["host"], old["user"]) else "")}
