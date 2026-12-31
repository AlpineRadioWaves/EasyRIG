"""How a user has arranged the pages: for each user his own, whatever computer he sits at.

What depends on the microphone and the loudspeaker is kept for each of his devices. A new device begins with what
he has used last elsewhere. The page decides what the names mean; here only the size is watched over.
"""

import re
import time

EMPTY = {"common": {}, "devices": {}}
MOST, LONGEST, DEVICES = 150, 2000, 20
KEY, DEVICE = re.compile(r"[A-Za-z0-9_.]{1,40}"), re.compile(r"[a-z0-9]{8,32}")


def _values(raw):
    """A value of None removes it."""
    if not isinstance(raw, dict) or len(raw) > MOST or any(not KEY.fullmatch(str(k)) or not (v is None or isinstance(v, str) and len(v) <= LONGEST) for k, v in raw.items()):
        raise ValueError("invalid")
    return raw


def _mixed(old, new):
    both = {k: v for k, v in {**old, **new}.items() if v is not None}
    if len(both) > MOST:
        raise ValueError("invalid")
    return both


def _latest(kept):
    return max(kept["devices"].values(), key=lambda d: d["time"], default={"values": {}})["values"]


def show(kept, device):
    known = kept["devices"].get(device)
    return {"common": kept["common"], "own": known["values"] if known else _latest(kept), "known": bool(known), "any": bool(kept["common"] or kept["devices"])}


def change(kept, raw, now=None):
    """What has changed on the page. Returns everything as it is kept from now on."""
    device = str(raw.get("device") or "")
    if not DEVICE.fullmatch(device):
        raise ValueError("invalid")
    common, own, devices = _mixed(kept["common"], _values(raw.get("common") or {})), _values(raw.get("own") or {}), dict(kept["devices"])
    if own:
        before = devices[device]["values"] if device in devices else _latest(kept)
        devices[device] = {"time": int(now or time.time()), "values": _mixed(before, own)}
        for old in sorted(devices, key=lambda d: devices[d]["time"])[:-DEVICES]:
            del devices[old]
    return {"common": common, "devices": devices}


def check(raw):
    """From a file with settings."""
    devices = {str(d): {"time": int(v["time"]), "values": _mixed({}, _values(v["values"]))} for d, v in list(raw["devices"].items())[:DEVICES] if DEVICE.fullmatch(str(d))}
    return {"common": _mixed({}, _values(raw["common"])), "devices": devices}
