"""One terminal session for the web page. Started by systemd as root for every connection to its socket.

The web server itself has no rights on the system and only passes the characters on. What runs here is
the login of the system, so whoever uses it needs a user name and password of the computer as well.

From the page: type (d = characters, s = size), length, content. To the page: just the characters.
This file stands alone, it imports nothing from EasyRIG.
"""

import fcntl
import os
import pty
import select
import signal
import struct
import sys
import termios
import time

LOGIN = ["/bin/login"]


def send(fd, data):
    while data:
        data = data[os.write(fd, data):]


def ended(pid):
    """Whether the program is gone; it stays to be collected below."""
    return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def main(link, command):
    pid, master = pty.fork()
    if not pid:
        env = {"TERM": "xterm-256color", "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": os.environ.get("LANG", "C.UTF-8")}
        os.execve(command[0], command, env)
    waiting, hung = b"", 0
    try:
        while True:
            ready = select.select([link, master], [], [])[0]
            if master in ready:
                try:
                    data = os.read(master, 16384)
                except OSError:
                    data = b""
                if not data:
                    # The login of newer systems (util-linux, Debian 13) hangs up the line once and opens it again.
                    hung += 1
                    if ended(pid) or hung > 200:
                        break
                    time.sleep(0.05)
                    continue  # what is typed meanwhile waits
                hung = 0
                send(link, data)
            if link in ready:
                data = os.read(link, 16384)
                if not data:  # the page has been closed
                    break
                waiting += data
                while len(waiting) >= 3:
                    kind, size = struct.unpack(">cH", waiting[:3])
                    if len(waiting) < 3 + size:
                        break
                    content, waiting = waiting[3:3 + size], waiting[3 + size:]
                    if kind == b"d":
                        send(master, content)
                    elif kind == b"s" and size == 4:
                        columns, rows = struct.unpack(">HH", content)
                        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
    except OSError:
        pass
    os.close(master)  # hangs up, the shell ends
    for sign in (None, signal.SIGHUP, signal.SIGKILL):
        if sign:
            os.kill(pid, sign)
        for _ in range(20):
            if os.waitpid(pid, os.WNOHANG)[0]:
                return
            time.sleep(0.1)


if __name__ == "__main__":
    main(0, sys.argv[1:] or LOGIN)
