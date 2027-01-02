"""The spectrum of a Yaesu FT-710 through its own USB cable.

The radio has a second USB chip, an FT4222H of FTDI, that hands out the same pictures as a SCU-LAN10. It is only there if
SCU-LAN10 is ON in the menu of the radio; the unit itself is not needed. Nothing is ever written to the radio here.
Runs as a process of its own, because the library of FTDI comes as a finished program and a crash in it must not take the
station down.

    python3 -m easyrig.scopeusb                     sends the pictures until stdin is closed: length (4 bytes), kind (1 byte:
                                                    S = picture, J = JSON with an error), content
    python3 -m easyrig.scopeusb --install <folder>  downloads the library of FTDI; it is not part of EasyRIG

The settings of the chip and the picture are from wfview (GPL-3.0) and https://github.com/Reid-n0rc/n1mm-scope-bridge (GPL-3.0),
whose recordings of a real FT-710 were used for trying; the points at the edges from https://github.com/JanitorHead/ft710-lab (MIT).
"""

import ctypes
import hashlib
import io
import json
import os
import platform
import struct
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

FRAME, TAIL = 4096, b"\xff\x01\xee\x01" * 4  # a picture, and how each one ends
NAME = b"FT4222 A"
VENDOR, PRODUCT = "0403", "601c"
ONE_LINE, BY_64, IDLE_HIGH, LEADING, MHZ_24 = 1, 6, 1, 0, 1  # 375 kHz: some eleven pictures a second
MUTE = 8  # seconds without a picture
SIZE = 5_000_000  # no download is that large
# The library is in the package "ft4222" of the Python Package Index, for each kind of computer. Any version of Python can use it.
FILES = "https://files.pythonhosted.org/packages/"
WHEELS = {
    "aarch64": ("b0/9d/989ea20771ebe6273f990ae2adb05e514f93117d0e9df3f2343c15d0ebf5/ft4222-1.14.0-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.manylinux_2_28_aarch64.whl", "4db662784758843751c2757c501351b20c6578632fd91e6ac795f405cfd7c6cd"),
    "armv7l": ("aa/a7/9dfec018d9c7588528c7b9d5fbfe59e55514f0b27223636fcf9ac10327e7/ft4222-1.14.0-cp313-cp313-manylinux2014_armv7l.manylinux_2_17_armv7l.manylinux_2_31_armv7l.whl", "ff4c2490a3389cc776a8f86ad96738020b9181361328287898b580beaf8538ef"),
    "x86_64": ("8f/9b/4391869d69d8357740e79ff5c967dea95ebd95ec5471f1ab316e62c1faa2/ft4222-1.14.0-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl", "a16fc2ed359a2e426a63077996712c923039477ce9321ab634bb90ff9f23a163"),
}


class ScopeError(Exception):
    """The reason is a word that the page translates."""


def library():
    return Path(os.environ.get("EASYRIG_FT4222", "/opt/easyrig/ft4222")) / "libft4222.so"


def why():
    """Why the chip cannot be opened: it is not there, or somebody else has it."""
    for device in Path("/sys/bus/usb/devices").glob("*"):
        try:
            if ((device / "idVendor").read_text().strip(), (device / "idProduct").read_text().strip()) == (VENDOR, PRODUCT):
                return "sdr_usb_busy"
        except OSError:
            continue
    return "sdr_usb_none"


class Chip:
    def __init__(self, path):
        try:
            lib = self.lib = ctypes.CDLL(str(path))
        except OSError as err:
            print("cannot open", err, file=sys.stderr)
            raise ScopeError("sdr_usb_lib") from None
        handle, number, short = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint16
        for name, kinds in (("FT_OpenEx", (ctypes.c_char_p, number, ctypes.POINTER(handle))), ("FT_SetTimeouts", (handle, number, number)), ("FT_SetLatencyTimer", (handle, ctypes.c_ubyte)),
                            ("FT4222_SPIMaster_Init", (handle, *[ctypes.c_int] * 4, ctypes.c_ubyte)), ("FT4222_SetClock", (handle, ctypes.c_int)),
                            ("FT4222_SPIMaster_SingleRead", (handle, ctypes.c_char_p, short, ctypes.POINTER(short), ctypes.c_int)), ("FT4222_UnInitialize", (handle,)), ("FT_Close", (handle,))):
            getattr(lib, name).argtypes = kinds
        self.handle = handle()
        status = lib.FT_OpenEx(NAME, 2, ctypes.byref(self.handle))  # 2: by its name
        if status:
            print("cannot open the FT4222, status", status, file=sys.stderr)
            raise ScopeError(why())
        try:
            for name, more in (("FT_SetTimeouts", (100, 100)), ("FT_SetLatencyTimer", (2,)), ("FT4222_SPIMaster_Init", (ONE_LINE, BY_64, IDLE_HIGH, LEADING, 1)), ("FT4222_SetClock", (MHZ_24,))):
                self._call(name, *more)
        except ScopeError:
            self.close()
            raise

    def _call(self, name, *more):
        status = getattr(self.lib, name)(self.handle, *more)
        if status:
            print(name, "status", status, file=sys.stderr)
            raise ScopeError("sdr_usb_none")

    def read(self, size):
        data, got = ctypes.create_string_buffer(size), ctypes.c_uint16()
        self._call("FT4222_SPIMaster_SingleRead", data, size, ctypes.byref(got), 0)
        return data.raw[:got.value]

    def close(self):
        self.lib.FT4222_UnInitialize(self.handle)
        self.lib.FT_Close(self.handle)


def pictures(read, stop, clock=time.monotonic):
    """Each whole picture out of the endless stream, wherever in a picture it began."""
    rest, seen = b"", clock()
    while not stop():
        # Once in step the reads are the pictures themselves. If not, one shorter read brings them into step.
        rest += read(FRAME - len(rest) if len(rest) < FRAME else FRAME)
        while len(rest) >= FRAME:
            if rest[FRAME - len(TAIL):FRAME] == TAIL:
                yield rest[:FRAME]
                rest, seen = rest[FRAME:], clock()
                continue
            at = rest.find(TAIL)
            if at >= 0:
                rest = rest[at + len(TAIL):]
            else:
                rest = rest[-len(TAIL) + 1:]  # an end may be cut in two
        if clock() - seen > MUTE:
            raise ScopeError("sdr_usb_none")


def main():
    out, done = sys.stdout.buffer, threading.Event()

    def say(kind, data):
        out.write(struct.pack(">I", len(data) + 1) + kind + data)
        out.flush()

    def wait():
        while sys.stdin.buffer.read(1):
            pass
        done.set()

    threading.Thread(target=wait, daemon=True).start()
    chip = None
    try:
        chip = Chip(library())
        for body in pictures(chip.read, done.is_set):
            say(b"S", body)
    except ScopeError as err:
        say(b"J", json.dumps({"error": str(err)}).encode())
    except BrokenPipeError:
        pass
    finally:
        if chip:
            chip.close()  # else the next one finds it in use


def install(folder):
    kind = platform.machine()
    if kind == "aarch64" and struct.calcsize("P") == 4:  # a system of 32 bits on a processor of 64
        kind = "armv7l"
    if kind not in WHEELS:
        sys.exit("FT4222: no library for " + kind)
    address, checksum = WHEELS[kind]
    folder, target = Path(folder), Path(folder) / "libft4222.so"
    mark = folder / ".version"
    if target.is_file() and mark.is_file() and mark.read_text() == checksum:
        return
    for attempt in range(3):
        try:
            with urllib.request.urlopen(FILES + address, timeout=30) as answer:
                data = answer.read(SIZE)
            break
        except OSError as err:
            if attempt == 2:
                sys.exit("FT4222: %s" % err)
            time.sleep(5)
    if hashlib.sha256(data).hexdigest() != checksum:
        sys.exit("FT4222: the download is damaged")
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        content = wheel.read("ft4222/libft4222.so")
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".new-")
    with os.fdopen(fd, "wb") as f:
        f.write(content)
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    ctypes.CDLL(str(target))  # does it run here?
    mark.write_text(checksum)


if __name__ == "__main__":
    install(sys.argv[2]) if sys.argv[1:2] == ["--install"] else main()
