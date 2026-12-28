"""Find the port and the baud rate of a transceiver.

Most radios of today answer "FA;" with their frequency, that takes a moment per port and speed. What is found that
way, and everything that does not answer, is asked with Hamlib, the same way as when connecting later.
"""

import asyncio
import os
import re
import select
import termios
import time
import tty

from . import hamlib
from .device import check_port, NoDevice

SPEEDS = (38400, 9600, 19200, 4800, 115200, 57600)
CHIPS = ("CP210", "Silicon", "FTDI", "FT232", "USB")
LIMIT, PATIENCE = 150, 6  # seconds for everything, and for one attempt


def risky(port):
    """The second port of the CP2105 in many Yaesu radios keys the transmitter: opening it could transmit."""
    text = "%s %s" % (port["id"], port["name"])
    return bool(re.search(r"CP2105", text) and re.search(r"if01|Standard", text))


def order(ports, name, taken=()):
    """The ports worth trying, those that look like this radio first."""
    used = {os.path.realpath(p) for p in taken if p}
    ports = [p for p in ports if not risky(p) and "ttyAMA" not in p["id"] and os.path.realpath(p["id"]) not in used]
    digits = "".join(re.findall(r"\d", name))

    def rank(port):
        text = port["name"]
        if len(digits) > 1 and digits in text:
            return -1  # Icom writes the model into the name
        return next((i for i, chip in enumerate(CHIPS) if chip.lower() in text.lower()), len(CHIPS))
    return sorted(ports, key=rank)


def speeds(low, high):
    """The fastest that the radio can do is usually the one it is delivered with, or else 38400 or 9600."""
    found = [b for b in SPEEDS if (low or 0) <= b <= (high or 115200)]
    return found or [high or 9600]


def knock(port, baud, patience=0.35):
    """Does somebody answer "FA;"? Blocks for a moment."""
    try:
        line = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        tty.setraw(line)
        speed, mode = getattr(termios, "B%d" % baud), termios.tcgetattr(line)
        mode[2] = (mode[2] & ~getattr(termios, "CRTSCTS", 0)) | termios.CLOCAL | termios.CREAD
        mode[4] = mode[5] = speed
        termios.tcsetattr(line, termios.TCSANOW, mode)
        termios.tcflush(line, termios.TCIOFLUSH)
        os.write(line, b";FA;")
        heard, until = b"", time.monotonic() + patience
        while time.monotonic() < until and len(heard) < 400:
            if select.select([line], [], [], 0.05)[0]:
                heard += os.read(line, 200)
                if re.search(rb"FA\d{8,11};", heard):
                    return True
        return False
    except (OSError, termios.error, AttributeError):
        return False
    finally:
        os.close(line)


async def ask(model, port, baud, civ=""):
    """The frequency in Hertz, None without a sensible answer."""
    path = hamlib.tool("rigctl")
    if not path:
        raise NoDevice("hamlib")
    args = ["-m", str(int(model)), "-r", port, "-s", str(baud), "--set-conf=timeout=500,retry=0", *(["-c", civ] if civ else []), "f"]
    proc = await asyncio.create_subprocess_exec(path, *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), PATIENCE)
    except asyncio.TimeoutError:
        return None
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    m = re.search(rb"^\s*(\d{5,12})\s*$", out, re.M)
    return int(m.group(1)) if m and proc.returncode == 0 and int(m.group(1)) >= 30_000 else None


async def find(model, name, ports, taken=(), civ="", low=0, high=0):
    """{"port", "name", "baud", "freq"} of the first port on which this radio answers, or None."""
    until, loop, usable = time.monotonic() + LIMIT, asyncio.get_running_loop(), []
    for port in order(ports, name, taken):
        try:
            check_port(port["id"])
        except NoDevice:
            continue
        usable.append(port)

    async def look(tries):
        for port, baud in tries:
            if time.monotonic() > until:
                return None
            freq = await ask(model, port["id"], baud, civ)
            if freq:
                return {"port": port["id"], "name": port["name"], "baud": baud, "freq": freq}
        return None

    every, answered = [(p, b) for p in usable for b in speeds(low, high)], []
    for port, baud in every:
        if port not in [p for p, _ in answered] and await loop.run_in_executor(None, knock, port["id"], baud):
            answered.append((port, baud))
    return await look(answered) or await look([x for x in every if x not in answered])
