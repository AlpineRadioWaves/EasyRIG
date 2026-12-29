"""Switching a transceiver on over its USB cable. Off is an ordinary command of Hamlib.

It works only where the USB port stays alive while the radio is off. A radio that is off does not answer, so waking it up
means: call until it does. Nothing here transmits.
"""

import glob
import os
import re
import fcntl
import select
import struct
import termios
import time
import tty

# Yaesu: the power switch does not work over the RS-232 socket, so the port has to be the chip inside the radio.
YAESU = {1035, 1036, 1040, 1042, 1044, 1049}  # FT-991, FT-891, FTDX101D, FTDX10, FTDX101MP, FT-710
ICOM = {3073: 0x94, 3094: 0xB6, 3078: 0x98, 3081: 0xA2}  # IC-7300, IC-7300MK2, IC-7610, IC-9700 with their usual address
WAKING = {4800: 7, 9600: 13, 19200: 25, 38400: 50, 57600: 75, 115200: 150}  # so many bytes an Icom needs to wake up
LONG = 20  # seconds
BEAT = 1.2  # Yaesu: the command counts if it comes once more after one second and before two


def inside(port):
    """Is this the USB chip in a Yaesu, and not an adapter? Its second port keys the transmitter, that one is never opened."""
    names = [port] + [link for link in glob.glob("/dev/serial/by-id/*") if os.path.realpath(link) == os.path.realpath(port)]
    return any(re.search(r"CP21|SLAB", name) for name in names) and not any(re.search(r"CP2105.*if01", name) for name in names)


def possible(conf):
    """Can this radio be switched on from here?"""
    port = conf.get("port") or ""
    if not port.startswith("/dev/"):
        return False
    return conf["model"] in ICOM or conf["model"] in YAESU and inside(port)


def _open(port, baud):
    line = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        tty.setraw(line)
        mode = termios.tcgetattr(line)
        mode[2] = (mode[2] & ~getattr(termios, "CRTSCTS", 0)) | termios.CLOCAL | termios.CREAD  # a radio that is off says it is not ready
        mode[4] = mode[5] = getattr(termios, "B%d" % baud)
        termios.tcsetattr(line, termios.TCSANOW, mode)
        termios.tcflush(line, termios.TCIOFLUSH)
        try:  # with CAT RTS switched on a Yaesu only answers while this line is active
            fcntl.ioctl(line, termios.TIOCMBIS, struct.pack("I", termios.TIOCM_RTS | termios.TIOCM_DTR))
        except OSError:
            pass  # not a real port
    except BaseException:
        os.close(line)
        raise
    return line


def _listen(line, seconds, wanted):
    heard, until = b"", time.monotonic() + seconds
    while time.monotonic() < until:
        if select.select([line], [], [], 0.05)[0]:
            try:
                heard = (heard + os.read(line, 400))[-800:]
            except BlockingIOError:
                continue
            if re.search(wanted, heard, re.S):
                return True
    return False


def wake(conf, baud, stop=lambda: False, long=LONG, beat=BEAT):
    """Blocks until the radio answers. False if no answer was heard, it may be on all the same. The port may vanish for a moment while the radio starts."""
    until, turn, yaesu = time.monotonic() + long, 0, conf["model"] in YAESU
    address = int(conf.get("civ") or "0", 0) or ICOM.get(conf["model"], 0)
    head = b"\xfe\xfe" + bytes([address, 0xE0])
    while time.monotonic() < until and not stop():
        turn += 1
        try:
            line = _open(conf["port"], baud)
        except (OSError, termios.error, AttributeError):
            time.sleep(min(1, beat))
            continue
        try:
            for _ in range(4):
                if yaesu:
                    os.write(line, b"PS1;")
                    if _listen(line, beat, rb"FA\d{8,11};"):
                        return True
                else:
                    os.write(line, b"\xfe" * WAKING.get(baud, 150) + head + b"\x18\x01\xfd")
                    _listen(line, beat, rb"\Z.")
                if stop() or time.monotonic() > until:
                    break
            os.write(line, b"FA;" if yaesu else head + b"\x03\xfd")
            if _listen(line, beat, rb"FA\d{8,11};" if yaesu else rb"\xfe\xfe[\x00\xe0]" + re.escape(bytes([address])) + rb"[\x00\x03][\x00-\x99]{4,5}\xfd"):
                return True
        except OSError:
            time.sleep(min(1, beat))
        finally:
            os.close(line)
    return False
