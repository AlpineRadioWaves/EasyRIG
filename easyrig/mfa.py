"""The second step of a login: a code from an app on the phone (TOTP, RFC 6238), or one of the spare codes.

Everything stays on this computer, no service is asked. In the local network there is never a second step, so nobody can lock
himself out for good.
"""

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from urllib.parse import quote

STEP, SPARE = 30, 10  # seconds that a code lasts, and the number of spare codes
TICKET = 7 * 86400  # so long somebody has time to use the code of the administrator
REMEMBER = 30 * 86400  # so long a browser from outside stays logged in
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # nothing that looks like something else


def clean(code):
    return re.sub(r"[\s-]", "", str(code or "")).lower()


def _hash(code):
    return hashlib.sha256(code.encode()).hexdigest()  # long enough by chance, no need to slow it down


def _word():
    return "".join(secrets.choice(LETTERS) for _ in range(10))


def show(code):
    return code[:5] + "-" + code[5:]


def secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def at(key, step):
    digest = hmac.new(base64.b32decode(key), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    return "%06d" % ((int.from_bytes(digest[start:start + 4], "big") & 0x7FFFFFFF) % 1_000_000)


def address(key, user, station):
    """What the QR code says to the app."""
    name = " ".join(filter(None, ("EasyRIG", station if station != user else "")))
    return "otpauth://totp/%s:%s?secret=%s&issuer=%s" % (quote(name), quote(user, safe=""), key, quote(name))


def match(key, code, last=0, now=None):
    """The step of this code, or 0. Each code counts once, and a clock may be half a minute wrong."""
    step = int((time.time() if now is None else now) // STEP)
    if not re.fullmatch(r"\d{6}", code):
        return 0
    return next((s for s in (step, step - 1, step + 1) if s > last and hmac.compare_digest(at(key, s), code)), 0)


def begin(stored, key, step):
    """Switch it on for this user. Returns the spare codes, which are only shown this once."""
    codes = [_word() for _ in range(SPARE)]
    stored["mfa"] = {"secret": key, "last": step, "spare": [_hash(c) for c in codes], "since": int(time.time())}
    stored.pop("ticket", None)
    return [show(c) for c in codes]


def spares(stored):
    codes = [_word() for _ in range(SPARE)]
    stored["mfa"]["spare"] = [_hash(c) for c in codes]
    return [show(c) for c in codes]


def ticket(stored):
    """From the administrator for somebody who cannot set it up in the local network: counts once instead of the app."""
    code = _word()
    stored["ticket"] = {"hash": _hash(code), "until": int(time.time() + TICKET)}
    return show(code)


def right(stored, code):
    """Is that one of his codes? Then it is used up."""
    code, mine, pass_ = clean(code), stored.get("mfa"), stored.get("ticket")
    if mine:
        step = match(mine["secret"], code, mine.get("last", 0))
        if step:
            mine["last"] = step
            return True
        found = next((h for h in mine["spare"] if hmac.compare_digest(h, _hash(code))), None)
        if found:
            mine["spare"] = [h for h in mine["spare"] if h != found]
            return True
    if pass_ and hmac.compare_digest(pass_["hash"], _hash(code)):
        del stored["ticket"]
        return pass_["until"] > time.time()
    return False


def info(stored):
    mine = (stored or {}).get("mfa")
    return {"set": bool(mine), "spare": len(mine["spare"]) if mine else 0}
