"""Find the port and the baud rate of a transceiver, of a rotator and of the controller of an antenna.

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

from . import hamlib, ultrabeam
from .device import check_port, NoDevice

SPEEDS = (38400, 9600, 19200, 4800, 115200, 57600)
CHIPS = ("CP210", "Silicon", "FTDI", "FT232", "USB")
ROTORS = (9600, 1200, 4800, 19200, 600)  # what the boxes for rotators can be set to
MODEM = re.compile(r"PXdragon|SCS|PACTOR|PTC", re.I)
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


def knock(port, baud, patience=0.35, say=b";FA;", wanted=rb"FA\d{8,11};"):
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
        os.write(line, say)
        heard, until = b"", time.monotonic() + patience
        while time.monotonic() < until and len(heard) < 400:
            if select.select([line], [], [], 0.05)[0]:
                heard += os.read(line, 200)
                if re.search(wanted, heard):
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


# -- rotator and antenna: both are only asked for their position, nothing moves --


async def _is_modem(port, baud):
    """A PACTOR modem would take a question for the rotator as a command, so it is left alone. ENTER shows its prompt."""
    return await asyncio.get_running_loop().run_in_executor(None, lambda: knock(port, baud, 0.3, b"\r", rb"cmd:"))


def _free(ports, name, taken):
    found = []
    for port in order(ports, name, taken):
        try:
            check_port(port["id"])
        except NoDevice:
            continue
        if not MODEM.search(port["name"]):
            found.append(port)
    return found


async def heading(model, port, baud):
    """The direction in degrees, None without a sensible answer."""
    path = hamlib.tool("rotctl")
    if not path:
        raise NoDevice("hamlib")
    proc = await asyncio.create_subprocess_exec(path, "-m", str(int(model)), "-r", port, "-s", str(baud), "--set-conf=timeout=500,retry=0", "p",
                                                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), PATIENCE)
    except asyncio.TimeoutError:
        return None
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    m = re.search(rb"^\s*(-?\d+(?:\.\d+)?)\s*\n\s*-?\d+(?:\.\d+)?\s*$", out, re.M)
    return round(float(m.group(1))) if m and proc.returncode == 0 and -360 <= float(m.group(1)) <= 720 else None


async def find_rotor(model, baud, ports, taken=()):
    """{"port", "name", "baud", "az"} of the first port on which this rotator answers, or None."""
    until, modems = time.monotonic() + LIMIT, set()
    rates = [b for b in dict.fromkeys((baud, *ROTORS)) if b]
    usable = _free(ports, "", taken)
    for rate in rates:  # the usual rate on all ports first
        for port in usable:
            if time.monotonic() > until:
                return None
            if port["id"] in modems or await _is_modem(port["id"], rate):
                modems.add(port["id"])
                continue
            az = await heading(model, port["id"], rate)
            if az is not None:
                return {"port": port["id"], "name": port["name"], "baud": rate, "az": az % 360}
    return None


async def find_antenna(conf, ports, taken=()):
    """{"port", "name", "model", "khz"} of the first port with this controller, or None."""
    until = time.monotonic() + LIMIT

    class Try(dict):
        def save(self):
            pass

    for port in _free(ports, "", taken):
        if time.monotonic() > until:
            return None
        if any([await _is_modem(port["id"], b) for b in (19200, 9600, 115200)]):
            continue
        found = ultrabeam.Ultrabeam(Try(antenna={"variant": 0, "baud": 0, "offset": 0, "offset_on": False, "follow": False, **conf, "enabled": True, "port": port["id"]}), False, None, asyncio.Event())
        try:
            await found._connect()
            return {"port": port["id"], "name": port["name"], "model": found.state["model"], "khz": found.state["khz"]}
        except (NoDevice, OSError):
            continue
        finally:
            found._close()
    return None
