"""Take over the settings from a file that export.py has made.

The file may have been changed by anybody, so each part goes through the same checks as on the
settings page. What does not pass, or does not fit to this computer, stays as it is and is named.
"""

import re

from . import __version__, auth, camera, club, cluster, cw, eq, export, filters, fox, ftx, mail, prefs, psk, rig, rotor, rtty, sculan, sdr, sstv, tx, ultrabeam, winlink
from .bands import BY_NAME
from .mailbox import CALL, MailError
from .steppir import BAUDS
from .upload import QRZ_KEY, UploadError, base_url

NAMES = {"rig": "rig", "rotor": "rotor", "targets": "rotor", "antenna": "ant", "audio": "snd", "sdr": "snd", "sculan": "snd", "tx": "tx", "keyer": "tx", "cw": "cw", "eq": "eq", "filters": "dx", "page": "me", "ft": "ft", "rtty": "rtty", "rtty_texts": "rtty", "psk": "psk", "psk_texts": "psk", "sstv": "sstv", "station": "me",
         "services": "third", "winlink": "wl", "modems": "modems", "cluster": "dx", "club": "club", "mail": "mail", "leave": "me", "backup": "me", "webcam": "cam", "band_memory": "rig", "connectors": "rig"}


def line(value, size=200):
    return " ".join(str(value or "").split())[:size]


def _station(raw, details):
    call, locator = line(raw.get("call")).upper(), line(raw.get("locator"))
    if (call and not re.fullmatch(r"[A-Z0-9/]{3,20}", call)) or (locator and not re.fullmatch(r"[A-Ra-r]{2}\d{2}([A-Xa-x]{2}(\d{2})?)?", locator)):
        raise ValueError("invalid")
    return {"call": call, "locator": locator[:4].upper() + locator[4:].lower(), **details(raw)}


def _services(raw, old):
    """Without passwords in the file the stored ones stay, as long as they belong to the same account."""
    new = {}
    for name in ("qrz", "hamqth"):
        r, o = raw.get(name) or {}, old[name]
        user = line(r.get("user"), 60)
        new[name] = {"user": user, "password": user and (str(r.get("password") or "")[:200] or (o["password"] if user == o["user"] else ""))}
    r, o = raw.get("wavelog") or {}, old["wavelog"]
    url = base_url(line(r.get("url")))
    key = str(r.get("key") or "") or (o["key"] if url == o["url"] else "")
    if key and not re.fullmatch(r"[A-Za-z0-9_\-]{1,100}", key):
        raise ValueError("invalid")
    places = [{"id": str(int(s["id"])), "name": line(s.get("name"), 60), "call": line(s.get("call"), 20).upper(), "active": bool(s.get("active"))} for s in (r.get("stations") or [])[:200]]
    place = str(r.get("station") or "")
    new["wavelog"] = {"url": url, "key": key if url else "", "station": place if place in [s["id"] for s in places] else "", "stations": places, "auto": bool(r.get("auto", True)), "stopped": ""}
    r, o = raw.get("clublog") or {}, old["clublog"]
    email, call = line(r.get("email")), line(r.get("call"), 20).upper()
    if (email and not re.fullmatch(r"[^@\s]+@[^@\s]+", email)) or (call and not re.fullmatch(r"[A-Z0-9/]{3,20}", call)):
        raise ValueError("invalid")
    new["clublog"] = {"email": email, "password": email and (str(r.get("password") or "")[:200] or (o["password"] if email == o["email"] else "")), "call": call,
                      "token": line(r.get("token"), 200) or (o["token"] if call == o["call"] else ""), "key": line(r.get("key"), 100) or o["key"], "auto": bool(r.get("auto", True)), "stopped": ""}
    r, o = raw.get("qrzlog") or {}, old["qrzlog"]
    call = line(r.get("call"), 20).upper()
    key = line(r.get("key"), 100) or (o["key"] if call == o["call"] else "")
    if (call and not re.fullmatch(r"[A-Z0-9/]{3,20}", call)) or (key and not re.fullmatch(QRZ_KEY, key)):
        raise ValueError("invalid")
    new["qrzlog"] = {"call": call, "key": key if call else "", "auto": bool(r.get("auto", True)), "stopped": ""}
    r, o = raw.get("lotw") or {}, old["lotw"]
    user, state = line(r.get("user"), 60), line(r.get("state"), 4).upper()
    if state and not re.fullmatch(r"[A-Z0-9]{1,4}", state):
        raise ValueError("invalid")
    new["lotw"] = {**o, "user": user, "password": user and (str(r.get("password") or "")[:200] or (o["password"] if user == o["user"] else "")), "auto": bool(r.get("auto")), "state": state, "stopped": "",
                   **({"since": "", "since_call": "", "synced": 0} if user != o["user"] else {})}
    return new


def _winlink(raw, old):
    """The profile in use and the others. Two with the same callsign would share a mailbox."""
    mine = _profile(raw, old)
    before, calls, ids, others = {p["id"]: p for p in (old, *old["others"])}, {mine["call"]}, {mine["id"]}, []
    for entry in (raw.get("others") or [])[:winlink.PROFILES - 1]:
        fresh = winlink.new_profile()
        new = _profile(entry, before.get(entry.get("id"), fresh))
        if new["call"] in calls or new["id"] in ids:
            raise ValueError("invalid")
        calls.add(new["call"])
        ids.add(new["id"])
        others.append(new)
    others += [p for p in ({k: v for k, v in old.items() if k != "others"}, *old["others"]) if p["id"] not in ids and p["call"] not in calls]
    return {**mine, "others": others[:winlink.PROFILES - 1]}


def _profile(raw, old):
    which = raw.get("id") or old["id"]
    if not re.fullmatch(r"p(0|[0-9a-f]{8})", which):
        raise ValueError("invalid")
    call, password = line(raw.get("call")).upper(), str(raw.get("password") or "")
    if (call and not re.fullmatch(CALL, call)) or len(password) > 40 or not password.isascii() or (password and not password.isprintable()):
        raise ValueError("invalid")
    folders = [{"id": f["id"], "name": line(f["name"], 30)} for f in (raw.get("folders") or [])[:50]]
    if any(not re.fullmatch(r"f[0-9a-f]{8}", f["id"]) or not f["name"] for f in folders):  # names of folders on the disk
        raise ValueError("invalid")
    kept = {f["id"] for f in folders}
    stations = {}
    for modem, station in (raw.get("stations") or {}).items():
        if modem in winlink.RADIO:
            stations[modem] = winlink.check_station(modem, station)
    saved = [{"id": s["id"], **winlink.check_saved(s.get("modem"), s)} for s in (raw.get("saved") or [])[:winlink.SAVED]]
    if any(not re.fullmatch(r"s[0-9a-f]{8}", s["id"]) for s in saved):
        raise ValueError("invalid")
    return {"id": which, "name": line(raw.get("name"), 40), "saved": saved, "call": call, "password": password or (old["password"] if call == old["call"] else ""), "folders": folders + [f for f in old["folders"] if f["id"] not in kept],
            "contacts": winlink.check_contacts(raw.get("contacts") or []), "stations": stations, "number": max(1, min(999_999, int(raw.get("number") or 1))), "codes": winlink.check_codes(raw.get("codes"))}


def _antenna(raw, old, sim):
    new = {**old, **ultrabeam.check_settings(raw, sim), "follow": bool(raw.get("follow", True)), "offset_on": bool(raw.get("offset_on"))}
    offset, variant, baud = int(raw.get("offset") or 0), int(raw.get("variant") or 0), int(raw.get("baud") or 0)
    if abs(offset) > 5000 or not 0 <= variant < len(ultrabeam.VARIANTS) or baud not in (0, *BAUDS):
        raise ValueError("invalid")
    return {**new, "offset": offset, "variant": variant, "baud": baud}


def _sdr(raw, old):
    new = sdr.check_settings(raw, old)
    return {**new, "span": raw.get("span") if raw.get("span") in sdr.SPANS else old["span"], "fixed": bool(raw.get("fixed"))}


def _ft(raw):
    return {"gain": max(0.0, min(1.0, float(raw.get("gain", 0.2)))), **{k: bool(raw.get(k)) for k in ("hold", "auto", "first", "autolog")},
            "level_auto": bool(raw.get("level_auto", True)), **({"kinds": {k: v for k, v in raw["kinds"].items() if v in ftx.KINDS.get(k, ())}} if isinstance(raw.get("kinds"), dict) else {}),
            "found": {k: max(0.0, min(1.0, float(v))) for k, v in (raw.get("found") or {}).items() if re.fullmatch(r"[0-9.]+ c?m (ft|psk)", str(k))},
            **({"fox": {"slots": max(1, min(5, int(raw["fox"].get("slots", 2)))), "order": raw["fox"].get("order") if raw["fox"].get("order") in fox.ORDERS else "random",
                        "max_db": max(-30, min(30, int(raw["fox"].get("max_db", 30)))), "auto": bool(raw["fox"].get("auto", True))}} if isinstance(raw.get("fox"), dict) else {})}


def _memory(raw):
    return {b: {"freq": int(m["freq"]), "mode": line(m.get("mode"), 12)} for b, m in raw.items() if b in BY_NAME and 10_000 < int(m["freq"]) < 3_000_000_000 and re.fullmatch(r"[A-Z0-9-]{0,12}", line(m.get("mode"), 12))}


def _users(raw, old, me):
    """Users are added or changed, never removed. Returns (list, those who need a password)."""
    found, missing = {u["name"].casefold(): u for u in old}, []
    for u in (raw.get("users") or [])[:500]:
        name = club.user_name(u.get("name"))
        before = found.get(name.casefold()) or {}
        email, books, access = line(u.get("email")), u.get("log", "own"), u.get("access", "both")
        if (email and not mail.is_address(email)) or books not in club.LOGS or access not in club.ACCESS:
            raise ValueError("invalid")
        entry = {**before, "name": before.get("name", name), "email": email, "log": books, "access": access, "admin": bool(u.get("admin"))}
        entry.update({k: f(u[k]) for k, f in (("qsl", bool), ("bands", club.check_bands), ("club", bool)) if k in u})  # newer than some files
        if u.get("hash"):
            if not (re.fullmatch(r"[0-9a-f]{16,128}", str(u.get("salt"))) and len(u["salt"]) % 2 == 0 and re.fullmatch(r"[0-9a-f]{64}", str(u["hash"])) and isinstance(u.get("iterations"), int) and 10_000 <= u["iterations"] <= 5_000_000):
                raise ValueError("invalid")
            entry.update({k: u[k] for k in ("salt", "iterations", "hash")})
        if before and before["name"] == me:
            entry = {**entry, **{k: before[k] for k in ("admin", "access", "qsl", "bands", "salt", "iterations", "hash") if k in before}}  # nobody locks himself out
        if not entry.get("hash"):
            missing.append(entry["name"])
        found[name.casefold()] = entry
    return sorted(found.values(), key=lambda u: u["name"].casefold()), missing


def newer(version):
    numbers = lambda text: [int(n) for n in str(text).split(".")]
    return numbers(version) > numbers(__version__)


def plan(raw, main, me, *, sim, models, rotors, sounds, details, stored):
    """What would change: {"station": {...}, "club": {...}, "users": {name: {...}}} and a report. stored(name) gives the settings of a user, None: of the club; nothing is written."""
    try:
        if raw["file"] != "EasyRIG settings" or raw["format"] != 1 or not isinstance(raw["station"], dict) or not isinstance(raw.get("users") or {}, dict):
            raise ValueError
        late = newer(raw["version"])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("imp_file")
    if late:
        raise ValueError("imp_new")
    skipped = []

    def part(whose, source, key, check):
        if key not in source:
            return {}
        try:
            return {key: check(source[key])}
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RuntimeError, MailError, UploadError):
            word = {"part": NAMES[key], "user": whose}
            if word not in skipped:
                skipped.append(word)
            return {}

    def own(whose, source, old):
        """What everybody has for himself."""
        found = {}
        for key, check in (("station", lambda v: {**old["station"], **_station(v, details)}), ("services", lambda v: _services(v, old["services"])), ("winlink", lambda v: _winlink(v, old["winlink"])),
                           ("targets", rotor.check_targets), ("cw", cw.check_texts), ("eq", eq.check), ("filters", filters.check_all), ("page", lambda v: prefs.check(v) if v else old["page"]), ("rtty_texts", rtty.check_texts), ("psk_texts", psk.check_texts)):
            found.update(part(whose, source, key, check))
        return found

    def sound(v):
        device = str(v.get("device") or "")
        if device and device not in sounds:
            raise ValueError("device")
        return {"device": device}

    def of_club(v):
        users, need = _users(v, main["club"]["users"], me)
        for u in users:  # the second step is not in the file: whoever has one keeps it
            old = club.find_user(main, u["name"]) or {}
            for key in export.HERE:
                u.pop(key, None)
                if key in old:
                    u[key] = old[key]
        new = {**main["club"], **club.check_settings(v), "users": users}
        listed = [line(u.get("name"), 20).casefold() for u in v.get("users") or [] if u.get("club")]
        flagged = sorted((u for u in users if u.get("club")), key=lambda u: u["name"].casefold() not in listed)  # the one of the file first
        for u in flagged[1:]:
            u["club"] = False
        if flagged:
            new["call"] = flagged[0]["name"]
        new["owner"] = bool(not flagged and new["call"] and new["call"] == club.owner(main) and (v.get("owner") is True or main["club"]["owner"]))
        missing.extend(need)
        return new

    s, missing = raw["station"], []
    station = own("", s, main)
    for key, check in (("rig", lambda v: rig.check_settings(v, models) if v.get("model") else {**main["rig"]}), ("rotor", lambda v: rotor.check_settings(v, rotors, sim)), ("antenna", lambda v: _antenna(v, main["antenna"], sim)),
                       ("audio", sound), ("sdr", lambda v: _sdr(v, main["sdr"])), ("sculan", lambda v: sculan.check_settings(v, main["sculan"])), ("tx", lambda v: {**tx.check_settings(v), "enabled": False}), ("keyer", cw.check_settings), ("ft", _ft), ("rtty", rtty.check_settings), ("psk", psk.check_settings), ("sstv", sstv.check_settings),
                       ("cluster", lambda v: cluster.check_settings(v, main["cluster"])), ("modems", winlink.check_modems), ("leave", lambda v: {"ask": v.get("ask") is True}), ("webcam", camera.check_settings), ("backup", lambda v: {"stick": v.get("stick") is not False}), ("mail", lambda v: mail.check_settings(v, main["mail"])),
                       ("band_memory", _memory), ("connectors", rig.check_all_connectors), ("club", of_club)):
        station.update(part("", s, key, check))
    names = {u["name"].casefold(): u["name"] for u in station.get("club", main["club"])["users"]}
    users = {names[n.casefold()]: own(names[n.casefold()], v, stored(names[n.casefold()])) for n, v in (raw.get("users") or {}).items() if isinstance(v, dict) and n.casefold() in names}
    common = own("club", raw["club"], stored(None)) if isinstance(raw.get("club"), dict) else {}
    listed = [line(u.get("name"), 20) for u in (s.get("club") or {}).get("users") or [] if isinstance(u, dict)] if "club" in station else []
    return {"station": station, "club": common, "users": users}, {"version": line(raw["version"], 20), "created": line(raw.get("created"), 20), "passwords": raw.get("passwords") is True,
                                                                "call": station.get("station", main["station"])["call"], "users": listed, "missing": missing, "skipped": skipped}


def apply(found, main, stored):
    """Into the open settings, because the parts of EasyRIG keep a reference to them."""
    changed = {u["name"] for u in found["station"].get("club", main["club"])["users"]
               if u.get("hash") != (club.find_user(main, u["name"]) or {}).get("hash")}
    for config, new in [(main, found["station"]), *([(stored(None), found["club"])] if found["club"] else []), *((stored(n), v) for n, v in found["users"].items())]:
        config.data.update(new)
        if config is main:
            config["remembered"] = {k: v for k, v in config["remembered"].items() if v["user"] == auth.ADMIN or v["user"] not in changed}
        config.save()
