"""What somebody is just writing, a QSO or a message, so that it is still there after a power failure. For each user his own."""

import json
import re
import time

from . import files

QSO = ("call", "name", "qth", "locator", "comment", "rst_sent", "rst_rcvd", "khz", "mode", "iota", "bota", "pota", "sota", "tota", "wwff")
MAIL = {"to": 1000, "cc": 1000, "subject": 200, "text": 200_000, "level": 1, "profile": 20}


def check(kind, raw):
    """Empty: there is nothing unfinished any more."""
    data = raw.get("data") or {}
    if not isinstance(data, dict):
        raise ValueError("invalid")
    limits = MAIL if kind == "mail" else dict.fromkeys(QSO, 300)
    clean = {k: str(data[k])[:most] for k, most in limits.items() if data.get(k)}
    page = str(raw.get("page") or "")
    if not re.fullmatch(r"[0-9a-z]{0,40}", page):
        raise ValueError("invalid")
    return {"data": clean, "page": page, "time": int(time.time())}


class Drafts:
    def __init__(self, folder):
        self.path = folder / "drafts.json"

    def load(self):
        try:
            found = json.loads(self.path.read_text("utf-8"))
            return {k: v for k, v in found.items() if k in ("qso", "mail") and isinstance(v, dict) and v.get("data")}
        except (OSError, ValueError, AttributeError):
            return {}

    def save(self, kind, entry):
        now = self.load()
        if entry["data"]:
            now[kind] = entry
        elif kind not in now:
            return
        else:
            del now[kind]
        files.write(self.path, json.dumps(now, ensure_ascii=False))
