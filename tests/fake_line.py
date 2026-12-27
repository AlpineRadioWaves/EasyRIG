"""Runs keyer.py on a virtual port, which has no RTS and DTR, and notes when it switches them: "time bits on"."""

import fcntl
import runpy
import struct
import sys
import termios
import time

real, notes = fcntl.ioctl, open(sys.argv.pop(1), "a", buffering=1)


def ioctl(fd, what, arg=0, *more):
    if what in (termios.TIOCMBIS, termios.TIOCMBIC):
        notes.write("%.6f %d %d\n" % (time.monotonic(), struct.unpack("i", arg)[0], what == termios.TIOCMBIS))
        return 0
    return real(fd, what, arg, *more)


fcntl.ioctl = ioctl
runpy.run_path(sys.argv.pop(1), run_name="__main__")
