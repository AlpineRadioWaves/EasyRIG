"""Sets of settings kept on this computer, for example one for home and one for the station of a friend.

A set holds what belongs to the station, with all passwords, readable only for EasyRIG like the settings themselves. The users with
their logins and own settings are not part of it: whoever loads an old set must not bring back old passwords.
"""

import json
import os
import re
import secrets
import tempfile
import time

from . import export

MOST = 30
LAST = "before"  # what was in use before the last set was loaded


class Sets:
    def __init__(self, config):
        self.config, self.dir = config, config.dir / "sets"

    def _path(self, which):
        if not re.fullmatch(r"s[0-9a-f]{8}|" + LAST, str(which)):
            raise KeyError(which)
        return self.dir / (which + ".json")

    def _read(self, path):
        try:
            found = json.loads(path.read_text("utf-8"))
            return found if isinstance(found["name"], str) and isinstance(found["settings"], dict) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write(self, which, data):
        self.dir.mkdir(mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".set-")  # only readable for EasyRIG
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path(which))
        except BaseException:
            os.unlink(tmp)
            raise

    def list(self):
        """What the page shows, without anything secret."""
        found = []
        for path in self.dir.glob("*.json") if self.dir.exists() else ():
            one = self._read(path)
            if not one or not (path.stem == LAST or re.fullmatch(r"s[0-9a-f]{8}", path.stem)):
                continue
            station = one["settings"].get("station") or {}
            of = lambda part, key: str((station.get(part) or {}).get(key) or "")
            found.append({"id": path.stem, "name": one["name"], "saved": one.get("saved", 0), "call": of("station", "call"), "locator": of("station", "locator"), "rig": of("rig", "name")})
        found.sort(key=lambda s: (s["id"] == LAST, s["name"].casefold()))
        return {"sets": found, "active": self.config.data.get("set", "")}

    def save(self, name, which=""):
        """The settings as they are now, as a new set or over an old one."""
        name = " ".join(str(name or "").split())[:40]
        known = [s for s in self.list()["sets"] if s["id"] != LAST]
        if which:
            name = next(s["name"] for s in known if s["id"] == which)
        elif not name:
            raise ValueError("set_name")
        elif any(s["name"].casefold() == name.casefold() for s in known):
            raise ValueError("set_twice")
        elif len(known) >= MOST:
            raise ValueError("set_many")
        which = which or "s" + secrets.token_hex(4)
        self._write(which, self._now(name))
        self.config["set"] = which
        self.config.save()

    def _now(self, name):
        return {"name": name, "saved": int(time.time()), "settings": export.collect(self.config, True)}

    def keep_last(self):
        self._write(LAST, self._now(""))

    def delete(self, which):
        self._path(which).unlink()
        if self.config.data.get("set") == which:
            self.config["set"] = ""
            self.config.save()

    def open(self, which):
        """The settings of a set in the form of an exported file, without users."""
        one = self._read(self._path(which))
        if not one:
            raise KeyError(which)
        raw = one["settings"]
        raw["users"] = {}
        club = (raw.get("station") or {}).get("club")
        if isinstance(club, dict):
            club["users"] = []
        return raw
