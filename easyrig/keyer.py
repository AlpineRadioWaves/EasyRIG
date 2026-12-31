"""Plays morse on a line of a serial port, like a finger on the key. Runs as a program of its own.

    python3 keyer.py PORT rts|dtr        PORT "-": keep the time, but key nothing

Why a program of its own: the rhythm must not suffer when EasyRIG has much to do, and the key must
come up whatever happens. It comes up when a character is over, when EasyRIG is silent for a moment,
when EasyRIG is gone, and when this program ends, because then the system closes the port.

It reads lines from the standard input: {"speed": 22}, {"add": "CQ"}, {"halt": 7} and {} as a sign of life.
{"dry": true}, for the test mode: from now on the key stays up whatever is sent.
{"marks": [[12.31, 1], [12.37, 0]], "now": 12.4} is keyed by hand somewhere else: down and up in seconds of a clock there, and
how late it is there. It is played with the same distances, but later, so that changing delays of the network do not matter.
It answers "ready", "error WORD", "at N 7" when character N begins, "idle N 7" when all N are over, "lost 0 7" when it gave
up, and "." as a sign of life. The last number is that of the latest halt, so that old answers can be told from new ones.
"""

import fcntl
import json
import os
import re
import select
import signal
import struct
import sys
import termios
import time

CODES = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--",
    "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "/": "-..-.", "=": "-...-", "+": ".-.-.", "-": "-....-", "@": ".--.-.", ":": "---...", "'": ".----.", "(": "-.--.", ")": "-.--.-", "\"": ".-..-.", "!": "-.-.--",
}
TOKEN = re.compile(r"<[A-Z]{2,3}>|.", re.S)
SILENCE = 1.5  # seconds without a sign of life from EasyRIG
NEAR, LATER, LATEST = 0.05, 0.15, 0.6  # seconds that keying by hand is played later, in the own network and from elsewhere; more if the network needs it
GRACE, HELD = 0.25, 10  # the key comes up when nothing is heard for so long while it is down, and in any case after ten seconds


def tokens(text):
    """(code, how many characters of the text): <SK> is one sign without gaps between the letters."""
    for part in TOKEN.findall(text):
        code = "".join(CODES[c] for c in part[1:-1]) if len(part) > 1 else CODES.get(part, "")
        yield code, len(part)


class Gone(Exception):
    pass


class Keyer:
    def __init__(self, fd, bit):
        self.fd, self.bit, self.down, self.dry = fd, bit, False, False  # dry: keep the time, but key nothing
        self.queue, self.begun, self.dit, self.turn = [], 0, 1.2 / 20, 0
        self.heard, self.rest = time.monotonic(), b""
        self.marks, self.offset, self.later, self.least, self.seen, self.since = [], None, 0, LATER, 0, 0

    def say(self, text):
        os.write(1, text.encode() + b"\n")

    def press(self, down):
        if down and not self.down:
            self.since = time.monotonic()
        self.down = down
        if self.fd is not None:
            fcntl.ioctl(self.fd, termios.TIOCMBIS if down and not self.dry else termios.TIOCMBIC, struct.pack("i", self.bit))

    def halt(self):
        if self.down:
            self.press(False)
        self.queue, self.begun = [], 0
        self.marks, self.offset = [], None

    def expect(self, marks, seen):
        """Keyed by hand: when to play it here."""
        now = time.monotonic()
        if marks:
            first = marks[0][0]
            if self.offset is None or (first - self.seen > 0.6 and not self.marks and not self.down):
                self.later = max(self.least, self.later * 0.9)
                self.offset = now + self.later - first
            late = now - first - self.offset
            if late > 0:  # everything from here on a little later, the distances stay
                self.offset += late + 0.02
                self.later = min(LATEST, self.later + late + 0.02)
            self.marks += marks
            self.seen = marks[-1][0]
        self.seen = max(self.seen, seen)

    def play(self):
        """Until the key is up and nothing more is known."""
        turn = self.turn
        self.say("at 0 %d" % turn)
        while self.turn == turn and (self.marks or self.down):
            now = time.monotonic()
            if self.down and now - self.since > HELD:
                self.halt()
                self.say("lost 0 %d" % turn)
                return
            if self.marks:
                at = self.marks[0][0] + self.offset
                if at <= now:
                    self.press(bool(self.marks.pop(0)[1]))
                else:
                    self.listen(min(at, now + 0.5))
            else:
                end = self.seen + self.offset + GRACE
                if now >= end:
                    self.halt()
                    self.say("lost 0 %d" % turn)
                    return
                self.listen(min(end, now + 0.5), True)
        if self.turn == turn:
            self.say("idle 0 %d" % turn)

    def listen(self, until, waiting=False):
        """Wait and obey; waiting: only until there is something to do. False if everything was halted meanwhile."""
        going = True
        while True:
            now = time.monotonic()
            if now - self.heard > SILENCE and (self.queue or self.down):
                self.halt()
                self.say("lost 0 %d" % self.turn)
                return False
            left = until - now
            if left <= 0:
                return going
            if not select.select([0], [], [], min(left, 0.25))[0]:
                continue
            data = os.read(0, 65536)
            if not data:
                raise Gone()
            self.heard = time.monotonic()
            *lines, self.rest = (self.rest + data).split(b"\n")
            for line in lines:
                order = json.loads(line)
                if "dry" in order:
                    self.halt()
                    self.dry = bool(order["dry"])
                if "speed" in order:
                    self.dit = 1.2 / max(5, min(60, order["speed"]))
                if "halt" in order:
                    self.halt()
                    self.turn, going = int(order["halt"]), False
                if "add" in order:
                    self.queue += tokens(order["add"])
                if "marks" in order:
                    self.least = NEAR if order.get("near") else LATER
                    self.expect(order["marks"], order["now"])
            self.say(".")
            if not going or (waiting and (self.queue or self.marks)):
                return False

    def run(self):
        at = time.monotonic()  # when the next element is due; counted on, so that small delays do not add up
        while True:
            if self.marks:
                self.play()
                at = time.monotonic()
                continue
            if not self.queue:
                self.listen(time.monotonic() + 1, True)
                at = time.monotonic()
                continue
            code, size = self.queue.pop(0)
            self.say("at %d %d" % (self.begun, self.turn))
            self.begun += size
            dit = self.dit
            whole = True
            for sign in code:
                self.press(True)
                at += dit if sign == "." else 3 * dit
                whole = self.listen(at)
                if not whole:
                    break
                self.press(False)
                at += dit
                whole = self.listen(at)
                if not whole:
                    break
            if whole:
                at += (2 if code else 4) * dit  # with the one after each element three between letters, and with these seven between words
                whole = self.listen(at)
            if not whole:
                continue
            if time.monotonic() - at > 0.2:
                at = time.monotonic()  # the computer was asleep
            if not self.queue:
                self.say("idle %d %d" % (self.begun, self.turn))
                self.begun = 0


def open_line(port, bit):
    """The system switches both lines on when a port is opened; EasyRIG only opens it when that does no harm."""
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("i", termios.TIOCM_RTS | termios.TIOCM_DTR))
    fcntl.ioctl(fd, termios.TIOCEXCL)
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL | termios.HUPCL  # no flow control: that would use RTS; HUPCL: lines off at the end
    termios.tcsetattr(fd, termios.TCSANOW, a)
    fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("i", termios.TIOCM_RTS | termios.TIOCM_DTR))
    return fd


def main(port, line):
    for name in (signal.SIGINT, signal.SIGHUP):
        signal.signal(name, signal.SIG_IGN)  # Ctrl-C in the terminal of EasyRIG: EasyRIG ends this program
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(1))
    except (AttributeError, OSError):
        pass  # not allowed, and usually not necessary
    bit = {"rts": termios.TIOCM_RTS, "dtr": termios.TIOCM_DTR}[line]
    try:
        fd = None if port == "-" else open_line(port, bit)
    except FileNotFoundError:
        print("error cable", flush=True)
        return
    except (OSError, termios.error):
        print("error busy", flush=True)
        return
    keyer = Keyer(fd, bit)
    keyer.say("ready")
    try:
        keyer.run()
    except (Gone, OSError, ValueError):
        pass
    finally:
        try:
            keyer.press(False)
        except OSError:
            pass  # unplugged


if __name__ == "__main__":
    main(*sys.argv[1:3])
