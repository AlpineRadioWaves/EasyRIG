"""Reads and makes the signals of JS8, in a process of its own: a fault in there must not stop EasyRIG.

The work is done by libjs8.so, the modem of JS8Call, see js8/README.md. One request at a time comes in: "D", four numbers and
the length, then the sound of one period (16 bit, 12000 per second), or "E" with speed, bits and 12 characters. One line of JSON goes out.
"""

import ctypes
import json
import os
import struct
import sys
from pathlib import Path

ORDER, TONES = struct.Struct("<HHHHI"), struct.Struct("<BB12s")
MOST = 200  # frames in one period


class Found(ctypes.Structure):
    _fields_ = [("snr", ctypes.c_int), ("type", ctypes.c_int), ("dt", ctypes.c_float), ("hz", ctypes.c_float), ("quality", ctypes.c_float), ("text", ctypes.c_char * 16)]


def path():
    return Path(os.environ.get("EASYRIG_JS8LIB", "/opt/easyrig/js8")) / "libjs8.so"


def available():
    return path().is_file()


class Modem:
    def __init__(self):
        self.lib, self.out = ctypes.CDLL(str(path())), (Found * MOST)()
        self.lib.easyrig_js8_decode.argtypes = [ctypes.c_int, ctypes.c_char_p, *[ctypes.c_int] * 4, ctypes.POINTER(Found), ctypes.c_int]
        self.lib.easyrig_js8_encode.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]

    def decode(self, speed, low, high, near, sound):
        count = self.lib.easyrig_js8_decode(speed, sound, len(sound) // 2, low, high, near, self.out, MOST)
        best = {}
        for f in self.out[:max(0, count)]:  # one signal can be found twice
            row = {"db": f.snr, "bits": f.type, "dt": round(f.dt, 2), "hz": round(f.hz, 1), "sure": round(f.quality, 2), "frame": f.text.decode("ascii", "replace")}
            key = (row["frame"], row["bits"])
            if key not in best or best[key]["db"] < row["db"]:
                best[key] = row
        return list(best.values())

    def encode(self, speed, bits, frame):
        tones = (ctypes.c_int * 79)()
        return list(tones) if self.lib.easyrig_js8_encode(speed, bits, frame, tones) == 0 else None


def main():
    read, modem = sys.stdin.buffer.read, Modem()
    while True:
        kind = read(1)
        if kind == b"D":
            speed, low, high, near, size = ORDER.unpack(read(ORDER.size))
            answer = modem.decode(speed, low, high, near, read(size))
        elif kind == b"E":
            answer = modem.encode(*TONES.unpack(read(TONES.size)))
        else:
            return
        sys.stdout.write(json.dumps(answer) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
