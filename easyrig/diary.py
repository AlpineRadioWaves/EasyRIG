"""What happened: a file with the messages of EasyRIG, and a watch over the server itself.

If the server stops answering, a second thread writes down where it is stuck, and systemd starts it again after a
while, see WatchdogSec in install.sh. The file stays small and is only handed out to administrators.
"""

import asyncio
import logging
import logging.handlers
import os
import platform
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

import aiohttp

from . import __version__

log = logging.getLogger("easyrig.diary")
NAME, MOST, OLD = "easyrig.log", 1_000_000, 2  # bytes of one file, and how many older ones stay
STUCK, NOTE = 4, 900  # seconds without an answer until it is written down; between two notes about memory


def begin(folder):
    """Everything that is logged also goes into the file."""
    try:
        handler = logging.handlers.RotatingFileHandler(Path(folder) / NAME, maxBytes=MOST, backupCount=OLD, encoding="utf-8")
    except OSError as err:
        log.warning("no log file: %s", err)
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    log.info("EasyRIG %s starts, Python %s, aiohttp %s, %s", __version__, platform.python_version(), aiohttp.__version__, platform.platform())


def read(folder):
    """The whole of it, the oldest first."""
    parts = [Path(folder) / (NAME + end) for end in [".%d" % n for n in range(OLD, 0, -1)] + [""]]
    return b"".join(p.read_bytes() for p in parts if p.exists())


def tell_systemd(word):
    where = os.environ.get("NOTIFY_SOCKET")
    if where:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(word, "\0" + where[1:] if where[0] == "@" else where)
        except OSError as err:
            log.warning("systemd: %s", err)


class Watch:
    """beat() runs in the server; the thread beside it notices if it does not."""

    def __init__(self, note=lambda: ""):
        self.note, self._last, self._over, self._main = note, time.monotonic(), threading.Event(), threading.main_thread().ident

    async def beat(self):
        self._last = noted = time.monotonic()
        threading.Thread(target=self._look, daemon=True, name="watch").start()
        try:
            count = 0
            while True:
                if count % 10 == 0:
                    tell_systemd(b"WATCHDOG=1")
                if self._last - noted > NOTE:
                    noted = self._last
                    log.info("%s", await asyncio.get_running_loop().run_in_executor(None, self.note))
                await asyncio.sleep(1)
                now = time.monotonic()
                if now - self._last > STUCK:
                    log.warning("the server did not answer for %.1f seconds", now - self._last)
                self._last, count = now, count + 1
        finally:
            self._over.set()

    def _look(self):
        told = 0.0
        while not self._over.wait(1):
            if time.monotonic() - self._last > STUCK and told != self._last:
                told = self._last
                frame = sys._current_frames().get(self._main)
                log.error("the server is stuck here:\n%s", "".join(traceback.format_stack(frame)[-12:]) if frame else "?")
