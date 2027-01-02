"""Passwords, sessions, and a brake on guessing."""

import hashlib
import hmac
import secrets
import time

COOKIE = "easyrig_session"
SESSION_SECONDS = 24 * 3600
REMEMBER_SECONDS = 365 * 24 * 3600
PROVED_SECONDS = 7 * 24 * 3600  # with the second step: then the code is asked for again
ADMIN = "admin"
ITERATIONS = 310_000
MIN_LENGTH = 10


def hash_password(password, salt=None, iterations=ITERATIONS):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return {"salt": salt, "iterations": iterations, "hash": digest.hex()}


def check_password(password, stored):
    if not stored or not stored.get("hash"):  # a user from an imported file may have none yet
        return False
    test = hash_password(password, stored["salt"], stored["iterations"])
    return hmac.compare_digest(test["hash"], stored["hash"])


class Sessions:
    """Who is logged in. Only a hash of each token is kept.

    Normal ones end with the browser, or a day after the last use. Remembered ones are stored in
    the settings, so they survive a restart of EasyRIG.
    """

    def __init__(self, config):
        self.config, self._live = config, {}
        for kept in config["remembered"].values():
            if kept.get("proved"):  # an earlier version gave them a month
                kept["until"] = min(kept["until"], int(time.time() + PROVED_SECONDS))

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self, user, remember=False, proved=False, seconds=REMEMBER_SECONDS):
        """proved: with the second step"""
        now, token = time.time(), secrets.token_urlsafe(32)
        self._live = {k: v for k, v in self._live.items() if v[1] > now}
        if remember:
            kept = {k: v for k, v in self.config["remembered"].items() if v["until"] > now}
            kept[self._key(token)] = {"user": user, "until": int(now + seconds), **({"proved": True} if proved else {})}
            self.config["remembered"] = kept
            self.config.save()
        else:
            self._live[self._key(token)] = [user, now + SESSION_SECONDS, proved]
        return token

    def proved(self, token):
        """Has the second step been done for it?"""
        key = self._key(token or "")
        kept, live = self.config["remembered"].get(key), self._live.get(key)
        return bool(kept.get("proved") if kept else live and live[2])

    def prove(self, token):
        key = self._key(token)
        if key in self.config["remembered"]:
            kept = self.config["remembered"][key]
            kept.update(proved=True, until=min(kept["until"], int(time.time() + PROVED_SECONDS)))
        elif key in self._live:
            self._live[key][2] = True

    def user(self, token):
        """The user of this token or None; using it keeps it alive."""
        if not token:
            return None
        key, now = self._key(token), time.time()
        kept = self.config["remembered"].get(key)
        if kept:
            return kept["user"] if kept["until"] > now else None
        live = self._live.get(key)
        if not live or live[1] < now:
            return None
        live[1] = now + SESSION_SECONDS
        return live[0]

    def drop(self, token):
        if token:
            self._drop(lambda key, user: key == self._key(token))

    def drop_user(self, user):
        self._drop(lambda key, who: who == user)

    def _drop(self, gone):
        self._live = {k: v for k, v in self._live.items() if not gone(k, v[0])}
        kept = {k: v for k, v in self.config["remembered"].items() if not gone(k, v["user"])}
        if kept != self.config["remembered"]:
            self.config["remembered"] = kept
            self.config.save()


class Throttle:
    """After five wrong tries an address waits; the wait doubles up to five minutes."""

    def __init__(self, free=5, longest=300):
        self.free, self.longest, self._seen = free, longest, {}

    def wait(self, who):
        _, until = self._seen.get(who, (0, 0))
        return max(0, int(until - time.time() + 0.999))

    def failed(self, who):
        if len(self._seen) > 1000:
            now = time.time()
            self._seen = {k: v for k, v in self._seen.items() if v[1] > now}
        count = self._seen.get(who, (0, 0))[0] + 1
        pause = min(self.longest, 2 ** (count - self.free + 1)) if count >= self.free else 0
        self._seen[who] = (count, time.time() + pause)

    def ok(self, who):
        self._seen.pop(who, None)
