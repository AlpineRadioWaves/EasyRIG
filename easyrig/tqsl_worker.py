"""Signs QSOs for LoTW with the library of TrustedQSL (TQSL) by the ARRL. Its window is not needed.

A process of its own: a fault in the library must not take EasyRIG with it, and TQSL finds its files by
the environment. Called as  tqsl_worker <folder> <what>, reads one line of JSON, writes lines of JSON.
"""

import base64
import ctypes
import glob
import json
import os
import sys
from ctypes import byref, c_char_p, c_int, c_long, c_void_p

LIBRARIES = ("/usr/lib/trustedqsl/libtqsllib.so", "/usr/lib/libtqsllib.so", "/usr/lib/*/libtqsllib.so*", "/usr/lib/trustedqsl/libtqsllib.so*", "/usr/local/lib/libtqsllib.so*")
NAME = "EasyRIG"  # of the station location in the files of TQSL
PASSWORD, SIGNINIT, DUPLICATE, NEW_DB = 24, 23, 37, 47  # tQSL_Error, see tqslerrno.h
FATAL = (1, 2, 16, 32, 38, 41, 42, 43)  # system, OpenSSL, memory, configuration, data base, files
WITHKEYS, EXPIRED, SUPERSEDED = 1, 2, 4


class Date(ctypes.Structure):
    _fields_ = [("year", c_int), ("month", c_int), ("day", c_int)]

    def __str__(self):
        return "%04d-%02d-%02d" % (self.year, self.month, self.day) if self.year else ""


def library():
    """The file of the library, or None."""
    return next((path for pattern in LIBRARIES for path in sorted(glob.glob(pattern))), None)


class Fault(Exception):
    pass


class Tqsl:
    def __init__(self):
        path = library()
        if not path:
            raise Fault("tqsl_missing")
        self.lib = ctypes.CDLL(path)
        for name in ("tqsl_getErrorString", "tqsl_getConverterGABBI", "tqsl_getConverterRecordText"):
            getattr(self.lib, name).restype = c_char_p
        self.lib.tqsl_getConverterGABBI.argtypes = self.lib.tqsl_getConverterRecordText.argtypes = [c_void_p]
        self.check(self.lib.tqsl_init())

    @property
    def error(self):
        return c_int.in_dll(self.lib, "tQSL_Error").value

    def text(self):
        return (self.lib.tqsl_getErrorString() or b"").decode("utf-8", "replace")

    def check(self, result):
        if result:
            number, text = self.error, self.text()
            raise Fault("tqsl_password" if number == PASSWORD else "tqsl: " + text)

    def version(self):
        numbers = [c_int() for _ in range(4)]
        self.lib.tqsl_getVersion(byref(numbers[0]), byref(numbers[1]))
        self.lib.tqsl_getConfigVersion(byref(numbers[2]), byref(numbers[3]))
        return "%d.%d, %d.%d" % tuple(n.value for n in numbers)

    def certificates(self, flags=0):
        """Handles of the certificates in the folder."""
        found, count = ctypes.POINTER(c_void_p)(), c_int()
        self.check(self.lib.tqsl_selectCertificates(byref(found), byref(count), None, 0, None, None, flags))
        self._list, self._count = found, count  # freed when the process ends
        return [c_void_p(found[i]) for i in range(count.value)]

    def about(self, cert):
        call, dxcc, serial, dates = ctypes.create_string_buffer(64), c_int(), c_long(), {}
        self.check(self.lib.tqsl_getCertificateCallSign(cert, call, len(call)))
        self.check(self.lib.tqsl_getCertificateDXCCEntity(cert, byref(dxcc)))
        self.lib.tqsl_getCertificateSerial(cert, byref(serial))
        for key, name in (("first", "QSONotBeforeDate"), ("last", "QSONotAfterDate"), ("until", "NotAfterDate")):
            date = Date()
            dates[key] = "" if getattr(self.lib, "tqsl_getCertificate" + name)(cert, byref(date)) else str(date)
        old, gone, bare = c_int(), c_int(), c_int()
        self.lib.tqsl_isCertificateExpired(cert, byref(old))
        self.lib.tqsl_isCertificateSuperceded(cert, byref(gone))
        self.lib.tqsl_getCertificateKeyOnly(cert, byref(bare))
        return {"call": call.value.decode(), "dxcc": dxcc.value, "serial": serial.value, **dates, "expired": bool(old.value), "replaced": bool(gone.value), "waiting": bool(bare.value)}

    def certs(self):
        """All certificates that have a key here."""
        out = []
        for cert in self.certificates(WITHKEYS | EXPIRED | SUPERSEDED):
            try:
                out.append(self.about(cert))
            except Fault:
                continue
        return out

    def take(self, raw, password):
        """Certificate and key from the .p12 file that TQSL saves."""
        kind = ctypes.CFUNCTYPE(c_int, c_int, c_char_p, c_void_p)
        said = kind(lambda what, text, user: 0)  # every certificate of the chain may come in
        self.check(self.lib.tqsl_importPKCS12Base64(base64.encodebytes(raw), password.encode(), None, None, said, None))

    def sign(self, adif, place, call, dxcc):
        """The signed file as text, how many QSOs are in it, and which records were not taken: [[text, why]]."""
        lib = self.lib
        inside = "".join("<%s>%s</%s>" % (key, value, key) for key, value in place.items() if value)
        with open(os.path.join(os.environ["TQSLDIR"], "station_data"), "w", encoding="ascii") as file:
            file.write('<StationDataFile>\n<StationData name="%s">%s</StationData>\n</StationDataFile>\n' % (NAME, inside))
        where = c_void_p()
        self.check(lib.tqsl_getStationLocation(byref(where), NAME.encode()))
        certs = [c for c in self.certificates() if (lambda a: a["call"] == call and a["dxcc"] == dxcc)(self.about(c))]
        if not certs:
            raise Fault("tqsl_nocert")
        chosen = (c_void_p * len(certs))(*[c.value for c in certs])
        self.conv = c_void_p()
        self.check(lib.tqsl_beginADIFConverter(byref(self.conv), adif.encode(), chosen, len(certs), where))
        lib.tqsl_setConverterAllowBadCall(self.conv, 0)
        lib.tqsl_setConverterAllowDuplicates(self.conv, 0)
        lib.tqsl_setConverterAppName(self.conv, b"EasyRIG")
        out, count, refused, idle = [], 0, [], 0
        while True:
            c_int.in_dll(lib, "tQSL_Error").value = 0
            part = lib.tqsl_getConverterGABBI(self.conv)
            if part is not None:
                out.append(part.decode("utf-8", "replace"))
                count += "tCONTACT" in out[-1]
                idle = 0
                continue
            number = self.error
            if not number:
                break  # the end of the file
            text = self.text()
            record = (lib.tqsl_getConverterRecordText(self.conv) or b"").decode("utf-8", "replace")
            idle += 1  # the same fault without end
            if number in FATAL or idle > 3 * 50000:
                raise Fault("tqsl: " + text)
            if number == SIGNINIT:
                cert = c_void_p()
                self.check(lib.tqsl_getConverterCert(self.conv, byref(cert)))
                self.check(lib.tqsl_beginSigning(cert, None, None, None))
            elif number != NEW_DB:
                refused.append([record, "duplicate" if number == DUPLICATE else text])
        return "\n".join(out) + "\n", count, refused

    def finish(self, good):
        """Remembers the QSOs as uploaded, or forgets about them."""
        (self.lib.tqsl_converterCommit if good else self.lib.tqsl_converterRollBack)(self.conv)
        self.lib.tqsl_endConverter(byref(self.conv))


def main():
    folder, what = sys.argv[1:3]
    os.makedirs(folder, 0o700, exist_ok=True)
    os.umask(0o077)
    os.environ.update(TQSLDIR=folder, HOME=folder)
    say = lambda data: print(json.dumps(data), flush=True)
    try:
        data = json.loads(sys.stdin.readline() or "{}")
        tqsl = Tqsl()
        if what == "take":
            tqsl.take(base64.b64decode(data["p12"]), data.get("password", ""))
            say({"certs": tqsl.certs()})
        elif what == "list":
            say({"certs": tqsl.certs(), "version": tqsl.version()})
        elif what == "sign":
            text, count, refused = tqsl.sign(data["adif"], data["place"], data["call"], data["dxcc"])
            say({"text": text, "count": count, "refused": refused})
            tqsl.finish(sys.stdin.readline().strip() == "good")  # when the file has arrived, or not
            say({"done": True})
    except Fault as err:
        say({"error": str(err)})
    except Exception as err:  # the page shows it, nothing is lost by it
        say({"error": "tqsl: %s" % type(err).__name__})


if __name__ == "__main__":
    main()
