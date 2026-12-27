"""Sends mail through the SMTP server of the operator, always encrypted, and keeps the codes for new passwords."""

import json
import logging
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

log = logging.getLogger("easyrig")
LANG = Path(__file__).parent / "static" / "lang"
VALID = 30 * 60  # seconds
AGAIN = 120  # at most one mail per user in this time
TRIES = 5


class MailError(Exception):
    """The reason is a word that the page translates: login, network, cert or refused."""


def is_address(text):
    return bool(re.fullmatch(r"[^@\s<>,;:\"()\\]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z0-9-]{2,63}", text))


def text(lang, key):
    """The texts are kept with those of the page."""
    path = LANG / (lang + ".js")
    if not re.fullmatch(r"[a-z]{2}", lang) or not path.exists():
        path = LANG / "en.js"
    line = next(x for x in path.read_text("utf-8").splitlines() if x.startswith("  %s: " % key))
    return json.loads(line.split(": ", 1)[1].rstrip(","))


def check_settings(raw, old):
    host, sender = str(raw.get("host") or "").strip(), str(raw.get("sender") or "").strip()
    if not host:
        return {"host": "", "port": 465, "security": "tls", "user": "", "password": "", "sender": ""}
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise ValueError("invalid")
    if not is_address(sender):
        raise ValueError("email")
    port, user = int(raw.get("port") or 0), str(raw.get("user") or "").strip()[:200]
    if not 0 < port < 65536:
        raise ValueError("invalid")
    # A stored password only goes to the server it was entered for.
    same = (host, user) == (old["host"], old["user"])
    return {"host": host, "port": port, "security": "starttls" if raw.get("security") == "starttls" else "tls", "user": user,
            "password": str(raw.get("password") or "")[:200] or (old["password"] if same else ""), "sender": sender}


def send(conf, to, subject, body):
    """Blocking, so call it in a thread."""
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = "EasyRIG <%s>" % conf["sender"], to, subject
    message["Date"], message["Message-ID"] = formatdate(), make_msgid(domain=conf["sender"].split("@")[1])
    message.set_content(body)
    context = ssl.create_default_context()
    try:
        if conf["security"] == "tls":
            server = smtplib.SMTP_SSL(conf["host"], conf["port"], timeout=20, context=context)
        else:
            server = smtplib.SMTP(conf["host"], conf["port"], timeout=20)
        with server:
            if conf["security"] == "starttls":
                server.starttls(context=context)
            if conf["user"]:
                server.login(conf["user"], conf["password"])
            server.send_message(message)
    except ssl.SSLCertVerificationError:
        raise MailError("cert") from None
    except smtplib.SMTPAuthenticationError:
        raise MailError("login") from None
    except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError):
        raise MailError("network") from None
    except smtplib.SMTPException as err:
        log.warning("mail: %s", err)
        raise MailError("refused") from None
    except OSError:
        raise MailError("network") from None


class Codes:
    """One code per user, only in memory: valid for half an hour and for a few tries."""

    def __init__(self, clock=time.monotonic):
        self.clock, self._codes, self._sent = clock, {}, {}

    def create(self, user):
        """Returns None if a mail has just gone out."""
        now = self.clock()
        if user in self._sent and now - self._sent[user] < AGAIN:
            return None
        self._sent[user] = now
        self._codes[user] = ["%08d" % secrets.randbelow(100_000_000), now + VALID, TRIES]
        return self._codes[user][0]

    def right(self, user, code):
        entry = self._codes.get(user)
        if not entry or entry[1] < self.clock():
            return False
        if secrets.compare_digest(entry[0].encode(), str(code).encode()):
            return True
        entry[2] -= 1
        if entry[2] <= 0:
            del self._codes[user]
        return False

    def drop(self, user):
        self._codes.pop(user, None)
