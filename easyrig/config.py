"""Settings, kept in one JSON file that only the EasyRIG user can read."""

import copy
import json
import secrets
from pathlib import Path

from . import backup, files
from .bands import BANDS

DEFAULTS = {
    "station": {"call": "", "name": "", "qth": "", "country": "", "locator": "", "altitude": "",
                "iaru": "", "itu": "", "cq": "", "timezone": "", "units": "km"},
    "rig": {"model": 0, "maker": "", "name": "", "port": "", "baud": 0, "civ": ""},
    "rotor": {"enabled": False, "model": 0, "maker": "", "name": "", "port": "", "baud": 0, "stop": 0, "overlap": 0, "offset": 0, "beam": 60, "park": None, "speed": None},
    "antenna": {"enabled": False, "ctl": "ub", "vert": False, "baud": 0, "port": "", "range": "20", "step": 50, "follow": True, "variant": 0, "offset": 0, "offset_on": False, "retracted": 0},
    "audio": {"device": ""},
    "sdr": {"enabled": False, "device": "", "name": "", "tap": "antenna", "offset": 0, "if_freq": 9000, "flip": False, "gain": -1, "antenna": "",
            "direct": True, "span": 50000, "fixed": False, "scope": True, "source": ""},  # source: see sdr.py, scope: is there a picture at all?
    "sculan": {"host": "", "port": 50000, "user": "defaultuser", "password": ""},  # the network unit of Yaesu, for the spectrum
    "services": {"qrz": {"user": "", "password": ""}, "hamqth": {"user": "", "password": ""},
                 "wavelog": {"url": "", "key": "", "station": "", "stations": [], "auto": True, "stopped": ""},
                 "clublog": {"call": "", "token": "", "email": "", "password": "", "key": "", "auto": True, "stopped": ""},
                 "qrzlog": {"call": "", "key": "", "auto": True, "stopped": ""},  # the logbook of QRZ.com; "qrz" are the addresses there
                 "lotw": {"user": "", "password": "", "auto": False, "state": "", "since": "", "since_call": "", "synced": 0, "stopped": ""}},  # auto: off, Wavelog may do that already
    "tx": {"enabled": False, "swr": 3.0, "seconds": 180, "powers": {"ssb": 100, "am": 100, "fm": 100, "cw": 100, "digi": 50, "sstv": 50, "freedv": 50, "winlink": 100}, "bands": [b[0] for b in BANDS], "limits": True},
    "keyer": {"port": "", "line": "dtr"},  # for telegraphy
    "cwread": {"auto": False, "lower": {}},  # for a model of radio: is a higher tone a lower frequency?
    "cw": {"texts": [], "speed": 20, "hang": 300},  # each user has his own
    "eq": {"on": False, "name": "", "cut": 0, "bands": [[120, 0], [300, 0], [800, 0], [1800, 0], [2800, 0]], "own": []},  # each user has his own
    "filters": {"dx": {"now": None, "name": "", "own": []}, "ota": {"now": None, "name": "", "own": []}},  # each user has his own
    "channel": "",  # "testing": untested versions are offered, too, see update.py
    "page": {"common": {}, "devices": {}},  # how each user has arranged the pages, see prefs.py
    "webcam": {"users": False, "cams": {}},  # users: may others than administrators look?  cams: see camera.py
    "backup": {"stick": True},  # put the daily copy on a USB stick too, if there is one
    "samevpn": {"found": None, "read": {}, "quiet": []},  # two users at one address of the VPN, see App._same_way; read: when he was told; quiet: addresses of which the administrator does not want to hear any more
    "rescued": [],  # files that were damaged and came back from a copy, until an administrator has read it
    "leave": {"ask": False},  # ask an administrator who closes the page whether the computer shall be switched off
    "remote": {"enabled": False, "url": ""},  # access from outside the local network
    "rtty": {"baud": 45.45, "shift": 170, "low": 2125, "reverse": False, "afc": False},
    "rtty_texts": {"texts": []},  # each user has his own
    "psk": {"mode": "BPSK31", "hz": 1000, "afc": True},
    "psk_texts": {"texts": []},
    "wspr": {"mode": "WSPR", "kind": "120", "percent": 20, "watts": 5, "hz": 1500, "auto": True, "report": False},
    "js8": {"speed": 0, "hz": 1500, "info": ""},  # speed: 0 normal, 1 fast, 2 turbo, 4 slow, 8 ultra
    "sstv": {"mode": "Martin M1", "always": False},  # always: receive pictures even if no page is open
    "ft": {"gain": 0.2, "level_auto": True, "found": {}, "hold": False, "auto": True, "first": False, "autolog": False},
    "cluster": {"enabled": False, "host": "dxcluster.oevsv.at", "port": 7300, "call": "", "password": "", "age": 15},
    "winlink": {"id": "p0", "name": "", "call": "", "password": "", "folders": [], "contacts": [], "stations": {}, "number": 1, "saved": [], "codes": "PUBLIC", "others": []},  # the profile in use, and the others
    "modems": {"telnet": {"enabled": True}, "pactor": {"enabled": False, "model": "", "port": "", "baud": 57600, "level": 3, "psk": 140, "fsk": 60, "jack": True}, "packet": {"enabled": False, "speed": 1200, "level": 25, "delay": 300}, "ardop": {"enabled": False, "drive": -10}, "varahf": {"enabled": False, "drive": -10, "licence": False}, "varafm": {"enabled": False, "drive": -10, "licence": False}},
    "targets": [],
    "guided": False,  # has the assistant been finished or put off?
    "auth": {},
    "remembered": {},
    "acme": {"on": False, "names": [], "ip": False, "agreed": False},  # certificates from Let's Encrypt; ip: for the public address, too
    "mfa": {"on": False, "vpn": False, "name": ""},  # the second step; name: what the app on the phone shows, "" for the name of the computer. on: nobody gets in from the internet without it; vpn: and not over a VPN either
    "club": {"on": False, "minutes": 60, "pause": 15, "call": "", "owner": False, "two": True, "idle": False, "idle_minutes": 30, "users": []},  # owner: the built-in account itself is the club station; two: an administrator and a user at the same time; idle: whoever does nothing for so many minutes is logged out
    "mail": {"host": "", "port": 465, "security": "tls", "user": "", "password": "", "sender": ""},
    "setup_code": "",
    "owner": None,  # the callsign that the built-in account goes by, "" for "admin" as in older versions, None: to be asked at the first login
    "band_memory": {},
    "connectors": {},  # number of the model -> number of the antenna connector -> name and bands for transmitting (None: all)
}


def powers_of(tx):
    """The highest power for each kind of operation, in percent. Before 0.87.0 there was one for everything and some lower ones:
    nothing may become more than it was, so the digital modes together get the lowest of theirs."""
    if "powers" in tx or "power" not in tx:
        return tx.get("powers") or {}
    most = float(tx["power"])
    low = lambda *keys: min([most, *(float(tx[k]) if tx.get(k) not in (None, "") else 50 for k in keys)])
    return {"ssb": most, "am": most, "fm": most, "cw": most, "winlink": most, "sstv": low("sstv"), "freedv": low("freedv"), "digi": low("rtty", "psk", "js8")}


class Config:
    def __init__(self, data_dir, setup=True):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.dir / "config.json"
        self.data = copy.deepcopy(DEFAULTS)
        self.rescued = None  # the day of the copy that had to take the place of damaged settings
        if self.path.exists():
            try:
                stored = json.loads(self.path.read_text("utf-8"))
                if not isinstance(stored, dict):
                    raise ValueError("settings")
            except ValueError:
                stored, self.rescued = backup.rescue_settings(self.path)
            if isinstance(stored.get("tx"), dict):
                stored["tx"] = {**stored["tx"], "powers": powers_of(stored["tx"])}
            for key, value in stored.items():
                if isinstance(self.data.get(key), dict) and isinstance(value, dict):
                    # Older settings do not know everything yet, one level further down neither.
                    usual = self.data[key]
                    self.data[key] = {**usual, **{k: {**usual[k], **v} if isinstance(usual.get(k), dict) and isinstance(v, dict) else v for k, v in value.items()}}
                else:
                    self.data[key] = value
            if "owner" not in stored:  # older: whoever is used to "admin" keeps it
                self.data["owner"] = "" if stored.get("auth") or stored.get("guided") else None
            if "guided" not in stored:  # in use since before there was an assistant
                self.data["guided"] = bool(stored.get("auth")) or not setup
        if not self.data["rotor"]["enabled"] and not self.data["rotor"]["model"]:
            self.data["rotor"]["stop"] = 0  # never set up: older versions had 180 here
        if not self.data["sdr"]["source"]:  # there was only the SDR or nothing
            self.data["sdr"]["source"] = "sdr" if self.data["sdr"]["enabled"] else "audio"
        if self.rescued is not None:
            self.data["winlink"]["number"] += 100  # no number of a message must be used twice
            self.save()
        if setup and not self.data["auth"] and not self.data["setup_code"]:
            # Whoever sets the first password must know this code.
            self.data["setup_code"] = "%06d" % secrets.randbelow(1_000_000)
            self.save()

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def save(self):
        """A power cut can neither damage the settings nor undo what has been saved."""
        files.write(self.path, json.dumps(self.data, indent=2, ensure_ascii=False))
