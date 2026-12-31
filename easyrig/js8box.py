"""The mailbox of JS8: what others have left for us with MSG, and what we keep for others until they fetch it.

It works as in JS8Call: "MSG TO:CALL TEXT" leaves a message here, "QUERY MSGS" asks whether there is one, "QUERY MSG 7" fetches it.
"""

import json
import logging
import time

from . import files

log = logging.getLogger("easyrig.js8")
MOST, MOST_OF_ONE, LONG = 200, 20, 300
TWICE = 600  # seconds in which the same message once more is the same message


def base(call):
    return max(call.split("/"), key=len) if call else ""


class Box:
    def __init__(self, path=None):
        self.path, self.rows, self.changes = path, [], 1
        if path:
            try:
                found = json.loads(path.read_text("utf-8"))
                self.rows = [r for r in found if isinstance(r, dict) and {"id", "kind", "de", "to", "text", "via", "time", "new"} <= r.keys()][-MOST:]
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError) as err:
                log.warning("mailbox: %s", err)

    def _save(self):
        self.changes += 1
        if self.path:
            try:
                files.write(self.path, json.dumps(self.rows, ensure_ascii=False))
            except OSError as err:
                log.error("mailbox: %s", err)

    def put(self, kind, de, to, text, via=""):
        """kind: "in" for us, "held" for somebody else. False if there is no room."""
        now, text = int(time.time()), text.strip()[:LONG]
        if not text:
            return False
        if any((r["kind"], r["de"], r["to"], r["text"]) == (kind, de, to, text) and now - r["time"] < TWICE for r in self.rows):
            return True
        same = [r for r in self.rows if r["kind"] == kind]
        if kind == "held" and sum(r["de"] == de and r["new"] for r in same) >= MOST_OF_ONE:
            return False
        if len(same) >= MOST:
            old = next((r for r in same if not r["new"]), None)
            if not old:
                return False  # what waits is never thrown away for something newer
            self.rows.remove(old)
        self.rows.append({"id": max((r["id"] for r in self.rows), default=0) + 1, "kind": kind, "de": de, "to": to, "text": text, "via": via, "time": now, "new": True})
        self._save()
        return True

    def waiting(self, call):
        """What is kept for this station and has not been fetched."""
        return [r for r in self.rows if r["kind"] == "held" and r["new"] and base(r["to"]) == base(call)]

    def done(self, number):
        """Read, or fetched."""
        for r in self.rows:
            if r["id"] == number and r["new"]:
                r["new"] = False
                self._save()

    def remove(self, number):
        self.rows = [r for r in self.rows if r["id"] != number]
        self._save()
