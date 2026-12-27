"""For programs that want to transmit: looks like the rigctld of Hamlib, but there is only one thing to do."""

import asyncio

# What Hamlib wants to know from another rigctld before it asks that to transmit.
DUMP = "0\n2\n0\n0 0 0 0 0 0 0\n0 0 0 0 0 0 0\n0 0\n0 0\n0\n0\n0\n0\n\n\n" + "0x0\n" * 5 + "0x0"


class Keying:
    def __init__(self, rig, key):
        """key(on): coroutine that says whether the radio did it."""
        self.rig, self.key, self.port, self._server, self._writers = rig, key, 0, None, set()

    async def start(self):
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    def stop(self):
        if self._server:
            self._server.close()
        for writer in list(self._writers):
            writer.close()

    async def _serve(self, reader, writer):
        used = False
        self._writers.add(writer)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                word, *rest = line.decode("latin-1").strip().lstrip("\\").split() or [""]
                answer = "RPRT 0"
                if word == "T":
                    on = rest[-1:] not in (["0"], [])
                    used = used or on
                    answer = "RPRT 0" if await self.key(on) else "RPRT -9"
                else:
                    keyed, freq = str(int(self.rig.keyed)), str(self.rig.state["freq"])
                    answer = {"dump_state": DUMP, "chk_vfo": "0", "get_powerstat": "1", "t": keyed, "get_ptt": keyed, "v": "VFOA", "get_vfo": "VFOA",
                              "f": freq, "get_freq": freq, "m": "FM\n15000", "get_mode": "FM\n15000"}.get(word, answer)
                writer.write(answer.encode() + b"\n")
                await writer.drain()
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            self._writers.discard(writer)
            if used:
                await self.key(False)  # whoever is gone cannot say that any more
            writer.close()
