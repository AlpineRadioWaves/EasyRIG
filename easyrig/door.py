"""The way in for the browsers, in place of the one of aiohttp: which certificate somebody gets can depend on where he comes from.

Whoever types an address instead of a name does not say so in the greeting of TLS. At home the certificate of EasyRIG with the local
addresses is the right one, and from the internet that for the public address.
"""

import asyncio
import logging
import socket
import ssl

log = logging.getLogger("easyrig.door")
GREETING = 20  # seconds


class Door:
    def __init__(self, server, port, context):
        """server: makes the protocol of a connection. context(address): the SSLContext for it."""
        self.server, self.port, self.context = server, port, context
        self._socks, self._tasks, self._greeting = [], [], set()

    def open(self):
        """On every address, as aiohttp does it. Raises OSError if the port is in use."""
        for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
            try:
                sock = socket.socket(family, socket.SOCK_STREAM)
            except OSError:
                continue  # no IPv6 on this computer
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if family == socket.AF_INET6:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                sock.bind((host, self.port))
                sock.listen(128)
                sock.setblocking(False)
            except OSError:
                sock.close()
                if family == socket.AF_INET6 and self._socks:
                    continue
                self.close()
                raise
            self._socks.append(sock)
        self._tasks = [asyncio.ensure_future(self._accept(s)) for s in self._socks]

    async def _accept(self, sock):
        loop = asyncio.get_running_loop()
        while True:
            try:
                conn, address = await loop.sock_accept(sock)
            except OSError as err:  # too many open files, or somebody has hung up already
                log.warning("accept: %s", err)
                await asyncio.sleep(0.5)
                continue
            task = asyncio.ensure_future(self._greet(loop, conn, address[0]))
            self._greeting.add(task)
            task.add_done_callback(self._greeting.discard)

    async def _greet(self, loop, conn, address):
        try:
            conn.setblocking(False)
            await loop.connect_accepted_socket(self.server, conn, ssl=self.context(address), ssl_handshake_timeout=GREETING)
        except (OSError, ssl.SSLError, asyncio.TimeoutError) as err:  # a browser that does not trust the certificate, a scanner, ...
            log.debug("%s: %s", address, err)
            conn.close()

    def close(self):
        for task in [*self._tasks, *self._greeting]:
            task.cancel()
        for sock in self._socks:
            sock.close()
        self._socks, self._tasks = [], []
