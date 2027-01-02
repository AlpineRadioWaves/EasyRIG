"""Sends mail through the SMTP server of the operator, always encrypted, and keeps the codes for new passwords."""

import base64
import json
import logging
import re
import secrets
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

log = logging.getLogger("easyrig")
LANG = Path(__file__).parent / "static" / "lang"
VALID = 30 * 60  # seconds
WAIT = 10  # seconds for each address of the server
AGAIN = 120  # at most one mail per user in this time
TRIES = 5


class MailError(Exception):
    """The reason is a word that the page translates, see _once. detail: what the server or the system said."""

    def __init__(self, word, detail=""):
        super().__init__(word)
        self.detail = detail


def is_address(text):
    return bool(re.fullmatch(r"[^@\s<>,;:\"()\\]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z0-9-]{2,63}", text))


def text(lang, key):
    """The texts are kept with those of the page."""
    path = LANG / (lang + ".js")
    if not re.fullmatch(r"[a-z]{2}", lang) or not path.exists():
        path = LANG / "en.js"
    line = next(x for x in path.read_text("utf-8").splitlines() if x.startswith("  %s: " % key))
    return json.loads(line.split(": ", 1)[1].rstrip(","))


def server_name(host):
    """GMX has a single name for its server, whatever people try."""
    found = re.fullmatch(r"(?:smtp|mail)\.gmx\.(\w+)", host.lower())
    return host if not found else "mail.gmx.com" if found[1] in ("com", "us") else "mail.gmx.net"


def provider(host):
    """Providers that refuse even the right password until something is switched on in the account."""
    host = "." + host.lower()
    if re.search(r"\.(gmx\.\w+|web\.de)$", host):
        return "gmx"
    return "google" if host.endswith((".gmail.com", ".googlemail.com")) else ""


def check_settings(raw, old):
    host, sender = str(raw.get("host") or "").strip(), str(raw.get("sender") or "").strip()
    if not host:
        return {"host": "", "port": 465, "security": "tls", "user": "", "password": "", "sender": ""}
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise ValueError("invalid")
    host, known = server_name(host), provider(host)
    if not is_address(sender):
        raise ValueError("email")
    port, user = int(raw.get("port") or 0), str(raw.get("user") or "").strip()[:200]
    if not 0 < port < 65536:
        raise ValueError("invalid")
    user = user or (sender if known else "")
    password = str(raw.get("password") or "")[:200]
    if known == "google" and re.fullmatch(r"\s*(?:[a-z]{4}\s*){4}", password):
        password = re.sub(r"\s", "", password)  # an app password is shown in four groups
    # A stored password only goes to the server it was entered for.
    same = (host, user) == (server_name(old["host"]), old["user"])
    return {"host": host, "port": port, "security": "starttls" if raw.get("security") == "starttls" else "tls", "user": user,
            "password": password or (old["password"] if same else ""), "sender": sender}


def _login(server, user, password):
    """Like smtplib, but in UTF-8 and with a single attempt: many servers hang up after a wrong password, and a second
    attempt would then hide their answer."""
    server.ehlo_or_helo_if_needed()
    kinds = server.esmtp_features.get("auth", "").upper().split()
    if not {"PLAIN", "LOGIN"} & set(kinds):
        return server.login(user, password)
    code64 = lambda text: base64.b64encode(text.encode("utf-8")).decode("ascii")
    try:
        if "PLAIN" in kinds:
            code, said = server.docmd("AUTH", "PLAIN " + code64("\0%s\0%s" % (user, password)))
        else:
            code, said = server.docmd("AUTH", "LOGIN " + code64(user))
            if code == 334:
                code, said = server.docmd(code64(password))
    except smtplib.SMTPServerDisconnected as err:
        raise MailError("login", str(err)) from None
    if code not in (235, 503):
        raise smtplib.SMTPAuthenticationError(code, said)


def _once(conf, message):
    """One attempt. Words of MailError: dns, port, silent, tls, closed (no conversation came about), login, cert, refused."""
    context, talking = ssl.create_default_context(), False
    try:
        if conf["security"] == "tls":
            server = smtplib.SMTP_SSL(conf["host"], conf["port"], timeout=WAIT, context=context, local_hostname="localhost")
        else:
            server = smtplib.SMTP(conf["host"], conf["port"], timeout=WAIT, local_hostname="localhost")
        try:
            # The name of a Raspberry Pi means nothing outside, so say the address, as mail programs do.
            own = server.sock.getsockname()[0]
            server.local_hostname = "[IPv6:%s]" % own.split("%")[0] if ":" in own else "[%s]" % own
            if conf["security"] == "starttls":
                server.starttls(context=context)
            talking = True  # encrypted from here on
            server.sock.settimeout(30)
            if conf["user"]:
                _login(server, conf["user"], conf["password"])
            server.send_message(message)
        finally:
            try:  # how the server says goodbye does not matter, the mail is sent or the reason is known
                server.sock and server.sock.settimeout(3)
                server.quit()
            except (OSError, smtplib.SMTPException):
                server.close()
    except ssl.SSLCertVerificationError as err:
        raise MailError("cert", err.verify_message) from None
    except smtplib.SMTPAuthenticationError as err:
        raise MailError("login", _said(err)) from None
    except smtplib.SMTPNotSupportedError as err:
        raise MailError("refused" if talking else "tls", str(err)) from None  # without STARTTLS nothing is sent
    except smtplib.SMTPServerDisconnected as err:
        raise MailError("closed" if talking else "tls", str(err)) from None
    except smtplib.SMTPException as err:
        raise MailError("refused", _said(err)) from None
    except UnicodeEncodeError:
        raise MailError("login", "ASCII") from None
    except socket.gaierror as err:
        raise MailError("dns", str(err.strerror or "")) from None
    except ssl.SSLError as err:
        raise MailError("tls", str(err.reason or "")) from None
    except (TimeoutError, socket.timeout):
        raise MailError("closed" if talking else "silent") from None
    except ConnectionRefusedError:
        raise MailError("port") from None
    except OSError as err:
        raise MailError("closed" if talking else "network", str(err.strerror or "")) from None


def _said(err):
    """What the server has answered."""
    if isinstance(err, smtplib.SMTPRecipientsRefused):
        code, text = next(iter(err.recipients.values()))
    else:
        code, text = getattr(err, "smtp_code", ""), getattr(err, "smtp_error", str(err))
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return " ".join(("%s %s" % (code, text)).split())[:200]


def ways(conf):
    """What was entered, then the usual ways. All of them are encrypted."""
    return list(dict.fromkeys(((conf["security"], conf["port"]), ("starttls" if conf["security"] == "tls" else "tls", conf["port"]), ("tls", 465), ("starttls", 587))))


def send(conf, to, subject, body, search=False, files=()):
    """Blocking, so call it in a thread. search: try the usual ports, too. files: (name, bytes). Returns the settings that have worked."""
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = "EasyRIG <%s>" % conf["sender"], to, subject
    message["Date"], message["Message-ID"] = formatdate(), make_msgid(domain=conf["sender"].split("@")[1])
    message.set_content(body)
    for name, data in files:
        kind, sub = ("image", "png") if name.endswith(".png") else ("application", "zip" if name.endswith(".zip") else "octet-stream")
        message.add_attachment(data, maintype=kind, subtype=sub, filename=name)
    first = None
    for security, port in ways(conf) if search else ways(conf)[:1]:
        now = {**conf, "security": security, "port": port}
        try:
            _once(now, message)
            return now
        except MailError as err:
            log.warning("mail: %s:%d %s: %s %s", conf["host"], port, security, err, err.detail)
            if str(err) in ("cert", "login", "refused", "closed", "dns"):
                raise  # this is the right door, but something else is wrong
            first = first or err
            if str(err) == "silent" and str(first) != "silent":
                first = err
    raise first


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
