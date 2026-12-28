"""A SCU-LAN10 for the tests: login, channels, a few CAT answers and a moving spectrum."""

import asyncio
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("sculan_test", Path(__file__).parent.parent / "tools" / "sculan_test.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class FakeScuLan:
    def __init__(self, scope=True, password="defaultuser"):
        self.scope, self.password, self.sent, self.cat, self.kinds, self.homes, self.turn = scope, password, 0, [], [], {}, 0

    async def start(self):
        """Four ports in a row; returns the first."""
        loop = asyncio.get_running_loop()
        for base in range(50200, 59000, 10):
            self.ways = {}
            try:
                for i, channel in enumerate(tool.PORTS):
                    self.ways[channel] = (await loop.create_datagram_endpoint(lambda c=channel: Port(self, c), local_addr=("127.0.0.1", base + i)))[0]
            except OSError:
                self.close()
                continue
            self.task = asyncio.ensure_future(self.stream())
            return base

    def close(self):
        for way in self.ways.values():
            way.close()

    async def stop(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        self.close()

    def say(self, port, channel, kind, body):
        self.turn += 1
        self.ways[port].sendto(tool.pack(self.turn, channel, kind | tool.ANSWER, body), self.homes[port])

    def got(self, port, home, kind, body, data):
        self.homes[port] = home
        channel = data[8] ^ data[11]
        self.kinds.append((tool.NAMES[port], tool.NAMES[channel], kind))
        if kind == tool.AUTH and body[2:35].strip(b"\0") == b"defaultuser" and body[35:].strip(b"\0") == self.password.encode():
            self.say(port, channel, kind, bytes([7]) + bytes(8) + bytes.fromhex("0125013fea"))
        elif kind in (tool.SETUP, tool.INIT) and body[0] == 7:
            self.say(port, channel, kind, bytes(4))
            self.open = kind == tool.INIT and port == tool.SCOPE
        elif kind == tool.DATA and port == tool.CAT:
            text = body[8:].decode()
            self.cat.append(text)
            answer = {"ID;": "ID0761;", "FA;": "FA014205000;", "SS05;": "SS0560000;"}.get(text, "?;")
            self.say(port, channel, kind, bytes(4) + answer.encode())
        elif kind == tool.BYE:
            self.open = False

    async def stream(self):
        self.open = False
        while True:
            await asyncio.sleep(0.04)
            if self.open and self.scope:
                self.sent += 1
                body = bytearray(4096)
                body[:850] = bytes(200 + (i * 7 + self.sent * 3) % 20 for i in range(850))
                body[425 + self.sent % 5] = 10
                body[0xBD6] = 6
                for at, hz in ((0xBE2, 14205000), (0xBE6, 14155000)):
                    body[at:at + 4] = hz.to_bytes(4, "big")
                self.say(tool.SCOPE, tool.SCOPE, tool.DATA, bytes(body))


class Port(asyncio.DatagramProtocol):
    def __init__(self, unit, channel):
        self.unit, self.channel = unit, channel

    def datagram_received(self, data, home):
        found = tool.unpack(data)
        if found:
            self.unit.got(self.channel, home, *found, data)
