"""An FTDX10 at the end of a virtual serial line: answers CAT commands and records them."""

import os
import pty
import re
import threading
import tty

# Answers in the format of the FTDX10 CAT reference; everything else gets "?;".
START = {"ID": "0761", "FA": "014205000", "FB": "007074000", "MD0": "2", "MD1": "1", "VS": "0", "TX": "0", "SM0": "120", "AI": "0",
         "SH0": "018", "SH1": "018", "NA0": "0", "NA1": "0", "MG": "045", "PL": "035", "PR0": "2", "PR1": "1", "NR0": "0", "RL0": "08", "NB0": "0", "PA0": "0", "RA0": "0", "NL0": "005", "BC0": "0", "RG0": "255", "PC": "080",
         "IS0": "0+0000", "IS1": "0+0000", "BP00": "000", "BP01": "100", "PS": "1", "ST": "0", "FT": "0", "RM4": "000000", "RM3": "000000",
         "RM5": "000000", "RM6": "000000", "EX030102": "0", "EX010113": "0", "EX010114": "0", "LK": "0", "KP": "30", "RF0": "9"}


# What is different at the big one; the second receiver is muted.
FTDX101 = {"ID": "0681", "FR": "01", "EX010111": "0", "EX010112": "0", "RF1": "9"}


class FakeRadio:
    def __init__(self, **changes):
        self.values, self.heard, self.buffer = {**START, **changes}, [], b""
        self.asleep, self.calls, self.needs = False, 0, 3  # switched off: so many PS1 wake it up
        self.master, slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(slave)
        self.slave, self.port = slave, os.ttyname(slave)
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        os.close(self.slave)

    def _serve(self):
        while True:
            try:
                self.buffer += os.read(self.master, 512)
            except OSError:
                return
            while b";" in self.buffer:
                line, self.buffer = self.buffer.split(b";", 1)
                self._answer(line.decode("ascii", "replace"))

    def _answer(self, line):
        self.heard.append(line)
        if self.asleep:  # hears only the call to wake up
            self.calls += line == "PS1"
            self.asleep = self.calls < self.needs
            return
        if line == "PS0":
            self.asleep, self.calls = True, 0
            return
        if line == "PS1":
            return
        if line in self.values:
            reply = line + self.values[line]
        elif line == "IF":
            reply = "IF001%s+000000%s00000" % (self.values["FA"], self.values["MD0"])
        elif line in ("AB", "BA"):
            source, target = ("FA", "FB") if line == "AB" else ("FB", "FA")
            self.values[target] = self.values[source]
            return
        else:
            key = next((k for k in sorted(self.values, key=len, reverse=True) if line.startswith(k)), None)
            if key and re.fullmatch(r"[0-9A-H+-]+", line[len(key):]):
                self.values[key] = line[len(key):] + ("0" if key in ("AN0", "AN1") else "")  # answered with a fixed digit more
                if key in ("RF0", "RF1"):  # set with 1 to 5, answered with 6 to A
                    self.values[key] = "6789A"[int(self.values[key]) - 1]
                return
            reply = "?"
        os.write(self.master, reply.encode() + b";")
