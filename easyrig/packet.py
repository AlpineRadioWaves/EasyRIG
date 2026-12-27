"""Packet radio over the sound card, with the program Direwolf (https://github.com/wb2osz/direwolf, GPL).

Direwolf is the modem and keeps the AX.25 connection, Pat talks to it. It never gets hold of the
radio: the received sound comes from EasyRIG, and to transmit it has to ask here, where the same
protections apply as for a voice.
"""

import array
import asyncio
import logging
import os
import random
import re
import shutil
import socket
import time

from .audio import RATE, Output
from .device import NoDevice
from .tasks import end

log = logging.getLogger("easyrig.packet")
# baud -> modes of the radio, half the width on the air, centre of the tones, longest packet, packets at a time
SPEEDS = {1200: (("PKTFM", "FM"), 6500, 0, 128, 4), 300: (("PKTUSB", "USB"), 250, 1700, 64, 2)}
VIA = r"[A-Z0-9]{3,6}(-\d{1,2})?"
# What Hamlib wants to know from another rigctld before it asks that to transmit.
DUMP = "0\n2\n0\n0 0 0 0 0 0 0\n0 0 0 0 0 0 0\n0 0\n0 0\n0\n0\n0\n0\n\n\n" + "0x0\n" * 6


def check_settings(raw):
    def number(key, low, high, usual):
        value = int(raw.get(key) or usual)
        if not low <= value <= high:
            raise ValueError("invalid")
        return value

    speed = number("speed", 300, 1200, 1200)
    if speed not in SPEEDS:
        raise ValueError("invalid")
    return {"enabled": bool(raw.get("enabled")), "speed": speed, "level": number("level", 1, 100, 25), "delay": number("delay", 100, 1000, 300)}


def free_port():
    """Direwolf takes no higher one than 49151, which is where the usual free ones begin."""
    for _ in range(100):
        port = random.randrange(20_000, 32_000)
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass
    raise NoDevice("direwolf")


def program():
    return shutil.which("direwolf")


class Modem:
    """The modem for one connection."""

    def __init__(self, conf, call, folder, audio, tx, rig, heard, fail):
        """heard(call, level): somebody has been received. fail(why): it cannot go on."""
        self.conf, self.call, self.folder, self.audio, self.tx, self.rig, self.heard, self.fail = conf, call, folder, audio, tx, rig, heard, fail
        self.modes, self.half, self.tone, self.length, self.most = SPEEDS[conf["speed"]]
        self.width, self.gain = 2400 if self.tone else 0, conf["level"] / 100
        self._server = self._process = self._tones = self._output = None
        self._tasks, self._seen, self._used, self.port, self._over = [], {}, 0, 0, False

    async def check(self):
        if not program():
            raise NoDevice("direwolf")
        if not self.audio.device:
            raise NoDevice("sound")
        try:  # nothing to play, but this shows whether it could
            card = Output(False, self.audio.device)
            await card.start(b"")
            if not await card.finish():
                raise NoDevice("sound")
        except OSError:
            raise NoDevice("sound")

    def pat(self, work):
        return {"ax25": {"engine": "agwpe"}, "agwpe": {"addr": "127.0.0.1:%d" % self.port, "radio_port": 0}}

    # -- Direwolf ---------------------------------------------------------

    def script(self, keying):
        lines = ["ADEVICE stdin easyrig", "ARATE %d" % RATE, "ACHANNELS 1", "CHANNEL 0", "MYCALL " + self.call, "MODEM %d" % self.conf["speed"],
                 "PTT RIG 2 127.0.0.1:%d" % keying, "TXDELAY %d" % (self.conf["delay"] // 10), "TXTAIL 5", "AGWPORT %d" % self.port, "KISSPORT 0",
                 "MAXV22 0", "PACLEN %d" % self.length, "MAXFRAME %d" % self.most]  # short, so that the frequency is free again after some seconds
        return "\n".join(lines) + "\n"

    def sound(self):
        """An output for ALSA that hands everything to us. Direwolf waits by itself as long as playing it takes."""
        return 'pcm.easyrig { type plug slave { pcm { type file slave.pcm "null" file "%s" format "raw" } format S16_LE rate %d channels 1 } }\n' % (self.folder / "tones", RATE)

    async def begin(self):
        self._server = await asyncio.start_server(self._radio, "127.0.0.1", 0)
        self.port = free_port()
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.folder / "direwolf.conf").write_text(self.script(self._server.sockets[0].getsockname()[1]))
        (self.folder / "asound.conf").write_text(self.sound())
        os.mkfifo(self.folder / "tones", 0o600)
        self._tones = os.open(self.folder / "tones", os.O_RDWR | os.O_NONBLOCK)
        asyncio.get_running_loop().add_reader(self._tones, self._play)
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("EASYRIG")}, "LC_ALL": "C", "ALSA_CONFIG_PATH": "/usr/share/alsa/alsa.conf:%s" % (self.folder / "asound.conf")}
        try:
            self._process = await asyncio.create_subprocess_exec(program(), "-t", "0", "-c", str(self.folder / "direwolf.conf"), cwd=str(self.folder), env=env,
                                                                 stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except OSError as err:
            log.error("Direwolf: %s", err)
            raise NoDevice("direwolf")
        self._tasks = [asyncio.ensure_future(self._listen()), asyncio.ensure_future(self._read())]
        for _ in range(100):
            if self._process.returncode is not None:
                break
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", self.port)
                writer.close()
                return
            except OSError:
                await asyncio.sleep(0.1)
        raise NoDevice("sound")

    async def _listen(self):
        queue, pipe = self.audio.listen(), self._process.stdin
        try:
            while True:
                channels, data = await queue.get()
                if channels == 2:
                    data = array.array("h", data)[0::2].tobytes()
                pipe.write(data)
                await pipe.drain()
        except (OSError, ConnectionError):
            pass  # Direwolf is gone, which _read notices as well
        finally:
            await self.audio.leave(queue)

    async def _read(self):
        """What Direwolf tells; of interest is who is heard how loud."""
        while True:
            line = (await self._process.stdout.readline()).decode("latin-1").strip()
            if not line:
                if self._process.stdout.at_eof():
                    return
                continue
            log.debug("Direwolf: %s", line)
            found = re.match(r"(?:Digipeater )?([A-Z0-9-]{3,10}).{0,40}? audio level = (\d+)", line)
            if found and time.monotonic() - self._seen.get(found.group(1), -1000) > 60:
                self._seen[found.group(1)] = time.monotonic()
                self.heard(found.group(1), int(found.group(2)))

    def _play(self):
        """The tones of a whole transmission come at once."""
        try:
            data = os.read(self._tones, 1 << 20)
        except BlockingIOError:
            return
        if self._output:
            samples = array.array("h", data)
            for i, value in enumerate(samples):
                samples[i] = int(value * self.gain)
            self._output.put(samples.tobytes())

    async def _key(self, on):
        """Returns whether the radio did it."""
        self._used = time.monotonic()
        if on:
            output = Output(False, self.audio.device)
            output.limit = RATE * 60
            try:
                await output.start()
            except OSError:
                self.fail("md_sound")
                return False
            if self._over or not await self.tx.modem_key(True):
                await output.stop()
                return False
            self._output = output
            return True
        good = True
        if self._output:
            self._play()
        output, self._output = self._output, None
        if output:
            good = await output.finish()  # what is on its way to the sound card must still be sent
        done = await self.tx.modem_key(False)
        self._used = time.monotonic()
        if not good and self.tx.lent():
            self.fail("md_sound")
        return done

    # -- the radio, as Direwolf sees it -----------------------------------

    async def _radio(self, reader, writer):
        """Answers like the rigctld of Hamlib, but there is only one thing to do: transmit or not."""
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                word, *rest = line.decode("latin-1").strip().lstrip("\\").split() or [""]
                answer = "RPRT 0"
                if word == "T":
                    on = rest[-1:] not in (["0"], [])
                    answer = "RPRT 0" if await self._key(on) else "RPRT -9"
                elif word in ("dump_state", "chk_vfo", "get_powerstat", "t", "get_ptt", "v", "get_vfo", "f", "get_freq", "m", "get_mode"):
                    answer = {"dump_state": DUMP.rstrip("\n"), "chk_vfo": "0", "get_powerstat": "1", "t": str(int(self.rig.keyed)), "get_ptt": str(int(self.rig.keyed)), "v": "VFOA", "get_vfo": "VFOA",
                              "m": "FM\n15000", "get_mode": "FM\n15000"}.get(word, str(self.rig.state["freq"]))
                writer.write(answer.encode() + b"\n")
                await writer.drain()
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            await self.tx.modem_key(False)
            writer.close()

    async def finish(self, calm):
        """calm: the last packets may still go out, for example the answer to a goodbye."""
        until = time.monotonic() + 8
        while calm and self._process and self._process.returncode is None and time.monotonic() < until and (self.rig.keyed or time.monotonic() - self._used < 2):
            await asyncio.sleep(0.1)
        self._over = True  # whoever asks now comes too late
        output, self._output = self._output, None
        if output:
            await output.stop()
        quiet = await self.tx.modem_key(False)
        process, self._process = self._process, None
        if process and process.returncode is None:
            process.kill()
            await process.wait()
        await end(*self._tasks)
        if self._server:
            self._server.close()
        if self._tones is not None:
            asyncio.get_running_loop().remove_reader(self._tones)
            os.close(self._tones)
            self._tones = None
        shutil.rmtree(self.folder, ignore_errors=True)
        return quiet
