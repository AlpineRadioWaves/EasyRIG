"""The Fox of a DXpedition: works several stations (Hounds) at the same time, each on a signal of its own.

A QSO is: the Hound calls, the Fox sends a report, the Hound answers with R and a report, the Fox sends RR73. One signal
can carry an RR73 for one Hound and the report for the next one. Everything here is only the bookkeeping; ft.py decodes
and transmits. A QSO goes into the log when its RR73 has been on the air completely.
"""

import random
import re
import time

SLOTS = 5
LOW, APART = 300, 60  # Hz: the lowest signal, and from one signal to the next
CALLERS = 1000  # Hz: Hounds call above this
TRIES = 3  # reports without an answer
STALE = 75  # seconds after which somebody who is not heard any more does not call any more
LATE = 600  # seconds in which an answer still completes the QSO
CQ_EVERY = 120  # seconds at the latest, if a signal is free
SHOWN = 60
ORDERS = ("random", "db", "distance", "call")
APARTNESS = 3000  # Hz: at least so far from the usual FT8 frequencies
DIAL = {"160 m": 1836, "80 m": 3567, "40 m": 7056, "30 m": 10131, "20 m": 14090, "17 m": 18095, "15 m": 21091, "12 m": 24911, "10 m": 28091}  # often used by DXpeditions
PLAIN = re.compile(r"[A-Z0-9]{1,2}\d[A-Z]{1,3}")


def base(call):
    return max(call.split("/"), key=len) if call else ""


def even(db):
    """The double message knows only even reports, from -30 to +30."""
    return "%+03d" % max(-30, min(30, 2 * round((db or 0) / 2)))


class Fox:
    def __init__(self, call="", grid="", distance=lambda grid: None):
        self.call, self.grid, self.distance = call, grid, distance
        self.callers, self.queue, self.work, self.late, self.done = {}, [], [], {}, {}
        self.times, self._cq = [], 0.0

    # -- what comes in ----------------------------------------------------------

    def hear(self, line, now=None):
        """A decoded line that is meant for us."""
        now = time.time() if now is None else now
        key = base(line["de"])
        entry = next((w for w in self.work if base(w["call"]) == key), None)
        if line["kind"] == "grid":
            if line["hz"] < CALLERS:
                return
            if entry and entry["stage"] == "report":
                return  # has not heard us yet and calls again
            self.callers[key] = {"call": line["de"], "db": line["db"], "hz": line["hz"], "grid": line["grid"] or self.callers.get(key, {}).get("grid", ""),
                                 "country": line["country"], "code": line["code"], "time": now, "km": self.distance(line["grid"]) if line["grid"] else None}
        elif line["kind"] == "roger":
            if not entry:
                entry = self.late.pop(key, None)  # given up, or logged already but he has not heard our RR73
                if not entry or now - entry["last"] > LATE:
                    return
                self.work.append(entry)
            entry.update(stage="rr73", got=line["report"], last=now)
            self.callers.pop(key, None)

    def waiting(self, now=None):
        """Who calls at the moment."""
        now = time.time() if now is None else now
        self.callers = {k: c for k, c in self.callers.items() if now - c["time"] <= STALE or k in self.queue}
        return self.callers

    # -- the operator -------------------------------------------------------------

    def want(self, call):
        """This one next. Once more: not any more."""
        key = base(call)
        if key in self.queue:
            self.queue.remove(key)
        elif key in self.callers:
            self.queue.append(key)

    def drop(self, call):
        key = base(call)
        self.queue = [k for k in self.queue if k != key]
        self.work = [w for w in self.work if base(w["call"]) != key or w["stage"] == "rr73"]  # who has a report from us gets his RR73

    # -- what goes out --------------------------------------------------------------

    def _order(self, order, max_db, band):
        free = [k for k, c in self.callers.items() if c["db"] <= max_db and (k, band) not in self.done and k not in self.late and not any(base(w["call"]) == k for w in self.work)]
        random.shuffle(free)
        if order == "db":
            free.sort(key=lambda k: -self.callers[k]["db"])
        elif order == "distance":
            free.sort(key=lambda k: -(self.callers[k]["km"] or 0))
        elif order == "call":
            free.sort()
        return free

    def compose(self, slots, order, max_db, auto, band, now=None):
        """The messages for the next transmission: [(text, [entries])], at most so many as there are slots."""
        now = time.time() if now is None else now
        self.waiting(now)
        for entry in [w for w in self.work if w["stage"] == "report" and w["tries"] >= TRIES]:
            self.work.remove(entry)
            self.late[base(entry["call"])] = entry
            self.callers.pop(base(entry["call"]), None)
        self.late = {k: w for k, w in self.late.items() if now - w["last"] <= LATE}
        ends = [w for w in self.work if w["stage"] == "rr73"][:slots]
        reports = [w for w in self.work if w["stage"] == "report"][:slots]
        chosen = [k for k in self.queue if k in self.callers and not any(base(w["call"]) == k for w in self.work)]
        if auto:
            chosen += [k for k in self._order(order, max_db, band) if k not in chosen]
        # A new one only where his report has room: beside an RR73, or on a free signal.
        for key in chosen:
            if len(reports) >= slots:
                break
            caller = self.callers.pop(key)
            entry = {"call": caller["call"], "grid": caller["grid"], "db": caller["db"], "sent": even(caller["db"]), "got": "", "tries": 0, "stage": "report", "began": now, "last": now, "hz": 0,
                     "logged": (key, band) in self.done and now - self.done[(key, band)] < 1800}  # he has only missed our RR73, that is the same QSO
            both = [*ends, *reports, entry]
            if len(self._pack(both)) > slots:
                self.callers[key] = caller
                continue
            self.queue = [k for k in self.queue if k != key]
            self.late.pop(key, None)
            self.work.append(entry)
            reports.append(entry)
        out = self._pack([*ends, *reports])[:slots]
        if len(out) < slots and (not out or now - self._cq >= CQ_EVERY):
            self._cq = now
            out.append((self.cq(), []))
        return out

    def cq(self):
        return "CQ " + self.call if "/" in self.call else ("CQ %s %s" % (self.call, self.grid)).strip()

    def _pack(self, entries):
        """Two and two into one message where that is possible: only with plain callsigns."""
        me = "<%s>" % self.call if "/" in self.call else self.call
        ends, reports = [w for w in entries if w["stage"] == "rr73"], [w for w in entries if w["stage"] == "report"]
        partners, out = [w for w in reports if PLAIN.fullmatch(w["call"])], []
        for w in ends:
            if partners and PLAIN.fullmatch(w["call"]):
                other = partners.pop(0)
                reports.remove(other)
                out.append(("%s RR73; %s <%s> %s" % (w["call"], other["call"], self.call, other["sent"]), [w, other]))
            else:
                out.append(("%s %s RR73" % (self.his(w["call"]), me), [w]))
        return out + [("%s %s %s" % (self.his(w["call"]), me, w["sent"]), [w]) for w in reports]

    @staticmethod
    def his(call):
        """A longer callsign goes out as a short code; its owner recognizes it."""
        return call if PLAIN.fullmatch(call) or re.fullmatch(r"[A-Z0-9]{3,6}/[PR]", call) else "<%s>" % call

    def sent(self, messages, band, now=None):
        """These have been on the air completely. Returns the QSOs that are finished and belong into the log."""
        now, finished = time.time() if now is None else now, []
        for number, (_, entries) in enumerate(messages):
            for w in entries:
                w["last"], w["hz"] = now, LOW + APART * number
                if w["stage"] == "report":
                    w["tries"] += 1
                    continue
                self.work = [other for other in self.work if other is not w]
                self.late[base(w["call"])] = w
                if not w["logged"]:
                    w["logged"] = True
                    self.done[(base(w["call"]), band)] = now
                    self.times.append(now)
                    finished.append(w)
        return finished

    # -- for the page -----------------------------------------------------------------

    def rate(self, now=None):
        """QSOs in an hour, from the last ten minutes."""
        now = time.time() if now is None else now
        self.times = [t for t in self.times if now - t < 3600]
        recent = [t for t in self.times if now - t <= 600]
        return round(len(recent) * 3600 / max(120, min(600, now - self.times[0]))) if recent else 0

    def show(self, order, band, now=None):
        rows = [{**c, "wanted": k in self.queue, "done": (k, band) in self.done} for k, c in self.waiting(now).items()]
        rows.sort(key={"db": lambda c: -c["db"], "distance": lambda c: -(c["km"] or 0)}.get(order, lambda c: c["call"]))
        rows.sort(key=lambda c: (self.queue.index(base(c["call"])) if c["wanted"] else len(self.queue), c["done"]))
        work = [{k: w[k] for k in ("call", "grid", "sent", "got", "tries", "stage", "hz")} for w in self.work]
        return {"callers": [{k: v for k, v in c.items() if k != "time"} for c in rows[:SHOWN]], "calling": len(rows), "work": work, "rate": self.rate(now), "count": len(self.done)}
