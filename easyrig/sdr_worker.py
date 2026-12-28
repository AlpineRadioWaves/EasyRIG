"""Reads the external SDR and turns its samples into spectrum lines. Runs as a process of its own, because the
drivers come from many hands and a crash in one of them must not take the station down.

    python3 -m easyrig.sdr_worker --list     the receivers that are plugged in, as JSON
    python3 -m easyrig.sdr_worker            settings and commands as JSON lines on stdin, see main()

Answers on stdout: length (4 bytes), kind (1 byte: J = JSON, S = spectrum line), content.
"""

import json
import math
import os
import queue
import socket
import struct
import sys
from pathlib import Path
import threading
import time

COLUMNS = 1024
RATE = 2_048_000
PER_SECOND = 12
FLOOR, STEP = -150.0, 0.5  # dB of value 0, dB per unit
LARGEST = 1 << 17
NOT_RADIOS = ("audio", "null")  # sound cards show up in SoapySDR too
LOWEST = 24_000_000  # below this the tuner of an RTL-SDR does not work


class SdrError(Exception):
    """The reason is a word that the page translates."""


class Soapy:
    """Everything that SoapySDR supports: RTL-SDR, Airspy, SDRplay, HackRF, LimeSDR, Pluto ..."""

    def __init__(self, conf):
        import numpy
        import SoapySDR
        self.np, self.api = numpy, SoapySDR
        self.rx, self.direct = SoapySDR.SOAPY_SDR_RX, None
        wanted = dict(p.split("=", 1) for p in conf["device"].split(",") if "=" in p)
        found = [d for d in enumerate_soapy(SoapySDR) if all(d.get(k) == v for k, v in wanted.items())]
        if not found:
            raise SdrError("sdr_missing")
        self.info = found[0]
        try:
            # Not the dict itself: newer versions take that for a list of devices, open this one and then fail at the rest.
            self.dev = SoapySDR.Device(SoapySDR.SoapySDRKwargs(self.info))
        except RuntimeError as err:
            print("cannot open:", err, file=sys.stderr, flush=True)
            raise SdrError("sdr_open") from None
        self.antennas = list(self.dev.listAntennas(self.rx, 0))
        self.rate = pick_rate([(r.minimum(), r.maximum()) for r in self.dev.getSampleRateRange(self.rx, 0)])
        self.dev.setSampleRate(self.rx, 0, self.rate)
        self.rate = self.dev.getSampleRate(self.rx, 0) or self.rate
        self.can_agc = self.dev.hasGainMode(self.rx, 0)
        # A V4 stick (tuner R828D) brings its own converter for shortwave.
        self.may_direct = conf["direct"] and self.info.get("driver") == "rtlsdr" and "R828D" not in str(self.info.get("tuner", ""))
        self.stream = self.dev.setupStream(self.rx, SoapySDR.SOAPY_SDR_CF32)
        self.block = self.np.zeros(16384, self.np.complex64)
        self.dev.activateStream(self.stream)

    def tune(self, hz):
        if self.may_direct and (hz < LOWEST) != bool(self.direct):
            self.direct = hz < LOWEST
            self.dev.writeSetting("direct_samp", "2" if self.direct else "0")
        self.dev.setFrequency(self.rx, 0, float(hz))

    def gain(self, percent):
        if self.can_agc:
            self.dev.setGainMode(self.rx, 0, percent < 0)
        if percent >= 0 or not self.can_agc:
            r = self.dev.getGainRange(self.rx, 0)
            share = (percent if percent >= 0 else 60) / 100
            if self.info.get("driver") == "sdrplay":  # there the numbers say how much weaker it gets
                share = 1 - share
            self.dev.setGain(self.rx, 0, r.minimum() + (r.maximum() - r.minimum()) * share)

    def antenna(self, name):
        if name in self.antennas:
            self.dev.setAntenna(self.rx, 0, name)

    def read(self):
        got = self.dev.readStream(self.stream, [self.block], len(self.block), timeoutUs=1_000_000)
        if got.ret == self.api.SOAPY_SDR_OVERFLOW:
            return self.block[:0]
        if got.ret <= 0:
            raise SdrError("sdr_silent")
        return self.block[:got.ret]

    def close(self):
        self.dev.deactivateStream(self.stream)
        self.dev.closeStream(self.stream)


class RtlTcp:
    """rtl_tcp or a program that speaks like it, on another computer in the network."""

    antennas = []
    can_agc = True

    def __init__(self, conf):
        import numpy
        self.np, self.direct, self.may_direct = numpy, None, conf["direct"]
        host, port = conf["device"].split("=", 1)[1].rsplit(":", 1)
        try:
            self.link = socket.create_connection((host, int(port)), 5)
            head = self._exactly(12)
        except OSError:
            raise SdrError("sdr_network") from None
        if head[:4] != b"RTL0":
            raise SdrError("sdr_network")
        if struct.unpack(">I", head[4:8])[0] == 6:  # R828D, see above
            self.may_direct = False
        self.rate = RATE
        self._set(2, self.rate)

    def _exactly(self, size):
        data = bytearray()
        while len(data) < size:
            part = self.link.recv(size - len(data))
            if not part:
                raise OSError("closed")
            data += part
        return bytes(data)

    def _set(self, what, value):
        self.link.sendall(struct.pack(">BI", what, int(value) & 0xFFFFFFFF))

    def tune(self, hz):
        if self.may_direct and (hz < LOWEST) != bool(self.direct):
            self.direct = hz < LOWEST
            self._set(9, 2 if self.direct else 0)
        self._set(1, max(0, hz))

    def gain(self, percent):
        self._set(3, percent >= 0)
        self._set(8, percent < 0)
        if percent >= 0:
            self._set(4, 496 * percent / 100)

    def antenna(self, name):
        pass

    def read(self):
        try:
            raw = self._exactly(32768)
        except OSError:
            raise SdrError("sdr_silent") from None
        return (self.np.frombuffer(raw, self.np.uint8).astype(self.np.float32) / 127.5 - 1).view(self.np.complex64)

    def close(self):
        self.link.close()


def enumerate_soapy(api):
    return [d for d in (dict(x) for x in api.Device.enumerate()) if d.get("driver") not in NOT_RADIOS]


def pick_rate(ranges):
    """About 2 MHz: enough to see the whole band, little enough for a Raspberry Pi."""
    if not ranges or any(low <= RATE <= high for low, high in ranges):
        return RATE
    above = [low for low, _ in ranges if low > RATE]
    below = [high for _, high in ranges if high < RATE]
    # 2.0 instead of 2.048 MHz is fine, 0.25 is not if 2.5 is possible.
    if below and (max(below) >= RATE * 0.9 or not above):
        return max(below)
    return min(above)


def list_devices():
    try:
        import numpy  # noqa: F401
        import SoapySDR
    except ImportError:
        return {"error": "sdr_support", "devices": []}
    found = []
    for d in enumerate_soapy(SoapySDR):
        keys = [k for k in ("driver", "remote", "serial") if d.get(k)]
        if "serial" not in keys and d.get("label"):
            keys.append("label")
        if any("," in str(d[k]) for k in keys):
            continue
        found.append({"id": ",".join("%s=%s" % (k, d[k]) for k in keys), "name": (d.get("label") or d.get("product") or d["driver"])[:80]})
    return {"devices": found, "hint": sdrplay_hint(found)}


def sdrplay_hint(found, usb="/sys/bus/usb/devices", libraries=("/usr/local/lib", "/usr/lib")):
    """Why a receiver of SDRplay that is plugged in cannot be used: the driver of its maker is missing, or it does not answer."""
    if any(d["id"].startswith("driver=sdrplay") for d in found):
        return ""
    if not any(p.read_text().strip() == "1df7" for p in Path(usb).glob("*/idVendor")):
        return ""
    return "sdr_busy" if any(any(Path(d).glob("libsdrplay_api.so*")) for d in libraries) else "sdr_driver"


class Spectrum:
    def __init__(self, numpy, rate):
        self.np, self.rate = numpy, rate
        self.ring, self.fill = numpy.zeros(LARGEST, numpy.complex64), 0
        self._windows = {}

    def add(self, samples):
        n = len(samples)
        if n >= LARGEST:
            samples, n = samples[-LARGEST:], LARGEST
        self.ring[:-n or None] = self.ring[n:].copy()
        if n:
            self.ring[-n:] = samples
        self.fill = min(LARGEST, self.fill + n)

    def line(self, tuned, low, high):
        """Levels from low to high in COLUMNS steps; None while there are not enough samples."""
        np = self.np
        size = 1 << max(10, min(17, math.ceil(math.log2(self.rate / (high - low) * COLUMNS))))
        if self.fill < size:
            return None
        if size not in self._windows:
            w = np.blackman(size).astype(np.float32)
            self._windows[size] = w / w.sum()
        parts = min(8, self.fill // size)
        data = self.ring[LARGEST - parts * size:].reshape(parts, size)
        data = data - data.mean()  # most receivers have a false carrier in the middle
        power = np.abs(np.fft.fftshift(np.fft.fft(data * self._windows[size], axis=1), axes=1)) ** 2
        power = power.mean(axis=0)
        # Columns outside of what the receiver delivers stay empty.
        edges = (low - tuned + self.rate / 2 + np.arange(COLUMNS) * (high - low) / COLUMNS) / self.rate * size
        inside = (edges >= 0) & (edges < size)
        levels = np.maximum.reduceat(power, np.clip(edges, 0, size - 1).astype(np.int64))
        levels[-1] = power[int(np.clip(edges[-1], 0, size - 1))]
        out = (10 * np.log10(levels + 1e-20) - FLOOR) / STEP
        return np.where(inside, np.clip(out, 0, 255), 0).astype(np.uint8)


def main():
    # Drivers print to stdout; keep that away from the data.
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)

    def send(kind, data):
        out.write(struct.pack(">IB", len(data) + 1, ord(kind)) + data)
        out.flush()

    if "--list" in sys.argv:
        out.write(json.dumps(list_devices()).encode())
        out.flush()
        return
    conf = json.loads(sys.stdin.readline())
    orders = queue.Queue()

    def listen():
        for line in sys.stdin:
            orders.put(json.loads(line))
        orders.put(None)

    threading.Thread(target=listen, daemon=True).start()
    source = None
    try:
        try:
            source = RtlTcp(conf) if conf["device"].startswith("rtl_tcp=") else Soapy(conf)
        except ImportError:
            raise SdrError("sdr_support") from None
        send("J", json.dumps({"rate": source.rate, "antennas": source.antennas}).encode())
        spectrum, now, due, skip = Spectrum(source.np, source.rate), {}, 0, 0
        while True:
            # Settings: tune, low and high in Hz at the receiver, flip, gain, antenna; start and span are only passed on.
            new = {}
            while not orders.empty():
                order = orders.get()
                if order is None:
                    return
                new.update(order)
            if "antenna" in new and new["antenna"] != now.get("antenna"):
                source.antenna(new["antenna"])
            if "gain" in new and new["gain"] != now.get("gain"):
                source.gain(new["gain"])
            if "tune" in new and new["tune"] != now.get("tune"):
                source.tune(new["tune"])
                spectrum.fill, skip = 0, int(source.rate * 0.04)  # what is still on its way belongs to the old frequency
            now.update(new)
            samples = source.read()
            if skip > 0:
                skip -= len(samples)
                continue
            spectrum.add(samples)
            if "tune" not in now or time.monotonic() < due:
                continue
            line = spectrum.line(now["tune"], now["low"], now["high"])
            if line is None:
                continue
            due = time.monotonic() + 1 / PER_SECOND
            send("S", struct.pack("<dd", now["start"], now["span"]) + (line[::-1] if now["flip"] else line).tobytes())
    except SdrError as err:
        send("J", json.dumps({"error": str(err)}).encode())
    except BrokenPipeError:
        pass
    finally:
        if source:
            source.close()


if __name__ == "__main__":
    main()
