"""One password, sessions in memory, and a brake on guessing."""

import hashlib
import hmac
import secrets
import time

COOKIE = "easyrig_session"
SESSION_SECONDS = 30 * 24 * 3600
ITERATIONS = 310_000
MIN_LENGTH = 10


def hash_password(password, salt=None, iterations=ITERATIONS):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return {"salt": salt, "iterations": iterations, "hash": digest.hex()}


def check_password(password, stored):
    if not stored:
        return False
    test = hash_password(password, stored["salt"], stored["iterations"])
    return hmac.compare_digest(test["hash"], stored["hash"])


class Sessions:
    def __init__(self):
        self._until = {}

    def create(self):
        now = time.time()
        self._until = {t: u for t, u in self._until.items() if u > now}
        token = secrets.token_urlsafe(32)
        self._until[token] = now + SESSION_SECONDS
        return token

    def valid(self, token):
        return bool(token) and self._until.get(token, 0) > time.time()

    def drop(self, token):
        self._until.pop(token, None)

    def clear(self):
        self._until.clear()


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
