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


RATES = (115200, 829440, 921600, 3000000, 2000000, 1500000, 1000000, 460800, 230400, 57600, 500000, 750000, 1200000, 2500000, 1152000, 857143, 960000,
         800000, 691200, 666667, 614400, 600000, 576000, 414720, 400000, 375000, 345600, 307200, 300000, 250000, 187500, 153600, 128000, 38400, 19200, 9600)


def facts(real):
    """Which chip Linux believes this to be; that decides how baud rates are made."""
    folder = os.path.realpath("/sys/class/tty/%s/device/../.." % os.path.basename(real))
    found = []
    for name in ("idVendor", "idProduct", "bcdDevice", "product", "speed"):
        try:
            with open(os.path.join(folder, name)) as f:
                found.append("%s=%s" % (name, f.read().strip()))
        except OSError:
            pass
    return " ".join(found) + ", Linux " + os.uname().release


def record(fd, seconds):
    """Everything with its time, at 3 Mbaud: so fast that even the single bits of the modem can be seen."""
    begun, pieces = time.monotonic(), []
    while time.monotonic() - begun < seconds:
        if select.select([fd], [], [], 0.1)[0]:
            pieces.append((time.monotonic() - begun, os.read(fd, 4096)))
    return pieces


def dump(pieces):
    total, last = b"", None
    for at, data in pieces:
        if last is None or at - last > 0.3:
            if total:
                print("      ", total[:300].hex(), "(%d Byte)" % len(total))
            print("    nach %.1f s:" % at)
            total = b""
        total, last = total + data, at
    print("      ", total[:300].hex() + " (%d Byte)" % len(total) if total else "NICHTS")


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else next(iter(glob.glob("/dev/serial/by-id/*SCS*")), "")
    if not port:
        sys.exit("Kein SCS-Modem gefunden. Bitte den Anschluss angeben: sudo python3 modem_test.py /dev/ttyUSB4")
    real, asked = os.path.realpath(port), sys.stdin.isatty()
    print("Pruefprogramm 2\nAnschluss: %s -> %s\n%s" % (port, real, facts(real)))
    log = subprocess.run(["dmesg"], capture_output=True, text=True).stdout.splitlines()
    print("\n".join([line for line in log if "Detected FT" in line][-4:]))
    if any(os.path.exists(p + "/fuser") for p in ("/bin", "/usr/bin")) and subprocess.run(["fuser", "-s", real]).returncode == 0:
        print("ACHTUNG: Ein anderes Programm hat den Anschluss offen. Bitte zuerst beenden.")
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    both = termios.TIOCM_DTR | termios.TIOCM_RTS

    print("\n1. Mithoeren beim Start (%d Baud)" % speed(fd, 3000000))
    if asked:
        input("   Das Modem AUSSCHALTEN, dann hier ENTER druecken: ")
        listen(fd, 0.5)
        print("   Jetzt das Modem EINSCHALTEN. Ich hoere 50 Sekunden zu ...", flush=True)
    dump(record(fd, 50 if asked else 1))

    print("\n2. ENTER mit verschiedenen Baudraten")
    good = []
    for again in (1, 2):
        for baud in RATES:
            real_baud = speed(fd, baud)
            hold(fd, both)
            termios.tcflush(fd, termios.TCIOFLUSH)
            data = b""
            for _ in range(3):
                os.write(fd, b"\r")
                data += listen(fd, 0.35)
            if data.strip(b"\0"):
                show("%d Baud (wirklich %d)" % (baud, real_baud), data)
            if b"cmd:" in data:
                good.append(baud)
                break
        if good:
            break
        print("   Durchgang %d fertig" % again, flush=True)
    if good:
        print("\n*** DAS MODEM ANTWORTET bei %d Baud ***" % good[0])
        for word in (b"VERsion\r", b"SERBaud\r"):
            os.write(fd, word)
            show(word.decode().strip(), listen(fd, 1.5))
        return

    print("\n3. ENTER, danach sofort mit 3 MBaud mithoeren")
    for baud in (115200, 829440, 921600, 38400):
        speed(fd, baud)
        for _ in range(3):
            os.write(fd, b"\r")
            termios.tcdrain(fd)
            speed(fd, 3000000)
            pieces = record(fd, 0.7)
            speed(fd, baud)
            if pieces:
                print("  ENTER mit %d:" % baud)
                dump(pieces)
    print("\nZaehler:", counters(fd))
    print("Fertig. Bitte die ganze Ausgabe schicken.")


if __name__ == "__main__":
    main()
