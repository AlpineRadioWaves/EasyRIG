"""Does anything at all come from the PACTOR modem? Sends only ENTER, nothing is transmitted.

    sudo python3 modem_test.py [port]

Texts in German, because it was written for one station. Needs nothing but Python and Linux.
"""

import fcntl
import glob
import os
import select
import struct
import subprocess
import sys
import termios
import time

LINES = (("CTS", termios.TIOCM_CTS), ("DSR", termios.TIOCM_DSR), ("DCD", termios.TIOCM_CD), ("RI", termios.TIOCM_RI))
TIOCGICOUNT = 0x545D


def speed(fd, baud):
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = getattr(termios, "B%d" % baud, termios.B9600)
    a[6][termios.VMIN], a[6][termios.VTIME] = 0, 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    if not hasattr(termios, "B%d" % baud):
        data = bytearray(44)  # struct termios2
        fcntl.ioctl(fd, 0x802C542A, data)
        struct.pack_into("=I", data, 8, struct.unpack_from("=I", data, 8)[0] & ~0o10017 | 0o10000)
        struct.pack_into("=II", data, 36, baud, baud)
        fcntl.ioctl(fd, 0x402C542B, bytes(data))
    try:
        data = bytearray(44)
        fcntl.ioctl(fd, 0x802C542A, data)
        return struct.unpack_from("=I", data, 40)[0]
    except OSError:
        return 0


def hold(fd, bits):
    """DTR and RTS as given."""
    try:
        fcntl.ioctl(fd, termios.TIOCMSET, struct.pack("i", bits))
    except OSError:
        pass


def signals(fd):
    try:
        bits = struct.unpack("i", fcntl.ioctl(fd, termios.TIOCMGET, bytes(4)))[0]
    except OSError:
        return "keine"
    return " ".join("%s=%d" % (name, bool(bits & bit)) for name, bit in LINES)


def counters(fd):
    """What the driver has counted since the start."""
    try:
        n = struct.unpack("20i", fcntl.ioctl(fd, TIOCGICOUNT, bytes(80)))
    except OSError:
        return "keine"
    return "empfangen=%d gesendet=%d Rahmenfehler=%d Break=%d" % (n[4], n[5], n[6], n[9])


def listen(fd, seconds):
    found, until = b"", time.monotonic() + seconds
    while time.monotonic() < until:
        if select.select([fd], [], [], 0.1)[0]:
            found += os.read(fd, 4096)
    return found


def show(what, data):
    print("  %-34s %s" % (what, "NICHTS" if not data else "%d Byte: %r" % (len(data), data[:160])), flush=True)
    return bool(data)


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else next(iter(glob.glob("/dev/serial/by-id/*SCS*")), "")
    if not port:
        sys.exit("Kein SCS-Modem gefunden. Bitte den Anschluss angeben: sudo python3 modem_test.py /dev/ttyUSB4")
    real = os.path.realpath(port)
    print("Anschluss:", port, "->", real)
    users = subprocess.run(["fuser", "-v", real], capture_output=True, text=True).stderr.strip() if any(os.path.exists(p + "/fuser") for p in ("/bin", "/usr/bin")) else ""
    print("Benutzt von:", users or "niemandem")
    if users:
        print("  ACHTUNG: Ein anderes Programm hat den Anschluss offen. Bitte zuerst beenden.")
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    print("Eingestellt: %d Baud, Leitungen: %s" % (speed(fd, 115200), signals(fd)))
    print("\n1. Das Modem jetzt AUSSCHALTEN und nach 3 Sekunden wieder EINSCHALTEN. USB bleibt angesteckt.")
    if sys.stdin.isatty():
        input("   Danach hier sofort ENTER druecken: ")
    print("   Ich hoere 30 Sekunden zu ...", flush=True)
    any_byte = show("beim Einschalten, 115200", listen(fd, 30 if sys.stdin.isatty() else 1))
    print("   Leitungen: %s\n\n2. ENTER an das Modem" % signals(fd))
    both = termios.TIOCM_DTR | termios.TIOCM_RTS
    for baud in (115200, 829440, 57600, 38400, 19200, 9600):
        real_baud = speed(fd, baud)
        for name, bits in (("", both), *((("ohne RTS", termios.TIOCM_DTR), ("ohne DTR", termios.TIOCM_RTS)) if baud in (115200, 829440) else ())):
            hold(fd, bits)
            termios.tcflush(fd, termios.TCIOFLUSH)
            data = b""
            for _ in range(4):
                os.write(fd, b"\r")
                data += listen(fd, 0.7)
            any_byte |= show("%d Baud (wirklich %d) %s" % (baud, real_baud, name), data)
            if b"cmd:" in data:
                print("\nDAS MODEM ANTWORTET bei %d Baud %s" % (baud, name))
                os.write(fd, b"VERsion\r")
                show("VERsion", listen(fd, 2))
                os.write(fd, b"SERBaud\r")
                show("SERBaud", listen(fd, 1.5))
                print("Zaehler:", counters(fd))
                return
    print("\nZaehler:", counters(fd))
    print("Leitungen:", signals(fd))
    print("Ergebnis:", "Es kommt etwas, aber kein cmd:" if any_byte else "Vom Modem ist kein einziges Byte angekommen.")
    print("\nMeldungen des Systems:")
    log = subprocess.run(["dmesg"], capture_output=True, text=True).stdout.splitlines()
    print("\n".join([line for line in log if any(w in line for w in ("ftdi", "FTDI", "SCS", os.path.basename(real), "over-current", "oltage"))][-15:]))


if __name__ == "__main__":
    main()
