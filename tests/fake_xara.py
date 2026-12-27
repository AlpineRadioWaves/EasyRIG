"""Stands in for the modem xara: two ports, a few words about the connection, and it keys the radio once, or for ever with FAKE_XARA=stuck."""

import os
import socket
import sys
import threading
import time

option = lambda name: sys.argv[sys.argv.index(name) + 1]
if os.environ.get("FAKE_XARA") == "nosound":
    print("ALSA lib: no such card\nxara: plughw: snd_pcm_open: No such device", flush=True)
    sys.exit(1)
host, port = option("--ptt").split(":")[1:]
rig = socket.create_connection((host, int(port)))
answers = rig.makefile("r")


def ptt(on):
    rig.sendall(b"T %d\n" % on)
    return answers.readline().strip()


def serve(at, data):
    server = socket.create_server(("127.0.0.1", at))
    while True:
        conn, _ = server.accept()
        threading.Thread(target=echo if data else commands, args=(conn,), daemon=True).start()


def echo(conn):
    while True:
        got = conn.recv(100)
        if not got:
            return
        conn.sendall(got[::-1])


def commands(conn):
    if conn.recv(100):
        conn.sendall(b"OK\rBUSY ON\rBUSY OFF\rBITR")
        time.sleep(0.05)
        conn.sendall(b"ATE (4)  175 bps TX\rSN -3.4\r")
        time.sleep(30)


for n in (0, 1):
    threading.Thread(target=serve, args=(int(option("--port")) + n, n), daemon=True).start()
print("xara: " + " ".join(sys.argv[1:]), flush=True)
ptt(False)
time.sleep(0.2)
if ptt(True) == "RPRT 0":
    time.sleep(60 if os.environ.get("FAKE_XARA") == "stuck" else 0.2)
    ptt(False)
if os.environ.get("FAKE_XARA") == "crash":
    ptt(True)
    os._exit(3)
time.sleep(60)
