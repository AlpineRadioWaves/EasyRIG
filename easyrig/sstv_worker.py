"""Reads pictures from the sound, in a process of its own so that nothing else has to wait.

In: frames of one letter, the length (4 bytes) and the data; "A" sound (16 bit, 16000 per second), "S" begin with this mode
although there was no header, "X" leave off,
"T" the radio was tuned and everything sounds so many Hz higher. Out: a line of JSON for everything that happens.
"""

import base64
import io
import json
import struct
import sys

LOOSE = 24  # fewer rows than this are not worth keeping


def main():
    try:
        import numpy as np
        from PIL import Image
        from .sstvcode import Receiver
    except ImportError:
        print(json.dumps({"error": "sstv_support"}), flush=True)
        return
    read, receiver = sys.stdin.buffer.read, Receiver()

    def tell(events):
        for kind, *rest in events:
            if kind == "tune":
                line = {"tune": rest[0], "off": round(rest[1])}
            elif kind == "begin":
                line = {"begin": rest[0]}
            elif kind == "rows":
                line = {"row": rest[0], "rows": base64.b64encode(rest[1].tobytes()).decode()}
            else:
                picture, rows, call = rest
                line = {"end": picture.mode.name, "call": call, "rows": rows}
                if rows >= LOOSE:
                    out = io.BytesIO()
                    Image.fromarray(picture.rgb).save(out, "JPEG", quality=92, subsampling=0)
                    line["jpeg"] = base64.b64encode(out.getvalue()).decode()
            print(json.dumps(line), flush=True)

    while True:
        head = read(5)
        if len(head) < 5:
            return
        kind, size = struct.unpack("<cI", head)
        data = read(size)
        if kind == b"A":
            tell(receiver.feed(np.frombuffer(data, "<i2")))
        elif kind == b"S":
            tell(receiver.start(data.decode()))
        elif kind == b"T":
            receiver.turn(float(data))
        elif kind == b"X":
            tell(receiver.stop())


if __name__ == "__main__":
    main()
