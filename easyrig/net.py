"""An amateur radio net, led by this station: who has checked in, who is on, and in the end one QSO with each of them.

Every step is on the disk at once, so a net goes on after a power failure. For each user his own.
"""

import json
import re
import time

from . import files

FIELDS = {"name": 60, "qth": 60, "locator": 8, "sent": 6, "rcvd": 6, "comment": 160}
MOST, NAMES = 300, 12  # stations in a net, names of nets to choose from


class NetError(ValueError):
    pass


def text(value, most):
    return " ".join(str(value or "").split())[:most]


def waiting(net):
    """Who has not been on in this round, in the order they are called. Those put off come last."""
    left = [r for r in net["rows"] if not r["gone"] and net["round"] not in r["done"]]
    return sorted(left, key=lambda r: r["later"])


def advance(net, keep=True):
    """Somebody has to be on as long as there is anybody left."""
    left = waiting(net)
    if not (keep and any(r["id"] == net["at"] for r in left)):
        net["at"] = left[0]["id"] if left else None


class Net:
    def __init__(self, folder):
        self.path = folder / "net.json"

    def load(self):
        try:
            found = json.loads(self.path.read_text("utf-8"))
            return {"net": found.get("net"), "names": list(found.get("names") or [])}
        except (OSError, ValueError, AttributeError):
            return {"net": None, "names": []}

    def show(self):
        now = self.load()
        if now["net"]:
            now["net"]["then"] = next((r["id"] for r in waiting(now["net"]) if r["id"] != now["net"]["at"]), None)
        return now

    def _save(self, now):
        files.write(self.path, json.dumps(now, ensure_ascii=False))

    def start(self, name, log):
        now, name = self.load(), text(name, 40)
        if now["net"]:
            raise NetError("net_runs")
        if not name:
            raise NetError("net_name")
        now["names"] = [name, *(n for n in now["names"] if n != name)][:NAMES]
        now["net"] = {"name": name, "log": log, "began": int(time.time()), "round": 1, "at": None, "count": 0, "rows": []}
        self._save(now)

    def step(self, action, data, radio=(0, "SSB"), known=lambda call: {}):
        """One click of the operator. radio: frequency and mode of this moment, known: what the log knows about a station."""
        now = self.load()
        net = now["net"]
        if not net:
            raise NetError("net_none")
        row = next((r for r in net["rows"] if r["id"] == data.get("id")), None)
        if action == "in":
            self._check_in(net, data, radio, known)
        elif action == "round":
            if net["round"] >= 99 or not any(not r["gone"] for r in net["rows"]):
                raise NetError("invalid")
            net["round"] += 1
            for r in net["rows"]:
                r["later"] = 0
            advance(net, False)
        elif not row:
            raise NetError("invalid")
        elif action == "done":
            if net["round"] not in row["done"]:
                row["done"].append(net["round"])
            advance(net)
        elif action == "later":
            row["later"] = max(r["later"] for r in net["rows"]) + 1
            advance(net, False)
        elif action == "pick":  # out of turn, or once more
            row["done"] = [n for n in row["done"] if n != net["round"]]
            row["gone"], row["later"], net["at"] = False, 0, row["id"]
        elif action == "gone":
            row["gone"] = not row["gone"]
            advance(net)
        elif action == "move":
            i = net["rows"].index(row)
            j = i - 1 if data.get("up") else i + 1
            if 0 <= j < len(net["rows"]):
                net["rows"][i], net["rows"][j] = net["rows"][j], net["rows"][i]
        elif action == "edit":
            call = self._call(data["call"]) if "call" in data else row["call"]
            if any(r["call"] == call and r is not row for r in net["rows"]):
                raise NetError("net_twice")
            row["call"] = call
            for key, most in FIELDS.items():
                if key in data and not (data.get("fill") and row[key]):  # fill: only what is still empty
                    row[key] = text(data[key], most)
        elif action == "drop":
            net["rows"].remove(row)
            advance(net)
        else:
            raise NetError("invalid")
        self._save(now)

    @staticmethod
    def _call(raw):
        call = str(raw or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9/]{3,20}", call) or not re.search(r"\d", call):
            raise NetError("call")
        return call

    def _check_in(self, net, data, radio, known):
        call = self._call(data.get("call"))
        old = next((r for r in net["rows"] if r["call"] == call), None)
        if old and not old["gone"]:
            raise NetError("net_twice")
        if old:  # he is back
            old["gone"] = False
            return advance(net)
        if len(net["rows"]) >= MOST:
            raise NetError("invalid")
        told = known(call)
        net["count"] += 1
        row = {"id": net["count"], "call": call, "time": int(time.time()), "since": net["round"], "freq": radio[0], "mode": radio[1], "done": [], "later": 0, "gone": False}
        row.update({key: text(data.get(key) or told.get(key), most) for key, most in FIELDS.items()})
        net["rows"].append(row)
        advance(net)

    def qsos(self):
        """One for each station, however many rounds there were."""
        net = self.load()["net"]
        if not net:
            raise NetError("net_none")
        freq = next((r["freq"] for r in net["rows"] if r["freq"]), 0)
        for r in net["rows"]:
            yield {"call": r["call"], "time": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(r["time"])), "freq": r["freq"] or freq, "mode": r["mode"], "name": r["name"], "qth": r["qth"], "locator": r["locator"],
                   "rst_sent": r["sent"], "rst_rcvd": r["rcvd"], "comment": "Net: " + net["name"] + (", " + r["comment"] if r["comment"] else "")}

    def finish(self):
        now = self.load()
        now["net"] = None
        self._save(now)
