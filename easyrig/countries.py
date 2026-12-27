"""Which country a callsign belongs to, from the AD1C country files."""

import json
import re
from pathlib import Path

_calls, _prefixes = {}, {}


def _load():
    for c in json.loads((Path(__file__).parent / "countries.json").read_text("utf-8")):
        info = {k: c[k] for k in ("name", "code", "cq", "itu", "cont", "lat", "lon")}
        _calls.update(dict.fromkeys(c["calls"].split(), info))
        _prefixes.update(dict.fromkeys(c["prefixes"].split(), info))


def _by_prefix(text):
    for size in range(len(text), 0, -1):
        if text[:size] in _prefixes:
            return _prefixes[text[:size]]
    return None


def country(call):
    """Country, zones and position, or None. DL/OE4JHW counts as Germany, OE4JHW/MM as none."""
    if not _prefixes:
        _load()
    call = call.upper()
    if call in _calls:
        return _calls[call]
    parts = [p for p in call.split("/") if p]
    if not parts or "MM" in parts[1:] or "AM" in parts[1:]:
        return None  # at sea or in the air
    # /P, /M, /QRP or a changed call area do not change the country.
    parts = parts[:1] + [p for p in parts[1:] if not re.fullmatch(r"[A-Z]|\d|QRP|QRPP|LH|LGT|BCN|POTA|SOTA|IOTA", p)]
    if len(parts) > 1:
        short = min(parts, key=len)
        found = _by_prefix(short)
        if found:
            return found
    base = max(parts, key=len)
    return _calls.get(base) or _by_prefix(base)
