"""Stands in for ardopcf: takes one connection for commands and one for data, and keys the transmitter when it calls."""

import os
import socket
import sys
import threading
import time

assert sys.argv[1:3] == ["--nologfile", "--hostcommands"], sys.argv
port = int(sys.argv[4])
print("ardopcf Version 1.0.4.1.3\nARDOPC listening on port %d\nOpening Playback Device %s Rate 12000" % (port, sys.argv[6]), flush=True)
mode = os.environ.get("FAKE_ARDOP", "")
if mode == "nosound":
    print("cannot open capture audio device (No such device)", flush=True)
    time.sleep(0.2)
    sys.exit(1)
servers = [socket.create_server(("127.0.0.1", port + n)) for n in (0, 1)]
print("ardopcf listening on port %d" % port, flush=True)
if mode == "crash":
    time.sleep(1)
    sys.exit(1)


def data():
    line = servers[1].accept()[0]
    while True:
        got = line.recv(100)
        if not got:
            return
        line.sendall(got[::-1])


threading.Thread(target=data, daemon=True).start()
control = servers[0].accept()[0]
say = lambda text: control.sendall(text.encode() + b"\r")
buffer = b""
while True:
    got = control.recv(100)
    if not got:
        break
    *lines, buffer = (buffer + got).split(b"\r")
    for line in lines:
        if line.startswith(b"DRIVELEVEL "):
            print(line.decode(), flush=True)
            say("DRIVELEVEL now " + line.decode().split()[1])
            continue
        say(line.decode())
        if line.startswith(b"ARQCALL"):
            say("BUSY FALSE")
            say("NEWSTATE ISS ")
            for _ in range(2):
                say("PTT TRUE")
                time.sleep(0.5)
                if mode == "stuck":
                    time.sleep(60)
                say("PTT FALSE")
                time.sleep(0.3)
time.sleep(60)
