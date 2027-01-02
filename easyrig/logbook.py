"""Logbook in SQLite with ADIF, Cabrillo and CSV."""

import csv
import datetime
import io
import itertools
import json
import re
import sqlite3
import time
from pathlib import Path

from . import __version__, backup, cabrillo
from .awards import Awards
from .bands import band_of
from .countries import by_name, country

# our column -> ADIF field
FIELDS = {"call": "CALL", "name": "NAME", "band": "BAND", "mode": "MODE", "submode": "SUBMODE",
          "rst_sent": "RST_SENT", "rst_rcvd": "RST_RCVD", "locator": "GRIDSQUARE",
          "comment": "COMMENT", "qth": "QTH", "country": "COUNTRY", "operator": "OPERATOR",
          "iota": "IOTA", "sota": "SOTA_REF", "wwff": "WWFF_REF", "pota": "POTA_REF", "freq_rx": "FREQ_RX"}  # freq_rx in MHz, only in split
# ADIF has no fields of their own for these; they share SIG and SIG_INFO.
SIGS = {"bota": "WWBOTA", "tota": "TOTA"}
PROGRAMS = ("sota", "wwff", "pota", "bota", "tota")
REFS = ("iota", "sota", "wwff", "pota", "bota", "tota", "ref")
# For the awards. confirmed: L (LoTW), C (card), E (eQSL), Q (QRZ.com)
MORE = {"dxcc": "DXCC", "state": "STATE", "cnty": "CNTY", "cqz": "CQZ", "ituz": "ITUZ", "dok": "DARC_DOK", "sat": "SAT_NAME", "prop": "PROP_MODE", "region": "REGION",
        "grids": "VUCC_GRIDS", "mygrid": "MY_GRIDSQUARE"}
PROOFS = {"L": "LOTW_QSL_RCVD", "C": "QSL_RCVD", "E": "EQSL_QSL_RCVD", "Q": "QRZCOM_QSO_DOWNLOAD_STATUS"}
TEXT = list(FIELDS) + ["bota", "tota", "ref", "owner"] + list(MORE) + ["sig", "confirmed"]  # owner: the EasyRIG user, in the log of a club station
# What an import adds to a QSO that is there already, but only where nothing stands yet.
FILL = ["name", "qth", "locator", *REFS, *MORE, "sig"]
ADIF_MODE = {"LSB": ("SSB", "LSB"), "USB": ("SSB", "USB"), "CWR": ("CW", ""), "RTTYR": ("RTTY", ""),
             "AMN": ("AM", ""), "FMN": ("FM", ""), "FT4": ("MFSK", "FT4"), "FT2": ("MFSK", "FT2"), "FST4": ("MFSK", "FST4"), "Q65": ("MFSK", "Q65"), "FREEDV": ("DIGITALVOICE", "FREEDV"), "JS8": ("MFSK", "JS8"),
             **{m: ("PSK", m) for m in ("PSK31", "PSK63", "PSK125", "QPSK31", "QPSK63")}}


ENTITY = {number: name for name, number in json.loads((Path(__file__).parent / "awards.json").read_text("utf-8"))["dxcc"].items()}  # DXCC number: name


class LogError(ValueError):
    pass


def clean(entry, now=None):
    """Check one QSO and bring it into the form we store."""
    qso = {k: " ".join(str(entry.get(k) or "").split())[:200] for k in TEXT}
    qso["call"] = qso["call"].upper()
    if not re.fullmatch(r"[A-Z0-9/]{3,20}", qso["call"]) or not re.search(r"\d", qso["call"]):
        raise LogError("call")
    try:
        qso["freq"] = int(entry.get("freq") or 0)
    except (TypeError, ValueError):
        raise LogError("freq")
    if not re.fullmatch(r"\d{1,6}(\.\d{1,6})?", qso["freq_rx"]):
        qso["freq_rx"] = ""
    stamp = entry.get("time")
    if stamp:
        try:
            when = datetime.datetime.strptime(str(stamp)[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            raise LogError("time")
    else:
        when = now or datetime.datetime.now(datetime.timezone.utc)
    qso["time"] = when.strftime("%Y-%m-%d %H:%M:%S")
    qso["band"] = band_of(qso["freq"]) or qso["band"]
    mode = qso["mode"].upper()
    if mode.startswith("PKT"):
        raise LogError("mode")  # DATA at the radio does not say whether it was FT8, PSK or something else
    if mode in ADIF_MODE:
        mode, qso["submode"] = ADIF_MODE[mode]
    qso["mode"], qso["submode"] = mode, qso["submode"].upper()
    for key in ("locator", "operator") + REFS:
        qso[key] = qso[key].upper()
    for key in MORE:
        qso[key] = qso[key].upper()
    qso["sig"] = qso["sig"].upper()
    if qso["sat"] and not qso["prop"]:
        qso["prop"] = "SAT"
    qso["confirmed"] = "".join(c for c in PROOFS if c in qso["confirmed"].upper())
    for key, most in (("dxcc", 999), ("cqz", 40), ("ituz", 90)):
        qso[key] = str(int(qso[key])) if re.fullmatch(r"\d{1,3}", qso[key]) and 0 < int(qso[key]) <= most else ""
    qso["country"] = name_of(qso)
    return qso


def name_of(qso):
    """The country as we call it; other programs have other names for it."""
    given = qso["country"]
    return ENTITY.get(int(qso["dxcc"] or 0)) or (given if by_name(given) else (country(qso["call"]) or {}).get("name", "") or given)


def parse_adif(text):
    """Yield one dict per record. Lengths count characters or bytes, depending on the program."""
    end = re.search(r"<eoh>", text, re.I)
    pos, record = (end.end() if end else 0), {}
    tag = re.compile(r"<([A-Za-z0-9_]+)(?::(\d+))?(?::[^>]*)?>")
    while True:
        m = tag.search(text, pos)
        if not m:
            return
        name, size = m.group(1).upper(), m.group(2)
        pos = m.end()
        if name == "EOR":
            if record:
                yield record
            record = {}
        elif size is not None:
            value = text[pos:pos + int(size)]
            if not value.isascii() and "<" in value:
                value = value.split("<")[0]
            record[name] = value.strip()
            pos += len(value)


def from_adif(rec):
    date, clock = rec.get("QSO_DATE", ""), (rec.get("TIME_ON", "") + "000000")[:6]
    entry = {col: rec.get(name, "") for col, name in FIELDS.items()}
    entry["band"] = re.sub(r"^([\d.]+)\s*(c?m)$", r"\1 \2", entry["band"].lower())
    kind = rec.get("SIG", "").upper()
    column = {"WWBOTA": "bota", "BOTA": "bota", "TOTA": "tota", "POTA": "pota", "SOTA": "sota", "WWFF": "wwff"}.get(kind, "ref")
    entry[column] = entry.get(column) or rec.get("SIG_INFO", "")
    entry["tota"] = entry.get("tota") or rec.get("APP_EASYRIG_TOTA", "")
    if column == "ref":
        entry["sig"] = kind
    entry.update({col: rec.get(name, "") for col, name in MORE.items()})
    lotw = any(name.startswith("APP_LOTW_") for name in rec)  # in a report of LoTW, QSL_RCVD means LoTW
    proven = {("L" if lotw and c == "C" else c) for c, name in PROOFS.items() if rec.get(name, "").upper() in ("Y", "V")}
    entry["confirmed"] = "".join(sorted(proven))
    try:
        entry["freq"] = round(float(rec.get("FREQ") or 0) * 1e6)
    except ValueError:
        entry["freq"] = 0
    if len(date) != 8 or not (date + clock).isdigit():
        raise LogError("time")
    entry["time"] = "%s-%s-%s %s:%s:%s" % (date[:4], date[4:6], date[6:], clock[:2], clock[2:4], clock[4:])
    return clean(entry)


class Logbook:
    def __init__(self, data_dir):
        self.rescued = backup.check_log(Path(data_dir) / "logbook.sqlite3")
        self.path = Path(data_dir) / "logbook.sqlite3"
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.awards = Awards(self.path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")  # a QSO is on the disk before the page says that it is logged
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS qso (id INTEGER PRIMARY KEY, time TEXT NOT NULL, "
                            "freq INTEGER NOT NULL DEFAULT 0, %s)" % ", ".join("%s TEXT NOT NULL DEFAULT ''" % c for c in TEXT))
            there = {row["name"] for row in self.db.execute("PRAGMA table_info(qso)")}
            for column in TEXT:  # a logbook from an older version
                if column not in there:
                    self.db.execute("ALTER TABLE qso ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % column)
            if "confirmed" not in there:  # names of countries as other programs write them, from earlier imports
                for row in self.db.execute("SELECT DISTINCT call, country FROM qso").fetchall():
                    new = name_of({"call": row["call"], "country": row["country"], "dxcc": ""})
                    if new != row["country"]:
                        self.db.execute("UPDATE qso SET country = ? WHERE call = ? AND country = ?", (new, row["call"], row["country"]))
            self.db.execute("CREATE INDEX IF NOT EXISTS qso_time ON qso(time)")
            self.db.execute("CREATE TABLE IF NOT EXISTS upload (qso INTEGER NOT NULL, service TEXT NOT NULL, state TEXT NOT NULL, "
                            "detail TEXT NOT NULL DEFAULT '', PRIMARY KEY (qso, service))")
            # Same station, minute, band and mode is the same QSO.
            self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS qso_same ON qso(call, substr(time, 1, 16), band, mode, submode)")

    def add(self, entry):
        """Store one QSO. Returns its id, or None if it is already in the log."""
        qso = clean(entry)
        cols = ["time", "freq"] + TEXT
        with self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO qso (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))),
                                  [qso[c] for c in cols])
        return cur.lastrowid if cur.rowcount else None

    def close(self):
        self.awards.close()
        self.db.close()

    def update(self, qso_id, changes):
        """Correct a QSO. Returns the new entry, or None if there is none with this number."""
        row = self.db.execute("SELECT * FROM qso WHERE id = ?", (qso_id,)).fetchone()
        if not row:
            return None
        old = {k: row[k] for k in row.keys() if k != "id"}
        entry = {**old, **{k: v for k, v in changes.items() if k in old and k not in ("operator", "owner", "country", "submode")}}
        if "mode" in changes and changes["mode"] != (old["submode"] or old["mode"]):
            entry["submode"] = ""
        elif "mode" in changes:
            entry["mode"] = old["mode"]
        if str(entry["call"]).strip().upper() != old["call"]:
            entry["country"] = ""  # looked up again
            for key in ("dxcc", "cqz", "ituz"):
                if key not in changes or changes[key] == old[key]:
                    entry[key] = ""
        if not entry["time"]:
            raise LogError("time")
        new = clean(entry)
        changed = [k for k in new if new[k] != old[k]]
        if changed:
            try:
                with self.db:
                    self.db.execute("UPDATE qso SET %s WHERE id = ?" % ", ".join(k + " = ?" for k in changed), [new[k] for k in changed] + [qso_id])
                    # The services keep the old version; correcting it there is up to the operator.
                    self.db.execute("UPDATE upload SET state = 'changed', detail = '' WHERE qso = ? AND state = 'ok'", (qso_id,))
            except sqlite3.IntegrityError:
                raise LogError("known") from None
        return {**new, "id": qso_id}

    def rows(self, ids):
        """The QSOs with these numbers, in the same order."""
        marks = ",".join(str(int(i)) for i in ids)
        found = {r["id"]: dict(r, uploads={}) for r in self.db.execute("SELECT * FROM qso WHERE id IN (%s)" % marks)}
        for up in self.db.execute("SELECT * FROM upload WHERE qso IN (%s)" % marks):
            if up["qso"] in found:
                found[up["qso"]]["uploads"][up["service"]] = [up["state"], up["detail"]]
        return [found[i] for i in ids if i in found]

    def grids(self, calls):
        """The locators of these stations, as far as they are in the logbook."""
        rows = self.db.execute("SELECT call, locator FROM qso WHERE locator != '' AND call IN (%s) ORDER BY time" % ",".join("?" * len(calls)), calls)
        return {r["call"]: r["locator"] for r in rows}

    def owner(self, qso_id):
        row = self.db.execute("SELECT owner FROM qso WHERE id = ?", (qso_id,)).fetchone()
        return row["owner"] if row else None

    def delete(self, qso_id):
        with self.db:
            self.db.execute("DELETE FROM upload WHERE qso = ?", (qso_id,))
            return self.db.execute("DELETE FROM qso WHERE id = ?", (qso_id,)).rowcount > 0

    def slots(self, calls):
        """On which bands and in which modes these stations are in the log."""
        found = {}
        for row in self.db.execute("SELECT DISTINCT call, band, CASE submode WHEN '' THEN mode ELSE submode END AS kind FROM qso WHERE call IN (%s) ORDER BY time" % ",".join("?" * len(calls)), calls):
            found.setdefault(row["call"], []).append([row["band"], row["kind"]])
        return found

    def spread(self, **wanted):
        """What the map of the log is made of, see atlas.py."""
        where, args = self._where(**wanted)
        return [dict(r) for r in self.db.execute("SELECT call, locator, country, band, count(*) AS n, max(time) AS last, group_concat(id) AS ids FROM qso WHERE "
                                                 + where + " GROUP BY call, locator, country, band", args)]

    @staticmethod
    def _where(call="", band="", mode="", start="", end=""):
        where, args = ["1"], []
        if call:
            where.append("instr(call, ?) > 0")
            args.append(call.upper())
        if band:
            where.append("band = ?")
            args.append(band)
        if mode:
            where.append("(mode = ? OR submode = ?)")
            args += [mode, mode]
        if start:
            where.append("time >= ?")
            args.append(start)
        if end:
            where.append("time <= ?")
            args.append(end + " 23:59:59")
        return " AND ".join(where), args

    def find(self, limit=None, skip=0, **wanted):
        where, args = self._where(**wanted)
        sql = " FROM qso WHERE " + where
        total = self.db.execute("SELECT count(*)" + sql, args).fetchone()[0]
        rows = self.db.execute("SELECT *" + sql + " ORDER BY time DESC, id DESC" + (" LIMIT %d OFFSET %d" % (limit, skip) if limit else ""), args)
        rows = [dict(r, uploads={}) for r in rows]
        by_id = {r["id"]: r["uploads"] for r in rows}
        for up in self.db.execute("SELECT * FROM upload" + (" WHERE qso IN (%s)" % ",".join(str(i) for i in by_id) if limit else "")):
            if up["qso"] in by_id:
                by_id[up["qso"]][up["service"]] = [up["state"], up["detail"]]
        return total, rows

    def empty(self):
        return self.db.execute("SELECT 1 FROM qso LIMIT 1").fetchone() is None

    def turn(self):
        """Another one after every change, also by an import, which has a connection of its own."""
        return "%d.%d" % (self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone()[0])

    def worked(self):
        """Countries and stations in the log, for marking what is new."""
        lands = [r[0] for r in self.db.execute("SELECT DISTINCT country FROM qso WHERE country != ''")]
        calls = [" ".join(r) for r in self.db.execute("SELECT DISTINCT call, band, CASE submode WHEN '' THEN mode ELSE submode END FROM qso WHERE mode IN ('FT8', 'JT9', 'JT65') OR submode IN ('FT4', 'FT2', 'FST4', 'Q65')")]
        places = {}  # the bands of each country and whether it was worked in CW, by voice or digitally
        for land, band, kind in self.db.execute("""SELECT DISTINCT country, band, CASE WHEN mode = 'CW' THEN 'CW' WHEN mode IN ('SSB', 'FM', 'AM', 'DIGITALVOICE') THEN 'PHONE' ELSE 'DIGI' END
                                                   FROM qso WHERE country != ''"""):
            places.setdefault(land, set()).update((band, kind))
        # Who was worked on which day (UTC) and band, and at which references. Spots are never older than a day.
        days = {}
        since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
        for row in self.db.execute("SELECT call, substr(time, 1, 10) AS day, band, %s FROM qso WHERE time >= ?" % ", ".join(PROGRAMS), (since,)):
            refs = days.setdefault("%s %s %s" % (row["call"], row["day"], row["band"]), set())
            for program in PROGRAMS:
                refs.update("%s %s" % (program, ref) for ref in re.split(r"[\s,;]+", row[program].upper()) if ref)
        return {"days": {key: sorted(refs) for key, refs in days.items()}, "countries": lands, "calls": calls, "places": {land: sorted(p) for land, p in places.items()}}

    def has(self, call, band, mode):
        """Worked before on this band and in this mode?"""
        return bool(self.db.execute("SELECT 1 FROM qso WHERE call = ? AND band = ? AND (mode = ? OR submode = ?) LIMIT 1", (call, band, mode, mode)).fetchone())

    def known(self, call):
        """Name, location and locator from the latest QSO with this station that has them."""
        base = max(call.upper().split("/"), key=len)
        rows = self.db.execute("SELECT name, qth, locator FROM qso WHERE call = ? OR call LIKE ? OR call LIKE ? ORDER BY time DESC LIMIT 50",
                               (base, base + "/%", "%/" + base)).fetchall()
        return {key: next((r[key] for r in rows if r[key]), "") for key in ("name", "qth", "locator")}

    @staticmethod
    def record(q, station, count_bytes=True):
        """One QSO as ADIF."""
        def field(name, value):
            value = str(value)
            return "<%s:%d>%s" % (name, len(value.encode("utf-8")) if count_bytes else len(value), value) if value else ""

        rec = [field("QSO_DATE", q["time"][:10].replace("-", "")), field("TIME_ON", q["time"][11:].replace(":", ""))]
        if q["freq"]:
            rec.append(field("FREQ", "%.6f" % (q["freq"] / 1e6)))
        rec += [field(name, q[col].replace(" ", "").upper() if col == "band" else q[col]) for col, name in FIELDS.items()]
        sig = next((key for key in SIGS if q[key]), None)
        if sig:
            rec += [field("SIG", SIGS[sig]), field("SIG_INFO", q[sig])]
            if sig == "bota":
                rec.append(field("APP_EASYRIG_TOTA", q["tota"]))
        else:
            rec += [field("SIG", q["sig"]), field("SIG_INFO", q["ref"])]
        rec += [field(name, q[col]) for col, name in MORE.items() if col != "mygrid"]
        rec += [field(name, "Y") for c, name in PROOFS.items() if c in q["confirmed"]]
        rec += [field("STATION_CALLSIGN", station.get("call", "")), field("MY_GRIDSQUARE", q["mygrid"] or station.get("locator", ""))]
        return "".join(rec) + "<EOR>"

    def adif(self, station, **filters):
        head = "<ADIF_VER:5>3.1.4<PROGRAMID:7>EasyRIG<PROGRAMVERSION:%d>%s<EOH>" % (len(__version__), __version__)
        return "\n".join(["EasyRIG log export", head, ""] + [self.record(q, station) for q in reversed(self.find(**filters)[1])]) + "\n"

    # -- where a QSO has been sent: wait, ok or rejected --------------------

    def set_upload(self, qso_id, service, state, detail=""):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO upload (qso, service, state, detail) SELECT id, ?, ?, ? FROM qso WHERE id = ?", (service, state, detail, qso_id))

    def waiting(self, service):
        """The oldest QSO that still has to go to this service."""
        row = self.db.execute("SELECT qso.* FROM upload JOIN qso ON qso.id = upload.qso WHERE upload.service = ? AND upload.state = 'wait' ORDER BY qso.time, qso.id LIMIT 1", (service,)).fetchone()
        return dict(row) if row else None

    def all_waiting(self, service, most):
        """The QSOs that still have to go to this service, the oldest first."""
        return [dict(r) for r in self.db.execute("SELECT qso.* FROM upload JOIN qso ON qso.id = upload.qso WHERE upload.service = ? AND upload.state = 'wait' ORDER BY qso.time, qso.id LIMIT ?", (service, most))]

    UNSENT = " FROM qso WHERE time >= ? AND time <= ? AND NOT EXISTS (SELECT 1 FROM upload WHERE upload.qso = qso.id AND upload.service = ?)"

    def count_unsent(self, service, first, last):
        return self.db.execute("SELECT count(*)" + self.UNSENT, (first or "0", (last or "9") + " 23:59:59", service)).fetchone()[0]

    def queue_unsent(self, service, first, last):
        with self.db:
            return self.db.execute("INSERT INTO upload (qso, service, state) SELECT id, ?, 'wait'" + self.UNSENT, (service, first or "0", (last or "9") + " 23:59:59", service)).rowcount

    BY_FILE = "ADIF"  # the remark at what has been brought there as a file, past EasyRIG

    def mark_unsent(self, service):
        """All that this service has not got from here is there already. Nothing is sent."""
        with self.db:
            return self.db.execute("INSERT INTO upload (qso, service, state, detail) SELECT id, ?, 'ok', ?" + self.UNSENT, (service, self.BY_FILE, "0", "9", service)).rowcount

    def unmark(self, service):
        with self.db:
            return self.db.execute("DELETE FROM upload WHERE service = ? AND state = 'ok' AND detail = ?", (service, self.BY_FILE)).rowcount

    def count_marked(self, service):
        return self.db.execute("SELECT count(*) FROM upload WHERE service = ? AND state = 'ok' AND detail = ?", (service, self.BY_FILE)).fetchone()[0]

    def csv(self, **filters):
        out = io.StringIO()
        writer = csv.writer(out)
        cols = ["time", "call", "freq", "band", "mode", "submode", "rst_sent", "rst_rcvd", "name", "qth", "country", "locator",
                *REFS, "comment", "operator"]
        writer.writerow(cols)
        for q in reversed(self.find(**filters)[1]):
            # A leading = + - @ would be run as a formula by spreadsheet programs.
            writer.writerow([("'" + str(q[c])) if c in ("name", "qth", "country", "comment", "operator", *REFS) and str(q[c])[:1] in "=+-@" and q[c] else q[c] for c in cols])
        return out.getvalue()

    def cabrillo(self, station, contest="", sent="", power="", **filters):
        return cabrillo.write(self.find(**filters)[1][::-1], station, contest, sent, power)

    def import_text(self, text, tell=lambda done, total: None, known_only=False):
        """ADIF or Cabrillo. known_only: nothing new comes in, as from a report of confirmations. Works on a connection of its own and in steps, so the logbook can be used all the time."""
        contest = cabrillo.is_cabrillo(text)
        total = len(re.findall(r"^\s*QSO:" if contest else r"<eor>", text, re.I | re.M))
        if not total:
            raise LogError("lg_format")
        count = {"added": 0, "known": 0, "filled": 0, "bad": 0, **({"unknown": 0} if known_only else {})}
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            source = cabrillo.read(text) if contest else parse_adif(text)
            done = 0
            while True:
                part = list(itertools.islice(source, 250))
                if not part:
                    break
                rows = []
                for rec in part:
                    try:
                        if rec is None:
                            raise LogError("line")
                        # A contest log and LoTW do not know USB from LSB, and call digital modes just that.
                        rows.append((clean(rec), True) if contest else ({**from_adif(rec), "at_lotw": rec.get("LOTW_QSL_SENT", "").upper() == "Y"}, any(k.startswith("APP_LOTW_") for k in rec)))
                    except LogError:
                        count["bad"] += 1
                with db:
                    for qso, rough in rows:
                        count[self._merge(db, qso, rough, known_only)] += 1
                done += len(part)
                tell(done, max(total, done))
        finally:
            db.close()
        count["known"] += count["filled"]  # these were there, too
        return count

    @staticmethod
    def _merge(db, qso, rough, known_only=False):
        """Puts a QSO into the log, or adds to the one that is there what it did not know."""
        there = db.execute("SELECT * FROM qso WHERE call = ? AND substr(time, 1, 16) = ? AND band = ?", (qso["call"], qso["time"][:16], qso["band"])).fetchall()
        same = lambda r: r["mode"] == qso["mode"] and r["submode"] == qso["submode"]
        near = lambda r: r["mode"] == qso["mode"] and not (r["submode"] and qso["submode"])
        kind = lambda r: rough and cabrillo.group(r["mode"]) == cabrillo.group(qso["mode"])
        old = next((r for test in (same, near, kind) for r in there if test(r)), None)
        sent = lambda number: db.execute("INSERT OR IGNORE INTO upload (qso, service, state) VALUES (?, 'lotw', 'ok')", (number,)) if qso.get("at_lotw") or "L" in qso["confirmed"] else None
        if not old:
            if known_only:
                return "unknown"
            cols = ["time", "freq"] + TEXT
            new = db.execute("INSERT INTO qso (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))), [qso[c] for c in cols])
            sent(new.lastrowid)
            return "added"
        sent(old["id"])
        new = {key: qso[key] for key in FILL if qso[key] and not old[key]}
        if len(qso["locator"]) > len(old["locator"]) and qso["locator"].startswith(old["locator"]):
            new["locator"] = qso["locator"]
        proven = "".join(c for c in PROOFS if c in old["confirmed"] + qso["confirmed"])
        if proven != old["confirmed"]:
            new["confirmed"] = proven
        if "dxcc" in new and qso["country"] != old["country"]:
            new["country"] = qso["country"]
        if not new:
            return "known"
        db.execute("UPDATE qso SET %s WHERE id = ?" % ", ".join(k + " = ?" for k in new), [*new.values(), old["id"]])
        return "filled"
