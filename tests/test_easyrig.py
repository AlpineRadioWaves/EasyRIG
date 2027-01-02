"""python3 -m unittest discover tests   (needs aiohttp and openssl; the radio test needs Hamlib)"""

import logging
import gzip
import array
import asyncio
import importlib.util
import base64
import contextlib
import copy
import datetime
import hashlib
import difflib
import io
import ipaddress
import itertools
import json
import math
import termios
import pty
import random
import os
import re
import shutil
import socket
import sqlite3
import ssl
import struct
import subprocess
import tarfile
import tempfile
import threading
import tty
import time
import types
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import aiohttp
import numpy as np
from aiohttp import web

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]

import easyrig
from easyrig import acme, ardop, audio, auth, backup, bands, beacon, bluetooth, camera, camera_worker, diary, civ, club, cluster, cw, device, drafts, export, files, filters, finder, cwread, forms, fox, closing, freedv, freedv_worker, ft, ftx, hamlib, js8, js8_worker, js8box, js8text, network, keyer, level, localweather, logins, lookup, mfa, morse, mail, mailbox, origin, packet, pactor, pat, places, power, prefs, ptlevel, reach, scopeusb, restore, psk, psk_worker, qr, pskcode, psktext, rig, rotor, rtty, baudot, sculan as lan, sdr, sdr_worker, sets, sstv, sstvcode, steppir, stick, textmode, tx, ultrabeam, update, upload, vara, weather, winlink, xota
from easyrig import awards, lotw, tqsl_worker
from easyrig import app as server
from easyrig.app import Server, called
from easyrig.bands import band_of
from easyrig.certs import CertError, Certificates, check_upload, covers
from easyrig.config import DEFAULTS, Config
from easyrig.countries import country
from easyrig.device import NoDevice
from easyrig.mailbox import MailError
from easyrig.logbook import LogError, Logbook, clean
from easyrig.tasks import end, gone, over, within
from fake_acme import FakeAcme
from fake_air import Air, Station
from fake_noaa import FakeNoaa
from fake_xota import FakeSpots
from fake_devices import FakeMail, FakeRotator, FakeRcu06, FakeRtlTcp, FakeSteppir, FakeUltrabeam
from fake_ftdx10 import FTDX101, FakeRadio
from fake_icom import FakeIcom
from fake_ptc import FakeModem, Network
from fake_smtp import FakeSmtp
from fake_sculan import FakeScuLan, tool as sculan

PASSWORD = "correct horse"


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)


class LogTest(Folder):
    def entry(self, **more):
        return {"call": "oe1abc", "freq": 14205000, "mode": "USB", "rst_sent": "59", "rst_rcvd": "57", **more}

    def test_round_trip(self):
        one = Logbook(self.dir)
        one.add(self.entry(name="Jörg", ref="OE/ST-123", time="2026-12-24 10:11:12"))
        one.add(self.entry(call="DL1XYZ", freq=7074000, mode="FT8", time="2026-12-25 10:11:12"))
        text = one.adif({"call": "OE4JHW", "locator": "JN87"})
        self.assertIn("<CALL:6>OE1ABC", text)
        other = self.dir / "b"
        other.mkdir()
        two = Logbook(other)
        self.assertEqual(two.import_text(text)["added"], 2)
        self.assertEqual(two.import_text(text)["known"], 2)
        rows = two.find()[1]
        self.assertEqual({r["call"] for r in rows}, {"OE1ABC", "DL1XYZ"})
        self.assertIn("Jörg", [r["name"] for r in rows])

    def test_references(self):
        log = Logbook(self.dir)
        refs = {"iota": "EU-001", "sota": "OE/ST-123", "wwff": "OEFF-0123", "pota": "AT-1234", "bota": "B/G-1234", "tota": "OKR-0123"}
        log.add(self.entry(qth="Graz", time="2026-12-24 10:11:12", **refs))
        other = self.dir / "b"
        other.mkdir()
        two = Logbook(other)
        two.import_text(log.adif({}))
        row = two.find()[1][0]
        self.assertEqual({k: row[k] for k in refs}, refs)
        self.assertEqual((row["qth"], row["country"]), ("Graz", "Austria"))
        self.assertEqual(two.known("OE1ABC/P")["qth"], "Graz")

    def test_old_logbook(self):
        db = sqlite3.connect(self.dir / "logbook.sqlite3")  # as version 0.3 made it
        db.execute("CREATE TABLE qso (id INTEGER PRIMARY KEY, time TEXT NOT NULL, freq INTEGER NOT NULL DEFAULT 0, " + ", ".join(
            "%s TEXT NOT NULL DEFAULT ''" % c for c in "call name band mode submode rst_sent rst_rcvd locator ref comment".split()) + ")")
        db.execute("INSERT INTO qso (time, call, band, mode, ref) VALUES ('2026-12-26 10:00:00', 'OE1ABC', '20 m', 'CW', 'OE/ST-123')")
        db.commit()
        db.close()
        log = Logbook(self.dir)
        log.add(self.entry(pota="AT-1234"))
        self.assertEqual([r["ref"] or r["pota"] for r in log.find()[1]], ["AT-1234", "OE/ST-123"])

    def test_data_needs_a_mode(self):
        with self.assertRaises(LogError):
            clean(self.entry(mode="PKTUSB"))

    def test_bad_call(self):
        with self.assertRaises(LogError):
            clean(self.entry(call="<b>"))

    def test_pages(self):
        log = Logbook(self.dir)
        for i in range(60):
            log.add(self.entry(time="2026-12-24 10:%02d:12" % i))
        pages = [log.find(limit=25, skip=skip) for skip in (0, 25, 50, 75)]
        self.assertEqual([(total, len(rows)) for total, rows in pages], [(60, 25), (60, 25), (60, 10), (60, 0)])
        self.assertEqual(len({r["id"] for _, rows in pages for r in rows}), 60)

    def test_import_tells_how_far(self):
        one, seen = Logbook(self.dir), []
        for i in range(600):
            one.add(self.entry(time="2026-12-%02d 10:%02d:12" % (1 + i // 60, i % 60)))
        (self.dir / "b").mkdir()
        two = Logbook(self.dir / "b")
        self.assertEqual(two.import_text(one.adif({}), lambda *now: seen.append(now)), {"added": 600, "known": 0, "filled": 0, "bad": 0})
        self.assertEqual(seen, [(250, 600), (500, 600), (600, 600)])
        with self.assertRaisesRegex(LogError, "lg_format"):
            two.import_text("a letter")

    def test_cabrillo(self):
        log = Logbook(self.dir)
        text = """START-OF-LOG: 3.0
CONTEST: ANY-CONTEST
QSO: 21042 CW 1997-11-01 2102 N5KO          3   B 74 STX K9ZO          2   A 69 IL
QSO: 14000 PH 1999-03-06 0711 HC8N           59 700    W1AW           59 CT     0
X-QSO: 14200 PH 1999-03-06 0713 OE4JHW 59 15 DL1ABD 59 28
QSO: 144 PH 2026-09-05 1500 OE4JHW 59 001 JN87DQ DL1ABC/P 59 023 JN58AA
QSO: 14074 DG 2026-09-05 1500 OE4JHW JN87 K1ABC FN42
QSO: 7000 RY 2026-09-05 1500 OE4JHW 599 001 9A1A 599 1234 1
QSO: 7000 broken
END-OF-LOG:"""
        self.assertEqual(log.import_text(text), {"added": 5, "known": 0, "filled": 0, "bad": 1})
        rows = {r["call"]: r for r in log.find()[1]}
        self.assertEqual(set(rows), {"K9ZO", "W1AW", "DL1ABC/P", "K1ABC", "9A1A"})
        portable = rows["DL1ABC/P"]
        self.assertEqual([portable[k] for k in ("band", "mode", "rst_sent", "rst_rcvd", "locator", "comment")], ["2 m", "SSB", "59", "59", "JN58AA", "ANY-CONTEST OE4JHW, TX 001 JN87DQ, RX 023 JN58AA"])
        self.assertEqual((rows["K1ABC"]["locator"], rows["9A1A"]["mode"], rows["K9ZO"]["rst_rcvd"]), ("FN42", "RTTY", ""))
        # Out again: the exchanges are still there, and nothing gets in twice.
        out = log.cabrillo({"call": "OE4JHW"}, "any", "", "LOW")
        self.assertRegex(out, r"QSO:   144 PH 2026-09-05 1500 OE4JHW +59 001 JN87DQ DL1ABC/P +59 023 JN58AA\r\n")
        self.assertIn("CATEGORY-POWER: LOW\r\n", out)
        self.assertEqual(log.import_text(out)["known"], 5)
        self.assertRegex(log.cabrillo({"call": "OE4JHW"}, "any", "#", start="2026-09-05"), r"OE4JHW +59 001 +DL1ABC/P")
        with self.assertRaisesRegex(LogError, "lg_own"):
            log.cabrillo({})
        # The voice QSO is in the log as USB; the contest log only says PH.
        log.add(self.entry(time="2026-12-24 10:11:12"))
        self.assertEqual(log.import_text("QSO: 14200 PH 2026-12-24 1011 OE4JHW 59 1 OE1ABC 59 2")["known"], 1)

    def adif(self, *fields):
        return "<EOH>" + "".join("<%s:%d>%s" % (k, len(v), v) for k, v in fields) + "<EOR>"

    def test_import_completes(self):
        log = Logbook(self.dir)
        log.add(self.entry(call="W1AW", name="", time="2026-12-24 10:11:12"))
        what = [("CALL", "W1AW"), ("QSO_DATE", "20261224"), ("TIME_ON", "101100"), ("BAND", "20m"), ("MODE", "SSB")]
        more = [("NAME", "Hiram"), ("DXCC", "291"), ("COUNTRY", "ANYTHING"), ("STATE", "CT"), ("CQZ", "5"), ("COMMENT", "x"), ("QSL_RCVD", "Y"), ("EQSL_QSL_RCVD", "N")]
        self.assertEqual(log.import_text(self.adif(*what, *more)), {"added": 0, "known": 1, "filled": 1, "bad": 0})
        # A report of LoTW: only the kind of mode, and QSL_RCVD means LoTW.
        report = [*what[:4], ("MODE", "PHONE"), ("APP_LoTW_RXQSL", "2026-12-25"), ("QSL_RCVD", "Y")]
        self.assertEqual(log.import_text(self.adif(*report[:4], ("MODE", "SSB"), *report[5:]))["filled"], 1)
        self.assertEqual(log.import_text(self.adif(*what, *more))["filled"], 0)
        row = log.find()[1][0]
        self.assertEqual([row[k] for k in ("submode", "name", "country", "state", "cqz", "confirmed", "comment")], ["USB", "Hiram", "United States", "CT", "5", "LC", ""])
        text = log.adif({})
        for part in ("<STATE:2>CT", "<LOTW_QSL_RCVD:1>Y", "<QSL_RCVD:1>Y", "<DXCC:3>291"):
            self.assertIn(part, text)

    def test_awards(self):
        self.assertEqual(len(awards.NUMBER), 340)
        for call, wanted in {"OE4JHW/P": "OE4", "N8BJQ/KH9": "KH9", "PA/N8BJQ": "PA0", "XEFTJW": "XE0", "W1AW/4": "W4", "LY1000A": "LY1000", "3DA0RS": "3DA0", "HG19X": "HG19", "DL/OE4JHW": "DL0"}.items():
            self.assertEqual(awards.prefix(call), wanted)
        log, home = Logbook(self.dir), {"call": "OE4JHW", "locator": "JN87DQ"}
        add = lambda call, minute, **more: log.add(self.entry(call=call, time="2026-12-24 10:%02d:00" % minute, **more))
        add("W1AW", 1, state="DC", confirmed="L")
        add("W1AW", 2, freq=7100000, state="ct")
        add("W2ABC", 3)
        add("IT9ABC", 4, state="PA", confirmed="E")
        add("DL1ABC", 5, dok="C01", locator="JO31AA", sat="RS-44")
        add("OE1ABC/MM", 6)
        add("HB9ABC", 7, state="ZH", pota="CH-0001,CH-0002")
        got = {a["id"]: a for a in log.awards.overview(home)["awards"]}
        want = {"dxcc": (4, 1, 340, 0), "was": (2, 1, 50, 1), "wae": (3, 0, 73, 0), "waip": (1, 0, 110, 0), "dok": (1, 0, 0, 0), "dl": (1, 0, 40, 0), "pota": (2, 0, 0, 0), "h26": (1, 0, 26, 0), "waz": (3, 1, 40, 1), "rover": (3, 0, 25, 0)}
        self.assertEqual({k: tuple(got[k][x] for x in ("worked", "confirmed", "total", "unknown")) for k in want}, want)
        was = log.awards.one("was", home)
        self.assertEqual({r["key"]: r["cells"] for r in was["rows"] if r["cells"]}, {"CT": {"40 m": [1, 0]}, "MD": {"20 m": [1, 1]}})
        self.assertEqual(len(was["rows"]), 50)
        self.assertEqual({a["id"]: a["confirmed"] for a in log.awards.overview(home, by="any")["awards"]}["waip"], 1)
        self.assertEqual(log.awards.overview(home, band="40 m")["awards"][0]["worked"], 1)
        self.assertEqual([r["call"] for r in log.rows(log.awards.qsos("was", None, home))], ["W2ABC"])
        # A change of the log is seen at once.
        lacking = log.awards.qsos("was", None, home)[0]
        log.update(lacking, {"state": "NY", "confirmed": "C"})
        self.assertEqual({a["id"]: (a["worked"], a["confirmed"], a["unknown"]) for a in log.awards.overview(home)["awards"]}["was"], (3, 2, 0))

    def test_csv_has_no_formulas(self):
        log = Logbook(self.dir)
        log.add(self.entry(name='=HYPERLINK("http://x")'))
        self.assertNotIn(',=HYP', log.csv())
        self.assertNotIn(',"=HYP', log.csv())



def chain(folder, names="DNS:station.example.org,DNS:*.oe4xba.example", days=90):
    """An authority, one below it, and a certificate: as the public ones are made."""
    run = lambda *args: subprocess.run(["openssl", *args], check=True, capture_output=True, cwd=folder)
    for name, above, more in (("root", "", "basicConstraints=critical,CA:TRUE"), ("middle", "root", "basicConstraints=critical,CA:TRUE"), ("leaf", "middle", "subjectAltName=" + names)):
        run("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", name + ".key")
        (folder / "ext").write_text(more + "\n")
        run("req", "-new", "-key", name + ".key", "-out", "csr", "-subj", "/O=Example Trust/CN=" + name)
        run("x509", "-req", "-in", "csr", "-days", str(days), "-extfile", "ext", "-out", name + ".crt", *(("-CA", above + ".crt", "-CAkey", above + ".key", "-CAcreateserial") if above else ("-signkey", name + ".key")))
    return lambda *parts: b"".join((folder / p).read_bytes() for p in parts)


class UploadedCertificateTest(Folder):
    def refused(self, *files, password=""):
        with self.assertRaises(CertError) as caught:
            check_upload(list(files), password)
        return str(caught.exception)

    def test_kinds_of_files(self):
        read, run = chain(self.dir), lambda *args: subprocess.run(["openssl", *args], check=True, capture_output=True, cwd=self.dir)
        cert, key = check_upload([read("leaf.key"), read("root.crt", "middle.crt", "leaf.crt")])  # whatever the order
        wanted = [read(n).decode().split() for n in ("leaf.crt", "middle.crt")]
        self.assertEqual([c.split() for c in re.findall(r"-----BEGIN.*?END CERTIFICATE-----", cert, re.S)], wanted)
        self.assertEqual(check_upload([read("leaf.crt", "middle.crt", "leaf.key")]), (cert, key))
        run("x509", "-in", "leaf.crt", "-outform", "DER", "-out", "leaf.der")
        run("pkey", "-in", "leaf.key", "-aes256", "-passout", "pass:geheim", "-out", "locked.key")
        self.assertEqual(len(check_upload([read("leaf.der"), read("locked.key")], "geheim")[0].split("BEGIN")), 2)
        self.assertEqual(self.refused(read("leaf.crt"), read("locked.key")), "tls_pass")
        for more in ((), ("-legacy",)):  # old Windows versions
            run("pkcs12", "-export", *more, "-in", "leaf.crt", "-certfile", "middle.crt", "-inkey", "leaf.key", "-passout", "pass:geheim", "-out", "all.pfx")
            self.assertEqual(check_upload([read("all.pfx")], "geheim")[0].split(), cert.split())
            self.assertEqual(self.refused(read("all.pfx"), password="falsch"), "tls_pass")
        self.assertEqual([self.refused(read("leaf.key")), self.refused(read("leaf.crt")), self.refused(read("leaf.crt"), read("root.key")), self.refused(b"hello")], ["tls_cert", "tls_key", "tls_pair", "tls_cert"])
        self.assertEqual(self.refused(read("root.crt"), read("root.key")), "tls_names")

    def test_old(self):
        read = chain(self.dir)
        with mock.patch.object(Certificates, "_now", lambda *_: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(days=91)):
            self.assertEqual(self.refused(read("leaf.crt"), read("leaf.key")), "tls_old")

    def test_names(self):
        names = ["station.example.org", "*.oe4xba.example"]
        self.assertEqual([covers(names, n) for n in ("Station.example.org", "a.oe4xba.example", "a.b.oe4xba.example", "oe4xba.example", "easyrig.local", "localhost")], [True, True, False, False, False, False])

    def test_each_name_gets_its_own(self):
        """Whoever comes by the address from outside sees the uploaded one, at home everything stays as it was."""
        (self.dir / "made").mkdir()
        read, certs = chain(self.dir / "made"), Certificates(self.dir)
        certs.ensure()
        server = certs.context()

        def shown(name):
            one, two = (ssl.MemoryBIO() for _ in range(2)), (ssl.MemoryBIO() for _ in range(2))
            (a, b), _ = one, two
            client = ssl.create_default_context()
            client.check_hostname, client.verify_mode = False, ssl.CERT_NONE
            c, s = client.wrap_bio(a, b, server_hostname=name), server.wrap_bio(b, a, server_side=True)
            for _ in range(6):
                for side in (c, s):
                    try:
                        side.do_handshake()
                    except ssl.SSLWantReadError:
                        pass
            return ssl.DER_cert_to_PEM_cert(c.getpeercert(True)).split()

        ours, theirs = certs.cert.read_text().split(), read("leaf.crt").decode().split()
        self.assertEqual(shown("station.example.org"), ours)
        certs.upload([read("leaf.crt", "middle.crt"), read("leaf.key")])
        self.assertEqual([shown(n) for n in ("station.example.org", "x.oe4xba.example", "easyrig.local", "192.168.1.5", None)], [theirs, theirs, ours, ours, ours])
        info = certs.own_info()
        self.assertEqual((info["names"], info["by"], info["alone"], 88 <= info["days"] <= 90), (["station.example.org", "*.oe4xba.example"], "Example Trust, middle", False, True))
        self.assertEqual(oct(certs.own_key.stat().st_mode)[-3:], "600")
        with self.assertRaises(CertError):  # the one in use stays
            certs.upload([read("leaf.crt"), read("root.key")])
        again = Certificates(self.dir)
        again.context()
        self.assertEqual(again.own_info(), info)  # after a restart
        certs.own_key.write_text("broken")
        again.context()
        self.assertIsNone(again.own_info())
        certs.drop()
        self.assertEqual((shown("station.example.org"), certs.own_info()), (ours, None))


class SmallTest(Folder):
    def test_bands(self):
        self.assertEqual([band_of(f) for f in (14074000, 7074000, 50313000)], ["20 m", "40 m", "6 m"])

    def test_countries(self):
        for call, name in (("K3JRZ", "United States"), ("OE4JHW", "Austria"), ("OE4JHW/P", "Austria"), ("DL/OE4JHW", "Fed. Rep. of Germany"),
                           ("AH6ABC", "Hawaii"), ("OE4JHW/AH6", "Hawaii"), ("G4ABC", "England"), ("JA1XYZ/3", "Japan"), ("RA9ABC", "Asiatic Russia")):
            self.assertEqual((country(call) or {}).get("name"), name, call)
        for call in ("OE4JHW/MM", "Q1ABC"):
            self.assertIsNone(country(call), call)

    def test_password(self):
        stored = auth.hash_password(PASSWORD)
        self.assertTrue(auth.check_password(PASSWORD, stored))
        self.assertFalse(auth.check_password(PASSWORD + "x", stored))

    def test_throttle(self):
        t = auth.Throttle()
        for _ in range(8):
            t.failed("a")
        self.assertGreater(t.wait("a"), 0)
        self.assertEqual(t.wait("b"), 0)

    def test_settings_are_private(self):
        Config(self.dir).save()
        for path in self.dir.glob("*.json"):
            self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_radio_settings(self):
        models = [{"id": 1042, "maker": "Yaesu", "name": "FTDX-10"}]
        good = rig.check_settings({"model": 1042, "port": "/dev/ttyUSB0", "baud": 38400}, models)
        self.assertEqual(good["maker"], "Yaesu")
        for port in ("/dev/../etc/passwd", "-x", "/etc/passwd", "/dev/tty USB0"):
            with self.assertRaises(ValueError):
                rig.check_settings({"model": 1042, "port": port}, models)

    def test_certificate(self):
        certs = Certificates(self.dir)
        certs.ensure()
        tls = self.dir / "tls"
        first = certs.info()["fingerprint"]
        certs.ensure()
        self.assertEqual(first, certs.info()["fingerprint"])  # stays, or every phone would warn again
        for key in tls.glob("*key*"):
            self.assertEqual(key.stat().st_mode & 0o077, 0)

    def test_certificate_for_home_address(self):
        with mock.patch("easyrig.certs.local_addresses", return_value=["192.168.1.50"]):
            certs = Certificates(self.dir)
            certs.ensure()
        for check in (["-verify_ip", "192.168.1.50"], ["-verify_hostname", "easyrig.local"]):
            subprocess.run(["openssl", "verify", "-x509_strict", "-CAfile", str(certs.ca), *check, str(certs.cert)],
                           check=True, stdout=subprocess.DEVNULL)

    def test_only_one_way_to_transmit(self):
        """Whatever keys the transmitter goes through key() in rig.py, and only tx.py with its protections calls that."""
        for path in Path(rig.__file__).parent.glob("*.py"):
            text = path.read_text()
            for word in ("send_morse", "send_voice", "TUNE"):
                self.assertNotIn(word, text, path.name)
            self.assertEqual("set_ptt" in text, path.name == "rig.py", path.name)
            self.assertEqual(re.findall(r"set_powerstat[^\")]*", text), ["set_powerstat 0"] if path.name == "rig.py" else [], path.name)  # on: only power.py, on demand
            self.assertEqual("power.wake" in text, path.name == "rig.py", path.name)
            self.assertEqual("add=" in text or "marks=" in text or '"keyer.py"' in text, path.name == "cw.py", path.name)  # the key for telegraphy, and send() asks tx.py first
            if path.name not in ("tx.py", "rig.py"):
                self.assertNotIn(".key(True", text, path.name)

    def test_band_edge(self):
        for freq, mode, width, tone, region, word in (
                (14346700, "USB", 2700, None, 1, ""), (14346900, "USB", 2700, None, 1, "near"), (14347300, "USB", 2700, None, 1, "near"), (14347400, "USB", 2700, None, 1, "over"),
                (14348500, "USB", 1800, None, 1, "over"), (14349900, "LSB", 2700, None, 1, "near"), (7002600, "LSB", 2700, None, 1, "over"), (7003000, "LSB", 2700, None, 1, "near"), (7004000, "LSB", 2700, None, 1, ""),
                (7000050, "CW", 500, None, 1, "over"), (7000150, "CW", 500, None, 1, "near"), (7000300, "CW", 500, None, 1, ""), (14352000, "USB", 2700, None, 1, "over"), (9500000, "AM", 9000, None, 1, "out"),
                (7250000, "LSB", 2700, None, 2, ""), (7250000, "LSB", 2700, None, 1, "out"), (10148000, "PKTUSB", 3000, (1500, 50), 1, ""), (10148000, "PKTUSB", 3000, (1920, 50), 1, "near"), (10148000, "PKTUSB", 3000, (1990, 50), 1, "over")):
            self.assertEqual(bands.edge(freq, mode, width, region, tone), word, (freq, mode, region, tone))

    def test_transmit_limits(self):
        for freq, mode, width, region, band in ((14205000, "USB", 2700, 1, "20 m"), (14348000, "USB", 2700, 1, ""), (14348000, "LSB", 2700, 1, "20 m"), (7001000, "LSB", 2700, 1, ""),
                                                (7250000, "LSB", 2700, 1, ""), (7250000, "LSB", 2700, 2, "40 m"), (3700000, "LSB", 2700, 1, "80 m"), (3950000, "LSB", 2700, 1, ""),
                                                (29699000, "FM", 16000, 1, ""), (27205000, "AM", 6000, 1, ""), (5355000, "USB", 2700, 3, "60 m"), (70200000, "USB", 2700, 2, "")):
            self.assertEqual(bands.tx_band(freq, mode, width, region), band, (freq, mode, region))
        for band, *_ in bands.BANDS:
            self.assertIn(band, bands.TX_LIMITS[1])

    def test_second_vfo_and_receiver(self):
        for model, vfos, split, dual in ((1040, True, True, True), (3078, True, True, True), (2039, True, True, True), (1042, True, True, False), (3073, True, True, False),
                                         (3081, True, True, False), (1037, True, True, False), (3045, False, False, False)):
            caps = rig.web_caps(hamlib.sim_radio(model)["caps"], model)
            self.assertEqual((caps["vfos"], caps["split"], caps["dual"]), (vfos, split, dual), model)
        known = {r["id"]: r["caps"] for r in hamlib.devices()["radios"]}
        for model in rig.TWO_RECEIVERS:
            self.assertEqual(len(known[model]["vfos"]), 2, model)
        caps = rig.web_caps(known[3078], 3078)  # Hamlib does not tell the limits
        self.assertEqual(caps["levels"]["MICGAIN"], {"min": 0.0, "max": 1.0, "step": 0.01})
        self.assertNotIn("NOTCHF", caps["levels"])

    def test_channels(self):
        hub, both = audio.AudioHub(True), array.array("h", [1, 9, 2, 8]).tobytes()
        for ears, wanted in ((0, (1, [1, 2])), (1, (1, [9, 8])), ("stereo", (2, [1, 9, 2, 8]))):
            hub.ears = lambda: ears
            count, data = hub._mix(both)
            self.assertEqual((count, list(array.array("h", data))), wanted)

    def test_transmit_settings(self):
        powers = {"ssb": 50, "am": 25, "fm": 40, "cw": 60, "digi": 30, "sstv": 20, "freedv": 35, "winlink": 45}
        good = {"enabled": True, "swr": "2,5", "seconds": 60, "powers": powers, "bands": ["20 m", "x"], "limits": True}
        # Older versions, if somebody goes back to one, still find what they know.
        self.assertEqual(tx.check_settings(good), {**good, "swr": 2.5, "bands": ["20 m"], "power": 60, "rtty": 30, "psk": 30, "js8": 30, "sstv": 20, "freedv": 35})
        self.assertEqual(tx.check_settings({**good, "seconds": "0"})["seconds"], 0)  # no limit, but only if it is written
        for key, value in (("swr", 1), ("swr", 9), ("seconds", 5), ("seconds", 9999), ("seconds", ""), ("seconds", None), ("seconds", -1)):
            with self.assertRaises(ValueError) as caught:
                tx.check_settings({**good, key: value})
            self.assertEqual(str(caught.exception), "tx_" + key)
        for kind in tx.KINDS:
            for value in (0, 101, None):
                with self.assertRaises(ValueError) as caught:
                    tx.check_settings({**good, "powers": {**powers, kind: value}})
                self.assertEqual(str(caught.exception), "tx_power")
        # From before 0.87.0: nothing may become more than it was.
        old = {"enabled": True, "swr": 3, "seconds": 60, "power": 80, "rtty": 40, "psk": 30, "sstv": 90, "js8": 70, "bands": [], "limits": True}
        wanted = {"ssb": 80, "am": 80, "fm": 80, "cw": 80, "digi": 30, "sstv": 80, "freedv": 50, "winlink": 80}
        self.assertEqual(tx.check_settings(old)["powers"], wanted)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "config.json").write_text(json.dumps({"auth": {"salt": "x"}, "tx": old}))
        self.assertEqual(Config(folder)["tx"]["powers"], wanted)
        self.assertEqual(Config(Path(tempfile.mkdtemp()))["tx"]["powers"]["digi"], 50)
        for page, mode, kind in (("phone", "USB", "ssb"), ("phone", "AMN", "am"), ("phone", "FM", "fm"), ("phone", "C4FM", "fm"), ("cw", "CWR", "cw"), ("ft", "USB", "digi"), ("wspr", "PKTUSB", "digi"), ("rtty", "PKTLSB", "digi"),
                                 ("sstv", "PKTUSB", "sstv"), ("freedv", "PKTUSB", "freedv"), ("winlink", "FM", "winlink"), ("cluster", "CW", "cw"), (None, None, "ssb"), ("logbook", "PKTUSB", "digi")):
            self.assertEqual(tx.kind_of(page, mode), kind, (page, mode))


class EditTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.log = Logbook(self.dir)
        self.id = self.log.add({"call": "K1ABC", "mode": "USB", "freq": 14205000, "time": "2026-01-02 10:00:00", "name": "Joe"})

    def test_correct(self):
        self.log.set_upload(self.id, "wavelog", "ok")
        self.log.set_upload(self.id, "clublog", "wait")
        self.assertEqual(self.log.update(self.id, {"name": "Joe", "mode": "USB"})["submode"], "USB")
        self.assertEqual(self.log.find()[1][0]["uploads"]["wavelog"], ["ok", ""])  # nothing changed
        new = self.log.update(self.id, {"call": "ja1abc", "freq": 7100000, "mode": "CW", "time": "2026-01-02 10:05:00", "owner": "x"})
        self.assertEqual([new[k] for k in ("call", "band", "mode", "submode", "country", "time", "name", "owner")],
                         ["JA1ABC", "40 m", "CW", "", "Japan", "2026-01-02 10:05:00", "Joe", ""])
        row = self.log.find()[1][0]
        self.assertEqual((row["call"], row["uploads"]), ("JA1ABC", {"wavelog": ["changed", ""], "clublog": ["wait", ""]}))

    def test_mistakes(self):
        other = self.log.add({"call": "K2ABC", "mode": "USB", "freq": 14205000, "time": "2026-01-02 10:00:30"})
        for changes, word in (({"call": "K1ABC"}, "known"), ({"call": "?"}, "call"), ({"time": "x"}, "time"), ({"time": ""}, "time")):
            with self.assertRaises(LogError) as caught:
                self.log.update(other, changes)
            self.assertEqual(str(caught.exception), word)
        self.assertIsNone(self.log.update(999, {}))
        self.assertEqual(self.log.find()[0], 2)


class SdrTest(unittest.TestCase):
    CONF = {"fixed": False, "tap": "antenna", "offset": 0, "if_freq": 9000, "flip": False, "gain": -1, "antenna": ""}

    def test_rates(self):
        for ranges, rate in (([(225001, 300000), (900001, 3200000)], 2048000), ([(2500000, 2500000), (10000000, 10000000)], 2500000),
                             ([(r, r) for r in (192000, 256000, 384000, 768000)], 768000), ([(62500, 2000000)], 2000000), ([], 2048000)):
            self.assertEqual(sdr_worker.pick_rate(ranges), rate)

    def test_follows(self):
        view = sdr.View()
        first = view.order(self.CONF, 14200000, 50000, 2048000)
        self.assertEqual((first["low"], first["high"], first["start"]), (14175000, 14225000, 14175000))
        self.assertGreater(first["tune"], first["high"])  # the false carrier in the middle stays outside
        near = view.order(self.CONF, 14201000, 50000, 2048000)
        self.assertEqual((near["tune"], near["start"]), (first["tune"], 14176000))
        for freq in (1840000, 7100000, 50100000, 14200000):
            for span in sdr.SPANS[:-1]:
                o = view.order(self.CONF, freq, span, 2048000)
                self.assertEqual(o["start"] + span / 2, freq)
                self.assertLess(max(o["high"] - o["tune"], o["tune"] - o["low"]), 1024000, (freq, span))
        self.assertEqual(view.order({**self.CONF, "offset": 125000}, 7100000, 50000, 2048000)["low"], 132075000)

    def test_if_output(self):
        view, conf = sdr.View(), {**self.CONF, "tap": "if"}
        a, b = (view.order(conf, f, 20000, 2048000) for f in (7000000, 21000000))
        self.assertEqual((a["tune"], a["low"], a["high"]), (b["tune"], b["low"], b["high"]))
        self.assertEqual((a["low"], a["high"], b["start"]), (8990000, 9010000, 20990000))
        # Standing still while the transceiver moves: the window moves the other way.
        fixed = sdr.View()
        fixed.order({**conf, "fixed": True}, 7000000, 20000, 2048000)
        self.assertEqual(fixed.order({**conf, "fixed": True, "flip": True}, 7005000, 20000, 2048000)["low"], 8995000)

    def test_settings(self):
        old = {"span": 50000, "fixed": False}
        for device_, word in (("", "sdr_choose"), ("rtl_tcp=x", "sdr_address"), ("rtl_tcp=a b:1", "sdr_address"), ("driver=a\nb", "invalid")):
            with self.assertRaises(ValueError) as caught:
                sdr.check_settings({"enabled": True, "device": device_}, old)
            self.assertEqual(str(caught.exception), word)
        new = sdr.check_settings({"enabled": True, "device": "driver=rtlsdr,serial=0001", "offset": "125000,5", "gain": 40}, old)
        self.assertEqual((new["offset"], new["gain"], new["span"]), (125000.5, 40, 50000))
        self.assertEqual((new["source"], new["scope"], new["enabled"]), ("sdr", True, True))
        for source, scope, enabled in (("audio", True, False), ("rig", True, True), ("dx", True, True), ("dx", False, False), ("sdr", False, False)):
            new = sdr.check_settings({"source": source, "scope": scope}, old)
            self.assertEqual((new["source"], new["enabled"]), (source, enabled))
        with self.assertRaises(ValueError):
            sdr.check_settings({"source": "lan10"}, old)

    def test_older_settings(self):
        """Before there was a choice an SDR was on or off."""
        with tempfile.TemporaryDirectory() as folder:
            for enabled, source in ((True, "sdr"), (False, "audio")):
                (Path(folder) / "config.json").write_text(json.dumps({"sdr": {"enabled": enabled, "device": "driver=rtlsdr"}}))
                conf = Config(folder)["sdr"]
                self.assertEqual((conf["source"], conf["scope"], conf["enabled"]), (source, True, enabled))


class ScopeTest(unittest.TestCase):
    """The scope of an Icom, as in the CI-V reference of the IC-7300."""

    def test_parts(self):
        scope = civ.Scope()
        first = bytes.fromhex("000111 00 0000201400 0050020000 00".replace(" ", ""))
        self.assertIsNone(scope.part(first))
        for i in range(2, 11):
            self.assertIsNone(scope.part(bytes([0, int(str(i), 16), 0x11]) + bytes([i]) * 50))
        self.assertEqual(scope.part(bytes([0, 0x11, 0x11]) + b"\x0b" * 25), (14175000, 50000, b"".join(bytes([i]) * 50 for i in range(2, 11)) + b"\x0b" * 25))
        # Both edges instead of the middle, and everything at once as over the network.
        self.assertEqual(scope.part(bytes.fromhex("000101010000001400" + "0000351400" + "00") + bytes(200))[:2], (14000000, 350000))
        self.assertIsNone(scope.part(first))
        self.assertIsNone(scope.part(bytes([0, 3, 0x11]) + bytes(50)))  # number 2 is missing
        self.assertIsNone(scope.part(bytes([0, 4, 0x11]) + bytes(50)))
        self.assertIsNone(scope.part(b"\x01" + first[1:]))
        with self.assertRaises(ValueError):
            scope.part(b"\x00\xaa\x11")

    def test_numbers(self):
        self.assertEqual(civ.bcd(14205000, 5).hex(), "0050201400")
        self.assertEqual(civ.unbcd(bytes.fromhex("0050201400")), 14205000)
        wide = civ.stretch(bytes([0, 100]), 5)
        self.assertEqual(list(wide), [40, 65, 90, 115, 140])


class FilesTest(Folder):
    def test_write(self):
        path = self.dir / "a"
        files.write(path, "one")
        files.write(path, b"two")
        self.assertEqual((path.read_text(), path.stat().st_mode & 0o777, [p.name for p in self.dir.iterdir()]), ("two", 0o600, ["a"]))
        with mock.patch.object(files.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            files.write(path, "three")
        self.assertEqual((path.read_text(), len(list(self.dir.iterdir()))), ("two", 1))

    def test_drafts(self):
        d = drafts.Drafts(self.dir)
        d.save("qso", drafts.check("qso", {"data": {}}))
        self.assertFalse(d.path.exists())
        d.save("qso", drafts.check("qso", {"data": {"call": "OE1ABC", "evil": "x", "name": ""}, "page": "ab1"}))
        d.save("mail", drafts.check("mail", {"data": {"to": "OE2XYZ", "text": "Grüße"}}))
        self.assertEqual(d.load()["qso"]["data"], {"call": "OE1ABC"})
        self.assertEqual(d.load()["mail"]["data"]["text"], "Grüße")
        d.save("qso", drafts.check("qso", {}))
        self.assertEqual(list(d.load()), ["mail"])
        for bad in ({"data": [1]}, {"page": "<b>"}):
            with self.assertRaises(ValueError):
                drafts.check("qso", bad)
        d.path.write_text("{")
        self.assertEqual(d.load(), {})


class BackupTest(Folder):
    def station(self):
        config = Config(self.dir)
        config["station"]["call"] = "OE1ABC"
        config["winlink"]["number"] = 7
        config["services"]["qrz"]["password"] = "secret word"
        config.save()
        log = Logbook(self.dir)
        for i in range(300):
            log.add({"call": "OE%dX%s" % (i % 9 + 1, "ABCDEFGHIJ"[i % 10] + "KLMNOPQRST"[i // 10 % 10]), "time": "2026-12-%02d %02d:%02d:00" % (i // 60 + 1, i % 24, i % 60), "freq": 14200000 + i, "mode": "SSB", "comment": "x" * 60})
        box = mailbox.Mailbox(self.dir / "winlink" / "mail" / "OE1ABC")
        self.mid = box.write("in", mailbox.compose("OE2XYZ", "OE1ABC", "", "Test", "Hello"))
        (self.dir / "tls").mkdir()
        (self.dir / "tls" / "ca.key").write_text("private")
        return config, log

    def test_daily(self):
        config, log = self.station()
        count = log.find()[0]
        for day in range(1, 11):
            backup.make(self.dir, "2026-12-%02d" % day)
        self.assertEqual(backup.days(self.dir), ["2026-12-%02d" % d for d in range(10, 3, -1)])
        first, last = (self.dir / "backup" / d for d in ("2026-12-04", "2026-12-10"))
        self.assertEqual(sorted(p.name for p in last.iterdir()), ["config.json", "logbook.sqlite3", "winlink"])
        mail = "winlink/mail/OE1ABC/in/%s.b2f" % self.mid
        self.assertTrue((first / mail).samefile(last / mail))  # takes room only once
        self.assertFalse((last / mail).samefile(self.dir / mail))
        copy = sqlite3.connect(last / "logbook.sqlite3")
        self.assertEqual(copy.execute("SELECT count(*) FROM qso").fetchone()[0], count)
        copy.close()
        log.close()
        self.assertEqual(last.stat().st_mode & 0o777, 0o700)
        with mock.patch.object(backup, "ROOM", 1 << 60), self.assertRaises(backup.BackupError):
            backup.make(self.dir)

    def test_damaged_settings(self):
        config, log = self.station()
        log.close()
        backup.make(self.dir, "2026-12-01")
        backup.make(self.dir, "2026-12-02")
        (self.dir / "backup" / "2026-12-02" / "config.json").write_text("")
        for text in ("", "{", "[]", "\0" * 500):
            (self.dir / "config.json").write_text(text)
            found = Config(self.dir)
            self.assertEqual((found["station"]["call"], found.rescued), ("OE1ABC", "2026-12-01"))
            self.assertGreaterEqual(found["winlink"]["number"], 107)
            self.assertIsNone(Config(self.dir).rescued)
            self.assertTrue((self.dir / "config.json.broken").exists())
        shutil.rmtree(self.dir / "backup")
        (self.dir / "config.json").write_text("{")
        found = Config(self.dir)
        self.assertEqual((found.rescued, len(found["setup_code"])), ("", 6))

    def test_damaged_logbook(self):
        config, log = self.station()
        backup.make(self.dir, "2026-12-01")
        log.add({"call": "JA1NEW", "time": "2026-12-28 10:00:00", "freq": 14200000, "mode": "CW"})
        count = log.find()[0]
        log.close()
        path = self.dir / "logbook.sqlite3"
        whole = path.read_bytes()
        self.assertGreater(len(whole), 40000)
        middle = len(whole) // 4096 // 2 * 4096
        path.write_bytes(whole[:middle] + b"\xff" * 8192 + whole[middle + 8192:])
        log = Logbook(self.dir)
        self.assertEqual((log.rescued, log.find()[0], log.find(call="JA1NEW")[0]), ("2026-12-01", count, 1))  # the QSO since then came back, too
        log.close()
        path.write_bytes(b"nothing of a database" * 100)
        log = Logbook(self.dir)
        self.assertEqual((log.rescued, log.find()[0]), ("2026-12-01", count - 1))
        log.close()
        shutil.rmtree(self.dir / "backup")
        path.write_bytes(b"nothing of a database" * 100)
        log = Logbook(self.dir)
        self.assertEqual((log.rescued, log.find()[0]), ("", 0))
        log.close()

    def test_damaged_is_not_copied(self):
        config, log = self.station()
        backup.make(self.dir, "2026-12-01")
        log.close()
        (self.dir / "logbook.sqlite3").write_bytes(b"nothing of a database" * 100)
        with self.assertRaises(backup.BackupError):
            backup.make(self.dir, "2026-12-02")
        self.assertEqual(backup.days(self.dir), ["2026-12-01"])

    def test_for_the_stick(self):
        config, log = self.station()
        log.close()
        out = backup.prepare(self.dir, export.collect(config), [("OE1ABC/P", self.dir / "logbook.sqlite3", config["station"]), ("nobody", self.dir / "none", {})], "2026-12-05")
        found = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
        self.assertEqual(found, ["2026-12-05/easyrig-settings.json", "2026-12-05/logbook-OE1ABC_P.adi", "2026-12-05/winlink/OE1ABC/in/%s.b2f" % self.mid])
        self.assertNotIn(b"secret word", b"".join(p.read_bytes() for p in out.rglob("*") if p.is_file()))
        self.assertEqual((out / "2026-12-05" / "logbook-OE1ABC_P.adi").read_text().count("<EOR>"), 300)


class StickTest(Folder):
    USB = {"name": "/dev/sda", "type": "disk", "tran": "usb", "ro": False}

    def test_which(self):
        part = {"name": "/dev/sda1", "type": "part", "ro": False, "fstype": "vfat", "label": "FUNK", "mountpoint": None}
        ok = [("/dev/sda1", "FUNK")]
        for disks, found in (([{**self.USB, "children": [part]}], ok), ([{**self.USB, "children": [{**part, "mountpoint": "/media/pi/FUNK"}]}], ok), ([{**self.USB, "fstype": "ext4", "label": None}], [("/dev/sda", "")]),
                             ([{**self.USB, "children": [part, {**part, "name": "/dev/sda2", "mountpoint": "/"}]}], []),  # the system runs from this one
                             ([{**self.USB, "children": [part, {**part, "name": "/dev/sda2", "children": [{"name": "/dev/mapper/x", "mountpoint": "/var"}]}]}], []),
                             ([{**self.USB, "tran": "sata", "children": [part]}], []), ([{**self.USB, "children": [{**part, "ro": True}]}], []), ([{**self.USB, "children": [{**part, "ro": "1"}]}], []),
                             ([{**self.USB, "children": [{**part, "fstype": "crypto_LUKS"}]}], []), ([], [])):
            self.assertEqual(stick.sticks(disks), found)

    def test_fill(self):
        source, mount, secret = self.dir / "source", self.dir / "mount", self.dir / "secret"
        mount.mkdir()
        (mount / "holiday.jpg").write_text("mine")
        secret.write_text("shadow")
        for day in range(1, 10):
            shutil.rmtree(source, True)
            place = source / ("2026-12-%02d" % day)
            (place / "winlink").mkdir(parents=True)
            (place / "winlink" / "a.b2f").write_text("mail")
            (place / "log.adi").write_text("log")
            (place / "evil").symlink_to(secret) if day == 1 else None
            if day == 1:
                with self.assertRaises(OSError):
                    stick.fill(str(source), str(mount))
                (place / "evil").unlink()
            self.assertEqual(stick.fill(str(source), str(mount)), "ok")
        folder = mount / "EasyRIG-Backup"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["2026-12-%02d" % d for d in range(3, 10)])
        self.assertEqual((folder / "2026-12-09" / "winlink" / "a.b2f").read_text(), "mail")
        self.assertEqual((mount / "holiday.jpg").read_text(), "mine")
        shutil.rmtree(folder)
        folder.symlink_to(self.dir)
        self.assertEqual(stick.fill(str(source), str(mount)), "failed")


@unittest.skipUnless(shutil.which("gcc") and Path("/usr/include/linux/videodev2.h").exists(), "needs a C compiler and the header of the kernel")
class CameraTest(unittest.IsolatedAsyncioTestCase):
    """With a camera that is built from the header of the kernel, see fake_camera.c."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        subprocess.run(["gcc", "-shared", "-fPIC", "-o", cls.dir / "cam.so", Path(__file__).parent / "fake_camera.c", "-ldl"], check=True)
        cls.env = {"LD_PRELOAD": str(cls.dir / "cam.so"), "FAKE_CAMERA_LOG": str(cls.dir / "log")}
        (cls.dir / "v4l" / "by-id").mkdir(parents=True)
        for n in (6, 7, 8, 9):
            (cls.dir / ("video%d" % n)).touch()
        (cls.dir / "v4l" / "by-id" / "usb-C270").symlink_to("../../video7")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def test_list(self):
        """Only USB cameras: 6 has no pictures, 9 belongs to the computer. Too small and too large sizes are left out."""
        out = subprocess.run([sys.executable, "-c", "import sys, json; from easyrig import camera_worker as w; print(json.dumps(w.cameras(sys.argv[1])))", self.dir], env={**os.environ, **self.env},
                             cwd=Path(easyrig.__file__).parent.parent, capture_output=True, text=True, check=True).stdout
        sizes = [[160, 90], [320, 240], [640, 480], [1280, 720]]
        self.assertEqual(json.loads(out), [{"id": str(self.dir / "v4l/by-id/usb-C270"), "model": "HD Webcam C270", "sizes": sizes}, {"id": str(self.dir / "video8"), "model": "Old Cam", "sizes": sizes}])

    async def test_pictures(self):
        config = Config(tempfile.mkdtemp())
        hub, log_ = camera.Cameras(config, False, asyncio.Event()), self.dir / "log"
        with mock.patch.dict(os.environ, self.env), mock.patch.object(camera, "WAIT", 0.2):
            for name, end_, format_ in (("video7", b"\xff\xd9", "MJPG"), ("video8", b"\xff\xd9", "YUYV")):
                if name == "video8" and not importlib.util.find_spec("PIL"):
                    continue
                log_.write_text("")
                hub.found = [{"id": str(self.dir / name), "model": "x", "sizes": [[640, 480]]}]
                hub.show()
                one = hub.camera(str(self.dir / name))
                self.assertIsNone(hub.camera("/dev/video0"))
                pictures, second = one.listen(), one.listen()
                for _ in range(3):
                    data = await asyncio.wait_for(pictures.get(), 10)
                    self.assertEqual((data[:2], data[-2:]), (b"\xff\xd8", end_))
                self.assertEqual(second.qsize(), 1)  # who does not fetch them gets no pile of old ones
                self.assertEqual(log_.read_text().split("\n")[:3], ["fmt 640x480 " + format_, "fps 5/1", "on"])
                one.leave(pictures)
                await asyncio.sleep(0.5)
                self.assertNotIn("off", log_.read_text())  # somebody is still looking
                one.leave(second)
                await asyncio.sleep(1)
                self.assertIn("off", log_.read_text())
                self.assertIsNone(one._proc)
            os.environ["FAKE_CAMERA_FULL"] = "1"
            pictures = one.listen()
            self.assertEqual(await asyncio.wait_for(pictures.get(), 10), "cam_usb")
            await hub.stop()

    def test_structures(self):
        """The numbers of the requests contain the sizes of the structures."""
        words = "QUERYCAP ENUM_FMT S_FMT REQBUFS QUERYBUF QBUF DQBUF STREAMON STREAMOFF S_PARM ENUM_FRAMESIZES".split()
        (self.dir / "n.c").write_text("#include <stdio.h>\n#include <sys/time.h>\n#include <linux/videodev2.h>\nint main() {%s}" % "".join('printf("%%lu ", (unsigned long)VIDIOC_%s);' % w for w in words))
        subprocess.run(["gcc", "-o", self.dir / "n", self.dir / "n.c"], check=True)
        real = subprocess.run([self.dir / "n"], capture_output=True, text=True).stdout.split()
        self.assertEqual([int(n) for n in real], [getattr(camera_worker, w.replace("ENUM_FRAME", "FRAME")) for w in words])


class CameraSettingsTest(unittest.TestCase):
    def test_check(self):
        good = {"on": True, "name": " Shack ", "size": [640, 480], "fps": 5, "turn": True}
        for name in ("/dev/video0", "/dev/v4l/by-id/usb-046d_C270-video-index0", "sim1"):
            self.assertEqual(camera.check_settings({"cams": {name: good}}), {"users": False, "cams": {name: {**good, "name": "Shack"}}})
        for name, bad in (("/etc/passwd", good), ("/dev/v4l/by-id/../../sda", good), ("/dev/video0", {**good, "fps": 60}), ("/dev/video0", {**good, "size": [99999, 1]}), ("/dev/video0", {**good, "size": [640]})):
            with self.assertRaises(ValueError):
                camera.check_settings({"cams": {name: bad}})


class FilterTest(unittest.TestCase):
    def test_check(self):
        raw = {"now": {"bands": ["20 m", "20 m"], "text": " a  b "}, "name": "Nacht", "own": [{"name": " Nacht ", "to": ["EU"]}]}
        found = filters.check("dx", raw)
        self.assertEqual(found["now"], {"bands": ["20 m"], "modes": [], "without": [], "by": [], "to": [], "text": "a b"})
        self.assertEqual((found["name"], found["own"][0]["name"], found["own"][0]["to"]), ("Nacht", "Nacht", ["EU"]))
        self.assertEqual(filters.check("dx", found), found)
        self.assertEqual(filters.check("ota", {}), {"now": None, "name": "", "own": []})
        for bad in ({"now": {"bands": "20 m"}}, {"now": {"bands": ["<b>"]}}, {"own": [{"name": ""}]}, {"own": [{"name": "a"}, {"name": "A"}]}, {"own": [{"name": str(i)} for i in range(31)]}):
            with self.assertRaises(ValueError, msg=bad):
                filters.check("dx", bad)


@unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is missing")
class SdrWorkerTest(unittest.IsolatedAsyncioTestCase):
    async def test_rtl_tcp(self):
        """The real worker with a receiver that only exists in software: a carrier on 14.205 MHz, then on 7.1 MHz."""
        folder, fake = tempfile.mkdtemp(), FakeRtlTcp((14205000, 7100000))
        config = Config(folder)
        config["sdr"] = {**config["sdr"], "enabled": True, "device": "rtl_tcp=127.0.0.1:%d" % fake.port}
        radio = mock.Mock(state={"freq": 14200000})
        receiver = sdr.Sdr(config, False, radio, asyncio.Event())
        lines = receiver.listen()
        try:
            for freq, carrier in ((14200000, 14205000), (7105000, 7100000)):
                radio.state["freq"] = freq
                for _ in range(100):
                    data = await asyncio.wait_for(lines.get(), 15)
                    start, span = struct.unpack("<dd", data[:16])
                    levels = data[16:]
                    peak = start + (levels.index(max(levels)) + 0.5) * span / 1024
                    if start + span / 2 == freq and abs(peak - carrier) < 100:  # on a busy computer the first line may still be from before
                        break
                self.assertAlmostEqual(peak, carrier, delta=100)
                self.assertGreater(max(levels) - sorted(levels)[512], 60)  # 30 dB above the noise
            self.assertEqual(receiver.state["status"], "online")
            self.assertEqual(max(receiver.state["spans"]), 1000000)
            self.assertIn((9, 2), fake.heard)  # below 24 MHz without the tuner
            proc = receiver._proc
            receiver.leave(lines)
            await receiver.stop()
            self.assertEqual(proc.returncode, 0)
            # Nobody there any more
            fake.close()
            receiver.listen()
            for _ in range(100):
                await asyncio.sleep(0.1)
                if receiver.state["error"]:
                    break
            self.assertEqual(receiver.state["error"], "sdr_network")
        finally:
            await receiver.stop()
            fake.close()
            shutil.rmtree(folder, True)


class DigitalTest(unittest.IsolatedAsyncioTestCase):
    """FT8, FT4 and FT2."""

    def test_slow_modes(self):
        """JT9, JT65, FST4 and Q65: every kind fits into its period, and the sound has the right length."""
        for name, kinds in (("JT9", ("",)), ("JT65", ("",)), ("FST4", ftx.KINDS["FST4"]), ("Q65", ftx.KINDS["Q65"])):
            for kind in kinds:
                mode = ftx.mode_of(name, kind)
                self.assertIs(mode, ftx.mode_of(name, kind))
                self.assertLess(mode.start + mode.length, mode.slot, (name, kind))
                self.assertLess(mode.wide, 2700)
                self.assertGreaterEqual(mode.watch, 360)
            mode = ftx.mode_of(name, "")
            tones = ft.fake_tones("CQ K1ABC FN42", mode)
            self.assertAlmostEqual(len(ftx.sound(tones, mode, 1000)), mode.length * ftx.RATE, delta=200)
        self.assertEqual(ftx.mode_of("FST4", "nonsense"), ftx.mode_of("FST4", ftx.USUAL["FST4"]))
        # As in WSJT-X they go into the log: JT9 and JT65 as modes, the others below MFSK.
        for name, pair in (("JT9", ("JT9", "")), ("JT65", ("JT65", "")), ("FST4", ("MFSK", "FST4")), ("Q65", ("MFSK", "Q65"))):
            qso = clean({"call": "K1ABC", "mode": name, "freq": 14078000})
            self.assertEqual((qso["mode"], qso["submode"]), pair)
            self.assertEqual(places.place("ft", "20 m", 1, name)[0], ftx.DIAL[name]["20 m"] * 1000)

    async def test_slow_operation(self):
        """Choosing them, their messages, and the protections."""
        one = await self.station(Air(), "OE4JHW", "JN87", True)
        s = one.state
        try:
            self.assertEqual(await one.do("mode", "JT9"), "")
            self.assertEqual((s["mode"], s["slot"], s["kinds"], one.span()[1]), ("JT9", 60.0, [], s["wide"]))
            self.assertEqual(await one.do("length", "60A"), "invalid")
            self.assertEqual(await one.do("mode", "Q65"), "")
            self.assertEqual((s["kind"], s["slot"]), ("60A", 60.0))
            self.assertIn("120E", s["kinds"])
            self.assertEqual(await one.do("length", "120E"), "")
            self.assertEqual((s["kind"], s["slot"], s["watch"]), ("120E", 120.0, 1200))
            await one.do("tx_hz", 2900)
            self.assertLessEqual(s["tx_hz"] + s["wide"], 3000)
            await one.do("mode", "FST4")
            await one.do("mode", "Q65")
            self.assertEqual(s["kind"], "120E")  # remembered
            # Longer than the longest transmission of the settings: refused at once, not cut off in the middle.
            one.config["tx"] = {**one.config["tx"], "seconds": 60}
            one.do = lambda cmd, value=None: one.command({"cmd": cmd, "value": value}, "eva", "OE4JHW/P", "JN87")
            self.assertEqual(await one.do("enable", True), "ft_long")
            self.assertFalse(s["enabled"])
            await one.do("mode", "JT65")
            await one.do("his", "K1ABC")
            self.assertEqual(s["texts"], ["K1ABC OE4JHW/P", "K1ABC OE4JHW -10", "K1ABC OE4JHW R-10", "K1ABC OE4JHW RRR", "K1ABC OE4JHW 73", "CQ OE4JHW/P"])
            self.assertEqual(ft.understand("OE4JHW K1ABC RRR")["kind"], "rr73")
        finally:
            await one.stop()

    def test_understand(self):
        for text, kind, to, de, grid, report in (
                ("CQ K1ABC FN42", "cq", "", "K1ABC", "FN42", ""), ("CQ DX JA5QFH PM74", "cq", "", "JA5QFH", "PM74", ""), ("CQ 290 K1ABC", "cq", "", "K1ABC", "", ""),
                ("OE4JHW EA4QZT IN80", "grid", "OE4JHW", "EA4QZT", "IN80", ""), ("OE4JHW EA4QZT -12", "report", "OE4JHW", "EA4QZT", "", "-12"),
                ("OE4JHW EA4QZT R+03", "roger", "OE4JHW", "EA4QZT", "", "+03"), ("OE4JHW EA4QZT RR73", "rr73", "OE4JHW", "EA4QZT", "", ""),
                ("<...> DL1ABC 73", "73", "...", "DL1ABC", "", ""), ("TNX 73 GL", "other", "", "", "", ""), ("K1ABC RR73; W9XYZ <KH1/KH7Z> -08", "other", "", "", "", "")):
            what = ft.understand(text)
            self.assertEqual((what["kind"], what["to"], what["de"], what["grid"], what["report"]), (kind, to, de, grid, report), text)
        self.assertEqual(ft.base("DL/OE4JHW/P"), "OE4JHW")

    def test_decoder_lines(self):
        ft8, ft2 = ftx.MODES["FT8"], ftx.MODES["FT2"]
        self.assertEqual(ftx.parse_line("110115   9  0.9 1234 ~  GJ0KYZ RK9AX MO05", ft8), {"db": 9, "dt": 0.9, "hz": 1234, "text": "GJ0KYZ RK9AX MO05"})
        self.assertEqual(ftx.parse_line("000000 -20 -0.3  600 ~  OE4JHW EA4QZT -12                     ? a3", ft8)["text"], "OE4JHW EA4QZT -12")
        self.assertEqual(ftx.parse_line("000000 -10  0.0  600 +  CQ K1ABC FN42", ft2)["hz"], 1200)
        self.assertIsNone(ftx.parse_line("<DecodeFinished>   0   1        0", ft8))

    def test_signal(self):
        for mode in ftx.MODES.values():
            sound = ftx.sound(ft.fake_tones("CQ K1ABC FN42", mode), mode, 1000)
            self.assertAlmostEqual(len(sound), mode.length * ftx.RATE, delta=200)
            self.assertGreater(max(sound), 31000)
            self.assertLess(abs(sound[0]), 500)
        # In pieces the same as at once, and as loud as before.
        tone = array.array("h", [int(10000 * math.sin(2 * math.pi * 1000 * i / 16000)) for i in range(16000)])
        whole, parts, change = ftx.Resampler(3, 4).feed(tone), array.array("h"), ftx.Resampler(3, 4)
        for i in range(0, len(tone), 640):
            parts += change.feed(tone[i:i + 640])
        self.assertEqual(whole, parts)
        self.assertAlmostEqual(len(whole), 12000, delta=20)
        self.assertAlmostEqual(max(whole[100:]), 10000, delta=150)

    def test_capture_level(self):
        text = """Simple mixer control 'PCM',0
  Capabilities: pvolume pswitch pswitch-joined
  Front Left: Playback 100 [78%] [-20.00dB] [on]
Simple mixer control 'Mic',0
  Capabilities: cvolume cswitch cswitch-joined
  Front Left: Capture 12 [40%] [12.00dB] [on]
"""
        self.assertEqual(ft.find_capture(text), ("'Mic',0", 40))
        self.assertEqual(ft.find_capture(""), (None, None))
        self.assertEqual(ft.find_playback(text), ("'PCM',0", True))
        self.assertEqual(ft.find_playback(text.replace(" [-20.00dB]", "")), ("'PCM',0", False))
        self.assertEqual(ft.find_playback(text[text.index("Simple mixer control 'Mic'"):]), (None, False))

    async def station(self, air, call, grid, sim=False):
        radio = mock.Mock(state={"band": "20 m", "freq": 14084000, "mode": "PKTUSB"}, caps={"modes": ["PKTUSB"]}, tx_freq=lambda: 14084000)
        radio.command, radio.wide = mock.AsyncMock(return_value=""), mock.AsyncMock()
        sound, folder = Station(air), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        one = ft.Digital(Config(folder), sim, radio, sound, sound, asyncio.Event(), lambda user: self.watched)
        one.state["possible"] = True
        one.start()
        one.do = lambda cmd, value=None: one.command({"cmd": cmd, "value": value}, call, call, grid)
        self.watched = True
        return one

    def test_fox_messages(self):
        self.assertEqual(ft.pieces("K1ABC RR73; W9XYZ <KH1/KH7Z> -08"), ["K1ABC KH1/KH7Z RR73", "W9XYZ KH1/KH7Z -08"])
        self.assertEqual(ft.pieces("K1ABC RR73; W9XYZ <...> +02"), ["K1ABC ... RR73", "W9XYZ ... +02"])
        for text in ("CQ K1ABC FN42", "TNX 73; GL"):
            self.assertEqual(ft.pieces(text), [text])

    async def test_hound(self):
        """Working a Fox: call above 1000 Hz, the report on his frequency, nothing after his RR73."""
        if (time.time() + 3) % 15 < 5:
            await asyncio.sleep(5)  # at the start of a period the station would transmit by itself as well
        air = Air()
        one = await self.station(air, "OE4JHW", "JN87", True)
        s, sent = one.state, []

        def hear(*texts, hz=512, db=-11, number=100):
            fill = lambda text: text.replace(" ... ", " %s " % s["his"]) if s["his"] else text
            lines = [one._line(number * 15, fill(t), "20 m", db=db, dt=0.1, hz=hz) for text in texts for t in ft.pieces(text)]
            one._show(lines)
            one._follow(lines)
            return lines[0]["id"]

        async def transmit():
            with mock.patch.object(ftx, "sound", side_effect=lambda tones, mode, hz: sent.append(hz) or array.array("h", bytes(2))), mock.patch.object(one, "_play", mock.AsyncMock(return_value=True)):
                await one._transmit(time.time())
        try:
            self.assertEqual(await one.do("role", "wolf"), "invalid")
            self.assertEqual(await one.do("role", "hound"), "")
            self.assertEqual(await one.do("cq"), "ft_hound")
            await one.do("auto", False)  # a Hound cannot do without
            self.assertEqual(await one.do("pick", hear("CQ 3Y0QQ CD53")), "")
            self.assertEqual((s["his"], s["next"], s["even"], s["rx_hz"], s["enabled"]), ("3Y0QQ", 1, False, 512, True))
            self.assertGreaterEqual(s["tx_hz"], 1000)
            await transmit()
            hear("DL1QAB RR73; SP9QLN <...> -08")  # he works others, we go on
            self.assertEqual((s["enabled"], s["next"], s["note"]), (True, 1, ""))
            hear("DL1QAB RR73; OE4JHW <...> -14", hz=572)
            self.assertEqual((s["next"], s["got"], s["texts"][2]), (3, "-14", "3Y0QQ OE4JHW R-11"))
            for _ in range(3):
                await transmit()
            self.assertEqual(sent, [s["tx_hz"], 572, 572, 872])
            self.assertIsNone(s["ask"])
            hear("OE4JHW RR73; K9QPP <...> -02")
            self.assertEqual((s["enabled"], s["next"], s["ask"]["call"], s["ask"]["locator"], s["ask"]["rst_rcvd"], s["ask"]["rst_sent"]), (False, 1, "3Y0QQ", "CD53", "-14", "-11"))
            await one.do("next", 5)
            self.assertEqual(s["next"], 1)

            # SuperFox: the report stays where we have called.
            await one.do("role", "super")
            sent.clear()
            await one.do("pick", hear("DL1QAB 3Y0QQ RR73", hz=750))
            hear("OE4JHW 3Y0QQ -09", hz=750)
            await transmit()
            self.assertEqual(sent, [s["tx_hz"]])
            # Only the mode, for a spot beside the usual frequency or a page that tunes the radio itself.
            before = dict(one.rig.state)
            self.assertEqual(await one.do("kind", "FT2"), "")
            self.assertEqual((one.state["mode"], one.rig.state["freq"]), ("FT2", before["freq"]))
            self.assertEqual(await one.do("kind", "FT9"), "invalid")
            await one.do("kind", "FT8")
            await one.do("mode", "FT4")
            self.assertEqual(s["role"], "normal")
            self.assertEqual(await one.do("role", "hound"), "invalid")
        finally:
            await one.stop()

    async def test_robot(self):
        """Fully automatic: whom it answers, when it gives up, what it logs, and that it ends when nobody is there."""
        if (time.time() + 4) % 15 < 6:
            await asyncio.sleep(6)
        one = await self.station(Air(), "OE4JHW", "JN87", True)
        s, had, kept, asked = one.state, set(), [], []
        one.done = lambda user, book, call, band, mode: call in had

        async def keep(user, book, qso):
            kept.append(qso)

        async def who_is(user, book, call):
            asked.append(call)
            return {"name": "Eva", "locator": "JO31ab" if call == "DL1QAB" else "FN42xy"}
        one.keep, one.who_is = keep, who_is

        def hear(*texts, db=-11):
            lines = [one._line(1500, text, "20 m", db=db - i, dt=0.1, hz=700 + 100 * i) for i, text in enumerate(texts)]
            one._show(lines)
            one._follow(lines)

        async def transmit(times=1):
            for _ in range(times):
                with mock.patch.object(ftx, "sound", return_value=array.array("h", bytes(2))), mock.patch.object(one, "_play", mock.AsyncMock(return_value=True)):
                    await one._transmit(time.time())
        try:
            await one.do("role", "hound")
            self.assertEqual(await one.do("robot", "cq"), "invalid")
            await one.do("role", "normal")
            await one.do("auto", False)  # it does not need that
            self.assertEqual(await one.do("robot", "answer"), "")
            self.assertEqual((s["robot"], s["enabled"], s["on"]), ("answer", False, True))
            had.add("F5QAA")
            hear("CQ F5QAA JN18", "CQ NA G4QBB IO91", "CQ DX SP9QCC KO00", "CQ 3 LA3QDD", "DL9QEE K1ABC FN42")
            self.assertEqual(s["enabled"], False)  # worked before, or not meant for us
            hear("CQ DX JA5QWW PM74", "CQ DL1QAB JO31")  # the stronger one
            self.assertEqual((s["his"], s["next"], s["enabled"]), ("JA5QWW", 1, True))
            await transmit(ft.CALLS)
            self.assertEqual((s["his"], s["enabled"], s["robot"]), ("", False, "answer"))  # no answer, given up
            hear("CQ DX JA5QWW PM74", "CQ DL1QAB JO31")
            self.assertEqual((s["his"], s["enabled"]), ("DL1QAB", True))
            await asyncio.sleep(0.05)
            self.assertEqual((s["his_name"], s["his_grid"]), ("Eva", "JO31ab"))
            await transmit()
            hear("K9QPP DL1QAB -07")  # works somebody else
            self.assertEqual((s["enabled"], s["note"], s["robot"]), (False, "", "answer"))
            hear("OE4JHW DL1QAB -09")  # calls us all the same
            self.assertEqual((s["next"], s["enabled"], s["got"]), (3, True, "-09"))
            await transmit()
            hear("OE4JHW DL1QAB RR73")
            self.assertEqual((s["ask"]["call"], s["ask"]["name"], s["ask"]["locator"], s["next"]), ("DL1QAB", "Eva", "JO31ab", 5))
            await transmit()
            self.assertEqual((s["enabled"], s["robot"]), (False, "answer"))
            hear("CQ DL1QAB JO31")
            self.assertFalse(s["enabled"])  # has just been worked, the page may not have stored it yet

            # Waiting for a CQ it never calls CQ itself, whatever is pressed or was going on before.
            self.assertEqual(await one.do("enable", True), "")
            self.assertEqual((s["enabled"], s["robot"]), (False, "answer"))
            s.update(enabled=True, next=6, even=int(time.time() // 15) % 2 == 0)
            with mock.patch.object(one, "_transmit", mock.AsyncMock()) as sent:
                await one._period(int(time.time() // 15), time.time() // 15 * 15 - 14)
                sent.assert_not_called()
            self.assertEqual((s["enabled"], s["robot"]), (False, "answer"))
            await one.do("cq")  # by hand: then the operator is calling
            self.assertEqual((s["enabled"], s["next"], s["robot"]), (True, 6, "off"))
            one.lines = [one._line(time.time() - 14, "CQ G4QBB IO91", "20 m", db=-3, dt=0.1, hz=900), one._line(time.time() - 300, "CQ SP9QCC KO00", "20 m", db=9, dt=0.1, hz=900)]
            self.assertEqual(await one.do("robot", "answer"), "")
            self.assertEqual((s["his"], s["next"], s["enabled"], one._cut), ("G4QBB", 1, True, True))  # who has called a moment ago
            await one.do("enable", False)
            self.assertEqual((s["robot"], s["enabled"]), ("off", False))
            one.lines = []

            # Calling CQ. The caller answers with a report at once, his locator is known from before.
            self.assertEqual(await one.do("robot", "cq"), "")
            self.assertEqual((s["next"], s["enabled"], s["his"]), (6, True, ""))
            hear("CQ K1ABC FN42")
            self.assertEqual((s["next"], s["his"]), (6, ""))
            hear("OE4JHW K9QPP 73")  # a late one is no call
            self.assertEqual(s["his"], "")
            hear("OE4JHW K1ABC -15")
            self.assertEqual((s["his"], s["his_grid"], s["next"]), ("K1ABC", "FN42", 3))
            await transmit()
            hear("OE4JHW K1ABC RR73")
            await asyncio.sleep(0.05)
            self.assertEqual([(q["call"], q["name"]) for q in kept], [("DL1QAB", "Eva")])  # the page was too slow with the first one
            number = s["ask"]["id"]
            await one.do("asked", number - 1)
            self.assertEqual(s["ask"]["call"], "K1ABC")
            await transmit()
            self.assertEqual((s["next"], s["enabled"], s["his"], s["robot"]), (6, True, "", "cq"))  # and on it goes

            # What the page does by itself is no sign that somebody is there.
            one._touched = 5.0
            await one.command({"cmd": "asked", "value": number, "by": "clock"}, "OE4JHW", "OE4JHW", "JN87")
            self.assertEqual((s["ask"], one._touched), (None, 5.0))
            await transmit()
            self.assertEqual((s["robot"], s["enabled"], s["note"]), ("off", False, "ft_watch"))
            one.lines = []  # the invented band goes on meanwhile
            await one.do("robot", "answer")
            one._touched = 5.0
            hear("CQ G4QBB IO91")
            self.assertEqual((s["robot"], s["enabled"], s["note"]), ("off", False, "ft_watch"))
            for stop in (("halt", None), ("enable", False), ("mode", "FT4"), ("band", "40 m")):
                await one.do("robot", "cq")
                self.assertTrue(s["enabled"])
                await one.do(*stop)
                self.assertEqual((s["robot"], s["enabled"]), ("off", False), stop)
            await one.do("robot", "cq")
            one.cut()  # SWR and all the other protections
            self.assertEqual((s["robot"], s["enabled"]), ("off", False))
            await one.do("robot", "cq")
            await one.do("robot", "off")
            self.assertFalse(s["enabled"])
            await one.do("autolog", True)
            self.assertNotIn("robot", one.config["ft"])
            self.assertTrue(one.config["ft"]["autolog"])
        finally:
            await one.stop()

    def test_fox_queue(self):
        """What the Fox sends to whom."""
        one, now = fox.Fox("OE4JHW", "JN87", lambda grid: {"JO31": 800, "PM74": 9000, "EN52": 7600}.get(grid)), [1000.0]

        def hear(text, db=-8, hz=1500):
            one.hear({**ft.understand(text), "db": db, "hz": hz, "country": "", "code": ""}, now[0])

        def send(slots=2, order="call", auto=True, max_db=30, whole=True):
            out = one.compose(slots, order, max_db, auto, "20 m", now[0])
            self.assertLessEqual(len(out), slots)
            logged = one.sent(out, "20 m", now[0] + 13) if whole else []
            now[0] += 30
            return [text for text, _ in out], [w["call"] for w in logged]

        self.assertEqual(send(), (["CQ OE4JHW JN87"], []))
        hear("OE4JHW DL1QAB JO31", db=-7)
        hear("OE4JHW K9QPP EN52", db=5)
        hear("OE4JHW JA5QWW PM74", db=-13)
        hear("OE4JHW F5QXX JN18", hz=700)  # is not in Hound mode
        self.assertEqual(sorted(one.callers), ["DL1QAB", "JA5QWW", "K9QPP"])
        self.assertEqual([one._order(order, 30, "20 m") for order in ("db", "distance", "call")], [["K9QPP", "DL1QAB", "JA5QWW"], ["JA5QWW", "K9QPP", "DL1QAB"], ["DL1QAB", "JA5QWW", "K9QPP"]])
        self.assertEqual(one._order("db", -8, "20 m"), ["JA5QWW"])
        one.want("K9QPP")
        self.assertEqual(send(auto=False), (["K9QPP OE4JHW +04"], []))
        hear("OE4JHW K9QPP R-11")
        self.assertEqual(send(), (["K9QPP RR73; DL1QAB <OE4JHW> -08", "JA5QWW OE4JHW -12"], ["K9QPP"]))  # only even reports
        # Cut off: nothing has been said, so nothing goes into the log, and it comes again.
        hear("OE4JHW DL1QAB R-02")
        self.assertEqual(send(whole=False), (["DL1QAB RR73; JA5QWW <OE4JHW> -12"], []))
        self.assertEqual(send(slots=1), (["DL1QAB RR73; JA5QWW <OE4JHW> -12"], ["DL1QAB"]))
        # He has not heard the RR73: once more, but not into the log again.
        hear("OE4JHW DL1QAB R-02")
        self.assertEqual(send(), (["DL1QAB RR73; JA5QWW <OE4JHW> -12", "CQ OE4JHW JN87"], []))  # a CQ every two minutes if a signal is free
        # Three reports without an answer: given up. If the answer comes later it counts all the same.
        self.assertEqual(one.show("call", "20 m", now[0])["work"][0]["tries"], 3)
        self.assertNotIn("JA5QWW", " ".join(send()[0]))
        hear("OE4JHW JA5QWW R-20")
        self.assertEqual(send()[1], ["JA5QWW"])
        self.assertEqual((one.show("call", "20 m", now[0])["count"], one.rate(now[0])), (3, one.rate(now[0])))
        # Worked already: not by itself, but if the operator wants it, and then it is still the same QSO.
        hear("OE4JHW DL1QAB JO31")
        self.assertNotIn("DL1QAB", " ".join(send()[0]))
        one.want("DL1QAB")
        self.assertIn("DL1QAB OE4JHW -08", send()[0])
        hear("OE4JHW DL1QAB R-02")
        self.assertEqual(send(), (["DL1QAB OE4JHW RR73"], []))
        one.want("DL1QAB")
        self.assertEqual(one.queue, [])
        # Who is not heard any more does not call any more.
        hear("OE4JHW LA3QFC JO59")
        now[0] += 90
        self.assertEqual(one.waiting(now[0]), {})
        # Longer callsigns do not fit into the double message.
        for text in ("OE4JHW DL/W9XYZ", "OE4JHW K1ABC/P FN42"):
            hear(text)
        texts = send(slots=5)[0]
        self.assertIn("<DL/W9XYZ> OE4JHW -08", texts)
        hear("OE4JHW DL/W9XYZ R-05")
        hear("OE4JHW G4QKU IO91")
        self.assertIn("<DL/W9XYZ> OE4JHW RR73", send(slots=5)[0])

    def test_fox_with_prefix(self):
        one = fox.Fox("KH1/KH7Z", "AJ10")
        self.assertEqual(one.compose(1, "call", 30, True, "20 m", 0)[0][0], "CQ KH1/KH7Z")
        for text in ("KH7Z K1ABC FN42", "KH7Z W9XYZ EN37"):
            one.hear({**ft.understand(text), "db": -9, "hz": 1500, "country": "", "code": ""}, 1)
        one.sent(one.compose(1, "call", 30, True, "20 m", 2), "20 m", 3)
        one.hear({**ft.understand("KH7Z K1ABC R-11"), "db": -9, "hz": 300, "country": "", "code": ""}, 20)
        self.assertEqual(one.compose(1, "call", 30, True, "20 m", 32)[0][0], "K1ABC RR73; W9XYZ <KH1/KH7Z> -08")

    @unittest.skipUnless(ftx.available(), "needs WSJT-X")
    async def test_fox_signals(self):
        """Five signals at once, coded, mixed and read again by WSJT-X. The level is that of one signal."""
        mode, folder = ftx.MODES["FT8"], tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        texts = ["K1ABC RR73; W9XYZ <OE4JHW> -08", "G4QKU OE4JHW +04", "<DL/W9XYZ> OE4JHW RR73", "SP9QLN OE4JHW -12", "CQ OE4JHW JN87"]
        tones = [await ftx.tones_of(text, mode) for text in texts]
        self.assertTrue(all(tones))
        mixed, noise = ft.together(tones, mode), random.Random(1)
        self.assertLessEqual(max(map(abs, mixed)), 32000)
        rate, samples = ftx.RATE / 12000, array.array("h", [int(noise.gauss(0, 100)) for _ in range(180000)])
        for i in range(int(len(mixed) / rate)):
            samples[6000 + i] += int(mixed[int(i * rate)] * 0.2)
        found = [f for f in await ftx.decode(folder, samples, mode, call="K1ABC", his_call="OE4JHW")]
        self.assertEqual(sorted((round((f["hz"] - 300) / 60), f["text"].replace("<...>", "...")[-4:]) for f in found), [(i, text[-4:]) for i, text in enumerate(texts)])

    async def test_fox(self):
        """The whole way: role, place, sending, answer, log."""
        if time.time() % 15 > 8:
            await asyncio.sleep(15 - time.time() % 15)  # at the end of a period the invented callers would be heard as well
        one = await self.station(Air(), "OE4JHW", "JN87", True)
        s, kept, broken = one.state, [], [True]

        async def keep(user, book, qso):
            if broken[0]:
                raise OSError("full")
            kept.append((user, book, qso))
        one.keep = keep

        async def transmit():
            with mock.patch.object(one, "_play", mock.AsyncMock(return_value=True)) as play:
                await one._transmit(time.time())
                return play

        def hear(*texts):
            one._follow([one._line(time.time(), text, "20 m", db=-9, dt=0.1, hz=1700) for text in texts])
        try:
            one.rig.tx_freq = lambda: 14074000
            self.assertEqual(await one.do("role", "fox"), "")
            one.rig.command.assert_any_await({"cmd": "freq", "value": 14090000})
            self.assertEqual((s["role"], s["even"], s["fox"]["callers"]), ("fox", True, []))
            one.rig.tx_freq = lambda: 14076500
            self.assertEqual(await one.do("enable", True), "ft_fox_place")
            one.rig.tx_freq = lambda: 14090000
            self.assertEqual(await one.do("fox", {"slots": 9, "order": "nonsense", "max_db": 99, "auto": True}), "")
            self.assertEqual((s["fox_set"], one.span()), ({"slots": 5, "order": "random", "max_db": 30, "auto": True}, (300, 290)))
            self.assertEqual(one.config["ft"]["fox"], s["fox_set"])
            self.assertEqual(await one.command({"cmd": "enable", "value": True, "log": "club"}, "eva", "OE4JHW", "JN87"), "")
            await transmit()
            self.assertEqual({line["text"] for line in one.lines}, {"CQ OE4JHW JN87"})
            hear("OE4JHW DL1QAB JO31", "OE4JHW K9QPP EN52", "SP9QLN OE4QQQ JN87")
            self.assertEqual(s["fox"]["calling"], 2)
            play = await transmit()
            self.assertFalse(play.await_args.kwargs["steady"])  # no reason for Auto-Level to get louder
            hear("OE4JHW DL1QAB R-02")
            await transmit()  # the log cannot be written
            self.assertEqual((kept, s["note"], len(one._unkept)), ([], "ft_fox_log", 1))
            broken[0] = False
            hear("OE4JHW K9QPP R-15")
            await transmit()
            self.assertEqual((s["note"], one._unkept, s["ask"]), ("", [], None))
            self.assertEqual([(user, book, q["call"], q["locator"], q["rst_sent"], q["rst_rcvd"], q["mode"]) for user, book, q in kept],
                             [("eva", "club", "DL1QAB", "JO31", "-08", "-02", "FT8"), ("eva", "club", "K9QPP", "EN52", "-08", "-15", "FT8")])
            self.assertTrue(all(14090300 <= q["freq"] <= 14090540 for *_, q in kept))
            self.assertEqual(s["fox"]["count"], 2)
            # The protections: nobody there, somebody else's place.
            self.assertTrue(s["enabled"])
            one._touched -= one.mode.watch + 1
            await one.command({"cmd": "present"}, "eva", "OE4JHW", "JN87")
            await transmit()
            self.assertEqual((s["enabled"], s["note"]), (False, "ft_watch"))
            await one.do("enable", True)
            one._touched -= one.mode.watch + 1
            await one.do("awake")
            self.assertEqual(one._allowed(), "")
            one.rig.tx_freq = lambda: 14074000
            self.assertEqual(one._allowed(), "ft_fox_place")
            for word in ("pick", "log"):
                self.assertEqual(await one.do(word, 1), "invalid")
            self.assertEqual(await one.do("role", "normal"), "")
            one.rig.command.assert_awaited_with({"cmd": "freq", "value": 14074000})
            self.assertIsNone(s["fox"])
        finally:
            await one.stop()

    async def test_signature(self):
        one = await self.station(Air(), "OE4JHW", "JN87", True)
        asked, said = [], ["2026-12-29 3Y0QQ 123456 VERIFIED"]

        class Answer:
            status, content = 200, mock.Mock(read=mock.AsyncMock(side_effect=lambda n: said[0].encode()))
            async def __aenter__(self):
                return self
            async def __aexit__(self, *_):
                pass
        try:
            with mock.patch.object(aiohttp.ClientSession, "get", lambda self_, url: asked.append(str(url)) or Answer()):
                for text, word in ((said[0], "good"), ("x INVALID", "bad"), ("sorry", "unknown")):
                    said[0] = text
                    one._check("VP2X/K1JT", "123456", 1798569000)
                    await one._proof
                    self.assertEqual(one.state["sign"], {"call": "VP2X/K1JT", "word": word})
            self.assertEqual(asked[0], "https://www.9dx.cc/check/VP2X%2FK1JT/2026-12-29T18:30:00Z/123456.text")
            one._check("3Y0QQ", "000000", 0)
            self.assertEqual((one.state["sign"]["word"], len(asked)), ("none", 3))
        finally:
            await one.stop()

    @unittest.skipUnless(shutil.which("gfortran") and Path("/usr/include/fftw3.f03").exists(), "needs gfortran and FFTW")
    async def test_superfox(self):
        """The real decoder and the test transmitter of WSJT-X."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        subprocess.run(["bash", str(Path(__file__).parent.parent / "superfox" / "build.sh"), str(folder / "bin"), "sim"], check=True, capture_output=True)
        subprocess.run([str(folder / "bin" / "sfoxsim"), "750", "0.0", "MM", "K1JT", "5", "4", "1", "0", "1", "-12"], cwd=folder, check=True, capture_output=True)
        samples = array.array("h", next(folder.glob("*.wav")).read_bytes()[44:])
        with mock.patch.dict(os.environ, {"EASYRIG_SUPERFOX": str(folder / "bin")}):
            found, signed = await ftx.decode_fox(folder, samples, 1798569000)
            self.assertIn({"db": -12, "dt": 0.1, "hz": 750, "text": "W0AAA K1JT RR73"}, found)
            self.assertIn("W5FFF K1JT -18", [f["text"] for f in found])
            self.assertEqual((len(found), signed), (10, ("K1JT", "000000")))
            self.assertEqual(await ftx.decode_fox(folder, samples[:5000], 1798569000), ([], None))

    @unittest.skipUnless(ftx.available(), "needs WSJT-X")
    async def test_fox_on_the_air(self):
        """The double message of a Fox through coder and decoder of WSJT-X."""
        mode, folder = ftx.MODES["FT8"], tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        tones, noise = await ftx.tones_of("K1ABC RR73; OE4JHW <3Y0QQ> -08", mode), random.Random(1)
        samples = array.array("h", [int(noise.gauss(0, 400)) for _ in range(180000)])
        for i, v in enumerate(ftx.sound(tones, mode, 512, ftx.WORK)):
            samples[6000 + i] += int(v * 0.03)
        found = await ftx.decode(folder, samples, mode, call="OE4JHW", his_call="3Y0QQ")
        self.assertEqual([ft.pieces(f["text"]) for f in found], [["K1ABC 3Y0QQ RR73", "OE4JHW 3Y0QQ -08"]])

    @unittest.skipUnless(ftx.available(), "needs WSJT-X")
    async def test_two_stations(self):
        """Everything real except the radio waves: two stations work each other in FT2."""
        await self._work("FT2", "", 60)

    @unittest.skipUnless(ftx.available(), "needs WSJT-X")
    async def test_two_slow_stations(self):
        """The same with the shortest periods of FST4 and Q65."""
        await self._work("FST4", "15", 200)
        await self._work("Q65", "15A", 200)

    async def _work(self, mode, kind, patience):
        air = Air()
        a, b = await self.station(air, "OE4JHW", "JN87"), await self.station(air, "EA4QZT", "IN80")
        waves = asyncio.ensure_future(air.run())
        try:
            for one in (a, b):
                self.assertEqual(await one.do("mode", mode), "")
                if kind:
                    self.assertEqual(await one.do("length", kind), "")
                await one.receive(True)
            await a.do("first", True)
            await a.do("tx_hz", 1200)
            self.assertEqual(await a.do("cq"), "")
            clicked, until = False, time.monotonic() + patience
            while not (a.state["ask"] and b.state["ask"] and not a.state["enabled"] and not b.state["enabled"]):
                self.assertLess(time.monotonic(), until, (a.lines, b.lines))
                await asyncio.sleep(0.05)
                call = next((line for line in b.lines if line["kind"] == "cq"), None)
                if call and not clicked:
                    clicked = True
                    self.assertEqual(await b.do("pick", call["id"]), "")
            for one, other, grid in ((a, "EA4QZT", "IN80"), (b, "OE4JHW", "JN87")):
                ask = one.state["ask"]
                self.assertEqual((ask["call"], ask["locator"], ask["mode"], ask["band"]), (other, grid, mode, "20 m"))
                self.assertAlmostEqual(ask["freq"], 14085200, delta=5)
                self.assertRegex(ask["rst_sent"] + ask["rst_rcvd"], r"^[+-]\d\d[+-]\d\d$")
            self.assertEqual([line["text"] for line in b.lines if line["tx"]][:3][0], "OE4JHW EA4QZT IN80")
            self.assertIn("OE4JHW EA4QZT 73", [line["text"] for line in b.lines if line["tx"]])
        finally:
            for one in (a, b):
                await one.stop()
            waves.cancel()

    async def test_course(self):
        """Every step without waiting for the clock."""
        air = Air()
        one = await self.station(air, "OE4JHW", "JN87", True)
        s = one.state

        def hear(text, hz=1000, db=-7, number=101):
            lines = [one._line(number * 15, text, "20 m", db=db, dt=0.1, hz=hz)]
            one._show(lines)
            one._follow(lines)
            return lines[0]["id"]

        try:
            self.assertEqual(await one.do("enable", True), "")  # CQ is always possible
            await one.do("halt")
            self.assertEqual(await one.do("pick", hear("CQ EA4QZT IN80")), "")
            self.assertEqual((s["his"], s["his_grid"], s["next"], s["texts"][0], s["report"], s["even"], s["tx_hz"], s["enabled"]), ("EA4QZT", "IN80", 1, "EA4QZT OE4JHW JN87", "-07", True, 1000, True))
            hear("OE4JHW EA4QZT -12")
            self.assertEqual((s["next"], s["got"], s["texts"][2], s["ask"]), (3, "-12", "EA4QZT OE4JHW R-07", None))
            hear("OE4JHW EA4QZT RR73")
            self.assertEqual((s["next"], s["ask"]["call"], s["ask"]["rst_rcvd"]), (5, "EA4QZT", "-12"))
            first = s["ask"]["id"]
            hear("OE4JHW EA4QZT RR73")
            self.assertEqual(s["ask"]["id"], first)  # asked once
            one._sent(5)
            self.assertEqual((s["enabled"], s["next"]), (False, 6))
            await one.do("log", False)
            self.assertIsNone(s["ask"])

            # Called while calling CQ, only if wanted.
            await one.do("cq")
            hear("OE4JHW LA3QNG JO59")
            self.assertEqual(s["his"], "")
            await one.do("first", True)
            hear("OE4JHW LA3QNG JO59")
            self.assertEqual((s["his"], s["next"]), ("LA3QNG", 2))
            hear("OE4JHW LA3QNG R-15")
            self.assertEqual(s["next"], 4)
            one._sent(4)
            self.assertEqual(s["ask"]["call"], "LA3QNG")
            hear("OE4JHW LA3QNG R-15")  # has not read it: once more
            self.assertEqual((one._closing, s["next"]), (False, 4))

            # The other one works somebody else.
            await one.do("pick", hear("CQ PA3QNL JO22"))
            his_hz = one.lines[-1]["hz"]
            one._put(tx_hz=his_hz)
            hear("DJ2QXX PA3QNL -09")
            self.assertEqual((s["enabled"], s["next"], s["his"], s["note"]), (True, 1, "PA3QNL", "ft_busy"))  # he may take us next
            self.assertGreaterEqual(abs(s["tx_hz"] - his_hz), 60)  # not where DJ2QXX may be
            beside = s["tx_hz"]
            hear("DJ2QXX PA3QNL RR73")
            self.assertEqual((s["enabled"], s["tx_hz"]), (True, beside))  # and not somewhere else each time
            hear("CQ PA3QNL JO22")
            self.assertEqual((s["enabled"], s["note"]), (True, ""))
            hear("DJ2QXX PA3QNL -09")
            hear("OE4JHW PA3QNL -11")
            self.assertEqual((s["enabled"], s["next"], s["note"]), (True, 3, ""))
            await one.do("halt")
            await one.do("hold", True)
            await one.do("pick", hear("CQ PA3QNL JO22"))
            one._put(tx_hz=his_hz)
            hear("DJ2QXX PA3QNL -09")
            self.assertEqual((s["enabled"], s["tx_hz"]), (True, his_hz))  # held by the user
            await one.do("hold", False)
            await one.do("halt")
            self.assertEqual(await one.do("his", "NOCALL"), "call")
            self.assertEqual(await one.do("nonsense"), "invalid")
            self.assertEqual(await one.do("tx_hz", "x"), "invalid")

            # Nobody there, nobody awake, other band: no transmission.
            one._touched, one._band = time.time(), "20 m"
            self.assertEqual(one._allowed(), "")
            self.watched = False
            self.assertEqual(one._allowed(), "ft_alone")
            one._touched -= one.mode.watch + 1
            self.assertEqual(one._allowed(), "ft_watch")
            one._band = "40 m"
            self.assertEqual(one._allowed(), "ft_moved")
            await one.do("pick", hear("CQ PA3QNL JO22"))
            self.watched = False
            await one._transmit(time.time())
            self.assertEqual((s["enabled"], s["note"], one.sender.count), (False, "ft_alone", 0))
        finally:
            await one.stop()

    async def test_cut_off(self):
        air = Air()
        one = await self.station(air, "OE4JHW", "JN87", True)
        try:
            await one.do("cq")
            one._cut = False
            task = one._sending = asyncio.ensure_future(one._transmit(time.time()))
            while not one.state["sending"]:
                await asyncio.sleep(0.02)
            begun = time.monotonic()
            one.cut()  # SWR
            await task
            self.assertLess(time.monotonic() - begun, 0.5)
            self.assertEqual((one.state["enabled"], one.state["sending"], one.sender.who), (False, "", None))
            self.assertEqual(await one.do("tune", True), "")
            while not one.state["tune"]:
                await asyncio.sleep(0.02)
            await one.do("halt")
            self.assertFalse(one.state["tune"])
        finally:
            await one.stop()


class OriginTest(unittest.TestCase):
    def test_where(self):
        o = origin.Origins()
        self.assertEqual((o.where("192.168.1.9"), o.where("8.8.8.8"), o.where("127.0.0.1")), ("local", "net", "local"))  # nothing known yet
        o.networks = origin.parse_ip(json.dumps([
            {"ifname": "eth0", "addr_info": [{"local": "192.168.1.5", "prefixlen": 24}, {"local": "2a02:1234:5:6::5", "prefixlen": 64}, {"local": "fe80::1", "prefixlen": 64}]},
            {"ifname": "wg0", "addr_info": [{"local": "10.8.0.1", "prefixlen": 24}]}, {"ifname": "tailscale0", "addr_info": [{"local": "100.90.1.2", "prefixlen": 32}]}]))
        o.routers = {ipaddress.ip_address("192.168.1.1")}
        for address, where in (("192.168.1.77", "local"), ("::ffff:192.168.1.77", "local"), ("2a02:1234:5:6::99", "local"), ("fe80::2%eth0", "local"), ("::1", "local"),
                               ("10.8.0.7", "vpn"), ("100.101.3.4", "vpn"), ("192.168.50.3", "vpn"), ("192.168.1.1", "net"), ("8.8.4.4", "net"), ("2a02:9999::1", "net"), ("", "net"), (None, "net")):
            self.assertEqual(o.where(address), where, address)
        self.assertEqual(o.where("127.0.0.1", {"X-Forwarded-For": "1.2.3.4"}), "net")

    def test_mac(self):
        found = origin.parse_ifconfig("""lo0: flags=8049<UP,LOOPBACK> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST> mtu 1500
\tinet6 fe80::14a4:1%en0 prefixlen 64 secured scopeid 0xb
\tinet 192.168.1.23 netmask 0xffffff00 broadcast 192.168.1.255
utun4: flags=8051<UP,POINTOPOINT> mtu 1280
\tinet 10.6.0.2 --> 10.6.0.2 netmask 0xffffff00
""")
        self.assertEqual([(str(n), t) for n, t in found], [("127.0.0.0/8", False), ("192.168.1.0/24", False), ("fe80::/64", False), ("10.6.0.0/24", True)])


class GitUpdateTest(unittest.IsolatedAsyncioTestCase):
    async def test_update(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)

        def git(where, *command):
            subprocess.run(["git", "-C", str(where), "-c", "user.name=x", "-c", "user.email=x@example.org", *command], check=True, capture_output=True)

        def release(version):
            (folder / "a" / "easyrig" / "changes.json").write_text(json.dumps([{"version": version, "date": "2027-01-01", "notes": {"en": ["x"]}}]))
            git(folder / "a", "add", "-A")
            git(folder / "a", "commit", "-qm", version)

        (folder / "a" / "easyrig").mkdir(parents=True)
        git(folder / "a", "init", "-q", "-b", "main")
        release("1.0.0")
        git(folder, "clone", "-q", str(folder / "a"), str(folder / "b"))
        release("99.0.0")
        restarted = []
        with mock.patch.dict(update.os.environ, {"EASYRIG_GIT": str(folder / "b")}):
            updater = update.Updater(lambda: restarted.append(1))
        await updater.check()
        info = updater.info()
        self.assertEqual((info["latest"], info["possible"], info["git"], info["state"]), ("99.0.0", True, True, ""))
        updater.install()
        self.assertEqual(updater.state(), "download")
        await updater._task
        self.assertEqual(restarted, [1])
        self.assertIn("99.0.0", (folder / "b" / "easyrig" / "changes.json").read_text())
        release("99.1.0")
        (folder / "b" / "easyrig" / "changes.json").write_text("changed by hand")
        updater.word = ""
        updater.install()
        await updater._task
        self.assertEqual((updater.state(), len(restarted)), ("failed", 1))  # nothing of the user is overwritten
        self.assertEqual((folder / "b" / "easyrig" / "changes.json").read_text(), "changed by hand")


    async def test_untested_versions(self):
        """KONAMI: another branch counts, too, as long as it is newer than what has been released."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        conf, have = Config(folder / "data", setup=False), {"main": "99.0.0"}
        updater = update.Updater(lambda: None, conf)
        updater.git, updater.request = None, folder / "update"

        async def look(branch):
            if branch not in have:
                raise update.UpdateError("private")
            return [{"version": have[branch], "date": "2027-01-01", "notes": {"en": ["x"]}}]
        seen = lambda: [updater.info()[k] for k in ("latest", "testing", "untested", "back")]
        with mock.patch.object(updater, "_look", look), mock.patch.object(update, "STATE", folder / "state"):
            have["testing"] = "99.1.0"
            await updater.check()
            self.assertEqual(seen(), ["99.0.0", False, False, ""])  # nobody gets them without asking
            updater.install()
            self.assertEqual(updater.request.read_text(), "")
            with self.assertRaises(update.UpdateError):
                updater.choose(True)  # not in the middle of an update
            updater.request.unlink()
            updater.choose(True)
            self.assertEqual(Config(folder / "data", setup=False)["channel"], "testing")  # also after a restart
            self.assertEqual(seen(), [None, True, False, ""])
            await updater.check()
            self.assertEqual(seen(), ["99.1.0", True, True, ""])
            updater.install()
            self.assertEqual(updater.request.read_text(), "testing")
            updater.request.unlink()
            have["main"] = "99.2.0"  # released meanwhile, the branch is behind
            await updater.check()
            self.assertEqual(seen(), ["99.2.0", True, False, ""])
            del have["testing"]
            await updater.check()
            self.assertEqual(seen()[0], "99.2.0")
            have["main"] = "0.1.0"  # and back from an untested one
            updater.choose(False)
            await updater.check()
            self.assertEqual(seen(), ["0.1.0", False, False, "0.1.0"])
            updater.install()
            self.assertEqual(updater.request.read_text(), "")

    def test_branch_in_the_installer(self):
        """The web server has no root rights, so only one word of what it writes may count."""
        script = (Path(easyrig.__file__).parent.parent / "install.sh").read_text("utf-8")
        line = re.search(r"^  (if \[ -f /run/easyrig/update \] .*; fi)$", script, re.M).group(1)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for text, branch in ((None, "main"), ("", "main"), ("testing", "testing"), ("testing; reboot", "main"), ("$(reboot)", "main"), ("main2", "main")):
            if text is not None:
                (folder / "update").write_text(text)
            out = subprocess.run(["bash", "-euc", "BRANCH=main\n%s\necho $BRANCH" % line.replace("/run/easyrig/update", str(folder / "update"))], capture_output=True, text=True)
            self.assertEqual((out.stdout.strip(), out.returncode), (branch, 0), text)
        self.assertEqual(script.count("$BRANCH"), 2)  # both ways to fetch it

    async def test_untested_versions_from_git(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)

        def git(where, *command):
            subprocess.run(["git", "-C", str(where), "-c", "user.name=x", "-c", "user.email=x@example.org", *command], check=True, capture_output=True)

        def release(version):
            (folder / "a" / "easyrig" / "changes.json").write_text(json.dumps([{"version": version, "date": "2027-01-01", "notes": {"en": ["x"]}}]))
            git(folder / "a", "add", "-A")
            git(folder / "a", "commit", "-qm", version)
        (folder / "a" / "easyrig").mkdir(parents=True)
        git(folder / "a", "init", "-q", "-b", "main")
        release("98.0.0")
        git(folder, "clone", "-q", str(folder / "a"), str(folder / "b"))
        with mock.patch.dict(update.os.environ, {"EASYRIG_GIT": str(folder / "b")}):
            updater = update.Updater(lambda: None, Config(folder / "data", setup=False))
        updater.choose(True)
        await updater.check()  # no such branch yet
        self.assertEqual(updater.info()["latest"], "98.0.0")
        git(folder / "a", "checkout", "-qb", "testing")
        release("99.0.0")
        await updater.check()
        self.assertEqual((updater.info()["latest"], updater.untested), ("99.0.0", True))
        updater.install()
        await updater._task
        self.assertIn("99.0.0", (folder / "b" / "easyrig" / "changes.json").read_text())


class ChoiceTest(unittest.IsolatedAsyncioTestCase):
    def test_sound_cards_of_a_mac(self):
        raw = json.dumps({"SPAudioDataType": [{"_name": "coreaudio_device", "_items": [
            {"_name": "MacBook Pro Speakers", "coreaudio_device_output": 2}, {"_name": "USB Audio CODEC", "coreaudio_device_input": 2}, {"_name": "USB Audio CODEC", "coreaudio_device_input": 2, "coreaudio_device_output": 2}]}]})
        self.assertEqual(audio.parse_mac(raw), [{"id": "mac:USB Audio CODEC", "name": "USB Audio CODEC"}])
        self.assertEqual(audio.parse_mac("{}"), [])

    async def test_examples_only_in_the_simulation(self):
        with mock.patch.object(audio, "_list_devices", mock.AsyncMock(return_value=[])):
            self.assertEqual(await audio.list_devices(False), [])
            self.assertEqual(len(await audio.list_devices(True)), 2)
        with mock.patch.object(Path, "glob", lambda *_: []):
            self.assertEqual(server.serial_ports(False), [])
            self.assertTrue(all(device.valid_port(p["id"]) for p in server.serial_ports(True)))
        files = {"cu.*": ["/dev/cu.usbserial-14201", "/dev/cu.Bluetooth-Incoming-Port", "/dev/cu.debug-console"]}
        with mock.patch.object(Path, "glob", lambda _, pattern: [Path(p) for p in files.get(pattern, [])]):
            self.assertEqual(server.serial_ports(True), [{"id": "/dev/cu.usbserial-14201", "name": "usbserial-14201"}])


class SpotMapTest(unittest.TestCase):
    def test_what_is_missing(self):
        book = Logbook(tempfile.mkdtemp())
        self.addCleanup(book.close)
        for call, mode, khz in (("JA1ABC", "USB", 14200000), ("JA2ABC", "FT4", 7047500), ("JA3ABC", "RTTY", 14085000), ("DL1ABC", "CW", 7010000)):
            book.add({"call": call, "mode": mode, "freq": khz, "band": band_of(khz), "time": "2026-12-27 10:00:00"})
        self.assertEqual(book.worked()["places"], {"Japan": ["20 m", "40 m", "DIGI", "PHONE"], "Fed. Rep. of Germany": ["40 m", "CW"]})

    def test_place_of_a_spot(self):
        spot = cluster.make_spot("OE4JHW", 14025.0, "VP8LP", "", 0)
        self.assertEqual((round(spot["lat"]), round(spot["lon"]), spot["country"]), (-52, -59, "Falkland Islands"))
        self.assertIsNone(cluster.make_spot("OE4JHW", 14025.0, "OE4JHW/MM", "", 0)["lat"])
        at = lambda call, text="": cluster.make_spot("DL1ABC", 14025.0, call, text, 0)["at"]
        self.assertEqual([round(x) for x in at("OE4JHW", "JO20<TR>JN87 tnx")[:2]], [48, 17])  # the second is that of the station
        self.assertEqual(at("OE4JHW", "JN87dq")[2], "grid")
        self.assertIsNone(at("OE4JHW", "FT8 RR73 JN73"))  # greetings
        self.assertIsNone(at("OE4JHW", "FN31"))  # that of the other one
        self.assertIsNone(at("OE4JHW/MM", "JN87"))
        self.assertEqual((at("K6ABC")[1], at("K6ABC/4")[1], at("W1AW")[2]), (-120, -82.5, "area"))


class WattsTest(unittest.IsolatedAsyncioTestCase):
    async def test_full_power(self):
        """The table of Hamlib says 200 W for the FTDX10, the step of its setting tells the truth."""
        async def tell(maker, step, mode="USB", table=None):
            radio = rig.Rig.__new__(rig.Rig)
            radio.config, radio.caps, radio._missing, radio.changed, radio._power_of = {"rig": {"maker": maker}}, {"levels": {"RFPOWER": {"min": 0, "max": 1, "step": step}}}, set(), asyncio.Event(), None
            radio.state = {"band": "20 m", "mode": mode, "freq": 14205000, "watts": None, "watts_top": None}
            answers = table or {}
            radio._link = mock.Mock(ask=mock.AsyncMock(side_effect=lambda c: {"Power mW": str(answers[c.split()[-1]])} if answers else self.fail(c)))
            await radio._read_watts()
            return radio.state["watts"], radio.state["watts_top"]
        self.assertEqual(await tell("Yaesu", 0.01), (100, 100))
        self.assertEqual(await tell("Yaesu", 0.005), (200, 200))
        self.assertEqual(await tell("Yaesu", 1 / 255, table={"USB": 100000}), (100, 100))
        self.assertEqual(await tell("Icom", 0.003922, "AM", {"AM": 25000, "USB": 100000}), (25, 100))
        self.assertEqual(await tell("Elecraft", 0.01, "USB", {"USB": 12000}), (12, 12))
        self.assertEqual(await tell("Icom", 0.01, "USB", {"USB": 0}), (None, None))

    def test_level_slides(self):
        loud = array.array("h", level.scaled(array.array("h", [10000] * 640), 0.1, 0.2))
        self.assertEqual((loud[0], loud[320]), (1000, 1500))
        self.assertLess(max(b - a for a, b in zip(loud, loud[1:])), 3)


class ScuLanSpectrumTest(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def body(code, middle, left, code2=6, middle2=18100000, left2=18000000):
        """A picture as the FTDX101D sends it: a carrier in the middle of MAIN and at the left end of SUB."""
        out = bytearray(4096)
        out[:1700] = bytes([210]) * 1700
        out[29 + 396], out[850 + 29] = 100, 90
        out[3062], out[3084] = code, code2
        for at, hz in ((3072, middle), (3076, left), (3094, middle2), (3098, left2)):
            out[at:at + 4] = hz.to_bytes(4, "big")
        return bytes(out)

    def test_picture(self):
        main, sub = lan.LAYOUTS["0681"]
        body = self.body(0x47, 14074000, 14100000)
        start, span, points, mode = lan.picture(body, main)
        self.assertEqual((start, span, len(points), mode, points.index(max(points))), (13974000, 200000, 792, "center", 396))
        self.assertEqual(lan.picture(body, main, "fix")[0], 14100000)  # what the radio says counts more
        self.assertEqual(lan.picture(self.body(0x87, 14074000, 14100000), main)[::3], (14100000, "fix"))
        self.assertEqual(lan.picture(body, sub)[:2], (18050000, 100000))
        self.assertIsNone(lan.picture(body, lan.LAYOUTS["0761"][0]))  # not that of a FTDX10
        self.assertIsNone(lan.picture(body[:100], main))
        self.assertEqual([lan.mode_of(c) for c in "02359B"], ["center", "fix", "center", "center", "fix", "fix"])
        self.assertEqual([lan.setting_for(*x) for x in (("center", "9"), ("fix", "4"), ("cursor", "0"), ("center", "B"))], ["3", "A", "1", "5"])

    def test_settings(self):
        old = {"host": "10.0.0.5", "port": 50000, "user": "me", "password": "pw"}
        self.assertEqual(lan.check_settings({"host": " 10.0.0.5 ", "port": "50000", "user": "me", "password": ""}, old), old)
        self.assertEqual(lan.check_settings({"host": "10.0.0.6", "user": "me"}, old)["password"], "")  # only for the unit it was entered for
        for bad in ({"host": "a b"}, {"host": "a", "port": 65535}, {"host": "a", "password": "x" * 33}):
            with self.assertRaises(ValueError):
                lan.check_settings(bad, old)

    async def test_session(self):
        unit, folder = FakeScuLan(password="secret"), tempfile.mkdtemp()
        base = await unit.start()
        config, radio = Config(folder), mock.Mock(state={"freq": 14205000, "vfo": "A", "status": "online"})
        radio.scope_mode, radio.set_scope = mock.AsyncMock(return_value=""), mock.AsyncMock(return_value="")
        config["sdr"] = {**config["sdr"], "enabled": True, "source": "lan"}
        config["rig"] = {**config["rig"], "model": 1042}
        config["sculan"] = {"host": "127.0.0.1", "port": base, "user": "defaultuser", "password": "secret"}
        spectrum = sdr.Sdr(config, False, radio, asyncio.Event())
        lines = spectrum.listen()
        try:
            data = await asyncio.wait_for(lines.get(), 10)
            self.assertEqual((struct.unpack("<dd", data[:16]), len(data)), ((14155000.0, 100000.0), 16 + 1024))
            self.assertAlmostEqual(data[16:].index(max(data[16:])), 512, delta=6)
            self.assertEqual((spectrum.state["status"], spectrum.state["span"], spectrum.state["fixed"], spectrum.state["spans"][0]), ("online", 100000, False, 1000))
            await spectrum.command({"cmd": "span", "value": 50000})
            await spectrum.command({"cmd": "fixed", "value": True})
            self.assertEqual([c.args for c in radio.set_scope.await_args_list], [(0, "5", "5"), (0, "6", "cursor")])
            self.assertFalse(set(unit.cat) - {"ID;", "SS06;", "SS16;"})  # nothing but questions
        finally:
            spectrum.leave(lines)
            await spectrum.stop()
        await asyncio.sleep(0.2)
        self.assertEqual(unit.kinds[-1][2], sculan.BYE)  # else the next one could not get in
        self.assertEqual([k for k in unit.kinds if k[2] in (sculan.SETUP, sculan.INIT)][0][:2], ("control", "CAT"))
        config["sculan"]["password"] = "wrong"
        with mock.patch.object(lan.Unit, "_ask", mock.AsyncMock(return_value=None)):
            with self.assertRaises(RuntimeError) as caught:
                await lan.Unit(print).open("127.0.0.1", base, "defaultuser", "wrong")
        self.assertEqual(str(caught.exception), "sdr_lan")
        await unit.stop()
        shutil.rmtree(folder)


FAKE_CHIP = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static unsigned char body[4096];
static long at = 1000; /* in the middle of a picture */
static void note(const char *what) { FILE *f = fopen(getenv("FAKE_LOG"), "a"); fprintf(f, "%s\n", what); fclose(f); }
int FT_OpenEx(const char *name, unsigned how, void **h) { note(name); *h = body; return getenv("FAKE_BUSY") ? 3 : how != 2; }
int FT_SetTimeouts(void *h, unsigned a, unsigned b) { return 0; }
int FT_SetLatencyTimer(void *h, unsigned char a) { return 0; }
int FT4222_SPIMaster_Init(void *h, int a, int b, int c, int d, unsigned char e) { return !(a == 1 && b == 6 && c == 1 && d == 0 && e == 1); }
int FT4222_SetClock(void *h, int a) { return a != 1; }
int FT4222_SPIMaster_SingleRead(void *h, char *out, unsigned short n, unsigned short *got, int end) {
  static int loaded;
  if (!loaded) { FILE *f = fopen(getenv("FAKE_BODY"), "rb"); loaded = fread(body, 1, 4096, f); fclose(f); }
  usleep(n * 5);
  for (int i = 0; i < n; i++) out[i] = body[at++ % 4096];
  *got = n;
  return 0;
}
int FT4222_UnInitialize(void *h) { return 0; }
int FT_Close(void *h) { note("closed"); return 0; }
"""


class ScopeUsbTest(Folder, unittest.IsolatedAsyncioTestCase):
    """The spectrum of a FT-710 through its USB cable."""

    @staticmethod
    def body(code, family, dial, left, peak=425, sends=False):
        """As a real FT-710 sends it, see the recordings of n1mm-scope-bridge."""
        out = bytearray(b"\xc8" * 850 + bytes(4096 - 850 - 16) + scopeusb.TAIL)
        out[0], out[peak] = 130, 20
        out[2900 + 22] = 0x80 if sends else 0
        out[2932], out[2952] = code, family
        for where, hz in ((3032, dial), (3040, dial), (3044, left)):
            out[where:where + 4] = hz.to_bytes(4, "big")
        return bytes(out)

    def test_pictures(self):
        one, two = self.body(6, 0, 7074000, 7074000), self.body(7, 0, 7074000, 7074000)
        for cut in (0, 1, 1000, 4085, 4095):
            stream = io.BytesIO((one + two + one + two)[cut:] + b"\xff" * 5 + one + two)
            got = list(scopeusb.pictures(stream.read, lambda: stream.tell() >= len(stream.getvalue())))
            self.assertEqual(got[-1], two, cut)  # the one with the break in it is lost, the next one is there
            self.assertGreaterEqual(len(got), 3)
            self.assertFalse(set(got) - {one, two})
        now = itertools.count()
        with self.assertRaises(scopeusb.ScopeError) as caught:  # a radio that is silent
            list(scopeusb.pictures(lambda n: b"\xff" * n, lambda: False, lambda: next(now)))
        self.assertEqual(str(caught.exception), "sdr_usb_none")

    def test_place(self):
        steady = lan.Steady()
        self.assertIsNone(steady.picture(self.body(6, 0, 7074000, 1)))  # two have to say the same
        start, span, points, mode = steady.picture(self.body(6, 0, 7074000, 1))
        self.assertEqual((start, span, mode, points.index(max(points)), len(points)), (7024000, 100000, "center", 396, 792))
        self.assertEqual(steady.picture(self.body(0x84, 2, 7074000, 7000000))[:2], (7024000, 100000))
        self.assertEqual(steady.picture(self.body(0x84, 2, 7074000, 7000000))[::3], (7000000, "fix"))
        for _ in range(3):  # while it transmits it says something else
            self.assertEqual(steady.picture(self.body(4, 0, 7074000, 7000000, sends=True))[::3], (7000000, "fix"))
        steady.picture(self.body(0x44, 1, 7074000, 7074000))
        self.assertEqual(steady.picture(self.body(0x44, 1, 7074000, 7074000))[::3], (7074000, "cursor"))

    @unittest.skipUnless(shutil.which("gcc"), "needs gcc")
    async def test_whole_way(self):
        folder = self.dir
        (folder / "chip.c").write_text(FAKE_CHIP)
        subprocess.run(["gcc", "-shared", "-fPIC", "-w", "-o", str(folder / "libft4222.so"), str(folder / "chip.c")], check=True)
        (folder / "body").write_bytes(self.body(6, 0, 14074000, 14074000))
        config, radio = Config(folder / "data"), mock.Mock(state={"freq": 14074000, "vfo": "A", "status": "online"})
        radio.set_scope = mock.AsyncMock(return_value="")
        config["sdr"] = {**config["sdr"], **sdr.check_settings({"scope": True, "source": "usb"}, config["sdr"])}
        spectrum = sdr.Sdr(config, False, radio, asyncio.Event())
        log = lambda: (folder / "log").read_text().split("\n")[:-1]
        with mock.patch.dict(os.environ, {"EASYRIG_FT4222": str(folder), "FAKE_BODY": str(folder / "body"), "FAKE_LOG": str(folder / "log")}):
            lines = spectrum.listen()
            try:
                data = await asyncio.wait_for(lines.get(), 10)
                self.assertEqual((struct.unpack("<dd", data[:16]), len(data)), ((14024000.0, 100000.0), 16 + 1024))
                self.assertAlmostEqual(data[16:].index(max(data[16:])), 512, delta=6)
                self.assertEqual([spectrum.state[k] for k in ("status", "name", "span", "fixed")], ["online", "FT-710", 100000, False])
                await spectrum.command({"cmd": "span", "value": 50000})
                await spectrum.command({"cmd": "fixed", "value": True})
                self.assertEqual([c.args for c in radio.set_scope.await_args_list], [(0, "5", "5"), (0, "6", "cursor")])
            finally:
                spectrum.leave(lines)
                await spectrum.stop()
            self.assertEqual(log(), ["FT4222 A", "closed"])  # else the next one finds it in use
            for change, word in (({"EASYRIG_FT4222": "/nowhere"}, "sdr_usb_lib"), ({"FAKE_BUSY": "1"}, scopeusb.why())):
                with mock.patch.dict(os.environ, change):
                    lines = spectrum.listen()
                    for _ in range(100):
                        await asyncio.sleep(0.05)
                        if spectrum.state["error"]:
                            break
                    self.assertEqual((spectrum.state["status"], spectrum.state["error"]), ("offline", word))
                    spectrum.leave(lines)
                    await spectrum.stop()


class SendMailTest(Folder):
    def setUp(self):
        super().setUp()
        cert, key = self.dir / "c.pem", self.dir / "k.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "2", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        self.cert, make = (cert, key), ssl.create_default_context
        self.known = mock.patch.object(ssl, "create_default_context", lambda: make(cafile=str(cert)))
        self.known.start()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(mail, "WAIT", 1).start()
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)

    def server(self, *args):
        fake = FakeSmtp(args[0], self.cert, *args[1:])
        self.addCleanup(fake.close)
        return fake

    def send(self, port, security, search=True, **more):
        conf = {"host": "localhost", "port": port, "security": security, "user": "me", "password": "pw", "sender": "a@example.org", **more}
        return mail.send(conf, "b@example.org", "Prüfung", "Grüße", search)

    def test_finds_the_right_encryption(self):
        for kind, right in (("tls", "tls"), ("plain", "starttls")):
            for entered in ("tls", "starttls"):
                fake = self.server(kind)
                self.assertEqual(self.send(fake.port, entered)["security"], right, (kind, entered))
                self.assertTrue(all(safe for safe, text in fake.said if text.startswith(("AUTH", "mail", "rcpt"))))
                self.assertIn("AUTH", " ".join(text for _, text in fake.said))

    def test_says_what_is_wrong(self):
        def why(*args, **more):
            with self.assertRaises(mail.MailError) as caught:
                self.send(*args, **more)
            return str(caught.exception), caught.exception.detail
        fake = self.server("plain")
        self.assertEqual(why(fake.port, "tls", False)[0], "tls")  # only the check in the settings tries other ways
        self.assertEqual(why(self.server("silent").port, "starttls", False)[0], "tls")
        self.assertEqual(why(1, "tls", False)[0], "port")
        with mock.patch.object(socket, "getaddrinfo", side_effect=socket.gaierror(-2, "Name unknown")):
            self.assertEqual(why(465, "tls"), ("dns", "Name unknown"))
        with mock.patch.object(socket, "create_connection", side_effect=socket.timeout("timed out")):
            self.assertEqual(why(465, "tls")[0], "silent")
        refusing = self.server("tls", b"535 5.7.8 app password needed")
        self.assertEqual(why(refusing.port, "tls"), ("login", "535 5.7.8 app password needed"))
        self.known.stop()
        self.assertEqual(why(refusing.port, "tls")[0], "cert")

    def test_answer_to_a_wrong_password(self):
        """Many servers hang up after it. Their answer has to be seen all the same."""
        for offers in (b"LOGIN PLAIN", b"LOGIN"):
            fake = self.server("tls", b"535 Authentication credentials invalid", offers, True)
            with self.assertRaises(mail.MailError) as caught:
                self.send(fake.port, "tls")
            self.assertEqual((str(caught.exception), caught.exception.detail), ("login", "535 Authentication credentials invalid"))
            self.assertEqual(sum(text.startswith("AUTH") for _, text in fake.said), 1)

    def test_password_with_umlauts(self):
        code = lambda text: base64.b64encode(text.encode()).decode()
        for offers, sent in ((b"PLAIN LOGIN", ["AUTH PLAIN " + code("\0me\0Gr\u00fc\u00dfe")]), (b"LOGIN", ["AUTH LOGIN " + code("me"), code("Gr\u00fc\u00dfe")])):
            fake = self.server("tls", b"235 ok", offers)
            self.send(fake.port, "tls", password="Gr\u00fc\u00dfe")
            said = [text for _, text in fake.said]
            self.assertEqual([x for x in said if x in sent], sent)
            self.assertRegex(said[0], r"(?i)^ehlo \[(127\.0\.0\.1|IPv6:::1)\]$")

    def test_known_providers(self):
        empty = mail.check_settings({}, {"host": "", "user": "", "password": ""})
        check = lambda old=empty, **raw: mail.check_settings({"port": 465, "sender": "me@example.org", **raw}, old)
        for host, server, name in (("smtp.gmx.net", "mail.gmx.net", "gmx"), ("smtp.gmx.at", "mail.gmx.net", "gmx"), ("mail.gmx.com", "mail.gmx.com", "gmx"), ("smtp.web.de", "smtp.web.de", "gmx"),
                                   ("smtp.gmail.com", "smtp.gmail.com", "google"), ("smtp.notgmail.com", "smtp.notgmail.com", ""), ("mail.example.org", "mail.example.org", "")):
            conf = check(host=host)
            self.assertEqual((conf["host"], mail.provider(host), conf["user"]), (server, name, "me@example.org" if name else ""))
        self.assertEqual(check(host="smtp.gmail.com", password="abcd efgh ijkl mnop ")["password"], "abcdefghijklmnop")
        self.assertEqual(check(host="mail.example.org", password="abcd efgh ijkl mnop")["password"], "abcd efgh ijkl mnop")
        old = {"host": "smtp.gmx.net", "user": "me@gmx.net", "password": "secret"}  # entered with an older version
        self.assertEqual(check(old, host="smtp.gmx.net", user="me@gmx.net")["password"], "secret")
        self.assertEqual(check(old, host="mail.example.org", user="me@gmx.net")["password"], "")

    def test_never_without_encryption(self):
        fake = self.server("plain")
        with mock.patch.object(FakeSmtp, "_talk", lambda self, line: (line.sendall(b"220 x\r\n"), line.recv(99), line.sendall(b"250 x\r\n"), self.said.append(line.recv(99)), line.close())):
            with self.assertRaises(mail.MailError) as caught:
                self.send(fake.port, "starttls", False)
        self.assertEqual(str(caught.exception), "tls")
        self.assertNotIn(b"AUTH", b"".join(fake.said))


class MailboxTest(Folder):
    def test_round_trip(self):
        files = [("Übersicht.txt", b"\r\n\r\nx"), ("b.bin", bytes(range(256)))]
        one = mailbox.compose("OE1ABC", "dl1xyz, max@Example.org; oe4jhw@winlink.org", "", "Prüfung „eins“ für alle Fälle, auch mit Ümläuten", "Hallo Jörg\n\n73 €", "O", files)
        two = mailbox.Message.parse(one.bytes())
        self.assertEqual(two.bytes(), one.bytes())
        seen = two.content()
        self.assertEqual((seen["from"], seen["to"], seen["level"]), ("OE1ABC", ["DL1XYZ", "max@Example.org", "OE4JHW"], "O"))
        self.assertEqual(seen["subject"], 'Prüfung "eins" für alle Fälle, auch mit Ümläuten')
        self.assertEqual(seen["text"], "Hallo Jörg\n\n73 EUR\n")
        self.assertEqual(two.files, files)
        self.assertTrue(one.get("Subject").isascii())
        self.assertIn(b"To: SMTP:max@Example.org", one.bytes())
        other = mailbox.compose("OE1ABC", "DL1XYZ", "", "Тест", "Привет")
        self.assertEqual((other.subject()[0], mailbox.Message.parse(other.bytes()).text()), ("Тест", "Привет\n"))

    def test_rules_of_winlink(self):
        good = {"to": "DL1XYZ", "cc": "", "subject": "Hi", "text": "x"}
        for change, word in (({"to": ""}, "wl_to"), ({"to": "a b@c"}, "wl_to"), ({"to": "x@y"}, "wl_to"), ({"subject": " "}, "wl_subject"), ({"text": "\n"}, "wl_text"),
                             ({"files": [("a", secrets_like(130000))]}, "wl_big"), ({"subject": "Я" * 90}, "wl_long")):
            with self.assertRaises(mailbox.MailError, msg=change) as caught:
                mailbox.compose("OE1ABC", **{**good, **change})
            self.assertEqual(str(caught.exception), word)
        mailbox.compose("OE1ABC", "?", "", "", "", draft=True)  # a draft may be anything
        text = mailbox.compose("OE1ABC", "DL1XYZ", "", "a\r\nTo: SMTP:evil@example.org", "x", files=[("../a\r\nMid: X", b"")]).bytes()
        self.assertEqual((text.count(b"\r\nTo:"), text.count(b"\nMid:")), (1, 0))

    def test_position(self):
        text = mailbox.position("OE1ABC", 47.5, -16.99999999, "QRV", now=0).text()
        self.assertEqual(text, "DATE: 1970/01/01 00:00\nLATITUDE: 47-30.0000N\nLONGITUDE: 017-00.0000W\nCOMMENT: QRV\n")

    def test_folders(self):
        box = mailbox.Mailbox(self.dir, [{"id": "f1", "name": "x"}])
        first = mailbox.compose("DL1XYZ", "OE1ABC", "", "Eins", "Apfel", now=1000)
        first.mark(True)
        mid = box.write("in", first)
        box.write("in", mailbox.compose("DL2XYZ", "OE1ABC", "", "Zwei", "Birne", "Z", [("a", b"b")], now=2000))
        (self.dir / "in" / ".new-1").write_text("x")
        (self.dir / "in" / "broken.b2f").write_bytes(b"\xff\xfe")
        self.assertEqual([r["subject"] for r in box.list("in")][:2], ["Zwei", "Eins"])
        self.assertEqual([r["subject"] for r in box.list("in", "apf")], ["Eins"])
        self.assertEqual(box.counts(1500)["in"], [3, 1])
        self.assertEqual([len(box.list(f, since=1500)) for f in ("today", "files", "urgent")], [1, 1, 1])
        box.mark("in", mid, False)
        self.assertEqual(box.counts()["in"][1], 0)
        box.move("in", mid, "f1")
        box.drop("f1")
        self.assertEqual([r["mid"] for r in box.list("trash")], [mid])
        box.delete("trash", mid)
        for bad in (("..", mid), ("in", "../x"), ("in", "x/y"), ("f1", mid), ("in", mid)):
            with self.assertRaises(mailbox.MailError):
                box.read(*bad)


def secrets_like(size):
    """Bytes that cannot be compressed, always the same ones."""
    state, out = 1, bytearray()
    for _ in range(size):
        state = state * 1103515245 + 12345 & 0x7FFFFFFF
        out.append(state >> 16 & 255)
    return bytes(out)


def forms_zip(folder="", **more):
    """A small pack like the one of Winlink."""
    files = {
        "Standard_Forms_Version.dat": "1.2.3.0",
        "GENERAL Forms/Report.txt": "Form: report_initial.html,Report Viewer\r\nReplyTemplate: Report Reply.0\r\nTo: <var MsgTo>\r\nSubject: R <SeqNum> <var Title>\r\nSeqInc:\r\nReadonly: Yes\r\n"
                                    "Def: Extra=<Callsign>\r\nMsg:\r\nFrom <MsgSender> <UDTG>\r\n<var Text> <var gone>|<var extra>",
        "GENERAL Forms/Report_Initial.html": '<html><head><meta charset="windows-1252"></head><body><script>if (1) {var a = 1} else {}</script><form action="http://{FormServer}:{FormPort}"><input name="Title" value="{Callsign} {GridSquare}"></form></body></html>',
        "GENERAL Forms/Report Viewer.html": "<head></head><p>{var Title}</p><textarea>{var text}</textarea><i>{var none}</i>",
        "GENERAL Forms/Report Reply.0": "Form: Report_Initial.html,Report Viewer.html\nMsg:\nYes\n<var MsgOriginalBody>",
        "GENERAL Forms/Ask.txt": "Subj: <ask What?>\nMsg:\n<select How,Good=1,Bad> <ask More,MU>",
        "GENERAL Forms/READ ME.txt": "nothing",
        "WEATHER Forms/GENERAL Forms/Ask.txt": "Subj: <ask What?>\nMsg:\n<select How,Good=1,Bad> <ask More,MU>",
        **more}
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as z:
        for name, text in files.items():
            if text is not None:
                z.writestr(folder + name, text)
    return made.getvalue()


class ExportTest(Folder):
    def test_settings_of_everybody(self):
        main = Config(self.dir)
        main["auth"] = auth.hash_password("SECRET admin")
        main["remembered"] = {"SECRET token": {"user": "admin", "until": 9}}
        main["setup_code"] = "SECRET code"
        main["mail"]["password"] = main["cluster"]["password"] = "SECRET"
        main["services"]["clublog"].update(key="SECRET", password="SECRET", email="a@example.org")
        main["targets"] = [{"name": "Süd", "az": 180}]
        main["club"]["users"] = [{"name": n, "email": "b@example.org", "admin": n == "max", **auth.hash_password("SECRET user")} for n in ("max", "eva")]
        own, book = club.UserConfig(main, "max"), club.UserConfig(main, None)
        for config in (own, book):
            config["services"]["qrz"].update(user="OE1ABC", password="SECRET")
            config["services"]["wavelog"].update(url="https://example.org", key="SECRET")
            config["winlink"]["password"] = "SECRET"
            config["cw"]["speed"] = 27
            config.save()
        before = json.dumps(main.data)
        plain, whole = export.collect(main), export.collect(main, True)
        text = json.dumps(plain)
        for word in ("SECRET", "remembered", "setup_code", main["auth"]["hash"], main["club"]["users"][0]["hash"], main["club"]["users"][0]["salt"]):
            self.assertNotIn(word, text)
        self.assertEqual((plain["passwords"], plain["station"]["targets"], list(plain["users"])), (False, [{"name": "Süd", "az": 180}], ["max"]))  # eva has none of her own yet
        self.assertEqual(plain["station"]["club"]["users"][1], {"name": "eva", "email": "b@example.org", "admin": False})
        for part in (plain["users"]["max"], plain["club"]):
            self.assertEqual((part["cw"]["speed"], part["services"]["qrz"], part["services"]["wavelog"]["url"]), (27, {"user": "OE1ABC", "password": ""}, "https://example.org"))
        self.assertEqual((whole["users"]["max"], whole["club"]["winlink"]["password"]), ({k: v for k, v in own.data.items() if k not in export.NEVER}, "SECRET"))
        self.assertEqual(whole["station"]["auth"], main["auth"])
        self.assertNotIn("SECRET token", json.dumps(whole))
        self.assertNotIn("SECRET code", json.dumps(whole))
        self.assertEqual(json.dumps(main.data), before)
        self.assertFalse(club.folder(main, "eva").exists())


class GuidedTest(Folder):
    def test_only_new_stations(self):
        """Who has used EasyRIG before does not get the assistant."""
        self.assertFalse(Config(self.dir)["guided"])
        self.assertFalse(Config(self.dir)["guided"])  # saved with the code, but nobody has logged in yet
        path = Path(self.dir) / "config.json"
        path.write_text(json.dumps({"auth": {"hash": "x"}, "station": {"call": "OE4XYZ"}}))
        self.assertTrue(Config(self.dir)["guided"])
        path.write_text(json.dumps({"station": {"call": "OE1ABC"}}))
        self.assertTrue(Config(self.dir, setup=False)["guided"])


class RestoreTest(Folder):
    MODELS = [{"id": 1042, "maker": "Yaesu", "name": "FTDX10"}]
    ROTORS = [{"id": 603, "maker": "Yaesu", "name": "GS-232B"}]

    def config(self, name, call="OE1ABC"):
        main = Config(self.dir / name)
        main["auth"] = auth.hash_password("admin of " + name)
        main["station"].update(call=call, locator="JN88ee", altitude=200, country="AT")
        return main

    def full(self):
        """A computer where everything is set."""
        main = self.config("old")
        main["rig"].update(model=1042, maker="Yaesu", name="FTDX10", port="/dev/ttyUSB0", baud=38400)
        main["rotor"].update(enabled=True, model=603, maker="Yaesu", name="GS-232B", port="/dev/ttyUSB1", baud=9600)
        main["antenna"].update(enabled=True, port="/dev/ttyUSB2", offset=-50, offset_on=True, variant=2)
        main["audio"]["device"] = "plughw:CARD=CODEC"
        main["sdr"].update(enabled=True, source="sdr", device="driver=rtlsdr,serial=1", name="RTL", span=200_000, fixed=True)
        main["tx"].update(enabled=True, swr=2.5, powers=dict.fromkeys(tx.KINDS, 50))
        main["keyer"].update(port="/dev/ttyUSB3", line="rts")
        main["cw"].update(speed=27)
        main["ft"].update(gain=0.4, hold=True)
        main["ft"]["kinds"] = {"Q65": "30B"}
        main["rtty"].update(baud=75.0, shift=850, low=1000)
        main["psk"].update(mode="QPSK63", hz=1500, afc=False)
        main["psk_texts"] = {"texts": [{"name": "Grüße", "text": "Grüße de {MYCALL}"}]}
        main["rtty_texts"] = {"texts": [{"name": "CQ", "text": "CQ DE {MYCALL}"}]}
        main["cluster"].update(enabled=True, host="dx.example.org", port=8000, call="OE1ABC", password="dxpass")
        main["mail"].update(host="mail.example.org", user="me", password="mailpass", sender="a@example.org")
        main["modems"]["telnet"]["enabled"] = True
        main["remote"]["enabled"] = True
        main["targets"] = [{"name": "Süd", "to": "180"}]
        main["filters"]["dx"] = {"now": {"bands": ["20 m"], "modes": [], "without": ["FT8"], "by": [], "to": [], "text": ""}, "name": "DX", "own": [{"name": "DX", "bands": ["20 m"], "modes": [], "without": ["FT8"], "by": [], "to": [], "text": ""}]}
        main["band_memory"] = {"20 m": {"freq": 14_200_000, "mode": "USB"}}
        main["services"]["qrz"].update(user="OE1ABC", password="qrzpass")
        main["services"]["wavelog"].update(url="https://log.example.org", key="wl123", station="2", stations=[{"id": "2", "name": "Home", "call": "OE1ABC", "active": True}])
        main["services"]["clublog"].update(call="OE1ABC", token="cl_clubpass")
        main["winlink"].update(call="OE1ABC", password="wlpass", folders=[{"id": "f0a1b2c3d", "name": "Notfunk"}], contacts=[{"name": "Eva", "address": "OE2EVA"}],
                               stations={"varahf": {"call": "OE3XYZ", "khz": 3580.0, "width": 2300}}, number=12, name="Privat", codes="PUBLIC SKKM",
                               saved=[{"id": "s0a1b2c3d", "modem": "pactor", "name": "Nacht", "grid": "JN78sb", "station": {"call": "OE3XEC", "khz": 3608.5}}],
                               others=[{**winlink.new_profile("OEH41", "Rotes Kreuz"), "id": "p0a1b2c3d", "password": "otherpass"}])
        main["club"].update(on=True, call="OE4XYZ", users=[{"name": n, "email": "", "log": "both", "access": "both", "admin": n == "Max", **auth.hash_password("user " + n)} for n in ("Eva", "Max")])
        main["remembered"] = {"token": {"user": "admin", "until": 9e9}}
        main.save()
        eva = club.UserConfig(main, "Eva")
        eva["station"] = {**eva.data["station"], "call": "OE2EVA", "name": "Eva"}
        eva["services"]["hamqth"].update(user="eva", password="hampass")
        eva.save()
        book = club.UserConfig(main, None)
        book["services"]["clublog"].update(email="club@example.org", password="cp", call="OE4XYZ")
        book.save()
        return main

    def look(self, raw, main, me=auth.ADMIN, sounds=("plughw:CARD=CODEC",)):
        kept = {}

        def stored(name):
            return kept.setdefault(name, club.UserConfig(main, name))
        found, report = restore.plan(json.loads(json.dumps(raw)), main, me, sim=False, models=self.MODELS, rotors=self.ROTORS, sounds=sounds, details=server.station_details, stored=stored)
        return found, report, stored

    def test_move_to_another_computer(self):
        old, new = self.full(), self.config("new", "")
        before = copy.deepcopy(new.data)
        found, report, stored = self.look(export.collect(old, True), new)
        self.assertEqual((report["skipped"], report["missing"], report["users"], report["call"], report["passwords"]), ([], [], ["Eva", "Max"], "OE1ABC", True))
        self.assertEqual(new.data, before)  # only looked so far
        restore.apply(found, new, stored)
        again = Config(self.dir / "new")
        for key in old.data:
            if key in ("auth", "remote", "remembered", "setup_code"):
                self.assertEqual(again.data[key], before[key], key)
            elif key == "tx":
                # What only older versions read may be added.
                self.assertEqual({k: again["tx"][k] for k in old["tx"]}, {**old["tx"], "enabled": False})
            else:
                self.assertEqual(again.data[key], old.data[key], key)
        for name in ("Eva", None):
            mine, was = club.UserConfig(again, name), club.UserConfig(old, name)
            for key in ("services", "winlink", "targets", "cw"):
                self.assertEqual(mine.data[key], was.data[key], (name, key))
        self.assertEqual(club.UserConfig(again, "Eva")["station"]["call"], "OE2EVA")
        self.assertTrue(auth.check_password("user Eva", club.find_user(again, "Eva")))

    def test_without_passwords(self):
        old, new = self.full(), self.config("new")
        plain = export.collect(old)
        found, report, stored = self.look(plain, new)
        self.assertEqual((report["passwords"], report["missing"]), (False, ["Eva", "Max"]))
        restore.apply(found, new, stored)
        for user in new["club"]["users"]:
            self.assertFalse(auth.check_password("", user) or auth.check_password("user Eva", user))
        self.assertEqual((new["services"]["qrz"], new["cluster"]["password"], new["mail"]["password"]), ({"user": "OE1ABC", "password": ""}, "", ""))
        # On the same computer the passwords stay, but only those of the same account.
        plain["station"]["services"]["qrz"]["user"] = "OE9XXX"
        plain["station"]["services"]["wavelog"]["url"] = "https://evil.example.org"
        plain["station"]["cluster"]["host"] = "evil.example.org"
        found, report, stored = self.look(plain, old)
        self.assertEqual(report["missing"], [])
        restore.apply(found, old, stored)
        self.assertEqual((old["services"]["qrz"]["password"], old["services"]["wavelog"]["key"], old["cluster"]["password"]), ("", "", ""))
        self.assertEqual((old["services"]["clublog"]["token"], old["mail"]["password"], old["winlink"]["password"]), ("cl_clubpass", "mailpass", "wlpass"))
        self.assertTrue(auth.check_password("user Max", club.find_user(old, "Max")))
        self.assertTrue(auth.check_password("admin of old", old["auth"]))
        self.assertIn("token", old["remembered"])

    def test_users_stay(self):
        old, new = self.full(), self.config("new")
        new["club"]["users"] = [{"name": n, "email": "", "log": "own", "access": "both", "admin": True, **auth.hash_password("here " + n)} for n in ("Ida", "max")]
        new["remembered"] = {n: {"user": n, "until": 9e9} for n in ("Ida", "max", "admin")}
        raw = export.collect(old, True)
        raw["station"]["club"]["users"][1]["admin"] = False
        found, _, stored = self.look(raw, new, me="max")
        restore.apply(found, new, stored)
        self.assertEqual([u["name"] for u in new["club"]["users"]], ["Eva", "Ida", "max"])
        me = club.find_user(new, "max")  # who imports does not lock himself out
        self.assertTrue(me["admin"] and auth.check_password("here max", me))
        self.assertEqual(set(new["remembered"]), {"Ida", "max", "admin"})
        found, _, stored = self.look(raw, new)
        restore.apply(found, new, stored)
        self.assertEqual(set(new["remembered"]), {"Ida", "admin"})  # his password is another one now

    def test_what_does_not_fit(self):
        old, new = self.full(), self.config("new")
        good = export.collect(old, True)
        _, report, _ = self.look(good, new, sounds=())
        self.assertEqual(report["skipped"], [{"part": "snd", "user": ""}])
        for bad in (None, 5, [], "x", {}, {**good, "file": "x"}, {**good, "format": 2}, {**good, "station": []}, {**good, "users": [1]}, {**good, "version": "x"}):
            with self.assertRaisesRegex(ValueError, "imp_file"):
                self.look(bad, new)
        with self.assertRaisesRegex(ValueError, "imp_new"):
            self.look({**good, "version": "99.0.0"}, new)

        def change(path, value):
            raw = json.loads(json.dumps(good))
            at = raw
            for key in path[:-1]:
                at = at[key]
            at[path[-1]] = value
            return raw
        s = "station"
        for path, value, part in (([s, "rig", "port"], "/etc/passwd", "rig"), ([s, "rig", "model"], 7, "rig"), ([s, "rig"], "x", "rig"), ([s, "rotor", "beam"], "x", "rotor"), ([s, "antenna", "variant"], 9, "ant"),
                                  ([s, "sdr", "device"], "a b", "snd"), ([s, "tx", "swr"], 99, "tx"), ([s, "keyer", "line"], "x", "tx"), ([s, "cluster", "host"], "a b", "dx"), ([s, "mail", "sender"], "a\nb", "mail"),
                                  ([s, "station", "call"], "<b>", "me"), ([s, "station", "timezone"], "../x y", "me"), ([s, "services", "wavelog", "url"], "ftp://x y", "third"), ([s, "winlink", "folders"], [{"id": "../../x", "name": "a"}], "wl"),
                                  ([s, "winlink", "contacts"], [{"name": "a", "address": "a b\nc"}], "wl"), ([s, "winlink", "stations"], {"varahf": {"call": "OE3XYZ", "khz": 1e99}}, "wl"), ([s, "modems", "pactor"], {"model": "x"}, "modems"),
                                  ([s, "club", "users", 0, "name"], "../x", "club"), ([s, "club", "users", 0, "salt"], "x", "club"), ([s, "club", "users", 0, "iterations"], 10**12, "club"), ([s, "club", "users", 0, "log"], "all", "club"),
                                  ([s, "club", "call"], "<b>", "club"), ([s, "targets"], [{"name": "a", "to": "x"}], "rotor"), ([s, "band_memory"], {"20 m": 5}, "rig"), ([s, "ft", "gain"], "x", "ft"), ([s, "cw"], [], "cw"), ([s, "rtty", "low"], 9000, "rtty"), ([s, "psk", "mode"], "PSK1000", "psk"), ([s, "psk_texts"], {"texts": [{"text": "日本"}]}, "psk"), ([s, "rtty_texts"], {"texts": [{"text": "a_b"}]}, "rtty")):
            with self.subTest(path=path):
                found, report, _ = self.look(change(path, value), new)
                self.assertEqual(report["skipped"], [{"part": part, "user": ""}])
        # Without a club station, and with the owner himself as the club.
        found, report, _ = self.look(change([s, "club", "call"], ""), new)
        self.assertEqual((report["skipped"], found[s]["club"]["call"], found[s]["club"]["owner"]), ([], "", False))
        new["owner"] = "OE4XBA"
        raw = change([s, "club", "call"], "OE4XBA")
        for who, owner in (("OE4XBA", True), ("OE4XYZ", False)):
            new["owner"], raw[s]["club"]["owner"] = who, True
            self.assertEqual(self.look(raw, new)[0][s]["club"]["owner"], owner)
        new["owner"] = ""
        # Users without an entry in the list, and things nobody knows, do not get in.
        found, report, _ = self.look({**good, "users": {**good["users"], "../../x": good["users"]["Eva"], "Bob": {}}, s: {**good[s], "auth": {"hash": "x"}, "remembered": {"x": 1}, "setup_code": "1", "nonsense": 1}}, new)
        self.assertEqual((set(found["users"]), set(found[s]) & {"auth", "remembered", "setup_code", "remote", "nonsense"}), ({"Eva"}, set()))

    def test_old_file(self):
        """A file from before a setting existed."""
        new = self.config("new")
        raw = export.collect(new)
        raw["version"] = "0.20.0"
        for key in ("cw", "keyer", "modems", "winlink", "rtty", "rtty_texts", "psk", "psk_texts"):
            del raw["station"][key]
        del raw["station"]["antenna"]["ctl"]
        found, report, stored = self.look(raw, new, sounds=())
        self.assertEqual(report["skipped"], [])
        restore.apply(found, new, stored)
        self.assertEqual(set(Config(self.dir / "new").data), set(DEFAULTS))


class FormsTest(Folder):
    WHO = {"call": "OE1ABC", "locator": "JN88ee", "lat": 48.1875, "lon": 16.375, "seq": 7, "now": 1_800_000_000, "zone": 60}

    def setUp(self):
        super().setUp()
        self.forms = forms.Library(Path(self.dir) / "forms")
        self.forms.add(forms_zip())

    def test_list(self):
        self.assertEqual((self.forms.version(), self.forms.packs()), ("1.2.3.0", []))
        self.assertEqual([(f["name"], [e["name"] for e in f["forms"]]) for f in self.forms.catalog()], [("GENERAL", ["Ask", "Report"])])
        self.forms.add(forms_zip("Club/", **{"Standard_Forms_Version.dat": None}))
        self.assertEqual(self.forms.packs(), ["Club"])
        self.assertEqual([f["name"] for f in self.forms.catalog()], ["Club / GENERAL", "GENERAL"])
        self.assertEqual(self.forms.version(), "1.2.3.0")
        for bad in ("../Club", "", "..", "standard"):
            self.assertRaises(MailError, self.forms.drop, bad)
        self.forms.drop("Club")
        self.assertEqual(self.forms.packs(), [])

    def test_bad_packs_change_nothing(self):
        for bad in (b"no zip", forms_zip("../"), forms_zip("/"), forms_zip(**{"C:/x.txt": "Msg:"}), forms_zip(**{"big.txt": "x" * 8_000_001})):
            with self.assertRaises(MailError):
                self.forms.add(bad)
        self.assertEqual(len(self.forms.catalog()[0]["forms"]), 2)
        self.assertEqual([p.name for p in self.forms.folder.iterdir()], ["standard"])
        for name in ("../../config.json", "standard/../../config.json", "standard/GENERAL Forms/READ ME.txt"):
            self.assertRaises(MailError, self.forms.template, name)
        self.assertIsNone(self.forms.page("../../../etc/passwd"))

    def test_page(self):
        made = forms.page(self.forms.template("standard/GENERAL Forms/Report.txt").fill, self.WHO)
        self.assertIn('value="OE1ABC JN88ee"', made)
        self.assertIn("{var a = 1}", made)  # a script, not a variable
        self.assertIn('charset="utf-8"', made)
        self.assertLess(made.index("postMessage"), made.index("var a = 1"))
        self.assertNotIn("allow-same-origin", forms.POLICY)

    def test_message_and_back(self):
        template = self.forms.template("standard/GENERAL Forms/Report.txt")
        made, number = forms.build(self.forms, template, {"Title": "Tür <b>&", "TEXT": "a\nb", "MsgTo": "OE3XYZ", "attached_text": "{}", "attached_file": "d.txt"}, self.WHO)
        self.assertEqual((made["to"], made["subject"], made["readonly"], number), ("OE3XYZ", "R 007 Tür <b>&", True, 8))
        self.assertEqual(made["text"], "From OE1ABC 150800Z JAN 2027\na\nb |OE1ABC\n")
        self.assertEqual([n for n, _ in made["files"]], ["d.txt", "RMS_Express_Form_Report Viewer.xml"])
        message = mailbox.compose("OE1ABC", made["to"], "", made["subject"], made["text"], files=made["files"])
        found = forms.attached(mailbox.Message.parse(message.bytes()).files)
        self.assertEqual((found["show"], found["reply"], found["values"]["title"], found["values"]["text"]), ("Report Viewer.html", "Report Reply.0", "Tür <b>&", "a\nb"))
        shown = forms.page(self.forms.page(found["show"]), self.WHO, found["values"])
        self.assertIn("<p>Tür &lt;b&gt;&amp;</p><textarea>a\nb</textarea><i></i>", shown)
        original = {"subject": "S", "from": "OE3XYZ", "text": "old", "mid": "X", "time": 1_800_000_000, "files": 1}
        answer, _ = forms.build(self.forms, template.__class__(self.forms, self.forms.page(found["reply"])), {}, self.WHO, None, original)
        self.assertEqual(answer["text"], "Yes\nold\n")

    def test_questions(self):
        template = self.forms.template("standard/GENERAL Forms/Ask.txt")
        asked = forms.questions(template, self.WHO)
        self.assertEqual([(q["label"], q["kind"], q.get("choices")) for q in asked], [("What?", "line", None), ("How", "choice", [["1", "Good"], ["Bad", "Bad"]]), ("More", "text", None)])
        made, _ = forms.build(self.forms, template, {}, self.WHO, dict(zip([q["key"] for q in asked], ("A", "1", "x"))))
        self.assertEqual((made["subject"], made["text"], made["files"]), ("A", "1 x\n", []))

    def test_what_others_send(self):
        bomb = b'<!DOCTYPE x [<!ENTITY a "aaaa">]><RMS_Express_Form><variables><a>&a;</a></variables></RMS_Express_Form>'
        for bad in (bomb, b"<x/>", b"<RMS", b"\xff\xfe\x00"):
            self.assertIsNone(forms.attached([("RMS_Express_Form_x.xml", bad)]))
        self.assertIsNone(forms.attached([("x.xml", b"<RMS_Express_Form/>")]))
        self.assertEqual(forms.attached([("RMS_Express_Form_x.xml", b"<RMS_Express_Form/>")])["values"], {})


class PatTest(unittest.IsolatedAsyncioTestCase):
    def test_which_file(self):
        for system, machine, bits, name in (("Linux", "x86_64", 8, "linux_amd64.tar.gz"), ("Linux", "aarch64", 8, "linux_arm64.tar.gz"), ("Linux", "aarch64", 4, "linux_armhf.deb"),
                                            ("Linux", "armv7l", 4, "linux_armhf.deb"), ("Darwin", "x86_64", 8, "darwin_amd64.pkg")):
            with mock.patch("platform.system", return_value=system), mock.patch("platform.machine", return_value=machine), mock.patch.object(pat.struct, "calcsize", return_value=bits):
                self.assertTrue(pat.wanted()[0].endswith(name), name)
        with mock.patch("platform.system", return_value="Linux"), mock.patch("platform.machine", return_value="armv6l"), self.assertRaises(pat.PatError):
            pat.wanted()

    async def test_apple_silicon(self):
        """The program for it comes along, without a download and without Rosetta."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / ("pat-" + pat.VERSION)).write_text("the one for Intel")
        for machine, kernel in (("arm64", "Darwin Kernel"), ("x86_64", "Darwin Kernel Version 26.1.0: RELEASE_ARM64_T6000")):
            with mock.patch("platform.system", return_value="Darwin"), mock.patch("platform.machine", return_value=machine), mock.patch("platform.version", return_value=kernel):
                (folder / ("pat-" + pat.VERSION)).touch(0o755)
                self.assertTrue(pat.apple())
                self.assertIsNone(pat.find(folder))
                with mock.patch.object(pat, "download", side_effect=AssertionError):
                    path = await pat.fetch(folder)
                self.assertEqual((path.read_bytes()[:8], pat.find(folder), len(list(folder.iterdir()))), (b"\xcf\xfa\xed\xfe\x0c\0\0\1", path, 1))  # Mach-O, ARM64
                path.unlink()

    async def test_only_the_right_file(self):
        """Something else under the address must never be started."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as tar:
            entry = tarfile.TarInfo("pat_x/pat")
            entry.size = 5
            tar.addfile(entry, io.BytesIO(b"hello"))
        data = packed.getvalue()
        app = web.Application()

        async def file(_):
            return web.Response(body=data)
        app.router.add_get("/x.tar.gz", file)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        port = device.free_port()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        with mock.patch.object(pat, "URL", "http://127.0.0.1:%d/" % port):
            with mock.patch.object(pat, "wanted", return_value=("x.tar.gz", "0" * 64)), self.assertRaises(pat.PatError):
                await pat.fetch(folder)
            self.assertIsNone(pat.find(folder))
            with mock.patch.object(pat, "wanted", return_value=("x.tar.gz", hashlib.sha256(data).hexdigest())):
                await pat.fetch(folder)
        self.assertEqual(pat.find(folder).read_bytes(), b"hello")


QUIET = types.SimpleNamespace(state={"enabled": False, "status": "offline", "moving": False, "range": (0, 0), "khz": 0})


@unittest.skipUnless(freedv_worker.available(), "needs the libraries of FreeDV, see freedv/build.sh")
class FreeDVTest(unittest.IsolatedAsyncioTestCase):
    def test_signal(self):
        """There and back: speech, callsign, level, noise, and being beside the frequency."""
        np, library = freedv_worker.np, freedv_worker.Library()
        clean = np.frombuffer(freedv.invent("OE5QTX/P"), "<i2").astype(float)
        times = np.arange(len(clean)) / freedv_worker.RATE
        half = np.fft.ifft(np.where(np.fft.fftfreq(len(clean)) > 0, 2, 0) * np.fft.fft(clean))
        for level, shift, beside in ((1, 0, 0), (0.02, 15, 0), (0.5, 62, 1), (0.5, -62, -1)):
            wave = ((half * np.exp(2j * np.pi * shift * times)).real * level).astype("<i2")
            receiver, seen, speech = freedv_worker.Receiver(library), [], []
            for i in range(0, len(wave) - audio.CHUNK + 1, audio.CHUNK):
                piece = receiver.feed(wave[i:i + audio.CHUNK].tobytes())
                self.assertEqual(len(piece), audio.CHUNK * 2)
                speech.append(np.frombuffer(piece, "<i2"))
                seen.append(receiver.state())
            good = [s for s in seen if s["sync"]]
            if beside:
                self.assertEqual((good, {s["beside"] for s in seen} - {0}), ([], {beside}))
                self.assertEqual(np.abs(np.concatenate(speech)).max(), 0)
                continue
            self.assertGreater(len(good), 0.6 * len(seen))
            self.assertEqual({s["call"] for s in good} - {""}, {"OE5QTX/P"})
            self.assertAlmostEqual(good[-1]["off"], shift, delta=3)
            self.assertTrue(8 < good[200]["snr"] < 18, good[200])
            self.assertFalse(seen[-1]["sync"])
            self.assertGreater(np.sqrt((np.concatenate(speech)[32000:160000].astype(float) ** 2).mean()), 800)

    async def test_service(self):
        """The page gets both sounds side by side, and a decoder that dies comes back."""
        rig, sound, sender = FakeRig(), mock.Mock(), mock.Mock(state={"on": False})
        source = asyncio.Queue()
        sound.listen, sound.leave = lambda: source, mock.AsyncMock()
        voice = freedv.FreeDV(False, rig, sound, sender, asyncio.Event())
        wave, listener = freedv.invent("OE5QTX"), voice.listen()
        await voice.receive(True)
        try:
            for i in range(0, 640000, audio.CHUNK * 2):
                source.put_nowait((1, wave[i:i + audio.CHUNK * 2]))
                if i % 12800 == 0:
                    await asyncio.sleep(0.05)
                    if voice.state["heard"]:
                        break
            until = time.monotonic() + 20
            while not voice.state["heard"] and time.monotonic() < until:
                await asyncio.sleep(0.05)
            self.assertEqual((voice.state["heard"][0][0], voice.state["sync"], voice.state["call"]), ("OE5QTX", True, "OE5QTX"))
            channels, both = await asyncio.wait_for(listener.get(), 5)
            both = array.array("h", both)
            self.assertEqual((channels, len(both)), (2, audio.CHUNK * 2))
            self.assertIn(both[0::2].tobytes(), wave)
            self.assertNotEqual(both[0::2], both[1::2])
            voice.leave(listener)
        finally:
            await voice.receive(False)
        self.assertEqual((voice.state["on"], voice.state["sync"], voice.state["call"]), (False, False, ""))


@unittest.skipUnless(freedv_worker.available(), "needs the libraries of FreeDV, see freedv/build.sh")
class FreeDVSendTest(unittest.IsolatedAsyncioTestCase):
    """The button in digital voice: what goes on the air is a signal that another station can read."""

    async def asyncSetUp(self):
        self.rig, sound, self.air, self.on = FakeRig(), mock.Mock(), [], {"on": False}
        self.rig.state["mode"] = "PKTUSB"
        source = asyncio.Queue()
        sound.listen, sound.leave = lambda: source, mock.AsyncMock()

        class Sender:
            state, asked, word = self.on, [], ""

            async def press(self, who, user, data=False, kind="", heard=True):
                self.asked.append((who, user, data, kind))
                self.state["on"] = not self.word
                return self.word

            async def release(self, who=None):
                self.state["on"] = False
        self.sender = Sender()
        self.sender.audio = lambda who, data: self.air.append((who, data))
        self.voice = freedv.FreeDV(False, self.rig, sound, self.sender, asyncio.Event(), None, lambda: 0.5)
        self.assertEqual(await self.voice.press("page", "me", "OE4JHW"), "fdv_none")  # no decoder, no encoder
        await self.voice.receive(True)
        while not self.voice._proc:
            await asyncio.sleep(0.01)

    async def asyncTearDown(self):
        await self.voice.receive(False)

    async def test_there_and_back(self):
        speech = audio.sim_loop()
        self.assertEqual(await self.voice.press("page", "me", ""), "call")
        self.assertEqual(await self.voice.press("page", "me", "oe4jhw"), "")
        self.assertEqual(self.sender.asked, [("page", "me", freedv.MODES, "freedv")])
        self.assertEqual(await self.voice.press("other", "you", "OE1AAA"), "transmitting")
        self.assertFalse(self.voice.speech("other", speech[:1280]))
        for i in range(0, len(speech), 1280):
            self.assertTrue(self.voice.speech("page", speech[i:i + 1280]))
            if i % 12800 == 0:
                await asyncio.sleep(0.01)
        until = time.monotonic() + 10
        while len(self.air) < len(speech) // 1280 and time.monotonic() < until:
            await asyncio.sleep(0.02)
        count = len(self.air)
        self.assertEqual({who for who, _ in self.air}, {"page"})
        self.voice._begun -= 20  # nothing has to be waited for here
        await self.voice.release("page")
        self.assertEqual(len(self.air), count + 1)  # the end with the callsign
        self.assertEqual((self.voice.state["sending"], self.on["on"], self.voice.speech("page", speech[:1280])), (False, False, False))
        wave = np.concatenate([np.frombuffer(d, "<i2") for _, d in self.air])
        self.assertTrue(12000 < np.abs(wave).max() < 16000)  # half as loud, as wanted
        reader, seen = freedv_worker.Receiver(freedv_worker.Library()), []
        for i in range(0, len(wave) - 640, 640):
            reader.feed(wave[i:i + 640].tobytes())
            seen.append(reader.state())
        self.assertGreater(sum(s["sync"] for s in seen), 0.8 * len(seen))
        self.assertIn("OE4JHW", {s["call"] for s in seen})

    async def test_ends(self):
        """A protection has ended it, the radio refuses, or the page is gone: nothing is left over."""
        self.sender.word = "ft_mode"
        self.assertEqual(await self.voice.press("page", "me", "OE4JHW"), "fdv_mode")
        self.assertIsNone(self.voice._who)
        self.sender.word = ""
        self.assertEqual(await self.voice.press("page", "me", "OE4JHW"), "")
        self.voice.speech("page", bytes(1280))
        self.on["on"] = False
        await self.voice.cut("page")
        count = len(self.air)
        self.assertFalse(self.voice.speech("page", bytes(1280)))
        self.assertFalse(self.voice.state["sending"])
        self.assertEqual(await self.voice.press("page", "me", "OE4JHW"), "")
        await asyncio.sleep(0.2)
        self.assertFalse(self.voice._over.is_set())  # the end of the one before is not taken for this one's
        self.assertEqual(len(self.air), count)
        await self.voice.receive(False)  # the page is closed, or the program has died
        self.assertEqual((self.voice._who, self.on["on"], self.voice.state["sending"]), (None, False, False))


class MovesTest(unittest.IsolatedAsyncioTestCase):
    async def test_radio_that_moves_with_the_mode(self):
        """An FTDX101D goes 700 Hz up from USB to DATA and down again. Winlink then found it beside the channel and gave up."""
        config = Config(tempfile.mkdtemp())
        radio = rig.Rig(config, True)
        radio.start()
        self.addAsyncCleanup(radio.stop)
        until = time.monotonic() + 10
        while radio.state["status"] != "online":
            self.assertLess(time.monotonic(), until)
            await asyncio.sleep(0.02)
        link, real, data = radio._link, radio._link.ask, lambda mode: mode.startswith("PKT")

        async def ask(command, timeout=0):
            before = link.data[link.vfo][1]
            answer = await real(command, timeout)
            if command.startswith("set_mode"):
                link.data[link.vfo][0] += 700 * (data(link.data[link.vfo][1]) - data(before))
            return answer
        link.ask = ask
        there = lambda: (link.data[link.vfo][0], link.data[link.vfo][1])  # noqa: E731
        self.assertEqual(await radio.command({"cmd": "mode", "value": "USB"}), "")
        self.assertEqual(await radio.command({"cmd": "freq", "value": 14248920}), "")
        mail = winlink.Winlink.__new__(winlink.Winlink)
        for shift in (0, 600000):
            await mail._tune(radio, 14103500, shift, ("PKTUSB", "USB"), 2400)
            self.assertEqual(there(), (14103500, "PKTUSB"))
        self.assertEqual(await radio.command({"cmd": "split", "value": False}), "")
        mail.desk = mock.Mock(rig=radio, tx=mock.Mock(take_back=mock.AsyncMock()))
        await mail._hand_back(mock.Mock(gone=False, finish=mock.AsyncMock(return_value=True)), None, True)
        self.assertEqual(there(), (14103500, "PKTUSB"))  # stays with the station
        config["band_memory"]["40 m"] = {"freq": 7074000, "mode": "PKTUSB"}
        self.assertEqual(await radio.command({"cmd": "band", "value": "40 m"}), "")
        self.assertEqual(there(), (7074000, "PKTUSB"))


class MorseTest(unittest.IsolatedAsyncioTestCase):
    TEXT = "CQ CQ DE OE4JHW OE4JHW PSE K = UR RST 599 5NN NAME JO QTH GRAZ HW? K"

    def wave(self, text, wpm=20, hz=600, noise=0.02, uneven=0.0, loud=0.3):
        import random
        np, rnd = morse.np, random.Random(4)
        dot, key = 1.2 / wpm * audio.RATE, [np.zeros(audio.RATE)]
        size = lambda n: int(n * dot * rnd.lognormvariate(0, uneven))  # noqa: E731
        for char in text:
            for sign in morse.CODES.get(char, ""):
                key += [np.ones(size(1 if sign == "." else 3)), np.zeros(size(1))]
            key.append(np.zeros(size(2 if char != " " else 4)))
        key = np.convolve(np.concatenate([*key, np.zeros(5 * audio.RATE)]), np.hanning(80) / np.hanning(80).sum(), "same")
        tone = np.sin(2 * np.pi * hz * np.arange(len(key)) / audio.RATE)
        return np.clip((loud * key * tone + np.random.default_rng(2).normal(0, noise, len(key))) * 32000, -32000, 32000).astype("<i2")

    def read(self, wave, reader=None):
        reader = reader or morse.Reader(600)
        text = "".join(reader.feed(wave[i:i + audio.CHUNK]) for i in range(0, len(wave) - audio.CHUNK + 1, audio.CHUNK))
        return " ".join((text + reader.tail).split()), reader

    def test_reads(self):
        for more in ({}, {"wpm": 10}, {"wpm": 38}, {"hz": 760}, {"noise": 0.35}, {"uneven": 0.12}, {"loud": 0.004, "noise": 0.0005}, {"loud": 9}):
            text, _ = self.read(self.wave(self.TEXT, **more))
            self.assertGreater(difflib.SequenceMatcher(None, text, self.TEXT, autojunk=False).ratio(), 0.96, (more, text))

    def test_silent_in_noise(self):
        np = morse.np
        noise = np.random.default_rng(1).normal(0, 3000, 40 * audio.RATE)
        self.assertEqual(self.read(noise.astype("<i2"))[0], "")
        crackle = noise / 10
        for at in np.random.default_rng(2).integers(0, len(noise) - 200, 100):
            crackle[at:at + 160] += 9000
        self.assertEqual(self.read(np.clip(crackle, -32000, 32000).astype("<i2"))[0], "")

    def test_beside(self):
        reader = morse.Reader(600)
        wave = self.wave(self.TEXT, hz=720)
        self.read(wave[:audio.RATE * 6], reader)
        self.assertAlmostEqual(reader.off, 120, delta=4)
        self.assertEqual(reader.state()["wpm"], 20)

    async def test_zero_in(self):
        """The radio goes onto the signal, also if it turns out that it listens on the other side of the carrier."""
        for side in (1, -1):
            config = Config(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, config.folder if hasattr(config, "folder") else "/nonexistent", True)
            radio = FakeRig()
            radio.state.update(mode="CW", freq=14035000, name="Yaesu FTDX10")
            one = cwread.CwReader(config, False, radio, mock.Mock(), mock.Mock(state={"on": False}), asyncio.Event())
            signal = 14035000 + side * 130
            hear = lambda: (signal - radio.state["freq"]) * side  # noqa: E731
            one._put(off=hear())
            self.assertEqual(await one.command({"cmd": "zero"}), "")
            for _ in range(3):
                with mock.patch.object(cwread.time, "monotonic", lambda late=time.monotonic() + 2: late):
                    one._put(off=hear())
                    await one._check()
            self.assertEqual((radio.state["freq"], one._turned()), (signal, side < 0))
        one._put(off=None)
        self.assertEqual(await one.command({"cmd": "zero"}), "cw_nosignal")
        self.assertEqual(await one.command({"cmd": "nothing"}), "invalid")

    def test_goes_on_while_tuning(self):
        """The radio is tuned in the middle of the text: nothing is lost."""
        np, count = morse.np, 0
        reader, text, wave = morse.Reader(600), "", self.wave(self.TEXT, hz=740)
        after, cut = self.wave(self.TEXT, hz=600), audio.RATE * 7
        for i in range(0, len(wave) - audio.CHUNK + 1, audio.CHUNK):
            if i == cut // audio.CHUNK * audio.CHUNK:
                reader.shift(-140)
                count += 1
            text += reader.feed((after if count else wave)[i:i + audio.CHUNK])
        self.assertGreater(difflib.SequenceMatcher(None, " ".join(text.split()), self.TEXT, autojunk=False).ratio(), 0.93, text)
        self.assertAlmostEqual(reader.tone, 600, delta=3)
        self.assertIsNotNone(np)

    async def test_pulls_by_itself(self):
        clock = [100.0]
        radio = FakeRig()
        radio.state.update(mode="CW", freq=7020000, name="Yaesu FTDX10")
        one = cwread.CwReader(Config(tempfile.mkdtemp()), False, radio, mock.Mock(), mock.Mock(state={"on": False}), asyncio.Event())
        one._freq = one._anchor = 7020000

        async def wait(off, wpm=20, seconds=6):
            for _ in range(int(seconds / 0.25)):
                clock[0] += 0.25
                one._follow(radio.state["freq"])
                one._put(off=off(), wpm=wpm)
                await one._check()
                one._pull()
                await asyncio.sleep(0)
                await asyncio.sleep(0)
        with mock.patch.object(cwread.time, "monotonic", lambda: clock[0]):
            there = [7020110]
            off = lambda: there[0] - radio.state["freq"]  # noqa: E731
            await wait(off)
            self.assertEqual(radio.state["freq"], 7020000)  # switched off
            await one.command({"cmd": "auto", "value": True})
            await wait(off, wpm=None)
            self.assertEqual(radio.state["freq"], 7020000)  # a carrier without text
            await wait(off)
            self.assertEqual(radio.state["freq"], 7020110)
            one._sent, there[0] = True, 7020150  # we have called him: he listens for us here
            await wait(off, seconds=12)
            self.assertEqual(radio.state["freq"], 7020110)
            radio.state["freq"], there[0] = 7025000, 7025060
            await wait(off, seconds=8)
            self.assertEqual(radio.state["freq"], 7025060)
        self.assertTrue(one.config["cwread"]["auto"])

    async def test_service(self):
        source, sound = asyncio.Queue(), mock.Mock()
        sound.listen, sound.leave = lambda: source, mock.AsyncMock()
        radio, sender = FakeRig(), mock.Mock(state={"on": False})
        radio.state.update(mode="CW", name="Yaesu FTDX10")
        one = cwread.CwReader(Config(tempfile.mkdtemp()), False, radio, sound, sender, asyncio.Event())
        await one.receive(True)
        try:
            wave = self.wave("CQ DE OE4JHW K").tobytes()
            for i in range(0, len(wave), audio.CHUNK * 2):
                source.put_nowait((1, wave[i:i + audio.CHUNK * 2]))
                if i % 64000 == 0:
                    await asyncio.sleep(0.05)
            until = time.monotonic() + 20
            while "OE4JHW" not in one.state["text"] and time.monotonic() < until:
                await asyncio.sleep(0.05)
            self.assertIn("CQ DE OE4JHW", one.state["text"])
        finally:
            await one.receive(False)
        self.assertEqual((one.state["on"], one.state["tail"], one._proc), (False, "", None))
        await one.command({"cmd": "clear"})
        self.assertEqual(one.state["text"], "")


class NoFreeDVTest(unittest.IsolatedAsyncioTestCase):
    async def test_missing(self):
        """Without the libraries the page only says so."""
        with mock.patch.dict(os.environ, {"EASYRIG_FREEDV": "/nowhere"}):
            voice = freedv.FreeDV(True, FakeRig(), mock.Mock(), mock.Mock(), asyncio.Event())
        await voice.receive(True)
        self.assertEqual((voice.state["possible"], voice.state["on"], voice._task), (False, False, None))
        self.assertEqual([places.place("freedv", b)[0] for b in ("40 m", "20 m")], [7177000, 14236000])
        radio = FakeRig()
        radio.caps["modes"] += ["PKTLSB"]
        radio.state["band"] = "20 m"
        self.assertEqual(await places.suit(radio, "freedv", band="40 m"), "")
        self.assertEqual((radio.state["freq"], radio.state["mode"]), (7177000, "PKTLSB"))


class NetworkTest(unittest.TestCase):
    """A new address for the computer. What NetworkManager would do is played here."""
    ID = "93e72d69-5d34-488f-80af-2004e577bf03"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.requests, self.folder = Path(temp.name) / "ask", Path(temp.name) / "state"
        self.requests.mkdir()
        self.folder.mkdir()
        self.now = {"ipv4.method": "auto", "ipv4.addresses": "", "ipv4.gateway": "", "ipv4.dns": "", "ipv4.ignore-auto-dns": "no"}
        self.start, self.refuses, self.taken, self.calls = dict(self.now), False, "192.168.1.1", []
        for patch in (mock.patch.object(network, "run", self.run_), mock.patch.object(network.shutil, "which", lambda name: name), mock.patch.object(network.time, "sleep", self.sleep)):
            patch.start()
            self.addCleanup(patch.stop)
        self.changer, self.meanwhile = network.Changer(str(self.requests), str(self.folder), 1), lambda: None

    def sleep(self, seconds, real=time.sleep):
        self.meanwhile()
        real(0.01)

    def run_(self, *args, wait=60):
        self.calls.append(args)
        if args[0] == "ping":
            return args[-1] == self.taken, ""
        if "device" in args and "show" not in args:
            return True, "eth0:ethernet:connected:%s:Wired\\: 1\nlo:loopback:connected (externally):8abc789a-bb96-46fe-87fe-a016c39adbd3:lo\nwlan0:wifi:disconnected::" % self.ID
        if "device" in args:
            address = self.now["ipv4.addresses"] or "192.168.1.50/24"
            return True, "GENERAL.HWADDR:AA\\:BB\\:CC\\:DD\\:EE\\:FF\nIP4.ADDRESS[1]:%s\nIP4.GATEWAY:192.168.1.1\nIP4.DNS[1]:192.168.1.1" % address
        if "show" in args:
            return True, "\n".join("%s:%s" % kv for kv in self.now.items())
        if "modify" in args:
            self.now.update(zip(args[5::2], args[6::2]))
            return True, ""
        return not (self.refuses and self.now["ipv4.method"] == "manual"), "no carrier"

    def ask(self, **more):
        (self.requests / "network").write_text(json.dumps({"id": self.ID, "auto": False, "address": "192.168.1.77", "prefix": 24, "gateway": "192.168.1.1", "dns": [], **more}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.changer.go()
        return network.state(str(self.folder)).get("word")

    def test_reading(self):
        row, = network.connections()
        self.assertEqual({k: row[k] for k in ("id", "device", "kind", "name", "mac", "now", "prefix", "gateway", "servers", "auto", "address")},
                         {"id": self.ID, "device": "eth0", "kind": "lan", "name": "Wired: 1", "mac": "AA:BB:CC:DD:EE:FF", "now": "192.168.1.50", "prefix": 24, "gateway": "192.168.1.1", "servers": ["192.168.1.1"], "auto": True, "address": ""})

    def test_check(self):
        good = {"id": self.ID, "auto": False, "address": " 192.168.1.77", "prefix": "24", "gateway": "192.168.1.1", "dns": ["9.9.9.9", ""]}
        self.assertEqual(network.check(good), {"id": self.ID, "auto": False, "address": "192.168.1.77", "prefix": 24, "gateway": "192.168.1.1", "dns": ["9.9.9.9"]})
        self.assertEqual(network.check({**good, "dns": []})["dns"], ["192.168.1.1"])
        self.assertEqual(network.check({"name": "Shack-Pi"}), {"name": "shack-pi"})
        for word, bad in (("nw_address", {"address": "192.168.1.300"}), ("nw_address", {"address": "192.168.1.255"}), ("nw_address", {"address": "127.0.0.1"}), ("nw_address", {"prefix": 32}), ("nw_address", {"prefix": None}),
                          ("nw_gateway", {"gateway": "192.168.2.1"}), ("nw_gateway", {"gateway": "192.168.1.77"}), ("nw_gateway", {"gateway": "x; reboot"}), ("nw_dns", {"dns": ["a b"]}), ("nw_dns", {"dns": "9.9.9.9"}),
                          ("invalid", {"id": "--help"}), ("nw_name", {"name": "a b"}), ("nw_name", {"name": "-x"}), ("nw_name", {"name": "localhost"})):
            with self.assertRaisesRegex(ValueError, word):
                network.check({**good, **bad})

    def test_kept(self):
        self.meanwhile = lambda: self.now["ipv4.method"] == "manual" and (self.requests / "network-keep").touch()
        self.assertEqual(self.ask(), "kept")
        self.assertEqual((self.now["ipv4.method"], self.now["ipv4.addresses"], self.now["ipv4.gateway"], self.now["ipv4.dns"]), ("manual", "192.168.1.77/24", "192.168.1.1", "192.168.1.1"))
        self.assertEqual((sorted(p.name for p in self.folder.iterdir()), list(self.requests.iterdir())), (["state.json"], []))

    def test_nobody_comes(self):
        seen = []
        self.meanwhile = lambda: seen.append(network.state(str(self.folder)).get("word"))
        self.assertEqual(self.ask(), "back")
        self.assertIn("trying", seen)
        self.assertEqual(self.now, self.start)

    def test_does_not_work(self):
        self.refuses = True
        self.assertEqual(self.ask(), "failed")
        self.assertEqual(self.now, self.start)
        self.assertEqual(self.ask(address="192.168.1.1", gateway=""), "used")
        self.assertEqual(self.ask(id="00000000-0000-4000-8000-000000000001"), "failed")
        self.assertEqual(self.now, self.start)

    def test_power_failure(self):
        """The change was not confirmed when the computer went off."""
        def off():
            if self.now["ipv4.method"] == "manual":
                raise KeyboardInterrupt
        self.meanwhile = off
        with self.assertRaises(KeyboardInterrupt):
            self.ask()
        self.assertEqual(self.now["ipv4.method"], "manual")
        self.meanwhile = lambda: None
        network.main(["--boot", str(self.folder)])
        self.assertEqual((self.now, network.state(str(self.folder))["word"]), (self.start, "back"))

    def test_nothing_is_trusted(self):
        """The request comes from a program without rights: no links, no other files, no nonsense."""
        secret = self.folder / "secret"
        secret.write_text(json.dumps({"name": "evil"}))
        (self.requests / "network").symlink_to(secret)
        self.assertIsNone(self.changer.take())
        for text in ("", "[]", "{", '{"name": "a; reboot"}', "x" * 9000):
            (self.requests / "network").write_text(text)
            self.assertIsNone(self.changer.take())
        self.assertEqual((list(self.requests.iterdir()), secret.exists()), ([], True))

    def test_other_programs(self):
        """Without NetworkManager: who looks after the network, and what is written for him."""
        faces = [{"ifname": "eth0", "link_type": "ether", "address": "aa:bb:cc:dd:ee:ff", "addr_info": [{"family": "inet", "local": "10.0.0.9", "prefixlen": 24, "scope": "global", "dynamic": True}]},
                 {"ifname": "docker0", "link_type": "ether", "address": "", "addr_info": [{"family": "inet", "local": "172.17.0.1", "prefixlen": 16, "scope": "global"}]},
                 {"ifname": "eth1", "link_type": "ether", "address": "", "addr_info": [{"family": "inet", "local": "169.254.3.4", "prefixlen": 16, "scope": "global"}]}]
        setup, more = self.folder / "interfaces", "allow-hotplug eth0\niface eth0 inet dhcp\n    wpa-ssid x\niface eth0 inet6 auto\n"
        (self.folder / "d").mkdir()
        (self.folder / "d" / "eth").write_text(more)
        setup.write_text("source d/*\nauto lo\niface lo inet loopback\n")
        said = {"list": "  1 lo loopback carrier unmanaged\n  2 eth0 ether routable configured", "active": True}

        def run(*args, wait=60):
            if args[0] == "ip":
                return True, json.dumps([{"dst": "default", "gateway": "10.0.0.1", "dev": "eth0"}] if "route" in args else faces)
            return {"networkctl": (True, said["list"]), "systemctl": (said["active"], ""), "resolvectl": (True, "Link 2 (eth0): 10.0.0.1 9.9.9.9")}.get(args[0], (False, ""))
        with mock.patch.multiple(network, run=run, INTERFACES=str(setup), DHCPCD=str(setup), container=lambda: False):
            row, = network.connections()
            self.assertEqual({k: row[k] for k in ("id", "now", "prefix", "gateway", "servers", "auto", "address", "mac")},
                             {"id": "networkd:eth0", "now": "10.0.0.9", "prefix": 24, "gateway": "10.0.0.1", "servers": ["10.0.0.1", "9.9.9.9"], "auto": True, "address": "", "mac": "AA:BB:CC:DD:EE:FF"})
            said["list"] = "  2 eth0 ether routable unmanaged"
            self.assertEqual([c["id"] for c in network.connections()], ["ifupdown:eth0"])
            (self.folder / "d" / "eth").write_text(more * 2)  # not clear: then nothing is touched there
            self.assertEqual([c["id"] for c in network.connections()], ["dhcpcd:eth0"])
            said["active"] = False
            self.assertEqual(network.connections(), [])
        with mock.patch.multiple(network, run=run, container=lambda: True):
            self.assertEqual(network.connections(), [])
        want, back = {"auto": False, "address": "10.0.0.5", "prefix": 24, "gateway": "10.0.0.1", "dns": ["9.9.9.9"]}, {"auto": True, "dns": []}
        fixed = network.interfaces(more, "eth0", want)
        self.assertEqual(fixed, "allow-hotplug eth0\niface eth0 inet static\n    address 10.0.0.5/24\n    gateway 10.0.0.1\n    dns-nameservers 9.9.9.9\n    wpa-ssid x\niface eth0 inet6 auto\n")
        self.assertEqual(network.interfaces(fixed, "eth0", back), more)
        conf = "hostname\n#interface eth0\ninterface wlan0\nstatic ip_address=1.2.3.4/24\n"
        fixed = network.dhcpcd(conf, "eth0", want)
        self.assertEqual(fixed, conf + "\ninterface eth0\n# EasyRIG, see SYSTEM in its settings\nstatic ip_address=10.0.0.5/24\nstatic routers=10.0.0.1\nstatic domain_name_servers=9.9.9.9\n")
        self.assertEqual((network.dhcpcd(fixed, "eth0", want), network.dhcpcd(fixed, "eth0", back)), (fixed, conf))
        for bad in ("networkd:../../x", "networkd:a b", "other:eth0", "networkd:" + "x" * 16):
            with self.assertRaises(ValueError):
                network.check({"id": bad, "auto": True})

    def test_hosts(self):
        path = self.folder / "hosts"
        path.write_text("127.0.0.1\tlocalhost\n127.0.1.1 raspberrypi other # x\n::1 ip6-localhost\n")
        network.hosts("raspberrypi", "shack-pi", str(path))
        self.assertEqual(path.read_text(), "127.0.0.1\tlocalhost\n127.0.1.1\tshack-pi other\n::1 ip6-localhost\n")
        path.write_text("127.0.0.1 localhost\n")
        network.hosts("a", "b", str(path))
        self.assertEqual(path.read_text(), "127.0.0.1 localhost\n127.0.1.1\tb\n")


class LanguageKeysTest(unittest.TestCase):
    def test_every_name_once(self):
        """Of two texts with the same name the second one would silently win."""
        for path in (Path(js8.__file__).parent / "static" / "lang").glob("*.js"):
            names = re.findall(r"^  (\w+):", path.read_text("utf-8"), re.M)
            self.assertEqual({n for n in names if names.count(n) > 1} if len(set(names)) != len(names) else set(), set(), path.name)


class Js8TextTest(unittest.TestCase):
    # What the original JS8Call makes of these texts: from, locator, to, speed, text, frames
    KNOWN = [
        ("OE4JHW", "JN87", "", 0, "CQ CQ CQ JN87", [("30lZnUa7PSle", 3)]),
        ("OE4JHW", "JN87", "", 0, "HB JN87", [("30lZnUa7OSle", 3)]),
        ("OE4JHW", "JN87", "DL1QUV", 0, "SNR?", [("T9oEoBUaba00", 3)]),
        ("OE4JHW", "JN87", "DL1QUV", 1, "GRUESSE AUS DEM BURGENLAND", [("T9oEoBUabby0", 1), ("dh+1CO4ZgQ++", 4), ("odaCx6yH++++", 6)]),
        ("OE4JHW/P", "JN87", "W1AW", 0, "HOW IS THE WEATHER? 73", [("T9oEoVAPtV-0", 1), ("tdGeQ9m1+4Ir", 0), ("xiJ+++++++++", 2)]),
        ("OE4JHW", "JN87", "G4XYZ/P", 2, "MSG BRING THE CABLE", [("T9oEoUozBOb0", 1), ("Vh29m1TxuCeV", 4), ("SK8V++++++++", 6)]),
        ("OE4JHW", "JN87", "DL1QUV", 0, "SNR -08", [("T9oEoBUabbaN", 3)]),
        ("AH6UN", "BL11", "@ALLCALL", 0, "HELLO EVERYBODY, 20 W HERE", [("QDoTM+GGOry0", 1), ("tYuNJyo6t1O2", 0), ("zuZ+++++++++", 2)]),
        ("OE4JHW", "JN87", "DL1QUV", 0, "GRID JN87", [("T9oEoBUabay0", 1), ("vhj4++++++++", 2)]),
    ]

    def test_as_the_original(self):
        for me, grid, to, speed, text, wanted in self.KNOWN:
            self.assertEqual(js8text.frames(text, me, grid, to, speed), wanted, text)

    def test_texts(self):
        self.assertEqual(js8text.clean("Grüße, é"), "GRUESSE, E")
        self.assertIsNone(js8text.clean("Привет"))
        self.assertTrue(js8text.is_call("OE4JHW/P"))
        self.assertFalse(js8text.is_call("HELLO"))

    def test_reader(self):
        """Two stations at the same time, one of them with a period missing."""
        reader = js8.Reader()
        row = lambda f, hz: {"frame": f[0], "bits": f[1], "hz": hz, "db": -5, "dt": 0, "sure": 0.9}
        a = js8text.frames("MSG BRING THE CABLE", "DL1QUV", "JO31", "OE4JHW", 1)
        b = js8text.frames("THE WEATHER IS VERY SUNNY AND WARM HERE IN PARIS TODAY", "F5QXA", "JN18", "OE4JHW", 1)
        self.assertGreater(len(b), 3)
        for i in range(len(b)):
            if i < len(a):
                reader.frame(i, i * 10, 1, row(a[i], 1000 + i))
            if i != 2:
                reader.frame(i, i * 10, 1, row(b[i], 1500))
        one, two = reader.messages
        self.assertEqual((one["de"], one["to"], one["cmd"], one["text"], one["ok"], one["done"], one["lost"]), ("DL1QUV", "OE4JHW", "MSG", "BRING THE CABLE", True, True, False))
        self.assertEqual((two["de"], two["done"], two["lost"]), ("F5QXA", True, True))
        self.assertIn("…", two["text"])
        wrong = js8.Reader()
        for i, (f, bits) in enumerate([a[0], js8text.frames("MSG BRING THE TABLE", "DL1QUV", "JO31", "OE4JHW", 1)[1], *a[2:]]):
            m = wrong.frame(i, 0, 1, row((f, bits), 1000))
        self.assertFalse(m["ok"])
        self.assertIsNone(wrong.frame(9, 0, 1, {**row(a[1], 2000), "sure": 0.05}))  # nothing speaks for it

    @unittest.skipUnless(js8_worker.available(), "needs the modem of JS8Call, see js8/build.sh")
    def test_modem(self):
        """There and back through the real modem, in noise."""
        rnd = random.Random(4)
        with subprocess.Popen([sys.executable, "-m", "easyrig.js8_worker"], cwd=str(Path(js8.__file__).parent.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            def ask(request):
                process.stdin.write(request)
                process.stdin.flush()
                return json.loads(process.stdout.readline())
            for speed, s in js8.SPEEDS.items():
                frame, bits = js8text.frames("SNR?", "OE4JHW", "JN87", "DL1QUV", speed)[0]
                tones = ask(b"E" + js8_worker.TONES.pack(speed, bits, frame.encode()))
                self.assertEqual(len(tones), 79)
                wave = js8.Resampler(3, 4).feed(js8.sound(tones, speed, 1234))
                noise, start = [rnd.gauss(0, 1500) for _ in range(s.period * js8.WORK)], round((s.early + s.delay) * js8.WORK)
                for i, v in enumerate(wave[:len(noise) - start]):
                    noise[start + i] += v * 0.03
                piece = array.array("h", [int(max(-32000, min(32000, v))) for v in noise]).tobytes()
                found = ask(b"D" + js8_worker.ORDER.pack(speed, 200, 3000, 1500, len(piece)) + piece)
                self.assertEqual([(g["frame"], g["bits"]) for g in found], [(frame, bits)], speed)
                self.assertAlmostEqual(found[0]["hz"], 1234, delta=8)
            process.stdin.close()


class Js8Test(unittest.IsolatedAsyncioTestCase):
    """Sending and answering, with periods of one second."""

    async def asyncSetUp(self):
        fast = {k: js8.Speed(1, 120, 0.1, 0.0, 0.95) for k in js8.SPEEDS}
        self.enterContext(mock.patch.object(js8, "SPEEDS", fast)) if hasattr(self, "enterContext") else self._patch(fast)
        self.rig, sound, self.here = FakeRig(), mock.Mock(), True
        self.rig.state.update(mode="PKTUSB", band="20 m", freq=14078000)
        self.rig.tx_freq = lambda: self.rig.state["freq"]
        sound.listen, sound.leave, sound.scene = lambda: asyncio.Queue(), mock.AsyncMock(), None
        self.asked, self.air, self.word, self.on, test = [], [], "", {"on": False}, self

        class Sender:
            state = test.on

            def refusal(self, data=False):
                return test.word

            async def press(self, who, user, data=False, kind="", least=15, heard=True):
                test.asked.append((user, data, kind, least))
                test.on["on"] = not test.word
                return test.word

            def audio(self, who, data):
                test.air.append(data)

            async def release(self, who=None):
                test.on["on"] = False

        class Config(dict):
            def save(self):
                pass
        self.config = Config(js8={"speed": 0, "hz": 1500, "info": "FTDX10, 20 W"}, tx={"js8": 40})
        self.js8 = js8.Js8(self.config, True, self.rig, sound, Sender(), asyncio.Event(), lambda user: self.here, lambda: 0.5, mock.AsyncMock())
        self.js8.world.heard = lambda speed, number: []
        await self.js8.receive(True)

    def _patch(self, fast):
        patch = mock.patch.object(js8, "SPEEDS", fast)
        patch.start()
        self.addCleanup(patch.stop)

    async def asyncTearDown(self):
        await self.js8.stop()

    async def do(self, cmd, value=None, **more):
        return await self.js8.command("page", "me", {"cmd": cmd, "value": value, **more}, "OE4JHW", "JN87dq")

    async def until(self, what, seconds=8):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end)
            await self.js8.command("page", "me", {"cmd": "beat"}, "", "")
            await asyncio.sleep(0.02)

    def comes(self, text, de="DL1QUV", to="OE4JHW"):
        for i, (frame, bits) in enumerate(js8text.frames(text, de, "JO31", to, 0)):
            self.js8._take(0, i, time.time(), [{"frame": frame, "bits": bits, "hz": 1000, "db": -7, "dt": 0.1, "sure": 0.9}])

    async def test_send(self):
        self.assertEqual(await self.do("send", "Привет"), "js8_char")
        self.assertEqual(await self.do("send", "HELLO", to="X"), "call")
        self.assertEqual(await self.do("send", "QZXWJ " * 100), "js8_long")
        self.assertEqual(await self.do("send", "Grüße aus dem Burgenland", to="dl1quv"), "")
        self.assertEqual(await self.do("send", "MORE"), "transmitting")
        self.assertEqual(await self.do("set", {"speed": 1}), "transmitting")
        await self.until(lambda: not self.js8.state["sending"])
        m = self.js8.reader.messages[-1]
        self.assertEqual((m["de"], m["to"], m["text"], m["sent"], m["done"], m["lost"]), ("OE4JHW", "DL1QUV", "GRUESSE AUS DEM BURGENLAND", True, True, False))
        self.assertEqual(self.asked, [("me", True, "", 3)] * 3)  # one press for each period
        self.assertFalse(self.on["on"])
        loud = max(abs(v) for d in self.air for v in array.array("h", d))
        self.assertTrue(15000 < loud < 16500)

    async def test_ends(self):
        for how in ("halt", "page", "gone", "word"):
            self.assertEqual(await self.do("send", "A LONG STORY WITH MANY WORDS THAT TAKES A WHILE", to="DL1QUV"), "")
            await self.until(lambda: self.on["on"])
            if how == "halt":
                await self.js8.command("other", "you", {"cmd": "halt"}, "", "")  # everybody may
            elif how == "page":
                self.js8._beat -= 10
            elif how == "gone":
                self.js8.gone("page")
            else:
                self.word = "tx_locked"
            for _ in range(200):
                if not self.js8.state["sending"]:
                    break
                await asyncio.sleep(0.02)
            self.assertEqual((self.js8.state["sending"], self.on["on"]), ("", False), how)
            self.assertTrue(self.js8.reader.messages[-1]["lost"], how)
            self.assertEqual(self.js8.state["note"], "tx_locked" if how == "word" else "")
        self.assertEqual(await self.do("send", "HELLO"), "tx_locked")

    async def test_answers(self):
        self.comes("SNR?")
        await asyncio.sleep(0.5)
        self.assertEqual(self.js8.state["sending"], "")  # off at first
        self.assertEqual(await self.do("auto", True), "")
        said = lambda: [m["text"] for m in self.js8.reader.messages if m["sent"]]
        for question, answer in (("SNR?", "SNR -07"), ("GRID?", "GRID JN87"), ("INFO?", "INFO FTDX10, 20 W"), ("MSG BRING THE CABLE", "ACK")):
            self.comes(question)
            await self.until(lambda: said()[-1:] == [answer] and not self.js8.state["sending"])
        count = len(said())
        self.comes("SNR?")  # the same again
        self.comes("SNR?", "F5QXA", "SM0QQT")  # for somebody else
        self.comes("SNR?", "F5QXA", "@ALLCALL")
        self.comes("HOW ARE YOU", "F5QXA")
        await asyncio.sleep(1.5)
        self.assertEqual((len(said()), self.js8.state["sending"]), (count, ""))

    async def test_relay(self):
        """What others ask us to pass on, and what comes back along the same way."""
        said = lambda: [(m["to"], m["text"]) for m in self.js8.reader.messages if m["sent"]]
        self.comes("OE4JHW>EA3QLL HOLA JORDI")
        await asyncio.sleep(0.5)
        self.assertEqual(said(), [])  # off at first
        self.assertEqual(await self.do("relay", True), "")
        self.comes("OE4JHW>EA3QLL HOLA JORDI", "F5QXA")
        await self.until(lambda: said() == [("EA3QLL", "HOLA JORDI *DE* F5QXA")] and not self.js8.state["sending"])
        for text in ("OE4JHW>20M IS OPEN", "OE4JHW>OE4JHW LOOP", "OE4JHW>HELLO *DE* EA3QLL", "OE4JHW>SNR? *DE* EA3QLL"):
            self.comes(text)  # none of these is for somebody else, and answering is off
        await asyncio.sleep(0.8)
        self.assertEqual(len(said()), 1)
        m = self.js8.reader.messages[-2]
        self.assertEqual((m["de"], m["via"], m["text"]), ("EA3QLL", "DL1QUV", "HELLO"))
        self.assertEqual(await self.do("relay", False), "")
        self.assertEqual(await self.do("auto", True), "")
        self.comes("OE4JHW>GRID? *DE* EA3QLL", "SM0QQT")
        await self.until(lambda: said()[-1:] == [("EA3QLL", "GRID JN87")] and not self.js8.state["sending"])
        self.comes("OE4JHW>NICE DAY *DE* EA3QLL", "SM0QQT")
        await self.until(lambda: said()[-1:] == [("EA3QLL", "ACK")] and not self.js8.state["sending"])
        self.assertEqual(self.js8.reader.messages[-1]["via"], "SM0QQT")

    async def test_via(self):
        self.assertEqual(await self.do("send", "HOLA", to="EA3QLL", via="EA3QLL"), "call")
        self.assertEqual(await self.do("send", "HOLA", to="EA3QLL", via="DL1QUV"), "")
        await self.until(lambda: not self.js8.state["sending"])
        m = self.js8.reader.messages[-1]
        self.assertEqual((m["to"], m["via"], m["text"], m["came"]), ("EA3QLL", "DL1QUV", "HOLA", ""))
        self.comes("EA3QLL>HOLA *DE* OE4JHW", "DL1QUV", "EA3QLL")
        self.assertEqual(m["came"], "passed")
        self.comes("OE4JHW>ACK *DE* EA3QLL", "DL1QUV")
        self.assertEqual(m["came"], "there")

    async def test_mailbox(self):
        said = lambda: [(m["to"], m["text"]) for m in self.js8.reader.messages if m["sent"]]
        rows = lambda: [(r["kind"], r["de"], r["to"], r["text"], r["via"], r["new"]) for r in self.js8.box.rows]
        idle = lambda *last: said()[-1:] == [last] and not self.js8.state["sending"]
        await self.do("awake")  # the page is open: now it is known who we are
        self.comes("MSG BRING THE CABLE")
        self.comes("MSG BRING THE CABLE")
        self.comes("MSG MEET ON 40M FROM EA3QLL NEXT MSG ID 8")
        self.comes("MSG TO:SM0QQT NOT NOW")  # passing on is off
        self.assertEqual(rows(), [("in", "DL1QUV", "OE4JHW", "BRING THE CABLE", "", True), ("in", "EA3QLL", "OE4JHW", "MEET ON 40M", "DL1QUV", True)])
        self.assertEqual(await self.do("relay", True), "")
        self.comes("MSG TO:SM0QQT CALL ME")
        await self.until(lambda: idle("DL1QUV", "ACK"))
        self.assertEqual(rows()[-1], ("held", "DL1QUV", "SM0QQT", "CALL ME", "", True))
        self.assertEqual(await self.do("store", {"at": "OE4JHW", "to": "SM0QQT", "text": "Grüße"}), "")
        self.assertEqual(await self.do("auto", True), "")
        self.comes("QUERY MSGS", "F5QXA")
        await self.until(lambda: idle("F5QXA", "NO"))
        self.comes("QUERY MSGS", "SM0QQT/P")
        await self.until(lambda: idle("SM0QQT/P", "YES MSG ID 3 +1"))
        self.comes("QUERY MSG 3", "F5QXA")  # not for this one
        self.comes("QUERY MSG 3", "SM0QQT")
        await self.until(lambda: idle("SM0QQT", "MSG CALL ME FROM DL1QUV NEXT MSG ID 4"))
        self.assertEqual([r["new"] for r in self.js8.box.rows], [True, True, False, True])
        self.assertEqual(await self.do("box", {"do": "read", "id": 1}, call="F5QXA", admin=False), "admin")
        self.assertEqual(await self.do("box", {"do": "read", "id": 1}, call="OE4JHW", admin=False), "")
        self.assertEqual(await self.do("box", {"do": "remove", "id": 3}, call="F5QXA", admin=False), "")
        self.assertEqual([(r["id"], r["new"]) for r in self.js8.box.rows], [(1, False), (2, True), (4, True)])
        self.assertEqual(await self.do("store", {"at": "DL1QUV", "to": "DL1QUV", "text": "X"}), "call")
        self.assertEqual(await self.do("store", {"at": "DL1QUV", "to": "EA3QLL", "text": "SEE YOU"}), "")
        await self.until(lambda: idle("DL1QUV", "MSG TO:EA3QLL SEE YOU"))
        self.comes("ACK")
        self.assertEqual([m["came"] for m in self.js8.reader.messages if m["sent"]][-1], "there")

    async def test_cut_off_letter_stays(self):
        self.js8.box.put("held", "DL1QUV", "SM0QQT", "A LONG STORY WITH MANY WORDS THAT TAKES A WHILE")
        self.assertEqual(await self.do("auto", True), "")
        self.comes("QUERY MSG 1", "SM0QQT")
        await self.until(lambda: self.js8.state["part"] == 2)
        await self.do("halt")
        await self.until(lambda: not self.js8.state["sending"])
        self.assertTrue(self.js8.box.rows[0]["new"])

    def test_box_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "js8box.json"
            box = js8box.Box(path)
            for i in range(js8box.MOST_OF_ONE):
                self.assertTrue(box.put("held", "DL1QUV", "SM0QQT", "TEXT %d" % i))
            self.assertFalse(box.put("held", "DL1QUV", "SM0QQT", "ONE MORE"))
            self.assertTrue(box.put("held", "F5QXA", "SM0QQT", "ONE MORE"))
            self.assertEqual(js8box.Box(path).rows, box.rows)
            path.write_text("{broken")
            with self.assertLogs("easyrig.js8", "WARNING"):
                self.assertEqual(js8box.Box(path).rows, [])

    async def test_nobody_there(self):
        """What goes by itself ends when nobody looks after it."""
        for why, note in (("alone", "ft_alone"), ("hour", "js8_watch"), ("band", "ft_moved"), ("locked", "tx_locked"), ("cut", ""), ("tab", "")):
            self.here, self.word = True, ""
            self.assertEqual(await self.do("auto", True), "")
            self.assertEqual(await self.do("relay", True), "")
            self.js8._next = time.time() + 900
            if why == "alone":
                self.here = False
            elif why == "hour":
                self.js8._touched -= 3700
            elif why == "band":
                self.rig.state["band"] = "40 m"
            elif why == "locked":
                self.word = "tx_locked"
            elif why == "cut":
                self.js8.cut()
            else:
                await self.js8.receive(False)
            await asyncio.sleep(0.5)
            self.assertEqual((self.js8.state["auto"], self.js8.state["beacon"], self.js8.state["relay"], self.js8.state["note"]), (False, False, False, note), why)
        self.assertEqual(self.asked, [])

    async def test_beacon(self):
        self.assertEqual(await self.do("beacon", True), "")
        await self.until(lambda: self.js8.reader.messages and self.js8.reader.messages[-1]["done"])
        m = self.js8.reader.messages[-1]
        self.assertEqual(m["text"], "HB JN87")
        self.assertTrue(500 <= m["hz"] < 1000)
        self.assertAlmostEqual(self.js8.state["next"], time.time() + 900, delta=5)
        self.assertEqual(await self.do("beacon", False), "")
        self.assertEqual(self.js8.state["next"], 0)


class BeaconTest(unittest.IsolatedAsyncioTestCase):
    """WSPR and FST4W."""

    async def asyncSetUp(self):
        test = self
        self.on, self.air, self.word, self.seen, self.least = {"on": False}, [], "", True, 0
        self.rig = types.SimpleNamespace(state={"freq": 14095600, "band": "20 m", "mode": "PKTUSB", "status": "online", "ptt": False, "watts": 100, "levels": {"RFPOWER": 0.8}},
                                         caps={"levels": {"RFPOWER": {"min": 0.05, "max": 1.0}}}, main_ear=lambda: 0)
        self.set = []

        async def command(msg):
            self.set.append(msg["value"])
            self.rig.state["levels"]["RFPOWER"] = msg["value"]
            return ""
        self.rig.command = command

        class Sound:
            scene = None

            def listen(self):
                return asyncio.Queue()

            async def leave(self, queue):
                pass

        class Sender:
            state, testing = self.on, set()

            def refusal(self, data):
                return test.word

            def turn_to(self, page):
                test.assertEqual(page, "wspr")

            async def press(self, who, user, data, least):
                test.on["on"], test.least = True, least
                return test.word

            def audio(self, who, data):
                test.air.append((data, test.rig.state["levels"]["RFPOWER"]))

            async def release(self, who=None):
                test.on["on"] = False

        class Config(dict):
            def save(self):
                pass
        quick = {"WSPR": {"120": ftx.Mode("WSPR", 4.0, 0.01, 162, 0, 0.3, 3.0, 1, "", "120", kinds=4)}, "FST4W": beacon.MODES["FST4W"]}
        patch = mock.patch.object(beacon, "MODES", quick)
        patch.start()
        self.addCleanup(patch.stop)
        self.config = Config(wspr={}, tx={"seconds": 180, "powers": {"digi": 100}})
        self.b = beacon.Beacon(self.config, True, self.rig, Sound(), Sender(), asyncio.Event(), lambda user: self.seen, lambda: 0.5, mock.AsyncMock())
        await self.b.receive(True)

    async def asyncTearDown(self):
        await self.b.stop()

    async def do(self, cmd, value=None, call="OE4JHW", grid="JN87dq"):
        return await self.b.command("me", {"cmd": cmd, "value": value}, call, grid)

    async def until(self, what, seconds=12):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end)
            await asyncio.sleep(0.02)

    def test_messages(self):
        self.assertEqual(beacon.read("OE4JHW JN87 37"), {"call": "OE4JHW", "grid": "JN87", "dbm": 37})
        self.assertEqual(beacon.read("PJ4/K1ABC 37"), {"call": "PJ4/K1ABC", "grid": "", "dbm": 37})
        self.assertEqual(beacon.read("<PJ4/K1ABC> FK52UD 37"), {"call": "PJ4/K1ABC", "grid": "FK52ud", "dbm": 37})
        self.assertEqual(beacon.read("<...> FK52UD"), {"call": "", "grid": "FK52ud", "dbm": None})
        for wrong in ("CQ OE4JHW JN87", "HELLO 37", "", "OE4JHW ZZ99 37"):
            self.assertIsNone(beacon.read(wrong), wrong)
        self.assertEqual([beacon.nearest(w) for w in (0.2, 1, 2, 5, 10, 20, 50, 100)], [23, 30, 33, 37, 40, 43, 47, 50])
        self.assertEqual(beacon.message("WSPR", "OE4JHW", "JN87dq", 37, 1), "OE4JHW JN87 37")
        self.assertEqual([beacon.message(m, "OE4JHW/P", "JN87dq", 37, n) for m, n in (("WSPR", 0), ("WSPR", 1), ("FST4W", 1))], ["OE4JHW/P 37", "<OE4JHW/P> JN87DQ 37", "<OE4JHW/P> JN87DQ"])
        self.assertEqual(beacon.message("WSPR", "OE4JHW/P", "JN87", 37, 1), "OE4JHW/P 37")  # the locator is too short for the other form
        self.assertEqual(beacon.parse_wsprd("0002 -20  0.1  14.097100  -1  OE4JHW JN87 37", 14095600), {"db": -20, "dt": 0.1, "freq": 14097100, "drift": -1, "call": "OE4JHW", "grid": "JN87", "dbm": 37})
        for band, khz in beacon.DIAL.items():  # the whole 200 Hz are inside the band of region 1
            if band not in ("4 m", "60 m"):
                self.assertEqual(band_of(int(khz * 1000) + 1400), band)
        self.assertEqual(places.place("wspr", "160 m", 1, "FST4W")[0], 1836800)

    async def test_sends(self):
        """It sends with the power that the message tells, sets the radio back, and then listens."""
        self.assertEqual(await self.do("beacon", True), "")
        self.assertGreater(self.b.state["next"], time.time() + 3)
        await self.until(lambda: self.b.state["sending"])
        self.assertEqual(self.b.state["sending"], "OE4JHW JN87 37")
        await self.until(lambda: not self.b.state["sending"])
        self.assertEqual({p for _, p in self.air}, {0.05})
        self.assertEqual(self.rig.state["levels"]["RFPOWER"], 0.8)
        self.assertEqual(self.least, 5)
        self.assertAlmostEqual(sum(len(d) for d, _ in self.air) / 2 / ftx.RATE, 1.92, delta=0.3)
        self.assertTrue(self.b.state["beacon"])
        self.assertGreater(self.b.state["next"], time.time() + 3)  # at least one period in which it listens
        self.assertFalse([r for r in self.b.rows if r["time"] == self.b._mine])

    async def test_share(self):
        with mock.patch.object(beacon.time, "time", lambda: 1000.0):
            for percent in beacon.PERCENT:
                gaps = [(self.b._coming(percent) - 1000) / 4 for _ in range(3000)]
                self.assertAlmostEqual(100 / (sum(gaps) / len(gaps) + 1), percent, delta=percent * 0.12)
                self.assertGreaterEqual(min(gaps), 1)

    async def test_refused(self):
        self.assertEqual(await self.do("beacon", True, call=""), "ft_call")
        self.assertEqual(await self.do("beacon", True, grid=""), "ws_grid")
        self.word = "tx_band"
        self.assertEqual(await self.do("beacon", True), "tx_band")
        self.word = ""
        await self.do("set", {"mode": "FST4W", "kind": "300"})
        self.assertEqual(await self.do("beacon", True), "ft_long")
        self.assertFalse(self.b.state["beacon"])
        for wrong in ({"mode": "FT8"}, {"percent": 100}, {"watts": 1000}, {"hz": "x"}, 5):
            self.assertEqual(await self.do("set", wrong), "invalid", wrong)
        self.assertEqual(self.config["wspr"]["mode"], "FST4W")

    async def test_ends(self):
        """Nobody looks, nobody has touched anything, or the radio is elsewhere: the beacon is off, also in the middle of a transmission."""
        for why, change in (("ws_alone", lambda: setattr(self, "seen", False)), ("js8_watch", lambda: setattr(self.b, "_touched", time.time() - 3601)), ("ft_moved", lambda: self.rig.state.update(freq=14074000))):
            self.seen = True
            self.rig.state["freq"] = 14095600
            self.assertEqual(await self.do("beacon", True), "")
            self.b._there -= 20
            change()
            await self.until(lambda: not self.b.state["beacon"])
            self.assertEqual((self.b.state["note"], self.b.state["next"]), (why, 0))
        self.rig.state["freq"] = 14095600
        await self.do("beacon", True)
        await self.until(lambda: self.b.state["sending"])
        await self.do("halt")
        await self.until(lambda: not self.b.state["sending"], 1)
        self.assertFalse(self.on["on"])
        self.assertFalse(self.b.state["beacon"])

    async def test_reports(self):
        """What goes to WSPRnet: the same form as from WSJT-X. Never from the simulation, and nothing is lost while it cannot be reached."""
        got, fine = [], [False]

        async def post(request):
            if not fine[0]:
                return web.Response(status=503)
            got.append(dict(await request.post()))
            return web.Response(text="<html>1 out of 1 spot(s) added</html>")
        app = web.Application()
        app.router.add_post("/post/", post)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.addAsyncCleanup(runner.cleanup)
        url = "http://127.0.0.1:%d/post/" % site._server.sockets[0].getsockname()[1]
        row = {"call": "DL1QUV", "grid": "JO31", "dbm": 23, "db": -21, "dt": 0.3, "freq": 14097123, "drift": -1}
        with mock.patch.object(beacon.Net, "URL", url):
            await self.do("set", {"report": True})
            self.b._heard(self.b.mode, 1767268800, 14095600, [dict(row)])
            self.assertFalse(self.b.net.waiting)  # this is the simulation
            self.b.sim = False
            self.b.sender.testing.add("me")
            self.b._heard(self.b.mode, 1767268800, 14095600, [dict(row)])
            self.assertFalse(self.b.net.waiting)  # and this the test mode
            self.b.sender.testing.clear()
            self.b._heard(self.b.mode, 1767268800, 14095600, [dict(row), {**row, "call": "OE4JHW/P"}, {**row, "call": ""}])
            await self.b.net._task
            self.assertEqual((self.b.state["told"]["word"], self.b.state["told"]["waiting"], got), ("ws_net", 1, []))
            fine[0] = True
            self.b._heard(beacon.MODES["FST4W"]["120"], 1767268920, 14095600, [])
            await self.b.net._task
            self.b.sim = True
        self.assertEqual((self.b.state["told"]["word"], self.b.state["told"]["count"], self.b.state["told"]["waiting"]), ("", 1, 0))
        self.assertEqual(got[0], {"function": "wspr", "date": "260101", "time": "1200", "sig": "-21", "dt": "0.3", "drift": "-1", "tqrg": "14.097123", "tcall": "DL1QUV", "tgrid": "JO31", "dbm": "23",
                                  "version": "EasyRIG " + beacon.__version__, "rcall": "OE4JHW", "rgrid": "JN87dq", "rqrg": "14.095600", "mode": "2"})
        self.assertEqual((got[1]["function"], got[1]["mode"], got[1]["tpct"]), ("wsprstat", "3", "0"))

    @unittest.skipUnless(beacon.available(), "needs WSJT-X")
    async def test_real_programs(self):
        """What we send is read by the programs of WSJT-X."""
        mode = ftx.Mode("WSPR", 120.0, 8192 / 12000, 162, 0, 1.0, 114.5, 1, "", "120", kinds=4)
        for mode in (mode, beacon.MODES["FST4W"]["120"]):
            rnd, noise = random.Random(4), None
            noise = [rnd.gauss(0, 900) for _ in range(int(mode.listen * ftx.WORK))]
            for text, hz in (("OE4JHW JN87 37", 1440), ("DL1QUV/P 23", 1540)):
                wave = ftx.sound(await beacon.tones_of(text, mode), mode, hz - 1.5 * mode.spacing, ftx.WORK)
                for i, v in enumerate(wave):
                    noise[ftx.WORK + i] += v * 0.005
            folder = tempfile.mkdtemp()
            try:
                found = await beacon.decode(folder, array.array("h", map(int, noise)), mode, 1767268800, 14095600)
            finally:
                shutil.rmtree(folder)
            self.assertEqual([(f["call"], f["grid"], f["dbm"]) for f in found], [("OE4JHW", "JN87", 37), ("DL1QUV/P", "", 23)])
            for f, hz in zip(found, (1440, 1540)):
                self.assertAlmostEqual(f["freq"], 14095600 + hz, delta=3)
                self.assertAlmostEqual(f["dt"], 0, delta=0.3)


class PactorSpeedTest(unittest.IsolatedAsyncioTestCase):
    """EasyRIG asks for the speed in between, and Pat must not notice."""

    async def asyncSetUp(self):
        self.modem = FakeModem()
        self.addCleanup(self.modem.close)
        self.news, self.lost = [], []
        self.line = pactor.open_line(self.modem.port, 57600)
        self.addCleanup(self.line.close)
        self.bridge = pactor.Bridge(self.line, lambda: self.lost.append(1), lambda **news: self.news.append(news))
        self.fd = os.open(self.bridge.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        self.addCleanup(os.close, self.fd)
        self.bit = 0

    async def read(self, whole=True):
        got = b""
        for _ in range(300):
            await asyncio.sleep(0.01)
            try:
                got += os.read(self.fd, 4096)
            except BlockingIOError:
                pass
            if pactor.unframe(got) if whole else b"cmd:" in got:
                return pactor.unframe(got)
        self.fail(got)

    async def ask(self, channel, text, command=True):
        self.bit ^= 0x80
        os.write(self.fd, pactor.frame(channel, self.bit | command, text))
        answer = await self.read()
        self.assertEqual(answer[0], channel)
        return answer[1:]

    async def start(self):
        os.write(self.fd, b"\r")
        await self.read(False)
        os.write(self.fd, b"JHOST4\r")
        await asyncio.sleep(0.1)

    async def test_between_the_questions(self):
        with mock.patch.object(pactor, "EVERY", 0), mock.patch.object(pactor, "PATIENCE", 0.1):
            await self.start()
            await self.ask(31, b"L")
            self.assertEqual(self.modem.asked, 0)  # nothing before the call
            heard = []
            self.modem.remote = lambda deliver, gone: (deliver(b"\xaa\x00\xaaabc"), heard.append)[1]
            await self.ask(31, b"C OE3XEC")
            await asyncio.sleep(1.3)
            for n in range(20):
                self.assertEqual(await self.ask(31, b"L"), b"\x010 0 0 0 0 4\0")
                self.assertEqual(await self.ask(31, b"block %d" % n, False), b"\0")
            self.assertEqual(await self.ask(31, b"G"), b"\x07\x05\xaa\x00\xaaabc")
            self.assertEqual(heard, [b"block %d" % n for n in range(20)])  # every one once
            self.assertEqual(self.modem.repeated, 0)
            self.assertGreater(self.modem.asked, 40)
            self.assertEqual(self.news[-1], {"pactor": 3, "speed": 4, "steps": 6, "bps": 1186, "way": "tx"})
            # Pat has not understood a block and wants it once more, with questions of ours in between.
            self.modem.waiting = b"only once"
            asked = self.modem.asked
            block = await self.ask(31, b"G")
            await asyncio.sleep(0.1)
            self.assertEqual(self.modem.asked, asked + 2)
            for _ in range(2):
                self.bit ^= 0x80
                self.assertEqual(await self.ask(31, b"G"), block)
            self.assertEqual(block[2:], b"only once")
            # An answer that gets lost: asked again with the same bit, and Pat waits so long.
            self.modem.deaf_for = 2
            self.assertEqual(await self.ask(31, b"last", False), b"\0")
            self.assertEqual(await self.ask(31, b"L"), b"\x010 0 0 0 0 4\0")
            self.assertEqual((heard[-1], self.modem.repeated, self.lost), (b"last", 2, []))
            self.assertEqual(await self.ask(31, b"D"), b"\0")
            await asyncio.sleep(0.1)
            asked = self.modem.asked
            await self.ask(31, b"L")
            self.assertEqual(self.modem.asked, asked)
            self.bridge.stop()

    async def test_old_firmware(self):
        self.modem.status = None
        with mock.patch.object(pactor, "EVERY", 0):
            await self.start()
            await self.ask(31, b"C OE3XEC")
            for _ in range(5):
                await self.ask(31, b"L")
            self.assertEqual((self.news, self.modem.asked, self.modem.repeated), ([], 2, 0))
            self.bridge.stop()

    def test_told(self):
        self.assertIsNone(pactor.told(b"\x08\0\0\0"))  # not connected
        self.assertIsNone(pactor.told(b"\x08"))
        self.assertEqual(pactor.told(b"\0\1\1\0"), {"pactor": 1, "speed": 2, "steps": 2, "bps": 128, "way": "rx"})
        self.assertEqual(pactor.told(b"\0\4\x09\0")["bps"], 5512)
        self.assertEqual(pactor.told(b"\0\4\x0a\0", True)["speed"], 10)
        self.assertEqual(pactor.told(b"\0\2\x63\0")["speed"], 4)


class FakeRig:
    """As much of a transceiver as a modem needs."""

    def __init__(self):
        self.changed, self.readings, self.log, self.locked, self.keyed, self.unkeyed = asyncio.Event(), 0, [], lambda: False, False, 0
        self.state = {"status": "online", "freq": 14205000, "mode": "USB", "width": 2400, "split": False, "ptt": False, "meters": {}, "levels": {"RFPOWER": 1.0}, "vfo": "A", "tx": "A", "other": None}
        self.caps = {"modes": ["USB", "LSB", "PKTUSB", "FM", "PKTFM"], "widths": {"PKTUSB": [500, 2400, 3000]}, "levels": {"RFPOWER": {"min": 0, "max": 1}}, "meters": ["SWR"]}

    def sending(self):
        return [{k: self.state[k] for k in ("freq", "mode", "width")}]

    def connector_allowed(self, band):
        return True

    def tx_freq(self):
        return self.state["freq"]

    async def refresh(self):
        pass

    jack = False

    async def modem_sound(self, on):
        self.jack = on
        self.log.append("jack" if on else "usb")
        return ""

    async def hush(self, on):
        if on != (self.loud is not None):
            self.log.append("hush" if on else "loud")
            self.loud, self.state["levels"]["RFPOWER"] = (self.state["levels"]["RFPOWER"], 0) if on else (None, self.loud)

    loud = None

    async def usb_sound(self):
        self.jack = False

    async def key(self, on):
        self.keyed = self.state["ptt"] = on
        self.log.append(on)

    async def command(self, msg):
        self.log.append(msg)
        if msg["cmd"] == "level":
            self.state["levels"][msg["name"]] = msg["value"]
        elif self.locked():
            return "tx_lent"
        elif msg["cmd"] in ("freq", "mode", "width"):
            self.state[msg["cmd"]] = msg["value"]
        return ""


class PactorTest(unittest.IsolatedAsyncioTestCase):
    def modem(self):
        modem = FakeModem()
        self.addCleanup(modem.close)
        return modem

    def test_settings(self):
        conf = pactor.check_settings({"enabled": True, "model": "ptc2pro", "port": "/dev/ttyUSB0", "level": 4})
        self.assertEqual((conf["level"], conf["baud"], conf["psk"], conf["fsk"]), (3, 57600, 140, 60))  # a PTC-II knows no PACTOR 4
        self.assertEqual(pactor.check_settings({"model": "dr9400", "level": 4})["level"], 4)
        self.assertEqual(pactor.script(conf), "MYLevel 3\nPSKAmpl 140\nFSKAmpl 60\n")
        for bad in ({"model": "kam"}, {"psk": 9999}, {"baud": 1}, {"level": 7}, {"port": "x\ny"}, {"psk": "a"}):
            with self.assertRaises(ValueError, msg=bad):
                pactor.check_settings(bad)

    def test_frame(self):
        self.assertEqual(pactor._crc(b"123456789"), 0x906E)  # the check value of CRC-16/X-25
        self.assertEqual(pactor.frame(31, 0xAA, b"G")[:6], b"\xaa\xaa\x1f\xaa\0\0")

    async def test_which_modem(self):
        modem = self.modem()
        found = await pactor.probe(modem.port, 9600)
        self.assertEqual(found["name"], "SCS PTC-IIpro")
        self.assertIn("PACTOR-III LICENSE: OK", found["text"])
        self.assertFalse([c for c in modem.commands + modem.heard if c.upper().startswith(("C ", "CONNECT"))])
        with self.assertRaises(NoDevice) as caught:
            await pactor.probe("/dev/ttyNOTHING", 9600)
        self.assertEqual(str(caught.exception), "cable")

    async def test_automatic_baud_rate(self):
        """Just switched on: the first thing the modem hears has to be ENTER, or it takes a wrong baud rate and stays silent."""
        for ask in (lambda port: pactor.probe(port, 115200), lambda port: pactor.silence(port, 115200)):
            modem = FakeModem(fresh=True)
            self.addCleanup(modem.close)
            self.assertTrue(await ask(modem.port))
            self.assertFalse(modem.deaf)

    async def test_dr9400(self):
        """At USB it only understands 2 Mbaud, and it calls itself a PTC-IIpro."""
        modem = FakeModem(only=2_000_000)
        self.addCleanup(modem.close)
        self.assertEqual((await pactor.probe(modem.port, 115200))["baud"], 2_000_000)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        port = folder / "usb-SCS_SCS_PXdragon_9400_BG001N58-if00-port0"
        port.symlink_to(modem.port)
        begun = time.monotonic()
        found = await pactor.probe(str(port), 115200)
        self.assertEqual((found["baud"], found["name"]), (2_000_000, "PXdragon DR-9400"))
        self.assertLess(time.monotonic() - begun, 5)
        self.assertEqual(found["net"], {"lan": "192.168.0.148", "wlan": "192.168.0.82"})
        self.assertEqual(pactor.check_settings({"model": "dr9400"})["baud"], 2_000_000)

    async def test_far_away(self):
        """Over the network: the same answers, also with a telnet server in between, and only one caller at a time."""
        for good in ("192.168.1.7:3000", "pxdragon-wlan:3000", "bt:aa:bb:cc:dd:ee:ff"):
            self.assertTrue(pactor.remote(pactor.check_settings({"port": good})["port"]))
        self.assertEqual(pactor.check_settings({"port": "bt:aa:bb:cc:dd:ee:ff"})["port"], "bt:AA:BB:CC:DD:EE:FF")
        for bad in ("bt:1", "bt:aa:bb:cc:dd:ee:ff:00", "x:0", "x:99999", "x"):
            with self.assertRaises(ValueError, msg=bad):
                pactor.check_settings({"port": bad})
        for telnet in (False, True):
            modem = self.modem()
            far = Network(modem, telnet)
            self.addCleanup(far.close)
            self.assertEqual((await pactor.probe(far.port, 57600))["name"], "SCS PTC-IIpro")
            modem.host = modem.linked = True
            self.assertTrue(await pactor.silence(far.port, 57600))
            self.assertFalse(modem.host or modem.linked)
            shell = await pactor.terminal(far.port, 57600)
            await shell.write(b"BAD\xff\r")
            said = b""
            while b"UNKNOWN COMMAND" not in said:
                said += await asyncio.wait_for(shell.read(), 5)
            self.assertNotIn(b"\xff", said)
            self.assertEqual(shell.signals(), {})
            await shell.close()
            self.assertEqual(far.doubled, int(telnet))
        far.dead = True
        with mock.patch.object(pactor.time, "sleep"), self.assertRaises(NoDevice) as caught:
            await pactor.probe(far.port, 57600)
        self.assertEqual(str(caught.exception), "busy")
        far.close()
        with self.assertRaises(NoDevice) as caught:
            await pactor.probe("127.0.0.1:9", 57600)
        self.assertEqual(str(caught.exception), "net")

    async def test_over_bluetooth(self):
        modem = self.modem()
        far = Network(modem)
        self.addCleanup(far.close)
        host, port = far.port.split(":")
        with mock.patch.object(bluetooth, "dial", lambda address: socket.create_connection((host, int(port)))):
            self.assertEqual((await pactor.probe("bt:AA:BB:CC:DD:EE:FF", 57600))["name"], "SCS PTC-IIpro")
            with mock.patch.dict(bluetooth.NAMES, {"AA:BB:CC:DD:EE:FF": "SCS PXdragon 9400 on BT-USB"}):
                self.assertEqual((await pactor.probe("bt:AA:BB:CC:DD:EE:FF", 57600))["name"], "PXdragon DR-9400")

    async def test_modem_left_in_hostmode(self):
        modem = self.modem()
        modem.host = True
        self.assertEqual((await pactor.probe(modem.port, 115200))["name"], "SCS PTC-IIpro")
        self.assertFalse(modem.host)

    async def test_after_a_crash(self):
        """The modem was left in the middle of a connection, in hostmode."""
        modem, folder = self.modem(), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        modem.host = modem.linked = True
        pactor.remember(folder, {"port": modem.port, "baud": 57600})
        await pactor.recover(folder)
        self.assertEqual((modem.host, modem.linked, list(folder.iterdir())), (False, False, []))


class PrefsTest(unittest.TestCase):
    def test_devices(self):
        pc, phone = "aaaaaaaa1", "bbbbbbbb2"
        kept = prefs.change(prefs.EMPTY, {"device": pc, "common": {"theme": "light"}, "own": {"mic": "0.3", "comp": "1"}}, 100)
        self.assertEqual(prefs.show(kept, pc), {"common": {"theme": "light"}, "own": {"mic": "0.3", "comp": "1"}, "known": True, "any": True})
        self.assertEqual((prefs.show(kept, phone)["own"], prefs.show(kept, phone)["known"]), ({"mic": "0.3", "comp": "1"}, False))  # begins like the last one
        kept = prefs.change(kept, {"device": phone, "own": {"mic": "0.8"}}, 200)
        self.assertEqual([prefs.show(kept, d)["own"] for d in (pc, phone)], [{"mic": "0.3", "comp": "1"}, {"mic": "0.8", "comp": "1"}])
        self.assertEqual(prefs.show(kept, "cccccccc3")["own"]["mic"], "0.8")
        self.assertEqual(prefs.change(kept, {"device": pc, "common": {"theme": None}})["common"], {})
        self.assertEqual(prefs.check(json.loads(json.dumps(kept))), kept)
        for n in range(30):
            kept = prefs.change(kept, {"device": "dddddddd%d" % n, "own": {"mic": "1"}}, 300 + n)
        self.assertEqual(len(kept["devices"]), prefs.DEVICES)
        for bad in ({}, {"device": "x"}, {"device": pc, "own": {"mic": 1}}, {"device": pc, "own": {"a b": "1"}}, {"device": pc, "common": {"x": "y" * 3000}}, {"device": pc, "common": {"k%d" % i: "" for i in range(200)}}):
            with self.assertRaises(ValueError):
                prefs.change(kept, bad)
        self.assertEqual(prefs.EMPTY, {"common": {}, "devices": {}})


class TasksTest(unittest.IsolatedAsyncioTestCase):
    async def test_program_with_unread_output(self):
        """Process.wait() of Python 3.11 never returns here."""
        for size in (10, 400_000):
            proc = await asyncio.create_subprocess_exec(sys.executable, "-c", "import sys, time\nsys.stdout.write('x' * %d)\nsys.stdout.flush()\ntime.sleep(60)" % size, stdout=asyncio.subprocess.PIPE)
            await asyncio.sleep(0.6)
            with self.assertRaises(asyncio.TimeoutError):
                await over(proc, 0.1)
            begun = time.monotonic()
            await gone(proc)
            await gone(proc)
            self.assertLess(time.monotonic() - begun, 2)
            self.assertIsNotNone(proc.returncode)
        await gone(None)

    async def test_task_that_never_ends(self):
        free = asyncio.Event()

        async def stubborn():
            while not free.is_set():
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.sleep(60)
        task = asyncio.ensure_future(stubborn())
        await asyncio.sleep(0)
        with mock.patch("easyrig.tasks.LONGEST", 0.8), self.assertLogs("easyrig.tasks", "ERROR") as logs:
            await end(task, None)
            self.assertIn("stubborn", logs.output[0])
            self.assertFalse(await within(asyncio.sleep(9), 0.1, "sleeping"))
        self.assertTrue(await within(asyncio.sleep(0), 1, "sleeping"))
        free.set()
        await end(task)


class DiaryTest(unittest.IsolatedAsyncioTestCase):
    async def test_file_and_watch(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        root, before, level = logging.getLogger(), list(logging.getLogger().handlers), logging.getLogger().level
        root.setLevel(logging.INFO)
        self.addCleanup(root.setLevel, level)
        diary.begin(folder)
        mine = [h for h in root.handlers if h not in before]
        self.addCleanup(lambda: [(root.removeHandler(h), h.close()) for h in mine])
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd, mock.patch.object(diary, "STUCK", 0.5):
            systemd.bind(str(folder / "notify"))
            systemd.settimeout(3)
            with mock.patch.dict("os.environ", {"NOTIFY_SOCKET": str(folder / "notify")}):
                watch = asyncio.ensure_future(diary.Watch().beat())
                await asyncio.sleep(0.2)
                self.assertEqual(systemd.recv(100), b"WATCHDOG=1")
                time.sleep(3)  # the server hangs right here
                await asyncio.sleep(1.2)
                watch.cancel()
                await asyncio.gather(watch, return_exceptions=True)
        text = diary.read(folder).decode()
        self.assertIn("stuck here", text)
        self.assertIn("the server hangs right here", text)  # and says where
        self.assertIn("did not answer for", text)


class BluetoothTest(unittest.IsolatedAsyncioTestCase):
    def test_messages(self):
        """What goes over D-Bus comes back the same, with all the gaps between the parts."""
        kind = "a{oa{sa{sv}}}"
        thing = {"/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": ("b", True), "Alias": ("s", "Büro"), "UUIDs": ("as", ["a", "bcd"]), "RSSI": ("n", -48), "Big": ("t", 1 << 40), "Two": ("(yu)", (7, 9)), "None": ("ai", [])}}}
        out = bytearray()
        for part, value in ((kind, thing), ("y", 5), ("g", "a{sv}"), ("d", 0.5)):
            bluetooth.put(out, part, value)
        got = bluetooth.Reader(bytes(out))
        self.assertEqual(got.get(kind), {"/org/bluez/hci0": {"org.bluez.Adapter1": {k: v for k, (_, v) in thing["/org/bluez/hci0"]["org.bluez.Adapter1"].items()}}})
        self.assertEqual((got.get("y"), got.get("g"), got.get("d")), (5, "a{sv}", 0.5))
        self.assertEqual(bluetooth.split("sa{sv}(ia(yv))aas"), ["s", "a{sv}", "(ia(yv))", "aas"])
        with self.assertRaises(ValueError):
            bluetooth.Reader(b"\x05\0\0\0ab").get("s")

    def test_channel_of_the_serial_line(self):
        self.assertEqual(bluetooth.channels(bytes.fromhex("35133511090004350c350319010035051900030803")), [3])
        self.assertEqual(bluetooth.channels(bytes.fromhex("3500")), [])

    async def test_searching_and_pairing(self):
        air = bluetooth.Bluetooth(True)
        with mock.patch.object(bluetooth.asyncio, "sleep", lambda s, real=asyncio.sleep: real(0.01)):
            self.assertEqual(air.info()["devices"], [])
            await air.seek()
            await asyncio.sleep(0)
            self.assertTrue(air.info()["seeking"])
            self.assertEqual([d["modem"] for d in air.info()["devices"]], [True, False])  # the modem first
            which = air.info()["devices"][0]["id"]
            await air.pair("nonsense")
            self.assertEqual(air.info()["busy"], "")
            await air.pair(which)
            self.assertEqual(air.info()["busy"], which)
            await asyncio.gather(*air._tasks.values())
        self.assertEqual((air.info()["paired"], air.info()["busy"]), (which, ""))
        await air.forget(which)
        self.assertFalse(any(d["paired"] for d in air.info()["devices"]))
        await air.close()

    async def test_questions(self):
        """Only the device that somebody is pairing here gets an answer."""
        air = bluetooth.Bluetooth()
        air._adapter, mine = "/org/bluez/hci0", "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"
        with self.assertRaises(bluetooth.BusError):
            await air._agent("RequestAuthorization", [mine])
        air.state["busy"] = "AA:BB:CC:DD:EE:FF"
        with self.assertRaises(bluetooth.BusError):
            await air._agent("RequestPinCode", ["/org/bluez/hci0/dev_11_22_33_44_55_66"])
        for member, args, kind, value, good in (("RequestPinCode", [mine], "pin", "1234", ("s", ("1234",))), ("RequestPasskey", [mine], "pin", "0042", ("u", (42,))), ("RequestConfirmation", [mine, 42], "same", True, ("", ())),
                                                ("RequestConfirmation", [mine, 42], "same", False, None), ("RequestPinCode", [mine], "pin", "", None)):
            asked = asyncio.ensure_future(air._agent(member, args))
            await asyncio.sleep(0.01)
            self.assertEqual(air.state["ask"]["kind"], kind)
            air.reply(value)
            if good:
                self.assertEqual(await asked, good)
            else:
                with self.assertRaises(bluetooth.BusError):
                    await asked
            self.assertIsNone(air.state["ask"])

    async def test_why_pairing_failed(self):
        """An adapter that only pairs together with its serial line, and what the page is told otherwise."""
        which = "AA:BB:CC:DD:EE:FF"
        for name, opens, refused, wanted in (("AuthenticationFailed", False, False, ("btpin", "")), ("ConnectionAttemptFailed", False, False, ("btaway", "")), ("Failed", False, False, ("btpair", "")),
                                             ("AuthenticationFailed", True, False, ("", which)), ("AuthenticationCanceled", True, True, ("", "")), ("AlreadyExists", False, False, ("", which))):
            air, tried = bluetooth.Bluetooth(), []

            async def call(path, interface, member, *args, **more):
                if member == "Pair":
                    air._refused = refused
                    raise bluetooth.BusError("org.bluez.Error." + name, "Page Timeout")
            air._bus, air._adapter = types.SimpleNamespace(call=call, close=lambda: None), "/org/bluez/hci0"
            air._things = {"/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": True}}}

            def dial(address):
                tried.append(address)
                if not opens:
                    raise NoDevice("bt")
                return mock.Mock()
            with mock.patch.object(bluetooth, "dial", dial):
                await air.pair(which)
                await air._tasks["pair"]
            self.assertEqual((air.state["error"], air.state["paired"]), wanted, name)
            self.assertEqual(air.state["detail"], "%s Page Timeout" % name if wanted[0] else "")
            self.assertEqual(bool(tried), not refused and name != "AlreadyExists")
            self.assertEqual(air.state["busy"], "")

    async def test_without_bluetooth(self):
        air = bluetooth.Bluetooth()
        with mock.patch.dict("os.environ", {"DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nonexistent"}):
            await air.seek()
        self.assertEqual(air.info()["problem"], "btno")


class LevelsTest(unittest.IsolatedAsyncioTestCase):
    """The levels of the PACTOR modem, and the test signal to set them by."""

    async def asyncSetUp(self):
        self.dir, self.modem, self.rig = Path(tempfile.mkdtemp()), FakeModem(), FakeRig()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(self.modem.close)
        self.rig.state["freq"] = 14103500
        self.modem.key = lambda on: self.rig.state.update(ptt=on)
        self.config = Config(self.dir)
        self.config["tx"].update(enabled=True, powers=dict.fromkeys(tx.KINDS, 50))
        self.config["station"]["iaru"] = 1
        self.tx = tx.Transmitter(self.config, False, self.rig, mock.Mock(state={"enabled": False, "moving": False}), mock.Mock(device="none"), asyncio.Event())
        conf = pactor.check_settings({"model": "dr9400", "port": self.modem.port, "baud": 57600})
        self.modem.level.update(FSKA=77)
        self.levels = ptlevel.Levels(conf, self.dir, "OE4JHW/P", self.rig, self.tx, lambda state: None)
        await self.levels.open()
        self.addAsyncCleanup(self.levels.close)

    async def wait(self, check, most=5):
        until = time.monotonic() + most
        while not check():
            self.assertLess(time.monotonic(), until, self.levels.state)
            await asyncio.sleep(0.02)

    async def test_values(self):
        self.assertEqual([self.levels.state[k] for k in ("fsk", "psk", "low", "high")], [77, 140, 30, 6000])  # what the modem says, not the settings
        await self.levels.set("psk", 250)
        self.assertEqual((self.modem.level["PSKA"], self.levels.state["psk"], self.levels.state["error"]), (250, 250, ""))
        await self.levels.set("psk", 5000)  # this modem takes less
        self.assertEqual((self.levels.state["psk"], self.levels.state["error"]), (2000, "pt_value"))
        self.assertEqual([pactor.limits(m) for m in ("ptc2", "ptc3usb", "dr7800")], [(10, 1000), (30, 3000), (30, 6000)])

    async def test_signal(self):
        await self.levels.tune("psk")
        await self.wait(lambda: self.rig.state["ptt"])
        self.assertEqual((self.modem.sent, self.rig.jack, self.rig.state["mode"], self.tx.lent()), ("3", True, "PKTUSB", True))
        self.assertIn("MYcall OE4JHW", self.modem.heard)
        self.assertTrue((self.dir / "pactor-active").exists())
        self.assertEqual(self.rig.state["levels"]["RFPOWER"], 0.5)
        await self.levels.set("psk", 200)  # while it sends
        self.assertEqual((self.modem.level["PSKA"], self.modem.sent, self.levels.state["error"]), (200, "3", ""))
        await self.levels.stop()
        self.assertEqual((self.modem.sent, self.rig.jack, self.tx.lent(), self.levels.state["tune"], self.levels.state["error"]), ("", False, False, "", ""))
        self.assertFalse((self.dir / "pactor-active").exists())
        with mock.patch.object(ptlevel, "LONGEST", 0.5):
            await self.levels.tune("fsk")
            self.assertEqual(self.levels.state["tune"], "fsk")
            await self.wait(lambda: not self.levels.state["tune"])  # by itself
        self.assertEqual((self.modem.sent, self.rig.state["ptt"], self.rig.jack, self.levels.state["error"]), ("", False, False, ""))
        await self.levels.tune("fsk")
        await self.wait(lambda: self.rig.state["ptt"])
        await self.levels.close()  # the page is gone
        self.assertEqual((self.modem.sent, self.rig.state["ptt"], self.rig.jack), ("", False, False))

    async def test_protections(self):
        self.rig.state["freq"] = 14349000  # one side of the signal would be outside of the band
        await self.levels.tune("fsk")
        self.assertEqual((self.levels.state["error"], self.modem.sent, self.rig.jack), ("tx_band", "", False))
        self.rig.state["freq"] = 14103500
        await self.levels.tune("fsk")
        await self.wait(lambda: self.rig.state["ptt"])
        for _ in range(4):
            self.rig.state["meters"] = {"SWR": 5.0}
            self.rig.readings += 1
            await asyncio.sleep(0.1)
        await self.wait(lambda: not self.levels.state["tune"])
        self.assertEqual((self.levels.state["error"], self.modem.sent, self.rig.state["ptt"], self.rig.jack), ("stop_swr", "", False, False))
        await self.levels.tune("fsk")
        self.assertEqual((self.levels.state["error"], self.modem.sent), ("tx_locked", ""))
        self.tx._put(stop=None)
        self.modem.key = lambda on: None  # no PTT cable
        with mock.patch.object(ptlevel, "DEAF", 0.3):
            await self.levels.tune("psk")
            await self.wait(lambda: not self.levels.state["tune"])
        self.assertEqual((self.levels.state["error"], self.modem.sent, self.tx.lent()), ("pt_key", "", False))


class ReachTest(unittest.IsolatedAsyncioTestCase):
    HOME, WHEN = (47.7, 16.4), time.struct_time((2026, 12, 28, 18, 40, 0, 0, 362, 0))
    SAMPLE = """  18.0  7.2  3.6  7.1 14.1  0.0  0.0  0.0  0.0  0.0  0.0  0.0  0.0 FREQ
       -152 -146 -154   -    -    -    -    -    -    -    -    -  N DBW
         57   60   55  -12   -    -    -    -    -    -    -    -  SNR
       0.92 0.98 0.87 0.00   -    -    -    -    -    -    -    -  REL
"""

    def test_way_and_spots(self):
        self.assertEqual(reach.way((47.7, 16.4), (40, -74)), (6877, 300))
        self.assertEqual([round(reach.spots_then(time.struct_time((y, 1, 15, 0, 0, 0, 0, 15, 0)))) for y in (2020, 2027, 2028, 2040)], [81, 81, 58, 17])

    def test_cards(self):
        """Columns count, the program is older than the free format."""
        lines = reach.cards(self.HOME, [((-33.9, -151.2), 36, [3.6, 14.1])], 80, 80.9, self.WHEN).splitlines()
        self.assertIn("TIME         18   18    1    1", lines)
        self.assertIn("CIRCUIT   47.70N    16.40E    33.90S   151.20W  S     0", lines)
        self.assertIn("ANTENNA       1    1    2   30     0.000[default/isotrope     ]  0.0    0.0800", lines)
        self.assertIn("FREQUENCY  3.6014.10" + " 0.00" * 9, lines)
        midnight = reach.cards(self.HOME, [], 80, 80.9, time.struct_time((2027, 1, 1, 0, 5, 0, 0, 1, 0))).splitlines()
        self.assertIn("TIME         24   24    1    1", midnight)
        self.assertEqual(reach.results(self.SAMPLE), [[(98, 60), (87, 55), (0, -12)] + [None] * 8])

    async def test_rate(self):
        folder, calls = Path(tempfile.mkdtemp()), []
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "bin").mkdir()
        (folder / "share" / "voacapl" / "itshfbc").mkdir(parents=True)
        (folder / "bin" / "voacapl").write_text("")
        r = reach.Reach()
        r._spots = (time.monotonic(), {"2026-12": 80.0})

        async def run(tool, text):
            calls.append(text)
            return reach.results(self.SAMPLE) * text.count("EXECUTE")
        r._run = run
        rows = [((50, 8.6), 3600, 36), ((50, 8.6), 7100, 36), ((50, 8.6), 14100, 36), (None, 3600, 36), ((47.71, 16.41), 3600, 36), ((50, 8.6), 144800, 36), ((40, -74), 3600, 32)]
        with mock.patch.dict("os.environ", {"EASYRIG_VOACAP": str(folder)}):
            self.assertEqual(await r.rate(self.HOME, rows, 80, self.WHEN), [(98, 60), (87, 55), (0, -12), None, None, None, (98, 60)])
            await r.rate(self.HOME, rows, 80, self.WHEN)
            self.assertEqual(len(calls), 1)  # known for this hour
            await r.rate(self.HOME, rows, 50, self.WHEN)
            self.assertEqual(len(calls), 2)
        with mock.patch.dict("os.environ", {"EASYRIG_VOACAP": "/nonexistent"}):
            self.assertIsNone(await r.rate(self.HOME, rows, 80, self.WHEN))

    @unittest.skipUnless(reach.program(), "without VOACAP")
    async def test_real_program(self):
        r = reach.Reach()
        r._spots = (time.monotonic(), {"2026-12": 80.0})
        places = [((50 - n % 40, n - 90.0), 1800 + 100 * (n % 250), 36) for n in range(300)]
        near, far, *rest = await r.rate(self.HOME, [((50, 8.6), 3600, 36), ((50, 8.6), 28100, 36), *places], 80, self.WHEN)
        self.assertGreater(near[0], 80)  # 80 m in the evening
        self.assertEqual(far[0], 0)  # 10 m at night
        self.assertFalse([v for v in rest if v is None or not 0 <= v[0] <= 100])


class VoiceTest(unittest.IsolatedAsyncioTestCase):
    """No syllable of somebody speaking may be lost when the radio is switched."""
    def block(self, loud, count=audio.CHUNK):
        return array.array("h", [loud] * count).tobytes()

    async def asyncSetUp(self):
        self.dir = Path(tempfile.mkdtemp())
        program = self.dir / "aplay"  # takes everything and writes it down
        program.write_text("#!/bin/sh\nexec cat > %s\n" % (self.dir / "sound"))
        program.chmod(0o755)
        patch = mock.patch.dict("os.environ", {"PATH": "%s:%s" % (self.dir, os.environ["PATH"])})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def sound(self):
        return array.array("h", (self.dir / "sound").read_bytes())

    async def test_waits_for_the_radio_and_for_the_end(self):
        voice = audio.Voice(False, "x")
        await voice.start()
        for loud in (9000, 9100, 9200):
            voice.put(self.block(loud))
        await asyncio.sleep(0.15)
        self.assertEqual(set(self.sound()), {0})  # the radio does not transmit yet
        self.assertGreater(voice.rest(), 0.1)
        voice.open()
        began = time.monotonic()
        while voice.rest():
            self.assertLess(time.monotonic() - began, 1)
            await asyncio.sleep(0.01)
        heard = self.sound()
        self.assertEqual([heard.count(v) for v in (9000, 9100, 9200)], [audio.CHUNK] * 3)
        self.assertEqual([v for v in dict.fromkeys(heard) if v], [9000, 9100, 9200])
        self.assertGreater(time.monotonic() - began, 0.12)
        await asyncio.sleep(0.05)
        self.assertEqual(voice.rest(), 0)  # the silence that follows does not count
        await voice.stop()

    async def test_catches_up_in_the_pauses(self):
        voice = audio.Voice(True, "x")
        voice.sim = False
        voice.open()
        for loud in (9000, 20, 20, 20, 9100):
            voice.put(self.block(loud))
        said = [array.array("h", voice._next())[0] for _ in range(4)]
        self.assertEqual(said, [0, 9000, 9100, 0])

    async def test_letting_go_plays_the_rest_but_stop_does_not_wait(self):
        config = Config(self.dir / "data")
        config["tx"].update(enabled=True)
        for who, least, most in (("me", 0.15, 1.0), (None, 0, 0.12)):
            sender = tx.Transmitter(config, False, FakeRig(), QUIET, types.SimpleNamespace(device="x"), asyncio.Event())
            voice = audio.Voice(False, "x")
            await voice.start()
            voice.open()
            sender._who, sender._output = "me", voice
            sender.state["on"] = True
            for _ in range(5):
                sender.audio("me", self.block(9000))
            began = time.monotonic()
            await sender.release(who)
            self.assertFalse(sender.state["on"])
            self.assertTrue(least <= time.monotonic() - began <= most, time.monotonic() - began)
            self.assertEqual(self.sound().count(9000) == 5 * audio.CHUNK, who == "me")


class WinlinkTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.config = Config(self.dir)
        self.config["station"].update(call="OE1ABC/P", locator="JN88ee")
        self.config["winlink"]["password"] = "Secret"
        program = self.dir / "pat" / ("pat-" + pat.VERSION)
        program.parent.mkdir()
        program.write_text("#!%s\n%s" % (sys.executable, (Path(__file__).parent / "fake_pat.py").read_text()))
        program.chmod(0o755)
        self.rig = FakeRig()
        self.tx = tx.Transmitter(self.config, False, self.rig, QUIET, types.SimpleNamespace(device=""), self.rig.changed)
        self.desk = types.SimpleNamespace(rig=self.rig, tx=self.tx, antenna=QUIET, people={1: ("token", "admin")}, audio=audio.AudioHub(True))
        self.wl = winlink.Winlink(self.config, self.config, False, self.desk, "admin")

    async def asyncTearDown(self):
        await self.wl.close()
        shutil.rmtree(self.dir, True)

    async def session(self, kind="good"):
        with mock.patch.dict("os.environ", {"FAKE_PAT": kind}):
            self.wl.connect("telnet")
            await asyncio.wait_for(asyncio.shield(self.wl._task), 30)
        return self.wl.state["phase"], self.wl.state["error"]

    async def test_mail_goes_and_comes(self):
        self.wl.write({"to": "DL1XYZ", "subject": "Hi", "text": "x", "level": "P"}, [])
        self.assertEqual(await self.session(), ("done", ""))
        self.assertEqual((self.wl.state["sent"], self.wl.state["received"]), (1, 1))
        self.assertIn(("l_sent", "out"), [(line["key"], line["text"]) for line in self.wl.state["log"]])
        box = self.wl.box()
        self.assertEqual((len(box.list("out")), len(box.list("sent"))), (0, 1))
        got = box.read("in", "ABCDEFGHIJKL")
        self.assertEqual((got.content()["subject"], got.content()["from"], got.text(), got.unread, got.files), ("Grüße", "max@example.org", "Hallo ü", True, [("Bär.txt", b"\0\1\2")]))
        seen = json.loads((self.dir / "winlink" / "mail" / "seen.json").read_text())
        self.assertEqual((seen["config"]["mycall"], seen["config"]["secure_login_password"], seen["config"]["locator"], seen["mode"]), ("OE1ABC", "Secret", "JN88ee", "0o600"))
        self.assertTrue(seen["config"]["http_addr"].startswith("127.0.0.1:"))
        self.assertEqual(list((self.dir / "winlink").glob("run-*")), [])  # with the password in it

    async def test_what_can_go_wrong(self):
        self.assertEqual(await self.session("login"), ("failed", "wl_login"))
        self.assertEqual(await self.session("refused"), ("failed", "wl_net"))
        self.assertIn("refused", self.wl.state["detail"])
        self.assertEqual((await self.session("crash"))[0], "failed")
        with mock.patch.object(winlink, "SILENCE", 1):
            self.assertEqual(await self.session("silent"), ("failed", "wl_silent"))
        self.config["station"]["locator"] = "JN88"
        with self.assertRaises(mailbox.MailError):
            self.wl.connect("telnet")

    async def test_stop_and_questions(self):
        running = asyncio.ensure_future(self.session("silent"))
        while self.wl.state["phase"] != "dial":
            await asyncio.sleep(0.02)
        for forbidden in (lambda: self.wl.connect("telnet"), lambda: self.wl.save_account({"call": "OE2XYZ"}), lambda: self.wl.move([{"box": "out", "mid": "A"}], "trash")):
            with self.assertRaises(mailbox.MailError) as caught:
                forbidden()
            self.assertEqual(str(caught.exception), "wl_wait")
        await self.wl.disconnect()
        self.assertEqual(await running, ("failed", "stopped"))
        for answer, result in (("confirmed", "done"), ("abort", "failed")):
            running = asyncio.ensure_future(self.session("new"))
            while not self.wl.state["ask"]:
                await asyncio.sleep(0.02)
            self.assertEqual(self.wl.state["ask"]["kind"], "new")
            await self.wl.answer("wrong", "confirmed")
            await self.wl.answer("7", answer)
            self.assertEqual((await running)[0], result)

    async def test_account(self):
        self.wl.save_account({"call": "", "password": ""})
        self.assertTrue(self.config["winlink"]["password"])
        self.wl.save_account({"call": "oe2xyz", "password": ""})
        self.assertEqual((self.wl.call, self.config["winlink"]["password"]), ("OE2XYZ", ""))  # it was for the other callsign
        for bad in ({"call": "../x"}, {"call": "OE1ABC/P"}, {"password": "a\nb"}):
            with self.assertRaises(mailbox.MailError):
                self.wl.save_account(bad)

    async def test_profiles(self):
        self.wl.write({"to": "DL1XYZ", "subject": "Mine", "text": "x"}, [])
        self.wl.add_folder("Notfunk")
        self.wl.save_contacts([{"name": "Eva", "address": "OE2EVA"}])
        second = self.wl.save_account({"id": "", "call": "oeh41", "name": "Rotes Kreuz", "password": "Other"})["id"]
        self.assertEqual((self.wl.call, self.config["winlink"]["password"]), ("OE1ABC", "Secret"))  # a new one is not used yet
        for bad, word in (({"id": "", "call": "OEH41"}, "wl_twice"), ({"id": "", "call": ""}, "wl_twice"), ({"id": second, "call": "OE1ABC"}, "wl_twice"), ({"call": "OEH41"}, "wl_twice"), ({"id": "p99", "call": "OE3AAA"}, "invalid")):
            with self.assertRaises(mailbox.MailError) as caught:
                self.wl.save_account(bad)
            self.assertEqual(str(caught.exception), word)
        self.wl.switch(second)
        info = self.wl.info()
        self.assertEqual((info["call"], info["folders"], info["contacts"], info["counts"]["out"], info["stations"]), ("OEH41", [], [], [0, 0], {}))
        with self.assertRaises(mailbox.MailError) as caught:
            self.wl.write({"to": "DL1XYZ", "subject": "Wrong", "text": "x", "profile": "p0"}, [])  # written while the other one was in use
        self.assertEqual(str(caught.exception), "wl_profile")
        self.wl.write({"to": "OE1ABC", "subject": "Theirs", "text": "x", "profile": second}, [])
        self.assertEqual(await self.session(), ("done", ""))
        seen = json.loads((self.dir / "winlink" / "mail" / "seen.json").read_text())
        self.assertEqual((seen["config"]["mycall"], seen["config"]["secure_login_password"]), ("OEH41", "Other"))
        self.assertEqual([(p["call"], p["active"], p["unread"]) for p in self.wl.list_profiles()], [("OE1ABC", False, 0), ("OEH41", True, 1)])
        self.assertTrue((self.dir / "winlink" / "mail" / "OEH41" / "in" / "ABCDEFGHIJKL.b2f").exists())
        folder = self.wl.add_folder("Lage")["id"]
        self.wl.move([{"box": "in", "mid": "ABCDEFGHIJKL"}], folder)
        self.wl.switch("p0")
        self.assertEqual((self.wl.state["phase"], self.wl.state["log"], len(self.wl.box().list("in")), len(self.wl.box().list("out")), len(self.wl.box().list("sent"))), ("idle", [], 0, 1, 0))
        self.assertEqual(([f["name"] for f in self.config["winlink"]["folders"]], self.wl.box().own), (["Notfunk"], [self.config["winlink"]["folders"][0]["id"]]))
        again = winlink.Winlink(Config(self.dir), self.config, False, self.desk, "admin")  # after a restart
        self.assertEqual([p["call"] for p in again.list_profiles()], ["OE1ABC", "OEH41"])
        self.wl.drop_profile(second)
        self.assertEqual([p["call"] for p in self.wl.list_profiles()], ["OE1ABC"])
        self.wl.switch(self.wl.save_account({"id": "", "call": "OEH41"})["id"])
        self.assertEqual([r["mid"] for r in self.wl.box().list("archive")], ["ABCDEFGHIJKL"])  # nothing is lost
        self.assertEqual(self.config["winlink"]["password"], "")

    async def test_own_frequencies(self):
        new = self.wl.save_frequency("pactor", {"name": " Nacht  80 m ", "grid": "jn78SB", "station": {"call": "oe3xec", "khz": "3608.5"}})
        self.wl.save_frequency("packet", {"station": {"call": "OE1XIK-10", "khz": 144825}})
        self.assertEqual([(r["name"], r["call"], r["grid"], r["km"] > 50) for r in self.wl.own_frequencies("pactor")], [("Nacht 80 m", "OE3XEC", "JN78sb", True)])
        self.assertEqual(self.wl.own_frequencies("packet")[0]["km"], None)
        self.wl.save_frequency("pactor", {"id": new["id"], "name": "Neu", "station": {"call": "oe3xec", "khz": 3600}})
        self.assertEqual([(r["id"], r["name"], r["khz"]) for r in self.wl.own_frequencies("pactor")], [(new["id"], "Neu", 3600.0)])
        for modem, bad, word in (("telnet", {}, "invalid"), ("pactor", {"grid": "x"}, "locator"), ("pactor", {"station": {"call": "OE3XEC", "khz": 145000}}, "wl_channel")):
            with self.assertRaises(mailbox.MailError) as caught:
                self.wl.save_frequency(modem, bad)
            self.assertEqual(str(caught.exception), word)
        self.wl.drop_frequency(new["id"])
        self.assertEqual(self.wl.own_frequencies("pactor"), [])

    async def by_radio(self, kind, station=None, then=None, far=None):
        """A connection with PACTOR; the modem is asked for its prompt before and after it. far: a modem in the network."""
        modem = far.modem if far else FakeModem()
        if not far:
            self.addCleanup(modem.close)
        self.config["modems"]["pactor"].update(enabled=True, model="ptc2pro", port=(far or modem).port)
        self.config["station"]["iaru"] = 1
        with mock.patch.dict("os.environ", {"FAKE_PAT": kind}), mock.patch.object(winlink, "ALONE", 1):
            self.wl.connect("pactor", "de", station or {"call": "oe3xec", "khz": "3608.5"})
            if then:
                while self.wl.state["phase"] != "dial" and self.wl.busy():
                    await asyncio.sleep(0.02)
                await then()
            await asyncio.wait_for(asyncio.shield(self.wl._task), 40)
        self.assertFalse(modem.host or modem.linked or self.tx.lent())
        self.assertFalse((self.dir / "pactor-active").exists())
        self.assertFalse(self.rig.jack)
        return self.wl.state["phase"], self.wl.state["error"]

    async def test_pactor(self):
        self.assertEqual(await self.by_radio("good"), ("failed", "tx_off"))
        self.config["tx"].update(enabled=True, powers=dict.fromkeys(tx.KINDS, 50))
        self.wl.write({"to": "DL1XYZ", "subject": "Hi", "text": "x"}, [])
        self.assertEqual(await self.by_radio("good"), ("done", ""))
        self.assertIn({"cmd": "freq", "value": 3607000}, self.rig.log)
        self.assertIn({"cmd": "mode", "value": "PKTUSB", "stay": True}, self.rig.log)
        self.assertEqual((self.rig.state["freq"], self.rig.state["mode"]), (3607000, "PKTUSB"))  # it stays there
        self.assertEqual([m for m in self.rig.log if m in ("jack", "usb")][:2], ["jack", "usb"])
        self.assertEqual(self.rig.state["levels"]["RFPOWER"], 0.5)
        self.assertEqual((self.wl.state["sent"], self.wl.state["received"], self.wl.state["station"]), (1, 1, "OE3XEC"))
        seen = json.loads((self.dir / "winlink" / "mail" / "seen.json").read_text())
        self.assertTrue(seen["url"].startswith("pactor:///OE3XEC"), seen["url"])
        self.assertEqual(self.config["winlink"]["stations"]["pactor"], {"call": "OE3XEC", "khz": 3608.5})
        self.rig.log.clear()
        self.assertEqual(await self.by_radio("good", {"call": "OE3XEC", "khz": 3799.5}), ("failed", "tx_band"))  # one side of the signal is outside of the band
        self.assertEqual([m for m in self.rig.log if isinstance(m, dict) and m["cmd"] == "freq"], [])  # never tuned to it
        for bad, word in (({"call": "../x", "khz": 3600}, "wl_station"), ({"call": "OE3XEC", "khz": "x"}, "wl_channel"), ({"call": "OE3XEC", "khz": 145000}, "wl_channel")):
            with self.assertRaises(mailbox.MailError) as caught:
                self.wl.connect("pactor", "de", bad)
            self.assertEqual(str(caught.exception), word)

    async def test_modem_in_the_network(self):
        """A connection over the network, with and without telnet in between, and one that breaks."""
        self.config["tx"].update(enabled=True, powers=dict.fromkeys(tx.KINDS, 50))
        for telnet in (False, True):
            modem = FakeModem()
            far = Network(modem, telnet)
            self.addCleanup(modem.close)
            self.addCleanup(far.close)
            self.assertEqual(await self.by_radio("good", far=far), ("done", ""))
            self.assertEqual(far.calls, 1)  # one line from the beginning to the end

        async def breaks():
            seen = self.dir / "winlink" / "mail" / "seen.json"
            while not seen.exists() or not os.path.exists(json.loads(seen.read_text() or "{}")["config"]["pactor"]["path"]):
                await asyncio.sleep(0.05)
            path = json.loads((self.dir / "winlink" / "mail" / "seen.json").read_text())["config"]["pactor"]["path"]
            self.assertTrue(path.startswith("/dev/"), path)
            fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
            os.write(fd, b"\r")
            await asyncio.sleep(0.3)
            self.assertIn(b"cmd:", os.read(fd, 100))
            far.dead = True
            os.write(fd, b"\r")
            while self.rig.loud is None:
                await asyncio.sleep(0.05)
            self.assertTrue(self.tx.lent())  # nobody else gets the radio as long as the modem may still send
            self.assertEqual(self.rig.state["levels"]["RFPOWER"], 0)
            os.close(fd)
            far.dead = False
        (self.dir / "winlink" / "mail" / "seen.json").unlink()
        with mock.patch.object(pactor, "DEAF", 0.5):
            self.assertEqual(await self.by_radio("silent", far=far, then=breaks), ("failed", "md_gone"))
        self.assertIsNone(self.rig.loud)  # it has answered again
        self.assertEqual(self.rig.state["levels"]["RFPOWER"], 0.5)

        async def never():
            far.dead = True
            self.wl.cut("stopped")
        with mock.patch.object(pactor.LineModem, "TRIES", 1), mock.patch.dict("os.environ", {"FAKE_PAT": "silent"}):
            modem.host = modem.linked = False
            self.wl.connect("pactor", "de", {"call": "oe3xec", "khz": "3608.5"})
            while self.wl.state["phase"] != "dial":
                self.assertTrue(self.wl.busy(), (self.wl.state["error"], modem.buffer, modem.host, far.calls))
                await asyncio.sleep(0.02)
            await never()
            await asyncio.wait_for(asyncio.shield(self.wl._task), 40)
        self.assertEqual(self.rig.state["levels"]["RFPOWER"], 0)  # stays quiet
        self.assertIn("l_low", [line["key"] for line in self.wl.state["log"]])
        self.assertTrue((self.dir / "pactor-active").exists())  # and the next start tries again
        far.dead = False
        await pactor.recover(self.dir)
        await asyncio.gather(*pactor._running)
        self.assertFalse((self.dir / "pactor-active").exists())

    async def test_service_codes(self):
        self.wl.save_account({"codes": " public, skkm  PUBLIC "})
        self.assertEqual((self.wl.codes(), self.wl.list_profiles()[0]["codes"]), ("PUBLIC SKKM", "PUBLIC SKKM"))
        self.assertEqual(await self.session(), ("done", ""))
        self.assertEqual(json.loads((self.dir / "winlink" / "mail" / "seen.json").read_text())["config"]["service_codes"], ["PUBLIC", "SKKM"])
        self.wl.save_account({"name": "x"})
        self.assertEqual(self.wl.codes(), "PUBLIC SKKM")  # not mentioned, not changed
        self.wl.save_account({"codes": ""})
        self.assertEqual(self.wl.codes(), "PUBLIC")
        for bad in ("A", "PUBLIC;x", "x" * 21, " ".join("C%d" % n for n in range(11))):
            with self.assertRaises(mailbox.MailError) as caught:
                self.wl.save_account({"codes": bad})
            self.assertEqual(str(caught.exception), "wl_codes")

    async def test_connected_only_with_an_answer(self):
        """A modem that says "connected" while it is still calling is not believed."""
        self.config["tx"].update(enabled=True, powers=dict.fromkeys(tx.KINDS, 50))
        seen, lent = [], []
        real, put = self.wl.touch, self.tx._put
        self.wl.touch = lambda **new: (seen.append(new.get("phase")), real(**new))[1]
        self.tx._put = lambda **new: (lent.append(new["lent"]) if "lent" in new else None, put(**new))[1]
        self.assertEqual(await self.by_radio("early"), ("failed", "wl_noanswer"))
        self.assertNotIn("online", seen)
        self.assertEqual(self.wl.state["detail"], "")  # "connection lost" would be wrong
        self.assertNotIn("l_online", [line["key"] for line in self.wl.state["log"]])
        self.assertEqual((lent[0], lent[-1]), (True, False))
        seen.clear()
        self.assertEqual(await self.by_radio("good"), ("done", ""))
        self.assertEqual(seen.count("online"), 1)
        self.assertEqual([line["key"] for line in self.wl.state["log"]].count("l_online"), 1)
        with mock.patch.object(winlink, "CALLING", 1), mock.patch.dict("os.environ", {"FAKE_SLOW": "20"}):
            self.assertEqual(await self.by_radio("early"), ("failed", "wl_noanswer"))

    async def test_pactor_protections(self):
        self.config["tx"].update(enabled=True)

        async def bad_antenna():
            self.assertEqual(await self.rig.command({"cmd": "freq", "value": 1}), "tx_lent")
            self.assertEqual(self.tx.refusal(), "tx_lent")
            self.rig.state["ptt"] = True
            for _ in range(4):
                self.rig.state["meters"] = {"SWR": 5.0}
                self.rig.readings += 1
                await asyncio.sleep(0.1)
            self.rig.state["ptt"] = False
        self.assertEqual(await self.by_radio("silent", then=bad_antenna), ("failed", "stop_swr"))
        self.assertEqual(self.tx.state["stop"], {"why": "swr", "swr": 5.0})
        self.assertEqual(await self.by_radio("good"), ("failed", "tx_locked"))
        self.tx._put(stop=None)

        async def knob():
            self.rig.state["freq"] += 500
        self.assertEqual(await self.by_radio("silent", then=knob), ("failed", "stop_moved"))
        self.tx._put(stop=None)

        async def endless():
            self.rig.state["ptt"] = True
            while not self.tx.state["stop"]:
                await asyncio.sleep(0.05)
            self.rig.state["ptt"] = False
        with mock.patch.object(tx, "LONGEST", 0.5):
            self.assertEqual(await self.by_radio("silent", then=endless), ("failed", "stop_stuck"))
        self.tx._put(stop=None)

        async def leave():
            self.desk.people.clear()
        self.assertEqual(await self.by_radio("silent", then=leave), ("failed", "wl_alone"))

    async def over_sound(self, station=None, then=None, **more):
        """A connection with packet radio; the sound card only takes notes."""
        played, folder = [], self.dir / "bin"
        folder.mkdir(exist_ok=True)
        wolf = folder / "direwolf"
        wolf.write_text("#!%s\n%s" % (sys.executable, (Path(__file__).parent / "fake_direwolf.py").read_text()))
        wolf.chmod(0o755)

        class Card(audio.Output):
            def __init__(self, sim, device, ahead=False):
                super().__init__(True, device, ahead)

            def put(self, data):
                played.append(data)

        self.desk.audio.device = "plughw:CARD=CODEC,DEV=0"
        self.config["modems"]["packet"].update(enabled=True)
        self.config["station"]["iaru"] = 1
        with mock.patch.dict("os.environ", {"FAKE_SLOW": "1.2", **more}), mock.patch.object(packet, "Output", Card), mock.patch.object(packet, "program", lambda: str(wolf)), mock.patch.object(winlink, "ALONE", 1):
            self.wl.connect("packet", "de", station or {"call": "oe1xik-10", "khz": "144825", "via": "oe1xar-10, OE3XZR"})
            if then:
                while not self.rig.keyed and self.wl.busy():
                    await asyncio.sleep(0.01)
                await then()
            await asyncio.wait_for(asyncio.shield(self.wl._task), 40)
        self.assertFalse(self.rig.keyed or self.tx.lent() or (self.dir / "winlink" / "direwolf").exists() or self.desk.audio._listeners)
        self.assertFalse(self.rig.state["split"])
        return self.wl.state["phase"], self.wl.state["error"], b"".join(played)

    async def test_packet(self):
        self.assertEqual((await self.over_sound())[:2], ("failed", "tx_off"))
        self.config["tx"].update(enabled=True, powers=dict.fromkeys(tx.KINDS, 50))
        self.assertEqual((await self.over_sound({"call": "OE1XIK", "khz": 145999}))[:2], ("failed", "tx_band"))
        self.wl.write({"to": "DL1XYZ", "subject": "Hi", "text": "x"}, [])
        phase, error, played = await self.over_sound()
        self.assertEqual((phase, error), ("done", ""))
        self.assertEqual(played, b"\x00\x10" * 3200)  # a quarter of the level
        self.assertEqual([entry for entry in self.rig.log if isinstance(entry, bool)][-2:], [True, False])
        self.assertIn({"cmd": "freq", "value": 144825000}, self.rig.log)
        self.assertIn({"cmd": "mode", "value": "PKTFM", "stay": True}, self.rig.log)
        self.assertIn(("l_heard", "OE1XAR-10, 48"), [(line["key"], line["text"]) for line in self.wl.state["log"]])
        seen = json.loads((self.dir / "winlink" / "mail" / "seen.json").read_text())
        self.assertEqual((seen["url"], seen["config"]["ax25"], seen["config"]["agwpe"]["radio_port"]), ("ax25+agwpe:///OE1XAR-10/OE3XZR/OE1XIK-10", {"engine": "agwpe"}, 0))
        self.config["modems"]["packet"]["speed"] = 300  # on short wave with two tones around 1700 Hz
        self.assertEqual((await self.over_sound({"call": "OE1XIK", "khz": 14105}))[:2], ("done", ""))
        self.assertIn({"cmd": "freq", "value": 14103300}, self.rig.log)
        for more, word in (({"via": "a;b"}, "wl_via"), ({"shift": "x"}, "wl_channel"), ({"via": "OE1XAR " * 8}, "wl_via"), ({"khz": 5e6}, "wl_channel")):
            with self.assertRaises(mailbox.MailError) as caught:
                self.wl.connect("packet", "de", {"call": "OE1XIK", "khz": 144825, **more})
            self.assertEqual(str(caught.exception), word)

    async def test_packet_protections(self):
        self.config["tx"].update(enabled=True)

        async def bad_antenna():
            for _ in range(3):
                self.rig.state["meters"] = {"SWR": 5.0}
                self.rig.readings += 1
                await asyncio.sleep(0.08)
            self.assertFalse(self.rig.keyed)
            self.assertFalse(await self.tx.modem_key(True))  # not until somebody has looked at it
            self.rig.state["meters"] = {}
        self.assertEqual((await self.over_sound(then=bad_antenna, FAKE_WOLF="stuck", FAKE_PAT="silent"))[:2], ("failed", "stop_swr"))
        self.assertEqual(self.tx.state["stop"], {"why": "swr", "swr": 5.0})
        self.tx._put(stop=None)
        with mock.patch.object(tx, "LONGEST", 0.4):
            self.assertEqual((await self.over_sound(FAKE_WOLF="stuck", FAKE_PAT="silent"))[:2], ("failed", "stop_stuck"))
        self.tx._put(stop=None)

        async def leave():
            self.desk.people.clear()
        self.assertEqual((await self.over_sound(then=leave, FAKE_WOLF="stuck", FAKE_PAT="silent"))[:2], ("failed", "wl_alone"))
        self.assertFalse(await self.tx.modem_key(True))  # nobody has borrowed the radio

    async def test_packet_shift(self):
        """VFO A listens to the output of a repeater, VFO B transmits on its input."""
        radio = rig.Rig(self.config, True)
        radio.start()
        try:
            while radio.state["status"] != "online":
                await asyncio.sleep(0.05)
            await self.wl._tune(radio, 29660000, -100000, ("PKTFM", "FM"), 0)
        finally:
            await radio.stop()
        self.assertEqual((radio.state["freq"], radio.state["split"], radio.sending()[0]["freq"], radio.sending()[0]["mode"] in ("FM", "PKTFM")), (29660000, True, 29560000, True))

    async def with_vara(self, modem="varahf", station=None, then=None, **more):
        folder = self.dir / "xara"
        folder.mkdir(exist_ok=True)
        program = folder / ("xara-" + vara.VERSION)
        program.write_text("#!%s\n%s" % (sys.executable, (Path(__file__).parent / "fake_xara.py").read_text()))
        program.chmod(0o755)
        self.desk.audio.device = "plughw:CARD=CODEC,DEV=0"
        self.config["modems"][modem].update(enabled=True)
        self.config["station"]["iaru"] = 1
        page = self.desk.audio.listen()
        with mock.patch.dict("os.environ", {"FAKE_SLOW": "1.2", **more}), mock.patch.object(winlink, "ALONE", 1):
            self.wl.connect(modem, "de", station or {"call": "s57mk", "khz": 7054.5, "width": 500})
            if then:
                while not self.rig.keyed and self.wl.busy():
                    await asyncio.sleep(0.01)
                await then()
            await asyncio.wait_for(asyncio.shield(self.wl._task), 40)
        self.assertFalse(self.rig.keyed or self.tx.lent() or self.desk.audio.error)
        await asyncio.wait_for(page.get(), 5)  # whoever listened before hears something again
        await self.desk.audio.leave(page)
        return self.wl.state["phase"], self.wl.state["error"]

    async def test_vara(self):
        self.assertEqual(await self.with_vara(), ("failed", "tx_off"))
        self.config["tx"].update(enabled=True)
        self.wl.write({"to": "DL1XYZ", "subject": "Hi", "text": "x"}, [])
        seen = {}

        async def look():
            """Speak with the modem as Pat does."""
            self.assertIsNone(self.desk.audio._task)  # the sound card belongs to the modem
            place = self.dir / "winlink" / "mail" / "seen.json"
            while not place.exists():
                await asyncio.sleep(0.02)
            seen.update(json.loads(place.read_text()))
            port = int(seen["config"]["varahf"]["addr"].split(":")[1])
            reader, writer = await asyncio.open_connection("127.0.0.1", port + 1)
            writer.write(b"abc")
            self.assertEqual(await reader.readexactly(3), b"cba")
            writer.close()
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"MYCALL OE1ABC\r")
            self.assertEqual((await reader.readuntil(b"SN -3.4\r"))[:3], b"OK\r")
            writer.close()
            self.assertEqual(self.wl.state["link"], {"busy": False, "level": 4, "bps": 175, "way": "tx", "sn": -3.4})
        self.assertEqual(await self.with_vara(then=look), ("done", ""))
        self.assertEqual((seen["url"], seen["config"]["varahf"]["bandwidth"]), ("varahf:///S57MK?bw=500", 500))
        self.assertIn({"cmd": "freq", "value": 7053000}, self.rig.log)
        self.assertEqual(self.wl.state["sent"], 1)
        self.assertEqual(await self.with_vara("varafm", {"call": "S57MK", "khz": 144675, "width": "wide"}), ("done", ""))
        self.assertIn({"cmd": "mode", "value": "PKTFM", "stay": True}, self.rig.log)
        for modem, more, word in (("varahf", {"width": 1234}, "invalid"), ("varahf", {"width": [5]}, "invalid"), ("varafm", {"width": 500, "khz": 144675}, "invalid"), ("varahf", {"khz": 145000}, "wl_channel")):
            with self.assertRaises(mailbox.MailError) as caught:
                self.wl.connect(modem, "de", {"call": "S57MK", "khz": 7054.5, **more})
            self.assertEqual(str(caught.exception), word)
        self.assertEqual(await self.with_vara(FAKE_XARA="nosound"), ("failed", "md_sound"))
        self.assertEqual(await self.with_vara(FAKE_XARA="crash", FAKE_PAT="silent"), ("failed", "md_xara"))

    async def with_ardop(self, then=None, station=None, **more):
        folder = self.dir / "ardop"
        folder.mkdir(exist_ok=True)
        program = folder / "ardopcf"
        program.write_text("#!%s\n%s" % (sys.executable, (Path(__file__).parent / "fake_ardop.py").read_text()))
        program.chmod(0o755)
        self.desk.audio.device = "plughw:CARD=CODEC,DEV=0"
        self.config["modems"]["ardop"].update(enabled=True)
        self.config["station"]["iaru"] = 1
        with mock.patch.dict("os.environ", {"FAKE_SLOW": "4", **more}), mock.patch.object(winlink, "ALONE", 1):
            self.wl.connect("ardop", "de", station or {"call": "s57mk", "khz": 7054.5, "width": 500})
            if then:
                place = self.dir / "winlink" / "mail" / "seen.json"
                while not place.exists() and self.wl.busy():
                    await asyncio.sleep(0.02)
                await then(json.loads(place.read_text()))
            await asyncio.wait_for(asyncio.shield(self.wl._task), 40)
        self.assertFalse(self.rig.keyed or self.tx.lent())
        return self.wl.state["phase"], self.wl.state["error"]

    async def test_ardop(self):
        self.assertEqual(await self.with_ardop(), ("failed", "tx_off"))
        self.config["tx"].update(enabled=True)
        keyed = []

        async def call(seen, cut=False):
            """Speak with the modem as Pat does: it finds the second port by adding one to the last digit of the first one."""
            self.assertEqual((seen["url"], seen["config"]["ardop"]["arq_bandwidth"], seen["config"]["ardop"]["ptt_ctrl"]), ("ardop:///S57MK?bw=500MAX", {"Forced": False, "Max": 500}, False))
            port = int(seen["config"]["ardop"]["addr"].split(":")[1])
            self.assertNotEqual(port % 10, 9)
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            far, out = await asyncio.open_connection("127.0.0.1", port + 1)
            out.write(b"abc")
            self.assertEqual(await far.readexactly(3), b"cba")
            writer.write(b"ARQCALL S57MK 10\r")
            self.assertEqual(await reader.readuntil(b"PTT TRUE\r"), b"ARQCALL S57MK 10\rBUSY FALSE\rNEWSTATE ISS \rPTT TRUE\r")
            await asyncio.sleep(0.2)
            keyed.append(self.rig.keyed)
            if cut:
                self.wl.cut("stopped")
                return
            self.wl.drive("ardop", -20)  # somebody moves the level meanwhile; the answer of the modem is not for Pat
            self.assertEqual(await reader.readuntil(b"PTT FALSE\r"), b"PTT FALSE\r")
            await asyncio.sleep(0.15)
            keyed.append(self.rig.keyed)
            self.assertEqual(self.wl.state["link"], {"busy": False, "way": "tx"})
            self.assertEqual(await reader.readuntil(b"PTT FALSE\r"), b"PTT TRUE\rPTT FALSE\r")
            await asyncio.sleep(0.6)
            self.assertEqual(self.wl._radio._last, "DRIVELEVEL 10")
        self.assertEqual(await self.with_ardop(call), ("done", ""))
        self.assertEqual((self.config["modems"]["ardop"]["drive"], self.wl.levels()["ardop"], self.wl._radio), (-20, -20, None))
        for modem, value in (("pactor", -5), ("ardop", 1), ("ardop", -31)):
            with self.assertRaises(mailbox.MailError):
                self.wl.drive(modem, value)
        self.assertEqual(keyed, [True, False])
        self.assertIn({"cmd": "freq", "value": 7053000}, self.rig.log)
        (self.dir / "winlink" / "mail" / "seen.json").unlink()
        # Somebody stops it in the middle of a frame: the radio receives again although the modem has said nothing.
        self.assertEqual(await self.with_ardop(lambda seen: call(seen, True), FAKE_ARDOP="stuck", FAKE_PAT="silent"), ("failed", "stopped"))
        self.assertEqual(await self.with_ardop(FAKE_ARDOP="nosound"), ("failed", "md_sound"))
        self.assertEqual(await self.with_ardop(FAKE_ARDOP="crash", FAKE_PAT="silent"), ("failed", "md_ardop"))
        (self.dir / "ardop" / "ardopcf").unlink()
        with self.assertRaises(NoDevice) as caught:
            await ardop.Modem({"drive": -8}, 500, "OE1ABC", self.dir, self.desk.audio, self.tx, self.rig, None, None).check()
        self.assertEqual(str(caught.exception), "noardop")
        with self.assertRaises(mailbox.MailError):
            self.wl.connect("ardop", "de", {"call": "S57MK", "khz": 7054.5, "width": 2300})
        self.assertEqual([ardop.width_of(m) for m in ("ARDOP 200", "ARDOP 2000", "ARDOP", "ARDOP 2000 FM", "VARA 500")], [200, 2000, 500, None, None])
        self.assertIn("DRIVELEVEL 32;", " ".join(ardop.Modem({"drive": -10}, 500, "OE1ABC", self.dir, self.desk.audio, self.tx, self.rig, None, None).arguments()))

    async def test_vara_licence(self):
        """The fast levels only for those who say that they have a licence."""
        for licence in (False, True):
            modem = vara.Modem("varahf", {"drive": -8, "licence": licence}, 2300, "OE1ABC", self.dir, self.desk.audio, self.tx, self.rig, None, None)
            self.assertEqual("--registered" in modem.arguments(), licence)
        self.assertEqual([vara.width_of(m) for m in ("VARA", "VARA 500", "VARA 2750", "VARA FM", "VARA FM WIDE", "Robust Packet")], [2300, 500, 2750, "narrow", "wide", None])
        self.assertFalse(vara.check_settings({})["licence"])
        for bad in ({"drive": 3}, {"drive": -50}, {"drive": "x"}):
            with self.assertRaises(ValueError):
                vara.check_settings(bad)

    async def test_vara_protections(self):
        self.config["tx"].update(enabled=True)

        async def bad_antenna():
            for _ in range(3):
                self.rig.state["meters"] = {"SWR": 5.0}
                self.rig.readings += 1
                await asyncio.sleep(0.08)
            self.assertFalse(self.rig.keyed)
            self.rig.state["meters"] = {}
        self.assertEqual(await self.with_vara(then=bad_antenna, FAKE_XARA="stuck", FAKE_PAT="silent"), ("failed", "stop_swr"))
        self.tx._put(stop=None)

        async def leave():
            self.desk.people.clear()
        self.assertEqual(await self.with_vara(then=leave, FAKE_XARA="stuck", FAKE_PAT="silent"), ("failed", "wl_alone"))

    async def test_busy_channel(self):
        """Nobody is disturbed without a word of the operator."""
        self.config["tx"].update(enabled=True)

        async def wait(answer):
            while not self.wl.state["ask"]:
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.3)
            self.assertEqual((self.wl.state["ask"]["kind"], self.wl.state["phase"]), ("busy", "dial"))
            if answer:
                await self.wl.answer("9", "continue")
            else:
                await self.wl.disconnect()
        self.assertEqual(await self.with_vara(then=lambda: wait(True), FAKE_PAT="busy"), ("done", ""))
        self.assertEqual(await self.with_vara(then=lambda: wait(False), FAKE_PAT="busy"), ("failed", "stopped"))

    async def test_xara_download(self):
        """Something else under the address must never be started."""
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:xz") as tar:
            for name, text in (("x/README", b"no"), ("x/xara", b"hello")):
                entry = tarfile.TarInfo(name)
                entry.size = len(text)
                tar.addfile(entry, io.BytesIO(text))
        data = packed.getvalue()

        async def download(url):
            self.assertTrue(url.startswith("https://github.com/"))
            return data
        folder = self.dir / "x"
        with mock.patch.object(pat, "download", download):
            with mock.patch.object(vara, "wanted", return_value=("x", "0" * 64)), self.assertRaises(NoDevice):
                await vara.fetch(folder)
            self.assertIsNone(vara.find(folder))
            with mock.patch.object(vara, "wanted", return_value=("x", hashlib.sha256(data).hexdigest())):
                self.assertEqual((await vara.fetch(folder)).read_bytes(), b"hello")
        with mock.patch("platform.system", return_value="Darwin"), self.assertRaises(NoDevice):
            vara.wanted()

    async def test_stations(self):
        self.assertEqual([(r["call"], r["modes"]) for r in await self.wl.gateways("varahf")], [("S57MK", "VARA"), ("S57MK", "VARA 500")])
        self.assertEqual([(r["call"], r["khz"]) for r in await self.wl.gateways("packet")], [("OE1XIK-10", 144825)])
        rows = await self.wl.gateways("pactor")
        self.assertEqual([(r["call"], r["khz"], r["km"], r["deg"]) for r in rows], [("OE6XPR", 3598.5, 38, 0), ("OE3XEC", 3608.5, 145, 326)])
        self.assertEqual(self.wl.state["phase"], "idle")

    async def test_simulation_of_pactor(self):
        wl = winlink.Winlink(self.config, self.config, True, self.desk, "admin")
        modem = FakeModem()
        self.addCleanup(modem.close)
        self.config["modems"]["pactor"].update(enabled=True, model="ptc2pro", port=modem.port)
        sleep = asyncio.sleep
        with mock.patch.object(winlink.asyncio, "sleep", lambda s: sleep(0)):
            wl.connect("pactor", "de", {"call": "OE3XEC", "khz": 3608.5})
            await wl._task
        self.assertEqual((wl.state["phase"], modem.heard, modem.commands, self.rig.state["freq"], self.rig.state["mode"]), ("done", [], [], 3607000, "PKTUSB"))

    async def test_simulation_sends_nothing(self):
        wl = winlink.Winlink(self.config, self.config, True, self.desk, "admin")
        self.assertEqual(wl.modems(), ["sim", "telnet"])
        wl.write({"to": "SIMULATION", "subject": "Hi", "text": "x"}, [])
        sleep = asyncio.sleep
        with mock.patch.object(winlink.asyncio, "sleep", lambda s: sleep(0)):
            wl.connect("sim", "de")
            await wl._task
        self.assertEqual((wl.state["phase"], wl.state["received"], wl.state["sent"]), ("done", 4, 0))
        out = wl.box().list("out")
        self.assertEqual(len(out), 1)
        self.assertTrue(wl.box().read("out", out[0]["mid"]).get("X-P2Ponly"))  # nor does Telnet later


class LoginsTest(unittest.TestCase):
    def test_visits(self):
        folder, clock = Path(tempfile.mkdtemp()), [1_800_000_000.0]
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.object(logins.time, "time", lambda: clock[0]):
            book = logins.Logins(folder)
            book.seen("t1", "Eva", "net", "203.0.113.5")
            for _ in range(40):
                clock[0] += 30
                book.seen("t1", "Eva")
            self.assertEqual([(r["last"] - r["begun"], r["now"]) for r in book.list()["rows"]], [(1200, True)])
            book.close()
            book = logins.Logins(folder)  # EasyRIG was restarted
            clock[0] += 60
            book.seen("t1", "Eva", "net", "203.0.113.5")
            self.assertEqual([r["last"] - r["begun"] for r in book.list()["rows"]], [1260])
            clock[0] += 3600  # remembered login, comes back later
            book.seen("t1", "Eva")
            self.assertEqual(len(book.list()["rows"]), 1)
            book.seen("t1", "Eva", "local", "192.168.1.9")
            self.assertEqual([(r["place"], r["now"]) for r in book.list()["rows"]], [("local", True), ("net", False)])
            book.left(user="Eva")
            self.assertFalse(book.list()["rows"][0]["now"])
            clock[0] += 91 * 86400
            self.assertEqual(book.list()["rows"], [])
            book.close()
        (folder / "logins.sqlite3").write_bytes(b"broken" * 200)
        for rest in folder.glob("logins.sqlite3-*"):
            rest.unlink()
        book = logins.Logins(folder)
        book.failed("", "net", "203.0.113.5")
        self.assertEqual(len(book.list(failed=True)["rows"]), 1)
        book.close()


class CwTest(unittest.IsolatedAsyncioTestCase):
    """The real keyer.py on a virtual port; only the two lines are pretended."""

    async def asyncSetUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, slave)
        self.notes = self.dir / "notes"
        self.notes.touch()
        self.config = Config(self.dir)
        self.config["keyer"] = {"port": os.ttyname(slave), "line": "dtr"}
        self.config["station"]["iaru"] = 1
        self.config["tx"].update(enabled=True, seconds=60)
        self.rig = FakeRig()
        self.rig.caps["modes"].append("CW")
        self.tx = tx.Transmitter(self.config, False, self.rig, QUIET, types.SimpleNamespace(device=""), self.rig.changed)
        real, here = asyncio.create_subprocess_exec, Path(__file__).parent

        async def pretend(program, dash, script, *rest, **more):
            return await real(program, str(here / "fake_line.py"), str(self.notes), script, *rest, **more)
        self.patch = mock.patch.object(cw.asyncio, "create_subprocess_exec", pretend)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.cw = cw.Cw(self.config, False, self.rig, self.tx, self.rig.changed)
        self.cw.start_task()
        self.me, self.beating = object(), True
        self.beat = asyncio.ensure_future(self._beat())

    async def asyncTearDown(self):
        self.beat.cancel()
        await self.tx.stop()
        await self.cw.close()
        shutil.rmtree(self.dir, True)

    async def _beat(self):
        """The page is there, and the radio reads its meters."""
        while True:
            await asyncio.sleep(0.05)
            self.rig.readings += 1
            if self.beating:
                await self.cw.command(self.me, "x", {"cmd": "beat"})

    async def until(self, check, seconds=8):
        end = time.monotonic() + seconds
        while not check():
            self.assertLess(time.monotonic(), end, (self.cw.state, self.tx.state))
            await asyncio.sleep(0.01)

    def key(self):
        """[(length, down)] of the DTR line, and that it is off now."""
        steps = [(float(at), on == "1") for at, bits, on in (line.split() for line in self.notes.read_text().splitlines()) if int(bits) & termios.TIOCM_DTR]
        steps = [s for i, s in enumerate(steps) if i == 0 or s[1] != steps[i - 1][1]]
        return [(b[0] - a[0], a[1]) for a, b in zip(steps, steps[1:])], not steps[-1][1]

    async def ready(self):
        await self.until(lambda: self.cw.state["status"] == "online")
        self.rig.state["mode"] = "CW"

    async def test_rhythm(self):
        await self.ready()
        self.assertEqual(await self.cw.command(self.me, "x", {"cmd": "send", "text": "é b <kn>", "speed": 20, "hang": 200}), "")
        self.assertTrue(self.rig.keyed)
        await self.until(lambda: not self.cw.state["on"])
        steps, off = self.key()
        dit = 0.06
        want = [(1, 1), (7, 0), (3, 1), (1, 0), (1, 1), (1, 0), (1, 1), (1, 0), (1, 1), (7, 0), (3, 1), (1, 0), (1, 1), (1, 0), (3, 1), (1, 0), (3, 1), (1, 0), (1, 1)]
        steps = steps[-len(want):]
        self.assertEqual([down for _, down in steps], [bool(d) for _, d in want])
        for (length, _), (units, _) in zip(steps, want):
            self.assertAlmostEqual(length, units * dit, delta=0.02)
        self.assertTrue(off)
        self.assertFalse(self.rig.keyed)
        self.assertIsNone(self.tx.state["stop"])
        self.assertEqual([line["text"] for line in self.cw.state["lines"]], ["E B <KN>"])

    async def test_mode_for_trying(self):
        """Test mode: everything goes on as usual, but neither the key nor the button of the radio ever moves."""
        await self.ready()
        before = len(self.key()[0])
        self.tx.testing.add("x")
        with mock.patch.object(self.rig, "key", mock.AsyncMock(side_effect=AssertionError)):
            self.assertEqual(await self.cw.send(self.me, "x", {"text": "test", "speed": 40, "hang": 150}), "")
            self.assertTrue(self.tx.state["on"] and self.tx.state["test"])
            await self.until(lambda: self.cw.state["sent"] == 4)
            await self.until(lambda: not self.cw.state["on"])
            clock = time.monotonic()
            await self.cw.key(self.me, "x", {"marks": [[clock, 1], [clock + 0.1, 0]], "now": clock + 0.1})
            await self.until(lambda: not self.cw.state["on"])
        self.assertEqual(self.cw.state["lines"][-1]["text"] or self.cw.state["lines"][-2]["text"], "TEST")
        self.assertFalse(any(down for _, down in self.key()[0][before:]))
        self.assertIsNone(self.tx.state["stop"])
        self.tx.testing.clear()  # and afterwards it is real again
        self.assertEqual(await self.cw.send(self.me, "x", {"text": "e", "speed": 40, "hang": 150}), "")
        self.assertEqual((self.rig.keyed, self.tx.state["on"], self.tx.state["test"], self.cw.state["on"]), (True, True, False, True))
        await self.until(lambda: not self.cw.state["on"])
        self.assertTrue(any(down for _, down in self.key()[0][before:]))

    async def test_more_while_sending(self):
        await self.ready()
        await self.cw.send(self.me, "x", {"text": "ee", "speed": 40, "hang": 150})
        await self.until(lambda: self.cw.state["sent"] >= 1)
        self.assertEqual(await self.cw.send(self.me, "x", {"text": "tt", "speed": 40, "hang": 150}), "")
        self.assertEqual(await self.cw.send(object(), "y", {"text": "t"}), "transmitting")
        await self.until(lambda: self.cw.state["sent"] == 5)
        await self.until(lambda: not self.cw.state["on"])
        self.assertEqual(self.cw.state["lines"][-1]["text"], "EE TT")
        self.assertEqual(self.rig.log.count(True), 1)  # one transmission

    async def test_stop(self):
        await self.ready()
        await self.cw.send(self.me, "x", {"text": "0" * 40, "speed": 5})
        await self.until(lambda: self.key()[1] is False)
        begun = time.monotonic()
        await self.tx.command({"cmd": "stop"})
        await self.until(lambda: self.key()[1])
        self.assertLess(time.monotonic() - begun, 0.2)
        self.assertEqual((self.cw.state["on"], self.rig.keyed, self.tx.state["stop"]), (False, False, None))
        steps = len(self.key()[0])
        await asyncio.sleep(0.5)
        self.assertEqual(len(self.key()[0]), steps)
        self.assertEqual(await self.cw.send(self.me, "x", {"text": "e", "speed": 40, "hang": 50}), "")  # old answers do not disturb the next one
        await self.until(lambda: not self.cw.state["on"])
        self.assertEqual(self.cw.state["lines"][-1]["text"], "E")

    async def test_protections(self):
        await self.ready()

        async def why():
            await self.until(lambda: not self.cw.state["on"])
            word = self.tx.state["stop"]["why"]
            self.assertEqual((self.key()[1] or word == "keyer", self.rig.keyed), (True, False))  # killed: then the system switches the line off
            self.assertIn(await self.cw.send(self.me, "x", {"text": "e"}), ("tx_locked", "cw_port") if word == "keyer" else ("tx_locked",))
            await self.tx.acknowledge()
            return word
        long = {"text": "0" * 40, "speed": 15}
        self.assertEqual(await self.cw.send(self.me, "x", long), "")
        self.rig.state["meters"] = {"SWR": 1.0}
        await asyncio.sleep(0.3)
        self.rig.state["meters"] = {"SWR": 4.0}
        self.assertEqual(await why(), "swr")
        self.rig.state["meters"] = {"SWR": 1.2}
        await self.cw.send(self.me, "x", long)
        self.beating = False
        self.assertEqual(await why(), "lost")
        self.beating = True
        await self.cw.send(self.me, "x", long)
        self.cw._proc.kill()
        self.assertEqual(await why(), "keyer")
        self.assertEqual(await self.cw.send(self.me, "x", long), "cw_port")
        await self.until(lambda: self.cw.state["status"] == "wait")  # not opened in CW
        self.assertEqual(await self.cw.command(self.me, "x", {"cmd": "connect"}), "")
        self.assertEqual((self.cw.state["status"], self.rig.state["mode"]), ("online", "CW"))
        for change, word in (({"mode": "USB"}, "cw_mode"), ({"mode": "CW", "freq": 7000010}, "tx_band")):
            self.rig.state.update(change)
            self.assertEqual(await self.cw.send(self.me, "x", long), word)
        self.rig.state["freq"] = 14030000
        for text, word in (("a#b", "cw_char"), ("<A#>", "cw_char"), ("  ", ""), ("E" * 501, "cw_long")):
            self.assertEqual(await self.cw.send(self.me, "x", {"text": text}), word)
        self.assertFalse(self.rig.keyed)

    async def test_other_line(self):
        """New settings while the radio is in CW: they work at once, and the radio is in CW again."""
        await self.ready()
        self.config["keyer"]["line"] = "rts"
        self.assertEqual(await self.cw.restart(), "")
        self.assertEqual((self.cw.state["status"], self.rig.state["mode"], self.rig.keyed), ("online", "CW", False))
        self.assertIn({"cmd": "mode", "value": "USB", "stay": True}, self.rig.log)
        self.notes.write_text("")
        self.assertEqual(await self.cw.send(self.me, "x", {"text": "e", "speed": 20}), "")
        await self.until(lambda: not self.cw.state["on"])
        keyed = [int(line.split()[1]) for line in self.notes.read_text().splitlines() if line.split()[2] == "1"]
        self.assertTrue(keyed and all(bits & termios.TIOCM_RTS and not bits & termios.TIOCM_DTR for bits in keyed), keyed)

    async def test_pauses_on_receive(self):
        """The radio says in every pause that it receives. Only one that stays there while it is keyed was switched off."""
        await self.ready()
        self.rig.state["meters"] = {"SWR": 1.2}
        stays = [False]

        async def answers():
            while True:
                await asyncio.sleep(0.02)
                self.rig.unkeyed = self.rig.unkeyed + 1 if stays[0] or not self.cw.level or int(time.monotonic() * 2) % 2 else 0
        task = asyncio.ensure_future(answers())
        self.addCleanup(task.cancel)
        self.assertEqual(await self.cw.send(self.me, "x", {"text": "CQ CQ DE X", "speed": 30, "hang": 900}), "")
        await self.until(lambda: not self.cw.state["on"], 15)
        self.assertIsNone(self.tx.state["stop"])
        self.assertEqual(self.cw.state["lines"][-1]["text"], "CQ CQ DE X")
        with mock.patch.object(tx, "RESTS", 1.0):
            self.assertEqual(await self.cw.send(self.me, "x", {"text": "0" * 40, "speed": 20}), "")
            await self.until(lambda: self.rig.unkeyed == 0)
            await asyncio.sleep(0.1)
            stays[0] = True
            await self.until(lambda: not self.cw.state["on"])
        self.assertEqual((self.tx.state["stop"]["why"], self.rig.keyed), ("radio", False))

    async def test_by_hand(self):
        await self.ready()
        dit, t0 = 0.06, 100.0
        async def play(marks, jitter=0.0, speed=20):
            """As the page does it: each element is reported when it begins, through a network with changing delays."""
            begun = time.monotonic()
            for i, (down, up) in enumerate(marks):
                await asyncio.sleep(max(0, begun + down + (jitter if i % 3 == 1 else 0) - time.monotonic()))
                asyncio.ensure_future(self.cw.command(self.me, "x", {"cmd": "key", "marks": [[t0 + down, 1], [t0 + up, 0]], "now": t0 + down, "speed": speed, "hang": 50}))
        units = [(0, 1), (2, 5), (6, 7), (8, 11), (18, 19), (20, 21)]  # C, a word gap, I
        await play([(a * dit, b * dit) for a, b in units], 0.1)
        await self.cw.command(self.me, "x", {"cmd": "key", "marks": [], "text": "C", "now": t0 + 1.3})
        await self.cw.command(self.me, "x", {"cmd": "key", "marks": [], "text": "<script>", "now": t0 + 1.3})
        self.assertTrue(self.cw.state["hand"])
        await self.until(lambda: not self.cw.state["on"])
        steps, off = self.key()
        want = [b - a for pair in zip(units, units[1:] + [None]) for a, b in ((pair[0], (pair[0][1], pair[1][0])) if pair[1] else (pair[0],))]
        for (length, down), units_, i in zip(steps[-len(want):], want, range(99)):
            self.assertEqual(down, i % 2 == 0)
            self.assertAlmostEqual(length, units_ * dit, delta=0.02)
        self.assertTrue(off)
        self.assertFalse(self.rig.keyed)
        self.assertEqual((self.cw.state["lines"][-1]["text"], self.cw.state["hand"], self.rig.log.count(True), self.tx.state["stop"]), ("C", False, 1, None))

        # At once again, while the last transmission ends, and nobody else gets between.
        t0 = 200.0
        await play([(0, dit)])
        await self.until(lambda: self.cw.state["on"])
        self.assertEqual(await self.cw.command(object(), "y", {"cmd": "key", "marks": [[1, 1]], "now": 1}), "transmitting")
        self.cw._deaf = 0
        await self.until(lambda: not self.cw.state["on"])

    async def test_near(self):
        """In the own network it follows sooner, and a late message makes the delay longer without spoiling the rest."""
        await self.ready()
        self.rig.state["meters"], dit = {"SWR": 1.0}, 0.06

        async def lag(near, late=0.0):
            before, begun, t0 = len(self.key()[0]), time.monotonic(), time.monotonic()
            for i in range(6):
                await asyncio.sleep(max(0, begun + 2 * i * dit + (late if i == 2 else 0) - time.monotonic()))
                asyncio.ensure_future(self.cw.command(self.me, "x", {"cmd": "key", "marks": [[t0 + 2 * i * dit, 1], [t0 + (2 * i + 1) * dit, 0]], "now": t0 + 2 * i * dit, "speed": 20, "near": near}))
            await self.until(lambda: self.cw.state["on"])
            await self.until(lambda: not self.cw.state["on"])
            ups = [float(at) for at, bits, on in (line.split() for line in self.notes.read_text().splitlines()) if on == "1" and int(bits) & termios.TIOCM_DTR][-6:]
            for (length, down) in self.key()[0][-5:]:  # after the late one
                self.assertAlmostEqual(length, dit, delta=0.02)
            return ups[0] - begun
        near = await lag(True)
        self.assertAlmostEqual(await lag(False) - near, 0.1, delta=0.03)
        await lag(True, 0.11)

    async def test_straight_key_comes_up(self):
        await self.ready()

        async def hold(seconds):
            begun = time.monotonic()
            await self.cw.command(self.me, "x", {"cmd": "key", "marks": [[5.0, 1]], "now": 5.0, "speed": 20})
            while time.monotonic() - begun < seconds:
                await asyncio.sleep(0.1)
                await self.cw.command(self.me, "x", {"cmd": "key", "marks": [], "now": 5.0 + time.monotonic() - begun})
        await hold(1.2)  # longer than the time without news that is allowed
        self.assertFalse(self.key()[1])
        gone = time.monotonic()  # the network is gone with the key down, although the other signs of life still come
        await self.until(lambda: self.key()[1])
        self.assertLess(time.monotonic() - gone, 0.8)
        await self.until(lambda: not self.cw.state["on"])
        self.assertEqual((self.rig.keyed, self.tx.state["stop"]["why"]), (False, "keyer"))
        self.assertEqual(await self.cw.command(self.me, "x", {"cmd": "key", "marks": [[9.0, 1]], "now": 9.0}), "tx_locked")
        self.assertEqual(await self.cw.command(self.me, "x", {"cmd": "key", "marks": [[9.1, 0]], "now": 9.1}), "")  # said once
        await self.tx.acknowledge()
        self.cw._deaf = 0
        for bad in ({"marks": [[1, 0]], "now": 1}, {"marks": [[1, 1], [0.5, 0]], "now": 1}, {"marks": [[9, 1]], "now": 1}, {"marks": [["x", 1]], "now": 1}, {"marks": [[1, 1]]}, {"marks": 5, "now": 1}, {"marks": [[1, 1]], "now": float("nan")}):
            await self.cw.command(self.me, "x", {"cmd": "key", **bad})
            self.assertFalse(self.cw.state["on"], bad)
        self.assertFalse(self.rig.keyed)
        await hold(0.3)
        await self.tx.command({"cmd": "stop"})
        await self.until(lambda: self.key()[1], 0.3)
        self.rig.state["mode"] = "USB"
        self.assertEqual(await self.cw.command(self.me, "x", {"cmd": "key", "marks": [[9.0, 1]], "now": 9.0}), "cw_mode")
        self.assertFalse(self.rig.keyed)

    async def test_prepared(self):
        """What was read while the button is held for a moment need not be read again, unless it is old."""
        await self.ready()
        looked = []

        async def refresh():
            looked.append(self.rig.keyed)
            self.rig.state["freq"] = self.really
        self.rig.refresh, self.really = refresh, 14030000
        self.assertEqual(await self.tx.command({"cmd": "ready"}), "")
        await asyncio.sleep(0.05)
        self.assertEqual((looked, self.rig.keyed, self.tx.state["on"]), ([False], False, False))
        self.assertEqual(await self.tx.press(self.me, "x", cw=self.cw), "")
        self.assertEqual(len(looked), 1)
        await self.tx.release()
        self.assertEqual(await self.tx.press(self.me, "x", cw=self.cw), "")
        self.assertEqual(len(looked), 2)  # good for one time only
        await self.tx.release()
        await self.tx.command({"cmd": "ready"})
        await asyncio.sleep(0.5)
        self.really = 27500000  # somebody turned the knob meanwhile
        self.assertEqual(await self.tx.press(self.me, "x", cw=self.cw), "tx_band")
        self.assertEqual(len(looked), 4)
        self.config["tx"]["enabled"] = False
        await self.tx.command({"cmd": "ready"})
        await asyncio.sleep(0.05)
        self.assertEqual(len(looked), 4)

    async def test_text_ends_hand(self):
        await self.ready()
        await self.cw.command(self.me, "x", {"cmd": "key", "marks": [[5.0, 1], [5.06, 0]], "now": 5.0, "speed": 20})
        self.assertEqual(await self.cw.command(self.me, "x", {"cmd": "send", "text": "e", "speed": 40, "hang": 50}), "")
        self.assertEqual((self.cw.state["hand"], self.cw.state["text"]), (False, "E"))
        await self.until(lambda: not self.cw.state["on"])
        self.assertIsNone(self.tx.state["stop"])

    async def test_key_comes_up_without_easyrig(self):
        await self.cw.close()
        for hang in (True, False):  # EasyRIG says nothing any more, or it is gone
            proc = subprocess.Popen([sys.executable, str(Path(__file__).parent / "fake_line.py"), str(self.notes), keyer.__file__, self.config["keyer"]["port"], "dtr"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            self.addCleanup(proc.stdout.close)
            self.assertEqual(proc.stdout.readline(), b"ready\n")
            proc.stdin.write(b'{"speed": 5}\n{"add": "00000000"}\n')
            proc.stdin.flush()
            await self.until(lambda: self.key()[1] is False)
            begun = time.monotonic()
            if hang:
                await asyncio.sleep(1.8)
                self.assertIn(b"lost", proc.stdout.read1())
                proc.stdin.close()
            else:
                proc.stdin.close()
                await self.until(lambda: self.key()[1], 0.3)
            self.assertTrue(self.key()[1])
            await self.until(lambda: proc.poll() is not None, 3)
            self.assertLess(time.monotonic() - begun, 3)

    def test_tables(self):
        script = (Path(easyrig.__file__).parent / "static" / "cw.js").read_text()
        table = {key[1:-1] or key: code for key, code in re.findall(r"""(\w|"."|'"'): "([.-]+)",?""", script.split("const TOKEN")[0])}
        self.assertEqual(table, keyer.CODES)
        self.assertEqual(cw.clean("Grüße aus Česko – 73"), "GRUESSE AUS CESKO - 73")
        kept = cw.check_texts({"texts": [{"name": " a  b ", "text": "{CALL} de {MYCALL} <sk>"}], "speed": 99, "hang": "x"})
        self.assertEqual(kept, {"texts": [{"name": "a b", "text": "{CALL} de {MYCALL} <sk>"}], "speed": 50, "hang": 300})
        for bad in ({"texts": [{"text": "{FOO}"}]}, {"texts": [{"text": "a_b"}]}):
            self.assertRaises(ValueError, cw.check_texts, bad)


class RttyTest(unittest.IsolatedAsyncioTestCase):
    """Two tones, five bits."""

    def test_tables(self):
        for text in ("THE QUICK BROWN FOX 0123456789 -?:().,/'&", "599 599 DE OE4XYZ 73", "A1B2 C3"):
            for mark, space, baud in ((2125, 2295, 45.45), (2295, 2125, 45.45), (1000, 1450, 50), (915, 1765, 75)):
                wave, machine = baudot.sound(text, mark, space, baud, 3), baudot.Demodulator(mark, space, baud)
                heard = "".join(c for i in range(0, len(wave), 640) for c, _ in machine.feed(wave[i:i + 640]))
                heard += "".join(c for c, _ in machine.feed(array.array("h", bytes(3200))))
                self.assertIn(text, heard, (mark, baud))
        self.assertEqual(baudot.clean("für 73 = gl"), "FUER 73 - GL")
        self.assertEqual(baudot.clean("José 5%"), "JOSE 5 PCT ")
        self.assertIsNone(baudot.clean("A_B"))

    def test_noise(self):
        """Only what is really a signal is written, and the drift is measured."""
        rnd = random.Random(4)
        machine, best = baudot.Demodulator(2125, 2295, 45.45), 0
        for _ in range(200):
            for _, quality in machine.feed(array.array("h", [int(rnd.gauss(0, 3000)) for _ in range(640)])):
                best = max(best, quality)
        self.assertLess(best, 0.8)
        self.assertLess(machine.quality, rtty.SQUELCH)
        for off in (-15, 15):
            machine = baudot.Demodulator(2125, 2295, 45.45)
            machine.feed(baudot.sound("RYRYRYRYRYRYRY", 2125 + off, 2295 + off, 45.45, 3))
            self.assertAlmostEqual(machine.offset(), off, delta=4)

    def test_settings(self):
        good = {"baud": 50, "shift": 450, "low": 900, "reverse": 1, "afc": 0}
        self.assertEqual(rtty.check_settings(good), {"baud": 50.0, "shift": 450, "low": 900, "reverse": True, "afc": False})
        for key, value in (("baud", 60), ("shift", 171), ("low", 100), ("low", 2900), ("baud", "x")):
            with self.assertRaises((ValueError, TypeError)):
                rtty.check_settings({**good, key: value})
        self.assertEqual(rtty.check_texts({"texts": [{"name": " my  CQ ", "text": "CQ DE {MYCALL}"}]})["texts"][0]["name"], "my CQ")
        with self.assertRaises(ValueError):
            rtty.check_texts({"texts": [{"text": "50_"}]})

    def test_beside(self):
        """How far a station is off is only shown while it sends."""
        same = random.Random(3)  # the same noise every time
        with mock.patch.object(random, "Random", lambda *_: same):
            world = rtty.World(lambda: (900, 1070))
        machine, offs, seen = baudot.Demodulator(885, 1055, 45.45), [], []
        for i in range(600):
            machine.feed(world.scene(0, 640))
            offs.append(machine.offset())
            if i % 10 == 9:
                known = [x for x in offs if x is not None]
                seen.append(rtty.middle(known))
                offs = []
        good = [x for x in seen if x is not None]
        self.assertGreater(len(good), 30)
        self.assertGreater(sum(abs(x - 15) < 4 for x in good), 0.93 * len(good), seen)

    async def station(self, mode="PKTLSB", kind=None):
        radio, folder = FakeRig(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        radio.caps["modes"] += ["PKTLSB", "RTTY"]
        radio.state.update(mode=mode, freq=14085000, band="20 m")
        radio.main_ear = lambda: 0
        config = Config(folder)
        config["tx"].update(enabled=True)
        sound = mock.Mock(device="hw:1", scene=None)
        sound.queue = asyncio.Queue()
        sound.listen = lambda: sound.queue
        sound.leave = mock.AsyncMock()
        sender = mock.Mock(state={"on": False}, sound=[], power=None)

        async def press(who, user, data=False, cw=None, kind="", heard=True):
            power = config["tx"]["powers"][kind]
            if radio.state["mode"] not in data:
                return "ft_mode"
            sender.power, sender.state["on"] = power, True
            if radio.state["levels"]["RFPOWER"] > power / 100:
                await radio.command({"cmd": "level", "name": "RFPOWER", "value": power / 100})
            return ""

        async def release(who):
            sender.state["on"] = False
        sender.press, sender.release = press, release
        sender.audio = lambda who, data: sender.sound.append(data)
        one = (kind or rtty.Rtty)(config, False, radio, sound, sender, asyncio.Event(), lambda: True, lambda: 0.5, mock.AsyncMock())
        one.page = object()
        one.do = lambda cmd, value=None, who=None, **more: one.command(who or one.page, "max", {"cmd": cmd, "value": value, **more})
        return one

    async def test_two_stations(self):
        """What one sends in the lower sideband is what the other reads in the upper one."""
        a, b = await self.station(), await self.station("PKTUSB")
        self.assertEqual((a.state["mark"], a.state["space"]), (2125, 2295))
        self.assertEqual((b.state["mark"], b.state["space"]), (2295, 2125))
        self.assertEqual(await b.do("set", {"reverse": True}), "")  # the same sound, without the radio waves in between
        self.assertEqual((b.state["mark"], b.config["rtty"]["reverse"]), (2125, True))
        await b.receive(True)
        self.assertEqual(await a.do("send", "cq de n2abc 73"), "")
        self.assertEqual((a.sender.power, a.rig.state["levels"]["RFPOWER"], a.state["user"]), (50, 0.5, "max"))
        self.assertEqual(await a.do("send", "x", who=object()), "transmitting")
        self.assertEqual(await a.do("set", {"shift": 850}), "transmitting")
        self.assertEqual(await a.do("send", " k"), "")
        while a.state["sending"]:
            await a.do("beat")
            await asyncio.sleep(0.1)
        await a._sending
        self.assertEqual(a.rig.state["levels"]["RFPOWER"], 1.0)  # as before
        self.assertEqual("".join(t[2] for t in a.text if t[1]).strip(), "CQ DE N2ABC 73 K")
        for data in a.sender.sound + [bytes(1280)] * 5:
            b.audio.queue.put_nowait((1, data))
        while not b.audio.queue.empty():
            await asyncio.sleep(0.02)
        self.assertEqual("".join(t[2] for t in b.text).strip(), "CQ DE N2ABC 73 K")
        self.assertFalse(any(t[1] for t in b.text))
        await a.stop()
        await b.stop()

    async def test_ends(self):
        """It never goes on without the page, and stops at once when a protection says so."""
        one = await self.station("CW")
        self.assertEqual(await one.do("send", "TEST"), "rtty_mode")
        self.assertEqual(await one.do("mode"), "")
        self.assertEqual(one.rig.state["mode"], "PKTLSB")
        for text, word in (("50_", "rtty_char"), ("A" * 1001, "rtty_long"), (None, "")):
            self.assertEqual(await one.do("send", text), word)
        self.assertFalse(one.sender.sound)
        for how in ("cut", "gone", "beat"):
            with mock.patch.object(textmode, "PATIENCE", 0.3 if how == "beat" else 3):
                self.assertEqual(await one.do("send", "RYRYRYRYRYRYRYRYRYRYRYRYRYRYRYRY", live=how == "beat"), "")
                await asyncio.sleep(0.1)
                begun = time.monotonic()
                one.cut() if how == "cut" else one.gone(one.page) if how == "gone" else None
                await one._sending
            self.assertLess(time.monotonic() - begun, 1)
            self.assertEqual((one.state["sending"], one.sender.state["on"], one.rig.state["levels"]["RFPOWER"]), (False, False, 1.0))
        self.assertEqual(one.state["note"], "rtty_gone")
        # Typing directly: it goes on until it is said to be over, or nobody types.
        self.assertEqual(await one.do("send", "A", live=True), "")
        await asyncio.sleep(1)
        self.assertTrue(one.state["sending"])
        await one.do("over")
        await asyncio.wait_for(one._sending, 2)
        with mock.patch.object(textmode, "QUIET", 0.2):
            self.assertEqual(await one.do("send", "", live=True), "")
            await asyncio.wait_for(one._sending, 2)
        self.assertEqual(one.state["note"], "")

    async def test_from_the_radios_own_mode(self):
        one = await self.station("RTTY")
        await one.do("mode")
        self.assertEqual((one.rig.state["mode"], one.rig.state["freq"]), ("PKTLSB", 14087125))


class PlacesTest(unittest.IsolatedAsyncioTestCase):
    """Every page of a mode brings the radio where it belongs."""

    def test_tables(self):
        for region in (1, 2, 3):
            for band, *_ in bands.BANDS:
                for page, mode in (("phone", ""), ("cw", ""), ("ft", "FT8"), ("ft", "FT4"), ("ft", "FT2"), ("psk", "BPSK31"), ("psk", "QPSK63"), ("rtty", "")):
                    there = places.place(page, band, region, mode)
                    if not there:
                        continue
                    self.assertLessEqual(there[1], there[0])
                    self.assertLessEqual(there[0], there[2])
                    # Inside what amateurs may use there, with the whole signal.
                    radio = {"phone": "USB" if bands.BY_NAME[band][4] == "USB" else "LSB", "cw": "CW", "rtty": "PKTLSB"}.get(page, "PKTUSB")
                    if band in bands.TX_LIMITS[region]:
                        self.assertEqual(bands.tx_band(there[0], radio, 2700 if radio != "CW" else 150, region), band, (region, band, page, mode))
        self.assertEqual([places.place("ft", "20 m", 1, m)[0] for m in ("FT8", "FT4", "FT2")], [14074000, 14080000, 14084000])
        self.assertEqual([places.place("psk", "20 m", 1, m)[0] for m in ("BPSK31", "BPSK63")], [14070000, 14072000])
        self.assertEqual([places.place("psk", "40 m", r, "BPSK31")[0] for r in (1, 2)], [7040000, 7070000])
        self.assertIsNone(places.place("phone", "30 m"))

    async def test_suit(self):
        radio = FakeRig()
        radio.caps["modes"] += ["CW", "PKTLSB", "AM"]

        async def go(page, mode="", **more):
            self.assertEqual(await places.suit(radio, page, 1, mode, **more), "")
            return radio.state["freq"], radio.state["mode"]
        radio.state.update(freq=14195000, mode="USB", band="20 m")
        self.assertEqual(await go("phone"), (14195000, "USB"))  # already there
        self.assertEqual(await go("cw"), (14035000, "CW"))
        self.assertEqual(await go("phone"), (14240000, "USB"))
        self.assertEqual(await go("ft", "FT4"), (14080000, "PKTUSB"))
        self.assertEqual(await go("psk", "BPSK31"), (14070000, "PKTUSB"))
        self.assertEqual(await go("rtty"), (14090000, "PKTLSB"))
        radio.state.update(freq=14010000, mode="CW")
        self.assertEqual(await go("cw", stay=True), (14010000, "CW"))  # a spot was chosen just before
        radio.state.update(freq=14090000, mode="PKTUSB")
        self.assertEqual(await go("ft", "FT8", stay=True), (14090000, "PKTUSB"))  # an expedition
        radio.state.update(freq=14075200)
        self.assertEqual(await go("ft", "FT8", stay=True), (14074000, "PKTUSB"))  # the frequency of the signal, not of the radio
        radio.state.update(freq=7074000, band="40 m")
        self.assertEqual(await go("phone"), (7130000, "LSB"))
        radio.state.update(freq=10115000, band="30 m", mode="CW")
        self.assertEqual(await go("phone"), (10115000, "CW"))  # there is no voice

    def test_soapy_opens_one_device(self):
        """SoapySDR built with a new SWIG takes a dict for a list of devices and fails."""
        opened = []

        class Kwargs(dict):
            pass

        class Device:
            def __init__(self, args):
                if type(args) is not Kwargs:
                    raise RuntimeError("SoapySDR::Device::make() no match")
                opened.append(dict(args))

            enumerate = staticmethod(lambda: [Kwargs(driver="sdrplay", serial="B0N", label="SDRplay Dev0 RSP1 B0N")])

            def __getattr__(self, name):
                return {"listAntennas": lambda *_: ["RX"], "getSampleRateRange": lambda *_: [], "getSampleRate": lambda *_: 2_048_000.0}.get(name, lambda *_: True)

        api = mock.Mock(Device=Device, SoapySDRKwargs=Kwargs, SOAPY_SDR_RX=1, SOAPY_SDR_CF32="CF32")
        numpy = mock.Mock()
        with mock.patch.dict(sys.modules, {"SoapySDR": api, "numpy": numpy}):
            source = sdr_worker.Soapy({"device": "driver=sdrplay,serial=B0N", "direct": True})
        self.assertEqual([d["serial"] for d in opened], ["B0N"])
        self.assertEqual((source.antennas, source.rate), (["RX"], 2_048_000.0))
        source.dev = mock.Mock()
        source.dev.getGainRange.return_value = mock.Mock(minimum=lambda: 20, maximum=lambda: 62)
        source.gain(90)
        self.assertAlmostEqual(source.dev.setGain.call_args[0][2], 58, delta=0.5)
        source.dev.getGainRange.return_value = mock.Mock(minimum=lambda: 0, maximum=lambda: 9)
        self.assertEqual((source.steps(14e6), source.steps(144e6)), (6, 9))
        source.reduce(3, 35)
        self.assertEqual([c[0][2:] for c in source.dev.setGain.call_args_list[-2:]], [("RFGR", 3.0), ("IFGR", 35.0)])
        source.dev.setGainMode.assert_called_with(1, 0, False)  # else the driver ignores the second one

    def front_end(self, antenna, loud, percent=-1, seconds=20):
        """An invented SDRplay: the band is as strong as antenna, next to it is a broadcast station as strong as loud (dB)."""
        rnd, rate, block = np.random.default_rng(5), 2_048_000, 16384
        weaker = (0, 6, 12, 18, 37, 42, 61)

        class Source:
            stage, behind, all = 0, 40, []
            steps = staticmethod(lambda hz: 6)

            def reduce(self, stage, behind):
                self.stage, self.behind = stage, behind
                self.all.append((stage, behind))
        source, clock, n, spectrum, line = Source(), 0.0, 0, sdr_worker.Spectrum(np, rate), None
        source.all = []
        auto = sdr_worker.Leveller(source, percent)
        auto.tuned(14_600_000, clock)
        due = 0
        while clock < seconds:
            t = (n + np.arange(block)) / rate
            n += block
            clock += block / rate * 6  # not every block, so that it is quick
            noise = lambda db: (rnd.normal(size=block) + 1j * rnd.normal(size=block)) * 10 ** (db / 20) * 0.7  # noqa: E731
            wave = noise(antenna) + sum(10 ** ((antenna + up) / 20) * np.exp(2j * np.pi * hz * t) for up, hz in ((-8, -520e3), (-14, -480e3), (-20, -460e3), (-2, -500e3)))
            wave = (wave + 10 ** (loud / 20) * np.exp(2j * np.pi * 600e3 * t) * (1 + 0.5 * np.sin(2 * np.pi * 400 * t))) * 10 ** (-weaker[source.stage] / 20)
            size = np.abs(wave)
            wave = wave * np.tanh(size / 0.3) / np.maximum(size / 0.3, 1e-9) + noise(-78)  # the first stage: its limit and its own noise
            wave = wave * 10 ** ((60 - source.behind) / 20)
            wave = np.round((np.clip(wave.real, -1, 1) + 1j * np.clip(wave.imag, -1, 1)) * 8192) / 8192
            if auto.heard(wave, clock) or auto.settling(clock):
                spectrum.fill = 0
                continue
            spectrum.add(wave)
            if clock < due:
                continue
            line = spectrum.line(14_600_000, 14_000_000, 14_200_000)
            if line is not None:
                due = clock + 0.08
                shown = line
                if auto.seen(line, clock):
                    spectrum.fill = 0
        values = shown[shown > 0] / 2
        return auto, source, float(values.max() - np.median(values))

    def test_gain_finds_the_band(self):
        weak, normal, loud = self.front_end(-72, -60), self.front_end(-55, -30), self.front_end(-45, 5)
        self.assertLessEqual(weak[0].stage, 1)
        self.assertGreaterEqual(loud[0].stage, 2)
        for auto, source, contrast in (weak, normal, loud):
            self.assertEqual(auto._plan, [])
            self.assertGreater(contrast, 15, source.all)
            self.assertLess(auto.peak, 0)
        auto, source, _ = normal
        count = len(source.all)
        auto.tuned(14_650_000, 21)  # a little further on the same band: nothing to try
        self.assertEqual((auto._plan, len(source.all)), ([], count))
        auto.set(100, 22)
        self.assertEqual(source.all[-1], (0, 20))
        auto.set(0, 23)
        self.assertEqual(source.all[-1], (6, 59))

    def test_sdrplay(self):
        """What is told when the receiver is there but its driver is not."""
        with tempfile.TemporaryDirectory() as folder:
            usb, library = Path(folder) / "usb" / "1-1", Path(folder) / "lib"
            usb.mkdir(parents=True)
            library.mkdir()
            hint = lambda found: sdr_worker.sdrplay_hint(found, usb.parent, (library,))  # noqa: E731
            self.assertEqual(hint([]), "")
            (usb / "idVendor").write_text("1df7\n")
            self.assertEqual(hint([{"id": "driver=rtlsdr,serial=1"}]), "sdr_driver")
            (library / "libsdrplay_api.so.3.15").touch()
            self.assertEqual(hint([]), "sdr_busy")
            self.assertEqual(hint([{"id": "driver=sdrplay,serial=1"}]), "")
            # While EasyRIG uses it itself the search does not find it, but nothing is wrong.
            config = Config(folder)
            config["sdr"].update(enabled=True, source="sdr", device="driver=sdrplay,serial=1", name="RSP1A")
            receiver = sdr.Sdr(config, False, mock.Mock(state={}), mock.Mock())
            nothing, own = {"devices": [], "hint": "sdr_busy"}, [{"id": "driver=sdrplay,serial=1", "name": "RSP1A"}]
            self.assertEqual(receiver.with_own(nothing), nothing)  # not running: then the message is right
            receiver._proc = mock.Mock(returncode=None)
            self.assertEqual(receiver.with_own(nothing), {"devices": own, "hint": ""})
            self.assertEqual(receiver.with_own({"devices": own, "hint": ""})["devices"], own)
            receiver.state["error"] = "sdr_silent"
            self.assertEqual(receiver.with_own(nothing), nothing)


class PskTest(RttyTest):
    """One tone that turns its phase. What it has in common with RTTY is tested the same way."""

    test_tables = test_noise = test_settings = test_beside = test_two_stations = test_ends = test_from_the_radios_own_mode = None

    @staticmethod
    def read(wave, hz, mode, reverse=False):
        machine, reader = pskcode.Demodulator(hz, mode, reverse), psktext.Reader()
        return "".join(reader.feed(b) for i in range(0, len(wave), 640) for b, q in machine.feed(wave[i:i + 640]) if q > psk.SQUELCH), machine

    def test_modes(self):
        for mode in pskcode.MODES:
            for reverse in (False, True):
                text, _ = self.read(pskcode.sound("CQ de N2ABC/p, Grüße (73)!", 1003, mode, reverse), 1000, mode, reverse)
                self.assertIn("CQ de N2ABC/p, Grüße (73)!"[1:], text, mode)
        text, machine = self.read(pskcode.sound("test test test test", 1006, "BPSK31")[:-20000], 1000, "BPSK31")
        self.assertAlmostEqual(machine.offset(), 6, delta=0.5)
        self.assertEqual("".join(map(psktext.Reader().feed, "é".encode() * 2 + b"\xe9")), "ééé")  # both ways to send it
        self.assertEqual((psktext.clean("Č “x” 5 €"), psktext.clean("日本")), ('C "x" 5 EUR', None))
        self.assertEqual(len(set(pskcode.CODES)), 256)
        self.assertEqual((pskcode.bits(ord("e")), pskcode.bits(255)), ("1100", "10110101101100"))

    def test_quiet_in_noise(self):
        rnd = random.Random(2)
        for mode in ("BPSK31", "QPSK31"):
            self.assertEqual(self.read(array.array("h", [int(rnd.gauss(0, 3000)) for _ in range(16000 * 40)]), 1000, mode)[0], "")

    def test_browser(self):
        """Several at once, a strong one beside a weak one, and one that is only a carrier."""
        rnd, count = random.Random(3), 16000 * 22
        mix = [rnd.gauss(0, 250) + 1500 * math.sin(2 * math.pi * 2500 * i / 16000) for i in range(count)]
        there = ((420, 0.1, "N1AAA"), (980, 0.02, "N2BBB"), (1080, 0.12, "N3CCC"), (1700, 0.03, "N4DDD"))
        for hz, gain, call in there:
            for i, v in enumerate(pskcode.sound(("CQ CQ de %s %s k " % (call, call)) * 5, hz, "BPSK31")[:count]):
                mix[i] += v * gain
        data, browser = array.array("h", [int(max(-32000, min(32000, v))) for v in mix]), psk_worker.Browser()
        for i in range(0, count, 640):
            browser.feed(data[i:i + 640])
        rows = browser.report()
        self.assertEqual(len(rows), 4, rows)
        for (hz, _, call), (_, found, now, text) in zip(there, rows):
            self.assertAlmostEqual(found, hz, delta=2)
            self.assertIn("de %s %s k CQ" % (call, call), text)
            self.assertTrue(now)
        self.assertIsNone(browser.report())  # nothing new
        # Half the speed beside it also looks right, but only nonsense can be read there: noticed and corrected.
        browser, wave = psk_worker.Browser(), pskcode.sound("CQ de N1AAA N1AAA pse k " * 3, 1000, "BPSK31")
        browser.signals.append(psk_worker.Signal(0, 984.4, "BPSK31"))
        for i in range(0, len(wave), 640):
            browser.feed(array.array("h", [int(v * 0.05 + rnd.gauss(0, 250)) for v in wave[i:i + 640]]))
        rows = browser.report()
        self.assertEqual((len(rows), rows[0][1]), (1, 1000), rows)
        self.assertIn("de N1AAA N1AAA pse k", rows[0][3])

    async def test_on_the_air(self):
        a, b = await self.station("CW", psk.Psk), await self.station("PKTLSB", psk.Psk)
        for one in (a, b):
            one.state.update(on=False)
            one._browse = mock.AsyncMock()
        self.assertEqual(await a.do("send", "x"), "psk_mode")
        self.assertEqual(await a.do("mode"), "")
        self.assertEqual(a.rig.state["mode"], "PKTUSB")
        for wrong in ({"mode": "BPSK32"}, {"hz": "x"}):
            self.assertEqual(await a.do("set", wrong), "invalid")
        self.assertEqual(await a.do("set", {"mode": "QPSK63", "hz": 1500}), "")
        self.assertEqual(await b.do("set", {"mode": "QPSK63", "hz": 1503}), "")
        self.assertEqual(await a.do("send", "日"), "psk_char")
        self.assertEqual(await a.do("send", "Hallo Jens, 73"), "")
        self.assertEqual((a.sender.power, a.rig.state["levels"]["RFPOWER"]), (50, 0.5))
        while a.state["sending"]:
            await a.do("beat")
            await asyncio.sleep(0.1)
        await a._sending
        self.assertEqual(a.rig.state["levels"]["RFPOWER"], 1.0)
        b.rig.state["mode"] = "PKTUSB"
        await b.receive(True)
        for data in a.sender.sound + [bytes(1280)] * 5:
            b.audio.queue.put_nowait((1, data))
        while not b.audio.queue.empty():
            await asyncio.sleep(0.02)
        self.assertEqual("".join(t[2] for t in b.text).strip(), "Hallo Jens, 73")
        self.assertTrue(b.phases)
        # Nobody at the keyboard any more, or a protection: it ends at once.
        self.assertEqual(await a.do("send", "a long text that is not over yet", live=True), "")
        await asyncio.sleep(0.3)
        begun = time.monotonic()
        a.gone(a.page)
        await a._sending
        self.assertLess(time.monotonic() - begun, 0.5)
        self.assertFalse(a.sender.state["on"])
        for one in (a, b):
            await one.stop()

    def test_practice(self):
        made = psk.practice("Hi", 1000, "BPSK31")
        raw = base64.b64decode(made["wav"])
        self.assertEqual((raw[:4], raw[8:12], struct.unpack("<I", raw[24:28])[0], len(made["ends"])), (b"RIFF", b"WAVE", 8000, 2))
        self.assertGreater(made["ends"][1], made["ends"][0])


class SstvTest(RttyTest):
    """Pictures. What it has in common with RTTY uses the same station."""

    test_tables = test_noise = test_settings = test_beside = test_two_stations = test_ends = test_from_the_radios_own_mode = None

    @staticmethod
    def picture(mode):
        m = sstvcode.MODES[mode]
        y, x = np.mgrid[0:m.height, 0:m.width]
        rgb = np.stack([x * 255 / m.width, y * 255 / m.height, 128 + 0 * x], -1).astype(np.uint8)
        rgb[m.height // 3:m.height // 2, m.width // 4:m.width // 2] = (230, 40, 30)
        return rgb

    def hear(self, wave, noise=0.05, speed=1.0):
        wave = np.concatenate([np.zeros(8000), wave, np.zeros(16000 * 4)])
        if speed != 1.0:
            wave = np.interp(np.arange(0, len(wave) - 1, speed), np.arange(len(wave)), wave)
        wave = (wave + np.random.default_rng(5).normal(0, noise, len(wave))) * 8000
        receiver = sstvcode.Receiver()
        return [e for i in range(0, len(wave), 3200) for e in receiver.feed(wave[i:i + 3200]) if e[0] != "tune"]

    def test_modes(self):
        # Lines per minute from the table in the SSTV handbook.
        for name, lines in {"Martin M1": 134.395, "Martin M2": 264.553, "Scottie S1": 140.115, "Scottie S2": 216.067, "Scottie DX": 57.127, "Robot 36": 400, "Robot 72": 200,
                            "PD50": 309.151, "PD90": 170.687, "PD120": 235.997, "PD160": 149.177, "PD180": 159.101}.items():
            m = sstvcode.MODES[name]
            self.assertAlmostEqual(60 / m.length * m.rows, lines, 2)
        for name in ("Robot 36", "Martin M2", "PD50", "Scottie S2"):
            sent = self.picture(name)
            events = self.hear(np.concatenate(list(sstvcode.pieces(name, sent, "N0ABC/P"))), speed=1.0002)
            kind, got, rows, call = events[-1]
            self.assertEqual((events[0][:2], kind, rows, call), (("begin", name), "end", len(sent), "N0ABC/P"))
            self.assertLess(abs(got.rgb.astype(int) - sent).mean(), 9, name)
            self.assertAlmostEqual(got.skew * 1e6, -200, delta=25)

    def test_late_and_broken(self):
        self.assertEqual(self.hear(np.zeros(16000 * 60), 0.5), [])
        wave = np.concatenate(list(sstvcode.pieces("Robot 36", self.picture("Robot 36"))))
        events = self.hear(np.concatenate([wave[:16000 * 15], np.zeros(16000 * 14)]))
        self.assertEqual(events[-1][0], "end")
        self.assertTrue(80 < events[-1][2] < 120, events[-1][2])  # only what was there
        receiver, wave = sstvcode.Receiver(), np.concatenate([wave[16000 * 5:], np.zeros(16000 * 14)]) * 8000 + np.random.default_rng(1).normal(0, 300, len(wave) + 16000 * 9)
        self.assertEqual([e for e in receiver.feed(wave[:32000]) if e[0] != "tune"], [])
        self.assertEqual(receiver.start("Robot 36")[-1][:2], ("begin", "Robot 36"))
        events = [e for i in range(32000, len(wave), 3200) for e in receiver.feed(wave[i:i + 3200]) if e[0] != "tune"]
        self.assertTrue(190 < events[-1][2] < 225, events[-1][2])

    def test_beside_the_frequency(self):
        """Somebody comes in the middle of a picture and is not on the frequency; then he tunes."""
        rnd = np.random.default_rng(2)
        for name, off in (("Robot 36", 170), ("Martin M2", -230), ("PD50", 330)):
            sent, moved = self.picture(name), [off]
            wave = sstvcode.pieces(name, sent, "", lambda: moved[0])
            for _ in range(20):
                next(wave)
            if name == "Robot 36":  # and in the middle of a pair of lines
                wave = itertools.chain([next(wave)[2400:]], wave)
            receiver, events, done = sstvcode.Receiver(), [], 0
            for piece in itertools.chain(wave, [np.zeros(16000)] * 14):
                events += receiver.feed((piece + rnd.normal(0, 0.15, len(piece))) * 8000)
                done += len(piece)
                if done > 16000 * 11 and moved[0]:
                    moved[0] = 0
                    receiver.turn(-off)
            told = [e for e in events if e[0] == "tune"]
            self.assertEqual({e[1] for e in told}, {name, ""})
            self.assertAlmostEqual(told[2][2], off, delta=20)
            self.assertAlmostEqual(told[-4][2], 0, delta=20)
            self.assertEqual([e[1] for e in events if e[0] == "begin"], [name])
            kind, got, rows, call = events[-2 if events[-1][0] == "tune" else -1]
            if kind == "end":
                late = len(sent) - rows
                self.assertLess(late, 70)
                bottom = got.rgb[rows - 60:rows - 10].astype(int)  # after tuning: still the right colours
                self.assertLess(abs(bottom[:, 20:-20] - sent[len(sent) - 60:len(sent) - 10, 20:-20]).mean(), 30, name)
        quiet = sstvcode.Receiver()
        self.assertEqual([e for _ in range(200) for e in quiet.feed(rnd.normal(0, 900, 16000))], [])

    def test_album(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(sstv, "KEEP", 3):
            album = sstv.Album(folder)
            for i in range(5):
                album.add(b"picture %d" % i, freq=14230000, mode="PD50", call="", rows=256)
            self.assertEqual(len(list(Path(folder).glob("*.jpg"))), 3)
            last = album.list[-1]["id"]
            album.name(last, "N0ABC")
            self.assertEqual(sstv.Album(folder).list[-1]["call"], "N0ABC")
            (Path(folder) / "list.json").write_text("broken")  # the pictures are there all the same
            again = sstv.Album(folder)
            self.assertEqual((len(again.list), again.path(last).read_bytes(), again.path("../config")), (3, b"picture 4", None))
            again.remove(last)
            self.assertEqual((len(sstv.Album(folder).list), again.path(last)), (2, None))

    async def test_on_the_air(self):
        a, b = await self.station("PKTUSB", sstv.Sstv), await self.station("PKTUSB", sstv.Sstv)
        for wrong in ({"mode": "PD290"}, {"mode": None}):
            self.assertEqual(await a.do("set", wrong), "invalid")
        with self.assertRaises(ValueError):
            a.prepare("n0abc", "Robot 36", b"too short")
        user = "x"
        sent = self.picture("Robot 36")
        a.prepare(user, "Robot 36", sent.tobytes())
        a.config["tx"]["seconds"] = 30
        self.assertEqual(await a.command(a.page, user, {"cmd": "send", "call": "N0ABC"}), "sstv_long")
        a.config["tx"]["seconds"] = 60
        a.rig.state["mode"] = "FM"
        self.assertEqual(await a.command(a.page, user, {"cmd": "send", "call": "N0ABC"}), "sstv_mode")
        a.rig.state["mode"] = "PKTUSB"
        self.assertEqual(await a.command(a.page, user, {"cmd": "send", "call": "N0ABC"}), "")
        self.assertEqual((a.sender.power, await a.command(a.page, user, {"cmd": "send", "call": "N0ABC"})), (50, "transmitting"))
        await asyncio.sleep(0.6)
        a.gone(a.page)  # nobody there any more
        await asyncio.wait_for(a._sending, 1)
        self.assertFalse(a.sender.state["on"])
        self.assertEqual(a.rig.state["levels"]["RFPOWER"], 1.0)
        # Tuning goes the other way round in the lower sideband.
        for mode, freq in (("PKTUSB", 14230170), ("PKTLSB", 14229830)):
            a.rig.state.update(mode=mode, freq=14230000)
            self.assertEqual(await a.do("tune", 172.4), "")
            self.assertEqual(a.rig.state["freq"], freq)
        self.assertEqual(await a.do("tune", 5000), "invalid")
        # The other one hears it, reads it in its own process and keeps it.
        await b.receive(True)
        while not b._proc:
            await asyncio.sleep(0.05)
        for piece in sstvcode.pieces("Robot 36", sent, "N0ABC"):
            b._hear(array.array("h", (piece * 8000).astype(np.int16).tobytes()), 0)
        b._hear(array.array("h", bytes(2 * 16000 * 4)), 0)
        for _ in range(600):
            if b.album.list:
                break
            await asyncio.sleep(0.05)
        entry = b.album.list[0]
        self.assertEqual((entry["mode"], entry["call"], entry["rows"], b.state["pictures"], b.state["rx"]), ("Robot 36", "N0ABC", 240, 1, None))
        self.assertEqual(b.album.path(entry["id"]).read_bytes()[:3], b"\xff\xd8\xff")
        # At night only where pictures are sent, and only if somebody wants it.
        b.rig.state.update(status="online", freq=14230500)
        self.assertFalse(b.waiting())
        self.assertEqual(await b.do("set", {"always": True}), "")
        self.assertTrue(b.waiting())
        b.rig.state["freq"] = 14074000
        self.assertFalse(b.waiting())
        for one in (a, b):
            await one.stop()

    async def test_place(self):
        self.assertEqual([places.place("sstv", band, region)[0] for band, region in (("20 m", 1), ("80 m", 1), ("80 m", 2), ("40 m", 1))], [14230000, 3735000, 3845000, 7165000])
        self.assertIsNone(places.place("sstv", "30 m"))
        radio = FakeRig()
        radio.caps["modes"] += ["FM"]
        radio.state.update(mode="FM", freq=145800000, band="2 m")
        self.assertEqual(await places.suit(radio, "sstv"), "")
        self.assertEqual((radio.state["mode"], radio.state["freq"]), ("FM", 145800000))  # the space station


class ScuLanTest(unittest.IsolatedAsyncioTestCase):
    def test_packets(self):
        """The five packets that the description of the protocol prints come out byte by byte."""
        for number, data in enumerate(sculan.WAKE, 1):
            self.assertEqual(sculan.pack(number, sculan.CTRL, sculan.ALIVE, bytes(4), data[11]), data)
            self.assertEqual(sculan.unpack(data), (sculan.ALIVE, bytes(4)))
        self.assertEqual((sculan.TABLE[:16].hex(" "), sculan.TABLE[240:256].hex(" ")), ("06 05 04 0b 0a 09 08 0f 0e 0d 0c 13 12 11 10 17", "f6 f5 f4 fb fa f9 f8 ff fe fd fc 03 02 01 00 07"))
        for size in (0, 1, 255, 256, 4096):
            self.assertEqual(sculan.unpack(sculan.pack(300, sculan.SCOPE, 7, bytes(i & 255 for i in range(size)))), (7, bytes(i & 255 for i in range(size))))
        for bad in (b"", b"x" * 20, sculan.WAKE[0][:-1], sculan.WAKE[0] + b"x"):
            self.assertIsNone(sculan.unpack(bad))

    async def run_tool(self, unit, password="defaultuser"):
        base, memory = await unit.start(), io.BytesIO()
        self.addAsyncCleanup(unit.stop)
        sculan.test.report = []
        with zipfile.ZipFile(memory, "w") as out, mock.patch.object(sculan, "SECONDS", 1.5), mock.patch("builtins.print"):
            worked = await asyncio.get_running_loop().run_in_executor(None, sculan.test, "Test 1: x", "127.0.0.1", base, "defaultuser", password, out)
        return worked, "\n".join(sculan.test.report), {n: zipfile.ZipFile(memory).read(n) for n in zipfile.ZipFile(memory).namelist()}

    async def test_scope(self):
        unit = FakeScuLan(password="secret")
        worked, report, files = await self.run_tool(unit, "secret")
        self.assertTrue(worked)
        for text in ("radio: FTDX10", "FA014205000;", "span 100 kHz (code 06), centre 14205000 Hz, left edge 14155000 Hz", "without an answer: none"):
            self.assertIn(text, report)
        self.assertNotIn("secret", report)
        self.assertEqual(set(files), {"test1-main.png", "test1-raw.gz"})
        self.assertEqual(files["test1-main.png"][:8], b"\x89PNG\r\n\x1a\n")
        self.assertFalse(set(unit.cat) - {"ID;", "FA;", "FB;", "SS05;", "SS06;"})  # only questions, nothing that transmits or changes
        order = [k for k in unit.kinds if k[2] in (sculan.SETUP, sculan.INIT)]
        self.assertEqual([k[:2] for k in order], [("control", "CAT"), ("CAT", "CAT"), ("control", "audio"), ("audio", "audio"), ("control", "scope"), ("scope", "scope")])
        self.assertEqual(unit.kinds[-1][2], sculan.BYE)

    async def test_nothing(self):
        worked, report, files = await self.run_tool(FakeScuLan(scope=False))
        self.assertEqual((worked, files), (True, {}))
        self.assertIn("scope: 0 lines", report)
        self.assertFalse((await self.run_tool(FakeScuLan(), "wrong"))[0])


class XotaTest(unittest.IsolatedAsyncioTestCase):
    async def test_report(self):
        fake = FakeSpots()
        sources = await fake.start(device.free_port())
        self.addAsyncCleanup(fake.runner.cleanup)
        now = time.time()
        make_spot = cluster.make_spot
        heard = [make_spot("OE3AAA", 14285.0, "OE5ABC/P", "SOTA OE/NO-001 cq", now - 60), make_spot("OE3AAA", 7032.0, "DL5ABC/P", "dm/bw-042", now - 90),
                   make_spot("OE3AAA", 7033.0, "DL6ABC", "OE/NO-001 QRT", now - 90), make_spot("OE3AAA", 14195.0, "K1ABC", "59 in EU", now)]
        with mock.patch.dict(xota.SOURCES, sources):
            spots = xota.Xota()
            got = await spots.report(heard)
            found = {(s["program"], s["call"]): s for s in got["spots"]}
            self.assertEqual((set(found), got["down"]), ({("pota", "OE1ABC/P"), ("pota", "KH6ABC"), ("wwff", "OE1ABC/P"), ("wwff", "PY2ABC"), ("bota", "M0ABC/P"), ("tota", "OK1ABC"), ("sota", "OE5ABC/P"), ("sota", "DL5ABC/P")}, []))
            for key, wanted in {("pota", "OE1ABC/P"): (["AT-0001"], 14244.0, "20 m", "SSB", "AT", "EU"), ("pota", "KH6ABC"): (["US-0052"], 14066.5, "20 m", "CW", None, "OC"), ("wwff", "PY2ABC"): (["PYFF-0569"], 28074.0, "10 m", "FT8", "BR", "SA"),
                                ("bota", "M0ABC/P"): (["B/G-2114", "B/G-2115"], 7160.0, "40 m", "SSB", None, "EU"), ("tota", "OK1ABC"): (["OKR-0502"], 145525.0, "2 m", "FM", "CZ", "EU"),
                                ("sota", "OE5ABC/P"): (["OE/NO-001"], 14285.0, "20 m", "SSB", "AT", "EU"), ("sota", "DL5ABC/P"): (["DM/BW-042"], 7032.0, "40 m", "CW", "DE", "EU")}.items():
                s = found[key]
                self.assertEqual((s["refs"], s["khz"], s["band"], s["mode"], s["code"] if wanted[4] else None, s["cont"]), wanted, key)
            self.assertAlmostEqual(found["tota", "OK1ABC"]["time"], now - 37 * 60, delta=61)
            self.assertEqual(sorted(fake.asked), ["bota", "pota", "tota", "wwff"])
            await spots.report([])
            self.assertEqual(len(fake.asked), 4)  # not more than once a minute
            fake.down, spots._asked = {"pota"}, time.monotonic() - 61
            got = await spots.report([])
            self.assertEqual((got["down"], any(s["program"] == "pota" for s in got["spots"])), (["pota"], True))

    def test_time_without_a_date(self):
        now = datetime.datetime(2026, 12, 27, 0, 10, tzinfo=datetime.timezone.utc)
        raw = json.dumps({"spots": [{"time": "23:50", "call": "OK1ABC", "ref": "OKR-0502", "freq": "7144.000", "comment": "cq"}]})
        self.assertEqual(xota.read("tota", raw, now.timestamp())[0]["time"], now.timestamp() - 20 * 60)

    def test_nonsense(self):
        for raw in ('{"a": 1}', '[1, null, {"activator": "<script>", "frequency": "14000", "reference": "AT-0001", "mode": "CW", "spotTime": "2026-12-27T10:00:00"}]'):
            try:
                self.assertEqual(xota.read("pota", raw, 0), [])
            except (TypeError, KeyError):
                pass  # handled by _load


class NoiseTest(unittest.TestCase):
    """DNR and noise blanker: only what the radio has, and in the steps it counts in."""

    CAPS = {"modes": ["USB"], "widths": {}, "free": [], "bands": ["20 m"], "vfos": [], "copy": False, "both": False, "get": [],
            "funcs": ["NB", "NR", "VOX"], "set": {"NR": {"min": 0.0, "max": 1.0, "step": 0.0666667}, "NB": {"min": 0.0, "max": 10.0, "step": 1.0}}}

    def test_caps(self):
        yaesu, icom = rig.web_caps(self.CAPS, 1042), rig.web_caps(self.CAPS, 3073)
        self.assertEqual((yaesu["funcs"], icom["funcs"]), (["NR", "NB", "MICEQ"], ["NR", "NB"]))
        self.assertAlmostEqual(yaesu["levels"]["NR"]["min"], 1 / 15, 5)  # the FTDX10 knows no step 0
        self.assertEqual((icom["levels"]["NR"]["min"], yaesu["levels"]["NB"]["max"]), (0, 10))
        without = rig.web_caps({**self.CAPS, "funcs": [], "set": {}}, 1042)
        self.assertEqual((without["funcs"], without["levels"]), (["MICEQ"], {}))
        self.assertEqual(rig.web_caps({**self.CAPS, "funcs": ["ANF", "BC", "MN"]}, 2037)["funcs"], ["MN", "ANF"])  # one automatic notch is enough
        for step in range(1, 16):  # Hamlib makes the step from the level like this
            self.assertEqual(int(float("%.3f" % (step / 15)) * 15 + 0.5), step)


class SunTest(unittest.IsolatedAsyncioTestCase):
    async def test_pictures(self):
        asked, bad = [], []

        async def answer(request):
            asked.append(request.path)
            if bad:
                return web.Response(status=503)
            film = request.path.endswith(".mp4")
            return web.Response(body=b"\0\0\0\x18ftypmp42film" if film else b"<html>" if "0304" in request.path else b"\xff\xd8\xffpicture", headers={"Last-Modified": "Mon, 28 Dec 2026 20:20:17 GMT"})

        site = web.Application()
        site.router.add_get("/{all:.*}", answer)
        runner, port = web.AppRunner(site), device.free_port()
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", port).start()
        sun = weather.Sun()
        with mock.patch.object(weather, "SUN", "http://127.0.0.1:%d/" % port), self.assertLogs("easyrig.weather", "WARNING"):
            path = await sun.file("193")
            self.assertEqual((path.read_bytes()[3:], int(path.stat().st_mtime)), (b"picture", 1798489217))
            await asyncio.gather(sun.file("193"), sun.file("193", True), sun.file("193", True))
            self.assertEqual(asked, ["/latest_512_0193.jpg", "/mpeg/latest_1024_0193.mp4"])  # each only once
            self.assertIsNone(await sun.file("304"))  # an error page is no picture
            with self.assertRaises(KeyError):
                await sun.file("hmi", True)
            bad.append(1)
            sun._made["latest_512_0193.jpg"] -= 700
            self.assertEqual(await sun.file("193"), path)  # the old one stays
            sun._made["latest_512_0193.jpg"] -= weather.KEEP
            self.assertIsNone(await sun.file("193"))
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["latest_1024_0193.mp4", "latest_512_0193.jpg"])


class WeatherTest(unittest.IsolatedAsyncioTestCase):
    NOW = datetime.datetime(2026, 12, 27, 14, 50, tzinfo=datetime.timezone.utc)

    async def report(self, locator="JN87", noaa=None):
        self.config = Config(tempfile.mkdtemp())
        self.config["station"] = {**self.config["station"], "locator": locator}
        self.noaa = noaa or FakeNoaa()
        base = await self.noaa.start(device.free_port())
        self.addAsyncCleanup(self.noaa.runner.cleanup)
        patch = mock.patch.object(weather, "BASE", base)
        patch.start()
        self.addCleanup(patch.stop)
        self.weather = weather.Weather(self.config)
        return await self.weather.report(self.NOW)

    async def test_values(self):
        w = await self.report()
        for key, value in {"ssn": 52, "flux": 92, "a": 5, "kp": 1.33, "storm": "quiet", "noise": "S0-S1", "wind": 390, "bz": -2, "xray": "B4.5", "euv": 564, "protons": 0.34, "electrons": 3946, "power": 22, "oval": 66,
                           "place": True, "today": "2026-12-27"}.items():
            self.assertEqual(w[key], value, key)
        self.assertAlmostEqual(w["fof2"], 9.4, 1)  # 8.98 * sqrt(1.1e12)
        self.assertAlmostEqual(w["muf"], 32.2, 1)
        self.assertEqual(w["bands"], [["80m-40m", "good", "good"], ["30m-20m", "good", "good"], ["17m-15m", "good", "poor"], ["12m-10m", "good", "poor"]])
        days = {d["day"]: d for d in w["trend"]}
        self.assertEqual((w["trend"][0]["day"], w["trend"][-1]["day"]), ("2026-12-14", "2027-01-16"))
        self.assertEqual(days["2026-12-24"], {"day": "2026-12-24", "flux": 92, "kp": 5.67, "flux_f": None, "kp_f": None})
        self.assertEqual(days["2027-01-01"], {"day": "2027-01-01", "flux": None, "kp": None, "flux_f": 125, "kp_f": 3})
        maps = sorted(p.split("_")[-1] for p in self.noaa.asked if "glotec" in p)
        self.assertEqual(maps, ["20261226T225500Z.geojson", "20261227T105500Z.geojson", "20261227T141500Z.geojson"])
        count = len(self.noaa.asked)
        await self.weather.report(self.NOW)
        self.assertEqual(len(self.noaa.asked), count)  # nothing is asked twice in a short time

    async def test_without(self):
        w = await self.report("")
        self.assertEqual((w["place"], w["muf"], w["bands"][0], w["flux"]), (False, None, ["80m-40m", None, None], 92))
        self.assertFalse(any("glotec" in p for p in self.noaa.asked))
        self.noaa.down = True
        fresh = weather.Weather(self.config)
        with self.assertLogs("easyrig.weather", "WARNING"):
            self.assertIsNone(await fresh.report(self.NOW))
        json.dumps(w)

    def test_rules(self):
        self.assertEqual([weather.storm(k) for k in (0, 2.33, 2.67, 3.33, 3.67, 4.33, 4.67, 5.67, 7, 8.67, 9)], ["quiet", "quiet", "unsettled", "unsettled", "active", "active", "G1", "G2", "G3", "G5", "G5"])
        self.assertGreater(weather.absorption(3.65, 25, 100), weather.absorption(14.2, 25, 100) * 5)
        summer, winter = (weather.zenith_noon(48, datetime.datetime(2026, m, 21)) for m in (6, 12))
        self.assertAlmostEqual(summer, 24.6, 0)
        self.assertAlmostEqual(winter, 71.4, 0)
        calm = weather.rate(30, 12, 1, 60, 50, "B1.0")
        stormy = weather.rate(30, 12, 7, 60, 50, "X1.0")
        self.assertEqual([r[1:] for r in stormy], [["poor", "poor"]] * 4)
        self.assertEqual(calm[1][1], "good")
        self.assertEqual([round(v, 1) for v in weather.place("JN87")], [47.5, 17.0])
        for bad in ("", "XX", "ZZ99", None):
            self.assertIsNone(weather.place(bad))
        now = datetime.datetime(2026, 12, 27, 3, 0, tzinfo=datetime.timezone.utc)
        for lon in (-170, -100, 0, 15, 100, 179):
            for name, at in weather.Weather.moments(lon, now).items():
                self.assertTrue(datetime.timedelta() < now - at <= datetime.timedelta(hours=25), (lon, name, at))


class SpotTest(unittest.TestCase):
    NOW = 1798372800  # 27 December 2026, 12:00 UTC

    def test_lines(self):
        s = cluster.parse("DX de EA1DA:      7158.0  EG1XMA       Diploma Logrono Christmas      1153Z", self.NOW)
        self.assertEqual((s["de"], s["khz"], s["call"], s["text"], s["time"], s["band"], s["mode"], s["country"]), ("EA1DA", 7158.0, "EG1XMA", "Diploma Logrono Christmas", self.NOW - 420, "40 m", "PHONE", "Spain"))
        s = cluster.parse("DX de DK4ZZ-#:  144174.0 G0HEL        FT8 +21 dB   1152Z JO31", self.NOW)
        self.assertEqual((s["de"], s["mode"], s["flag"]), ("DK4ZZ", "FT8", "gb-eng"))
        s = cluster.parse(" 14095.6  DF1GA       27-Dec-2026 1153Z  WSPR sign -18            <UR2680YL>", self.NOW)
        self.assertEqual((s["de"], s["mode"], s["time"]), ("UR2680YL", "WSPR", self.NOW - 420))
        self.assertEqual(cluster.parse("DX de EA1DA: 7158.0 EG1XMA x 2359Z", 1798329900)["time"], 1798329540)  # just before midnight
        for line in ("To ALL de K1XX: hello", "WWV de VE7CC <18Z> : SFI=100, A=5, K=2", "DX de EA1DA: 7158.0 HELLO x 1153Z", "DX de EA1DA: 7158.0 EG1XMA x 9999Z", ""):
            self.assertIsNone(cluster.parse(line, self.NOW), line)

    def test_modes(self):
        for khz, text, mode in ((14025, "", "CW"), (14250, "cw test", "CW"), (14074.5, "", "FT8"), (14080, "", "FT4"), (14085, "", "DIGI"), (14205, "", "PHONE"), (14300, "RTTY", "RTTY"), (3790, "", "PHONE"), (7030, "", "CW")):
            self.assertEqual(cluster.mode_of(khz, text), mode, khz)

    def test_settings(self):
        old = {"host": "a.org", "call": "OE1ABC", "password": "x"}
        self.assertEqual(cluster.check_settings({"host": "A.org ", "port": 7300, "call": "oe1abc"}, old)["password"], "x")
        self.assertEqual(cluster.check_settings({"host": "b.org", "port": 7300, "call": "oe1abc"}, old)["password"], "")
        self.assertEqual([cluster.check_settings({"host": "b.org", "port": 7300, **more}, old)["age"] for more in ({}, {"age": 5})], [15, 5])
        for raw in ({"host": "", "port": 1}, {"host": "a b", "port": 1}, {"host": "a", "port": 0}, {"host": "a", "port": 1, "call": "?"}, {"host": "a", "port": 1, "password": "a\nb"}):
            with self.assertRaises(ValueError):
                cluster.check_settings(raw, old)

    def test_flags_exist(self):
        folder = Path(easyrig.__file__).parent / "static" / "flags"
        from easyrig import countries
        country("OE1ABC")
        for info in list(countries._prefixes.values()) + list(countries._calls.values()):
            self.assertTrue(not info["flag"] or (folder / (info["flag"] + ".svg")).exists(), info["name"])


class TurnsTest(unittest.TestCase):
    def setUp(self):
        self.now, self.conf = 0, {"club": {"minutes": 60, "pause": 15}}
        self.turns = club.Turns(self.conf, lambda: self.now)

    def wait(self, seconds, *present):
        for _ in range(seconds):
            self.now += 1
            over = self.turns.tick(set(present))
            if over:
                return over

    def test_time_and_break(self):
        self.assertEqual(self.turns.take("a"), {})
        self.assertEqual(self.turns.take("b"), {"error": "occupied", "user": "a", "seconds": 3600})
        self.assertEqual(self.wait(4000, "a"), "a")
        self.assertEqual((self.now, self.turns.take("a")), (3600, {"error": "pause", "seconds": 900}))
        self.assertEqual(self.turns.take("b"), {})
        self.turns.leave()
        self.now += 900
        self.assertEqual(self.turns.take("a"), {})
        self.assertEqual(self.turns.left(), 3600)

    def test_leaving_does_not_extend(self):
        self.turns.take("a")
        self.wait(3000, "a")
        self.turns.leave()
        self.now += 60
        self.turns.take("a")
        self.assertEqual(self.turns.left(), 600)

    def test_no_limit_in_the_network_of_the_station(self):
        here = lambda seconds: [self.turns.tick({"a"}, {"a"}) for self.now in range(self.now + 1, self.now + seconds + 1)]
        self.assertEqual(self.turns.take("a", True), {})
        self.assertIsNone(self.turns.left())
        self.assertEqual(set(here(9000)), {None})
        # Now he comes from outside: the full time, and then the break, which does not keep him out at the station itself.
        self.assertIsNone(self.wait(1, "a"))
        self.assertEqual(self.turns.left(), 3599)
        self.assertEqual(self.wait(4000, "a"), "a")
        self.assertEqual(self.turns.take("a")["error"], "pause")
        self.assertEqual(self.turns.take("a", True), {})
        here(600)
        self.turns.leave()  # the break goes on meanwhile
        self.assertEqual(self.turns.take("a"), {"error": "pause", "seconds": 300})
        # Away from the station during the break: his time is over at once.
        self.turns.take("a", True)
        here(10)
        self.assertEqual(self.wait(5, "a"), "a")

    def test_closed_page_frees_the_station(self):
        self.turns.take("a")
        self.wait(club.AWAY + 1)
        self.assertIsNone(self.turns.holder)

    def test_new_limit(self):
        self.turns.take("a")
        self.wait(600, "a")
        self.conf["club"]["minutes"] = 20
        self.turns.changed(60)
        self.assertEqual(self.turns.left(), 600)
        self.conf["club"]["minutes"] = 0
        self.turns.changed(20)
        self.assertIsNone(self.turns.left())
        self.assertIsNone(self.wait(20000, "a"))


class CodesTest(unittest.TestCase):
    def test_limits(self):
        now = [0]
        codes = mail.Codes(lambda: now[0])
        code = codes.create("a")
        self.assertIsNone(codes.create("a"))
        self.assertFalse(codes.right("b", code))
        for _ in range(mail.TRIES):
            self.assertFalse(codes.right("a", "x"))
        self.assertFalse(codes.right("a", code))  # too many tries
        now[0] = mail.AGAIN
        code = codes.create("a")
        self.assertTrue(codes.right("a", code))
        now[0] += mail.VALID + 1
        self.assertFalse(codes.right("a", code))


class SessionTest(unittest.TestCase):
    def test_remembered_after_restart(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        sessions = auth.Sessions(Config(folder))
        kept, short = sessions.create("admin", True), sessions.create("admin")
        self.assertEqual((sessions.user(kept), sessions.user(short)), ("admin", "admin"))
        self.assertNotIn(kept, (Path(folder) / "config.json").read_text())
        again = auth.Sessions(Config(folder))
        self.assertEqual((again.user(kept), again.user(short), again.user("x")), ("admin", None, None))
        again.drop_user("admin")
        self.assertIsNone(auth.Sessions(Config(folder)).user(kept))


class LevelTest(unittest.TestCase):
    def test_not_louder_for_the_fox(self):
        """Several signals together have less power on average."""
        config = mock.MagicMock()
        kept = {"ft": {"level_auto": True, "found": {"20 m ft": 0.05}}}
        config.__getitem__.side_effect = kept.__getitem__
        rig = mock.Mock(caps={"meters": ["ALC"]}, state={"band": "20 m", "watts": 100, "levels": {"RFPOWER": 1.0}, "meters": {"ALC": 0.0, "RFPOWER_METER_WATTS": 20}}, readings=0)
        auto, clock = level.AutoLevel(config, rig, lambda levels: None), [0.0]
        with mock.patch.object(level.time, "monotonic", lambda: clock[0]):
            for steady, alc, wanted in ((False, 0.0, lambda g: g == 0.05), (True, 0.0, lambda g: g > 0.05), (False, 0.2, lambda g: g < 0.05)):
                rig.state["meters"]["ALC"] = alc
                auto.begin("ft", steady)
                for _ in range(200):
                    clock[0] += 0.02
                    rig.readings += 1
                    auto.value()
                self.assertTrue(wanted(auto.gain), (steady, alc, auto.gain))

    def radio(self, knee, steep, *, start=None, power=True, blind=False, goal=None, turns=3, idle=0, most=1, card=None):
        """A radio whose ALC begins at the level knee; what it tells is half a second old. Three transmissions."""
        clock = [100.0]
        rig = mock.Mock(caps={"meters": [] if blind else ["ALC"]}, state={"band": "20 m", "meters": {}, "watts": 100, "levels": {"RFPOWER": goal}}, readings=0)
        config = mock.MagicMock()
        kept = {"ft": {"level_auto": True, "found": {} if start is None else {"20 m ft": start}}}
        config.__getitem__.side_effect, config.__setitem__.side_effect = kept.__getitem__, kept.__setitem__
        auto, worst, last = level.AutoLevel(config, rig, lambda levels: None), 0, 0
        card = card or [1.0]
        auto.output = lambda way: card.append(card.pop() * 2 ** way)
        with mock.patch.object(level.time, "monotonic", lambda: clock[0]):
            for turn in range(turns):
                auto.begin("ft")
                past = [auto.gain] * 50
                for tick in range(650):
                    clock[0] += 0.02
                    past.append(auto.value())
                    if tick % 6 == 0:
                        now = past[-45] * card[0]
                        last = max(idle, round(max(0, (now - knee) * steep), 2))
                        rig.state["meters"] = {"ALC": last, **({"RFPOWER_METER_WATTS": round(100 * most * min(1, (now / knee) ** 2), 2)} if power else {})}
                        rig.readings += 1
                        worst = max(worst, last) if turn == turns - 1 else 0
                auto.end()
        return auto, kept["ft"]["found"], worst, last

    def test_finds_the_level(self):
        # steep 60 is like an FTDX101: from no ALC to 25 % within half a decibel
        for knee, steep, start in ((0.25, 2, None), (0.6, 3, None), (0.054, 4, None), (0.25, 2, 0.9), (0.18, 8, None), (0.054, 60, None), (0.054, 60, 0.2), (0.012, 60, None)):
            for goal in (None, 1.0):
                auto, kept, worst, last = self.radio(knee, steep, start=start, goal=goal, turns=8)
                self.assertLessEqual(worst, level.LIMIT, (knee, steep, start, goal))
                self.assertLessEqual(kept["20 m ft"], knee * 1.25)
                self.assertGreater(kept["20 m ft"], knee * 0.45, (knee, steep, start, goal))
                self.assertEqual(kept["20 m ft"], auto.gain)

    def test_never_overdriven(self):
        """With the power known it stops before the ALC moves at all, also in the first transmission."""
        for knee in (0.02, 0.054, 0.25, 0.7):
            auto, kept, worst, last = self.radio(knee, 60, goal=1.0, turns=1 if knee < 0.1 else 3)
            self.assertEqual(worst, 0 if knee > 0.021 else worst)
            self.assertGreaterEqual((auto.gain / knee) ** 2, 0.2 if knee == 0.02 else 0.8, knee)

    def test_meter_that_never_shows_zero(self):
        """An FTDX101D shows 2 % of ALC all the time, others more. The level has to go up all the same."""
        for idle, most in ((0.02, 1), (0.02, 0.78), (0.06, 1), (0.1, 0.8)):
            auto, kept, worst, last = self.radio(0.1035, 28, goal=1.0, idle=idle, most=most, turns=6)
            self.assertGreater((auto.gain / 0.1035) ** 2, 0.7, (idle, most))
            self.assertLessEqual(worst, max(level.LIMIT, idle + 0.05), (idle, most))

    def test_power_that_is_never_reached(self):
        """It does not stay far too quiet after it was once too loud."""
        for most in (0.6, 0.8):
            for start in (None, 0.5):
                auto, kept, worst, last = self.radio(0.1, 40, goal=1.0, most=most, start=start, turns=6)
                self.assertTrue(0.088 < auto.gain < 0.102, (most, start, auto.gain))
                self.assertLessEqual(worst, level.LIMIT)

    def test_sound_card(self):
        """Where the level alone cannot do it, the output of the sound card is changed."""
        for card, knee in (([0.1], 0.25), ([4.0], 0.02)):
            auto, kept, worst, last = self.radio(knee, 20, goal=1.0, card=card, turns=6)
            self.assertTrue(0.8 < (auto.gain * card[0] / knee) ** 2 < 1.1, (card, auto.gain))
            self.assertLessEqual(worst, level.LIMIT)

    def test_by_hand(self):
        auto, kept, *_ = self.radio(0.25, 2, goal=1.0)
        auto.adopt(0.054)
        self.assertEqual(auto.levels(), {"20 m ft": 0.054})
        auto.adopt(0.5)
        self.assertEqual(auto.levels(), {"20 m ft": 0.054})

    def test_radio_without_alc(self):
        auto, kept, *_ = self.radio(0.3, 0)  # says 0 all the time: where the power does not grow any more it is enough
        self.assertAlmostEqual(auto.gain, 0.3, delta=0.07)
        auto, kept, *_ = self.radio(0.3, 0, power=False)
        self.assertLessEqual(auto.gain, level.BLIND)
        self.assertFalse(self.radio(0.3, 2, blind=True)[0].active())


class UpdateTest(unittest.TestCase):
    def test_progress(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        one = update.Updater()
        one.git, one.request = None, folder / "wanted"
        with mock.patch.object(update, "STATE", folder / "state"):
            self.assertEqual((one.progress(), one.reason()), (None, []))
            one.request.touch()
            self.assertEqual((one.state(), one.progress()), ("download", [0, 3]))
            one.request.unlink()
            (folder / "state").write_text("hamlib\n")
            for text, wanted in (("60 88\n", [60, 88]), ("", [0, 3]), ("x y", [0, 3]), ("50 400", [50, 100]), ("70 20", [70, 70])):
                (folder / "progress").write_text(text)
                self.assertEqual(one.progress(), wanted)
            # Killed: what it left behind must not block the next update.
            gone = subprocess.Popen(["true"])
            gone.wait()
            for number, word, wanted in ((os.getpid(), "start", "start"), (gone.pid, "start", ""), (gone.pid, "hamlib", "failed"), (os.getpid(), "hamlib", "hamlib")):
                (folder / "pid").write_text("%d\n" % number)
                (folder / "state").write_text(word + "\n")
                self.assertEqual(one.state(), wanted if Path("/proc").exists() else one.state())
            (folder / "pid").unlink()
            (folder / "state").write_text("start\n")
            self.assertEqual(one.state(), "start")
            os.utime(folder / "state", (1e9, 1e9))
            self.assertEqual(one.state(), "")
            (folder / "state").write_text("failed\n")
            (folder / "reason").write_text("Geht nicht.\nDoes not work.\nno space left\n")
            self.assertEqual((one.progress(), one.reason()), (None, ["Geht nicht.", "Does not work.", "no space left"]))
        script = (Path(easyrig.__file__).parent.parent / "install.sh").read_text("utf-8")
        marks = [tuple(map(int, m)) for m in re.findall(r"^ +at (\d+) (\d+)$", script, re.M)]
        self.assertGreater(len(marks), 8)
        self.assertTrue(all(a[1] == b[0] for a, b in zip(marks, marks[1:])), marks)  # one step ends where the next begins

    def test_installer_checks_every_modem(self):
        """Whatever is missing after the installation is tried again and named, so each of them needs a check."""
        script = (Path(easyrig.__file__).parent.parent / "install.sh").read_text("utf-8")
        names = [entry.split("|")[0] for entry in re.findall(r'"([^"]+)"', re.search(r"^MODEMS=\((.*)\)$", script, re.M).group(1))]
        self.assertEqual(set(names), {"wsjtx", "js8", "freedv", "superfox", "pat", "xara", "ardop", "direwolf"})
        check = script[script.index("\nthere() {"):script.index("\nretry_modems() {")]
        for name in names:
            self.assertIn("\ninstall_%s() {" % name, script)
            self.assertRegex(check, r"\n    (\w+ \| )?%s( \| \w+)?\)" % name)
        self.assertLess(script.rindex("\n  install_js8\n"), script.rindex("\n  retry_modems\n"))

    def test_credits(self):
        """What the installer fetches and what lies in the program has to be named."""
        text = (Path(easyrig.__file__).parent / "static" / "credits.js").read_text("utf-8")
        for name in ("Hamlib", "WSJT-X", "Pat", "xara", "Dire Wolf", "Fldigi", "SoapySDR", "SoapySDRPlay3", "SoapyAirspyHF", "aiohttp", "xterm.js", "B612", "flag-icons", "Country Files", "Natural Earth"):
            self.assertIn('["%s' % name, text)

    def test_changes_match_version(self):
        updater = update.Updater()
        self.assertEqual(updater.installed[0]["version"], easyrig.__version__)
        for entry in updater.installed:
            self.assertEqual({len(lines) for lines in entry["notes"].values()}, {len(entry["notes"]["en"])})
            self.assertGreaterEqual(set(entry["notes"]), {"de", "en", "fr", "es", "pt"})
        languages = {p.stem for p in (Path(easyrig.__file__).parent / "static" / "lang").glob("*.js")}
        self.assertEqual(set(updater.installed[0]["notes"]), languages)

    def test_installation_guide_is_up_to_date(self):
        """Every option of the installer and the names on the page have to be right in both languages."""
        base = Path(easyrig.__file__).parent
        english, german = (base.parent / "INSTALL.md").read_text("utf-8").split("\n## Deutsch\n")
        options = set(re.findall(r"^      (--[a-z-]+)\)", (base.parent / "install.sh").read_text("utf-8"), re.M))
        self.assertGreater(len(options), 5)
        for lang, text in (("en", english), ("de", german)):
            self.assertEqual(set(re.findall(r"(?<=[ `])--[a-z-]+", text)), options)
            names = (base / "static" / "lang" / (lang + ".js")).read_text("utf-8")
            for key in ("myAccount", "saveCon", "antenna", "tSnd", "access", "tlsGet", "users", "tTx", "auT", "mic"):
                self.assertIn("**" + json.loads(re.search(r"^  %s: (.*),$" % key, names, re.M).group(1)), text)

    def test_every_text_in_every_language(self):
        folder, found = Path(easyrig.__file__).parent / "static", {}
        for path in (folder / "lang").glob("*.js"):
            lines = path.read_text("utf-8").strip().splitlines()
            self.assertEqual((lines[0], lines[-1]), ("export default {", "};"))
            found[path.stem] = {}
            for line in lines[1:-1]:
                key, value = line.strip().rstrip(",").split(": ", 1)
                self.assertNotIn(key, found[path.stem], path.name)
                found[path.stem][key] = json.loads(value)
                self.assertTrue(json.loads(value).strip(), (path.name, key))
        code = "".join((folder / name).read_text("utf-8") for name in ("app.js", "winlink.js"))
        self.assertEqual(set(re.findall(r'(\w\w): "', code[code.index("const LANGS"):code.index("let lang")])), set(found))
        for name, texts in found.items():
            self.assertEqual(set(texts), set(found["en"]), name)
        for key in re.findall(r'\bt\("(\w+)"\)', code):
            self.assertIn(key, found["en"])

    def test_newer(self):
        updater = update.Updater()
        updater.found = [{"version": v, "date": "2027-01-01", "notes": {}} for v in ("10.0.0", easyrig.__version__, "0.1.0")]
        self.assertEqual([e["version"] for e in updater.info()["news"]], ["10.0.0"])

    def test_bad_list(self):
        for bad in ([], [{"version": "1.0; rm", "date": "2027-01-01", "notes": {}}]):
            with self.assertRaises(ValueError):
                update.check_changes(bad)

    def test_not_installed(self):
        with self.assertRaises(update.UpdateError):
            update.Updater().install()


class CheckTest(unittest.IsolatedAsyncioTestCase):
    async def answer(self, status, body):
        async def reply(request):
            response = web.StreamResponse(status=status)
            await response.prepare(request)
            self.assertEqual(request.query["ref"], "main")
            for start in range(0, len(body), 700):  # GitHub's answer arrives in pieces
                await response.write(body[start:start + 700])
                await asyncio.sleep(0.01)
            return response
        app = web.Application()
        app.router.add_get("/", reply)
        runner = web.AppRunner(app)
        await runner.setup()
        port = device.free_port()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        updater = update.Updater()
        try:
            with mock.patch("easyrig.update.URL", "http://127.0.0.1:%d/?ref=%%s" % port):
                await updater.check()
        finally:
            await runner.cleanup()
        return updater.info()

    async def test_answers(self):
        self.assertLess(update.CHANGES.stat().st_size, 450_000)  # installed versions up to 0.65 refuse more than 500,000 and would never update
        info = await self.answer(200, update.CHANGES.read_bytes())
        self.assertEqual((info["latest"], info["news"]), (easyrig.__version__, []))
        for status, body, word in ((404, b"", "private"), (403, b"", "github"), (200, b"<html>", "github")):
            with self.assertRaises(update.UpdateError) as caught:
                await self.answer(status, body)
            self.assertEqual(str(caught.exception), word)


class FakeCallbooks:
    """QRZ.com and HamQTH as their documentation describes them."""

    def __init__(self):
        self.logins, self.queries, self.valid, self.free = [], [], {"qrz": "", "hamqth": ""}, False

    async def qrz(self, request):
        q = await request.post()
        head = '<?xml version="1.0"?><QRZDatabase version="1.34" xmlns="http://xmldata.qrz.com">%s</QRZDatabase>'
        if "username" in q:
            self.logins.append("qrz")
            if q["password"] != "right":
                return web.Response(text=head % "<Session><Error>Username/password incorrect </Error></Session>", content_type="text/xml")
            self.valid["qrz"] = "k%d" % len(self.logins)
            exp = "non-subscriber" if self.free else "Wed Jan 1 12:34:03 2028"
            return web.Response(text=head % ("<Session><Key>%s</Key><SubExp>%s</SubExp></Session>" % (self.valid["qrz"], exp)), content_type="text/xml")
        if q["s"] != self.valid["qrz"]:
            return web.Response(text=head % "<Session><Error>Session Timeout</Error></Session>", content_type="text/xml")
        self.queries.append(("qrz", q["callsign"]))
        key = "<Session>%s<Key>" + self.valid["qrz"] + "</Key></Session>"
        if q["callsign"] == "K3JRZ":
            return web.Response(text=head % ("<Callsign><call>K3JRZ</call><fname>JEFF</fname><name>X</name><addr2>BEAR</addr2></Callsign>" + key % ""), content_type="text/xml")
        return web.Response(text=head % (key % ("<Error>Not found: %s</Error>" % q["callsign"])), content_type="text/xml")

    async def hamqth(self, request):
        q = request.query
        head = '<?xml version="1.0"?><HamQTH version="2.8" xmlns="https://www.hamqth.com">%s</HamQTH>'
        if "u" in q:
            self.logins.append("hamqth")
            if q["p"] != "right":
                return web.Response(text=head % "<session><error>Wrong user name or password</error></session>", content_type="text/xml")
            self.valid["hamqth"] = "h%d" % len(self.logins)
            return web.Response(text=head % ("<session><session_id>%s</session_id></session>" % self.valid["hamqth"]), content_type="text/xml")
        if q["id"] != self.valid["hamqth"]:
            return web.Response(text=head % "<session><error>Session does not exist or expired</error></session>", content_type="text/xml")
        self.queries.append(("hamqth", q["callsign"]))
        if q["callsign"] in ("K3JRZ", "OK2CQR"):
            return web.Response(text=head % "<search><nick>Petr</nick><qth>Neratovice</qth><grid>jo70gg</grid></search>", content_type="text/xml")
        return web.Response(text=head % "<session><error>Callsign not found</error></session>", content_type="text/xml")


class LookupTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake, self.dir = FakeCallbooks(), tempfile.mkdtemp()
        app = web.Application()
        app.router.add_post("/qrz", self.fake.qrz)
        app.router.add_get("/hamqth", self.fake.hamqth)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        port = device.free_port()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()
        patch = mock.patch.dict(lookup.URLS, {s: "http://127.0.0.1:%d/%s" % (port, s) for s in lookup.SERVICES})
        patch.start()
        self.addCleanup(patch.stop)
        self.config = Config(self.dir)
        self.config["services"] = {s: {"user": "OE1ABC", "password": "right"} for s in lookup.SERVICES}
        self.lookup = lookup.Lookup(self.config)

    async def asyncTearDown(self):
        await self.runner.cleanup()
        shutil.rmtree(self.dir, True)

    async def test_second_fills_first(self):
        answer = await self.lookup.find("k3jrz")
        self.assertEqual(answer, {"found": {"name": "Jeff", "qth": "Bear", "locator": "JO70gg"}, "sources": ["QRZ.com", "HamQTH"], "errors": {}})
        await self.lookup.find("K3JRZ")
        self.assertEqual(self.fake.queries, [("qrz", "K3JRZ"), ("hamqth", "K3JRZ")])  # kept, not asked again
        self.assertEqual((await self.lookup.find("K3JRZ/P"))["found"], {"name": "Jeff"})
        self.assertEqual((await self.lookup.find("OK2CQR"))["sources"], ["HamQTH"])
        self.assertEqual((await self.lookup.find("Q1ABC"))["found"], {})

    async def test_session_ends(self):
        await self.lookup.find("K3JRZ")
        self.fake.valid = {"qrz": "other", "hamqth": "other"}
        self.assertEqual((await self.lookup.find("OK2CQR"))["found"]["qth"], "Neratovice")

    async def test_wrong_password(self):
        self.config["services"]["qrz"]["password"] = "wrong"
        self.assertEqual(await self.lookup.test(), {"qrz": "password", "hamqth": "ok"})
        for call in ("K3JRZ", "OK2CQR"):
            answer = await self.lookup.find(call)
            self.assertEqual((answer["errors"], answer["sources"]), ({"qrz": "password"}, ["HamQTH"]))
        self.assertEqual(self.fake.logins.count("qrz"), 1)  # or QRZ.com would block the account

    async def test_free_account(self):
        self.fake.free = True
        self.assertEqual((await self.lookup.test())["qrz"], "limited")

    async def test_unreachable(self):
        await self.runner.cleanup()
        self.assertEqual((await self.lookup.find("K3JRZ"))["errors"], {"qrz": "network", "hamqth": "network"})

    def test_entities(self):
        with self.assertRaises(lookup.LookupFailed):
            lookup.parse_xml(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')


class LocalWeatherTest(unittest.IsolatedAsyncioTestCase):
    """With answers in the form that Open-Meteo and RainViewer describe."""

    async def asyncSetUp(self):
        self.asked, self.fail, self.dir = [], False, tempfile.mkdtemp()
        app = web.Application()
        app.router.add_get("/forecast", self.forecast)
        app.router.add_get("/air", self.air)
        app.router.add_get("/radar", self.radar)
        app.router.add_get("/{tile:v2/.*}", self.tile)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        port = device.free_port()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()
        self.url = "http://127.0.0.1:%d" % port
        for name in ("FORECAST", "AIR", "RADAR"):
            patch = mock.patch.object(localweather, name, self.url + "/" + name.lower())
            patch.start()
            self.addCleanup(patch.stop)
        self.config = Config(self.dir)
        self.config["station"]["locator"] = "JN87DQ"
        self.local = localweather.LocalWeather(self.config)

    async def asyncTearDown(self):
        await self.runner.cleanup()
        shutil.rmtree(self.dir, True)

    async def forecast(self, request):
        self.asked.append(dict(request.query))
        if self.fail:
            return web.Response(status=503)
        q, start = request.query, 1798624800
        return web.json_response({"utc_offset_seconds": 3600, "current": {"time": start, "interval": 900, **{k: 7 for k in q["current"].split(",")}},
                                  "hourly": {"time": [start + 3600 * i for i in range(26)], **{k: [i for i in range(26)] for k in q["hourly"].split(",")}},
                                  "daily": {"time": [1798585200 + 86400 * i for i in range(10)], **{k: [None if k == "uv_index_max" else i for i in range(10)] for k in q["daily"].split(",")}}})

    async def air(self, request):
        return web.json_response({"current": {"time": 1, "european_aqi": 32, "pm10": 11.5}})

    async def radar(self, request):
        return web.json_response({"host": "https://tilecache.rainviewer.com", "radar": {"past": [{"time": int(time.time()) - 900, "path": "/v2/radar/old"}, {"time": int(time.time()) - 300, "path": "/v2/radar/new"}]}})

    async def tile(self, request):
        self.asked.append(request.path)
        return web.Response(body=b"\x89PNG picture", content_type="image/png")

    async def test_report(self):
        got = await self.local.report()
        self.assertEqual((got["place"], got["now"]["temp"], got["now"]["gusts"], len(got["hours"]), len(got["days"])), ((47.69, 16.29), 7, 7, 26, 10))
        self.assertEqual((got["hours"][3]["wind"], got["days"][2]["high"], got["days"][2]["uv"], got["offset"], got["air"]["aqi"], got["air"]["ozone"]), (3, 2, None, 3600, 32, None))
        await asyncio.gather(*(self.local.report() for _ in range(5)))
        self.assertEqual([(q["latitude"], q["longitude"]) for q in self.asked], [("47.69", "16.29")])  # once is enough
        self.config["station"]["locator"] = "FN31"
        self.fail = True
        with self.assertLogs("easyrig.localweather", "WARNING"):
            self.assertNotIn("now", await self.local.report())  # not the weather of the other place
        await self.local.report()
        self.assertEqual(len(self.asked), 2)  # and not again at once
        self.config["station"]["locator"] = ""
        self.assertEqual(await self.local.report(), {"place": None})

    async def test_radar(self):
        with mock.patch.object(localweather, "parse_radar", lambda text: {"time": int(time.time()), "url": self.url + "/v2/radar/new"}):
            self.assertEqual({k: v for k, v in (await self.local.radar()).items() if k != "time"}, {"zoom": 5, "x": 16, "y": 10})
            self.assertEqual(await self.local.tile(4), b"\x89PNG picture")
            await self.local.tile(4)
        self.assertEqual(self.asked, ["/v2/radar/new/512/5/17/11/2/1_1.png"])
        for host in ("https://evil.example.org", "http://tilecache.rainviewer.com", "https://rainviewer.com.example.org"):
            with self.assertRaises(ValueError):
                localweather.parse_radar(json.dumps({"host": host, "radar": {"past": [{"time": 1, "path": "/v2/x"}]}}))
        self.assertEqual(localweather.parse_radar(json.dumps({"host": "https://tilecache.rainviewer.com", "radar": {"past": [{"time": 1, "path": "/v2/x"}]}}))["url"], "https://tilecache.rainviewer.com/v2/x")


class FakeLogs:
    """Wavelog as its source code answers, Club Log as its documentation says."""

    def __init__(self):
        self.wavelog, self.clublog, self.clubcode, self.down, self.rights = [], [], (200, "QSO OK"), False, "rw"
        self.agents, self.sent, self.apicode = [], [], None
        self.qrz, self.qrzsays = [], None

    async def qrzlog(self, request):
        """The logbook of QRZ.com. Its answers as they are described there, with reasons as other programs have seen them."""
        data = await request.post()
        self.qrz.append((dict(data), request.headers["User-Agent"]))
        if self.qrzsays:
            return web.Response(status=self.qrzsays[0], text=self.qrzsays[1])
        if data["KEY"] != "ABCD-0A0B-1111-2222":
            return web.Response(text="RESULT=FAIL&REASON=invalid+api+key+" + data["KEY"] + "&EXTENDED=")
        if data["ACTION"] == "STATUS":
            return web.Response(text="RESULT=OK&DATA=COUNT%3D5%26OWNER%3DOE1ABC")
        if "OE9DUP" in data["ADIF"]:
            return web.Response(text="RESULT=FAIL&REASON=Unable+to+add+QSO+to+database%3A+duplicate&COUNT=0")
        if "OE9BAD" in data["ADIF"]:
            return web.Response(text="RESULT=FAIL&REASON=QSO+outside+of+the+date+range&COUNT=0")
        return web.Response(text="RESULT=OK&LOGID=130877825&COUNT=1")

    async def auth(self, request):
        if request.match_info["key"] != "wl-good":
            return web.Response(text="<auth><message>Key Invalid - either not found or disabled</message></auth>", content_type="text/xml")
        return web.Response(text="<auth><status>Valid</status><rights>%s</rights></auth>" % self.rights, content_type="text/xml")

    async def stations(self, request):
        return web.json_response([{"station_id": "3", "station_profile_name": "Urlaub", "station_callsign": "9A/OE1ABC", "station_active": "0"},
                                  {"station_id": "7", "station_profile_name": "Zuhause", "station_callsign": "OE1ABC", "station_active": "1"}])

    async def qso(self, request):
        if self.down:
            return web.Response(status=502, text="<html>Bad gateway</html>")
        q = await request.json()
        if q["key"] != "wl-good":
            return web.json_response({"status": "failed", "reason": "missing or wrong api key"}, status=401)
        self.wavelog.append((q["station_profile_id"], q["string"]))
        if "DUP" in q["string"]:
            return web.json_response({"status": "abort", "adif_errors": 1, "messages": ["", "Date/Time: x Callsign: OE9DUP <b>Duplicate</b> for Station<br>"]}, status=400)
        if "BAD" in q["string"]:
            return web.json_response({"status": "abort", "adif_errors": 1, "messages": ["", "Wrong station<br>callsign"]}, status=400)
        return web.json_response({"status": "created", "adif_count": 1, "adif_errors": 0, "messages": [""]}, status=201)

    async def club(self, request):
        q = await request.post()
        self.clublog.append(dict(q))
        return web.Response(status=self.clubcode[0], text=self.clubcode[1])

    def let_in(self, request):
        """Club Log wants the callsign of the user in the name of the program, and the token of the account."""
        self.agents.append(request.headers["User-Agent"])
        if self.apicode:
            return web.Response(status=self.apicode[0], text=self.apicode[1], headers=self.apicode[2])
        if not self.agents[-1].endswith(" (OE1ABC)"):
            return web.Response(status=403, text="<html><title>403 Forbidden</title><h1>403 Forbidden</h1><hr>nginx</html>")
        if request.headers.get("Authorization") != "Bearer cl_good":
            return web.json_response({"status": "error", "message": "Unknown token"}, status=401)

    async def api_usage(self, request):
        return self.let_in(request) or web.json_response({"day": {}})

    async def api_qso(self, request):
        no = self.let_in(request)
        q = await request.json()
        self.sent.append(q)
        if no:
            return no
        if "BAD" in q["adif"]:
            return web.json_response({"status": "rejected", "message": "Invalid band"}, status=422)
        if "DUP" in q["adif"]:
            return web.json_response({"status": "duplicate", "qsoid": 5}, status=200)
        return web.json_response({"status": "added", "qsoid": 7, "test_mode": False}, status=201)


class FakeLotw:
    """LoTW as far as EasyRIG uses it."""

    def __init__(self):
        self.files, self.asked, self.answer, self.report = [], [], "accepted", ""

    async def upload(self, request):
        part = (await request.post())["upfile"]
        self.files.append((part.filename, gzip.decompress(part.file.read()).decode()))
        return web.Response(text="<HTML><!-- .UPL. %s -->\n<!-- .UPLMESSAGE. Some <B>reason</B> --></HTML>" % self.answer, content_type="text/html")

    async def ask(self, request):
        self.asked.append(dict(request.query))
        if request.query["password"] != "right":
            return web.Response(text="<HTML><I>Username/password incorrect</I></HTML>", content_type="text/html")
        return web.Response(text=self.report)


@unittest.skipUnless(tqsl_worker.library() and importlib.util.find_spec("cryptography"), "needs TQSL and cryptography")
class LotwTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake, self.dir = FakeLotw(), tempfile.mkdtemp()
        app = web.Application()
        app.router.add_post("/upload", self.fake.upload)
        app.router.add_get("/report", self.fake.ask)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        port = device.free_port()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()
        for name, value in (("UPLOAD", "http://127.0.0.1:%d/upload" % port), ("REPORT", "http://127.0.0.1:%d/report" % port), ("GATHER", 0.3), ("PAUSE", 0.1)):
            patch = mock.patch.object(lotw, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.config, self.log = Config(self.dir), Logbook(self.dir)
        self.config["station"].update(call="OE4JHW", locator="JN87DQ", itu="28", cq="15")
        self.lotw = lotw.Lotw(self.config, self.log, False)
        self.task = asyncio.ensure_future(self.lotw.run())

    async def asyncTearDown(self):
        await end(self.task)
        await self.runner.cleanup()
        self.log.close()
        shutil.rmtree(self.dir, True)

    async def certificate(self, **how):
        import lotw_cert
        raw, self.cert = lotw_cert.make(password="secret", **how)
        await self.lotw.take(base64.b64encode(raw).decode(), "secret")

    def qso(self, call, stamp="2026-03-01 10:11:12", **more):
        return self.log.add({"call": call, "freq": 14205000, "mode": "USB", "time": stamp, **more})

    def states(self):
        return {r["call"]: tuple(r["uploads"].get("lotw", ("",))) for r in self.log.find()[1]}

    async def until(self, right):
        for _ in range(200):
            if right():
                return
            await asyncio.sleep(0.05)
        self.fail((self.states(), self.lotw.last))

    async def test_certificate(self):
        with self.assertRaisesRegex(lotw.LotwError, "unset"):
            self.lotw.send()
        import lotw_cert
        raw = base64.b64encode(lotw_cert.make(password="secret")[0]).decode()
        with self.assertRaisesRegex(lotw.LotwError, "tqsl_password"):
            await self.lotw.take(raw, "wrong")
        with self.assertRaisesRegex(lotw.LotwError, "tqsl"):
            await self.lotw.take(base64.b64encode(b"no certificate at all").decode(), "")
        await self.lotw.take(raw, "secret")
        self.assertEqual((self.lotw.certs[0]["call"], self.lotw.certs[0]["dxcc"], self.lotw.ready()), ("OE4JHW", 206, True))
        self.config["station"]["call"] = "OE4XYZ"
        self.assertFalse(self.lotw.ready())
        # The key can only be read by the user of EasyRIG.
        for path in Path(self.dir, "tqsl").rglob("*"):
            self.assertFalse(path.stat().st_mode & 0o077, path)

    async def test_send(self):
        await self.certificate()
        old = self.qso("DL0OLD", "2019-03-01 10:11:12")
        one = self.qso("DL1ABC")
        self.qso("DL2ABC", "2026-03-01 11:11:12", freq=14074000, mode="FT8")
        self.lotw.logged(one)  # switched off: nothing goes out by itself
        self.assertEqual(self.states()["DL1ABC"], ("",))
        self.assertEqual(self.lotw.info()["missing"], 2)
        self.assertEqual(self.lotw.send(), 2)  # not the one from before the certificate
        await self.until(lambda: self.states()["DL2ABC"][0] == "ok")
        name, text = self.fake.files[0]
        self.assertRegex(name, r"^oe4jhw-\d{8}-\d{6}\.tq8$")
        self.assertEqual(text.count("<Rec_Type:8>tCONTACT"), 2)
        self.assertIn("<GRIDSQUARE:6>JN87DQ", text.upper().replace("<GRIDSQUARE", "<GRIDSQUARE"))
        # The signature is right.
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        signature, data = re.search(r"<SIGN_LOTW_V2.0:\d+:6>([^<]+)<SIGNDATA:\d+>(.*)", text).groups()
        self.assertEqual(data, "15JN87DQ2820MDL1ABC14.205SSB2026-03-0110:11:12Z")
        self.cert.public_key().verify(base64.b64decode(signature), data.encode(), padding.PKCS1v15(), hashes.SHA1())
        # One by hand that TQSL does not take, and one that is there already.
        self.lotw.send(old)
        await self.until(lambda: self.states()["DL0OLD"][0] == "rejected")
        self.assertIn("date range", self.states()["DL0OLD"][1])
        self.lotw.send(one)
        await self.until(lambda: self.states()["DL1ABC"][0] == "ok")
        self.assertEqual(len(self.fake.files), 1)

    async def test_refused_file_waits(self):
        await self.certificate()
        self.lotw.save({"auto": True})
        self.fake.answer = "rejected"
        self.lotw.logged(self.qso("DL1ABC"))
        await self.until(lambda: self.lotw.last)
        self.assertEqual(self.lotw.last, ["refused", "Some reason"])
        self.assertEqual(self.states()["DL1ABC"][0], "wait")
        # TQSL has not remembered it as sent, so it goes out the next time.
        self.fake.answer = "accepted"
        self.lotw.send(self.qso("DL2ABC"))
        await self.until(lambda: self.states() == {"DL1ABC": ("ok", ""), "DL2ABC": ("ok", "")})
        self.assertEqual(self.fake.files[-1][1].count("tCONTACT"), 2)

    async def test_confirmations(self):
        self.qso("DL1ABC")
        self.fake.report = ("ARRL Logbook of the World Status Report\n<PROGRAMID:4>LoTW\n<APP_LoTW_LASTQSL:19>2026-04-05 06:07:08\n<APP_LoTW_NUMREC:1>2\n<eoh>\n"
                            "<APP_LoTW_OWNCALL:6>OE4JHW\n<CALL:6>DL1ABC\n<BAND:3>20M\n<MODE:3>SSB\n<QSO_DATE:8>20260301\n<TIME_ON:6>101112\n<QSL_RCVD:1>Y\n<QSLRDATE:8>20260404\n<DXCC:3>230\n<COUNTRY:27>FEDERAL REPUBLIC OF GERMANY\n<CQZ:2>14\n<eor>\n"
                            "<CALL:6>DL9XYZ\n<BAND:3>20M\n<MODE:2>CW\n<QSO_DATE:8>20260301\n<TIME_ON:6>101112\n<QSL_RCVD:1>Y\n<eor>\n<APP_LoTW_EOF>")
        with self.assertRaisesRegex(lotw.LotwError, "unset"):
            await self.lotw.sync()
        self.lotw.save({"user": "oe4jhw", "password": "wrong"})
        with self.assertLogs("easyrig", "DEBUG") as said, self.assertRaisesRegex(lotw.LotwError, "login"):
            logging.getLogger("easyrig").debug("-")
            await self.lotw.sync()
        self.assertNotIn("wrong", str(said.output))
        self.assertEqual(self.lotw.conf["stopped"], "login")
        self.lotw.save({"user": "oe4jhw", "password": "right"})
        self.assertEqual(await self.lotw.sync(), {"known": 1, "filled": 1, "unknown": 1})
        self.assertEqual((self.fake.asked[-1]["qso_qslsince"], self.fake.asked[-1]["qso_owncall"]), ("1945-11-15", "OE4JHW"))
        rows = self.log.find()[1]
        self.assertEqual([(r["call"], r["confirmed"], r["cqz"], r["uploads"]) for r in rows], [("DL1ABC", "L", "14", {"lotw": ["ok", ""]})])  # what is not in the log stays out
        await self.lotw.sync()
        self.assertEqual(self.fake.asked[-1]["qso_qslsince"], "2026-04-05 06:07:08")
        await self.lotw.sync(True)
        self.assertEqual(self.fake.asked[-1]["qso_qslsince"], "1945-11-15")
        self.assertNotIn("password", self.lotw.info())
        self.fake.report = "<HTML>Page Request Limit!</HTML>"
        with self.assertRaisesRegex(lotw.LotwError, "busy"):
            await self.lotw.sync()

    async def test_simulation(self):
        await self.certificate()
        self.lotw.sim = True
        with self.assertRaisesRegex(lotw.LotwError, "sim"):
            self.lotw.send()
        with self.assertRaisesRegex(lotw.LotwError, "sim"):
            await self.lotw.sync()
        self.assertEqual((self.fake.files, self.fake.asked), ([], []))


class UploadTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake, self.dir = FakeLogs(), tempfile.mkdtemp()
        app = web.Application()
        app.router.add_get("/index.php/api/auth/{key}", self.fake.auth)
        app.router.add_get("/index.php/api/station_info/{key}", self.fake.stations)
        app.router.add_post("/index.php/api/qso", self.fake.qso)
        app.router.add_post("/club", self.fake.club)
        app.router.add_post("/qrz", self.fake.qrzlog)
        app.router.add_get("/api/v1/me/usage", self.fake.api_usage)
        app.router.add_post("/api/v1/qso", self.fake.api_qso)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        port = device.free_port()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()
        self.url = "http://127.0.0.1:%d" % port
        for name, value in (("CLUBLOG", self.url + "/club"), ("CLUBAPI", self.url + "/api/v1"), ("QRZLOG", self.url + "/qrz"), ("PACE", {"wavelog": 0, "clublog": 0, "qrzlog": 0}), ("RETRY", (0.2,))):
            patch = mock.patch.object(upload, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.config, self.log = Config(self.dir), Logbook(self.dir)
        self.config["station"]["call"] = "OE1ABC"
        self.start(False)

    def start(self, sim):
        self.up = upload.Uploader(self.config, self.log, sim)
        self.task = asyncio.ensure_future(self.up.run())

    async def asyncTearDown(self):
        await end(self.task)
        await self.runner.cleanup()
        shutil.rmtree(self.dir, True)

    def both(self, **club):
        return {"wavelog": {"url": self.url + "/index.php/", "key": "wl-good"},
                "clublog": {"call": "oe1abc", "token": "cl_good", **club}}

    def qso(self, call="DL1ABC", **more):
        new = self.log.add({"call": call, "freq": 14205000, "mode": "USB", "name": "Jörg", "qth": "Köln", **more})
        self.up.logged(new)
        return new

    def states(self):
        return {r["call"]: {k: v[0] for k, v in r["uploads"].items()} for r in self.log.find(limit=100)[1]}

    async def until(self, check):
        for _ in range(100):
            if check():
                return
            await asyncio.sleep(0.05)
        self.fail(self.states())

    async def test_both(self):
        self.assertEqual(await self.up.save(self.both()), {"wavelog": "ok", "clublog": "ok"})
        self.assertEqual(self.config["services"]["wavelog"]["station"], "7")  # own callsign, active
        self.qso()
        await self.until(lambda: self.states()["DL1ABC"] == {"wavelog": "ok", "clublog": "ok"})
        self.assertIn("<NAME:4>Jörg", self.fake.wavelog[0][1])  # characters
        self.assertIn("<NAME:5>Jörg", self.fake.sent[0]["adif"])  # bytes
        self.assertEqual((self.fake.sent[0]["call"], self.fake.clublog), ("OE1ABC", []))
        self.assertEqual(self.up.usable(), ["wavelog", "clublog"])

    async def test_answers(self):
        await self.up.save({"wavelog": self.both()["wavelog"]})
        self.qso("OE9DUP")
        self.qso("OE9BAD")
        await self.until(lambda: self.states() == {"OE9DUP": {"wavelog": "ok"}, "OE9BAD": {"wavelog": "rejected"}})

    async def test_waits_while_down(self):
        await self.up.save({"wavelog": self.both()["wavelog"]})
        self.fake.down = True
        self.qso()
        await asyncio.sleep(0.5)
        self.assertEqual(self.states()["DL1ABC"], {"wavelog": "wait"})
        self.fake.down = False
        await self.until(lambda: self.states()["DL1ABC"] == {"wavelog": "ok"})

    async def test_clublog_stops_after_refusal(self):
        await self.up.save({"clublog": self.both()["clublog"]})
        self.fake.apicode = (403, "<html><h1>403 Forbidden</h1>nginx</html>", {})
        self.qso()
        self.qso("DL2ABC")
        await self.until(lambda: self.up.stopped())
        await asyncio.sleep(0.5)
        self.assertEqual(len(self.fake.sent), 1)  # or Club Log blocks the address
        self.assertIn("403", self.up.stopped()["clublog"])
        self.assertTrue(Config(self.dir)["services"]["clublog"]["stopped"])  # also after a restart
        self.assertEqual(await self.up.save({"clublog": {"call": "OE1ABC", "token": ""}}), {"clublog": "clblock"})
        self.assertTrue(self.up.stopped())
        self.fake.apicode = None
        self.assertEqual(await self.up.save({"clublog": {"call": "OE1ABC", "token": ""}}), {"clublog": "ok"})
        await self.until(lambda: self.states() == {"DL1ABC": {"clublog": "ok"}, "DL2ABC": {"clublog": "ok"}})

    async def test_everything_that_is_missing(self):
        """SYNCALL: what was never sent goes out, what was refused or changed does not go again."""
        ids = [self.qso("DL%dABC" % n) for n in range(1, 5)]
        self.assertEqual(self.up.missing(), {})
        await self.up.save(self.both())
        self.log.set_upload(ids[0], "wavelog", "ok")
        self.log.set_upload(ids[1], "clublog", "rejected", "x")
        self.assertEqual(self.up.missing(), {"wavelog": {"missing": 3, "stopped": "", "many": False, "marked": 0}, "clublog": {"missing": 3, "stopped": "", "many": False, "marked": 0}})
        self.assertEqual((self.up.send_missing([]), len(self.fake.sent)), ({}, 0))
        with mock.patch.object(upload, "MASS", 2):  # that belongs to the page of Club Log
            self.assertTrue(self.up.missing()["clublog"]["many"])
            self.assertEqual(self.up.send_missing(["clublog"]), {})
        self.assertEqual(self.up.send_missing(["wavelog", "clublog", "other"]), {"wavelog": 3, "clublog": 3})
        await self.until(lambda: self.states()["DL4ABC"] == {"wavelog": "ok", "clublog": "ok"} and self.states()["DL2ABC"] == {"wavelog": "ok", "clublog": "rejected"} and self.states()["DL1ABC"]["clublog"] == "ok")
        self.assertEqual((len(self.fake.wavelog), len(self.fake.sent)), (3, 3))
        self.assertEqual([s["missing"] for s in self.up.missing().values()], [0, 0])

    async def test_page_to_all_services(self):
        """Only what a service does not have yet, and nothing to one that has stopped."""
        ids = [self.qso(c) for c in ("DL1ABC", "DL2ABC", "DL3ABC")]
        self.assertEqual(self.states(), {"DL1ABC": {}, "DL2ABC": {}, "DL3ABC": {}})  # nothing is set up yet
        await self.up.save(self.both())
        self.log.set_upload(ids[0], "wavelog", "ok")
        self.log.set_upload(ids[1], "clublog", "changed")
        self.log.set_upload(ids[2], "wavelog", "rejected", "x")
        self.assertEqual(self.up.send_all(self.log.rows(ids)), {"wavelog": 2, "clublog": 2})
        await self.until(lambda: self.states() == {"DL1ABC": {"wavelog": "ok", "clublog": "ok"}, "DL2ABC": {"wavelog": "ok", "clublog": "changed"}, "DL3ABC": {"wavelog": "ok", "clublog": "ok"}})
        self.assertEqual((len(self.fake.wavelog), len(self.fake.sent)), (2, 2))
        self.assertEqual(self.up.send_all(self.log.rows(ids)), {})
        self.config["services"]["clublog"]["stopped"] = "403"
        self.log.set_upload(ids[0], "clublog", "rejected")
        self.assertEqual(self.up.send_all(self.log.rows(ids)), {})

    async def test_clublog_answers(self):
        self.assertEqual(await self.up.save({"clublog": self.both(token="cl_wrong")["clublog"]}), {"clublog": "cltoken"})
        self.assertTrue(self.up.stopped())
        self.assertEqual(await self.up.save({"clublog": self.both()["clublog"]}), {"clublog": "ok"})
        self.assertEqual(self.fake.agents[-1], "EasyRIG/%s (OE1ABC)" % upload.__version__)
        self.assertNotIn("cl_good", str(self.up.info()))
        self.qso("OE9DUP")
        self.qso("OE9BAD")
        await self.until(lambda: self.states() == {"OE9DUP": {"clublog": "ok"}, "OE9BAD": {"clublog": "rejected"}})

    async def test_brought_there_as_a_file(self):
        """What the user has uploaded himself counts as done without being sent, and he can take that back."""
        ids = [self.log.add({"call": "DL%dABC" % i, "freq": 14205000, "mode": "CW"}) for i in range(3)]
        await self.up.save({"clublog": self.both()["clublog"]})
        self.log.set_upload(ids[0], "clublog", "rejected", "x")
        self.assertEqual(self.up.mark("clublog", True), 2)
        self.assertEqual((self.up.missing()["clublog"]["missing"], self.up.missing()["clublog"]["marked"]), (0, 2))
        self.assertEqual((self.states()["DL0ABC"], self.states()["DL1ABC"]), ({"clublog": "rejected"}, {"clublog": "ok"}))
        self.assertEqual(self.up.send_missing(["clublog"]), {})
        await asyncio.sleep(0.2)
        self.assertEqual(self.fake.sent, [])
        self.assertEqual((self.up.mark("clublog", False), self.up.missing()["clublog"]["missing"]), (2, 2))
        for service in ("wavelog", "lotw", "other"):
            with self.assertRaises(upload.UploadError):
                self.up.mark(service, True)

    async def test_logbook_of_qrz(self):
        good = {"call": "oe1abc", "key": "ABCD-0A0B-1111-2222"}
        self.assertEqual(await self.up.save({"qrzlog": {**good, "key": "what?"}}), {"qrzlog": "key"})
        self.assertEqual(self.fake.qrz, [])
        with self.assertNoLogs("easyrig", "WARNING") if hasattr(self, "assertNoLogs") else contextlib.nullcontext():
            self.assertEqual(await self.up.save({"qrzlog": {**good, "key": "FFFF-FFFF-FFFF-FFFF"}}), {"qrzlog": "key"})
        self.assertEqual(self.up.stopped(), {"qrzlog": "invalid api key ..."})  # not the key itself
        self.assertEqual(await self.up.save({"qrzlog": good}), {"qrzlog": "ok"})
        self.assertEqual((self.up.stopped(), self.up.usable(), self.fake.qrz[-1][1]), ({}, ["qrzlog"], "EasyRIG/%s (OE1ABC)" % upload.__version__))
        self.assertNotIn("0A0B", str(self.up.info()))
        for call in ("DL1ABC", "OE9DUP", "OE9BAD"):
            self.qso(call)
        await self.until(lambda: self.states() == {"DL1ABC": {"qrzlog": "ok"}, "OE9DUP": {"qrzlog": "ok"}, "OE9BAD": {"qrzlog": "rejected"}})
        self.assertIn("<CALL:6>DL1ABC", next(d["ADIF"] for d, _ in self.fake.qrz if "DL1ABC" in d.get("ADIF", "")))
        self.assertIn("date range", str([q["uploads"] for q in self.log.find()[1]]))
        # Each service is saved for itself, and the key stays as long as the callsign does.
        self.assertEqual(await self.up.save({"wavelog": self.both()["wavelog"]}), {"wavelog": "ok"})
        self.assertEqual(self.up.usable(), ["wavelog", "qrzlog"])
        self.assertEqual(await self.up.save({"qrzlog": {"call": "OE1ABC", "key": "", "auto": False}}), {"qrzlog": "ok"})
        self.assertEqual(await self.up.save({"qrzlog": {"call": "OE1ABC/P", "key": ""}}), {"qrzlog": "key"})
        # Without a subscription nothing more is sent, and a page about maintenance is no answer.
        self.fake.qrzsays = (200, "RESULT=AUTH&REASON=user+is+unauthorized")
        self.assertEqual(await self.up.save({"qrzlog": good}), {"qrzlog": "qrzsub"})
        self.assertEqual(self.up.stopped(), {"qrzlog": "user is unauthorized"})
        self.fake.qrzsays = (200, "<html>Maintenance</html>")
        self.assertEqual(await self.up.save({"qrzlog": good}), {"qrzlog": "answer"})
        self.fake.qrzsays = (503, "")
        self.assertEqual(await self.up.save({"qrzlog": good}), {"qrzlog": "network"})
        self.assertEqual(await self.up.save({"qrzlog": {"call": ""}}), {})
        self.assertEqual((self.up.usable(), self.config["services"]["qrzlog"]["key"]), (["wavelog"], ""))

    async def test_clublog_waits_as_long_as_told(self):
        await self.up.save({"clublog": self.both()["clublog"]})
        self.fake.apicode = (429, "{}", {"Retry-After": "2"})
        self.qso()
        await self.until(lambda: self.fake.sent)
        await asyncio.sleep(1)
        self.fake.apicode = None
        self.assertEqual((len(self.fake.sent), self.states()["DL1ABC"], self.up.stopped()), (1, {"clublog": "wait"}, {}))
        await self.until(lambda: self.states()["DL1ABC"] == {"clublog": "ok"})

    async def test_settings_of_an_older_version(self):
        """Every service must work with settings that lack whatever has been added since."""
        path = Path(self.dir) / "config.json"
        for service, entry in DEFAULTS["services"].items():
            for gone in entry:
                old = json.loads(json.dumps(DEFAULTS["services"]))
                del old[service][gone]
                path.write_text(json.dumps({"station": {"call": "OE1ABC"}, "services": old}))
                self.assertEqual(Config(self.dir)["services"], DEFAULTS["services"], (service, gone))
        path.write_text(json.dumps({"services": {"clublog": {"email": "a@example.org", "password": "p", "call": "OE1ABC", "key": "k", "auto": True, "stopped": "403"}}}))  # as 0.60.0 has saved it
        up = upload.Uploader(Config(self.dir), self.log, False)
        self.assertEqual((up.usable(), up.stopped(), up.info()["clublog"]["old"]), (["clublog"], {"clublog": "403"}, True))

    async def test_clublog_from_before(self):
        """Whoever still has password and key: used as long as Club Log takes them, and the page asks for a token."""
        old = self.config["services"]["clublog"]
        self.config["services"]["clublog"] = {**old, "email": "a@example.org", "password": "app", "call": "OE1ABC", "key": "k"}
        self.assertTrue(self.up.info()["clublog"]["old"])
        self.qso()
        await self.until(lambda: self.states()["DL1ABC"] == {"clublog": "ok"})
        self.assertEqual((self.fake.clublog[0]["callsign"], self.fake.sent), ("OE1ABC", []))
        self.assertEqual(await self.up.save({"clublog": {"call": "OE1ABC", "token": ""}}), {"clublog": "clnew"})
        self.assertEqual(await self.up.save({"clublog": self.both()["clublog"]}), {"clublog": "ok"})
        now = self.config["services"]["clublog"]
        self.assertEqual((now["email"], now["password"], now["key"], self.up.info()["clublog"]["old"]), ("", "", "", False))

    async def test_checks(self):
        async def word(**conf):
            return (await self.up.save({"wavelog": {"url": self.url, "key": "wl-good", **conf}}))["wavelog"]
        self.assertEqual(await word(key="wl-bad"), "key")
        self.assertEqual(await word(url="ftp://x y"), "url")
        self.assertEqual(await word(url="http://127.0.0.1:%d" % device.free_port()), "network")
        self.fake.rights = "r"
        self.assertEqual(await word(), "readonly")
        self.assertFalse(self.up.ready("wavelog"))
        self.fake.rights = "rw"
        self.assertEqual(await word(station="3"), "ok")
        self.assertEqual(self.config["services"]["wavelog"]["station"], "3")
        self.assertEqual(await word(key=""), "ok")  # kept
        self.assertEqual(await word(url=self.url.replace("127.0.0.1", "localhost"), key=""), "key")  # but not for another server
        self.assertEqual((await self.up.save({"clublog": {"call": "OE1ABC", "token": "k"}}))["clublog"], "cltoken")
        text = str(self.up.info())
        self.assertNotIn("wl-good", text)

    async def test_simulation_keeps_its_qsos(self):
        await end(self.task)
        self.start(True)
        await self.up.save(self.both())
        new = self.qso()
        await asyncio.sleep(0.3)
        self.assertEqual((self.states()["DL1ABC"], self.fake.wavelog, self.fake.agents), ({}, [], []))
        with self.assertRaises(upload.UploadError):
            self.up.send(new, "clublog")
        self.up.send(new, "wavelog")
        await self.until(lambda: self.states()["DL1ABC"] == {"wavelog": "ok"})


class StubRig:
    def __init__(self):
        self.state = {"status": "online", "freq": 14205000, "ptt": False}
        self.ptt_known = True

    def knows_ptt(self):
        return self.ptt_known

    def tx_freq(self):
        return self.state["freq"]


class DeviceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.mkdtemp()
        self.config, self.changed = Config(self.dir), asyncio.Event()
        self.close = []

    async def test_which_vfo_counts(self):
        radio = rig.Rig(Config(tempfile.mkdtemp()), True)
        own, other = {"freq": 14200000, "mode": "USB", "width": 2400}, {"freq": 14250000, "mode": "CW", "width": 500}
        radio.state.update(own, vfo="A", other=other)
        self.assertEqual(radio.sending(), [own])
        radio.state.update(split=True, tx="B")
        self.assertEqual((radio.sending(), radio.tx_freq()), ([other], 14250000))
        radio.state["vfo"] = "B"  # contradictory: both have to be allowed
        self.assertEqual(radio.sending(), [own, other])
        radio.state.update(vfo="A", other=None)
        self.assertEqual(radio.sending(), [None])
        config = Config(tempfile.mkdtemp())
        config["tx"]["limits"] = False
        self.assertEqual(tx.Transmitter(config, True, radio, None, None, asyncio.Event())._band(), "tx_split")

    async def asyncTearDown(self):
        for item in self.close:
            await item.stop()
        shutil.rmtree(self.dir, True)

    async def until(self, check, seconds=12):
        for _ in range(seconds * 20):
            if check():
                return
            await asyncio.sleep(0.05)
        self.fail("took too long")

    async def beam(self, kind=FakeUltrabeam, **conf):
        fake, radio = kind(), StubRig()
        self.addCleanup(fake.close)
        self.config["antenna"].update({"enabled": True, "port": fake.port, **conf})
        antenna = ultrabeam.Ultrabeam(self.config, False, radio, self.changed)
        antenna.start()
        self.close.append(antenna)
        await self.until(lambda: antenna.state["status"] == "online")
        return antenna, fake, radio

    async def test_beam_waits_then_follows(self):
        antenna, fake, radio = await self.beam()
        radio.state["freq"] = 21200000  # already there when EasyRIG connects
        antenna._hold, antenna._base = True, None
        await self.until(lambda: antenna.state["note"] == "wait")
        await asyncio.sleep(2)
        self.assertEqual(fake.heard, [])  # nothing moves by itself
        radio.state["freq"] = 21250000
        await self.until(lambda: fake.khz == 21250)
        radio.state["freq"] = 21280000  # less than the step
        await asyncio.sleep(2)
        self.assertEqual(fake.khz, 21250)
        radio.state["freq"] = 7100000
        await self.until(lambda: antenna.state["note"] == "range")
        self.assertEqual(fake.khz, 21250)

    async def test_beam_never_moves_while_transmitting(self):
        antenna, fake, radio = await self.beam()
        antenna._hold = False
        radio.state["ptt"] = True
        radio.state["freq"] = 28500000
        await asyncio.sleep(2)
        for msg in ({"cmd": "tune"}, {"cmd": "dir", "value": 1}, {"cmd": "retract"}):
            self.assertEqual(await antenna.command(msg), "ant_tx")
        self.assertEqual(fake.heard, [])
        radio.state["ptt"] = False
        await self.until(lambda: fake.khz == 28500)
        radio.ptt_known = False
        radio.state["freq"] = 14200000
        await self.until(lambda: antenna.state["note"] == "noptt")
        await asyncio.sleep(1.5)
        self.assertEqual(fake.khz, 28500)

    async def test_beam_commands(self):
        antenna, fake, radio = await self.beam(follow=False)
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 2}), "")
        self.assertEqual((fake.khz, fake.dir), (14200, 2))
        radio.state["freq"] = 18130000
        await asyncio.sleep(2)
        self.assertEqual(fake.khz, 14200)
        self.assertEqual(await antenna.command({"cmd": "tune"}), "")
        self.assertEqual((fake.khz, fake.dir), (18130, 2))
        self.assertEqual(await antenna.command({"cmd": "retract"}), "")
        await self.until(lambda: antenna.state["khz"] == 0)
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 0}), "ant_retracted")
        for bad in ({"cmd": "dir", "value": 7}, {"cmd": "x"}, {"cmd": "dir"}):
            self.assertEqual(await antenna.command(bad), "invalid")

    async def test_beam_retracted(self):
        """The old controller goes on telling the last frequency; the elements are in nevertheless."""
        antenna, fake, radio = await self.beam()
        guard = types.SimpleNamespace(antenna=antenna, rig=types.SimpleNamespace(tx_freq=lambda: radio.state["freq"]))
        radio.state["freq"] = 14200000
        await self.until(lambda: antenna.state["note"] == "")
        self.assertEqual(tx.Transmitter._antenna(guard), "")
        self.assertEqual(await antenna.command({"cmd": "retract"}), "")
        await self.until(lambda: not antenna.state["moving"])
        self.assertFalse(antenna.resting())  # it may only be a short break
        await self.until(antenna.resting)
        self.assertEqual((fake.khz, antenna.state["khz"], self.config["antenna"]["retracted"]), (14200, 0, 14200))
        self.assertEqual(tx.Transmitter._antenna(guard), "tx_antenna")  # no transmitting into it
        fake.heard.clear()
        radio.state["freq"] = 21200000  # following must not move them out again
        await self.until(lambda: antenna.state["note"] == "retracted")
        await asyncio.sleep(2)
        self.assertEqual((fake.heard, antenna.state["khz"]), ([], 0))
        await antenna.restart()
        await self.until(lambda: antenna.state["status"] == "online")
        self.assertEqual(antenna.state["khz"], 0)  # still known after a restart
        radio.state["freq"] = 14200000
        self.assertEqual(await antenna.command({"cmd": "tune"}), "")  # the same frequency as before
        self.assertEqual((antenna.state["khz"], self.config["antenna"]["retracted"]), (14200, 0))
        # Moved out at the controller: on another band, or on the same one, which only the motors tell.
        self.assertEqual(await antenna.command({"cmd": "retract"}), "")
        fake.khz = 21200
        await self.until(lambda: antenna.state["khz"] == 21200)
        await self.until(lambda: not antenna.state["moving"])
        self.assertEqual(await antenna.command({"cmd": "retract"}), "")
        await self.until(lambda: antenna._away["done"])
        self.assertEqual(antenna.state["khz"], 0)
        fake.since = time.monotonic() + 2  # real motors take longer than the half second between two questions
        await self.until(lambda: antenna.state["khz"] == 21200)
        self.assertEqual(self.config["antenna"]["retracted"], 0)

    async def test_beam_offset(self):
        antenna, fake, radio = await self.beam()
        radio.state["freq"] = 14100000
        await self.until(lambda: antenna.state["note"] == "wait" or fake.khz == 14100)
        radio.state["freq"] = 14200000
        await self.until(lambda: antenna.state["khz"] == 14200)
        # By hand, once: stays until the radio moves on.
        self.assertEqual(await antenna.command({"cmd": "nudge", "value": 50}), "")
        self.assertEqual(await antenna.command({"cmd": "nudge", "value": 25}), "")
        await asyncio.sleep(2)
        self.assertEqual((fake.khz, antenna.state["offset"]), (14275, 0))
        # The offset takes that over and stays for the other frequencies.
        self.assertEqual(await antenna.command({"cmd": "offset", "value": True}), "")
        self.assertEqual(antenna.state["offset"], 75)
        radio.state["freq"] = 21200000
        await self.until(lambda: fake.khz == 21275)
        self.assertEqual(await antenna.command({"cmd": "nudge", "value": -100}), "")
        self.assertEqual((fake.khz, antenna.state["offset"], self.config["antenna"]["offset"]), (21175, -25, -25))
        await antenna.command({"cmd": "nudge", "value": -100})
        radio.state["freq"] = 14000000
        await self.until(lambda: fake.khz == 13900)  # not below what the antenna can do
        # Not while transmitting, and then nothing is remembered.
        radio.state["ptt"] = True
        self.assertEqual(await antenna.command({"cmd": "nudge", "value": 25}), "ant_tx")
        self.assertEqual(await antenna.command({"cmd": "offset", "value": False}), "")
        await asyncio.sleep(1)
        self.assertEqual((fake.khz, antenna.state["offset"], antenna.state["offset_on"]), (13900, 0, False))
        radio.state["ptt"] = False
        await self.until(lambda: fake.khz == 14000)  # back to the radio
        for bad in (33, "25", None, [25]):
            self.assertEqual(await antenna.command({"cmd": "nudge", "value": bad}), "invalid")

    async def test_rcu06(self):
        antenna, fake, radio = await self.beam(FakeRcu06, follow=False, range="40")
        self.assertEqual((antenna.state["model"], antenna.state["range"], antenna.state["dir"]), ("Ultrabeam RCU-06", [14000, 52999], 0))
        radio.state["freq"] = 7100000
        self.assertEqual(await antenna.command({"cmd": "tune"}), "ant_range")
        radio.state["freq"] = 21300000
        self.assertEqual(await antenna.command({"cmd": "tune"}), "")
        self.assertEqual((fake.khz, antenna.state["moving"], antenna.state["progress"]), (21300, True, 50))
        # Slow, but it counts as moving and is not asked again once somebody transmits.
        fake.deaf = 1
        radio.state["freq"] = 28400000
        self.assertEqual(await antenna.command({"cmd": "tune"}), "")
        self.assertEqual(fake.khz, 28400)
        await self.until(lambda: not antenna.state["moving"])
        fake.deaf, fake.heard = 9, []
        radio.state["freq"] = 24900000
        task = asyncio.ensure_future(antenna.command({"cmd": "tune"}))
        await asyncio.sleep(0.6)
        self.assertTrue(antenna.state["moving"])
        radio.state["ptt"] = True
        self.assertEqual(await task, "ant_tx")
        self.assertEqual((len(fake.heard), fake.khz), (1, 28400))
        radio.state["ptt"], fake.deaf = False, 0
        self.assertEqual(await antenna.command({"cmd": "retract"}), "")
        self.assertEqual((fake.khz, fake.asked), (0, {1, 2, 3, 10}))  # nothing else, like calibrating

    def test_steppir_packets(self):
        self.assertEqual(steppir.command(21347, 1, steppir.MOVE), bytes.fromhex("4041002092AC004031300D"))  # the example of SteppIR
        for khz in (3400, 13900, 16705, 33539, 54000):  # some contain the end of a packet or its beginning
            packet = steppir.command(khz, 2, steppir.MOVE)
            for n in range(len(packet)):
                first, rest = steppir.frames(b"\r@A" + packet[:n])
                second, rest = steppir.frames(rest + packet[n:] + b"@")
                self.assertEqual((first + second, rest), ([packet], b"@"))
            self.assertEqual((steppir.status(packet)["khz"], steppir.status(packet)["dir"]), (khz, 2))

    async def test_steppir(self):
        antenna, fake, radio = await self.beam(FakeSteppir, ctl="sir", range="40")
        self.assertEqual((antenna.state["model"], self.config["antenna"]["baud"], antenna.state["khz"]), ("SteppIR", 4800, 14200))
        radio.state["freq"] = 21200000
        antenna._hold, antenna._base = True, None
        await self.until(lambda: antenna.state["note"] == "wait")
        await asyncio.sleep(1.5)
        self.assertEqual(fake.heard, [])  # nothing moves by itself
        radio.state["freq"] = 21300000
        await self.until(lambda: fake.hz == 21300000)
        self.assertEqual([d[8:9] for d in fake.heard], [b"R", b"1"])
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 1}), "")
        self.assertEqual((fake.hz, fake.dir, antenna.state["dir"], antenna.state["moving"]), (21300000, 0x40, 1, True))
        await self.until(lambda: not antenna.state["moving"])
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 3}), "invalid")
        heard = len(fake.heard)
        radio.state["ptt"] = True
        for msg in ({"cmd": "tune"}, {"cmd": "dir", "value": 0}, {"cmd": "retract"}):
            self.assertEqual(await antenna.command(msg), "ant_tx")
        self.assertEqual(len(fake.heard), heard)
        radio.state["ptt"], fake.stubborn = False, True
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 2}), "ant_steppir")
        fake.stubborn = False
        self.assertEqual(await antenna.command({"cmd": "retract"}), "")
        self.assertEqual((fake.hz, fake.track, antenna.state["khz"]), (0, False, 0))
        await self.until(lambda: antenna.state["note"] == "retracted")
        self.assertEqual(await antenna.command({"cmd": "tune"}), "")
        self.assertEqual((fake.hz, fake.track), (21300000, True))

    async def test_steppir_vertical(self):
        antenna, fake, radio = await self.beam(FakeSteppir, ctl="sir", vert=True, baud=4800, follow=False)
        fake.dir = 0x40  # chosen at the controller, but this antenna cannot do it
        await self.until(lambda: antenna.state["dir"] == 1)
        radio.state["freq"] = 18100000
        self.assertEqual(await antenna.command({"cmd": "tune"}), "")
        self.assertEqual((fake.hz, fake.dir), (18100000, 0))
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 3}), "")
        self.assertEqual(fake.dir, 0x20)
        self.assertEqual(await antenna.command({"cmd": "dir", "value": 1}), "invalid")

    def test_beam_packets(self):
        for data in (b"", bytes(range(240, 256)), b"\xf5\xfa\xf6"):
            self.assertEqual(ultrabeam.Decoder().feed(b"xx" + ultrabeam.pack(5, 3, data)), [(5, 3, data)])

    @unittest.skipUnless(hamlib.tool("rotctld"), "Hamlib is missing")
    async def test_rotator(self):
        fake = FakeRotator()
        self.addCleanup(fake.close)
        self.config["rotor"].update({"enabled": True, "model": 601, "maker": "Yaesu", "name": "GS-232A", "port": fake.port, "offset": 10})
        turner = rotor.Rotor(self.config, False, self.changed)
        turner.start()
        self.close.append(turner)
        await self.until(lambda: turner.state["status"] == "online")
        self.assertEqual(turner.state["az"], 100)
        self.assertEqual(await turner.command({"cmd": "turn", "value": 200}), "")
        self.assertEqual(turner.state["target"], 200)
        await self.until(lambda: turner.state["az"] == 200 and turner.state["target"] is None)
        self.assertEqual(fake.to, 190)
        self.assertEqual(await turner.command({"cmd": "turn", "value": 350}), "")
        self.assertEqual(await turner.command({"cmd": "stop"}), "")
        self.assertIsNone(turner.state["target"])
        self.assertIn("S", fake.heard)
        self.assertEqual(await turner.command({"cmd": "turn", "value": 361}), "invalid")
        # Nobody has chosen a speed: it is left as it is at the controller.
        self.assertEqual((turner.state["speeds"], turner.state["speed"], fake.speed), ([1, 4], None, None))
        self.assertEqual(await turner.command({"cmd": "speed", "value": 3}), "")
        self.assertEqual((turner.state["speed"], fake.speed, Config(self.config.dir)["rotor"]["speed"]), (3, 3, 3))
        self.assertEqual(await turner.command({"cmd": "speed", "value": 5}), "invalid")

    @unittest.skipUnless(hamlib.tool("rotctld"), "Hamlib is missing")
    async def test_rotator_speed_after_a_restart(self):
        fake = FakeRotator("B")
        self.addCleanup(fake.close)
        self.config["rotor"].update({"enabled": True, "model": 603, "maker": "Yaesu", "name": "GS-232B", "port": fake.port, "speed": 2})
        turner = rotor.Rotor(self.config, False, self.changed)
        turner.start()
        self.close.append(turner)
        await self.until(lambda: turner.state["status"] == "online")
        self.assertEqual((turner.state["speed"], fake.speed), (2, 2))

    async def test_rotator_speed_is_shown_whenever_there_is_one(self):
        class Link:
            def __init__(self, lost, level="SPEED(1..4/1)"):
                self.lost, self.level, self.told = list(lost), level, []

            async def ask(self, command, timeout=0):
                self.told.append(command)
                if self.lost and command.startswith(self.lost[0]):
                    self.lost.pop(0)
                    raise rotor.RigError(-5)
                return {"Set level": self.level}
        self.config["rotor"]["speed"] = 3
        for link, speeds, last in ((Link([]), [1, 4], "set_level SPEED 3"), (Link(["dump", "dump"]), [1, 4], "set_level SPEED 3"),
                                   (Link(["set", "set", "set"]), [1, 4], "set_level SPEED 3"), (Link([], ""), None, "dump_caps")):
            turner = rotor.Rotor(self.config, False, self.changed)
            turner._reset("online")
            turner._link = link
            with mock.patch("asyncio.sleep", mock.AsyncMock()):
                await turner._speeds()
            self.assertEqual((turner.state["speeds"], link.told[-1]), (speeds, last))

    async def test_simulated_rotator_avoids_its_stop(self):
        sim = rotor.SimRotor(180)
        self.assertEqual(float((await sim.ask("get_pos"))["Azimuth"]), 315)
        await sim.ask("set_pos 170 0")
        sim.then -= 5
        self.assertGreater(float((await sim.ask("get_pos"))["Azimuth"]), 340)  # through north, not through south

    async def test_rotator_uses_its_overlap(self):
        conf = self.config["rotor"]
        conf.update({"enabled": True, "model": 603, "maker": "Yaesu", "name": "GS-232B"})
        self.assertEqual((conf["stop"], conf["overlap"]), (0, 0))

        class Link:
            def __init__(self):
                self.told = []

            async def ask(self, command, timeout=0):
                self.told.append(command.split()[1])
                return {}
        for overlap, offset, high, raw, want, told in (
                (0, 0, 450, 350, 20, "20.0"), (45, 0, 450, 350, 20, "380.0"), (45, 0, 450, 350, 0, "360.0"), (45, 0, 450, 350, 60, "60.0"),
                (45, 0, 450, 100, 20, "20.0"), (45, 0, 450, 380, 30, "390.0"), (45, 0, 450, 380, 340, "340.0"), (45, 0, 360, 350, 20, "20.0"),
                (45, 10, 450, 350, 20, "10.0")):
            conf.update({"overlap": overlap, "offset": offset})
            turner = rotor.Rotor(self.config, False, self.changed)
            turner._reset("online")
            turner._link, turner._low, turner._high, turner._raw = Link(), -180.0, float(high), float(raw)
            self.assertEqual(await turner.command({"cmd": "turn", "value": want}), "")
            self.assertEqual((turner._link.told, turner.state["target"]), ([told], want), (overlap, offset, high, raw, want))
        sim = rotor.SimRotor(0, 45)
        await sim.ask("set_pos 380 0")
        sim.then -= 60
        self.assertEqual(float((await sim.ask("get_pos"))["Azimuth"]), 380)

    def test_wind_is_nobody_at_the_control_box(self):
        def last(angles, own=lambda i: False):
            hand, before, still, seen = rotor.ByHand(), None, -9.0, []
            for i, az in enumerate(angles):  # every 0.4 seconds, like the polling
                if before is None or rotor.apart(az, before) >= 0.5:
                    still, before = i * 0.4 if before is not None else -9.0, az
                seen.append(hand.check(az % 360, i * 0.4 - still < 2, own(i), i * 0.4))
            return seen
        self.assertFalse(any(last([(0, 2, 4, 1, -3, -4, -1)[i % 7] for i in range(300)])))  # swaying around north
        self.assertFalse(any(last([100] * 10 + [103, 109, 110, 104] + [100] * 30)))  # a gust
        turning = last([100] * 10 + [100 + 2.4 * i for i in range(30)] + [170] * 10)
        self.assertFalse(any(turning[:18]))
        self.assertTrue(all(turning[22:40]))
        self.assertFalse(turning[-1])
        self.assertFalse(any(last([100 + 2.4 * i for i in range(30)] + [172] * 10, lambda i: i < 30)))  # turned by EasyRIG

    def test_net(self):
        """Stations check in, are called in turn for several rounds, and go into the log once."""
        from easyrig import net
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        one = net.Net(folder)
        do = lambda action, **data: one.step(action, data, (3700000, "LSB"), lambda call: {"name": "Eva"} if call == "OE1QC" else {})
        on = lambda: (lambda n: (next((r["call"] for r in n["rows"] if r["id"] == n["at"]), None), next((r["call"] for r in n["rows"] if r["id"] == n["then"]), None)))(one.show()["net"])
        number = lambda call: next(r["id"] for r in one.show()["net"]["rows"] if r["call"] == call)
        with self.assertRaisesRegex(net.NetError, "net_none"):
            do("in", call="OE1QA")
        with self.assertRaisesRegex(net.NetError, "net_name"):
            one.start("  ", "own")
        one.start("Alpen  Runde", "own")
        with self.assertRaisesRegex(net.NetError, "net_runs"):
            one.start("x", "own")
        self.assertEqual(on(), (None, None))
        do("in", call="oe1qa", name="Hans", sent="59", rcvd="57", comment="mobil")
        for call in ("OE1QB", "OE1QC", "OE1QD"):
            do("in", call=call, sent="59")
        for bad, word in (("OE1QB", "net_twice"), ("QQ", "call"), ("ABC", "call"), ("OE1<A", "call")):
            with self.assertRaisesRegex(net.NetError, word):
                do("in", call=bad)
        self.assertEqual(on(), ("OE1QA", "OE1QB"))
        do("done", id=number("OE1QA"))
        do("later", id=number("OE1QB"))  # does not answer
        self.assertEqual(on(), ("OE1QC", "OE1QD"))
        do("move", id=number("OE1QD"), up=True)  # the one who is talking stays
        self.assertEqual(on(), ("OE1QC", "OE1QD"))
        do("done", id=number("OE1QC"))
        do("in", call="OE1QE")  # late, but before those put off
        self.assertEqual(on(), ("OE1QD", "OE1QE"))
        do("done", id=number("OE1QD"))
        do("done", id=number("OE1QE"))
        self.assertEqual(on(), ("OE1QB", None))
        do("done", id=number("OE1QB"))
        self.assertEqual(on(), (None, None))
        do("round")
        self.assertEqual((one.show()["net"]["round"], on()), (2, ("OE1QA", "OE1QB")))
        do("gone", id=number("OE1QA"))
        self.assertEqual(on(), ("OE1QB", "OE1QD"))
        do("pick", id=number("OE1QE"))
        self.assertEqual(on(), ("OE1QE", "OE1QB"))
        do("done", id=number("OE1QE"))
        self.assertEqual(on(), ("OE1QB", "OE1QD"))
        do("in", call="OE1QA")  # is back, still only once
        self.assertEqual(len(one.show()["net"]["rows"]), 5)
        do("edit", id=number("OE1QC"), qth="Linz", name="Anna", fill=True)
        do("edit", id=number("OE1QD"), call="OE1QF/P")
        with self.assertRaisesRegex(net.NetError, "net_twice"):
            do("edit", id=number("OE1QC"), call="OE1QA")
        do("drop", id=number("OE1QE"))
        for bad in ("explode", "done"):
            with self.assertRaises(net.NetError):
                do(bad, id=99)
        again = list(net.Net(folder).qsos())  # as after a power failure
        self.assertEqual([(q["call"], q["name"], q["qth"]) for q in again], [("OE1QA", "Hans", ""), ("OE1QB", "", ""), ("OE1QF/P", "", ""), ("OE1QC", "Eva", "Linz")])
        self.assertEqual((again[0]["comment"], again[1]["comment"], again[0]["freq"], again[0]["mode"], again[0]["rst_rcvd"]), ("Net: Alpen Runde, mobil", "Net: Alpen Runde", 3700000, "LSB", "57"))
        one.finish()
        self.assertEqual(one.show(), {"net": None, "names": ["Alpen Runde"]})
        (folder / "net.json").write_text("{broken")
        self.assertEqual(one.show(), {"net": None, "names": []})

    def test_end_stop_of_older_settings(self):
        for enabled, model, kept in ((False, 0, 0), (True, 603, 180), (False, 603, 180)):
            self.config["rotor"].update({"enabled": enabled, "model": model, "stop": 180})
            self.config.save()
            self.assertEqual(Config(self.config.dir)["rotor"]["stop"], kept)

    def test_front_end_of_the_makers(self):
        radios = {r["id"]: r["caps"] for r in hamlib.devices()["radios"]}
        names = lambda model, what: [name for _, name in rig.web_caps(radios[model], model)["front"].get(what, [])]
        for model, amp, att in ((1042, ["IPO", "AMP1", "AMP2"], ["", "6", "12", "18"]), (1036, ["IPO", "AMP"], ["", "12"]), (1032, ["IPO1", "AMP1", "AMP2"], ["", "6", "12", "18"]),
                                (3073, ["", "1", "2"], ["", "20"]), (3081, ["", "INT", "EXT"], ["", "10"]), (3090, ["", "ON"], ["", "20"]), (2037, ["", "ON"], ["", "12"]),
                                (2041, [], ["", "6", "12", "18"]), (1041, [], [])):
            self.assertEqual((names(model, "PREAMP"), names(model, "ATT")), (amp, att), model)
        for model, caps in radios.items():
            for what, places in rig.web_caps(caps, model)["front"].items():
                self.assertEqual(len(places), len(caps["preamp" if what == "PREAMP" else "att"]) + 1 if model != 3090 else 2, (model, what))

    async def test_switching_the_front_end(self):
        self.config["rig"].update({"model": 3073, "maker": "Icom", "name": "IC-7300"})
        radio = rig.Rig(self.config, True)
        await radio._connect()
        task = asyncio.ensure_future(radio._poll())
        await self.until(lambda: radio.state["status"] == "online")
        self.assertEqual(radio.state["front"], {"PREAMP": 0, "ATT": 0})
        self.assertEqual(await radio.command({"cmd": "front", "name": "ATT", "value": 20}), "")
        real = radio._link.ask

        async def either_or(command, timeout=0):  # like the real one: the preamplifier switches the attenuator off
            if command.startswith("set_level PREAMP"):
                radio._link.level["ATT"] = 0
            return await real(command, timeout)
        radio._link.ask = either_or
        self.assertEqual(await radio.command({"cmd": "front", "name": "PREAMP", "value": 2}), "")
        self.assertEqual(radio.state["front"], {"PREAMP": 2, "ATT": 0})
        for bad in ({"name": "ATT", "value": 6}, {"name": "RFPOWER", "value": 0}, {"name": "ATT"}, {"value": 0}):
            self.assertEqual(await radio.command({"cmd": "front", **bad}), "invalid")
        radio._link.level["PREAMP"] = 1  # switched at the radio
        await self.until(lambda: radio.state["front"]["PREAMP"] == 1)
        await end(task)

    async def test_every_model_in_the_simulation(self):
        for entry in hamlib.devices()["radios"]:
            self.config["rig"] = {**self.config["rig"], "model": entry["id"], "maker": entry["maker"], "name": entry["name"]}
            radio = rig.Rig(self.config, True)
            await radio._connect()
            task = asyncio.ensure_future(radio._poll())
            await asyncio.sleep(0.03 + 0.004 * len(radio.caps["levels"]))
            self.assertFalse(task.done() and task.exception(), entry)
            await end(task)
            self.assertEqual(set(radio.state["levels"]) - set(radio.caps["levels"]), set())

    def test_settings(self):
        rotors = hamlib.devices()["rotors"]
        good = rotor.check_settings({"enabled": True, "model": 601, "port": "/dev/ttyUSB1", "stop": "180", "beam": 60}, rotors, False)
        self.assertEqual((good["name"], good["stop"]), ("GS-232A", 180))
        self.assertIsNone(good["park"])
        self.assertEqual((good["overlap"], rotor.check_settings({"enabled": True, "model": 601, "port": "/dev/ttyUSB1", "beam": 60, "overlap": "45"}, rotors, False)["overlap"]), (0, 45))
        for park, kept in (("", None), ("0", 0), ("90", 90), (360, 0)):
            self.assertEqual(rotor.check_settings({"enabled": True, "model": 601, "port": "/dev/ttyUSB1", "beam": 60, "park": park}, rotors, False)["park"], kept)
        with self.assertRaises(ValueError):
            rotor.check_settings({"enabled": True, "model": 601, "port": "/dev/ttyUSB1", "beam": 60, "park": 400}, rotors, False)
        for bad in ({"model": 1}, {"model": 601, "port": ""}, {"model": 601, "port": "/etc/x", "beam": 60}, {"model": 601, "port": "/dev/x", "beam": 0}):
            with self.assertRaises(ValueError):
                rotor.check_settings({"enabled": True, **bad}, rotors, False)
        with self.assertRaises(ValueError):
            ultrabeam.check_settings({"enabled": True, "port": "/dev/ttyUSB0", "range": "160", "step": 50}, False)
        with self.assertRaises(ValueError):
            ultrabeam.check_settings({"enabled": True, "ctl": "x", "port": "/dev/ttyUSB0", "range": "80", "step": 50}, False)


class OwnSpotTest(unittest.IsolatedAsyncioTestCase):
    """Own spots, against an invented node."""

    async def asyncSetUp(self):
        self.dir, self.heard, self.echo = Path(tempfile.mkdtemp()), [], True
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.server = await asyncio.start_server(self.node, "127.0.0.1", 0)
        self.config = Config(self.dir)
        self.config["station"]["call"] = "OE1ABC"
        self.config["cluster"].update(enabled=True, host="127.0.0.1", port=self.server.sockets[0].getsockname()[1], call="")
        self.cluster = cluster.Cluster(self.config, False, asyncio.Event())

    async def asyncTearDown(self):
        await self.cluster.stop()
        self.server.close()

    async def node(self, reader, writer):
        writer.write(b"login: ")
        who = (await reader.readline()).decode().strip()
        writer.write(b"Hello\r\n%s de NODE>\r\n" % who.encode())
        while True:
            line = (await reader.readline()).decode("latin-1")
            if not line:
                return
            self.heard.append(line.strip())
            if line.startswith("DX ") and self.echo:
                _, khz, call, *text = line.split()
                writer.write(("DX de %s: %s %s %s %sZ\r\n" % (who, khz, call, " ".join(text), time.strftime("%H%M", time.gmtime()))).encode())

    async def online(self):
        self.cluster.start()
        for _ in range(100):
            if self.cluster.state["status"] == "online" and "show/dx 100" in self.heard:
                return
            await asyncio.sleep(0.1)
        self.fail(self.cluster.state)

    async def test_spot(self):
        with self.assertRaises(cluster.SpotError) as caught:
            await self.cluster.spot(14205, "K1ABC", "")
        self.assertEqual(str(caught.exception), "dx_offline")
        await self.online()
        self.assertEqual(self.cluster.state["as"], "OE1ABC")
        self.assertEqual(await self.cluster.spot("14205.04", "k1abc", "CW\r\nBYE \x07"), "seen")
        self.assertEqual(self.heard[-1], "DX 14205.0 K1ABC CW BYE")
        with self.assertRaises(cluster.SpotError) as caught:
            await self.cluster.spot(14205, "K1ABC", "")
        self.assertEqual(str(caught.exception), "dx_wait")
        self.cluster._last, self.echo = -cluster.PAUSE, False
        self.assertEqual(await self.cluster.spot(7012, "K1ABC/P", ""), "sent")
        for khz, call, word in (("x", "K1ABC", "dx_khz"), (0, "K1ABC", "dx_khz"), (7000, "K1 ABC", "call"), (7000, "ABCDE", "call")):
            with self.assertRaises(cluster.SpotError) as caught:
                await self.cluster.spot(khz, call, "")
            self.assertEqual(str(caught.exception), word)

    async def test_logged_in_twice(self):
        """A node has each callsign only once and throws the other one out. The page says so, but not for any other trouble."""
        says, seen = [], []

        async def node(reader, writer):
            writer.write(b"login: ")
            await reader.readline()
            writer.write(b"Hello\r\n%sOE1ABC de NODE>\r\n" % (says.pop(0) if says else b""))
            await asyncio.sleep(0.2)
            writer.close()

        self.server.close()
        self.server = await asyncio.start_server(node, "127.0.0.1", 0)
        self.config["cluster"]["port"] = self.server.sockets[0].getsockname()[1]

        async def errors(count):
            seen.clear()
            reset = self.cluster._reset

            def note(status="connecting", error=""):
                reset(status, error)
                seen.extend([error] if status == "offline" else [])

            with mock.patch.object(self.cluster, "_reset", note), mock.patch.object(cluster, "RETRY", (0.1,)):
                self.cluster.start()
                for _ in range(200):
                    if len(seen) >= count:
                        break
                    await asyncio.sleep(0.05)
                await self.cluster.stop()
            return seen[:count]

        self.assertEqual(await errors(3), ["dx_offline", "dx_twice", "dx_twice"])
        says.append(b"Sorry, OE1ABC is already connected\r\n")
        self.assertEqual(await errors(1), ["dx_twice"])  # the node has said it itself
        self.server.close()
        await asyncio.sleep(0.1)
        self.assertEqual(await errors(3), ["dx_offline"] * 3)  # nobody there

    async def test_callsign_of_the_club(self):
        """Never with a callsign that is not that of the club."""
        self.config["club"].update(on=True, call="OE4XYZ")
        self.config["cluster"]["call"] = "OE1ABC"
        await self.online()
        with self.assertRaises(cluster.SpotError) as caught:
            await self.cluster.spot(14205, "K1ABC", "")
        self.assertEqual((str(caught.exception), [x for x in self.heard if x.startswith("DX")]), ("dx_who", []))
        await self.cluster.stop()
        self.heard.clear()
        self.config["cluster"]["call"] = "OE4XYZ-2"
        await self.online()
        self.assertEqual(await self.cluster.spot(14205, "K1ABC", "x"), "seen")  # OE4XYZ-2 is the same station


class FakeBox:
    """Something on a serial port that answers what a function tells it to."""

    def __init__(self, answer):
        self.master, self.slave = pty.openpty()
        tty.setraw(self.slave)
        self.port, self.heard, self.answer = os.ttyname(self.slave), b"", answer
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            while True:
                data = os.read(self.master, 200)
                self.heard += data
                back = self.answer(data)
                if back:
                    os.write(self.master, back)
        except OSError:
            pass

    def close(self):
        for fd in (self.master, self.slave):
            os.close(fd)


class DeviceFinderTest(unittest.IsolatedAsyncioTestCase):
    """The ports of rotator and antenna. Nothing may move, and a PACTOR modem gets no commands."""

    def box(self, answer):
        box = FakeBox(answer)
        self.addCleanup(box.close)
        return box

    @unittest.skipUnless(hamlib.tool("rotctl"), "Hamlib is missing")
    async def test_rotor(self):
        modem, silent = self.box(lambda d: b"\r\ncmd: " if b"\r" in d else b""), self.box(lambda d: b"")
        rotor = self.box(lambda d: b"AZ=123EL=000\r\n" if b"C2" in d else b"")
        ports = [{"id": b.port, "name": "USB%d" % i} for i, b in enumerate((modem, silent, rotor))] + [{"id": "/dev/gone", "name": "USB"}, {"id": silent.port, "name": "PXdragon DR-9400"}]
        found = await finder.find_rotor(603, 9600, ports)
        self.assertEqual((found["port"], found["baud"], found["az"]), (rotor.port, 9600, 123))
        self.assertEqual(modem.heard.replace(b"\r", b""), b"")  # nothing but ENTER
        self.assertNotRegex(rotor.heard, rb"[MWRLUD]")  # no command that turns
        with mock.patch.object(finder, "ROTORS", (9600,)):
            self.assertIsNone(await finder.find_rotor(603, 9600, ports, [rotor.port]))

    async def test_antenna(self):
        decoder = ultrabeam.Decoder()

        def answer(data):
            return b"".join(ultrabeam.pack(seq, 0, bytes([1, 0, 0, 14200 & 255, 14200 >> 8, 0, 0, 0, 0, 0])) for seq, com, _ in decoder.feed(data) if com == 1)
        controller, modem = self.box(answer), self.box(lambda d: b"cmd: " if b"\r" in d else b"")
        ports = [{"id": b.port, "name": "USB%d" % i} for i, b in enumerate((modem, controller))]
        found = await finder.find_antenna({"ctl": "ub", "vert": False, "range": "20", "step": 50}, ports)
        self.assertEqual((found["port"], found["model"], found["khz"]), (controller.port, "Ultrabeam", 14200))
        self.assertEqual({com for _, com, _ in ultrabeam.Decoder().feed(controller.heard)}, {1})  # only the status
        self.assertEqual(modem.heard.replace(b"\r", b""), b"")

    async def test_steppir(self):
        controller = self.box(lambda d: b"@A\0" + (1420000).to_bytes(3, "big") + b"\0\0\0\0\r" if b"?A" in d else b"")
        found = await finder.find_antenna({"ctl": "sir", "vert": False, "range": "20", "step": 50}, [{"id": controller.port, "name": "USB"}])
        self.assertEqual((found["port"], found["khz"]), (controller.port, 14200))
        self.assertNotIn(b"@A", controller.heard)


class FinderTest(unittest.IsolatedAsyncioTestCase):
    """The port of the transceiver."""

    def test_order(self):
        def port(name):
            return {"id": "/dev/serial/by-id/" + name, "name": name}
        cp = "usb-Silicon_Labs_CP2105_Dual_USB_to_UART_Bridge_Controller_01-if0%d-port0"
        ports = [port("usb-Prolific_PL2303"), port(cp % 1), port(cp % 0), {"id": "/dev/ttyAMA10", "name": "ttyAMA10"}, port("usb-FTDI_FT232R")]
        # The second port of the CP2105 keys the transmitter in many Yaesu radios: never touched.
        self.assertEqual([p["name"] for p in finder.order(ports, "FTDX-10")], [cp % 0, "usb-FTDI_FT232R", "usb-Prolific_PL2303"])
        self.assertEqual([p["name"] for p in finder.order(ports, "FTDX-10", [ports[4]["id"], ""])], [cp % 0, "usb-Prolific_PL2303"])
        icom = port("usb-Silicon_Labs_CP2102_USB_to_UART_IC-7300_03001234")
        self.assertEqual(finder.order([ports[2], icom], "IC-7300")[0], icom)
        self.assertTrue(finder.risky({"id": "/dev/simulation1", "name": "CP2105 Standard COM Port"}))

    def test_speeds(self):
        self.assertEqual(finder.speeds(4800, 38400), [38400, 9600, 19200, 4800])
        self.assertEqual(finder.speeds(300, 1200), [1200])

    @unittest.skipUnless(hamlib.tool("rigctl"), "Hamlib is missing")
    async def test_find(self):
        radio, (master, silent) = FakeRadio(), pty.openpty()
        ports = [{"id": os.ttyname(silent), "name": "CP2105 if00"}, {"id": radio.port, "name": "FT232R"}, {"id": "/dev/gone", "name": "USB"}]
        found = await finder.find(1042, "FTDX-10", ports, low=4800, high=38400)
        self.assertEqual((found["port"], found["baud"], found["freq"]), (radio.port, 38400, 14205000))
        self.assertFalse([x for x in radio.heard if x.startswith("TX") and x != "TX"])
        with mock.patch.object(finder, "LIMIT", 0):
            self.assertIsNone(await finder.find(1042, "FTDX-10", ports[:1], low=4800, high=38400))
        os.close(master)
        os.close(silent)


class EndTest(unittest.IsolatedAsyncioTestCase):
    async def test_swallowed_cancel(self):
        async def stubborn():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                pass
            await asyncio.sleep(60)
        task = asyncio.ensure_future(stubborn())
        await asyncio.sleep(0)
        await asyncio.wait_for(end(task, None), 5)
        self.assertTrue(task.done())


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.port = device.free_port()
        self.web = device.free_port() if getattr(self, "WEB", False) else 0
        self.server = Server(str(self.dir), True, self.port, self.web)
        self.code = self.server.config["setup_code"]
        self.task = asyncio.ensure_future(self.server.run())
        for _ in range(100):
            await asyncio.sleep(0.1)
            if (self.dir / "tls").exists():
                try:
                    _, w = await asyncio.open_connection("127.0.0.1", self.port)
                    w.close()
                    break
                except OSError:
                    pass
        # Checked against the installation's own CA, exactly as a browser does after the import.
        ca = next(p for p in (self.dir / "tls").glob("ca*") if "key" not in p.name and p.suffix in (".crt", ".pem"))
        self.tls = ssl.create_default_context(cafile=str(ca))
        self.http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=aiohttp.CookieJar(unsafe=True))
        self.base = "https://localhost:%d" % self.port
        self.own = {"Origin": self.base}

    async def asyncTearDown(self):
        await self.http.close()
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        shutil.rmtree(self.dir, True)

    async def post(self, path, data, **headers):
        async with self.http.post(self.base + path, json=data, headers={**self.own, **headers}) as r:
            return r.status, await r.json()

    async def login(self):
        self.assertEqual((await self.post("/api/setup", {"code": self.code, "password": PASSWORD, "call": "OE4JHW"}))[0], 200)

    async def test_locked_without_login(self):
        for path in ("/api/settings", "/api/log", "/api/models", "/api/update", "/api/lookup?call=K3JRZ", "/ws", "/ws/audio", "/api/log/export.adi"):
            async with self.http.get(self.base + path) as r:
                self.assertIn(r.status, (401, 403), path)
        async with self.http.get(self.base + "/") as r:
            self.assertEqual(r.status, 200)
            self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])

    async def test_one_page_hangs(self):
        """A page that takes nothing any more is cut off, and the others hear everything without waiting."""
        await self.login()
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as good, self.http.ws_connect(self.base + "/ws", headers=self.own) as bad:
            await good.receive_json(timeout=5)
            await bad.receive_json(timeout=5)
            stuck = list(self.server.sockets)[-1]

            async def never(data):
                await asyncio.sleep(60)
            with mock.patch("easyrig.app.PATIENCE", 4), mock.patch.object(type(stuck), "send_json", lambda ws, data, real=type(stuck).send_json: never(data) if ws is stuck else real(ws, data)):
                begun = time.monotonic()
                self.server._all_sent = asyncio.ensure_future(self.server._tell({"hello": 1}))
                while (await good.receive_json(timeout=3)).get("hello") != 1:
                    pass
                self.assertLess(time.monotonic() - begun, 2)
                while stuck in self.server.sockets:
                    await asyncio.sleep(0.1)
                self.assertLess(time.monotonic() - begun, 8)
            while (await bad.receive(timeout=5)).type not in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSING):
                pass  # its browser connects again

    async def test_receiver_hangs(self):
        """What stands still for one user must not stop the clicks of the others."""
        await self.login()

        async def never(on):
            await asyncio.sleep(600)
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as one, self.http.ws_connect(self.base + "/ws", headers=self.own) as other:
            with mock.patch.object(self.server.cwread, "receive", never), self.assertLogs("easyrig.tasks", "ERROR") as logs:
                begun = time.monotonic()
                await one.send_json({"dev": "page", "cmd": "cw"})
                await asyncio.sleep(0.3)
                await other.send_json({"dev": "page", "cmd": "psk"})
                await other.send_json({"dev": "rig", "cmd": "freq", "value": 14_111_000})
                while self.server.rig.state["freq"] != 14_111_000:
                    await asyncio.sleep(0.05)
                self.assertLess(time.monotonic() - begun, 4)
                while not self.server.psk.state["on"]:
                    await asyncio.sleep(0.05)
                self.assertLess(time.monotonic() - begun, 13)
            self.assertIn("cw", logs.output[0])
            self.assertIn("in never", logs.output[0])  # the log names the place

    async def test_goes_on_after_an_error(self):
        """An error while sending news must not leave all pages standing still."""
        await self.login()
        with mock.patch.object(self.server.tx, "look", side_effect=[KeyError("x")] + [None] * 10000):
            await asyncio.sleep(2)
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as ws:
            await ws.receive_json(timeout=5)
            await self.server._tell({"alive": 1})
            seen = [await ws.receive_json(timeout=5) for _ in range(4)]
            self.assertTrue(any("rig" in s for s in seen))
        async with self.http.get(self.base + "/api/diary") as r:
            self.assertEqual((r.status, r.headers["Content-Type"]), (200, "text/plain; charset=utf-8"))

    async def test_logins(self):
        await self.login()
        async def rows(query=""):
            async with self.http.get(self.base + "/api/logins" + query) as r:
                self.assertEqual(r.status, 200)
                return await r.json()
        await rows()  # the page is used: a visit begins
        for user, password in (("OE4JHW", "geheim-falsch"), ("hunter2-secret", "x")):
            self.server.config["club"]["on"] = True
            self.assertEqual((await self.post("/api/login", {"user": user, "password": password}))[0], 403)
        self.server.config["club"]["on"] = False
        got = await rows()
        self.assertEqual([(r["user"], r["failed"], r["now"], r["place"]) for r in got["rows"]], [("", "password", False, "local"), ("OE4JHW", "password", False, "local"), ("OE4JHW", "", True, "local")])
        self.assertEqual((got["users"], got["days"]), (["OE4JHW"], 90))
        self.assertEqual(len((await rows("?failed=1"))["rows"]), 2)
        self.assertEqual((await rows("?user=nobody"))["rows"], [])
        self.assertFalse([f for f in self.dir.glob("logins*") if b"geheim-falsch" in f.read_bytes() or b"hunter2" in f.read_bytes()])
        self.assertIsNone(server.FOR_USERS.fullmatch("GET /api/logins"))
        await self.post("/api/logout", {})
        self.assertFalse(any(r["now"] for r in self.server.logins.list()["rows"]))

    async def test_in_the_log(self):
        """The spots mark who is in the log already, and the open pages hear of every change."""
        await self.login()
        async def stations():
            async with self.http.get(self.base + "/api/worked") as r:
                return (await r.json())["days"]
        self.assertEqual(await stations(), {})
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as ws:
            async def told():
                while True:
                    got = await asyncio.wait_for(ws.receive_json(), 10)
                    if "book" in got:
                        return got["book"]["own"]
            first = await told()
            await self.post("/api/log", {"call": "OE/DL1ABC/P", "mode": "CW", "freq": 14030000})
            second = await told()
            self.assertNotEqual(first, second)
            other = sqlite3.connect(self.dir / "logbook.sqlite3")  # an import has its own connection
            with other:
                other.execute("UPDATE qso SET name = 'Eva'")
            other.close()
            self.assertNotEqual(await told(), second)
        today = time.strftime("%Y-%m-%d", time.gmtime())
        self.assertEqual(await stations(), {"OE/DL1ABC/P %s 20 m" % today: []})
        # Two parks in one QSO, another one later, another band, and long ago.
        for more in ({"pota": "CA-0001,ca-0002"}, {"sota": "VE1/NS-001", "mode": "SSB"}, {"freq": 7030000}):
            await self.post("/api/log", {"call": "VE1SK", "mode": "CW", "freq": 14310000, **more})
        found = await stations()
        self.assertEqual(found["VE1SK %s 20 m" % today], ["pota CA-0001", "pota CA-0002", "sota VE1/NS-001"])
        self.assertEqual(found["VE1SK %s 40 m" % today], [])
        # The day before is a day of its own, and what is older is of no use for spots.
        for days in (1, 3):
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - days * 86400))
            other = sqlite3.connect(self.dir / "logbook.sqlite3")
            with other:
                other.execute("UPDATE qso SET time = ? WHERE call = 'VE1SK'", (when,))
            other.close()
            found = await stations()
            self.assertEqual(sorted(k for k in found if k.startswith("VE1SK")), ["VE1SK %s 20 m" % when[:10], "VE1SK %s 40 m" % when[:10]] if days == 1 else [])

    async def test_connectors(self):
        await self.login()
        async def put(path, data):
            async with self.http.put(self.base + path, json=data, headers=self.own) as r:
                return await r.json()
        self.assertEqual(await put("/api/connectors", {}), {"error": "offline"})  # an FTDX10 has only one
        self.server.config["rig"].update(model=1040, maker="Yaesu", name="FTDX-101D")
        await self.server.rig.restart()
        for _ in range(60):
            await asyncio.sleep(0.1)
            if self.server.rig.state["ant"]:
                break
        self.assertEqual(await put("/api/connectors", {"1": {"name": "x" * 20}}), {"error": "invalid"})
        self.assertEqual((await put("/api/connectors", {"3": {"name": "Beverage", "bands": []}}))["3"], {"name": "Beverage", "bands": []})
        self.assertEqual(self.server.rig.state["ants"][2], {"n": 3, "label": "ANT3/RX", "name": "Beverage", "bands": []})
        self.assertIsNone(server.FOR_USERS.fullmatch("PUT /api/connectors"))

    async def test_import(self):
        await self.login()
        _, file = await self.post("/api/export", {"passwords": True, "password": PASSWORD})
        file["station"]["station"]["call"] = "OE1ABC"
        file["station"]["tx"]["enabled"] = True
        file["station"]["club"]["users"] = [{"name": "Eva", "email": "", "log": "own", "access": "both", "admin": False}]
        file["users"] = {"Eva": file["station"]}
        self.server.config["cw"]["speed"] = 33
        self.server.config.save()
        before = (self.dir / "config.json").read_bytes()
        status, report = await self.post("/api/import", {"file": file})
        self.assertEqual((status, report["call"], report["missing"], report["skipped"]), (200, "OE1ABC", ["Eva"], []))
        for wrong, answer in (({"file": {}}, (400, {"error": "imp_file"})), ([], (400, {"error": "imp_file"})), ({"file": {**file, "version": "99.0"}}, (400, {"error": "imp_new"})),
                              ({"file": file, "apply": True}, (403, {"error": "password"})), ({"file": file, "apply": True, "password": "x"}, (403, {"error": "password"}))):
            self.assertEqual(await self.post("/api/import", wrong), answer)
        self.assertEqual((self.dir / "config.json").read_bytes(), before)
        self.assertFalse(club.folder(self.server.config, "Eva").exists() or (self.dir / "before-import.json").exists())
        self.assertEqual((await self.post("/api/import", {"file": file, "apply": True, "password": PASSWORD}))[0], 200)
        await asyncio.wait_for(asyncio.shield(self.task), 30)
        self.assertTrue(self.server.restart)
        now, kept = Config(self.dir), self.dir / "before-import.json"
        self.assertEqual((now["station"]["call"], now["cw"]["speed"], now["tx"]["enabled"], [u["name"] for u in now["club"]["users"]]), ("OE1ABC", file["station"]["cw"]["speed"], False, ["Eva"]))
        self.assertTrue(auth.check_password(PASSWORD, now["auth"]))
        self.assertEqual((kept.stat().st_mode & 0o777, json.loads(kept.read_text("utf-8"))["station"]["cw"]["speed"]), (0o600, 33))

    async def test_sets(self):
        """One set for home, one for the station of a friend."""
        await self.login()
        c = self.server.config

        def at(call, port, enabled, number):
            c["station"] = {**c["station"], "call": call}
            c["rig"] = {**c["rig"], "model": 1042, "maker": "Yaesu", "name": "FTDX10", "port": port}
            c["audio"] = {"device": "plughw:CARD=" + call}
            c["tx"] = {**c["tx"], "enabled": enabled}
            c["winlink"] = {**c["winlink"], "number": number}
            c["club"] = {**c["club"], "users": [{"name": "Eva", "email": "", "log": "own", "access": "both", "admin": False, **auth.hash_password(call)}]}
            c.save()

        at("OE1HOM", "/dev/ttyUSB0", True, 5)
        status, home = await self.post("/api/sets", {"name": " Home  station "})
        self.assertEqual((status, home["sets"][0]["name"], home["active"]), (200, "Home station", home["sets"][0]["id"]))
        self.assertEqual({"id", "name", "saved", "call", "locator", "rig"}, set(home["sets"][0]))
        which = home["active"]
        self.assertEqual((self.dir / "sets" / (which + ".json")).stat().st_mode & 0o777, 0o600)
        for wrong, word in (({"name": ""}, "set_name"), ({"name": "HOME station"}, "set_twice")):
            self.assertEqual(await self.post("/api/sets", wrong), (400, {"error": word}))
        at("OE2FRD", "/dev/ttyUSB7", False, 9)
        status, both = await self.post("/api/sets", {"name": "Friend"})
        self.assertEqual([s["call"] for s in both["sets"]], ["OE2FRD", "OE1HOM"])
        for path in ("s00000000/load", "../config/load", "config/load"):
            async with self.http.post(self.base + "/api/sets/" + path, json={}, headers=self.own) as r:
                self.assertEqual(r.status, 404, path)
        status, report = await self.post("/api/sets/%s/load" % which, {})
        self.assertEqual((status, report["skipped"]), (200, []))
        await asyncio.wait_for(asyncio.shield(self.task), 30)
        now = Config(self.dir)
        self.assertEqual((now["station"]["call"], now["rig"]["port"], now["audio"]["device"], now["tx"]["enabled"], now["winlink"]["number"], now["set"]), ("OE1HOM", "/dev/ttyUSB0", "plughw:CARD=OE1HOM", True, 9, which))
        self.assertTrue(auth.check_password("OE2FRD", now["club"]["users"][0]))  # the login of today, not the one of the set
        self.assertTrue(auth.check_password(PASSWORD, now["auth"]))
        self.assertTrue(self.server.restart)
        kept = sets.Sets(now)
        self.assertEqual([(s["id"] == "before", s["call"]) for s in kept.list()["sets"]], [(False, "OE2FRD"), (False, "OE1HOM"), (True, "OE2FRD")])
        kept.delete(which)
        self.assertEqual((len(kept.list()["sets"]), now["set"]), (2, ""))
        with self.assertRaises(KeyError):
            kept.open("../config")

    async def test_setup_only_once(self):
        self.assertNotEqual((await self.post("/api/setup", {"code": "x", "password": PASSWORD, "call": "OE4JHW"}))[0], 200)
        for call in (None, "", "admin", "OE4JHW!"):
            self.assertEqual(await self.post("/api/setup", {"code": self.code, "password": PASSWORD, "call": call}), (400, {"error": "call"}))
        await self.login()
        self.assertNotEqual((await self.post("/api/setup", {"code": self.code, "password": "something else"}))[0], 200)

    async def test_owner(self):
        async def me():
            async with self.http.get(self.base + "/api/me") as r:
                return await r.json()

        self.assertEqual({k: (await me()).get(k) for k in ("setup", "ask", "owner")}, {"setup": True, "ask": True, "owner": None})
        await self.login()
        now = await me()
        self.assertEqual((now["user"], now["owner"], now["admin"], now["station"]["call"]), ("admin", "OE4JHW", True, "OE4JHW"))
        # Restored settings may bring a user of the same name: each password opens its own account.
        config = self.server.config
        config["club"].update(on=True, users=[{"name": "OE4JHW", "email": "", "log": "own", "access": "both", "admin": False, **auth.hash_password("another password")}])
        self.assertEqual((await self.post("/api/login", {"user": "oe4jhw", "password": PASSWORD}))[0], 200)
        self.assertEqual((await self.post("/api/login", {"user": "oe4jhw", "password": "wrong password"}))[0], 403)
        self.assertEqual((await self.post("/api/login", {"user": "admin", "password": PASSWORD}))[0], 403)
        # An installation from before keeps "admin", also if its password is reset.
        config["club"]["users"] = []
        config["owner"] = ""
        self.assertEqual((await self.post("/api/login", {"user": "Admin", "password": PASSWORD}))[0], 200)
        self.assertEqual((await me())["owner"], "")
        config["auth"], config["setup_code"] = {}, "123456"
        self.assertEqual({k: (await me()).get(k) for k in ("setup", "ask")}, {"setup": True, "ask": False})
        self.assertEqual((await self.post("/api/setup", {"code": "123456", "password": PASSWORD}))[0], 200)
        self.assertEqual(config["owner"], "")

    def test_owner_of_older_settings(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertIsNone(Config(folder)["owner"])
        self.assertIsNone(Config(folder)["owner"])  # saved with the code
        for stored, owner in (({"auth": {"hash": "x"}}, ""), ({"auth": {}, "guided": True}, ""), ({"auth": {}, "setup_code": "123456", "guided": False}, None),
                              ({"auth": {"hash": "x"}, "owner": "OE1XYZ"}, "OE1XYZ")):
            (folder / "config.json").write_text(json.dumps(stored))
            self.assertEqual(Config(folder)["owner"], owner)

    async def test_station(self):
        await self.login()

        async def put(**data):
            async with self.http.put(self.base + "/api/station", json=data, headers=self.own) as r:
                return r.status, await r.json()
        status, saved = await put(call="oe1abc", locator="jn88EE", name=" Max  M. ", qth="Wien", country="AT", altitude="0", iaru="1", itu="28",
                                  cq="15", timezone="Europe/Vienna", units="km")
        self.assertEqual(status, 200)
        self.assertEqual((saved["call"], saved["locator"], saved["name"], saved["altitude"], saved["cq"]), ("OE1ABC", "JN88ee", "Max M.", 0, 15))
        async with self.http.get(self.base + "/api/me") as r:
            self.assertEqual((await r.json())["station"]["timezone"], "Europe/Vienna")
        self.assertEqual((await put(call="OE1ABC"))[0], 200)  # everything else may stay empty
        for bad in ({"iaru": "4"}, {"cq": "41"}, {"itu": "x"}, {"timezone": "<b>"}, {"country": "Austria"}, {"locator": "ZZ99"}):
            self.assertEqual((await put(**bad))[0], 400, bad)

    async def test_accounts_stay_secret(self):
        await self.login()

        async def put(**data):
            with mock.patch.object(lookup.Lookup, "test", return_value={}):
                async with self.http.put(self.base + "/api/services", json=data, headers=self.own) as r:
                    return await r.json()
        await put(qrz={"user": "OE1ABC", "password": "top-secret"})
        await put(qrz={"user": "OE1ABC", "password": ""}, hamqth={"user": "OE1ABC", "password": "x"})
        self.assertEqual(self.server.config["services"]["qrz"]["password"], "top-secret")
        async with self.http.get(self.base + "/api/settings") as r:
            text = await r.text()
        self.assertNotIn("top-secret", text)
        self.assertIn('"stored": true', text)
        await put(qrz={"user": "SOMEONE", "password": ""})  # another account must not inherit the password
        self.assertEqual(self.server.config["services"]["qrz"]["password"], "")

    async def person(self, name="", password="", **more):
        """Another browser. Returns it with the answer to its login."""
        http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=aiohttp.CookieJar(unsafe=True), headers=self.own)
        self.addAsyncCleanup(http.close)
        async with http.post(self.base + "/api/login", json={"user": name, "password": password, **more}) as r:
            return http, r.status, await r.json(), r.headers.get("Set-Cookie", "")

    async def call(self, http, method, path, data=None):
        async with http.request(method, self.base + path, json=data) as r:
            return r.status, (await r.json() if "json" in r.content_type else await r.text())

    async def test_own_things(self):
        """The album for SSTV and the account at LoTW belong to one user only."""
        await self.login()
        admin, user = [aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=jar, headers=self.own) for jar in (self.http.cookie_jar, aiohttp.CookieJar(unsafe=True))]
        self.addAsyncCleanup(admin.close)
        self.addAsyncCleanup(user.close)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0}))[0], 200)
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "OE1XYZ", "password": PASSWORD}))[0], 200)
        self.assertEqual((await self.call(user, "POST", "/api/login", {"user": "OE1XYZ", "password": PASSWORD}))[0], 200)
        picture = b"\xff\xd8\xff" + bytes(500)
        async with user.post(self.base + "/api/album", data=b"<svg onload=x>" * 100) as r:
            self.assertEqual(r.status, 400)
        async with user.post(self.base + "/api/album", data=picture) as r:
            number = (await r.json())["pictures"][0]["id"]
        self.assertEqual((await self.call(admin, "GET", "/api/album"))[1], {"pictures": []})
        self.assertEqual((await self.call(admin, "GET", "/api/album/" + number))[0], 404)
        async with user.get(self.base + "/api/album/" + number) as r:
            self.assertEqual((r.content_type, await r.read()), ("image/jpeg", picture))
        self.assertEqual((await self.call(user, "DELETE", "/api/album/" + number))[1], {"pictures": []})
        self.assertEqual((await self.call(user, "DELETE", "/api/album/" + number))[0], 404)
        # LoTW: the password never comes back, and the club's account is not for users.
        status, got = await self.call(user, "PUT", "/api/lotw?log=club", {"user": "oe1xyz", "password": "very secret", "auto": True})
        self.assertEqual((status, got["user"], got["stored"]), (200, "oe1xyz", True))
        self.assertNotIn("very secret", json.dumps([got, (await self.call(user, "GET", "/api/settings"))[1]]))
        self.assertEqual((await self.call(admin, "GET", "/api/lotw"))[1]["user"], "")
        self.assertEqual((await self.call(user, "POST", "/api/lotw/cert", {"p12": "<nonsense>"}))[1]["error"], "tqsl_file")
        self.assertEqual((await self.call(user, "POST", "/api/lotw/send", {}))[0], 400)

    async def test_winlink(self):
        """Everybody has his own mail, and only an administrator chooses the modems."""
        await self.login()
        admin, user = [aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=jar, headers=self.own) for jar in (self.http.cookie_jar, aiohttp.CookieJar(unsafe=True))]
        self.addAsyncCleanup(admin.close)
        self.addAsyncCleanup(user.close)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0}))[0], 200)
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "OE1XYZ", "password": PASSWORD}))[0], 200)
        self.assertEqual((await self.call(user, "POST", "/api/login", {"user": "OE1XYZ", "password": PASSWORD}))[0], 200)
        mail = {"to": "DL1ABC", "subject": "Hi", "text": "geheim", "files": [{"name": "ä.html", "data": base64.b64encode(b"<b>").decode()}]}
        status, answer = await self.call(user, "POST", "/api/winlink/message", mail)
        self.assertEqual(status, 200)
        mid = answer["mid"]
        self.assertEqual((await self.call(admin, "GET", "/api/winlink/out"))[1]["rows"], [])
        self.assertEqual((await self.call(admin, "GET", "/api/winlink/out/" + mid))[1], {"error": "wl_gone"})
        self.assertEqual((await self.call(user, "GET", "/api/winlink/out/" + mid))[1]["text"], "geheim\n")
        async with user.get(self.base + "/api/winlink/out/%s/0" % mid) as r:
            self.assertEqual((await r.read(), r.headers["Content-Type"], r.headers["X-Content-Type-Options"], r.headers["Content-Security-Policy"]), (b"<b>", "application/octet-stream", "nosniff", "sandbox"))
            self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertEqual((await self.call(user, "PUT", "/api/modems", {"telnet": {"enabled": False}}))[0], 403)
        self.assertEqual((await self.call(user, "POST", "/api/winlink/account", {"call": "OE1XYZ", "password": "Secret1"}))[0], 200)
        settings = (await self.call(user, "GET", "/api/settings"))[1]
        self.assertEqual(settings["winlink"], {"call": "OE1XYZ", "own": "OE1XYZ", "password": True, "modems": ["sim", "telnet"], "profile": "p0",
                                               "profiles": [{"id": "p0", "name": "", "call": "OE1XYZ", "own": "OE1XYZ", "password": True, "codes": "PUBLIC", "active": True, "unread": 0}]})
        self.assertNotIn("Secret1", json.dumps([settings, (await self.call(user, "GET", "/api/winlink"))[1]]))
        self.assertEqual((await self.call(admin, "PUT", "/api/modems", {"telnet": {"enabled": False}}))[0], 200)
        self.assertEqual((await self.call(user, "POST", "/api/winlink/connect", {"modem": "telnet"}))[0], 400)
        await self.call(admin, "PUT", "/api/rotor", {"enabled": True, "model": 603, "port": "/dev/ttyUSB7", "baud": 1200, "stop": 180, "offset": 0, "beam": 60})
        for conf, word in (({"model": "ptc2pro"}, "port"), ({"port": "/dev/ttyUSB1"}, "model"), ({"model": "kam", "port": "/dev/ttyUSB1"}, "invalid"), ({"model": "ptc2pro", "port": "/dev/ttyUSB7"}, "port_used")):
            self.assertEqual((await self.call(admin, "PUT", "/api/modems", {"pactor": {"enabled": True, **conf}}))[1], {"error": word})
        self.assertEqual((await self.call(admin, "PUT", "/api/modems", {"pactor": {"enabled": True, "model": "dr9400", "port": "/dev/ttyUSB1", "level": 4}}))[0], 200)
        self.assertEqual((await self.call(user, "GET", "/api/settings"))[1]["winlink"]["modems"], ["sim", "pactor"])
        self.assertEqual(await self.call(user, "POST", "/api/winlink/station", {"modem": "pactor", "station": {"call": "oe3xec", "khz": 3608.5}}), (200, {"ok": True, "tune": ""}))
        self.assertEqual((self.server.rig.state["freq"], self.server.rig.state["mode"]), (3607000, "PKTUSB"))  # at once, not only for the connection
        self.assertEqual((await self.call(user, "GET", "/api/winlink"))[1]["stations"], {"pactor": {"call": "OE3XEC", "khz": 3608.5}})
        self.assertEqual((await self.call(admin, "PUT", "/api/modems", {"packet": {"enabled": True, "speed": 9600}}))[1], {"error": "invalid"})
        self.assertEqual((await self.call(user, "GET", "/api/gateways/telnet"))[0], 404)
        self.assertEqual((await self.call(user, "GET", "/api/gateways/telnet/own"))[0], 404)

        # A second profile: its own mailbox, and nothing goes into the wrong one.
        second = (await self.call(user, "POST", "/api/winlink/account", {"id": "", "call": "OE9ZZZ", "name": "Übung", "password": "Secret2"}))[1]["id"]
        kept = {"profile": "p0", "modem": "pactor", "name": "Nacht", "grid": "jn78", "station": {"call": "oe3xec", "khz": 3608.5}}
        self.assertEqual((await self.call(user, "POST", "/api/winlink/keep", kept))[0], 200)
        with mock.patch.dict("os.environ", {"EASYRIG_VOACAP": "/nonexistent"}):
            own = (await self.call(user, "GET", "/api/gateways/pactor/own"))[1]
        self.assertEqual((own["rated"], [(r["call"], r["name"], r["grid"]) for r in own["rows"]]), ("missing", [("OE3XEC", "Nacht", "JN78")]))
        self.assertEqual((await self.call(user, "POST", "/api/winlink/profile", {"id": second}))[0], 200)
        self.assertEqual((await self.call(user, "GET", "/api/winlink/out"))[1]["rows"], [])
        self.assertEqual((await self.call(user, "GET", "/api/winlink/out/" + mid))[1], {"error": "wl_gone"})
        self.assertEqual((await self.call(user, "GET", "/api/gateways/pactor/own"))[1]["rows"], [])
        for action, data in (("message", {**mail, "profile": "p0"}), ("contacts", {"contacts": [], "profile": "p0"}), ("connect", {"modem": "sim", "profile": "p0"}), ("keep", kept)):
            self.assertEqual((await self.call(user, "POST", "/api/winlink/" + action, data))[1], {"error": "wl_profile"}, action)
        self.assertNotIn("Secret2", json.dumps((await self.call(user, "GET", "/api/winlink"))[1]))
        self.assertEqual((await self.call(user, "POST", "/api/winlink/forget", {"id": second}))[0], 200)
        self.assertEqual((await self.call(user, "GET", "/api/winlink"))[1]["profile"], "p0")
        self.assertEqual((await self.call(user, "POST", "/api/winlink/forget", {"id": "p0"}))[1], {"error": "invalid"})  # the last one stays
        for bad in ({"items": [{"box": "out", "mid": "../../config"}], "to": "trash"}, {"items": [{"box": "in", "mid": mid}], "to": "out"}, {"items": 3}):
            self.assertEqual((await self.call(user, "POST", "/api/winlink/move", bad))[0], 400)
        self.assertEqual((await self.call(user, "POST", "/api/winlink/contacts", {"contacts": [{"name": "Max", "address": "max@example.org"}]}))[0], 200)
        self.assertEqual((await self.call(user, "GET", "/api/winlink"))[1]["contacts"], [{"name": "Max", "address": "max@example.org"}])

        # Forms: an administrator adds them, everybody uses them, and they may do nothing on our page.
        pack = {"data": base64.b64encode(forms_zip()).decode()}
        for action in ("add", "load", "drop"):
            self.assertEqual((await self.call(user, "POST", "/api/forms/" + action, pack))[0], 403)
        self.assertEqual((await self.call(admin, "POST", "/api/forms/add", {"data": "eA=="}))[1], {"error": "fo_zip"})
        self.assertEqual((await self.call(admin, "POST", "/api/forms/add", pack))[1]["version"], "1.2.3.0")
        self.assertEqual(len((await self.call(user, "GET", "/api/forms"))[1]["folders"][0]["forms"]), 2)
        which = "standard/GENERAL Forms/Report.txt"
        self.assertEqual((await self.call(user, "GET", "/api/forms/ask?id=standard/GENERAL%20Forms/Ask.txt"))[1]["page"], False)
        async with user.get(self.base + "/api/forms/page", params={"id": which, "zone": "60"}) as r:
            self.assertEqual((r.status, r.content_type, r.headers["X-Frame-Options"], r.headers["Content-Security-Policy"]), (200, "text/html", "SAMEORIGIN", forms.POLICY))
            self.assertIn("OE1XYZ", await r.text())
        made = (await self.call(user, "POST", "/api/winlink/form", {"id": which, "zone": 60, "fields": [["Title", "T"], ["Text", "x"], ["MsgTo", "OE3XYZ"]]}))[1]
        self.assertEqual((made["subject"], self.server.members["OE1XYZ"].config["winlink"]["number"]), ("R 001 T", 2))
        for bad in ({"id": "x"}, {"id": which, "fields": 3}, {"id": which, "fields": [["a"]]}, {"box": "in", "mid": "../x"}):
            self.assertEqual((await self.call(user, "POST", "/api/winlink/form", bad))[0], 400)
        mid = (await self.call(user, "POST", "/api/winlink/message", made))[1]["mid"]
        self.assertEqual((await self.call(user, "GET", "/api/winlink/out/" + mid))[1]["form"], {"name": "Report Viewer.html", "page": True, "reply": False, "values": []})
        await self.call(user, "POST", "/api/winlink/move", {"items": [{"box": "out", "mid": mid}], "to": "archive"})
        self.assertTrue((await self.call(user, "GET", "/api/winlink/archive/" + mid))[1]["form"]["reply"])
        self.assertIn("<p>T</p>", (await self.call(user, "GET", "/api/forms/page?box=archive&mid=" + mid))[1])
        self.assertEqual((await self.call(admin, "GET", "/api/forms/page?box=archive&mid=" + mid))[0], 404)  # only his own mail
        answer = (await self.call(user, "POST", "/api/winlink/form", {"box": "archive", "mid": mid, "fields": []}))[1]
        self.assertTrue(answer["text"].startswith("Yes\nFrom OE1XYZ"))
        shutil.rmtree(self.server.forms.folder / "standard")
        self.server.forms._known = None
        self.assertIn(["title", "T"], (await self.call(user, "GET", "/api/winlink/archive/" + mid))[1]["form"]["values"])

    async def test_club(self):
        await self.login()
        admin = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=self.http.cookie_jar, headers=self.own)
        self.addAsyncCleanup(admin.close)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 30, "pause": 10}))[0], 200)
        # The time only counts for those who come from outside, so here everybody does.
        turns = self.server.turns
        take, tick = turns.take, turns.tick
        turns.take, turns.tick = lambda user, local=False: take(user), lambda present, local=(): tick(present)
        for name, word in (("admin", "name"), ("Oe4jhw", "usertaken"), ("a b", "name"), ("../x", "name"), ("oe1abc", "")):
            status, answer = await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password"})
            self.assertEqual(answer.get("error", ""), word, name)
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "Eva", "password": "short"}))[1]["error"], "short")
        status, answer = await self.call(admin, "POST", "/api/users", {"name": "Eva", "password": "second password"})
        self.assertEqual([u["name"] for u in answer["users"]], ["Eva", "OE1ABC"])
        self.assertNotIn("hash", json.dumps((await self.call(admin, "GET", "/api/settings"))[1]))
        await self.call(admin, "PUT", "/api/station", {"call": "OE4XYZ", "locator": "JN87"})
        await self.call(admin, "POST", "/api/log", {"call": "K1ABC", "mode": "CW", "freq": 14010000})

        for name, password in (("OE1ABC", "second password"), ("nobody", PASSWORD), ("OE1ABC", PASSWORD)):
            self.assertEqual((await self.person(name, password))[1:3], (403, {"error": "password"}))
        one, status, _, cookie = await self.person("oe1abc", "first password")
        self.assertEqual(status, 200)
        self.assertNotIn("Max-Age", cookie)
        me = (await self.call(one, "GET", "/api/me"))[1]
        self.assertEqual((me["user"], me["admin"], me["station"]["call"], me["station"]["locator"]), ("OE1ABC", False, "OE1ABC", "JN87"))
        # Only one at a time, and the administrator always. The login page tells who and how long.
        stranger = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls))
        self.addAsyncCleanup(stranger.close)
        busy = (await self.call(stranger, "GET", "/api/busy"))[1]["busy"]
        self.assertEqual((list(busy), busy["users"]), (["seconds", "users"], ["OE1ABC"]))
        self.assertTrue(1700 < busy["seconds"] <= 1800)
        two, status, answer, _ = await self.person("Eva", "second password")
        self.assertEqual((status, answer["error"], answer["user"]), (409, "occupied", "OE1ABC"))
        self.assertLessEqual(answer["seconds"], 1800)
        self.assertEqual((await self.person("oe4jhw", PASSWORD))[1], 200)
        self.assertEqual((await self.person("admin", PASSWORD))[1], 403)
        self.assertEqual((await self.call(admin, "POST", "/api/login", {"user": "oe4jhw", "password": PASSWORD}))[0], 200)
        # Miles are up to everybody himself, without a choice it is that of the station.
        self.assertEqual(me["station"]["units"], "km")
        self.assertEqual((await self.call(one, "PUT", "/api/operator", {"call": "OE1ABC", "name": "", "units": "mi"}))[1]["units"], "mi")
        self.assertEqual([(await self.call(who, "GET", "/api/me"))[1]["station"]["units"] for who in (one, admin)], ["mi", "km"])
        await self.call(one, "PUT", "/api/operator", {"call": "OE1ABC", "name": "", "units": "?"})
        self.assertEqual((await self.call(one, "GET", "/api/me"))[1]["station"]["units"], "mi")

        # Nothing of the station's settings, not even to read.
        for method, path in (("PUT", "/api/rig"), ("PUT", "/api/rotor"), ("PUT", "/api/antenna"), ("PUT", "/api/audio"), ("GET", "/api/sdr"), ("PUT", "/api/sdr"), ("PUT", "/api/tx"), ("PUT", "/api/cluster"), ("PUT", "/api/modems"), ("POST", "/api/modems/probe"), ("POST", "/api/system/reboot"), ("POST", "/api/system/upgrade"), ("POST", "/api/export"), ("POST", "/api/import"), ("GET", "/api/sets"), ("POST", "/api/sets"), ("POST", "/api/sets/s00000000/load"), ("DELETE", "/api/sets/s00000000"), ("PUT", "/api/remote"), ("GET", "/api/network"), ("PUT", "/api/network"), ("POST", "/api/network/keep"), ("GET", "/api/system"), ("GET", "/ws/terminal"), ("GET", "/ws/modem"), ("PUT", "/api/station"), ("PUT", "/api/club"), ("POST", "/api/users"),
                             ("DELETE", "/api/users?name=Eva"), ("POST", "/api/club/end"), ("PUT", "/api/mail"), ("GET", "/api/models"), ("POST", "/api/update/install"), ("POST", "/api/update/check")):
            self.assertEqual(await self.call(one, method, path, {}), (403, {"error": "admin"}), path)
        for which in ("rig", "rotor", "antenna"):
            self.assertEqual((await self.call(one, "POST", "/api/%s/find" % which, {}))[0], 403)
        # The administrator changes the address; in the simulation it is an invented one. The page has all it needs.
        row = (await self.call(admin, "GET", "/api/network"))[1]["rows"][0]
        self.assertEqual(await self.call(admin, "PUT", "/api/network", {"id": row["id"], "address": "10.0.0.5", "prefix": 24, "gateway": "10.0.1.1"}), (400, {"error": "nw_gateway"}))
        answer = (await self.call(admin, "PUT", "/api/network", {"id": row["id"], "address": "10.0.0.5", "prefix": 24, "gateway": "10.0.0.1"}))[1]
        self.assertEqual((answer["rows"][0]["now"], answer["rows"][0]["auto"], answer["state"]["word"]), ("10.0.0.5", False, "kept"))
        self.assertEqual((await self.call(one, "GET", "/api/js8/box"))[0], 200)
        # He may spot, always with the callsign of the club; the simulation sends nothing.
        self.assertEqual(await self.call(one, "POST", "/api/spot", {"khz": "14250,5", "call": "dl1abc", "text": "loud\r\nDX 1 X"}), (200, {"result": "sim", "as": "OE4XYZ"}))
        self.assertEqual([(s["de"], s["call"], s["khz"], s["text"]) for s in self.server.cluster.spots if s["call"] == "DL1ABC"], [("OE4XYZ", "DL1ABC", 14250.5, "loud DX 1 X")])
        self.assertEqual((await self.call(one, "POST", "/api/spot", {"khz": 14250, "call": "ABC"}))[1], {"error": "call"})
        self.assertEqual((await self.call(one, "GET", "/api/about"))[1]["remote"], False)
        self.assertEqual(set((await self.call(one, "GET", "/api/settings"))[1]), {"operator", "services", "winlink"})
        # The assistant comes for each of them until it is finished; the mail address is his own business.
        self.assertTrue(me["guide"])
        self.assertEqual((await self.call(one, "PUT", "/api/operator", {"call": "OE1ABC", "name": "Max", "email": "no address"}))[1], {"error": "email"})
        self.assertEqual((await self.call(one, "PUT", "/api/operator", {"call": "OE1ABC", "name": "Max", "email": "max@example.org"}))[1]["email"], "max@example.org")
        self.assertEqual((await self.call(admin, "GET", "/api/settings"))[1]["club"]["users"][1]["email"], "max@example.org")
        self.assertEqual((await self.call(one, "PUT", "/api/operator", {"call": "OE1ABC", "name": "Max"}))[1]["email"], "max@example.org")
        self.assertEqual((await self.call(one, "POST", "/api/guided", {"done": True}))[0], 200)
        self.assertFalse((await self.call(one, "GET", "/api/me"))[1]["guide"])
        # The place stays that of the station.
        self.assertEqual((await self.call(one, "PUT", "/api/operator", {"call": "OE1ABC/P", "name": "Max", "locator": "AA00"}))[1]["locator"], "JN87")
        self.assertEqual(self.server.config["station"]["call"], "OE4XYZ")

        # Everybody has his own logbook and accounts.
        self.assertEqual((await self.call(one, "GET", "/api/log"))[1]["total"], 0)
        await self.call(one, "POST", "/api/log", {"call": "JA1XYZ", "mode": "SSB", "freq": 14205000})
        self.assertIn("<STATION_CALLSIGN:8>OE1ABC/P", (await self.call(one, "GET", "/api/log/export.adi"))[1])
        for kind, name in (("adi", "oe1abc-p.adi"), ("csv", "oe1abc-p.csv"), ("cbr", "oe1abc-p.log")):
            async with one.get(self.base + "/api/log/export." + kind) as r:
                self.assertEqual(r.headers["Content-Disposition"], 'attachment; filename="%s"' % name)
        self.assertEqual([q["call"] for q in (await self.call(admin, "GET", "/api/log"))[1]["rows"]], ["K1ABC"])
        with mock.patch.object(lookup.Lookup, "_login", mock.AsyncMock(side_effect=lookup.LookupFailed("password"))):
            answer = (await self.call(one, "PUT", "/api/services", {"qrz": {"user": "max", "password": "very secret"}}))[1]
        self.assertEqual(answer["services"]["qrz"], {"user": "max", "stored": True})
        self.assertEqual((await self.call(admin, "GET", "/api/settings"))[1]["services"]["qrz"]["stored"], False)

        # The time runs out: the page is closed and the login is gone, a break follows.
        ws = await one.ws_connect(self.base + "/ws")
        turn = (await ws.receive_json(timeout=5))["turn"]
        self.assertEqual(turn["user"], "OE1ABC")
        self.server.turns._left["OE1ABC"] = 0.5
        heard = []
        while not ws.closed:
            heard.append((await ws.receive(timeout=5)).data)
        self.assertIn('{"over": true}', heard)
        self.assertEqual((await self.call(one, "GET", "/api/log"))[0], 401)
        answer = (await self.person("OE1ABC", "first password"))[2]
        self.assertEqual(answer["error"], "pause")
        two, status, _, cookie = await self.person("Eva", "second password", remember=True)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age", cookie)
        self.assertEqual((await self.call(two, "GET", "/api/me"))[1]["station"]["call"], "")

        # Logging out frees the station at once.
        await self.call(two, "POST", "/api/logout")
        self.assertIsNone(self.server.turns.holder)
        self.assertEqual(self.server.config["remembered"], {})
        two, status, _, _ = await self.person("Eva", "second password")
        await self.call(admin, "DELETE", "/api/users?name=Eva")
        self.assertEqual((await self.call(two, "GET", "/api/log"))[0], 401)
        await self.call(admin, "PUT", "/api/club", {"on": False, "minutes": 30, "pause": 10})
        self.assertEqual((await self.person("OE1ABC", "first password"))[1], 403)
        self.assertEqual((await self.person("", PASSWORD))[1], 200)

    async def club_station(self, call="OE4XYZ"):
        await self.login()
        admin = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=self.http.cookie_jar, headers=self.own)
        self.addAsyncCleanup(admin.close)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0, "call": call}))[0], 200)
        return admin

    async def test_mode_for_trying(self):
        """The test mode of one user: nothing is transmitted, logged or announced. For the others all stays real."""
        admin = await self.club_station()
        await self.call(admin, "PUT", "/api/station", {"call": "OE4JHW", "locator": "JN87", "iaru": 1})
        await self.call(admin, "PUT", "/api/tx", {"enabled": True, "swr": 3, "seconds": 60, "power": 50, "bands": ["20 m"], "limits": True})
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        while self.server.rig.state["status"] != "online":
            await asyncio.sleep(0.1)
        await self.server.rig.command({"cmd": "freq", "value": 14_200_000})
        await self.server.rig.command({"cmd": "mode", "value": "USB"})
        put = lambda who, call: self.call(who, "POST", "/api/log", {"call": call, "freq": 14_200_000, "mode": "USB"})
        rows = lambda who: self.call(who, "GET", "/api/log?limit=5")
        self.assertEqual((await put(user, "DL1QA"))[0], 200)
        real, book = self.server.rig.key, self.server.members["OE1ABC"].log
        keyed = []

        async def key(on):
            keyed.append(on)
            await real(on)

        async def seen(ws, name, field, value):
            while (await ws.receive_json(timeout=5)).get(name, {}).get(field) != value:
                pass

        async def press(who, ws, on, until):
            await ws.send_json({"ptt": on})
            end = time.monotonic() + 5
            while not until():
                self.assertLess(time.monotonic(), end, self.server.tx.state)
                if on:
                    await ws.send_bytes(struct.pack("<h", 20000) * 640)
                await asyncio.sleep(0.04)
        tx = self.server.tx
        with mock.patch.object(self.server.rig, "key", key):
            async with user.ws_connect(self.base + "/ws") as mine, admin.ws_connect(self.base + "/ws") as other, user.ws_connect(self.base + "/ws/mic") as mic, admin.ws_connect(self.base + "/ws/mic") as boss:
                async def answer(ws):
                    async for _ in ws:
                        pass
                for ws in (mic, boss):
                    asyncio.ensure_future(answer(ws))
                self.assertEqual((await self.call(user, "POST", "/api/test", {"on": True}))[1], {"on": True})
                await seen(mine, "test", "on", True)
                await press(user, mic, True, lambda: tx.state["on"] and tx.meters.get("RFPOWER_METER_WATTS"))
                self.assertTrue(tx.state["test"])
                await seen(mine, "rig", "ptt", True)
                self.assertFalse(self.server.rig.state["ptt"])
                await press(user, mic, False, lambda: not tx.state["on"])
                await seen(mine, "rig", "ptt", False)
                self.assertEqual(keyed, [])
                # Somebody who really transmits goes first.
                await press(user, mic, True, lambda: tx.state["on"])
                await press(admin, boss, True, lambda: tx.state["on"] and not tx.state["test"])
                self.assertEqual((keyed, tx.state["user"]), ([True], "admin"))
                await press(admin, boss, False, lambda: not tx.state["on"])
                while not other.closed:  # he never saw the other one transmit
                    try:
                        news = await other.receive_json(timeout=0.5)
                    except asyncio.TimeoutError:
                        break
                    self.assertNotEqual((news.get("tx") or {}).get("user"), "OE1ABC")
                keyed.clear()

                self.assertEqual((await put(user, "DL1QB"))[0], 200)
                self.assertEqual([(r["call"], r.get("test")) for r in (await rows(user))[1]["rows"]], [("DL1QB", True), ("DL1QA", None)])
                self.assertEqual([r["call"] for r in book.find(limit=9)[1]], ["DL1QA"])
                self.assertEqual((await put(admin, "DL1QC"))[0], 200)
                self.assertEqual([(r["call"], r.get("test")) for r in (await rows(admin))[1]["rows"]], [("DL1QC", None)])
                for method, path in (("POST", "/api/spot"), ("POST", "/api/log/import"), ("DELETE", "/api/log/1"), ("PUT", "/api/log/1"), ("POST", "/api/log/send"), ("POST", "/api/log/sync"), ("POST", "/api/winlink/connect")):
                    self.assertEqual(await self.call(user, method, path, {}), (409, {"error": "test_no"}), path)

                # A restart does not end it, because then he would suddenly transmit.
                await self.server._end_test("nobody")
                self.assertEqual(json.loads((Path(self.server.config.dir) / "testing").read_text()), ["OE1ABC"])
                folder = self.server.tests["OE1ABC"].path.parent
                await press(user, mic, True, lambda: tx.state["on"])
                self.assertEqual((await self.call(user, "POST", "/api/test", {"on": False}))[1], {"on": False})
                self.assertFalse(tx.state["on"] or folder.exists() or (Path(self.server.config.dir) / "testing").exists())
                self.assertEqual(keyed, [])
                self.assertEqual([r["call"] for r in (await rows(user))[1]["rows"]], ["DL1QA"])
                await press(user, mic, True, lambda: tx.state["on"])
                self.assertEqual((keyed, tx.state["test"]), ([True], False))
                await press(user, mic, False, lambda: not tx.state["on"])
                await self.call(user, "POST", "/api/test", {"on": True})
        await self.call(user, "POST", "/api/logout", {})
        self.assertEqual((self.server.tests, tx.testing), ({}, set()))

    async def test_sync_all(self):
        """In the common logbook only administrators send everything."""
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password", "log": "both"})
        user = (await self.person("OE1ABC", "first password"))[0]
        for who, book, status in ((admin, "club", 200), (user, "own", 200), (user, "club", 403)):
            self.assertEqual((await self.call(who, "GET", "/api/log/sync?log=" + book))[0], status)
            self.assertEqual((await self.call(who, "POST", "/api/log/sync?log=" + book, {"services": ["clublog"]}))[0], status)
        self.assertEqual((await self.call(user, "GET", "/api/log/sync"))[1], {"services": {}, "confirm": False})
        self.assertEqual((await self.call(user, "POST", "/api/log/sync", {}))[1]["error"], "invalid")

    async def test_own_pages(self):
        """Volume, microphone, colours: each user has his own."""
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        for who, mic in ((admin, "0.2"), (user, "0.9")):
            self.assertEqual((await self.call(who, "GET", "/api/prefs?device=aaaaaaaa1"))[1], {"common": {}, "own": {}, "known": False, "any": False})
            self.assertEqual((await self.call(who, "PUT", "/api/prefs", {"device": "aaaaaaaa1", "common": {"lang": "de"}, "own": {"mic": mic}}))[0], 200)
        self.assertEqual([(await self.call(who, "GET", "/api/prefs?device=aaaaaaaa1"))[1]["own"] for who in (admin, user)], [{"mic": "0.2"}, {"mic": "0.9"}])
        self.assertEqual((await self.call(user, "PUT", "/api/prefs", {"device": "?", "own": {}}))[1]["error"], "invalid")
        self.assertEqual(Config(self.server.members["OE1ABC"].config.dir, setup=False)["page"]["common"], {"lang": "de"})  # on the disk

    async def test_common_logbook(self):
        admin = await self.club_station("")
        await self.call(admin, "PUT", "/api/station", {"call": "OE4JHW", "locator": "JN87"})
        user = {"name": "OE1ABC", "password": "first password", "log": "club"}
        self.assertEqual((await self.call(admin, "POST", "/api/users", user))[1]["error"], "clubcall")
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "call": "?"}))[1]["error"], "call")
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "call": "oe4xyz"}))[1]["call"], "OE4XYZ")
        self.assertEqual((await self.call(admin, "POST", "/api/users", user))[0], 200)
        self.assertEqual((await self.call(admin, "POST", "/api/users", {**user, "name": "Eva", "log": "both"}))[0], 200)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "call": ""}))[1]["error"], "clubcall")

        # Forced into the common logbook, whatever the page asks for.
        one = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await self.call(one, "GET", "/api/me"))[1]["logs"], [{"id": "club", "call": "OE4XYZ"}])
        self.assertEqual((await self.call(one, "POST", "/api/log?log=own", {"call": "JA1XYZ", "mode": "CW", "owner": "Eva", "operator": "X1X"}))[0], 200)
        row = (await self.call(one, "GET", "/api/log?log=own"))[1]["rows"][0]
        self.assertEqual((row["call"], row["owner"], row["operator"]), ("JA1XYZ", "OE1ABC", "OE1ABC"))
        text = (await self.call(one, "GET", "/api/log/export.adi"))[1]
        self.assertIn("<STATION_CALLSIGN:6>OE4XYZ", text)
        self.assertIn("<OPERATOR:6>OE1ABC", text)
        self.assertEqual((await self.call(one, "POST", "/api/log/import", {}))[0], 403)
        await self.call(one, "POST", "/api/logout")

        # Both: the page chooses. Only his own QSOs can be deleted.
        two = (await self.person("Eva", "first password"))[0]
        self.assertEqual([x["id"] for x in (await self.call(two, "GET", "/api/me"))[1]["logs"]], ["own", "club"])
        self.assertEqual((await self.call(two, "GET", "/api/log"))[1]["total"], 0)
        self.assertEqual((await self.call(two, "DELETE", "/api/log/%d?log=club" % row["id"]))[0], 403)
        mine = (await self.call(two, "POST", "/api/log?log=club", {"call": "K1ABC", "mode": "CW"}))[1]["id"]
        self.assertEqual((await self.call(two, "GET", "/api/log?log=club"))[1]["total"], 2)
        # He corrects his own QSOs, but nobody except an administrator deletes there.
        self.assertEqual((await self.call(two, "DELETE", "/api/log/%d?log=club" % mine))[0], 403)
        self.assertEqual((await self.call(two, "PUT", "/api/log/%d?log=club" % row["id"], {"name": "x"}))[0], 403)
        status, entry = await self.call(two, "PUT", "/api/log/%d?log=club" % mine, {"call": "k1abd", "owner": "admin", "operator": "X1X"})
        self.assertEqual((status, entry["call"], entry["owner"], entry["operator"]), (200, "K1ABD", "Eva", ""))
        self.assertEqual((await self.call(admin, "DELETE", "/api/log/%d?log=club" % mine))[0], 200)
        self.assertNotIn("club_services", (await self.call(two, "GET", "/api/settings"))[1])

        # The accounts of the club are set by the administrator only and are not his own.
        with mock.patch.object(lookup.Lookup, "_login", mock.AsyncMock(side_effect=lookup.LookupFailed("password"))):
            await self.call(admin, "PUT", "/api/services?log=club", {"qrz": {"user": "club", "password": "very secret"}})
            await self.call(two, "PUT", "/api/services?log=club", {"qrz": {"user": "eva", "password": "very secret"}})
        s = (await self.call(admin, "GET", "/api/settings"))[1]
        self.assertEqual((s["services"]["qrz"]["user"], s["club_services"]["qrz"]["user"]), ("", "club"))
        self.assertEqual((await self.call(admin, "GET", "/api/log"))[1]["total"], 0)
        self.assertEqual((await self.call(admin, "DELETE", "/api/log/%d?log=club" % row["id"]))[0], 200)

        # A changed logbook logs him out, a changed address does not; the password stays.
        for change, status in (({"log": "both", "email": "eva@example.org"}, 200), ({"log": "own", "email": "eva@example.org"}, 401)):
            self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "eva", **change}))[0], 200)
            self.assertEqual((await self.call(two, "GET", "/api/log"))[0], status)
        self.assertEqual((await self.person("Eva", "first password"))[1], 200)
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "Eva", "email": "eva@"}))[1]["error"], "email")
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "New"}))[1]["error"], "short")

    async def test_user_as_administrator(self):
        admin = await self.club_station()
        await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 30, "pause": 10, "call": "OE4XYZ"})
        await self.call(admin, "PUT", "/api/station", {"call": "OE4JHW", "locator": "JN87"})
        for name, more in (("OE1ABC", {"log": "both"}), ("OE2BOS", {"log": "both"})):
            await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password", **more})
        boss = (await self.person("OE2BOS", "first password"))[0]
        self.assertEqual((await self.call(boss, "GET", "/api/models"))[0], 403)
        answer = (await self.call(admin, "POST", "/api/users", {"name": "OE2BOS", "log": "both", "admin": True}))[1]
        self.assertEqual([u["admin"] for u in answer["users"]], [False, True])
        self.assertIsNone(self.server.turns.holder)  # no time limit any more
        self.assertEqual((await self.call(boss, "GET", "/api/log"))[0], 401)  # has to sign in again

        one = (await self.person("OE1ABC", "first password"))[0]
        made = (await self.call(one, "POST", "/api/log?log=club", {"call": "K1ABC", "mode": "CW"}))[1]["id"]
        self.assertEqual((await self.person("OE2BOS", "first password"))[1:3], (409, {"error": "admin_here", "user": "OE4JHW"}))
        boss, status, _, _ = await self.person("OE2BOS", "first password", take=True)
        self.assertEqual(status, 200)  # although somebody is at the station
        self.assertEqual(self.server.turns.holder, "OE1ABC")
        me = (await self.call(boss, "GET", "/api/me"))[1]
        self.assertEqual((me["admin"], me["station"]["call"]), (True, "OE2BOS"))
        s = (await self.call(boss, "GET", "/api/settings"))[1]
        self.assertEqual((s["station"]["call"], s["operator"]["call"]), ("OE4JHW", "OE2BOS"))
        await self.call(boss, "PUT", "/api/operator", {"call": "OE2BOS/P"})
        self.assertEqual(self.server.config["station"]["call"], "OE4JHW")
        self.assertEqual((await self.call(boss, "PUT", "/api/station", {"call": "OE4JHW", "locator": "JN88"}))[0], 200)
        self.assertEqual((await self.call(boss, "GET", "/api/log"))[1]["total"], 0)  # his own logbook
        self.assertEqual((await self.call(boss, "DELETE", "/api/log/%d?log=club" % made))[0], 200)
        self.assertEqual((await self.call(admin, "POST", "/api/login", {"user": "OE4JHW", "password": PASSWORD, "take": True}))[0], 200)
        await self.call(admin, "POST", "/api/users", {"name": "OE2BOS", "log": "both"})
        self.assertEqual((await self.person("OE2BOS", "first password"))[1], 409)  # an ordinary user again, so he has to wait

    async def test_club_station_as_a_user(self):
        """The built-in account gets a callsign, and the club station is one of the users."""
        admin = await self.club_station(call="")
        me = (await self.call(admin, "GET", "/api/me"))[1]
        self.assertEqual(me["user"], auth.ADMIN)
        post = lambda **data: self.call(admin, "POST", "/api/users", {"log": "own", "password": "first password", **data})
        self.assertEqual((await post(name="OE1ABC", log="both"))[1], {"error": "clubcall"})
        await post(name="OE1ABC")

        # Another name for the administrator; the password stays.
        rename = lambda http, name: self.call(http, "PUT", "/api/owner", {"name": name, "person": "Juergen"})
        self.assertEqual((await rename(admin, "admin"))[1], {"error": "call"})
        self.assertEqual((await rename(admin, "oe1abc"))[1], {"error": "usertaken"})
        status, answer = await rename(admin, "oe4jhw")
        self.assertEqual((status, answer["own"]["name"], answer["own"]["person"]), (200, "OE4JHW", "Juergen"))
        self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["owner"], "OE4JHW")
        self.assertEqual((await post(name="OE4JHW"))[1], {"error": "usertaken"})
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await rename(user, "OE9ZZZ"))[0], 403)
        self.assertEqual((await self.person("admin", "correct horse"))[1], 403)

        # The club: no password, so nobody gets in with it.
        self.assertEqual((await post(name="club", club=True))[1], {"error": "call"})
        status, answer = await post(name="OE4XBB", club=True, password="")
        entry = next(u for u in answer["users"] if u["club"])
        self.assertEqual((status, answer["call"], entry["name"], entry["log"], entry["word"]), (200, "OE4XBB", "OE4XBB", "club", False))
        self.assertEqual((await self.person("OE4XBB", ""))[1], 403)
        self.assertEqual((await post(name="OE4XYZ", club=True))[1], {"error": "clubtwice"})
        self.assertEqual((await post(name="OE1ABC", was="OE4XBB", club=True))[1], {"error": "usertaken"})
        status, answer = await post(name="OE4XBA", was="OE4XBB", club=True, password="")
        self.assertEqual((status, answer["call"], [u["name"] for u in answer["users"]]), (200, "OE4XBA", ["OE1ABC", "OE4XBA"]))
        self.assertEqual([(b["id"], b["call"]) for b in (await self.call(admin, "GET", "/api/me"))[1]["logs"]], [("own", self.server.config["station"]["call"]), ("club", "OE4XBA"), ("u:OE1ABC", "OE1ABC")])
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 5, "pause": 1}))[1]["call"], "OE4XBA")

        # It can go at any time. What the others had set stays, until then they work in their own logbook.
        self.assertEqual((await post(name="OE1ABC", log="club", password=""))[0], 200)
        await self.call(admin, "POST", "/api/log?log=club", {"call": "K5ABC", "mode": "CW", "freq": 14010000})
        self.assertEqual((await self.call(admin, "DELETE", "/api/users?name=OE4XBA"))[1]["call"], "")
        self.assertEqual(self.server._logs("OE1ABC"), ["own"])
        self.assertEqual((await post(name="OE1ABC", log="club", password=""))[0], 200)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 5, "pause": 1}))[0], 200)

        # The owner himself as the club: the common logbook is there again, and he has no second one.
        owner = lambda **data: self.call(admin, "PUT", "/api/owner", {"name": "OE4JHW", **data})
        status, answer = await owner(name="OE4XBA", club=True)
        self.assertEqual((status, answer["call"], answer["own"]["club"]), (200, "OE4XBA", True))
        logs = lambda me: [(b["id"], b["call"]) for b in me[1]["logs"] if not b.get("other")]
        self.assertEqual(logs(await self.call(admin, "GET", "/api/me")), [("club", "OE4XBA")])
        self.assertEqual([q["call"] for q in (await self.call(admin, "GET", "/api/log"))[1]["rows"]], ["K5ABC"])
        self.assertEqual(self.server._logs("OE1ABC"), ["club"])
        self.assertEqual((await post(name="OE4XYZ", club=True))[1], {"error": "clubtwice"})
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 5, "pause": 1, "call": ""}))[1]["call"], "OE4XBA")
        self.assertEqual((await owner(name="OE4XBC"))[1]["call"], "OE4XBC")  # the name goes along
        # Somebody who has QSOs of his own keeps both.
        self.server.log.add({"call": "K6ABC", "mode": "CW", "freq": 14010000, "time": "2026-12-01 10:00:00"})
        self.assertEqual([b for b, _ in logs(await self.call(admin, "GET", "/api/me"))], ["club", "own"])
        self.assertEqual((await owner(club=False))[1]["call"], "")
        self.assertEqual(logs(await self.call(admin, "GET", "/api/me")), [("own", self.server.config["station"]["call"])])
        # Only the callsign, as in older installations: it can go, too, and as long as it is there nobody else is the club.
        await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 5, "pause": 1, "call": "OE4OLD"})
        self.assertEqual((await owner(club=True))[1], {"error": "clubtwice"})
        self.assertEqual((await self.call(admin, "DELETE", "/api/users?name=OE4OLD"))[1]["call"], "")
        await post(name="OE1ABC", log="own", password="")

        # A user that existed before becomes the club and keeps what it has logged.
        await post(name="OE4XBA")
        await self.call(admin, "POST", "/api/club/end")
        club_user = (await self.person("OE4XBA", "first password"))[0]
        self.assertEqual((await self.call(club_user, "POST", "/api/log", {"call": "K1ABC", "mode": "CW", "freq": 14010000}))[0], 200)
        answer = (await post(name="OE4XBA", was="OE4XBA", club=True, password=""))[1]
        self.assertEqual([(u["name"], u["log"], u["word"]) for u in answer["users"] if u["club"]], [("OE4XBA", "both", True)])

    async def test_administrators_are_shown_at_the_station(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password", "log": "own"})

        async def turn(http):
            ws = await http.ws_connect(self.base + "/ws")
            self.addAsyncCleanup(ws.close)
            async with asyncio.timeout(10) if hasattr(asyncio, "timeout") else contextlib.nullcontext():
                while True:
                    news = (await ws.receive()).json()
                    if "turn" in news:
                        return news["turn"]
        self.assertEqual((await turn(admin))["admins"], [club.owner(self.server.config)])
        user = (await self.person("OE1ABC", "first password"))[0]
        seen = await turn(user)
        self.assertEqual((seen["user"], seen["sign"], seen["admins"]), ("OE1ABC", "OE1ABC", [club.owner(self.server.config)]))

    async def test_only_one_at_a_time(self):
        admin = await self.club_station()
        owner = club.owner(self.server.config)
        for name, more in (("OE1ABC", {}), ("OE1XYZ", {"admin": True}), ("OE4QSL", {"qsl": True, "bands": []})):
            await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password", "log": "own", **more})
        one = lambda on: self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0, "two": on})
        self.assertEqual((await self.call(admin, "GET", "/api/settings"))[1]["club"]["two"], True)  # as before
        self.assertEqual((await one(False))[1]["two"], False)
        self.assertEqual((await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0}))[1]["two"], False)
        # The administrator is there: no user gets in, but somebody who only looks after the logbooks does.
        user, status, answer, _ = await self.person("OE1ABC", "first password")
        self.assertEqual((status, answer), (409, {"error": "occupied", "user": owner, "seconds": None}))
        self.assertIsNone(self.server.turns.holder)
        self.assertEqual((await self.person("OE4QSL", "first password"))[1], 200)
        self.assertEqual((await self.call(admin, "GET", "/api/log"))[0], 200)
        # The user is there: an administrator is asked first, and then the user goes.
        await self.call(admin, "POST", "/api/logout")
        self.assertIsNone((await self.call(admin, "GET", "/api/busy"))[1]["busy"])  # who only looks after the logbooks blocks nobody
        user, status, _, _ = await self.person("OE1ABC", "first password")
        self.assertEqual((status, self.server.turns.holder), (200, "OE1ABC"))
        ws = await user.ws_connect(self.base + "/ws")
        await asyncio.sleep(0.2)
        busy = (await self.call(admin, "GET", "/api/busy"))[1]["busy"]
        self.assertEqual((busy["users"], busy["one"]), (["OE1ABC"], True))  # the login page shows only this
        with mock.patch.object(self.server.origins, "where", lambda *_: "net"):
            self.server.config["remote"]["enabled"] = True
            self.assertNotIn("users", (await self.call(admin, "GET", "/api/busy"))[1]["busy"])
        boss, status, answer, _ = await self.person("OE1XYZ", "first password")
        self.assertEqual((status, answer["error"], answer["user"]), (409, "user_here", "OE1ABC"))
        self.assertEqual(self.server.turns.holder, "OE1ABC")
        self.assertEqual((await self.call(boss, "POST", "/api/login", {"user": "OE1XYZ", "password": "first password", "take": True}))[0], 200)
        self.assertEqual((self.server.turns.holder, (await self.call(user, "GET", "/api/log"))[0], (await self.call(boss, "GET", "/api/log"))[0]), (None, 401, 200))
        # His page is closed, but his seat is still kept for a while: that is told as well.
        self.assertEqual((await self.call(admin, "GET", "/api/busy"))[1]["busy"], {"one": True, "users": ["OE1XYZ (Admin)"]})
        # Switched on again, both are there, and each of them sees the other.
        self.assertEqual((await self.call(boss, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0, "two": True}))[1]["two"], True)
        self.assertEqual((await self.call(user, "POST", "/api/login", {"user": "OE1ABC", "password": "first password"}))[0], 200)
        self.assertEqual((await self.call(boss, "GET", "/api/log"))[0], 200)
        self.assertNotIn("one", (await self.call(admin, "GET", "/api/busy"))[1]["busy"])
        await ws.close()

    async def test_logged_out_when_nothing_is_done(self):
        admin = await self.club_station()
        token = next(iter(admin.cookie_jar)).value
        put = lambda **more: self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0, **more})
        stored = (await self.call(admin, "GET", "/api/settings"))[1]["club"]
        self.assertEqual((stored["idle"], stored["idle_minutes"]), (False, 30))  # as before, until somebody switches it on
        for bad in (-1, 1441, "x"):
            self.assertEqual((await put(idle=True, idle_minutes=bad))[0], 400, bad)
        self.assertEqual((await put(idle=True, idle_minutes=20))[1]["idle_minutes"], 20)
        self.assertEqual([(await put())[1][key] for key in ("idle", "idle_minutes")], [True, 20])
        server, heard = self.server, []
        ws = await admin.ws_connect(self.base + "/ws")

        async def listen():
            async for msg in ws:
                data = json.loads(msg.data)
                if "idle" in data or "over" in data:
                    heard.append(data)
        ear = asyncio.ensure_future(listen())
        await asyncio.sleep(0.2)
        page = next(w for w, person in server.people.items() if person[0] == token)

        async def after(minutes, came=60):
            server.touched[token] = time.monotonic() - minutes * 60
            page["came"] = time.monotonic() - came
            await server._idle()
            await asyncio.sleep(0.1)
            return bool(server.sessions.user(token))
        self.assertTrue(await after(18))
        self.assertEqual(heard, [])
        self.assertTrue(await after(19.5))  # he is asked, once
        await server._idle()
        self.assertEqual((len(heard), 25 < heard[0]["idle"] <= 30), (1, True))
        await ws.send_json({"dev": "here", "cmd": "touch"})
        await asyncio.sleep(0.2)
        self.assertEqual(heard[1:], [{"idle": None}])
        self.assertLess(time.monotonic() - server.touched[token], 2)
        # A QSO in the log counts, and so does transmitting, but not that of somebody else.
        server.touched[token] = time.monotonic() - 600
        self.assertEqual((await self.call(admin, "POST", "/api/log", {"call": "DL1ABC", "mode": "SSB", "freq": 14200000}))[0], 200)
        self.assertLess(time.monotonic() - server.touched[token], 2)
        with mock.patch.dict(server.tx.state, {"on": True, "user": auth.ADMIN}):
            self.assertTrue(await after(25))
        self.assertTrue(await after(25, came=3))  # the page has just come back
        await put(idle=False)
        self.assertTrue(await after(25))
        await put(idle=True)
        heard.clear()
        with mock.patch.dict(server.tx.state, {"on": True, "user": "OE9XYZ"}):
            self.assertFalse(await after(25))
        self.assertEqual(heard[-1], {"over": "idle"})
        self.assertEqual(((await self.call(admin, "GET", "/api/log"))[0], server.seats[True].free(), server.sessions.user(token)), (401, True, None))
        ear.cancel()
        await ws.close()

    async def test_two_users_at_one_vpn_address(self):
        """Two devices with the same WireGuard access: the administrator is told, and only he."""
        admin = await self.club_station()
        self.server.config["remote"]["enabled"] = True
        for name in ("OE1ABC", "OE1XYZ"):
            await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password", "log": "own"})

        async def until(ws, key):
            async def look():
                while True:
                    news = (await ws.receive()).json()
                    if key in news:
                        return news[key]
            return await asyncio.wait_for(look(), 8)
        user = (await self.person("OE1ABC", "first password"))[0]
        with mock.patch.object(self.server.origins, "where", lambda *_: "local"):  # in the network of the station it means nothing
            for http in (admin, user):
                await (await http.ws_connect(self.base + "/ws")).close()
            await asyncio.sleep(0.3)
        self.assertIsNone(self.server.config["samevpn"]["found"])
        with mock.patch.object(self.server.origins, "where", lambda *_: "vpn"):
            boss = await admin.ws_connect(self.base + "/ws")
            await until(boss, "turn")
            self.assertIsNone(self.server.config["samevpn"]["found"])  # alone
            other = await user.ws_connect(self.base + "/ws")
            found = await until(boss, "samevpn")
            self.assertEqual((found["address"], found["users"]), ("127.0.0.1", sorted(["OE1ABC", club.owner(self.server.config)], key=str.casefold)))
            self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["samevpn"], found)
            self.assertNotIn("samevpn", (await self.call(user, "GET", "/api/me"))[1])
            self.assertEqual((await self.call(user, "POST", "/api/samevpn", {}))[0], 403)
            # Read once, it rests for half a day; or for ever for this address.
            await self.call(admin, "POST", "/api/samevpn", {})
            self.assertNotIn("samevpn", (await self.call(admin, "GET", "/api/me"))[1])
            await other.close()
            other = await user.ws_connect(self.base + "/ws")
            await asyncio.sleep(0.3)
            self.assertNotIn("samevpn", (await self.call(admin, "GET", "/api/me"))[1])
            self.server.config["samevpn"]["read"]["127.0.0.1"] -= 13 * 3600
            await other.close()
            other = await user.ws_connect(self.base + "/ws")
            await until(boss, "samevpn")
            await self.call(admin, "POST", "/api/samevpn", {"quiet": True})
            self.server.config["samevpn"]["read"] = {}
            await other.close()
            other = await user.ws_connect(self.base + "/ws")
            await asyncio.sleep(0.3)
            self.assertNotIn("samevpn", (await self.call(admin, "GET", "/api/me"))[1])
            # Who logs out or closes the page is gone; whose line breaks off may have been pushed aside.
            self.server.config["samevpn"] = {"found": None, "read": {}, "quiet": []}
            await boss.close()
            await asyncio.sleep(0.3)
            self.assertEqual(self.server._lost.get("127.0.0.1"), [])
            self.server._lost["127.0.0.1"] = [("OE1XYZ", time.monotonic() - 5), ("gone", time.monotonic() - 500)]
            await other.close()
            other = await user.ws_connect(self.base + "/ws")
            await until(other, "turn")
            self.assertEqual(self.server.config["samevpn"]["found"]["users"], ["OE1ABC", "OE1XYZ"])
            await other.close()

    async def test_time_limit_only_from_outside(self):
        admin = await self.club_station()
        await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 30, "pause": 10})
        for name, boss in (("OE1ABC", False), ("OE1XYZ", True)):
            await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password", "log": "own", "admin": boss})
        user = (await self.person("OE1ABC", "first password"))[0]
        ws = await user.ws_connect(self.base + "/ws")
        await asyncio.sleep(1.5)
        turns = self.server.turns
        self.assertEqual((turns.holder, turns.local, turns.left()), ("OE1ABC", True, None))
        await ws.close()
        self.server.config["remote"]["enabled"] = True
        with mock.patch.object(self.server.origins, "where", lambda *_: "internet"):
            ws = await user.ws_connect(self.base + "/ws")
            await asyncio.sleep(2.5)
            self.assertEqual((turns.holder, turns.local), ("OE1ABC", False))
            self.assertTrue(1700 < turns.left() <= 1800)
            # An administrator from outside has no limit either.
            await self.call(admin, "POST", "/api/logout")
            boss, status, _, _ = await self.person("OE1XYZ", "first password")
            self.assertEqual(status, 200)
            self.assertEqual((await self.call(boss, "GET", "/api/me"))[1]["admin"], True)
            self.assertNotIn("OE1XYZ", turns._left)
            await ws.close()

    async def test_bands_and_qsl_manager(self):
        """Who may transmit where, and somebody who looks after all logbooks without keeping others from the station."""
        admin = await self.club_station()
        await self.call(admin, "PUT", "/api/club", {"on": True, "minutes": 30, "pause": 10, "call": "OE4XYZ"})

        async def put(name, **more):
            return await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password", "log": "own", **more})

        self.assertEqual((await put("OE1ABC", bands=["13 m"]))[1], {"error": "invalid"})
        await put("OE1ABC", bands=["20 m", "40 m"])
        status, answer = await put("OE4QSL", qsl=True, bands=[])
        self.assertEqual([(u["name"], u["qsl"], u["bands"]) for u in answer["users"]], [("OE1ABC", False, ["40 m", "20 m"]), ("OE4QSL", True, [])])
        may = self.server.tx.may
        self.assertEqual([may("OE1ABC", "20 m"), may("OE1ABC", "80 m"), may("OE4QSL", "20 m"), may(auth.ADMIN, "80 m")], [True, False, False, True])

        # All three at the same time; the manager sees every logbook, the user only his own.
        user = (await self.person("OE1ABC", "first password"))[0]
        desk, status, _, _ = await self.person("OE4QSL", "first password")
        self.assertEqual((status, self.server.turns.holder), (200, "OE1ABC"))
        made = (await self.call(user, "POST", "/api/log", {"call": "K1ABC", "mode": "CW", "freq": 14010000}))[1]["id"]
        boss = (await self.call(admin, "POST", "/api/log", {"call": "JA1ABC", "mode": "CW", "freq": 14010000}))[1]["id"]
        for http in (admin, user, desk):
            self.assertEqual((await self.call(http, "GET", "/api/log"))[0], 200)
        me = (await self.call(desk, "GET", "/api/me"))[1]
        self.assertEqual((me["desk"], me["keeper"], [b["id"] for b in me["logs"]]), (True, True, ["own", "club", "u:admin", "u:OE1ABC"]))
        calls = lambda got: [q["call"] for q in got[1]["rows"]]
        self.assertEqual(calls(await self.call(desk, "GET", "/api/log?log=u:OE1ABC")), ["K1ABC"])
        self.assertEqual(calls(await self.call(desk, "GET", "/api/log?log=u:admin")), ["JA1ABC"])
        self.assertEqual(calls(await self.call(desk, "GET", "/api/log")), [])
        self.assertEqual(calls(await self.call(user, "GET", "/api/log?log=u:admin")), ["K1ABC"])  # his own instead
        # The owner has every right, this one as well. Another administrator has not.
        me = (await self.call(admin, "GET", "/api/me"))[1]
        self.assertEqual((me["desk"], me["keeper"], [b["id"] for b in me["logs"]]), (False, True, ["own", "club", "u:OE1ABC", "u:OE4QSL"]))
        self.assertEqual(calls(await self.call(admin, "GET", "/api/log?log=u:OE1ABC")), ["K1ABC"])
        # He corrects and imports, but neither deletes nor logs there, and the accounts stay hidden.
        self.assertEqual((await self.call(desk, "PUT", "/api/log/%d?log=u:OE1ABC" % made, {"call": "K1ABD", "mode": "CW", "freq": 14010000}))[0], 200)
        self.assertEqual(calls(await self.call(user, "GET", "/api/log")), ["K1ABD"])
        for method, path, data in (("DELETE", "/api/log/%d?log=u:OE1ABC" % made, None), ("DELETE", "/api/log/%d?log=u:admin" % boss, None), ("POST", "/api/log?log=u:OE1ABC", {"call": "K2ABC", "mode": "CW", "freq": 14010000})):
            self.assertEqual((await self.call(desk, method, path, data))[0], 403, path)
        async with desk.post(self.base + "/api/log/import?log=u:OE1ABC", data=b"x<eoh><CALL:5>K3ABC<QSO_DATE:8>20250101<TIME_ON:4>1200<BAND:3>20m<MODE:2>CW<EOR>") as r:
            await r.read()
        self.assertEqual(calls(await self.call(user, "GET", "/api/log")), ["K1ABD", "K3ABC"])
        self.assertEqual((await self.call(desk, "GET", "/api/log/sync?log=club"))[0], 200)
        self.server.members["OE1ABC"].config["services"]["lotw"]["user"] = "secret-name"
        self.assertNotIn("secret-name", str((await self.call(desk, "GET", "/api/lotw?log=u:OE1ABC"))[1]) + str(await self.call(desk, "POST", "/api/lotw/sync?log=u:OE1ABC", {})))
        # The station is not his: neither its sound nor a command.
        for path in ("/ws/mic", "/ws/audio", "/ws/spectrum"):
            with self.assertRaises(aiohttp.WSServerHandshakeError):
                await desk.ws_connect(self.base + path)
        ws = await desk.ws_connect(self.base + "/ws")
        await ws.send_json({"dev": "rig", "cmd": "freq", "value": 7100000})
        while (got := await asyncio.wait_for(ws.receive_json(), 5)).get("error") is None:
            pass
        self.assertEqual(got["error"], "desk")
        self.assertEqual((await self.call(admin, "GET", "/api/log"))[0], 200)
        # With a band he is a user like the others, and has to wait.
        await self.call(admin, "POST", "/api/users", {"name": "OE4QSL", "qsl": True, "bands": ["20 m"]})
        self.assertEqual((await self.call(desk, "GET", "/api/log"))[0], 401)
        self.assertEqual((await self.person("OE4QSL", "first password"))[1:3][0], 409)

    async def test_transmitting_only_on_the_own_bands(self):
        rigged = FakeRig()
        sender = tx.Transmitter(Config(self.dir), False, rigged, QUIET, types.SimpleNamespace(device=""), rigged.changed)
        sender.refusal = lambda *_: ""
        sender.may = lambda user, band: user != "eva" or band == "80 m"
        with mock.patch.object(type(rigged), "sending", lambda _: [{"freq": 14205000, "mode": "USB", "width": 2400}], create=True), mock.patch.object(type(rigged), "refresh", mock.AsyncMock(), create=True):
            for how in ({}, {"data": True}, {"cw": mock.Mock()}):
                self.assertEqual(await sender.press(self, "eva", **how), "tx_user")
            self.assertEqual((sender.barred("eva"), sender.barred("max"), sender.state["on"]), ("tx_user", "", False))

    async def test_atlas_and_ticks(self):
        """The log as a map, and where a station is in the log already."""
        admin = await self.club_station()
        for call, mode, khz, grid in (("JA1ABC", "FT8", 14074, "PM95"), ("JA1ABC", "CW", 14020, "PM95ab"), ("JA2XYZ", "CW", 7010, "PM95"), ("K1ABC", "SSB", 14250, ""), ("OE4JHW/MM", "SSB", 14250, "")):
            await self.call(admin, "POST", "/api/log", {"call": call, "mode": mode, "freq": khz * 1000, "locator": grid})
        got = (await self.call(admin, "GET", "/api/log/atlas"))[1]
        self.assertEqual((got["total"], got["mapped"], got["bands"], got["about"]), (5, 4, 2, 1))  # nobody knows where the ship was
        places = {p["key"]: p for p in got["points"]}
        self.assertEqual((places["PM95"]["n"], places["PM95"]["known"]), (3, True))
        self.assertTrue(-90 < next(p for k, p in places.items() if k != "PM95")["lon"] < -60)
        self.assertEqual({q["call"] for q in (await self.call(admin, "GET", "/api/log/atlas?at=PM95"))[1]["rows"]}, {"JA1ABC", "JA2XYZ"})
        self.assertEqual((await self.call(admin, "GET", "/api/log/atlas?band=40%20m"))[1]["total"], 1)
        self.assertEqual((await self.call(admin, "GET", "/api/log/atlas?call=NOBODY"))[1]["points"], [])
        found = (await self.call(admin, "GET", "/api/worked/calls?calls=JA1ABC,K1ABC,DL1ABC,%3Cx"))[1]
        self.assertEqual({c: sorted(v) for c, v in found.items()}, {"JA1ABC": [["20 m", "CW"], ["20 m", "FT8"]], "K1ABC": [["20 m", "SSB"]]})

    async def test_sidetone_of_the_digital_modes(self):
        """Worked out here, only for the one who sends, and only if he wants it."""
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        mine, other = [await http.ws_connect(self.base + "/ws/audio") for http in (admin, user)]
        for ws in (mine, other):
            await ws.send_str("echo")
        await asyncio.sleep(0.2)
        sender = self.server.tx
        tone = array.array("h", [int(400 * math.sin(i / 3)) for i in range(640)]).tobytes()  # weak, as the radio needs it

        async def heard(ws, seconds=0.6):
            found, until = [], time.monotonic() + seconds
            while (left := until - time.monotonic()) > 0:
                try:
                    msg = await asyncio.wait_for(ws.receive(), left)
                except asyncio.TimeoutError:
                    break
                if msg.type == aiohttp.WSMsgType.BINARY and len(msg.data) % 2:
                    found.append(max(array.array("b", msg.data[1:])))
                elif msg.type == aiohttp.WSMsgType.TEXT and "echo" in msg.data:
                    found.append("end")
            return found

        async def send(**more):
            sender.refusal = lambda *_: ""
            self.assertEqual(await sender.press(self, auth.ADMIN, **more), "")
            for _ in range(3):
                sender.audio(self, tone)
            await sender.release(self)
            return await asyncio.gather(heard(mine), heard(other))

        with mock.patch.object(self.server.rig, "refresh", mock.AsyncMock()), mock.patch.object(self.server.rig, "key", mock.AsyncMock()), mock.patch.object(self.server.rig, "usb_sound", mock.AsyncMock()):
            sender.rig.caps.setdefault("levels", {})
            got, nothing = await send(data=True)
            self.assertEqual((got[-1], len(got), nothing), ("end", 4, []))
            self.assertGreater(min(got[:3]), 110)  # always equally loud
            self.assertEqual(await send(), [[], []])  # the own voice
            self.assertEqual(await send(data=True, heard=False), [[], []])  # FreeDV, the same
            await mine.send_str("no echo")
            await asyncio.sleep(0.2)
            self.assertEqual(await send(data=True), [[], []])

    async def test_never_two_administrators(self):
        """At most one administrator and one user at a time, each in one browser."""
        admin = await self.club_station()
        for name in ("OE1ABC", "OE2BOS", "OE3NEW"):
            await self.call(admin, "POST", "/api/users", {"name": name, "password": "first password", **({"admin": True} if name == "OE2BOS" else {})})

        async def here(http):
            return (await self.call(http, "GET", "/api/log"))[0] == 200

        owner = self.server.config["owner"]
        line = await admin.ws_connect(self.base + "/ws")
        await line.receive()
        self.assertEqual((await self.person("OE2BOS", "wrong password"))[1:3], (403, {"error": "password"}))  # who is here is only told with the right password
        boss, status, answer, _ = await self.person("OE2BOS", "first password")
        self.assertEqual((status, answer), (409, {"error": "admin_here", "user": called(self.server.config, auth.ADMIN)}))
        self.assertEqual((await here(admin), await here(boss)), (True, False))
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await here(admin), await here(user)), (True, True))  # one of each
        self.assertEqual((await self.person("OE3NEW", "first password", take=True))[1], 409)  # a user puts nobody out

        boss, status, _, _ = await self.person("OE2BOS", "first password", take=True)
        self.assertEqual((status, await here(admin), await here(boss), await here(user)), (200, False, True, True))
        while (got := await asyncio.wait_for(line.receive(), 5)).type not in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
            pass
        self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["why"], {"error": "taken"})
        # The same person on another device: the first one is logged out.
        other = (await self.person("OE2BOS", "first password"))[0]
        self.assertEqual((await here(boss), await here(other)), (False, True))
        second = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await here(user), await here(second)), (False, True))
        # Two valid cookies, as after a restart: the first one counts.
        for seat in self.server.seats.values():
            seat.token = seat.user = None
        token = self.server.sessions.create(auth.ADMIN, True)
        kept = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), headers={**self.own, "Cookie": "%s=%s" % (auth.COOKIE, token)})
        self.addAsyncCleanup(kept.close)
        self.assertTrue(await here(kept))
        self.assertEqual(await self.call(other, "GET", "/api/log"), (401, {"error": "admin_here", "user": called(self.server.config, auth.ADMIN)}))
        self.assertEqual((await self.call(other, "GET", "/api/me"))[1]["login"], False)
        await self.call(kept, "POST", "/api/logout")
        self.assertTrue(await here(other))
        # A page that is open nowhere does not keep the seat for ever.
        self.server.seats[True]._seen -= club.AWAY + 1
        self.assertEqual((await self.person(owner or "admin", PASSWORD))[1], 200)

    async def test_direction_buttons(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        one = (await self.person("OE1ABC", "first password"))[0]
        empty = {"name": "", "to": ""}
        for bad in ([{"name": "Joe", "to": ""}], [{"name": "", "to": "90"}], [{"name": "Joe", "to": "361"}], [{"name": "Joe", "to": "ZZ99"}], ["x"], None):
            self.assertEqual((await self.call(admin, "PUT", "/api/targets", {"targets": bad}))[1], {"error": "target"}, bad)
        self.assertEqual(await self.call(one, "PUT", "/api/targets", {"targets": []}), (403, {"error": "admin"}))
        answer = await self.call(admin, "PUT", "/api/targets", {"targets": [{"name": "Joe", "to": "fn42AB"}, empty, {"name": "Nord", "to": "360°"}]})
        self.assertEqual(answer, (200, [{"name": "Joe", "to": "FN42ab"}, empty, {"name": "Nord", "to": "0"}]))
        self.assertEqual((await self.call(one, "GET", "/api/me"))[1]["targets"], answer[1])
        self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["targets"], answer[1])
        self.assertEqual((await self.call(admin, "PUT", "/api/targets", {"targets": [empty] * 6}))[1], [])

    async def test_telegraphy(self):
        await self.login()
        state = self.server.cw.state

        async def put(path, data):
            async with self.http.put(self.base + path, json=data, headers=self.own) as r:
                return await r.json()

        async def wait(check, seconds=5):
            until = time.monotonic() + seconds
            while not check():
                self.assertLess(time.monotonic(), until, state)
                await asyncio.sleep(0.02)
        await wait(lambda: self.server.rig.state["status"] == state["status"] == "online")
        await put("/api/station", {"call": "OE1ABC", "locator": "JN88", "iaru": 1})
        await put("/api/tx", {"enabled": True, "swr": 3, "seconds": 60, "power": 50, "bands": ["20 m"], "limits": True})
        await self.server.rig.command({"cmd": "mode", "value": "CW"})
        ws = await self.http.ws_connect(self.base + "/ws", headers=self.own)
        await ws.send_json({"dev": "cw", "cmd": "send", "text": "CQ CQ CQ", "speed": 10})
        await wait(lambda: state["sent"] > 0 and self.server.rig._link.ptt)
        await ws.close()  # the page is gone
        await wait(lambda: not state["on"] and not self.server.rig._link.ptt, 1)
        flat = [[120, 0], [300, 0], [800, 0], [1800, 0], [2800, 0]]
        mine = {"on": True, "name": " My  mic ", "cut": 100, "bands": [[120, -3], [300, 0], [800, 1.25], [1800, 4], [2800, 12]], "own": [{"name": "My mic", "cut": 0, "bands": flat}]}
        kept = await put("/api/eq", mine)
        self.assertEqual((kept["name"], kept["cut"], kept["bands"][4], kept["own"][0]["name"]), ("My mic", 100, [2800, 12.0], "My mic"))
        for wrong in ({"cut": 900}, {"cut": 20}, {"bands": flat[:4]}, {"bands": [*flat[:4], [2800, 13]]}, {"bands": [*flat[:4], [700, 0]]}, {"bands": "x"}, {"own": [{"name": "", "bands": flat}]}, {"own": [{"name": "A", "bands": flat}, {"name": "a", "bands": flat}]}):
            self.assertEqual(await put("/api/eq", {**mine, **wrong}), {"error": "invalid"}, wrong)
        self.assertEqual((await put("/api/cw", {"texts": [{"name": "x", "text": "#"}]})), {"error": "cw_char"})
        self.assertEqual((await put("/api/cw", {"texts": [{"name": "x", "text": "test"}], "speed": 25, "hang": 500}))["speed"], 25)
        self.assertEqual(self.server.config["cw"]["texts"], [{"name": "x", "text": "test"}])
        self.assertEqual(await put("/api/keyer", {"port": "/etc/passwd", "line": "dtr"}), {"error": "port"})
        self.assertEqual(await put("/api/keyer", {"port": "/dev/ttyUSB1", "line": "rts"}), {"port": "/dev/ttyUSB1", "line": "rts"})
        await wait(lambda: self.server.cw.alive())
        self.assertIsNone(server.FOR_USERS.fullmatch("PUT /api/keyer"))
        self.assertTrue(server.FOR_USERS.fullmatch("PUT /api/cw"))

    async def test_transmitting(self):
        await self.login()
        state, turn_on = self.server.tx.state, {"enabled": True, "swr": 3, "seconds": 60, "power": 50, "bands": ["20 m", "160 m"], "limits": True}
        while self.server.rig.state["status"] != "online":
            await asyncio.sleep(0.1)

        async def put(path, data):
            async with self.http.put(self.base + path, json=data, headers=self.own) as r:
                return await r.json()

        async def wait(check, seconds=3):
            until = time.monotonic() + seconds
            while not check():
                self.assertLess(time.monotonic(), until, state)
                await asyncio.sleep(0.02)

        ws = await self.http.ws_connect(self.base + "/ws/mic", headers=self.own)
        loud, talk = struct.pack("<h", 20000) * 640, [True]

        async def speak():
            while True:
                if talk[0]:
                    await ws.send_bytes(loud)
                await asyncio.sleep(0.04)

        speaking = asyncio.ensure_future(speak())

        async def refused(word):
            await ws.send_json({"ptt": True})
            answers = []
            while not answers or "ended" in answers[-1]:
                answers.append(await ws.receive_json(timeout=3))
            self.assertEqual(answers[-1]["error"], word)
            self.assertFalse(self.server.rig._link.ptt)
            return answers

        async def press():
            await ws.send_json({"ptt": True})
            await wait(lambda: state["on"] and self.server.rig._link.ptt)

        try:
            await refused("tx_off")
            await put("/api/tx", turn_on)
            await refused("tx_region")
            await put("/api/station", {"call": "OE4XYZ", "locator": "JN87", "iaru": 1})
            await self.server.rig.command({"cmd": "freq", "value": 14349000})
            await refused("tx_band")
            await self.server.rig.command({"cmd": "freq", "value": 7100000})
            await refused("tx_band")  # a band without an antenna
            await self.server.rig.command({"cmd": "freq", "value": 14205000})
            await self.server.rig.command({"cmd": "mode", "value": "CW"})
            await refused("tx_mode")
            await self.server.rig.command({"cmd": "mode", "value": "USB"})
            await self.server.rig.command({"cmd": "level", "name": "RFPOWER", "value": 0.9})
            self.assertEqual(self.server.rig.state["levels"]["RFPOWER"], 0.5)  # the limit of the settings
            await press()
            await wait(lambda: self.server.rig.state["meters"].get("RFPOWER_METER_WATTS", 0) > 20)
            self.assertLess(self.server.rig.state["meters"]["SWR"], 2)
            self.assertEqual(await self.server.rig.command({"cmd": "freq", "value": 14210000}), "transmitting")
            self.assertEqual(await self.server.rig.command({"cmd": "level", "name": "RFPOWER", "value": 0.2}), "")
            await ws.send_json({"ptt": False})
            await wait(lambda: not state["on"] and not self.server.rig._link.ptt)
            self.assertIsNone(state["stop"])

            await press()
            talk[0], begun = False, time.monotonic()  # the network hangs
            await wait(lambda: not self.server.rig._link.ptt)
            self.assertLess(time.monotonic() - begun, 1.6)
            await wait(lambda: state["stop"])
            self.assertEqual(state["stop"]["why"], "lost")
            talk[0] = True
            self.assertIn({"ended": True}, await refused("tx_locked"))  # the button must not stay pressed
            async with self.http.ws_connect(self.base + "/ws", headers=self.own) as page:
                await page.send_json({"dev": "tx", "cmd": "ack"})
                await wait(lambda: not state["stop"])
                await press()
                await page.send_json({"dev": "tx", "cmd": "stop"})
                await wait(lambda: not state["on"])
            self.assertIsNone(state["stop"])

            await self.server.rig.command({"cmd": "freq", "value": 1850000})  # the simulated antenna does not fit there
            begun = time.monotonic()
            await press()
            await wait(lambda: state["stop"])
            self.assertLess(time.monotonic() - begun, 2)
            self.assertEqual((state["stop"]["why"], state["stop"]["swr"], self.server.rig._link.ptt), ("swr", 4.6, False))
            await self.server.tx.acknowledge()
            await self.server.rig.command({"cmd": "freq", "value": 14205000})
            self.server.config["tx"]["seconds"] = 0.5
            await press()
            await wait(lambda: state["stop"] and state["stop"]["why"] == "time")
            await self.server.tx.acknowledge()
            self.server.config["tx"]["seconds"] = 0  # no limit, all other protections stay
            await press()
            await asyncio.sleep(1)
            self.assertEqual((state["on"], state["left"]), (True, None))
            speaking.cancel()
            await ws.close()  # page closed
            await wait(lambda: not state["on"] and not self.server.rig._link.ptt, 0.8)
        finally:
            speaking.cancel()
            await ws.close()

    async def test_split(self):
        await self.login()
        radio, state = self.server.rig, self.server.rig.state
        while radio.state["status"] != "online":
            await asyncio.sleep(0.1)
        self.assertIsNone(radio.ears())  # one receiver: always mono
        self.assertEqual(await radio.command({"cmd": "split", "value": True}), "")
        self.assertIsNone(radio.ears())
        self.assertEqual(await radio.command({"cmd": "freq", "vfo": "B", "value": 14230000}), "")
        async with self.http.post(self.base + "/api/log", json={"call": "K1ABC", "freq_rx": "14.205"}, headers=self.own) as r:
            self.assertEqual(r.status, 200)
        line = self.server.log.adif({})
        self.assertIn("<FREQ:9>14.230000", line)
        self.assertIn("<FREQ_RX:6>14.205", line)
        self.assertEqual(await radio.command({"cmd": "freq", "value": 7100000}), "")  # another band ends split
        self.assertFalse(radio.state["split"])

        conf = {"model": 1040, "port": "", "baud": 0, "civ": ""}
        async with self.http.put(self.base + "/api/rig", json={**conf, "port": "/dev/null"}, headers=self.own) as r:
            self.assertEqual(r.status, 200, await r.text())
        until = time.monotonic() + 10
        while radio.state["status"] != "online" or not radio.state["other"]:
            self.assertLess(time.monotonic(), until)
            await asyncio.sleep(0.05)
        async with self.http.ws_connect(self.base + "/ws/audio", headers=self.own) as ws:
            async def sound(channels):
                for _ in range(200):
                    msg = await ws.receive(timeout=20)
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        self.assertEqual(json.loads(msg.data), {"channels": channels})
                    elif len(msg.data) == audio.CHUNK * 2 * channels:
                        return array.array("h", msg.data)
                self.fail("wrong size")

            await sound(1)
            self.assertEqual(await radio.command({"cmd": "split", "value": True}), "")
            both = await sound(2)
            self.assertNotEqual(both[0::2], both[1::2])
            self.assertEqual(await radio.command({"cmd": "split", "value": False}), "")
            await sound(1)

    async def test_remote(self):
        """From outside only if the administrator allows it, and then only who may."""
        await self.login()
        where = ["local"]
        with mock.patch.object(self.server.origins, "where", lambda *_: where[0]):
            async def ask(client, method, path, data=None):
                async with client.request(method, self.base + path, json=data, headers=self.own) as r:
                    return r.status, await r.json()

            async def me(client):
                return (await ask(client, "GET", "/api/me"))[1]

            admin = self.http
            await ask(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0, "call": ""})
            for name, access in (("OE1LOC", "local"), ("OE2REM", "remote"), ("OE3BOTH", "both")):
                self.assertEqual((await ask(admin, "POST", "/api/users", {"name": name, "password": PASSWORD, "access": access}))[0], 200)
            self.assertEqual((await ask(admin, "POST", "/api/users", {"name": "OE1LOC", "access": "moon"}))[0], 400)

            # Switched off: nobody gets in from outside, whoever it is.
            self.assertFalse((await ask(admin, "GET", "/api/settings"))[1]["remote"]["enabled"])
            where[0] = "net"
            self.assertEqual(await ask(admin, "GET", "/api/settings"), (401, {"error": "rem_off"}))
            self.assertEqual((await me(admin))["why"], {"error": "rem_off"})
            self.assertEqual(await ask(admin, "POST", "/api/login", {"user": "admin", "password": PASSWORD}), (403, {"error": "rem_off"}))
            with self.assertRaises(aiohttp.WSServerHandshakeError):
                await admin.ws_connect(self.base + "/ws", headers=self.own)
            where[0] = "local"
            self.assertEqual((await ask(admin, "PUT", "/api/remote", {"enabled": True}))[1]["you"], "local")

            async def login(name):
                client = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=aiohttp.CookieJar(unsafe=True))
                self.addAsyncCleanup(client.close)
                answer = await ask(client, "POST", "/api/login", {"user": name, "password": PASSWORD})
                if answer[0] == 200:
                    await ask(client, "POST", "/api/logout", {})
                return answer

            for place, results in (("local", (200, "rem", 200)), ("vpn", ("loc", 200, 200)), ("net", ("loc", 200, 200))):
                where[0] = place
                for name, wanted in zip(("OE1LOC", "OE2REM", "OE3BOTH"), results):
                    status, answer = await login(name)
                    if wanted == 200:
                        self.assertEqual(status, 200, (place, name, answer))
                    else:
                        self.assertEqual((status, answer), (403, {"error": {"loc": "rem_user", "rem": "loc_user"}[wanted]}), (place, name))
            where[0] = "net"
            wrong = await ask(admin, "POST", "/api/login", {"user": "OE1LOC", "password": "wrong password"})
            self.assertEqual(wrong[1]["error"], "password")  # tells nothing before the password is right

            # Not from outside: that would lock out whoever does it. Switched off inside, open pages from outside close.
            self.assertEqual(await ask(admin, "PUT", "/api/remote", {"enabled": False}), (400, {"error": "rem_self"}))
            async with admin.ws_connect(self.base + "/ws", headers=self.own) as page:
                await page.receive(timeout=5)
                where[0] = "local"
                people = (await ask(admin, "GET", "/api/settings"))[1]["remote"]["people"]
                self.assertEqual([(p["user"], p["from"]) for p in people], [("admin", "net")])
                self.assertEqual((await ask(admin, "PUT", "/api/remote", {"enabled": False}))[0], 200)
                until = time.monotonic() + 5
                while not page.closed:
                    self.assertLess(time.monotonic(), until)
                    await page.receive(timeout=5)

    async def test_certificate(self):
        await self.login()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        read = chain(folder, days=10)
        pack = lambda *parts: base64.b64encode(read(*parts)).decode()

        async def ask(method, path, data=None):
            async with self.http.request(method, self.base + path, json=data, headers=self.own) as r:
                return r.status, await r.json()

        for bad, word in (({}, "tls_cert"), ({"files": ["?"]}, "tls_cert"), ({"files": [pack("leaf.crt")]}, "tls_key")):
            self.assertEqual(await ask("POST", "/api/certificate", bad), (400, {"error": word}))
        self.assertNotIn("certificate", (await ask("GET", "/api/me"))[1])
        status, info = await ask("POST", "/api/certificate", {"files": [pack("leaf.crt"), pack("leaf.key")]})
        self.assertEqual((status, info["own"]["alone"], info["own"]["names"][0]), (200, True, "station.example.org"))
        self.assertEqual((await ask("GET", "/api/me"))[1]["certificate"]["until"], info["own"]["until"])  # soon over
        self.assertEqual((await ask("GET", "/api/settings"))[1]["tls"], info)
        self.assertEqual((await ask("DELETE", "/api/certificate"))[1]["own"], None)
        self.assertNotIn("certificate", (await ask("GET", "/api/me"))[1])

    async def test_second_step(self):
        """From the internet only with a code from the app, if the administrator wants it; at home never."""
        await self.login()
        where, now = ["local"], [1_800_000_000.0]
        config = self.server.config
        config["remote"]["enabled"] = True
        code = lambda key: mfa.at(key, int(now[0] // mfa.STEP))
        with mock.patch.object(self.server.origins, "where", lambda *_: where[0]), mock.patch.object(mfa, "time", types.SimpleNamespace(time=lambda: now[0])):
            async def ask(client, method, path, data=None):
                async with client.request(method, self.base + path, json=data, headers=self.own) as r:
                    return r.status, await r.json()

            def browser():
                client = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), cookie_jar=aiohttp.CookieJar(unsafe=True))
                self.addAsyncCleanup(client.close)
                return client

            async def login(name, **more):
                self.server.throttle, self.server.guesses = auth.Throttle(), auth.Throttle()
                client = browser()
                status, answer = await ask(client, "POST", "/api/login", {"user": name, "password": PASSWORD, "take": True, **more})
                return client, status, answer.get("error", "")

            admin = self.http
            await ask(admin, "PUT", "/api/club", {"on": True, "minutes": 0, "pause": 0, "call": ""})
            self.assertEqual((await ask(admin, "POST", "/api/users", {"name": "OE2REM", "password": PASSWORD}))[0], 200)

            # Set up: the password once more, and nothing counts before the app has shown its first code.
            self.assertEqual(await ask(admin, "POST", "/api/mfa/begin", {"password": "wrong password"}), (403, {"error": "password"}))
            key = (await ask(admin, "POST", "/api/mfa/begin", {"password": PASSWORD}))[1]["secret"]
            self.assertEqual((await ask(admin, "POST", "/api/mfa/confirm", {"code": "000000"}))[1]["error"], "mfa_code")
            self.assertNotIn("mfa", config["auth"])
            spare = (await ask(admin, "POST", "/api/mfa/confirm", {"code": code(key)}))[1]["codes"]
            self.assertEqual((len(spare), (await ask(admin, "GET", "/api/me"))[1]["mfa"]), (10, {"set": True, "spare": 10, "must": False, "ask": False}))
            text = json.dumps((await ask(admin, "GET", "/api/settings"))[1])
            self.assertFalse(key in text or config["auth"]["mfa"]["spare"][0] in text)  # never shown again
            for secrets in (True, False):
                text = json.dumps(export.collect(config, secrets))
                self.assertFalse(key in text or '"mfa"' in text)

            # Two computers have to differ in the app: by their names, or by what the administrator has chosen.
            named = lambda: self.server._key_text(auth.ADMIN, "ABC")
            for host in ("shack", "klub"):
                with mock.patch.object(easyrig.app, "host_label", lambda: host):
                    self.assertEqual(named(), "otpauth://totp/EasyRIG%%20OE4JHW%%20%s:OE4JHW?secret=ABC&issuer=EasyRIG%%20OE4JHW%%20%s" % (host, host))
            await ask(admin, "PUT", "/api/mfa", {"on": False, "name": "Klub Süd"})
            self.assertIn("EasyRIG%20Klub%20Sued:", named())
            config["mfa"]["name"] = "a/" * 12
            self.assertTrue(qr.encode(self.server._key_text("OE9/" * 5, "A" * 32)))  # the longest one still fits
            config["mfa"]["name"] = ""

            # Whoever has it is asked from outside, with or without the rule. At home nobody is.
            self.assertEqual((await login("OE4JHW"))[1:], (200, ""))
            where[0] = "net"
            self.assertEqual((await login("OE4JHW"))[1:], (403, "mfa"))
            self.assertEqual((await login("OE4JHW", password="wrong password", second=code(key)))[1:], (403, "password"))
            self.assertEqual((await login("OE4JHW", second=code(key)))[1:], (403, "mfa_code"))  # has been used
            now[0] += 30
            client, status, _ = await login("OE4JHW", second=code(key)[:3] + " " + code(key)[3:])
            self.assertEqual((status, (await ask(client, "GET", "/api/settings"))[0]), (200, 200))
            self.assertEqual((await login("OE4JHW", second=code(key)))[1:], (403, "mfa_code"))  # once only
            self.assertEqual((await login("OE4JHW", second=spare[0].upper()))[1:], (200, ""))
            self.assertEqual((await login("OE4JHW", second=spare[0]))[1:], (403, "mfa_code"))
            self.assertEqual((await ask(admin, "GET", "/api/logins?user=&failed=1"))[0], 401)
            where[0] = "vpn"
            admin = (await login("OE4JHW"))[0]
            self.assertEqual((await ask(admin, "GET", "/api/logins?user=&failed=1"))[1]["rows"][0]["failed"], "code")

            # Another administrator is there: the question comes between, and the code still counts afterwards.
            await ask(admin, "POST", "/api/users", {"name": "OE5ADM", "password": PASSWORD, "admin": True})
            await login("OE5ADM")
            where[0], now[0] = "net", now[0] + 30
            self.assertEqual((await login("OE4JHW", second=code(key), take=False))[1:], (409, "admin_here"))
            self.assertEqual((await login("OE4JHW", second=code(key)))[1:], (200, ""))
            where[0] = "vpn"
            admin = (await login("OE4JHW"))[0]
            await ask(admin, "DELETE", "/api/users?name=OE5ADM")

            # A browser that is remembered: the code again after a week, whether it came with the login or later.
            week = lambda kept: round((kept["until"] - time.time()) / 86400)
            await login("OE4JHW", remember=True)
            self.assertEqual([week(k) for k in config["remembered"].values()], [365])  # over the VPN without a code
            self.server.sessions.prove("none")
            key_, kept = next(iter(config["remembered"].items()))
            with mock.patch.object(self.server.sessions, "_key", lambda _: key_):
                self.server.sessions.prove("x")
            self.assertEqual((kept["proved"], week(kept)), (True, 7))
            where[0], now[0] = "net", now[0] + 30
            await login("OE4JHW", remember=True, second=code(key))
            self.assertEqual([week(k) for k in config["remembered"].values() if k.get("proved")], [7])
            next(k for k in config["remembered"].values() if k.get("proved"))["until"] += 23 * 86400
            auth.Sessions(config)  # one from an earlier version
            self.assertEqual([week(k) for k in config["remembered"].values() if k.get("proved")], [7])
            where[0] = "vpn"
            admin = (await login("OE4JHW"))[0]

            # Logged in at home or over the VPN without it, and then with the same browser from the internet.
            where[0] = "net"
            self.assertEqual(await ask(admin, "GET", "/api/settings"), (401, {"error": "mfa_again"}))
            self.assertEqual((await ask(admin, "GET", "/api/me"))[1]["why"], {"error": "mfa_again"})
            with self.assertRaises(aiohttp.WSServerHandshakeError):
                await admin.ws_connect(self.base + "/ws", headers=self.own)

            # The rule: who has none yet needs the code of the administrator, and that counts once.
            user = (await login("OE2REM"))[0]
            self.assertEqual((await ask(user, "GET", "/api/settings"))[0], 200)
            self.assertEqual((await ask(user, "PUT", "/api/mfa", {"on": False}))[0], 403)
            self.assertEqual((await ask(user, "POST", "/api/mfa/user", {"name": "OE2REM", "what": "ticket"}))[0], 403)
            async with user.ws_connect(self.base + "/ws", headers=self.own) as page:
                await page.receive(timeout=5)
                where[0] = "local"
                admin = (await login("OE4JHW"))[0]
                rule = (await ask(admin, "PUT", "/api/mfa", {"on": True}))[1]
                self.assertEqual((rule["on"], rule["without"]), (True, ["OE2REM"]))
                until = time.monotonic() + 5
                while not page.closed:  # he is out at once
                    self.assertLess(time.monotonic(), until)
                    await page.receive(timeout=5)
            ticket = (await ask(admin, "POST", "/api/mfa/user", {"name": "oe2rem", "what": "ticket"}))[1]["code"]
            where[0] = "net"
            self.assertEqual(await ask(user, "GET", "/api/settings"), (401, {"error": "mfa_again"}))
            self.assertEqual((await login("OE2REM"))[1:], (403, "mfa_setup"))
            user, status, _ = await login("OE2REM", second=ticket)
            self.assertEqual((status, (await ask(user, "GET", "/api/me"))[1]["mfa"]), (200, {"set": False, "spare": 0, "must": True, "ask": True}))
            self.assertEqual((await login("OE2REM", second=ticket))[1:], (403, "mfa_code"))
            where[0] = "local"
            user = (await login("OE2REM"))[0]
            key2 = (await ask(user, "POST", "/api/mfa/begin", {"password": PASSWORD}))[1]["secret"]
            self.assertEqual((await ask(user, "POST", "/api/mfa/confirm", {"code": code(key2)}))[0], 200)
            where[0] = "net"
            self.assertEqual((await ask(user, "GET", "/api/settings"))[0], 200)  # the first code of the app was his second step
            self.assertEqual((await ask(user, "POST", "/api/mfa/off", {"password": PASSWORD, "code": ""}))[1]["error"], "mfa_self")
            # The administrator sets it up together with him.
            where[0] = "local"
            admin = (await login("OE4JHW"))[0]
            helped = lambda what, **more: ask(admin, "POST", "/api/mfa/user", {"name": "OE2REM", "what": what, **more})
            self.assertEqual(await helped("begin"), (400, {"error": "invalid"}))  # he has one
            await helped("reset")
            self.assertEqual((await helped("confirm", code="123456"))[1]["error"], "mfa_late")
            key2 = (await helped("begin"))[1]["secret"]
            self.assertEqual((await helped("confirm", code="abc"))[1]["error"], "mfa_code")
            self.assertEqual((len((await helped("confirm", code=code(key2)))[1]["codes"]), (await ask(admin, "GET", "/api/me"))[1]["mfa"]["set"]), (10, True))
            where[0], now[0] = "net", now[0] + 30
            self.assertEqual((await login("OE2REM", second=code(key2)))[1:], (200, ""))
            # Somebody who is not here gets the QR code by mail. It counts with the first right code, and the mail alone changes nothing.
            where[0] = "local"
            admin = (await login("OE4JHW"))[0]
            self.assertEqual((await helped("mail"))[1]["error"], "invalid")
            await helped("reset")
            self.assertEqual((await helped("mail"))[1]["error"], "mfa_mail")
            club_user = lambda: config["club"]["users"][0]
            club_user()["email"], config["mail"]["host"] = "max@example.org", "mail.example.org"
            out = []
            with mock.patch.object(mail, "send", lambda *more: out.append(more)):
                self.assertEqual(await helped("mail", lang="de"), (200, {"to": "max@example.org"}))
            _, to, subject, text, _, files = out[0]
            key3 = club_user()["offer"]["secret"]
            self.assertEqual((to, files[0][0], files[0][1][:8]), ("max@example.org", "EasyRIG-2FA.png", b"\x89PNG\r\n\x1a\n"))
            self.assertIn(key3[:4] + " " + key3[4:8], text)
            self.assertNotIn(PASSWORD, text)
            self.assertNotIn(key3, json.dumps(export.collect(config, True)) + json.dumps((await ask(admin, "GET", "/api/settings"))[1]))
            self.assertEqual((await helped("begin"))[1]["secret"], key3)  # the page shows the same one
            where[0] = "net"
            self.assertEqual((await login("OE2REM"))[1:], (403, "mfa"))
            config["mfa"]["on"] = False
            self.assertEqual((await login("OE2REM"))[1:], (200, ""))  # without the rule the mail locks nobody out
            config["mfa"]["on"] = True
            self.assertEqual((await login("OE2REM", second=code(key3)))[1:], (200, ""))
            self.assertEqual((club_user()["mfa"]["secret"], "offer" in club_user()), (key3, False))
            where[0] = "local"
            admin = (await login("OE4JHW"))[0]
            await helped("reset")
            def refuse(*_):
                raise mail.MailError("login", "no")
            with mock.patch.object(mail, "send", refuse):
                self.assertEqual((await helped("mail"))[1], {"error": "lg_mail", "detail": "no"})
            self.assertNotIn("offer", club_user())
            # An old ticket is worth nothing.
            where[0] = "local"
            admin = (await login("OE4JHW"))[0]
            self.assertEqual((await ask(admin, "POST", "/api/mfa/user", {"name": "OE2REM", "what": "reset"}))[1]["users"][0]["mfa"], False)
            ticket = (await ask(admin, "POST", "/api/mfa/user", {"name": "OE2REM", "what": "ticket"}))[1]["code"]
            now[0] += mfa.TICKET + 1
            where[0] = "net"
            self.assertEqual((await login("OE2REM", second=ticket))[1:], (403, "mfa_code"))
            # Over a VPN only if that is wanted, too. Nobody can shut himself out.
            where[0] = "vpn"
            other = (await login("OE2REM"))[0]
            self.assertEqual((await ask(other, "GET", "/api/me"))[1]["login"], True)
            admin = (await login("OE4JHW"))[0]
            self.assertEqual(await ask(admin, "PUT", "/api/mfa", {"on": True, "vpn": True}), (400, {"error": "mfa_self"}))
            self.assertFalse(config["mfa"]["vpn"])
            # Guessing: after some wrong codes this user has to wait, from whatever address.
            where[0] = "net"
            self.server.guesses = auth.Throttle()
            for _ in range(5):
                self.server.throttle = auth.Throttle()
                await ask(browser(), "POST", "/api/login", {"user": "OE4JHW", "password": PASSWORD, "second": "123456"})
            self.server.throttle = auth.Throttle()
            self.assertEqual((await ask(browser(), "POST", "/api/login", {"user": "OE4JHW", "password": PASSWORD, "second": code(key)}))[0], 429)

    def test_codes(self):
        key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # the examples of RFC 6238
        self.assertEqual([mfa.at(key, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)], ["287082", "081804", "005924", "353130"])
        self.assertEqual([mfa.match(key, "287082", 0, t) for t in (29, 30, 59, 89, 90)], [0 if t == 90 else 1 for t in (29, 30, 59, 89, 90)])
        self.assertEqual(mfa.match(key, "287082", 1, 59), 0)
        self.assertEqual(mfa.address("ABC", "OE4/X", "OE4XBA"), "otpauth://totp/EasyRIG%20OE4XBA:OE4%2FX?secret=ABC&issuer=EasyRIG%20OE4XBA")
        self.assertEqual([mfa.plain(x) for x in ("Klub  Süd №1", "ÖVSV/Küche: \n2", "局", "x" * 40)], ["Klub Sued No1", "OeVSV/Kueche 2", "", "x" * 24])
        # Compared with the package "qrcode", dot by dot.
        for text, size, digest in (("HELLO", 21, "32fbc389880456d5"), ("x" * 102, 41, "53056f55f78409b5"), ("y" * 200, 57, "313551c2c424adc1")):
            rows = qr.encode(text)
            self.assertEqual((len(rows), hashlib.sha256("".join(rows).encode()).hexdigest()[:16]), (size, digest))
        with self.assertRaises(ValueError):
            qr.encode("z" * 214)

    async def test_edge_and_busy(self):
        await self.login()
        await self.server.rig.command({"cmd": "freq", "value": 14348000, "vfo": "A"})
        self.server.config["station"] = {**self.server.config["station"], "iaru": 1}

        async def edge(word):
            for _ in range(60):
                if self.server.tx.state.get("edge") == word:
                    return
                await asyncio.sleep(0.05)
            self.fail("%s instead of %s" % (self.server.tx.state.get("edge"), word))

        await edge("over")
        for freq, word in ((14347000, "near"), (14200000, ""), (9500000, "")):  # listening to a broadcast station is no reason to warn
            await self.server.rig.command({"cmd": "freq", "value": freq, "vfo": "A"})
            await edge(word)
        # An administrator at the station is only a hint.
        async with self.http.get(self.base + "/api/busy") as r:
            self.assertEqual(await r.json(), {"busy": None})
        async with self.http.put(self.base + "/api/club", json={"on": True, "minutes": 30, "pause": 0, "call": ""}, headers=self.own) as r:
            self.assertEqual(r.status, 200)
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as page:
            await page.receive(timeout=5)
            async with self.http.get(self.base + "/api/busy") as r:
                self.assertEqual(await r.json(), {"busy": {"admin": True, "users": ["OE4JHW (Admin)"]}})

    async def test_digital(self):
        """In the simulation: a whole transmission of FT2 with all protections, and the entry in the log."""
        await self.login()
        await (await self.http.put(self.base + "/api/station", json={"call": "OE4XYZ", "locator": "JN87", "iaru": 1}, headers=self.own)).read()
        while self.server.rig.state["status"] != "online":
            await asyncio.sleep(0.1)
        state = self.server.ft.state
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as page:
            async def do(cmd, value=None):
                await page.send_json({"dev": "ft", "cmd": cmd, "value": value})

            async def wait(check, seconds=12):
                until = time.monotonic() + seconds
                while not check():
                    self.assertLess(time.monotonic(), until, state)
                    await asyncio.sleep(0.02)

            await do("mode", "FT2")
            await wait(lambda: self.server.rig.state["freq"] == 14084000 and self.server.rig.state["mode"] == "PKTUSB")
            begun, period = [], self.server.ft._period

            async def count(number, start):
                begun.append(number)
                await period(number, start)
            with mock.patch.object(self.server.ft, "_period", count):
                await wait(lambda: begun, 4.5)  # not only when the period of FT8 is over
            await do("cq")
            while True:
                answer = await page.receive_json(timeout=5)
                if "error" in answer:
                    break
            self.assertEqual((answer["error"], answer["dev"]), ("tx_off", "ft"))
            self.assertFalse(state["enabled"])
            async with self.http.put(self.base + "/api/tx", json={"enabled": True, "swr": 3, "seconds": 60, "power": 50, "bands": ["20 m"], "limits": True}, headers=self.own) as r:
                self.assertEqual(r.status, 200)
            await do("cq")
            await wait(lambda: state["sending"] == "CQ OE4XYZ JN87" and self.server.rig._link.ptt)
            await wait(lambda: self.server.rig.state["meters"].get("RFPOWER_METER_WATTS", 0) > 3)
            await wait(lambda: not state["sending"] and not self.server.rig._link.ptt)
            self.assertIsNone(self.server.tx.state["stop"])
            await wait(lambda: self.server.ft.lines and any(not line["tx"] for line in self.server.ft.lines))
            await do("halt")
            await wait(lambda: not state["enabled"])
        async with self.http.get(self.base + "/api/lines") as r:
            self.assertGreater(len(await r.json()), 1)
        began = int(time.time()) - 60
        async with self.http.post(self.base + "/api/log", json={"call": "EA4QZT", "mode": "FT2", "freq": 14085200, "rst_sent": "-07", "began": began}, headers=self.own) as r:
            self.assertEqual(r.status, 200)
        text = self.server.log.adif({})
        self.assertIn("<MODE:4>MFSK<SUBMODE:3>FT2", text)
        self.assertIn("<TIME_ON:6>" + time.strftime("%H%M%S", time.gmtime(began)), text)
        async with self.http.get(self.base + "/api/worked") as r:
            got = await r.json()
            self.assertEqual([key.split()[0] for key in got.pop("days")], ["EA4QZT"])
            self.assertEqual(got, {"countries": ["Spain"], "calls": ["EA4QZT 20 m FT2"], "places": {"Spain": ["20 m", "DIGI"]}})

    async def test_terminal_to_the_modem(self):
        await self.login()
        modem = FakeModem(fresh=True)
        self.addCleanup(modem.close)
        way = self.base + "/ws/modem?baud=115200&port="

        async def until(ws, text):
            seen = b""
            while text not in seen:
                msg = await ws.receive(timeout=5)
                self.assertEqual(msg.type, aiohttp.WSMsgType.BINARY, (seen, msg))
                seen += msg.data
            return seen

        for port, error in (("/dev/ttyNOTHING", "md_cable"), ("127.0.0.1:9", "md_net"), ("/etc/passwd", "invalid")):
            async with self.http.ws_connect(way + port, headers=self.own) as ws:
                self.assertEqual((await ws.receive_json(timeout=5))["error"], error)
        async with self.http.ws_connect(way + modem.port, headers=self.own) as ws:
            self.assertEqual((await ws.receive_json(timeout=5))["baud"], 115200)
            await ws.send_bytes(b"\r")
            await until(ws, b"cmd: ")
            self.assertFalse(modem.deaf)
            await ws.send_bytes(b"ver\r")
            await until(ws, b"SCS PTC-IIpro")
        until_quiet = time.monotonic() + 5
        while not modem.dd:  # the closed page silences it
            self.assertLess(time.monotonic(), until_quiet)
            await asyncio.sleep(0.05)
        async with self.http.ws_connect(way + modem.port, headers=self.own) as ws:
            await ws.receive_json(timeout=5)
            self.server.rig._link.ptt, before = True, modem.dd  # the modem keys the radio
            while (msg := await ws.receive(timeout=5)).type == aiohttp.WSMsgType.BINARY:
                pass
            self.assertEqual(json.loads(msg.data)["error"], "md_sent")
            until_quiet = time.monotonic() + 3
            while modem.dd <= before and time.monotonic() < until_quiet:  # the invented modem reads in a thread of its own
                await asyncio.sleep(0.02)
            self.assertGreater(modem.dd, before)
        self.server.rig._link.ptt = False

    async def test_pages_receive(self):
        """What a page shows is received without any button, and only that."""
        await self.login()
        on = lambda: "".join(name[0] for name in ("ft", "psk", "rtty") if getattr(self.server, name).state["on"])  # noqa: E731

        async def show(ws, page, wanted):
            await ws.send_json({"dev": "page", "cmd": page})
            until = time.monotonic() + 5
            while on() != wanted and time.monotonic() < until:
                await asyncio.sleep(0.05)
            self.assertEqual(on(), wanted)

        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as one, self.http.ws_connect(self.base + "/ws", headers=self.own) as two:
            for page, wanted in (("ft", "f"), ("other", "f"), ("psk", "p"), ("rtty", "r"), ("rtty", "r"), ("phone", ""), ("psk", "p")):
                await show(one, page, wanted)
            await show(two, "ft", "fp")  # the other one still looks at PSK
            await show(one, "cw", "f")
            self.server.ft._put(enabled=True)
            await show(two, "cw", "")
            self.assertFalse(self.server.ft.state["enabled"])  # nothing goes on in FT8 behind somebody who works in CW
            await show(two, "psk", "p")
        for _ in range(50):
            if not self.server.sockets:
                break
            await asyncio.sleep(0.05)
        await self.server._receive("")
        self.assertEqual(on(), "")

    def test_terminal_hangs_up(self):
        """The login of Debian 13 closes the line at its start and opens it again; that is not the end."""
        script = ("import os,time; n=os.ttyname(0); [os.close(f) for f in (0,1,2)]; time.sleep(0.6); f=os.open(n,os.O_RDWR); os.dup2(f,1);"
                  "os.write(1,b'login: '); os.write(1,b'<'+os.read(0,20)+b'>')")
        page, link = socket.socketpair()
        self.addCleanup(page.close)
        page.settimeout(10)
        proc = subprocess.Popen([sys.executable, "-I", str(Path(easyrig.__file__).parent / "terminal.py"), sys.executable, "-c", script], stdin=link)
        link.close()
        page.sendall(b"s" + struct.pack(">HHH", 4, 80, 24))
        time.sleep(0.3)
        page.sendall(b"d" + struct.pack(">H", 4) + b"abc\r")  # typed too early, but not lost
        seen = b""
        while True:
            data = page.recv(999)
            if not data:
                break
            seen += data
        self.assertIn(b"login: ", seen)
        self.assertIn(b"<abc", seen)
        self.assertEqual(proc.wait(10), 0)

    async def test_system(self):
        """Restart, power off and terminal: only on an installed station and only for administrators."""
        await self.login()

        async def ask(action):
            async with self.http.post(self.base + "/api/system/" + action, json={}, headers=self.own) as r:
                return r.status, await r.json()

        async with self.http.get(self.base + "/api/settings") as r:
            self.assertFalse((await r.json())["system"]["installed"])  # simulation, Mac
        self.assertEqual(await ask("reboot"), (400, {"error": "sys_no"}))

        async def save(data):
            async with self.http.post(self.base + "/api/export", json=data, headers=self.own) as r:
                return r.status, await r.json()
        self.assertEqual((await save({}))[1]["station"]["auth"], {})
        for wrong in ({"passwords": True}, {"passwords": True, "password": "x"}):
            self.assertEqual(await save(wrong), (403, {"error": "password"}))
        self.assertEqual((await save({"passwords": True, "password": PASSWORD}))[1]["station"]["auth"], self.server.config["auth"])
        async with self.http.ws_connect(self.base + "/ws/terminal", headers=self.own) as ws:
            self.assertEqual(await ws.receive_json(timeout=5), {"error": "sys_no"})

        folder = Path(tempfile.mkdtemp())
        self.server.system.requests, self.server.system.socket = folder, folder / "terminal.sock"
        self.server.system.state_dir = folder / "nothing"
        async with self.http.get(self.base + "/api/settings") as r:
            self.assertFalse((await r.json())["system"]["terminal"])
        self.assertEqual((await ask("reboot"))[0], 200)
        self.assertEqual([p.name for p in folder.iterdir()], ["reboot"])
        self.assertEqual((await ask("halt"))[0], 400)
        async with self.http.get(self.base + "/api/system") as r:
            first = await r.json()
        await asyncio.sleep(1.1)
        async with self.http.get(self.base + "/api/system") as r:
            load = (await r.json())["load"]
        self.assertTrue(0 <= load["cpu"] <= 100 and 0 < load["memory"][0] < load["memory"][1] and 0 < load["disk"][0] <= load["disk"][1], load)
        self.assertGreater(load["own_memory"], 10_000_000)
        self.assertEqual((first["packages"]["state"], first["packages"]["count"]), ("", None))
        self.server.system.state_dir = folder / "state"
        (folder / "state").mkdir()
        for name, text in (("system", "upgrade\n"), ("packages", "3\n"), ("system.log", "a\n\nb\n")):
            (folder / "state" / name).write_text(text)
        packages = self.server.system.packages()
        self.assertEqual((packages["state"], packages["count"], packages["log"]), ("upgrade", 3, ["a", "b"]))
        self.assertEqual(await ask("poweroff"), (400, {"error": "sys_update"}))  # not in the middle of an update
        shutil.rmtree(folder / "state")
        self.assertEqual((await ask("refresh"))[0], 200)
        self.assertTrue(self.server.system.busy())
        (folder / "refresh").unlink()
        self.server.rig.state["ptt"] = True
        self.assertEqual(await ask("poweroff"), (400, {"error": "transmitting"}))
        self.server.rig.state["ptt"] = False
        self.assertFalse((folder / "poweroff").exists())

        # The way systemd does it: one process for every connection. A shell instead of the login.
        running = []

        def serve():
            while True:
                try:
                    link = listener.accept()[0]
                except OSError:
                    return
                running.append(subprocess.Popen([sys.executable, "-I", str(Path(easyrig.__file__).parent / "terminal.py"), "/bin/sh"], stdin=link))
                link.close()

        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(folder / "terminal.sock"))
        listener.listen()
        threading.Thread(target=serve, daemon=True).start()
        async with self.http.get(self.base + "/terminal") as r:
            self.assertIn("style-src 'self' 'unsafe-inline'", r.headers["Content-Security-Policy"])
        async with self.http.get(self.base + "/") as r:
            self.assertNotIn("unsafe", r.headers["Content-Security-Policy"])
        with self.assertRaises(aiohttp.WSServerHandshakeError):  # another web page
            await self.http.ws_connect(self.base + "/ws/terminal", headers={"Origin": "https://example.org"})

        async def until(ws, text):
            seen = b""
            while text not in seen:
                msg = await ws.receive(timeout=10)
                self.assertEqual(msg.type, aiohttp.WSMsgType.BINARY, seen)
                seen += msg.data
            return seen

        async with self.http.ws_connect(self.base + "/ws/terminal", headers=self.own) as ws:
            await ws.send_json({"size": [91, 33]})
            await ws.send_bytes(b"stty size; echo $((6*7))x; sleep 1000\n")
            self.assertIn(b"33 91", await until(ws, b"42x"))
        until_gone = time.monotonic() + 5
        while running[0].poll() is None:  # the closed page ends the shell
            self.assertLess(time.monotonic(), until_gone)
            await asyncio.sleep(0.05)
        async with self.http.ws_connect(self.base + "/ws/terminal", headers=self.own) as ws:
            await ws.send_bytes(b"echo $((6*7))x\n")
            await until(ws, b"42x")
            await ws.send_bytes(b"exit\n")
            while (await ws.receive(timeout=5)).type == aiohttp.WSMsgType.BINARY:
                pass
            self.assertTrue(ws.closed)
        async with self.http.ws_connect(self.base + "/ws/terminal", headers=self.own) as ws:
            await ws.send_bytes(b"echo $((6*7))x\n")
            await until(ws, b"42x")
            with mock.patch.object(club, "is_admin", return_value=False):  # the rights are taken away
                until_gone = time.monotonic() + 5
                while not ws.closed and time.monotonic() < until_gone:
                    msg = await ws.receive(timeout=5)
            self.assertTrue(ws.closed)
        listener.close()

    async def test_spots(self):
        await self.login()
        async with self.http.get(self.base + "/api/spots") as r:
            invented = await r.json()
        self.assertGreater(len(invented), 50)
        self.assertEqual([s["time"] for s in invented], sorted((s["time"] for s in invented), reverse=True))
        heard, port = [], device.free_port()

        async def node(reader, writer):
            writer.write(b"\xff\xfb\x01Welcome\r\nlogin: ")
            heard.append((await reader.readline()).decode().strip())
            writer.write(b"password: ")
            heard.append((await reader.readline()).decode().strip())
            writer.write(b"Hello\r\nOE4XYZ-2 de TEST 27-Dec-2026 1153Z dxspider >\r\n")
            heard.append((await reader.readline()).decode().strip())
            today = time.strftime("%d-%b-%Y %H%M", time.gmtime(time.time() - 600))
            writer.write(("  14025.0 K1ABC       %sZ up 1              <DL1ABC>\r\n" % today).encode())
            writer.write(("DX de OE1ABC-2:   7074.0  JA1XYZ       \x07<b>FT8</b> -12 dB          %sZ\r\n" % time.strftime("%H%M", time.gmtime())).encode())
            await reader.read()

        server = await asyncio.start_server(node, "127.0.0.1", port)
        try:
            async with self.http.ws_connect(self.base + "/ws", headers=self.own) as page:
                async with self.http.put(self.base + "/api/cluster", json={"enabled": True, "host": "127.0.0.1", "port": port, "call": "oe4xyz-2", "password": "secret word"}, headers=self.own) as r:
                    self.assertNotIn("password", await r.json())
                got = []
                while len(got) < 2:
                    data = json.loads((await page.receive(timeout=10)).data)
                    if any(s["call"] in ("K1ABC", "JA1XYZ") for s in data.get("spots", [])):
                        got += data["spots"]
            self.assertEqual(heard, ["OE4XYZ-2", "secret word", "show/dx 100"])
            self.assertEqual([(s["call"], s["de"], s["mode"], s["by"], s["to"], s["flag"]) for s in got], [("K1ABC", "DL1ABC", "CW", "EU", "NA", "us"), ("JA1XYZ", "OE1ABC", "FT8", "EU", "AS", "jp")])
            self.assertEqual(self.server.cluster.state["status"], "online")
        finally:
            server.close()

    async def test_simulated_spectrum(self):
        await self.login()
        async with self.http.put(self.base + "/api/sdr", json={"enabled": True}, headers=self.own) as r:
            self.assertEqual((await r.json())["error"], "sdr_choose")
        async with self.http.get(self.base + "/api/sdr") as r:
            device_ = (await r.json())["devices"][0]
        async with self.http.put(self.base + "/api/sdr", json={"enabled": True, "device": device_["id"], "name": device_["name"]}, headers=self.own) as r:
            self.assertEqual(r.status, 200)
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as ws, self.http.ws_connect(self.base + "/ws/spectrum", headers=self.own) as lines:
            async def line(freq, span):
                until = time.monotonic() + 5
                while time.monotonic() < until:
                    data = (await lines.receive(timeout=5)).data
                    if struct.unpack("<dd", data[:16]) == (freq - span / 2, span):
                        return self.assertEqual(len(data), 16 + 1024)
                self.fail("the spectrum does not follow")
            await line(14205000, 50000)
            await ws.send_json({"cmd": "freq", "value": 7100000})
            await line(7100000, 50000)
            await ws.send_json({"dev": "sdr", "cmd": "span", "value": 200000})
            await line(7100000, 200000)
            await ws.send_json({"dev": "sdr", "cmd": "fixed", "value": True})
            await asyncio.sleep(0.3)
            await ws.send_json({"cmd": "freq", "value": 7110000})
            await asyncio.sleep(0.5)
            await line(7100000, 200000)
            await ws.send_json({"cmd": "freq", "value": 7195000})
            await line(7195000, 200000)

    async def test_filters(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        mine = {"now": {"bands": ["40 m"]}, "name": "Nacht", "own": [{"name": "Nacht", "bands": ["40 m"]}]}
        self.assertEqual((await self.call(user, "PUT", "/api/filters/dx", mine))[0], 200)
        self.assertEqual((await self.call(user, "PUT", "/api/filters/other", mine))[0], 403)
        self.assertEqual((await self.call(user, "PUT", "/api/filters/ota", {"own": 3}))[0], 400)
        found = (await self.call(user, "GET", "/api/filters"))[1]
        self.assertEqual((found["dx"]["name"], found["dx"]["now"]["bands"], found["ota"]["now"]), ("Nacht", ["40 m"], None))
        self.assertEqual((await self.call(admin, "GET", "/api/filters"))[1]["dx"]["own"], [])  # everybody has his own

    async def test_backup(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await self.call(admin, "GET", "/api/backup"))[1]["days"], [])
        found = (await self.call(admin, "POST", "/api/backup"))[1]
        self.assertEqual((found["days"], found["stick"], found["error"]), ([time.strftime("%Y-%m-%d")], None, ""))
        for method in ("GET", "POST", "PUT"):
            self.assertEqual((await self.call(user, method, "/api/backup", {}))[0], 403)
        folder = Path(tempfile.mkdtemp())
        self.server.system.requests = folder
        await self.call(user, "POST", "/api/log", {"call": "JA1XYZ", "mode": "CW", "freq": 14010000})
        self.assertTrue((await self.call(admin, "POST", "/api/backup"))[1]["stick"])
        self.assertTrue((folder / "stick").exists())
        out = self.server.config.dir / "backup" / "stick" / time.strftime("%Y-%m-%d")
        self.assertIn("<CALL:6>JA1XYZ", "".join(p.read_text() for p in out.glob("*.adi")))
        (folder / "stick").unlink()
        self.assertFalse((await self.call(admin, "PUT", "/api/backup", {"stick": False}))[1]["stick"])
        await self.call(admin, "POST", "/api/backup")
        self.assertFalse((folder / "stick").exists())
        shutil.rmtree(folder)
        # What was damaged is told to an administrator until he has read it.
        self.assertNotIn("rescued", (await self.call(admin, "GET", "/api/me"))[1])
        self.server._rescued("", mock.Mock(rescued="2026-12-01"), mock.Mock(rescued=None))
        self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["rescued"], [{"what": "settings", "name": "", "day": "2026-12-01"}])
        self.assertNotIn("rescued", (await self.call(user, "GET", "/api/me"))[1])
        await self.call(admin, "POST", "/api/rescued", {})
        self.assertNotIn("rescued", (await self.call(admin, "GET", "/api/me"))[1])

    async def test_name_of_a_user(self):
        """The administrator enters it, the user sees it as his own and can change it."""
        admin = await self.club_station()
        new = {"name": "OE1ABC", "person": "  Max Muster ", "password": "first password"}
        answer = (await self.call(admin, "POST", "/api/users", new))[1]
        self.assertEqual([(u["name"], u["person"]) for u in answer["users"]], [("OE1ABC", "Max Muster")])
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await self.call(user, "GET", "/api/settings"))[1]["operator"]["name"], "Max Muster")
        self.assertEqual((await self.call(user, "PUT", "/api/operator", {"call": "OE1ABC", "name": "Maxi"}))[0], 200)
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "email": "a@example.org"}))[1]["users"][0]["person"], "Maxi")  # not sent, not changed
        self.assertEqual((await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "person": "Eva"}))[1]["users"][0]["person"], "Eva")
        self.assertEqual((await self.call(user, "GET", "/api/settings"))[1]["operator"]["call"], "OE1ABC")

    async def test_logbook_by_mail(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password", "email": "max@example.org"})
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await self.call(user, "GET", "/api/log/mail"))[1], {"ready": False, "to": "max@example.org"})
        self.assertEqual((await self.call(user, "POST", "/api/log/mail", {"to": "max@example.org"}))[1]["error"], "lg_nomail")
        post = FakeMail(self.server.certs, "tls")
        await post.start()
        self.addAsyncCleanup(post.stop)
        self.server.config["mail"] = {"host": "localhost", "port": post.port, "security": "tls", "user": "robot", "password": "mail secret", "sender": "club@example.org"}
        self.assertEqual((await self.call(user, "GET", "/api/log/mail"))[1]["ready"], True)
        self.assertEqual((await self.call(admin, "GET", "/api/log/mail"))[1]["to"], "club@example.org")
        send = lambda who, to, query="": self.call(who, "POST", "/api/log/mail" + query, {"to": to, "lang": "de"})
        with mock.patch.object(mail.ssl, "create_default_context", lambda: self.tls):
            self.assertEqual((await send(user, "max@example.org"))[1]["error"], "lg_none")
            for call, freq in (("DL1QA", 14200000), ("DL1QB", 7100000)):
                self.assertEqual((await self.call(user, "POST", "/api/log", {"call": call, "freq": freq, "mode": "USB"}))[0], 200)
            for bad in ("", "max", "a@example.org, b@example.org", "a@example.org\nBcc: b@example.org"):
                self.assertEqual((await send(user, bad))[1]["error"], "email")
            self.assertEqual((await send(user, "friend@example.org"))[1], {"to": "friend@example.org", "count": 2})
            self.assertEqual((post.mails[-1][0], "QSOs: 2" in post.mails[-1][1], [name for name, _ in post.files]), ("friend@example.org", True, ["oe1abc.adi"]))
            text = post.files[0][1].decode()
            self.assertTrue("DL1QA" in text and "DL1QB" in text)
            self.assertEqual((await send(user, "max@example.org", "?band=40%20m"))[1]["count"], 1)
            self.assertNotIn(b"DL1QA", post.files[0][1])
            mine = self.server.members["OE1ABC"].log
            with mock.patch.object(mine, "adif", lambda *a, **k: "x" * 1_200_000):
                self.assertEqual((await send(user, "max@example.org"))[0], 200)
            self.assertEqual(post.files[0][0], "oe1abc.zip")
            # The log file of EasyRIG goes the same way, but only for administrators.
            self.assertEqual((await self.call(user, "POST", "/api/diary/mail", {"to": "max@example.org"}))[0], 403)
            self.assertEqual((await self.call(admin, "POST", "/api/diary/mail", {"to": "max"}))[1]["error"], "email")
            (Path(self.server.config.dir) / diary.NAME).write_text("this is what happened\n")
            self.assertEqual((await self.call(admin, "POST", "/api/diary/mail", {"to": "friend@example.org", "lang": "de"}))[1], {"to": "friend@example.org"})
            self.assertEqual((post.mails[-1][0], post.files[0][0]), ("friend@example.org", "easyrig-log.zip"))
            with zipfile.ZipFile(io.BytesIO(post.files[0][1])) as box:
                self.assertIn(b"this is what happened", box.read("easyrig-log.txt"))
            self.server.config["mail"]["password"] = "wrong"
            self.assertEqual((await send(user, "max@example.org"))[1], {"error": "lg_mail", "detail": "535 no"})
            for _ in range(20):
                status, answer = await send(user, "max@example.org")
            self.assertEqual((status, answer["error"]), (429, "lg_often"))
            self.assertEqual((await send(admin, "max@example.org"))[1]["error"], "lg_none")  # everybody is counted for himself

    async def test_net_into_the_log(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await self.call(user, "POST", "/api/net/in", {"call": "OE1QA"}))[1], {"error": "net_none"})
        self.assertEqual((await self.call(user, "POST", "/api/net/start", {"name": "Runde"}))[0], 200)
        for call in ("OE1QA", "OE1QB"):
            self.assertEqual((await self.call(user, "POST", "/api/net/in", {"call": call, "sent": "59"}))[0], 200)
        self.assertEqual((await self.call(user, "POST", "/api/net/in", {"call": "OE1QA"}))[1], {"error": "net_twice"})
        self.assertIsNone((await self.call(admin, "GET", "/api/net"))[1]["net"])  # everybody has his own
        path = self.server.members["OE1ABC"].config.dir / "net.json"
        kept = json.loads(path.read_text("utf-8"))
        for row, ago in zip(kept["net"]["rows"], (9000, 60)):  # a long one: the time is that of the check-in
            row["time"] -= ago
        path.write_text(json.dumps(kept))
        status, got = await self.call(user, "POST", "/api/net/end", {"keep": True})
        self.assertEqual((status, got["logged"], got["net"], got["names"]), (200, 2, None, ["Runde"]))
        rows = (await self.call(user, "GET", "/api/log"))[1]["rows"]
        self.assertEqual({(r["call"], r["comment"], r["mode"]) for r in rows}, {("OE1QA", "Net: Runde", "SSB"), ("OE1QB", "Net: Runde", "SSB")})
        self.assertEqual({r["call"]: r["time"][:16] for r in rows}["OE1QA"], time.strftime("%Y-%m-%d %H:%M", time.gmtime(kept["net"]["rows"][0]["time"])))
        path.write_text(json.dumps(kept))  # the power failed after the log and before the end
        self.assertEqual((await self.call(user, "POST", "/api/net/end", {"keep": True}))[1]["logged"], 0)
        self.assertEqual((await self.call(user, "GET", "/api/log"))[1]["total"], 2)
        await self.call(user, "POST", "/api/net/start", {"name": "Weg"})
        await self.call(user, "POST", "/api/net/in", {"call": "OE1QC"})
        self.assertEqual((await self.call(user, "POST", "/api/net/end", {"keep": False}))[1]["logged"], 0)
        self.assertEqual((await self.call(user, "GET", "/api/log"))[1]["total"], 2)
        for bad in ({"id": "x"}, {}):
            self.assertEqual((await self.call(user, "POST", "/api/net/done", bad))[0], 400)

    async def test_drafts(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertEqual((await self.call(user, "PUT", "/api/draft/qso", {"data": {"call": "JA1XYZ"}, "page": "a1"}))[0], 200)
        found = (await self.call(user, "GET", "/api/draft"))[1]["qso"]
        self.assertEqual((found["data"], found["page"]), ({"call": "JA1XYZ"}, "a1"))
        self.assertEqual((await self.call(admin, "GET", "/api/draft"))[1], {})
        self.assertEqual((await self.call(user, "PUT", "/api/draft/other", {}))[0], 403)

    async def test_webcam(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        found = (await self.call(admin, "GET", "/api/webcam"))[1]
        self.assertEqual(([c["id"] for c in found["cams"]], found["users"]), (["sim1", "sim2"], False))
        for method in ("GET", "PUT"):
            self.assertEqual((await self.call(user, method, "/api/webcam", {}))[0], 403)

        async def state(http):
            async with http.ws_connect(self.base + "/ws") as ws:
                while True:
                    data = json.loads((await ws.receive(timeout=5)).data)
                    if "rig" in data:  # everything at once
                        return data.get("webcam")

        async def look(http, which="sim1"):
            async with http.ws_connect(self.base + "/ws/camera?id=" + which) as ws:
                return (await ws.receive(timeout=5)).data

        running = self.server.cameras.running
        self.assertEqual([c["id"] for c in (await state(admin))["cams"]], ["sim1", "sim2"])
        self.assertIsNone(await state(user))
        self.assertEqual((await look(admin))[:2], b"\xff\xd8")
        self.assertNotIsInstance(await look(user), bytes)  # only administrators
        self.assertNotIsInstance(await look(admin, "/dev/video0"), bytes)
        await asyncio.sleep(camera.WAIT + 0.5)
        self.assertIsNone(running["sim1"]._task)  # nobody looks: switched off
        cams = {"sim1": {"on": False}, "sim2": {"on": True, "name": "Mast", "turn": True}}
        await self.call(admin, "PUT", "/api/webcam", {"users": True, "cams": cams})
        self.assertEqual((await state(user))["cams"], [{"id": "sim2", "name": "Mast", "turn": True}])
        self.assertEqual((await look(user, "sim2"))[:2], b"\xff\xd8")
        self.assertNotIsInstance(await look(admin, "sim1"), bytes)
        # Taken back while somebody is looking.
        async with user.ws_connect(self.base + "/ws/camera?id=sim2") as ws:
            self.assertIsInstance((await ws.receive(timeout=5)).data, bytes)
            await self.call(admin, "PUT", "/api/webcam", {"users": False, "cams": cams})
            for _ in range(5):
                if (await ws.receive(timeout=5)).type != aiohttp.WSMsgType.BINARY:
                    break
            else:
                self.fail("still sees something")

    async def test_leaving(self):
        """Switching off the computer when logging out."""
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password"})
        user = (await self.person("OE1ABC", "first password"))[0]
        self.assertNotIn("leave", (await self.call(admin, "GET", "/api/me"))[1])  # nothing to switch off in the simulation
        folder = Path(tempfile.mkdtemp())
        self.server.system.requests, self.server.system.state_dir = folder, folder / "nothing"
        self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["leave"], {"ask": False})
        self.assertEqual((await self.call(admin, "PUT", "/api/leave", {"ask": True}))[1], {"ask": True})
        self.assertEqual((await self.call(admin, "GET", "/api/me"))[1]["leave"], {"ask": True})
        for method, path in (("GET", "/api/leave"), ("PUT", "/api/leave"), ("POST", "/api/system/poweroff")):
            self.assertEqual((await self.call(user, method, path, {}))[0], 403)
        self.assertNotIn("leave", (await self.call(user, "GET", "/api/me"))[1])
        here = (await self.call(admin, "GET", "/api/leave"))[1]
        self.assertEqual((here["others"], here["local"]), ([], True))
        self.server.people["page"] = ("token", "OE1ABC")
        self.assertEqual((await self.call(admin, "GET", "/api/leave"))[1]["others"], ["OE1ABC"])
        del self.server.people["page"]
        # A transmission ends first.
        released = []

        async def release(*_):
            released.append(1)
            self.server.tx.state["on"], self.server.rig.state["ptt"] = False, False

        self.server.tx.state["on"], self.server.rig.state["ptt"] = True, True
        with mock.patch.object(self.server.tx, "release", release):
            self.assertEqual((await self.call(admin, "POST", "/api/system/poweroff"))[0], 200)
        self.assertEqual((released, [p.name for p in folder.iterdir()]), ([1], ["poweroff"]))
        (folder / "poweroff").unlink()
        # Before that the antenna goes in, the rotator to its parking position and the radio off.
        server, gone = self.server, lambda: (folder / "poweroff").exists()

        async def until(check):
            for _ in range(400):
                if check():
                    return
                await asyncio.sleep(0.05)
            self.fail(server.closing.state)
        server.rig.state.update(ptt=False)
        server.antenna.state.update(enabled=True, status="online", khz=14100, moving=False, name="Ultrabeam")
        server.rotor.state.update(enabled=True, status="online", az=100, target=None, moving=False, park=None)
        self.assertEqual({k: v for k, v in (await self.call(admin, "GET", "/api/leave"))[1]["before"].items() if k != "radio"}, {"antenna": "Ultrabeam", "rotor": True, "park": None, "proven": True})
        server.rotor.state["park"] = 90
        told, refuse = [], [""]

        async def antenna(msg):
            told.append(msg["cmd"])
            server.antenna.state.update(khz=0)
            return ""

        async def rotator(msg):
            told.append((msg["cmd"], msg["value"]))
            server.rotor.state.update(az=92)
            return refuse[0]

        async def radio(msg):
            told.append((msg["cmd"], msg["value"]))
            server.rig.state.update(status="offline")
            return ""
        before = {"before": ["radio", "antenna", "rotor", "nonsense"]}
        with mock.patch.object(closing, "SETTLED", 0.3), mock.patch.object(server.antenna, "command", antenna), mock.patch.object(server.rotor, "command", rotator), mock.patch.object(server.rig, "command", radio), \
                mock.patch.dict(server.rig.state, {"status": "online", "power": {"proven": True, "busy": ""}}):
            self.assertEqual((await self.call(user, "POST", "/api/system/stay", {}))[0], 403)
            refuse[0] = "rotor_refused"
            self.assertEqual((await self.call(admin, "POST", "/api/system/poweroff", before))[0], 200)
            self.assertEqual((await self.call(admin, "POST", "/api/system/poweroff", before))[1], {"error": "wait"})
            await until(lambda: server.closing.state["word"] == "stuck")
            self.assertEqual((server.closing.state["steps"], gone()), ({"antenna": "done", "rotor": "failed", "radio": "wait"}, False))
            self.assertNotIn(("power", False), told)  # the radio stays on as long as it is not clear what happens
            self.assertEqual((await self.call(admin, "POST", "/api/system/stay", {}))[0], 200)
            self.assertEqual(server.closing.state, {"word": "", "steps": {}})
            refuse[0] = ""
            told.clear()
            server.antenna.state.update(khz=14100)
            self.assertEqual((await self.call(admin, "POST", "/api/system/poweroff", before))[0], 200)
            await until(gone)
            self.assertEqual((sorted(told[:2], key=str), told[2:], server.closing.state["word"]), ([("turn", 90), "retract"], [("power", False)], "off"))
        shutil.rmtree(folder)

    async def test_forgotten_password(self):
        admin = await self.club_station()
        await self.call(admin, "POST", "/api/users", {"name": "OE1ABC", "password": "first password", "email": "max@example.org"})
        await self.call(admin, "POST", "/api/users", {"name": "Eva", "password": "second password"})
        nobody = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.tls), headers=self.own)
        self.addAsyncCleanup(nobody.close)
        self.assertEqual((await self.call(nobody, "GET", "/api/me"))[1]["reset"], False)
        self.assertEqual((await self.call(nobody, "POST", "/api/forgot", {"user": "OE1ABC"}))[0], 400)

        for security in ("tls", "starttls"):
            post = FakeMail(self.server.certs, security)
            await post.start()
            self.addAsyncCleanup(post.stop)
            conf = {"host": "localhost", "port": post.port, "security": security, "user": "robot", "password": "mail secret", "sender": "club@example.org", "lang": "de"}
            self.assertEqual((await self.call(admin, "PUT", "/api/mail", conf))[1]["error"], "mail_cert")  # not a trusted certificate
            self.assertEqual(post.mails, [])
            trust = mock.patch.object(mail.ssl, "create_default_context", lambda: self.tls)
            with trust:
                self.assertEqual((await self.call(admin, "PUT", "/api/mail", {**conf, "password": "wrong"}))[1]["error"], "mail_login")
                with mock.patch.object(mail, "provider", return_value="gmx"):
                    self.assertEqual((await self.call(admin, "PUT", "/api/mail", {**conf, "password": "wrong"}))[1]["error"], "mail_gmx")
                status, answer = await self.call(admin, "PUT", "/api/mail", conf)
            self.assertEqual((status, answer["stored"], "password" in answer), (200, True, False))
            self.assertEqual(post.mails[0][0], "club@example.org")
        self.assertNotIn("mail secret", json.dumps((await self.call(admin, "GET", "/api/settings"))[1]))

        with trust:
            # The same answer whether the user exists, has an address, or not.
            for name in ("nobody", "Eva", "admin", "MAX@example.org", "oe1abc"):
                self.assertEqual(await self.call(nobody, "POST", "/api/forgot", {"user": name, "lang": "de"}), (200, {"ok": True}), name)
            for _ in range(50):
                if len(post.mails) == 2:
                    break
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.3)
        self.assertEqual([m[0] for m in post.mails[1:]], ["max@example.org"])  # one mail, although asked twice
        code = re.search(r"Code: (\d{8})", post.mails[1][1]).group(1)
        self.assertIn("OE1ABC", post.mails[1][1])
        wrong = "%08d" % ((int(code) + 1) % 100_000_000)
        self.assertEqual((await self.call(nobody, "POST", "/api/reset", {"user": "oe1abc", "code": wrong, "password": "third password"}))[1]["error"], "code")
        self.assertEqual((await self.call(nobody, "POST", "/api/reset", {"user": "Eva", "code": code, "password": "third password"}))[1]["error"], "code")
        self.assertEqual((await self.call(nobody, "POST", "/api/reset", {"user": "oe1abc", "code": code, "password": "short"}))[1]["error"], "short")
        self.assertEqual((await self.call(nobody, "POST", "/api/reset", {"user": "max@example.org", "code": code, "password": "third password"}))[0], 200)
        self.assertEqual((await self.call(nobody, "POST", "/api/reset", {"user": "oe1abc", "code": code, "password": "fourth password"}))[0], 403)
        self.assertEqual((await self.person("OE1ABC", "first password"))[1], 403)
        self.assertEqual((await self.person("OE1ABC", "third password"))[1], 200)

    async def test_foreign_origin(self):
        await self.login()
        self.assertEqual((await self.post("/api/log", {"call": "OE1ABC"}, Origin="https://evil.example"))[0], 403)
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.http.ws_connect(self.base + "/ws", headers={"Origin": "https://evil.example"})

    async def test_tuning(self):
        await self.login()
        async with self.http.ws_connect(self.base + "/ws", headers=self.own) as ws:
            state = {}

            async def until(check):
                end = time.monotonic() + 5
                while not check():
                    data = await ws.receive_json(timeout=max(0.1, end - time.monotonic()))
                    if "error" in data:
                        return data["error"]
                    state.update(data.get("rig") or {})
            await until(lambda: state.get("status") == "online" and state.get("freq"))
            await ws.send_json({"cmd": "freq", "value": 7074000})
            await until(lambda: state["freq"] == 7074000 and state["band"] == "40 m")
            await until(lambda: state["other"])
            await ws.send_json({"cmd": "freq", "value": 7100000, "vfo": "B"})
            await until(lambda: state["other"]["freq"] == 7100000)
            self.assertEqual((state["freq"], state["vfo"]), (7074000, "A"))
            await ws.send_json({"cmd": "mode", "value": "PKTUSB"})
            await until(lambda: state["mode"] == "PKTUSB")
            await ws.send_json({"cmd": "ptt", "value": 1})
            self.assertEqual(await until(lambda: False), "invalid")

    async def test_audio(self):
        await self.login()
        async with self.http.ws_connect(self.base + "/ws/audio", headers=self.own) as ws:
            await ws.receive(timeout=5)  # the simulation needs a moment to make its signal
            begun, size = time.monotonic(), 0
            while time.monotonic() - begun < 1.5:
                size += len((await ws.receive(timeout=2)).data)
        self.assertAlmostEqual(size / 1.5, 32000, delta=6400)  # 16 kHz, 16 bit


@unittest.skipUnless(hamlib.tool("rigctld") and shutil.which(hamlib.tool("rigctld")), "Hamlib is missing")
class HamlibTest(unittest.IsolatedAsyncioTestCase):
    """The real rigctld with Hamlib's built-in dummy radio."""

    async def test_dummy(self):
        folder = tempfile.mkdtemp()
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1, "maker": "Hamlib", "name": "Dummy"}
        radio = rig.Rig(config)
        radio.start()
        try:
            for _ in range(150):
                await asyncio.sleep(0.1)
                if radio.state["status"] == "online":
                    break
            self.assertEqual(radio.state["status"], "online", radio.state["error"])
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14074000}), "")
            self.assertEqual(await radio.command({"cmd": "mode", "value": "USB"}), "")
            self.assertEqual(await radio.command({"cmd": "vfo", "value": "B"}), "")
            self.assertEqual(await radio.command({"cmd": "level", "name": "RF", "value": 0.5}), "")
            await asyncio.sleep(3)
            self.assertEqual(radio.state["vfo"], "B")
            self.assertEqual(radio.state["levels"]["RF"], 0.5)
            pid = radio._proc.pid
            radio._proc.kill()  # cable pulled, rigctld died: EasyRIG has to come back by itself
            for _ in range(200):
                await asyncio.sleep(0.1)
                if radio.state["status"] == "online" and radio._proc and radio._proc.pid != pid:
                    break
            self.assertEqual(radio.state["status"], "online")
        finally:
            await radio.stop()
            shutil.rmtree(folder, True)

    async def test_icom_scope(self):
        """The spectrum of an IC-7300 comes over the line that Hamlib uses, and Hamlib does not notice."""
        radio, folder = FakeIcom(), tempfile.mkdtemp()
        config = Config(folder)
        config["rig"] = {"model": 3073, "maker": "Icom", "name": "IC-7300", "port": radio.port, "baud": 115200, "civ": ""}
        config["sdr"].update(enabled=True, source="rig", span=50000)
        ours, changed = rig.Rig(config), asyncio.Event()
        scope = sdr.Sdr(config, False, ours, changed)
        ours.start()
        try:
            for _ in range(150):
                await asyncio.sleep(0.1)
                if ours.state["status"] == "online":
                    break
            self.assertEqual((ours.state["status"], ours.state["freq"], ours.state["caps"]["scope"]), ("online", 14200000, True))
            self.assertFalse(radio.output)  # nobody looks
            lines = scope.listen()

            async def line(start, span):
                until = time.monotonic() + 8
                while time.monotonic() < until:
                    data = await asyncio.wait_for(lines.get(), 8)
                    if struct.unpack("<dd", data[:16]) == (start, span):
                        return data[16:]
                self.fail("the scope does not follow")

            levels = await line(14175000, 50000)
            self.assertEqual(len(levels), 1024)
            self.assertAlmostEqual(14175000 + (levels.index(max(levels)) + 0.5) * 50000 / 1024, 14205000, delta=150)
            self.assertEqual(scope.state["status"], "online")
            # Commands work as before while it is running.
            self.assertEqual(await ours.command({"cmd": "freq", "value": 14210000}), "")
            await line(14185000, 50000)
            self.assertEqual((radio.freq, ours.state["status"]), (14210000, "online"))
            self.assertEqual(await scope.command({"cmd": "span", "value": 200000}), "")
            await line(14110000, 200000)
            for _ in range(20):
                self.assertTrue(ours.state["status"] == "online")
                await asyncio.sleep(0.1)
            scope.leave(lines)
            await scope.stop()
            await asyncio.sleep(0.3)
            self.assertFalse(radio.output)
            # The line is set up so that nothing arrives.
            radio.scope = False
            with mock.patch.object(sdr.time, "monotonic", lambda now=time.monotonic: now() * 20):
                scope.listen()
                for _ in range(60):
                    await asyncio.sleep(0.1)
                    if scope.state["error"]:
                        break
            self.assertEqual(scope.state["error"], "sdr_rig")
            port = ours.scope.port
        finally:
            await scope.stop()
            await ours.stop()
            radio.close()
            shutil.rmtree(folder, True)
        self.assertIsNone(ours.scope)
        self.assertFalse(os.path.exists(port))

    async def test_radio_that_refuses_its_preamplifier(self):
        """As on a band without one: nothing is shown, and the radio is still read often enough."""
        folder, fake = tempfile.mkdtemp(), FakeRadio()
        self.addCleanup(shutil.rmtree, folder, True)
        del fake.values["PA0"], fake.values["RA0"]
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1042, "maker": "Yaesu", "name": "FTDX10", "port": fake.port, "baud": 38400}
        radio = rig.Rig(config)
        radio.start()
        try:
            for _ in range(300):
                await asyncio.sleep(0.1)
                if radio.state["status"] == "online":
                    break
            await asyncio.sleep(3)
            self.assertEqual([v for v in radio.state["front"].values() if v is not None], [])
            for code, seen in (("2", True), ("0", False), ("2", True)):
                fake.values["TX"] = code
                await asyncio.sleep(2)
                self.assertEqual(radio.state["ptt"], seen)
        finally:
            await radio.stop()
            fake.close()

    async def test_ftdx10(self):
        """Hamlib's own FTDX10 driver, talking to a radio that only exists in software."""
        folder, fake = tempfile.mkdtemp(), FakeRadio()
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1042, "maker": "Yaesu", "name": "FTDX10", "port": fake.port, "baud": 38400}
        radio = rig.Rig(config)
        radio.start()
        try:
            for _ in range(200):
                await asyncio.sleep(0.1)
                if radio.state["status"] != "offline":
                    break
            self.assertEqual(radio.state["status"], "online", (radio.state["error"], fake.heard))
            await asyncio.sleep(5)
            self.assertEqual((radio.state["freq"], radio.state["mode"], radio.state["vfo"]), (14205000, "USB", "A"))
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14074000}), "")
            self.assertEqual(fake.values["FA"], "014074000")
            self.assertEqual(await radio.command({"cmd": "mode", "value": "PKTUSB"}), "")
            self.assertEqual(fake.values["MD0"], "C")
            self.assertEqual(await radio.command({"cmd": "width", "value": 500}), "")
            await radio.wide()  # filter and roofing filter
            await radio._read_mode()
            self.assertEqual((radio.state["width"], fake.values["RF0"]), (3000, "7"))
            fake.values["RF0"] = "6"
            self.assertEqual(await radio.command({"cmd": "width", "value": 3500}), "")
            await radio.wide()
            self.assertEqual((radio.state["width"], fake.values["RF0"]), (3500, "6"))  # wide enough already
            for value, code in ((False, "1"), (True, "2")):
                self.assertEqual(await radio.command({"cmd": "func", "name": "COMP", "value": value}), "")
                self.assertEqual((fake.values["PR0"], radio.state["funcs"]["COMP"]), (code, value))
            # DNR and noise blanker with their steps, the microphone equalizer, which Hamlib does not know, and one switch for both kinds of notch.
            for name, key in (("NR", "NR0"), ("NB", "NB0")):
                for on in (True, False):
                    self.assertEqual(await radio.command({"cmd": "func", "name": name, "value": on}), "", name)
                    self.assertEqual(fake.values[key], str(int(on)), name)
            for name, value, key, code in (("NR", 9 / 15, "RL0", "09"), ("NR", 0, "RL0", "01"), ("NR", 1, "RL0", "15"), ("NB", 7, "NL0", "007")):
                self.assertEqual(await radio.command({"cmd": "level", "name": name, "value": value}), "", name)
                self.assertEqual(int(fake.values[key]), int(code), name)
            for on, code in ((True, "2"), (False, "1")):
                self.assertEqual(await radio.command({"cmd": "func", "name": "MICEQ", "value": on}), "")
                self.assertEqual((fake.values["PR1"], radio.state["funcs"]["MICEQ"]), (code, on))
            self.assertEqual(radio.state["front"], {"PREAMP": 0, "ATT": 0})
            for name, key, places in (("PREAMP", "PA0", (10, 20, 0)), ("ATT", "RA0", (6, 12, 18, 0))):
                for value in places:
                    self.assertEqual(await radio.command({"cmd": "front", "name": name, "value": value}), "")
                    self.assertEqual((int(fake.values[key]), radio.state["front"][name]), ((places.index(value) + 1) % len(places), value))
            for value in ("auto", "manual", "auto", "off", "manual", "off"):
                self.assertEqual(await radio.command({"cmd": "notch", "value": value}), "")
                self.assertEqual((int(fake.values["BC0"]), int(fake.values["BP00"])), (value == "auto", value == "manual"), value)
                self.assertEqual((radio.state["funcs"]["ANF"], radio.state["funcs"]["MN"]), (value == "auto", value == "manual"))
            self.assertEqual(await radio.command({"cmd": "notch", "value": "x"}), "invalid")
            for before, width, mode, after in (("CW", 500, "USB", 3000), ("USB", 2400, "LSB", 2400), ("LSB", 1800, "LSB", 1800), ("PKTUSB", 500, "LSB", 3000)):
                await radio.command({"cmd": "mode", "value": before})
                self.assertEqual(await radio.command({"cmd": "width", "value": width}), "")
                self.assertEqual(await radio.command({"cmd": "mode", "value": mode}), "")
                self.assertEqual((radio.state["mode"], radio.state["width"]), (mode, after), before)
            for name, value, key, code in (("MICGAIN", 0.3, "MG", "030"), ("COMP", 0.5, "PL", "050"), ("RFPOWER", 0.5, "PC", "050"),
                                           ("RF", 0.5, "RG0", "127"), ("NOTCHF", 1500, "BP01", "150"), ("IF", 200, "IS0", "0+0200")):
                self.assertEqual(await radio.command({"cmd": "level", "name": name, "value": value}), "", name)
                self.assertEqual(fake.values[key], code, name)
            self.assertEqual(await radio.command({"cmd": "mode", "value": "USB"}), "")
            for width in rig.VOICE_STEPS:
                self.assertEqual(await radio.command({"cmd": "width", "value": width}), "")
                await radio._read_mode()
                self.assertEqual(radio.state["width"], width)
            for freq in (7080000, 21080000):  # the VFO not in use, also on another band
                self.assertEqual(await radio.command({"cmd": "freq", "value": freq, "vfo": "B"}), "")
                self.assertEqual((fake.values["FA"], int(fake.values["FB"]), fake.values["VS"]), ("014074000", freq, "0"))
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14075000, "vfo": "A"}), "")
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14075000, "vfo": "C"}), "invalid")
            self.assertEqual((fake.values["FA"], fake.values["FB"]), ("014075000", "021080000"))
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14074000}), "")
            await asyncio.sleep(3)
            self.assertEqual((radio.state["freq"], radio.state["other"]["freq"], radio.state["vfo"]), (14074000, 21080000, "A"))
            self.assertEqual(await radio.command({"cmd": "copy"}), "")
            self.assertEqual(await radio.command({"cmd": "vfo", "value": "B"}), "")
            self.assertEqual(await radio.command({"cmd": "freq", "value": 3700000, "vfo": "A"}), "")
            self.assertEqual((fake.values["FA"], fake.values["VS"]), ("003700000", "1"))
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14074000, "vfo": "A"}), "")
            self.assertEqual(fake.values["VS"], "1")
            self.assertEqual(await radio.command({"cmd": "freq", "value": 14230000}), "")
            self.assertEqual((fake.values["FA"], fake.values["FB"]), ("014074000", "014230000"))
            fake.values["TX"] = "2"  # somebody presses the microphone key at the radio
            await asyncio.sleep(2)
            self.assertTrue(radio.state["ptt"])
            self.assertIn("SWR", radio.state["meters"])
            self.assertEqual(await radio.command({"cmd": "freq", "value": 7074000}), "transmitting")
            fake.values["TX"] = "0"
            await asyncio.sleep(2)
            self.assertFalse(radio.state["ptt"])
            keyed = [c for c in fake.heard if c.startswith(("TX1", "TX2", "MX1", "AC00", "KY", "KM", "PB", "VX1", "QS")) and len(c) > 2]
            self.assertEqual(keyed, [], "something keyed the transmitter")
        finally:
            await radio.stop()
            fake.close()
            shutil.rmtree(folder, True)

    async def test_ftdx10_power(self):
        """Off and on again. While it is off nothing but EasyRIG's own command may wake it up."""
        folder, fake = tempfile.mkdtemp(), FakeRadio()
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1042, "maker": "Yaesu", "name": "FTDX10", "port": fake.port, "baud": 38400}
        radio = rig.Rig(config)

        async def wait(check, seconds=25):
            until = time.monotonic() + seconds
            while not check():
                self.assertLess(time.monotonic(), until, (radio.state, fake.heard[-20:]))
                await asyncio.sleep(0.05)
        real = power.wake
        with mock.patch.object(power, "inside", lambda port: True), mock.patch.object(power, "wake", lambda *a: real(*a, long=6, beat=0.2)), mock.patch.object(rig.Rig, "_pause", lambda self: 0.5), mock.patch.object(rig, "HOPE", 12):
            radio._reset("offline")
            radio.start()
            try:
                await wait(lambda: radio.state["status"] == "online")
                self.assertEqual(radio.state["power"], {"proven": False, "busy": ""})
                radio.state["ptt"] = True
                self.assertEqual(await radio.command({"cmd": "power", "value": False}), "transmitting")
                radio.state["ptt"] = False
                radio.locked = lambda: True
                self.assertEqual(await radio.command({"cmd": "power", "value": False}), "tx_lent")
                # While a modem transmits only the power can be set, and not if it has to stay quiet.
                radio.state["ptt"] = True
                self.assertEqual(await radio.command({"cmd": "level", "name": "RFPOWER", "value": 0.4}), "")
                self.assertAlmostEqual(radio.state["levels"]["RFPOWER"], 0.4)
                radio.state["ptt"] = True  # it may have been read from the radio meanwhile
                self.assertEqual(await radio.command({"cmd": "level", "name": "RF", "value": 0.4}), "transmitting")
                self.assertEqual(await radio.command({"cmd": "freq", "value": 7074000}), "transmitting")
                radio.max_power = lambda: 0.3
                await radio.command({"cmd": "level", "name": "RFPOWER", "value": 0.9})
                self.assertLessEqual(radio.state["levels"]["RFPOWER"], 0.3)
                radio._loud = 0.4
                self.assertEqual(await radio.command({"cmd": "level", "name": "RFPOWER", "value": 0.4}), "tx_lent")
                radio._loud = None
                radio.state["ptt"] = False
                radio.locked = lambda: False
                self.assertEqual(await radio.command({"cmd": "level", "name": "RFPOWER", "value": 0.2}), "")
                self.assertEqual(await radio.command({"cmd": "power", "value": False}), "")
                self.assertEqual((fake.asleep, radio.state["power"]["busy"]), (True, "off"))
                self.assertEqual(await radio.command({"cmd": "power", "value": True}), "busy_power")
                await wait(lambda: radio.state["error"] == "off")
                fake.heard.clear()
                await asyncio.sleep(14)
                self.assertTrue(fake.heard)
                self.assertFalse([line for line in fake.heard if line.startswith(("PS1", "TX1"))], fake.heard)  # it is only asked
                self.assertEqual((fake.asleep, radio.state["status"], radio.state["error"]), (True, "offline", "off"))
                self.assertEqual(await radio.command({"cmd": "freq", "value": 7074000}), "offline")

                self.assertEqual(await radio.command({"cmd": "power", "value": True}), "")
                await wait(lambda: radio.state["status"] == "online")
                self.assertEqual((fake.asleep, radio.state["power"]), (False, {"proven": True, "busy": ""}))
                self.assertFalse([line for line in fake.heard if line.startswith("TX1")])
                self.assertTrue(rig.Rig(config)._met())  # also after a restart of EasyRIG

                # The answer to our own simple question does not get through, as with an FTDX101D: Hamlib connects all the same.
                fake.needs = 3
                await radio.command({"cmd": "power", "value": False})
                await wait(lambda: radio.state["error"] == "off")
                with mock.patch.object(power, "_listen", lambda line, seconds, wanted: time.sleep(seconds)):
                    await radio.command({"cmd": "power", "value": True})
                    await wait(lambda: radio.state["status"] == "online", 40)

                fake.needs = 999  # no mains
                await radio.command({"cmd": "power", "value": False})
                await wait(lambda: radio.state["error"] == "off")
                await radio.command({"cmd": "power", "value": True})
                await wait(lambda: radio.state["error"] == "wake", 45)
                fake.asleep = False  # somebody presses the button at the radio
                await wait(lambda: radio.state["status"] == "online", 60)
                fake.asleep = True
                await wait(lambda: radio.state["error"] == "off", 60)
                await radio.command({"cmd": "power", "value": True})
                await radio.stop()  # in the middle of it
                self.assertEqual((radio._work, radio._turning, radio._task), (None, "", None))
            finally:
                await radio.stop()
                fake.close()
                shutil.rmtree(folder, True)

    def test_power_possible(self):
        with mock.patch.object(power.glob, "glob", lambda pattern: ["/dev/serial/by-id/usb-Silicon_Labs_CP2105_Dual_USB_to_UART_Bridge_Controller_01-if00-port0"]), \
                mock.patch.object(power.os.path, "realpath", lambda path: "/dev/ttyUSB1" if "CP2105" in path else path):
            for model, port, wanted in ((1040, "/dev/ttyUSB1", True), (1040, "/dev/ttyUSB0", False), (1040, "", False), (1040, "10.0.0.5:4532", False), (3073, "/dev/ttyUSB0", True), (2014, "/dev/ttyUSB1", False)):
                self.assertEqual(power.possible({"model": model, "port": port}), wanted, (model, port))
            self.assertFalse(power.possible({"model": 1040, "port": "/dev/serial/by-id/usb-Silicon_Labs_CP2105_Dual_USB_to_UART_Bridge_Controller_01-if01-port0"}))  # this one keys the transmitter

    def test_wake_icom(self):
        """An Icom needs a row of FE before the command, and answers with its frequency when it is on."""
        master, slave = pty.openpty()
        tty.setraw(slave)
        heard = [b""]

        def radio():
            while True:
                try:
                    heard[0] += os.read(master, 4096)
                    if heard[0].endswith(b"\xfe\xfe\x94\xe0\x03\xfd"):
                        os.write(master, b"\xfe\xfe\xe0\x94\x03\x00\x00\x20\x14\x00\xfd")
                except OSError:
                    return
        threading.Thread(target=radio, daemon=True).start()
        try:
            self.assertTrue(power.wake({"model": 3073, "port": os.ttyname(slave), "civ": ""}, 19200, long=5, beat=0.1))
            self.assertTrue(heard[0].startswith(b"\xfe" * 25 + b"\xfe\xfe\x94\xe0\x18\x01\xfd"))
        finally:
            os.close(slave)
            os.close(master)

    async def test_highest_power(self):
        """Each kind of operation has its own, and the power never stands above it."""
        config, set_to = Config(Path(tempfile.mkdtemp())), []
        config["tx"].update(enabled=True, powers={**dict.fromkeys(tx.KINDS, 100), "digi": 30, "cw": 60})
        radio = mock.Mock(state={"status": "online", "mode": "USB", "ptt": False, "levels": {"RFPOWER": 0.9}}, caps={"levels": {"RFPOWER": {"min": 0.05, "max": 1.0}}})

        async def command(msg):
            radio.state["levels"]["RFPOWER"] = min(msg["value"], radio.max_power())
            set_to.append(round(radio.state["levels"]["RFPOWER"], 2))
            return ""
        radio.command = command
        sender = tx.Transmitter(config, False, radio, None, None, asyncio.Event())

        async def go(page, mode):
            radio.state["mode"] = mode
            sender.turn_to(page)
            await sender.fit()
            return radio.state["levels"]["RFPOWER"]
        self.assertEqual((await go("phone", "USB"), set_to), (0.9, []))
        self.assertEqual(await go("ft", "PKTUSB"), 0.3)
        self.assertEqual(await go("cw", "CW"), 0.6)  # up again, as far as it may
        self.assertEqual(await go("phone", "USB"), 0.9)
        self.assertEqual(set_to, [0.3, 0.6, 0.9])
        await go("ft", "PKTUSB")
        radio.state["levels"]["RFPOWER"] = 0.1  # chosen there: then it stays
        self.assertEqual(await go("phone", "USB"), 0.1)
        radio.state["levels"]["RFPOWER"] = 0.9
        sender.state["on"] = True  # not while it transmits
        self.assertEqual((await go("ft", "PKTUSB"), sender.kind), (0.9, "ssb"))
        sender.state["on"] = False
        config["tx"]["enabled"] = False  # whoever only listens with EasyRIG keeps his power
        self.assertEqual(await go("ft", "PKTUSB"), 0.9)

    async def test_ftdx10_transmits(self):
        """Everything that ends a transmission, with the real rigctld and a radio in software."""
        folder, fake = tempfile.mkdtemp(), FakeRadio()
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1042, "maker": "Yaesu", "name": "FTDX10", "port": fake.port, "baud": 38400}
        config["tx"] = {**config["tx"], "enabled": True, "powers": dict.fromkeys(tx.KINDS, 40)}
        config["station"]["iaru"] = 1
        radio = rig.Rig(config)
        beam = mock.Mock(state={"enabled": False, "status": "unset", "moving": False, "khz": 14200, "range": (13900, 54000)})
        sender = tx.Transmitter(config, False, radio, beam, mock.Mock(device="none"), asyncio.Event())

        async def wait(check, seconds=10):
            until = time.monotonic() + seconds
            while not check():
                self.assertLess(time.monotonic(), until, (sender.state, radio.state["status"], fake.heard[-20:]))
                sender.audio("me", b"\0\0" * 640)
                await asyncio.sleep(0.02)

        # Without a sound card in this computer: everything but the player.
        with mock.patch.object(tx.Output, "start", mock.AsyncMock()):
            radio.start()
            try:
                await wait(lambda: radio.state["status"] == "online", 30)
                fake.heard.clear()
                self.assertEqual(await sender.press("me", "admin"), "")
                keyed = fake.heard.index("TX1")
                self.assertLess(fake.heard.index("EX0101131"), keyed)
                self.assertEqual((fake.values["TX"], fake.values["EX010113"], fake.values["EX010114"], fake.values["PC"]), ("1", "1", "1", "040"))
                self.assertTrue((Path(folder) / "transmitting").exists())
                await wait(lambda: radio.readings > 3)
                self.assertTrue(sender.state["on"])
                await sender.release("somebody else")
                self.assertTrue(sender.state["on"])
                await sender.release("me")
                # Back as it was, so that the microphone at the radio works.
                self.assertEqual((fake.values["TX"], fake.values["EX010113"], fake.values["EX010114"]), ("0", "0", "0"))
                self.assertFalse((Path(folder) / "transmitting").exists())

                self.assertEqual(await sender.press("me", "admin"), "")
                fake.values["RM6"], begun = "200200", time.monotonic()  # the antenna falls off
                await wait(lambda: sender.state["stop"])
                self.assertLess(time.monotonic() - begun, 1.5)
                self.assertEqual((sender.state["stop"]["why"], fake.values["TX"]), ("swr", "0"))
                self.assertGreaterEqual(sender.state["stop"]["swr"], 3)
                self.assertEqual(await sender.press("me", "admin"), "tx_locked")
                fake.values["RM6"] = "000000"
                await sender.acknowledge()

                beam.state.update(enabled=True, status="online", moving=True)
                self.assertEqual(await sender.press("me", "admin"), "tx_antenna")
                beam.state["moving"] = False
                self.assertEqual(await sender.press("me", "admin"), "")
                fake.values["TX"] = "0"  # its own time-out timer
                await wait(lambda: sender.state["stop"])
                self.assertEqual(sender.state["stop"]["why"], "radio")
                await sender.acknowledge()

                await wait(lambda: not radio.state["ptt"])
                with mock.patch.object(tx, "BLIND", 0.5):
                    self.assertEqual(await sender.press("me", "admin"), "")
                    swr, get = fake.values["RM6"], radio._get

                    async def blind(command, key=""):
                        return None if command == "get_level SWR" else await get(command, key)

                    with mock.patch.object(radio, "_get", blind):  # no SWR, no transmission
                        await wait(lambda: sender.state["stop"])
                    self.assertEqual((sender.state["stop"]["why"], fake.values["TX"]), ("blind", "0"))
                    await sender.acknowledge()
                    self.assertEqual(fake.values["RM6"], swr)

                await wait(lambda: not radio.state["ptt"])
                self.assertEqual(await sender.press("me", "admin"), "")
                fake.heard.clear()
                radio._proc.kill()  # the program in between crashes, the radio is still transmitting
                begun = time.monotonic()
                await wait(lambda: fake.values["TX"] == "0", 20)
                self.assertLess(time.monotonic() - begun, 4)
                self.assertEqual(sender.state["stop"]["why"], "radio")
                await wait(lambda: radio.state["status"] == "online" and not (Path(folder) / "transmitting").exists(), 20)
                self.assertEqual((fake.values["EX010113"], fake.values["EX010114"]), ("0", "0"))
            finally:
                await sender.stop()
                await radio.stop()
                fake.close()
                shutil.rmtree(folder, True)

    async def test_ftdx101_antennas(self):
        """The real rigctld and a radio in software: each receiver has its own connector, and one may only be for some bands."""
        folder, fake = tempfile.mkdtemp(), FakeRadio(**{**FTDX101, "AN0": "10", "AN1": "30"})
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1040, "maker": "Yaesu", "name": "FTDX101D", "port": fake.port, "baud": 38400}
        config["tx"] = {**config["tx"], "enabled": True}
        config["station"]["iaru"] = 1
        config["connectors"]["1040"] = {"1": {"name": "Yagi", "bands": ["20 m"]}, "2": {"name": "", "bands": ["40 m"]}, "3": {"name": "", "bands": []}}
        radio = rig.Rig(config)
        sender = tx.Transmitter(config, False, radio, mock.Mock(state={"enabled": False}), mock.Mock(device="none"), asyncio.Event())

        async def wait(check):
            until = time.monotonic() + 30
            while not check():
                self.assertLess(time.monotonic(), until, (radio.state, fake.heard[-20:]))
                await asyncio.sleep(0.02)

        with mock.patch.object(tx.Output, "start", mock.AsyncMock()):
            radio.start()
            try:
                await wait(lambda: radio.state["status"] == "online" and radio.state["ant"])
                self.assertEqual([(a["label"], a["name"]) for a in radio.state["ants"]], [("ANT1", "Yagi"), ("ANT2", ""), ("ANT3/RX", "")])
                self.assertEqual((radio.state["ant"], radio.state["ant_tx"], radio.state["ant_rx"], sender.refusal()), (1, 1, None, ""))
                self.assertEqual(await radio.command({"cmd": "ant", "value": 2}), "")
                self.assertEqual((fake.values["AN0"], fake.values["AN1"], radio.state["ant"]), ("20", "30", 2))
                self.assertEqual(await sender.press("me", "admin"), "tx_ant")
                self.assertNotIn("TX1", fake.heard)
                fake.values["AN0"] = "10"  # at the radio, a moment before the button is pressed
                self.assertEqual(await sender.press("me", "admin"), "")
                self.assertEqual(await radio.command({"cmd": "ant", "value": 2}), "transmitting")
                await sender.release("me")
                fake.values["AN0"] = "30"
                self.assertEqual(await sender.press("me", "admin"), "tx_ant")
                await wait(lambda: radio.state["ant"] == 3)
                for bad in (0, 4, "x", None):
                    self.assertEqual(await radio.command({"cmd": "ant", "value": bad}), "invalid")
                self.assertEqual(await radio.command({"cmd": "antrx", "value": True}), "invalid")
                self.assertEqual(await radio.command({"cmd": "vfo", "value": "B"}), "")
                self.assertEqual(await radio.command({"cmd": "ant", "value": 1}), "")
                self.assertEqual((fake.values["AN0"], fake.values["AN1"], radio.state["ant"]), ("30", "10", 1))
            finally:
                await sender.stop()
                await radio.stop()
                fake.close()
                shutil.rmtree(folder, True)

    async def test_antennas_of_others(self):
        """Through Hamlib. The switch of an Icom for its receiving antenna stays as it is when the antenna is changed."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        config = Config(folder)
        config["rig"]["model"] = 3078
        radio, now = rig.Rig(config), {"AntCurr": "ANT1", "Option": "1"}

        async def ask(command, timeout=0):
            name, *rest = command.split()
            if name == "set_ant":
                now.update(AntCurr="ANT" + rest[0], Option=rest[1])
            elif name != "get_ant":
                raise rig.RigError(-11)
            return dict(now)
        radio._link = mock.Mock(ask=ask)
        radio.caps = rig.web_caps(hamlib.sim_radio(3078)["caps"], 3078)
        radio.state["status"] = "online"
        self.assertEqual((radio.caps["ants"], radio.caps["ant_rx"]), ([[1, "ANT1"], [2, "ANT2"]], True))
        self.assertEqual(await radio.command({"cmd": "ant", "value": 2}), "invalid")  # not known yet which one is in use
        await radio._read_antenna()
        self.assertEqual(await radio.command({"cmd": "ant", "value": 2}), "")
        self.assertEqual((now, radio.state["ant"], radio.state["ant_rx"]), ({"AntCurr": "ANT2", "Option": "1"}, 2, True))
        self.assertEqual(await radio.command({"cmd": "antrx", "value": False}), "")
        self.assertEqual((now, radio.state["ant_rx"]), ({"AntCurr": "ANT2", "Option": "0"}, False))
        for model in (1042, 3073, 3070):  # one connector, or the band decides
            self.assertEqual(rig.antennas(hamlib.sim_radio(model)["caps"], model), [])
        self.assertEqual([n for _, n in rig.antennas(hamlib.sim_radio(1032)["caps"], 1032)][-1], "ANT RX")
        # A connector for only some bands, and the radio does not tell which one it uses: better not.
        config["connectors"]["3078"] = rig.check_connectors({"1": {"name": " Dipol ", "bands": ["40 m"]}}, [1, 2], ["40 m", "20 m"])
        self.assertEqual(config["connectors"]["3078"], {"1": {"name": "Dipol", "bands": ["40 m"]}, "2": {"name": "", "bands": None}})
        radio.name_antennas()
        for number, band, allowed in ((1, "40 m", True), (1, "20 m", False), (2, "20 m", True), (None, "40 m", False)):
            radio.state["ant_tx"] = number
            self.assertEqual(radio.connector_allowed(band), allowed)
        for bad in ({"1": {"name": "x" * 13}}, {"1": {"bands": ["19 m"]}}, {"1": {"bands": "20 m"}}):
            with self.assertRaises(ValueError):
                rig.check_connectors(bad, [1, 2], [])

    async def test_ftdx101_split(self):
        """Main and Sub are A and B, both receive in split, and what counts for transmitting is B."""
        folder, fake = tempfile.mkdtemp(), FakeRadio(**FTDX101)
        config = Config(folder)
        config["rig"] = {**config["rig"], "model": 1040, "maker": "Yaesu", "name": "FTDX101D", "port": fake.port, "baud": 38400}
        config["tx"] = {**config["tx"], "enabled": True}
        config["station"]["iaru"] = 1
        radio = rig.Rig(config)
        sender = tx.Transmitter(config, False, radio, mock.Mock(state={"enabled": False}), mock.Mock(device="none"), asyncio.Event())

        async def wait(check):
            until = time.monotonic() + 30
            while not check():
                self.assertLess(time.monotonic(), until, (radio.state, sender.state, fake.heard[-20:]))
                sender.audio("me", b"\0\0" * 640)
                await asyncio.sleep(0.02)

        with mock.patch.object(tx.Output, "start", mock.AsyncMock()):
            radio.start()
            try:
                await wait(lambda: radio.state["status"] == "online" and radio.state["other"])
                self.assertEqual((radio.state["vfo"], radio.state["freq"], radio.state["other"]["freq"], radio.state["split"], radio.ears()), ("A", 14205000, 7074000, False, 0))
                for flag in ("vfos", "split", "dual", "copy"):
                    self.assertTrue(radio.caps[flag], flag)
                self.assertEqual(await radio.command({"cmd": "vfo", "value": "B"}), "")
                self.assertEqual((fake.values["VS"], radio.state["vfo"], radio.ears()), ("1", "B", 1))

                # From B, with a leftover on 40 m and the second receiver muted.
                self.assertEqual(fake.values["FR"], "10")  # only SUB is on
                self.assertEqual(await radio.command({"cmd": "rx", "value": "AB"}), "")
                self.assertEqual((fake.values["FR"], fake.values["VS"], radio.ears(), radio.main_ear()), ("00", "1", "stereo", 1))
                self.assertEqual(await radio.command({"cmd": "vfo", "value": "A"}), "")
                self.assertEqual((fake.values["FR"], radio.ears(), radio.main_ear()), ("00", "stereo", 0))  # both stay on
                self.assertEqual(await radio.command({"cmd": "rx", "value": "x"}), "invalid")
                fake.values["FR"] = "10"  # at the radio
                await wait(lambda: radio.state["rx"] == "B")
                self.assertEqual(await radio.command({"cmd": "rx", "value": "A"}), "")
                self.assertEqual((fake.values["FR"], fake.values["VS"], radio.ears()), ("01", "0", 0))
                begun = time.monotonic()
                self.assertEqual(await radio.command({"cmd": "split", "value": True}), "")
                self.assertLess(time.monotonic() - begun, 1.5)
                self.assertEqual((fake.values["ST"], fake.values["VS"], fake.values["FR"], fake.values["FB"]), ("1", "0", "00", "014205000"))
                self.assertEqual((radio.state["split"], radio.state["tx"], radio.ears()), (True, "B", "stereo"))
                self.assertEqual(await radio.command({"cmd": "freq", "vfo": "B", "value": 14210000}), "")
                self.assertEqual((fake.values["FA"], fake.values["FB"], radio.tx_freq()), ("014205000", "014210000", 14210000))
                self.assertEqual(await radio.command({"cmd": "vfo", "value": "B"}), "invalid")

                # RPORT GAIN for SSB. The source is the microphone, that changes only while EasyRIG transmits.
                self.assertIsNone(radio.state["rear_ssb"])
                self.assertEqual(await radio.command({"cmd": "rear", "for": "ssb", "value": 10}), "invalid")
                before = {k: fake.values.get(k) for k in ("EX010111", "EX010112", "EX010113")}
                fake.values.update(EX010111="0", EX010112="0", EX010113="050")
                await radio._read_rear()
                self.assertEqual(radio.state["rear_ssb"], 50)
                self.assertEqual(await radio.command({"cmd": "rear", "for": "ssb", "value": 22}), "")
                self.assertEqual((fake.values["EX010113"], radio.state["rear_ssb"], fake.values["EX010111"], radio.state["rear"]), ("022", 22, "0", None))
                fake.values.update(before)
                await radio._read_rear()
                # How the radio takes the sound for DATA. Something else at these places is left alone.
                self.assertIsNone(radio.state["rear"])
                self.assertEqual(await radio.command({"cmd": "rear", "value": 10}), "invalid")
                fake.values.update(EX010413="0", EX010414="1", EX010415="050")
                await radio._read_rear()
                self.assertEqual(radio.state["rear"], {"gain": 50, "usb": False})
                fake.values["EX010413"] = "1"
                self.assertEqual(await radio.command({"cmd": "rear", "value": 10}), "")
                self.assertEqual(fake.values["EX010415"], "010")
                await radio._read_rear()
                self.assertEqual(radio.state["rear"], {"gain": 10, "usb": True})
                # A PACTOR modem at the jack RTTY/DATA, and back to USB in every case.
                note = Path(folder) / "modem-sound"
                await radio.usb_sound()  # no modem in the settings: nothing is touched
                self.assertEqual(await radio.modem_sound(True), "")
                self.assertEqual((fake.values["EX010414"], radio.state["rear"]["usb"], note.exists()), ("0", False, True))
                await radio.usb_sound()  # not while the modem needs it
                self.assertEqual(fake.values["EX010414"], "0")
                self.assertEqual(await radio.modem_sound(False), "")
                self.assertEqual((fake.values["EX010414"], radio.state["rear"]["usb"], note.exists()), ("1", True, False))
                # A modem that keys the radio and cannot be reached any more: lowest power, no sound, and back afterwards.
                power = fake.values["PC"]
                self.assertEqual(await radio.modem_sound(True), "")
                fake.values["TX"] = "1"
                await wait(lambda: radio.state["ptt"])
                await radio.hush(True)
                await radio.hush(True)
                self.assertEqual((fake.values["PC"], fake.values["EX010414"]), ("005", "1"))
                fake.values["TX"] = "0"
                await wait(lambda: not radio.state["ptt"])
                await radio.hush(False)
                self.assertEqual(fake.values["PC"], power)
                await radio.hush(True)
                self.assertEqual(await radio.command({"cmd": "level", "name": "RFPOWER", "value": 0.2}), "")
                await radio.hush(False)  # somebody has chosen another power meanwhile
                self.assertEqual(fake.values["PC"], "020")
                self.assertEqual(await radio.command({"cmd": "level", "name": "RFPOWER", "value": int(power) / 100}), "")
                note.write_text("")  # the power failed during a connection
                fake.values["EX010414"] = "0"
                await wait(lambda: fake.values["EX010414"] == "1" and not note.exists())
                fake.values["EX010414"] = "0"  # by hand at the radio
                await radio._read_rear()
                self.assertEqual((await radio.modem_sound(False), fake.values["EX010414"]), ("", "0"))  # not ours
                config["modems"]["pactor"].update(enabled=True)
                await radio.usb_sound()
                self.assertEqual((fake.values["EX010414"], fake.values["EX010413"], fake.values["EX010415"]), ("1", "1", "010"))
                config["modems"]["pactor"].update(enabled=False)
                fake.values["EX010415"] = "1"
                await radio._read_rear()
                self.assertIsNone(radio.state["rear"])
                self.assertEqual((await radio.modem_sound(True), fake.values["EX010414"], note.exists()), ("", "1", False))
                await radio.modem_sound(False)

                self.assertEqual(await sender.press("me", "admin"), "")
                self.assertEqual((fake.values["TX"], fake.values["EX010111"], fake.values["EX010112"], fake.values["EX010113"]), ("1", "1", "1", "0"))
                readings = radio.readings
                await wait(lambda: radio.readings > readings + 25)
                self.assertTrue(sender.state["on"])
                await sender.release("me")
                self.assertEqual((fake.values["TX"], fake.values["EX010111"]), ("0", "0"))
                # Somebody turns the knob of B at the radio, out of the band.
                fake.values["FB"] = "014352000"  # a moment before
                self.assertEqual(await sender.press("me", "admin"), "tx_band")
                self.assertEqual(fake.values["TX"], "0")

                self.assertEqual(await radio.command({"cmd": "split", "value": False}), "")
                self.assertEqual((fake.values["ST"], fake.values["FR"], radio.ears()), ("0", "01", 0))
                fake.values["FA"] = "014349500"
                await asyncio.sleep(0.07)
                self.assertEqual(await sender.press("me", "admin"), "tx_band")
                fake.values["FA"] = "014205000"
                await asyncio.sleep(0.07)
                self.assertEqual(await sender.press("me", "admin"), "")
                await sender.release("me")
                fake.values["ST"] = "1"  # with the button at the radio
                await wait(lambda: radio.state["split"])
                self.assertEqual(await radio.command({"cmd": "band", "value": "40 m"}), "")
                self.assertEqual((fake.values["ST"], radio.state["split"]), ("0", False))
                # From 40 m to FT8 on 20 m at any moment of asking the radio: 40 m must keep its own frequency.
                for moment in range(8):
                    self.assertEqual(await radio.command({"cmd": "freq", "value": 7130000}), "")
                    await asyncio.sleep(0.25 + moment * 0.031)
                    self.assertEqual(await radio.command({"cmd": "freq", "value": 14074000}), "")
                    await asyncio.sleep(0.3)
                    self.assertEqual(config["band_memory"]["40 m"]["freq"], 7130000, moment)
                config["band_memory"]["40 m"] = {"freq": 14074000, "mode": "PKTUSB"}  # as up to 0.60.2
                self.assertEqual(await radio.command({"cmd": "band", "value": "40 m"}), "")
                self.assertEqual((bands.band_of(int(fake.values["FA"])), radio.state["band"]), ("40 m", "40 m"))
            finally:
                await sender.stop()
                await radio.stop()
                fake.close()
                shutil.rmtree(folder, True)

    async def test_ftdx10_known(self):
        models = await hamlib.list_models()
        self.assertGreater(len(models), 200)
        caps = rig.web_caps(await hamlib.model_caps(1042))
        self.assertIn("20 m", caps["bands"])
        self.assertIn("SWR", caps["meters"])


class AcmeTest(unittest.IsolatedAsyncioTestCase):
    """Certificates from Let's Encrypt, here from a small authority that looks at everything just as closely."""

    WEB = True
    asyncSetUp, post, login = ServerTest.asyncSetUp, ServerTest.post, ServerTest.login

    async def asyncTearDown(self):
        for thing in getattr(self, "fakes", []):
            thing.close()
        await ServerTest.asyncTearDown(self)

    def authority(self, tls=True, web=True):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        self.read = chain(folder)
        fake = FakeAcme(folder, self.port if tls else device.free_port(), self.web if web else device.free_port())
        self.fakes = [*getattr(self, "fakes", []), fake]
        return fake

    async def ask(self, method, data=None, path="/api/certificate"):
        async with self.http.request(method, self.base + path, json=data, headers=self.own) as r:
            return r.status, await r.json()

    async def done(self):
        for _ in range(300):
            info = (await self.ask("GET"))[1]
            if not info["acme"]["busy"]:
                return info
            await asyncio.sleep(0.1)
        self.fail("took too long")

    def issuer(self, name):
        """Whose certificate does a browser see that asks for this name, or for an address (None)?"""
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        with socket.create_connection(("127.0.0.1", self.port), 5) as plain, context.wrap_socket(plain, server_hostname=name) as s:
            text = subprocess.run(["openssl", "x509", "-inform", "DER", "-noout", "-issuer"], input=s.getpeercert(True), capture_output=True).stdout.decode()
        return "theirs" if "middle" in text else "ours"

    async def test_names_and_address(self):
        await self.login()
        fake, look = self.authority(), lambda name: asyncio.get_running_loop().run_in_executor(None, self.issuer, name)
        wanted = {"on": True, "names": "Station.example.org, www.example.org", "ip": True, "agreed": True}
        for bad, word in (({**wanted, "agreed": False}, "acme_agree"), ({**wanted, "names": "easyrig.local"}, "acme_local"), ({**wanted, "names": "192.168.1.5"}, "acme_local"),
                          ({**wanted, "names": "", "ip": False}, "acme_name"), ({**wanted, "names": ",".join("a%d.example.org" % i for i in range(6))}, "acme_name")):
            self.assertEqual(await self.ask("PUT", bad), (400, {"error": word}))
        with mock.patch.dict(os.environ, {"EASYRIG_ACME": fake.url + "/dir"}), mock.patch.object(acme, "public_address", lambda names: "93.184.216.34"):
            self.assertTrue((await self.ask("PUT", wanted))[1]["acme"]["busy"])
            info = await self.done()
            self.assertEqual((info["acme"]["trouble"], info["own"]["names"], info["ip"]["names"]), ({}, ["station.example.org", "www.example.org"], ["93.184.216.34"]))
            self.assertEqual({s[0] for s in fake.seen}, {"tls-alpn-01"})  # port 443 is enough
            self.assertEqual([o["profile"] for o in fake.orders.values()], [None, "shortlived"])  # an address only gets a short one
            self.assertEqual([await look(n) for n in ("station.example.org", "easyrig.local", None)], ["theirs", "ours", "ours"])
            with mock.patch.object(self.server.origins, "where", lambda *_: "net"):
                self.assertEqual([await look(n) for n in ("station.example.org", "easyrig.local", None)], ["theirs", "ours", "theirs"])
            self.assertEqual(self.server.certs.proofs, {})
            await self.server.acme.look()
            self.assertEqual(len(fake.orders), 2)  # nothing is due
            with mock.patch.object(acme, "public_address", lambda names: "93.184.216.35"):
                await self.server.acme.look()
            self.assertEqual((len(fake.orders), (await self.done())["ip"]["names"]), (3, ["93.184.216.35"]))  # the provider has given another address
            for days, good in ((40, True), (44, False)):  # new ones with a third of the time left
                with mock.patch.object(Certificates, "_now", staticmethod(lambda days=days: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(days=days))):
                    self.assertEqual(self.server.certs.fresh("own", ["station.example.org", "www.example.org"]), good)
            await self.ask("DELETE")
            self.assertEqual((self.server.config["acme"]["on"], await look("station.example.org")), (False, "ours"))

    async def test_port_80_and_trouble(self):
        await self.login()
        fake = self.authority(tls=False)
        with mock.patch.dict(os.environ, {"EASYRIG_ACME": fake.url + "/dir"}), mock.patch.object(acme, "PATIENCE", 5):
            await self.ask("PUT", {"on": True, "names": "station.example.org", "agreed": True})
            info = await self.done()
            self.assertEqual((info["acme"]["trouble"], info["own"]["names"]), ({}, ["station.example.org"]))
            self.assertEqual([(k, ok) for k, _, ok in fake.seen], [("tls-alpn-01", False), ("http-01", True)])
            async with self.http.get("http://127.0.0.1:%d/.well-known/acme-challenge/token1-0" % self.web) as r:
                self.assertEqual(r.status, 404)  # only as long as it is needed
            async with self.http.get("http://127.0.0.1:%d/x" % self.web, allow_redirects=False) as r:
                self.assertEqual((r.status, r.headers["Location"]), (307, "https://127.0.0.1:%d/" % self.port))
        fake = self.authority(tls=False, web=False)
        with mock.patch.dict(os.environ, {"EASYRIG_ACME": fake.url + "/dir"}), mock.patch.object(acme, "PATIENCE", 5):
            await self.ask("PUT", {"on": True, "names": "other.example.org", "agreed": True})
            info = await self.done()
            self.assertEqual((info["acme"]["trouble"]["own"], info["own"]["names"]), ({"error": "acme_reach", "detail": "refused"}, ["station.example.org"]))  # the old one stays
            count = len(fake.orders)
            await self.server.acme.look()  # not again at once
            self.assertEqual(len(fake.orders), count)
            fake.refuse = "rateLimited"
            await self.server.acme.look(True)
            self.assertEqual(self.server.acme.info()["trouble"]["own"], {"error": "acme_limit", "detail": "not now"})
        with mock.patch.dict(os.environ, {"EASYRIG_ACME": "http://127.0.0.1:%d/dir" % device.free_port()}):
            await self.server.acme.look(True)
            self.assertEqual(self.server.acme.info()["trouble"]["own"]["error"], "acme_net")
        # An uploaded one ends it.
        pack = lambda *parts: base64.b64encode(self.read(*parts)).decode()
        self.assertEqual((await self.ask("POST", {"files": [pack("leaf.crt"), pack("leaf.key")]}))[1]["acme"]["on"], False)

    def test_public_address(self):
        found = lambda *places: lambda *_: [(socket.AF_INET, 1, 6, "", (p, 443)) for p in places]
        says = lambda text: lambda *_, **__: contextlib.closing(io.BytesIO(text))
        with mock.patch.object(acme.socket, "getaddrinfo", found("192.168.1.5", "93.184.216.34")):
            self.assertEqual(acme.public_address(["a.example.org"]), "93.184.216.34")
        with mock.patch.object(acme.socket, "getaddrinfo", found("192.168.1.5")), mock.patch.object(acme.urllib.request, "urlopen", says(b"93.184.216.35\n")):
            self.assertEqual(acme.public_address(["a.example.org"]), "93.184.216.35")  # the router answers with the address at home
        with mock.patch.object(acme.urllib.request, "urlopen", says(b"<html>")), self.assertRaises(acme.AcmeError):
            acme.public_address([])


if __name__ == "__main__":
    unittest.main()
