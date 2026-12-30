"""FreeDV with RADE V2, in a process of its own: reads the signal and makes speech of it.

The work is done by librade of the FreeDV project and by the part of freedv-backend that carries the callsign,
see freedv/README.md. In: frames of one letter, the length (4 bytes) and the data; "A" sound (16 bit, 16000 per
second). Out: the same kind of frames, "S" speech, as much of it as sound came in, and "J" the state as JSON.
For sending "C" begins with a number and the callsign, "M" is the microphone and "E" the end; "T" comes back, the signal, and "D" when all is done.
"""

import ctypes
import json
import os
import struct
import sys
from pathlib import Path

import numpy as np

RATE, SPEECH, FEATURES = 16000, 160, 36
V2, QUIET = 0x10, 0x08
FIRST, MOST = 1600, 8000  # samples of speech that wait before it begins, and at most
TOP = 31000  # the loudest sample of what is sent
LOUD = 0.35  # what the receiver likes to get, as a part of full scale
P, F = ctypes.c_void_p, ctypes.c_float
HEARD = ctypes.CFUNCTYPE(None, P, P, ctypes.c_int, P)


def folder():
    return Path(os.environ.get("EASYRIG_FREEDV", "/opt/easyrig/freedv"))


def available():
    return all((folder() / name).is_file() for name in ("librade.so", "libradetext.so"))


def pointer(array):
    return array.ctypes.data_as(P)


class Library:
    def __init__(self):
        self.rade, self.text = ctypes.CDLL(str(folder() / "librade.so")), ctypes.CDLL(str(folder() / "libradetext.so"))
        shapes = {
            "rade_initialize": (None,), "rade_open": (P, ctypes.c_char_p, ctypes.c_int), "rade_close": (None, P), "rade_nin": (ctypes.c_int, P), "rade_nin_max": (ctypes.c_int, P),
            "rade_n_features_in_out": (ctypes.c_int, P), "rade_n_tx_out": (ctypes.c_int, P), "rade_n_tx_eoo_out": (ctypes.c_int, P), "rade_rx": (ctypes.c_int, P, P, P, P, P),
            "rade_tx": (ctypes.c_int, P, P, P), "rade_tx_eoo": (ctypes.c_int, P, P), "rade_sync": (ctypes.c_int, P), "rade_freq_offset": (F, P), "rade_snrdB_3k_est": (F, P),
            "rade_mistune": (ctypes.c_int, P), "rade_rx_get_data_symbol": (F, P), "rade_tx_set_data_symbol": (None, P, F),
            "rade_speech_dec_open": (P,), "rade_speech_dec_reset": (None, P), "rade_speech_dec_frame": (None, P, P, P), "rade_speech_enc_open": (P,), "rade_speech_enc_frame": (None, P, P, P)}
        texts = {"rade_text_create": (P,), "rade_text_set_rx_callback": (None, P, HEARD, P), "rade_text_rx_symbol": (None, P, F), "rade_text_rx_reset": (None, P),
                 "rade_text_generate_tx_string": (None, P, ctypes.c_char_p, ctypes.c_int), "rade_text_tx_next_symbol": (F, P)}
        for library, wanted in ((self.rade, shapes), (self.text, texts)):
            for name, (result, *takes) in wanted.items():
                function = getattr(library, name)
                function.restype, function.argtypes = result, takes
                setattr(self, name[5:], function)
        self.initialize()


def lowpass(taps, rate):
    """Halves or doubles the rate, everything up to 3500 Hz stays."""
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * 3800 / rate * n) * np.blackman(taps)
    return (h / h.sum()).astype(np.float32)


class Receiver:
    """Sound of the radio in, speech out."""

    def __init__(self, library):
        self.lib, self.modem = library, library.open(b"", V2 | QUIET)
        self.voice, self.text = library.speech_dec_open(), library.text_create()
        if not self.modem or not self.voice or not self.text:
            raise RuntimeError("no memory")
        self._told = HEARD(self._call)  # must live as long as the library may call it
        library.text_set_rx_callback(self.text, self._told, None)
        self.taps = lowpass(63, RATE)
        self.old, self.waiting = np.zeros(len(self.taps) - 1, np.float32), np.zeros(0, np.complex64)
        self.features = np.zeros(library.n_features_in_out(self.modem), np.float32)
        self.speech, self.running, self.power = np.zeros(0, np.float32), False, 0.0
        self.sync, self.snr, self.off, self.call = False, None, None, ""

    def _call(self, _, text, length, __):
        call = ctypes.string_at(text, length).split(b"\0")[0].decode("ascii", "replace").strip()
        if call:
            self.call = call

    def feed(self, data):
        """Returns as many samples of speech as there were samples of sound."""
        sound = np.frombuffer(data, "<i2").astype(np.float32) / 32768
        # The level depends on the radio and on the sound card. This only brings it near, the library does the rest.
        power, share = float((sound ** 2).mean()) if len(sound) else 0.0, min(1.0, len(sound) / RATE)
        self.power = power if not self.power else self.power + (power - self.power) * share
        gain = LOUD / max(1e-5, self.power ** 0.5)
        whole = np.concatenate([self.old, sound])
        self.old = whole[-(len(self.taps) - 1):]
        half = np.convolve(whole, self.taps, "valid")[::2] * gain * 2  # only the real part is there, so twice as much
        self.waiting = np.concatenate([self.waiting, half.astype(np.complex64)])
        while len(self.waiting) >= (need := self.lib.nin(self.modem)):
            block, self.waiting = self.waiting[:need].copy(), self.waiting[need:]
            self._symbol(block)
        if not self.running and len(self.speech) >= FIRST:
            self.running = True
        out = np.zeros(len(sound), np.float32)
        if self.running:
            piece, self.speech = self.speech[:len(out)], self.speech[len(out):]
            out[:len(piece)] = piece
            self.running = len(piece) == len(out)
            self.speech = self.speech[-MOST:]
        return (np.clip(out, -1, 1) * 32000).astype("<i2").tobytes()

    def _symbol(self, block):
        lib, over = self.lib, ctypes.c_int(0)
        count = lib.rx(self.modem, pointer(self.features), ctypes.addressof(over), None, pointer(block))
        sync = bool(lib.sync(self.modem))
        if sync != self.sync:
            self.sync = sync
            lib.text_rx_reset(self.text)
            if sync:
                self.call = ""
                lib.speech_dec_reset(self.voice)
            else:
                self.snr = self.off = None
        if sync:
            self.snr, self.off = lib.snrdB_3k_est(self.modem), lib.freq_offset(self.modem)
        if count > 0:
            lib.text_rx_symbol(self.text, lib.rx_get_data_symbol(self.modem))
            frames = [np.zeros(SPEECH, np.float32) for _ in range(count // FEATURES)]
            for i, frame in enumerate(frames):
                lib.speech_dec_frame(self.voice, pointer(self.features[i * FEATURES:]), pointer(frame))
            self.speech = np.concatenate([self.speech, *frames])

    def state(self):
        return {"sync": self.sync, "snr": None if self.snr is None else round(self.snr), "off": None if self.off is None else round(self.off),
                "beside": 0 if self.sync else self.lib.mistune(self.modem), "call": self.call}


class Sender:
    """Speech in, the signal out: 16000 samples per second, nominally up to 1."""

    def __init__(self, library, call):
        self.lib, self.modem = library, library.open(b"", V2 | QUIET)
        self.voice, self.text = library.speech_enc_open(), library.text_create()
        call = call.upper().encode("ascii", "replace")[:32]
        library.text_generate_tx_string(self.text, call, len(call))
        self.features = np.zeros(library.n_features_in_out(self.modem), np.float32)
        self.size = len(self.features) // FEATURES * SPEECH
        self.taps, self.old = lowpass(63, RATE) * 2, np.zeros(62, np.float32)
        self.waiting = np.zeros(0, "<i2")

    def _wide(self, count, iq):
        real = np.zeros(count * 2, np.float32)
        real[::2] = iq[:count].real
        whole = np.concatenate([self.old, real])
        self.old = whole[-62:]
        return np.convolve(whole, self.taps, "valid")

    def feed(self, data):
        self.waiting, out = np.concatenate([self.waiting, np.frombuffer(data, "<i2")]), [np.zeros(0, np.float32)]
        while len(self.waiting) >= self.size:
            block, self.waiting = self.waiting[:self.size].astype(np.int16), self.waiting[self.size:]
            for i in range(self.size // SPEECH):
                self.lib.speech_enc_frame(self.voice, pointer(block[i * SPEECH:]), pointer(self.features[i * FEATURES:]))
            self.lib.tx_set_data_symbol(self.modem, self.lib.text_tx_next_symbol(self.text))
            iq = np.zeros(self.lib.n_tx_out(self.modem), np.complex64)
            out.append(self._wide(self.lib.tx(self.modem, pointer(iq), pointer(self.features)), iq))
        return np.concatenate(out)

    def end(self):
        iq = np.zeros(self.lib.n_tx_eoo_out(self.modem), np.complex64)
        return self._wide(self.lib.tx_eoo(self.modem, pointer(iq)), iq)


def main():
    read, write = sys.stdin.buffer.read, sys.stdout.buffer
    library = Library()
    receiver, sender, told, count = Receiver(library), None, None, 0

    def signal(wave):
        data = (np.clip(wave, -1, 1) * TOP).astype("<i2").tobytes()
        write.write(struct.pack("<cI", b"T", len(data)) + data)

    while True:
        head = read(5)
        if len(head) < 5:
            return
        kind, size = struct.unpack("<cI", head)
        data = read(size)
        if kind == b"C":
            number, call = data.split(b" ", 1)
            sender = Sender(library, call.decode("ascii", "replace"))
            write.write(struct.pack("<cI", b"B", len(number)) + number)  # what comes from now on belongs to it
        elif kind == b"M" and sender:
            signal(sender.feed(data))
            write.flush()
        elif kind == b"E" and sender:
            signal(sender.end())
            write.write(struct.pack("<cI", b"D", len(data)) + data)  # so that nobody takes it for the end of the next one
            write.flush()
            sender = None
        if kind != b"A":
            continue
        speech = receiver.feed(data)
        write.write(struct.pack("<cI", b"S", len(speech)) + speech)
        count += 1
        now = receiver.state()
        if now != told and (count % 5 == 0 or not told or any(now[k] != told[k] for k in ("sync", "call"))):
            told, text = now, json.dumps(now).encode()
            write.write(struct.pack("<cI", b"J", len(text)) + text)
        write.flush()


if __name__ == "__main__":
    main()
