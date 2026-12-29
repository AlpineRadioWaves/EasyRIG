"""Which country a callsign belongs to, from the AD1C country files."""

import json
import re
from pathlib import Path

_calls, _prefixes, _codes, _names = {}, {}, {}, {}
# Flags of the entities that are not a country of their own.
FLAGS = {name: flag for flag, names in {
    "un": "ITU HQ|United Nations HQ", "mu": "Agalega & St. Brandon|Rodriguez Island", "gq": "Annobon Island", "fj": "Conway Reef|Rotuma Island", "bv": "Bouvet",
    "no": "Peter 1 Island|Svalbard|Jan Mayen", "my": "West Malaysia|East Malaysia", "tw": "Pratas Island", "cl": "San Felix & San Ambrosio|Easter Island|Juan Fernandez Islands",
    "pt": "Madeira Islands|Azores", "ca": "Sable Island|St. Paul Island", "ck": "North Cook Islands|South Cook Islands", "es": "Balearic Islands|Ceuta & Melilla",
    "fr": "France|Corsica", "bl": "St. Barthelemy", "nc": "Chesterfield Islands", "pf": "Austral Islands|Marquesas Islands",
    "tf": "Glorioso Islands|Juan de Nova, Europa|Tromelin Island|Crozet Island|Kerguelen Islands|Amsterdam & St. Paul Is.", "gb-eng": "England", "gb-nir": "Northern Ireland",
    "gb-sct": "Scotland", "gb-wls": "Wales", "sb": "Temotu Province", "ec": "Galapagos Islands", "co": "San Andres & Providencia|Malpelo Island", "it": "Sardinia|Sicily",
    "vc": "St. Vincent", "jp": "Minami Torishima|Ogasawara", "mp": "Mariana Islands", "as": "Swains Island",
    "us": "Guantanamo Bay|Baker & Howland Islands|Johnston Island|Midway Island|Palmyra & Jarvis Islands|Hawaii|Kure Island|Wake Island|Alaska|Navassa Island|Desecheo Island",
    "ax": "Market Reef", "bq": "Bonaire|Saba & St. Eustatius", "br": "Fernando de Noronha|St. Peter & St. Paul|Trindade & Martim Vaz", "ru": "Franz Josef Land|Kaliningrad|Asiatic Russia",
    "gr": "Mount Athos|Dodecanese|Crete", "ki": "Western Kiribati|Central Kiribati|Eastern Kiribati|Banaba Island", "cr": "Cocos Island", "bj": "Benin", "bf": "Burkina Faso", "rs": "Serbia",
    "hm": "Heard Island", "au": "Macquarie Island|Lord Howe Island|Mellish Reef|Willis Island", "pn": "Pitcairn Island|Ducie Island", "gs": "South Georgia Island|South Sandwich Islands",
    "aq": "South Shetland Islands|South Orkney Islands", "io": "Chagos Islands", "in": "Andaman & Nicobar Is.|Lakshadweep Islands", "mx": "Revillagigedo", "ve": "Aves Island",
    "gb": "UK Base Areas on Cyprus", "sh": "Ascension Island|Tristan da Cunha & Gough", "nz": "Chatham Islands|Kermadec Islands|N.Z. Subantarctic Is.", "za": "Pr. Edward & Marion Is."}.items()
    for name in names.split("|")}


def _load():
    for c in json.loads((Path(__file__).parent / "countries.json").read_text("utf-8")):
        info = {k: c[k] for k in ("name", "code", "cq", "itu", "cont", "lat", "lon")}
        info["flag"] = FLAGS.get(c["name"]) or c["code"].lower()
        _names[c["name"]] = info
        if info["code"]:
            _codes.setdefault(info["code"], info)
        _calls.update(dict.fromkeys(c["calls"].split(), info))
        _prefixes.update(dict.fromkeys(c["prefixes"].split(), info))


def _by_prefix(text):
    for size in range(len(text), 0, -1):
        if text[:size] in _prefixes:
            return _prefixes[text[:size]]
    return None


def by_code(code):
    """The country with this ISO code, or None."""
    if not _prefixes:
        _load()
    return _codes.get(code.upper())


def by_name(name):
    """The entity with exactly this name, or None."""
    if not _prefixes:
        _load()
    return _names.get(name)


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
