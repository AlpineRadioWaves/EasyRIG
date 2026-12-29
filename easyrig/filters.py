"""The filters of the pages DX-CLUSTER and XOTA: the one in use and named ones, for each user his own."""

import re

LISTS = {"dx": ("bands", "modes", "without", "by", "to"), "ota": ("programs", "bands", "modes", "conts")}
OWN = 30


def _shape(kind, raw):
    clean = {}
    for key in LISTS[kind]:
        values = raw.get(key) or []
        if not isinstance(values, list) or len(values) > 30 or any(not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9 ]{1,12}", v) for v in values):
            raise ValueError("invalid")
        clean[key] = list(dict.fromkeys(values))
    clean["text"] = " ".join(str(raw.get("text") or "").split())[:60]
    return clean


def _name(raw):
    return " ".join(str(raw or "").split())[:30]


def check(kind, raw):
    """now: the filter in use, None: never set. name: which of the own ones it is."""
    own = [{"name": _name(f.get("name")), **_shape(kind, f)} for f in raw.get("own") or []]
    if len(own) > OWN or any(not f["name"] for f in own) or len({f["name"].casefold() for f in own}) != len(own):
        raise ValueError("invalid")
    name = _name(raw.get("name"))
    return {"now": _shape(kind, raw["now"]) if raw.get("now") else None, "name": name if name in [f["name"] for f in own] else "", "own": own}


def check_all(raw):
    return {kind: check(kind, raw.get(kind) or {}) for kind in LISTS}
