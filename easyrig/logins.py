"""Who was logged in, when and from where. For administrators only, kept for 90 days."""

import hashlib
import logging
import sqlite3
import time

log = logging.getLogger("easyrig.logins")
KEEP = 90 * 86400  # seconds
MOST = 20_000  # entries, whatever somebody tries
GAP = 900  # whoever comes back later than that begins a new visit
STEP = 60  # so often a visit is written


class Logins:
    def __init__(self, folder):
        self._live, self._pruned, self._db = {}, 0, None  # key of the session -> [row, last seen, last written, user]
        path = folder / "logins.sqlite3"
        try:
            self._open(path)
        except sqlite3.Error as err:
            log.warning("list of logins: %s", err)
            try:  # it is only a list, nobody must be kept out because of it
                path.unlink(missing_ok=True)
                self._open(path)
            except (sqlite3.Error, OSError):
                self._db = None

    def _open(self, path):
        self._db = db = sqlite3.connect(path, timeout=5, check_same_thread=False, isolation_level=None)
        path.chmod(0o600)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("CREATE TABLE IF NOT EXISTS logins (id INTEGER PRIMARY KEY, session TEXT, user TEXT, begun INTEGER, last INTEGER, open INTEGER, place TEXT, address TEXT, failed TEXT)")
        db.execute("CREATE INDEX IF NOT EXISTS by_session ON logins (session, last)")

    def _do(self, sql, *values):
        """A full or broken disk must not disturb the operation."""
        if not self._db:
            return None
        try:
            return self._db.execute(sql, values)
        except sqlite3.Error as err:
            log.warning("list of logins: %s", err)
            return None

    def _prune(self, now):
        if now - self._pruned > 3600:
            self._pruned = now
            self._do("DELETE FROM logins WHERE last < ?", int(now - KEEP))
            self._do("DELETE FROM logins WHERE id <= (SELECT max(id) FROM logins) - ?", MOST)

    def _add(self, *row):
        done = self._do("INSERT INTO logins (session, user, begun, last, open, place, address, failed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", *row)
        return done.lastrowid if done else 0

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode()).hexdigest()[:24]

    def seen(self, token, user, place="", address=""):
        """This session is in use. Without a place only a visit that is known already goes on."""
        key, now = self._key(token), time.time()
        visit = self._live.get(key)
        if visit and now - visit[1] <= GAP:
            visit[1] = now
            if now - visit[2] >= STEP:
                visit[2] = now
                self._do("UPDATE logins SET last = ? WHERE id = ?", int(now), visit[0])
            return
        if not place:
            return
        self._prune(now)
        self._live = {k: v for k, v in self._live.items() if now - v[1] <= GAP}
        found = self._do("SELECT id FROM logins WHERE session = ? AND open = 1 AND last >= ? ORDER BY id DESC LIMIT 1", key, int(now - GAP))  # before a restart
        row = found.fetchone() if found else None
        number = row[0] if row else self._add(key, user, int(now), int(now), 1, place, address or "", "")
        self._live[key] = [number, now, now, user]

    def left(self, token="", user=""):
        """Logged out: this session, or all of this user."""
        now = int(time.time())
        for key, visit in list(self._live.items()):
            if token and key == self._key(token) or user and visit[3] == user:
                self._do("UPDATE logins SET last = ?, open = 0 WHERE id = ?", now, visit[0])
                del self._live[key]

    def rename(self, old, new):
        """The same person under another name."""
        self._do("UPDATE logins SET user = ? WHERE user = ?", new, old)
        for visit in self._live.values():
            if visit[3] == old:
                visit[3] = new

    def failed(self, user, place, address, why="password"):
        """user: '' if there is nobody of that name. What was typed is not kept, it may be a password in the wrong field."""
        now = int(time.time())
        self._prune(now)
        self._add("", user, now, now, 0, place, address or "", why)

    def list(self, user="", failed=False, most=300):
        """The latest first. now: is still there."""
        live = {v[0]: v[1] for v in self._live.values() if time.time() - v[1] < 90}
        self._prune(time.time())
        found = self._do("SELECT id, user, begun, last, place, address, failed FROM logins WHERE (? = '' OR user = ?) AND (? = 0 OR failed != '') ORDER BY id DESC LIMIT ?", user, user, int(failed), most)
        rows = [{"user": r[1], "begun": r[2], "last": int(live.get(r[0], r[3])), "now": r[0] in live, "place": r[4], "address": r[5], "failed": r[6]} for r in (found or ())]
        names = self._do("SELECT DISTINCT user FROM logins WHERE user != ''")
        return {"rows": rows, "users": sorted((r[0] for r in names or ()), key=str.casefold), "days": KEEP // 86400}

    def latest(self):
        """When each user was here last; None: he is here now."""
        found = {r[0]: r[1] for r in self._do("SELECT user, max(last) FROM logins WHERE user != '' AND failed = '' GROUP BY user") or ()}
        found.update({v[3]: None for v in self._live.values() if time.time() - v[1] < 90})
        return found

    def close(self):
        now = time.time()
        for visit in self._live.values():
            self._do("UPDATE logins SET last = ? WHERE id = ?", int(min(now, visit[1])), visit[0])
        if self._db:
            self._db.close()
            self._db = None
