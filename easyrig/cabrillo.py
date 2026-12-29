"""Cabrillo 3.0, the format of contest logs."""

import re

from . import __version__
from .bands import BY_NAME

# Above 30 MHz a log may give the band only, in MHz or GHz.
SHORT = {"50": "6 m", "70": "4 m", "144": "2 m", "222": "1.25 m", "432": "70 cm", "902": "33 cm", "1.2G": "23 cm", "2.3G": "13 cm", "3.4G": "9 cm", "5.7G": "6 cm",
         "10G": "3 cm", "24G": "1.25 cm", "47G": "6 mm", "75G": "4 mm", "122G": "2.5 mm", "134G": "2 mm", "241G": "1 mm"}
LONG = {band: short for short, band in SHORT.items()}
MODES = {"CW": "CW", "PH": "SSB", "FM": "FM", "RY": "RTTY", "DG": "DATA"}
CALL = re.compile(r"(?=[A-Z0-9/]*[A-Z])(?:[A-Z0-9]{1,4}/)?(?:[A-Z]{1,2}|\d[A-Z]|[A-Z]\d)\d{1,4}[A-Z]{1,4}(?:/[A-Z0-9]{1,4})*")
REPORT = re.compile(r"[1-5][1-9]9?|[+-]\d\d")
GRID = re.compile(r"[A-R]{2}\d\d(?:[A-X]{2})?")
OURS = re.compile(r"TX ([^,]*), RX (.*)$")  # the exchange as import() writes it into the comment


def is_cabrillo(text):
    return bool(re.search(r"^(START-OF-LOG|QSO):", text[:200000], re.I | re.M))


def group(mode):
    """CW, voice or anything else: a contest log does not tell more."""
    return "CW" if mode == "CW" else "PH" if mode in ("SSB", "AM", "FM", "DIGITALVOICE") else "DG"


def split(rest):
    """What stands after the own callsign: the own exchange, the other callsign, its exchange. None if there is no callsign."""
    spots = [i for i, word in enumerate(rest) if CALL.fullmatch(word)]
    if not spots:
        return None
    # Usually both exchanges are equally long; a single digit at the end is the number of the transmitter.
    for tail in (0, 1):
        n = len(rest) - tail
        if n % 2 and n // 2 in spots and (not tail or re.fullmatch(r"\d", rest[-1])):
            return rest[:n // 2], rest[n // 2], rest[n // 2 + 1:n]
    at = min(spots, key=lambda i: (abs(i - (len(rest) - 1) / 2), i))
    return rest[:at], rest[at], rest[at + 1:]


def exchange(words):
    """Report and the rest of an exchange."""
    if words and REPORT.fullmatch(words[0]) and (len(words) > 1 or words[0] in ("59", "599")):
        return words[0], words[1:]
    return "", words


def read(text):
    """Yields one entry for the logbook for each QSO line, or None for one that cannot be read."""
    contest = ""
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = key.strip().upper()
        if key == "CONTEST":
            contest = " ".join(value.split())[:40].upper()
        if key != "QSO":
            continue  # X-QSO too: those do not count
        words = value.upper().split()
        parts = split(words[5:]) if len(words) > 6 else None
        if not parts or words[1] not in MODES:
            yield None
            continue
        freq, mode, date, clock, own = words[:5]
        mine, call, his = parts
        (sent, mine), (got, his) = exchange(mine), exchange(his)
        entry = {"call": call, "mode": MODES[mode], "rst_sent": sent, "rst_rcvd": got, "freq": 0}
        if mode == "DG":
            entry["mode"] = next((m for m in ("FT8", "FT4") if m in contest), "DATA")
        if freq in SHORT:
            entry["band"] = SHORT[freq]
        elif re.fullmatch(r"\d{4,8}(\.\d+)?", freq):
            entry["freq"] = round(float(freq) * 1000)
        else:
            yield None
            continue
        entry["time"] = "%s %s:%s:00" % (date, clock[:2], clock[2:4])
        grid = next((w for w in his if GRID.fullmatch(w)), "")
        if len(grid) == 6 or grid and any(GRID.fullmatch(w) for w in mine):
            entry["locator"] = grid
        entry["comment"] = "%s, TX %s, RX %s" % (" ".join((contest, own)).strip(), " ".join(mine) or "-", " ".join(his) or "-")
        yield entry


def words_of(text):
    """What can stand in an exchange, at most six words of it."""
    return " ".join(re.findall(r"[A-Z0-9/+.-]+", text.upper().replace(",", " "))[:6])


def write(rows, station, contest="", sent="", power=""):
    """rows: the oldest first. sent: the own exchange, # becomes a running number."""
    from .logbook import LogError
    contest, own = " ".join(re.findall(r"[A-Z0-9-]+", contest.upper()))[:40], station.get("call", "").upper()
    if not own:
        raise LogError("lg_own")
    groups, bands = {group(q["mode"]) for q in rows}, {q["band"] for q in rows}
    kinds = {"CW": "CW", "PH": "SSB", "DG": "RTTY" if all(q["mode"] == "RTTY" for q in rows) else "DIGI"}
    band = next(iter(bands)) if len(bands) == 1 else ""
    head = [("START-OF-LOG", "3.0"), ("CREATED-BY", "EasyRIG " + __version__), ("CONTEST", contest), ("CALLSIGN", own), ("GRID-LOCATOR", station.get("locator", "")),
            ("CATEGORY-OPERATOR", "SINGLE-OP"), ("CATEGORY-BAND", LONG.get(band) or band.replace(" ", "").upper() or "ALL"),
            ("CATEGORY-MODE", kinds[next(iter(groups))] if len(groups) == 1 else "MIXED"), ("CATEGORY-POWER", power if power in ("HIGH", "LOW", "QRP") else "")]
    lines = ["%s: %s" % x for x in head if x[1]]
    for number, q in enumerate(rows, 1):
        mode = {"CW": "CW", "FM": "FM", "RTTY": "RY"}.get(q["mode"]) or group(q["mode"])
        known = OURS.search(q["comment"])
        mine = words_of(sent).replace("#", "") if "#" not in sent else words_of(sent.replace("#", " %03d " % number))
        mine, his = mine or (words_of(known[1]) if known else ""), words_of(known[2] if known else q["comment"])
        report = "59" if mode in ("PH", "FM") else "599"
        freq = LONG.get(q["band"]) or str(round(q["freq"] / 1000)) if q["freq"] or q["band"] in LONG else str(BY_NAME[q["band"]][1] // 1000) if q["band"] in BY_NAME else "0"
        lines.append(("QSO: %5s %2s %s %s %-13s %3s %-6s %-13s %3s %s" % (freq, mode, q["time"][:10], q["time"][11:16].replace(":", ""),
                      own, q["rst_sent"] or report, mine.strip("- "), q["call"], q["rst_rcvd"] or report, his.strip("- "))).rstrip())
    return "\r\n".join(lines + ["END-OF-LOG:", ""])
