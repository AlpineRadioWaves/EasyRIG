"""Reads pictures from one USB camera with the interface of the Linux kernel, video4linux.

A process of its own, so that a camera that hangs cannot hold up anything else. On standard input one line of JSON:
{"path", "size": [w, h], "fps"}. On standard output parts with their length before them (four bytes): J and JSON, or I and a JPEG.
With --list it tells which cameras there are and which sizes they offer.
"""

import ctypes
import errno
import fcntl
import json
import mmap
import os
import select
import struct
import sys
import time
from pathlib import Path

CAPTURE, STREAMING, OWN_CAPS = 0x1, 0x04000000, 0x80000000
MMAP, DISCRETE, BUFFERS = 1, 1, 3
SIZES = [(320, 240), (640, 480), (800, 600), (1280, 720), (1920, 1080)]  # for the few cameras that take any size
u8, u32 = ctypes.c_uint8, ctypes.c_uint32


def fourcc(text):
    return struct.unpack("<I", text.encode())[0]


READY, RAW = (fourcc("MJPG"), fourcc("JPEG")), fourcc("YUYV")


def record(name, *fields, base=ctypes.Structure):
    return type(name, (base,), {"_fields_": list(fields)})


# As in linux/videodev2.h; the tests compare them with the C compiler.
Capability = record("Capability", ("driver", u8 * 16), ("card", u8 * 32), ("bus_info", u8 * 32), ("version", u32), ("capabilities", u32), ("device_caps", u32), ("reserved", u32 * 3))
FmtDesc = record("FmtDesc", ("index", u32), ("type", u32), ("flags", u32), ("description", u8 * 32), ("pixelformat", u32), ("reserved", u32 * 4))
FrameSize = record("FrameSize", ("index", u32), ("pixel_format", u32), ("type", u32), ("data", u32 * 6), ("reserved", u32 * 2))
_Fmt = record("_Fmt", ("words", u32 * 50), ("align", ctypes.c_void_p), base=ctypes.Union)  # width, height, pixelformat, field, bytesperline ...
Format = record("Format", ("type", u32), ("fmt", _Fmt))
Parm = record("Parm", ("type", u32), ("words", u32 * 50))  # capability, capturemode, numerator, denominator ...
Request = record("Request", ("count", u32), ("type", u32), ("memory", u32), ("capabilities", u32), ("reserved", u32))
_Time = record("_Time", ("sec", ctypes.c_long), ("usec", ctypes.c_long))
_Place = record("_Place", ("offset", u32), ("userptr", ctypes.c_ulong), ("planes", ctypes.c_void_p), ("fd", ctypes.c_int32), base=ctypes.Union)
Buffer = record("Buffer", ("index", u32), ("type", u32), ("bytesused", u32), ("flags", u32), ("field", u32), ("timestamp", _Time), ("timecode", u32 * 4),
                ("sequence", u32), ("memory", u32), ("m", _Place), ("length", u32), ("reserved2", u32), ("request_fd", ctypes.c_int32))


def code(way, number, kind):
    """The number of a request: 1 write, 2 read, 3 both."""
    return way << 30 | ctypes.sizeof(kind) << 16 | ord("V") << 8 | number


QUERYCAP, ENUM_FMT, S_FMT, REQBUFS, QUERYBUF, QBUF, DQBUF = (code(*a) for a in ((2, 0, Capability), (3, 2, FmtDesc), (3, 5, Format), (3, 8, Request), (3, 9, Buffer), (3, 15, Buffer), (3, 17, Buffer)))
STREAMON, STREAMOFF, S_PARM, FRAMESIZES = code(1, 18, ctypes.c_int), code(1, 19, ctypes.c_int), code(3, 22, Parm), code(3, 74, FrameSize)


def ask(fd, request, what):
    fcntl.ioctl(fd, request, what)
    return what


def text(raw):
    return bytes(raw).split(b"\0", 1)[0].decode("utf-8", "replace").strip()


def capability(fd):
    """Name and bus of a camera; None for everything else that has a video device, a Raspberry Pi 5 has dozens of them."""
    cap = ask(fd, QUERYCAP, Capability())
    can = cap.device_caps if cap.capabilities & OWN_CAPS else cap.capabilities
    if not (can & CAPTURE and can & STREAMING and text(cap.bus_info).startswith("usb-")):
        return None
    return text(cap.card), text(cap.bus_info)


def each(fd, request, kind, **fields):
    for index in range(100):
        one = kind(index=index, **fields)
        try:
            yield ask(fd, request, one)
        except OSError:
            return


def offers(fd):
    """The sizes for each way of sending the pictures."""
    found = {}
    for fmt in each(fd, ENUM_FMT, FmtDesc, type=CAPTURE):
        if fmt.pixelformat in READY or fmt.pixelformat == RAW:
            sizes = []
            for size in each(fd, FRAMESIZES, FrameSize, pixel_format=fmt.pixelformat):
                if size.type != DISCRETE:
                    low_w, high_w, _, low_h, high_h, _ = size.data
                    sizes += [s for s in SIZES if low_w <= s[0] <= high_w and low_h <= s[1] <= high_h]
                    break
                sizes.append((size.data[0], size.data[1]))
            found[fmt.pixelformat] = sorted({s for s in sizes if 160 <= s[0] <= 1920 and s[1] <= 1200})
    return found


def best(found):
    """Pictures that are JPEG already cost the computer nothing."""
    for kind in (*READY, RAW):
        if found.get(kind):
            return kind, found[kind]
    return None, []


def names(folder="/dev"):
    """A name that stays the same after the next start. Two cameras of the same kind can share theirs, then the socket decides."""
    found = {}
    for part in ("by-path", "by-id"):
        for link in sorted(Path(folder, "v4l", part).glob("*")):
            found[os.path.realpath(link)] = str(link)
    return found


def cameras(folder="/dev"):
    known, found = names(folder), []
    for path in sorted(Path(folder).glob("video*"), key=lambda p: (len(p.name), p.name)):
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            who = capability(fd)
            sizes = best(offers(fd))[1] if who else []
            if sizes:
                found.append({"id": known.get(os.path.realpath(path), str(path)), "model": who[0][:60], "sizes": sizes})
        except OSError:
            continue
        finally:
            os.close(fd)
    return found


def jpeg(raw, width, height):
    """For cameras that only send raw pictures."""
    import io

    from PIL import Image
    if len(raw) < 2 * width * height:
        return None
    raw = raw[:2 * width * height]
    parts = [Image.frombytes("L", size, raw[start::step]) for size, start, step in (((width, height), 0, 2), ((width // 2, height), 1, 4), ((width // 2, height), 3, 4))]
    out = io.BytesIO()
    Image.merge("YCbCr", [parts[0], *(p.resize((width, height)) for p in parts[1:])]).save(out, "JPEG", quality=75)
    return out.getvalue()


def send(kind, data):
    sys.stdout.buffer.write(struct.pack(">I", len(data) + 1) + kind + data)
    sys.stdout.buffer.flush()


def stream(order):
    try:
        fd = os.open(order["path"], os.O_RDWR | os.O_NONBLOCK)
    except OSError as err:
        raise RuntimeError("cam_busy" if err.errno == errno.EBUSY else "cam_rights" if err.errno == errno.EACCES else "cam_gone")
    maps = []
    try:
        if not capability(fd):
            raise RuntimeError("cam_gone")
        kind, sizes = best(offers(fd))
        if not kind:
            raise RuntimeError("cam_format")
        width, height = min(sizes, key=lambda s: abs(s[0] - order["size"][0]) + abs(s[1] - order["size"][1]))
        fmt = Format(type=CAPTURE)
        fmt.fmt.words[0:4] = [width, height, kind, 0]
        ask(fd, S_FMT, fmt)
        width, height, got = fmt.fmt.words[0:3]
        if got != kind:
            raise RuntimeError("cam_format")
        try:
            parm = Parm(type=CAPTURE)
            parm.words[2:4] = [1, order["fps"]]
            ask(fd, S_PARM, parm)
        except OSError:
            pass  # it sends as fast as it likes, the rest is left out below
        count = ask(fd, REQBUFS, Request(count=BUFFERS, type=CAPTURE, memory=MMAP)).count
        for index in range(count):
            buf = ask(fd, QUERYBUF, Buffer(index=index, type=CAPTURE, memory=MMAP))
            maps.append(mmap.mmap(fd, buf.length, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=buf.m.offset))
            ask(fd, QBUF, buf)
        ask(fd, STREAMON, ctypes.c_int(CAPTURE))
        send(b"J", json.dumps({"size": [width, height]}).encode())
        pause, due, last = 1 / order["fps"], 0.0, time.monotonic()
        while True:
            ready, _, _ = select.select([fd, sys.stdin], [], [], 1)
            if sys.stdin in ready:
                return  # nobody looks any more
            if fd not in ready:
                if time.monotonic() - last > 10:
                    raise RuntimeError("cam_silent")
                continue
            try:
                buf = ask(fd, DQBUF, Buffer(type=CAPTURE, memory=MMAP))
            except BlockingIOError:
                continue
            now = last = time.monotonic()
            if now >= due - pause * 0.2 and buf.bytesused > 100 and not buf.flags & 0x40:  # 0x40: damaged on the way
                due = max(due + pause, now)
                data = maps[buf.index][:buf.bytesused]
                data = jpeg(data, width, height) if kind == RAW else data
                if data:
                    send(b"I", data)
            ask(fd, QBUF, buf)
    except ImportError:
        raise RuntimeError("cam_format")
    except OSError as err:
        # ENOSPC: other devices, the sound for example, need the bandwidth of the USB connection
        raise RuntimeError({errno.EBUSY: "cam_busy", errno.ENOSPC: "cam_usb", errno.ENODEV: "cam_gone"}.get(err.errno, "cam_silent"))
    finally:
        try:
            ask(fd, STREAMOFF, ctypes.c_int(CAPTURE))
        except OSError:
            pass
        for m in maps:
            m.close()
        os.close(fd)


def main():
    if "--list" in sys.argv:
        print(json.dumps(cameras()))
        return
    try:
        stream(json.loads(sys.stdin.readline()))
    except RuntimeError as err:
        send(b"J", json.dumps({"error": str(err)}).encode())
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()
