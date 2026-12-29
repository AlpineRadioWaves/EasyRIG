"""What the logbook is worth for the awards. The lists and most rules follow Wavelog."""

import json
import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path

from .bands import BANDS
from .countries import by_name, country

DATA = json.loads((Path(__file__).parent / "awards.json").read_text("utf-8"))
NUMBER = DATA["dxcc"]  # our name of the entity -> its DXCC number
ENTITY = {number: name for name, number in NUMBER.items()}
CONTINENTS = ("EU", "NA", "SA", "AF", "AS", "OC")
# Countries with several zones: the callsign alone does not tell which one it is.
MANY_CQ = {1, 13, 15, 150, 291, 318}
MANY_ITU = MANY_CQ | {54, 100, 104, 108, 112, 130, 237, 363}
SIDES = {"IV": "ITU Vienna (4U1V)", "SY": "Sicily (IT9)", "BI": "Bear Island (JW/b)", "SI": "Shetland Islands (GM/s)", "ET": "European Turkey (TA1)"}
PROOF = {"lotw": "L", "card": "C", "eqsl": "E", "qrz": "Q", "both": "LC", "any": "LCEQ"}
VHF = {"6 m", "4 m", "2 m", "1.25 m", "70 cm", "33 cm", "23 cm", "13 cm", "9 cm", "6 cm", "3 cm", "1.25 cm", "6 mm", "4 mm", "2.5 mm", "2 mm", "1 mm"}
HF = {b[0] for b in BANDS if b[2] < 30_000_000}
ORDER = [b[0] for b in BANDS[:13]] + ["1.25 m", "70 cm", "33 cm", "23 cm", "13 cm", "9 cm", "6 cm", "3 cm", "1.25 cm", "6 mm", "4 mm", "2.5 mm", "2 mm", "1 mm", "SAT"]
COLUMNS = ("id", "call", "time", "band", "mode", "submode", "country", "locator", "dxcc", "state", "cnty", "cqz", "ituz", "dok", "sat", "prop", "region", "grids", "sig", "mygrid",
           "iota", "sota", "wwff", "pota", "bota", "tota", "ref", "confirmed")


@lru_cache(maxsize=60000)
def entity(call, number):
    """The DXCC number: from the log, otherwise from the callsign. 0 if there is none, as at sea."""
    if number.isdigit():
        return int(number)
    found = country(call)
    return NUMBER.get(found["name"], 0) if found else 0


@lru_cache(maxsize=60000)
def prefix(call):
    """The prefix as the WPX award counts it."""
    parts = [p for p in call.upper().split("/") if p]
    digit = next((p for p in parts[1:] if re.fullmatch(r"\d", p)), "")
    parts = parts[:1] + [p for p in parts[1:] if not re.fullmatch(r"[A-Z]|\d|MM|AM|QRP|QRPP|LH|LGT|BCN", p)]
    base = min(parts, key=len) if len(parts) > 1 else parts[0]
    if len(parts) > 1 and not re.search(r"\d[A-Z]+$", base):
        return base if re.search(r"\d$", base) else base + "0"  # PA/N8BJQ counts as PA0
    found = re.match(r"([A-Z0-9]*\d)[A-Z]*$", base)
    if not found or not re.search(r"[A-Z]", found[1]):
        return base[:2] + "0"  # a callsign without a figure, as XEFTJW
    return re.sub(r"\d+$", digit, found[1]) if digit else found[1]


def class_of(q):
    return "CW" if q["mode"] == "CW" else "PH" if q["mode"] in ("SSB", "AM", "FM", "DIGITALVOICE") else "DG"


def parts_of(text):
    return [p for p in re.split(r"[,;\s]+", text.upper()) if p]


def squares(q):
    return {g[:4] for g in [q["locator"], *parts_of(q["grids"])] if re.match(r"[A-R]{2}\d\d", g)}


def zone(q, key, at, many, last):
    """CQ or ITU zone: from the log, from the state, or from a country that has only one."""
    text = q[key]
    if not text.isdigit():
        number = q["entity"]
        text = DATA["zones"].get("%d %s" % (number, q["state"]), (0, 0))[at]
        if not text and number and number not in many:
            text = (by_name(ENTITY.get(number, "")) or {}).get(key[:-1], 0)
    if text and 1 <= int(text) <= last:
        return ["%02d" % int(text)]
    return None if q["entity"] else []  # at sea there is nothing to look up


def state_of(q):
    return q["state"] or {6: "AK", 110: "HI"}.get(q["entity"], "")


def within(numbers, names, since="", bands=None, code=state_of):
    """An award for the parts of a country. None: the QSO belongs to it, but the log does not say which part."""
    def keys(q):
        if q["entity"] not in numbers or q["time"] < since or bands and (q["band"] not in bands or q["space"]):
            return []
        found = code(q)
        return [found] if found in names else None
    return keys


def county(q):
    if q["entity"] not in (291, 6, 110):
        return []
    name = " ".join(q["cnty"].upper().split())
    if not name:
        return None
    state, _, rest = name.rpartition(",")
    return ["%s, %s" % (state.strip() or state_of(q) or "?", rest.strip())]


def prefecture(q):
    text = q["state"] if q["state"].isdigit() else q["cnty"][:2]
    return text.zfill(2)


def china(q):
    return {321: "HK", 152: "MO", 386: "TW", 505: "TW", 506: "HK"}.get(q["entity"]) or q["state"]


def europe(q):
    call, number = q["call"], q["entity"]
    side = q["region"] if q["region"] in SIDES else ""
    if not side and call.startswith("4U1V"):
        side = "IV"
    elif not side and number == 248 and re.match(r"I[A-Z]?9", call):
        side = "SY"
    elif not side and number == 390 and re.match(r"T[ABC]1", call):
        side = "ET"
    return [side] if side else [str(number)] if number in DATA["wae"] else []


def of(column, pattern):
    return lambda q: [p for p in parts_of(q[column]) if re.fullmatch(pattern, p)]


def grid_award(country_):
    names = set(DATA[country_])
    return lambda q: sorted(squares(q) & names) if q["space"] else []


def rover(q):
    if not q["space"] or q["time"] < "2018" or not re.match(r"[A-R]{2}\d\d", q["mygrid"]):
        return []
    kind = "FM" if q["mode"] == "FM" else "Digital" if class_of(q) == "DG" else "Linear"
    return ["%s %s" % (q["mygrid"][:4], kind)]


def named(names):
    return {k: k for k in names} if isinstance(names, list) else names


# id, group, name, the keys that a QSO brings, all keys with their names (None: open), how many are needed (None: all)
AWARDS = [
    ("dxcc", "int", "DXCC", lambda q: [str(q["entity"])] if q["entity"] in ENTITY else [], {str(n): name for n, name in ENTITY.items()}),
    ("waz", "int", "CQ WAZ", lambda q: zone(q, "cqz", 0, MANY_CQ, 40), named(["%02d" % n for n in range(1, 41)])),
    ("itu", "int", "ITU", lambda q: zone(q, "ituz", 1, MANY_ITU, 90), named(["%02d" % n for n in range(1, 91)])),
    ("wac", "int", "WAC", lambda q: [q["cont"]] if q["cont"] in CONTINENTS else [], named(list(CONTINENTS))),
    ("wae", "int", "WAE", europe, {**{str(n): ENTITY[n] for n in DATA["wae"]}, **SIDES}),
    ("wpx", "int", "WPX", lambda q: [prefix(q["call"])], None),
    ("vucc", "int", "VUCC", lambda q: sorted(squares(q)) if q["band"] in VHF or q["space"] else [], None),
    ("sig", "int", "SIG", lambda q: ["%s %s" % (q["sig"], q["ref"])] if q["sig"] and q["ref"] and q["sig"] != "WAB" else [], None),
    ("73", "sat", "73 on 73", lambda q: [q["call"]] if q["sat"] == "AO-73" and q["time"] >= "2014-09-01" else [], None, 73),
    ("rover", "sat", "AMSAT Rover", rover, None, 25),
    ("sota", "ota", "SOTA", of("sota", r"\w+/\w+-\d+"), None),
    ("pota", "ota", "POTA", of("pota", r"[A-Z0-9]+-\d+"), None),
    ("iota", "ota", "IOTA", of("iota", r"(AF|AN|AS|EU|NA|OC|SA)-\d{3}"), None),
    ("wwff", "ota", "WWFF", of("wwff", r"[A-Z0-9]+FF-\d+"), None),
    ("bota", "ota", "BOTA", of("bota", r"[^,;\s]+"), None),
    ("tota", "ota", "TOTA", of("tota", r"[^,;\s]+"), None),
    ("was", "US", "WAS", within((291, 6, 110), DATA["was"], code=lambda q: "MD" if state_of(q) == "DC" else state_of(q)), DATA["was"]),
    ("counties", "US", "US Counties", county, None),
    ("rac", "CA", "RAC", within((1,), DATA["rac"]), DATA["rac"]),
    ("wapc", "CN", "WAPC", within((318, 321, 152, 386, 505, 506), DATA["wapc"], code=china), DATA["wapc"]),
    ("dok", "DE", "DOK", lambda q: [q["dok"]] if q["dok"] not in ("", "NM") else None if q["entity"] == 230 else [], None),
    ("dl", "DE", "DL Gridmaster", grid_award("dl"), named(DATA["dl"])),
    ("wab", "GB", "WAB", lambda q: [q["ref"]] if q["sig"] == "WAB" and q["ref"] else [], None),
    ("waip", "IT", "WAIP", within((248, 225), DATA["waip"], "1948-06-02", HF - {"60 m"}), DATA["waip"]),
    ("waja", "JP", "WAJA", within((339,), DATA["waja"], code=prefecture), DATA["waja"]),
    ("jcc", "JP", "JCC", lambda q: [] if q["entity"] != 339 or len(q["cnty"]) == 5 else [q["cnty"][:4]] if re.fullmatch(r"\d{4}(\d\d)?", q["cnty"]) and (
        q["cnty"][:4] in DATA["jcc"] or q["cnty"][:4] in DATA["gone"]["jcc"]) else None, DATA["jcc"]),
    ("jcg", "JP", "JCG", lambda q: ["10007"] if q["entity"] in (177, 192) else [] if q["entity"] != 339 or len(q["cnty"]) in (4, 6) else [q["cnty"]] if (
        q["cnty"] in DATA["jcg"] or q["cnty"] in DATA["gone"]["jcg"]) else None, DATA["jcg"]),
    ("ja", "JP", "JA Gridmaster", grid_award("ja"), named(DATA["ja"])),
    ("lx", "LU", "LX Gridmaster", grid_award("lx"), named(DATA["lx"])),
    ("polska", "PL", "Polska", within((269,), DATA["polska"], "1999-01-01", (HF - {"60 m"}) | {"6 m", "2 m"}), DATA["polska"]),
    ("h26", "CH", "H26", within((287,), DATA["h26"], "1980-01-01"), DATA["h26"]),
    ("wap", "NL", "WAP", within((263,), DATA["wap"]), DATA["wap"]),
]
BY_ID = {a[0]: a for a in AWARDS}


def points(key, q, home):
    """AMSAT Rover: FM 1 point, digital 3, linear 2, and one more for another country."""
    return {"FM": 1, "Digital": 3}.get(key.split()[1], 2) + (1 if home and q["entity"] and q["entity"] != home else 0)


class Awards:
    """Reads the logbook through a connection of its own, once for all awards, and again only when something has changed."""

    def __init__(self, path):
        self.path, self.lock, self.stamp, self.rows, self.made = path, threading.Lock(), None, [], {}
        self.db = None

    def close(self):
        if self.db:
            self.db.close()
            self.db = None

    def _read(self, home):
        if not self.db:
            self.db = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
        # data_version changes with every commit of another connection.
        stamp = (self.db.execute("PRAGMA data_version").fetchone()[0], home)
        if stamp == self.stamp:
            return
        rows = []
        for row in self.db.execute("SELECT %s FROM qso ORDER BY time" % ", ".join(COLUMNS)):
            q = dict(row)
            number = q["entity"] = entity(q["call"], q["dxcc"])
            q["cont"] = (by_name(ENTITY.get(number, "")) or {}).get("cont", "")
            q["space"] = q["prop"] == "SAT" or bool(q["sat"])
            q["slot"] = "SAT" if q["space"] else q["band"]
            q["mygrid"] = q["mygrid"] or home
            rows.append(q)
        self.stamp, self.rows, self.made = stamp, rows, {}

    def _make(self, award, mode, by, band, home):
        """All keys of an award: {key: {slot: [QSOs, confirmed]}}, how many QSOs lack the information, the points."""
        about = (award, mode, by, band)
        if about not in self.made:
            keys, proof, found, unknown, value = BY_ID[award][3], set(PROOF[by]), {}, 0, {}
            abroad = country(home) if home else None
            abroad = NUMBER.get(abroad["name"], 0) if abroad else 0
            for q in self.rows:
                if mode and class_of(q) != mode or band and q["slot"] != band:
                    continue
                got = keys(q)
                if got is None:
                    unknown += 1
                    continue
                for key in got:
                    cell = found.setdefault(key, {}).setdefault(q["slot"], [0, 0])
                    cell[0] += 1
                    ok = not proof.isdisjoint(q["confirmed"])
                    cell[1] += ok
                    if award == "rover":
                        now = value.setdefault(key, [0, 0])
                        worth = points(key, q, abroad)
                        now[0] = max(now[0], worth)
                        now[1] = max(now[1], worth * ok)
            self.made[about] = found, unknown, value
        return self.made[about]

    def _sum(self, award, args, call):
        found, unknown, value = self._make(award, *args, call)
        names, need = BY_ID[award][4], (BY_ID[award][5:] or (None,))[0]
        listed = [key for key in found if not names or key in names]  # what was struck off a list is shown, but does not count
        if value:
            worked, confirmed = (sum(v[i] for v in value.values()) for i in (0, 1))
        else:
            worked, confirmed = len(listed), sum(any(c[1] for c in found[key].values()) for key in listed)
        return {"id": award, "group": BY_ID[award][1], "name": BY_ID[award][2], "worked": worked, "confirmed": confirmed, "total": need or (len(names) if names else 0), "unknown": unknown}

    def overview(self, station, mode="", by="both", band=""):
        with self.lock:
            self._read(station["locator"].upper())
            return {"awards": [self._sum(a[0], (mode, by, band), station["call"]) for a in AWARDS], "qsos": len(self.rows),
                    "proven": sum(1 for q in self.rows if q["confirmed"]), "bands": sorted({q["slot"] for q in self.rows if q["slot"]}, key=self._rank)}

    @staticmethod
    def _rank(slot):
        return ORDER.index(slot) if slot in ORDER else len(ORDER)

    def one(self, award, station, mode="", by="both", band=""):
        with self.lock:
            self._read(station["locator"].upper())
            args = (mode, by, band)
            found, _, value = self._make(award, *args, station["call"])
            names, rows = BY_ID[award][4], []
            for key in sorted(set(found) | set(names or ())):
                row = {"key": key, "name": (names or {}).get(key, ""), "cells": found.get(key, {})}
                if names and key not in names:
                    row["gone"] = True
                if award in ("dxcc", "wae") and key.isdigit():
                    land = by_name(row["name"]) or {}
                    row.update(code=land.get("code", ""), flag=land.get("flag", ""))
                if key in value:
                    row["points"] = value[key][0]
                rows.append(row)
            slots = {slot for row in rows for slot in row["cells"]}
            return {**self._sum(award, args, station["call"]), "bands": sorted(slots, key=self._rank), "rows": rows}

    def qsos(self, award, key, station, mode="", band=""):
        """The numbers of the QSOs behind a field, the latest first. key None: those that lack the information."""
        with self.lock:
            self._read(station["locator"].upper())
            keys = BY_ID[award][3]
            out = []
            for q in reversed(self.rows):
                if mode and class_of(q) != mode or band and q["slot"] != band:
                    continue
                got = keys(q)
                if got is None if key is None else got and key in got:
                    out.append(q["id"])
            return out
