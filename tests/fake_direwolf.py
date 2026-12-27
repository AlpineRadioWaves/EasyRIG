"""Stands in for Direwolf: reads its settings, takes the sound and keys the radio once, or for ever with FAKE_WOLF=stuck."""

import os
import re
import socket
import sys
import threading
import time
from pathlib import Path

conf = Path(sys.argv[sys.argv.index("-c") + 1]).read_text()
tones = re.search(r'file "([^"]+)"', Path(os.environ["ALSA_CONFIG_PATH"].split(":")[1]).read_text()).group(1)
heard = [0]


def listen():
    while True:
        data = sys.stdin.buffer.read(1280)
        if not data:
            os._exit(1)
        heard[0] += len(data)


threading.Thread(target=listen, daemon=True).start()
rig = socket.create_connection(("127.0.0.1", int(re.search(r"PTT RIG 2 127.0.0.1:(\d+)", conf).group(1))))
answers = rig.makefile("r")


def ask(text, lines=1):
    rig.sendall(text.encode() + b"\n")
    return [answers.readline().strip() for _ in range(lines)]


assert ask("\\chk_vfo") == ["0"]
assert ask("\\dump_state", 19)[:2] == ["0", "2"]
server = socket.create_server(("127.0.0.1", int(re.search(r"AGWPORT (\d+)", conf).group(1))))
while not heard[0]:
    time.sleep(0.02)
print("Ready to accept AGW client application 0\n\nOE1XAR-10 audio level = 48(14/14)    ||||||___\n[0.2] OE1XAR-10>ID:hello", flush=True)
if ask("T 1") == ["RPRT 0"]:
    with open(tones, "wb", buffering=0) as out:
        out.write(b"\x00\x40" * 3200)
    time.sleep(60 if os.environ.get("FAKE_WOLF") == "stuck" else 0.2)
    ask("T 0")
time.sleep(60)
