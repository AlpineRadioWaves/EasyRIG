"""The logbook as a map: where the stations were, several in the same square taken together."""

from .cluster import locate
from .countries import country
from .weather import place

MOST = 2500  # places on the map; beyond that only the latest


def spot(call, locator):
    """(key, latitude, longitude, known) or None. Without a locator the country has to do, or its call area."""
    square = (locator or "")[:4].upper()
    at = place(square) if len(square) == 4 else None
    if at:
        return square, at[0], at[1], True
    there = country(call)
    if not there or there.get("lat") is None:
        return None
    area = locate(call, there, "")
    lat, lon = area[:2] if area else (there["lat"], there["lon"])
    return "%.1f,%.1f" % (lat, lon), lat, lon, False


def collect(groups, at=""):
    """groups: QSOs with the same call, locator, country and band, see Logbook.spread(). at: also the numbers of the QSOs at that place."""
    places, where, lands, bands, total, mapped, ids = {}, {}, set(), set(), 0, 0, []
    for g in groups:
        total += g["n"]
        if g["country"]:
            lands.add(g["country"])
        if g["band"]:
            bands.add(g["band"])
        who = (g["call"], g["locator"])
        if who not in where:
            where[who] = spot(*who)
        found = where[who]
        if not found:
            continue
        mapped += g["n"]
        key, lat, lon, known = found
        p = places.setdefault(key, {"key": key, "lat": round(lat, 2), "lon": round(lon, 2), "known": known, "n": 0, "last": "", "call": ""})
        p["n"] += g["n"]
        if g["last"] > p["last"]:
            p["last"], p["call"] = g["last"], g["call"]
        if key == at:
            ids += [int(i) for i in g["ids"].split(",")]
    points = sorted(places.values(), key=lambda p: p["last"], reverse=True)
    return {"total": total, "mapped": mapped, "lands": len(lands), "bands": len(bands), "about": sum(p["n"] for p in points if not p["known"]), "points": points[:MOST]}, ids
