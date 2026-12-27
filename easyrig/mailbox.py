"""Winlink mailbox: one file per message in the B2F format, laid out as Pat expects it.

So all mail can be read and written without a connection, and Pat only runs while there is one.
"""

import base64
import email.header
import email.utils
import os
import re
import secrets
import shutil
import tempfile
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

FIXED = ("in", "out", "sent", "drafts", "archive", "trash")
FILTERS = ("today", "files", "urgent")
MID = re.compile(r"[A-Za-z0-9_-]{1,40}")
CALL = r"[A-Z0-9]{3,12}(-[A-Z0-9]{1,2})?"
LEVELS = {"Z": 1, "O": 2, "P": 3}  # Flash, Immediate, Priority; R (Routine) is the usual one
LEVEL = re.compile(r"\s*//WL2K\s+(?:([ZOPR])/)?\s*", re.I)
LARGEST = 120_000  # bytes after compression, a rule of the Winlink servers
DATES = ("%Y/%m/%d %H:%M", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M", "%Y%m%d%H%M%S")
PLAIN = str.maketrans({"„": '"', "“": '"', "”": '"', "‚": "'", "‘": "'", "’": "'", "–": "-", "—": "-", "…": "...", "€": "EUR", "\u00a0": " ", "•": "*"})


class MailError(Exception):
    """str(error) is a word that the page can translate."""


def address(raw):
    """OE1ABC, OE1ABC@winlink.org or somebody@example.org, as Winlink writes it."""
    text = str(raw).strip()
    if text.upper().startswith("SMTP:"):
        text = text[5:]
    if text.lower().endswith("@winlink.org"):
        text = text[:-12]
    if "@" not in text:
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_./-]{1,39}", text.upper()):
            raise MailError("wl_to")
        return text.upper()
    if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", text):
        raise MailError("wl_to")
    return "SMTP:" + text


def addresses(raw):
    return list(dict.fromkeys(address(a) for a in re.split(r"[\s,;]+", str(raw or "")) if a))


def shown(raw):
    return raw[5:] if raw.upper().startswith("SMTP:") else raw


def decoded(data):
    """Text whose character set nobody told us, or told us wrongly."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def word(data):
    """A header field; it may be encoded as in an e-mail."""
    text = decoded(data)
    if "=?" in text:
        try:
            text = "".join(p.decode(c or "latin-1", "replace") if isinstance(p, bytes) else p for p, c in email.header.decode_header(text))
        except (email.header.HeaderParseError, LookupError, ValueError):
            pass
    return " ".join(text.split())


def quoted(text):
    """The other way round: headers are ASCII only."""
    text = " ".join(text.split())
    if text.isascii():
        return text
    try:
        text.encode("latin-1")
        charset = "ISO-8859-1"
    except UnicodeEncodeError:
        charset = "UTF-8"
    words = [""]
    for char in text:
        code = "".join(chr(b) if chr(b).isalnum() and b < 128 else "_" if b == 32 else "=%02X" % b for b in char.encode(charset))
        if len(words[-1]) + len(code) > 75 - len(charset) - 7:
            words.append("")
        words[-1] += code
    # A space between two encoded words is not part of the text, so spaces travel inside of the words.
    return " ".join("=?%s?q?%s?=" % (charset, w) for w in words)


class Message:
    def __init__(self, head=(), body=b"", files=()):
        self.head, self.body, self.files = list(head), body, list(files)  # head: (name, bytes)

    @classmethod
    def parse(cls, data):
        data = data.lstrip(b"\r\n\t ")
        head, _, rest = data.partition(b"\r\n\r\n")
        fields = []
        for line in head.split(b"\r\n"):
            if line[:1] in b" \t" and fields and line:
                fields[-1] = (fields[-1][0], fields[-1][1] + b" " + line.strip())
            elif b":" in line:
                name, value = line.split(b":", 1)
                fields.append((name.decode("latin-1").strip().title(), value.strip()))
        message = cls(fields)
        size = message.number("Body")
        message.body, rest = rest[:size], rest[size + 2:]
        for value in message.all("File"):
            size, _, name = value.partition(b" ")
            size = int(size) if size.isdigit() else 0
            message.files.append((word(name) or "file", rest[:size]))
            rest = rest[size + 2:]
        return message

    def all(self, name):
        return [v for n, v in self.head if n == name]

    def get(self, name):
        return next(iter(self.all(name)), b"")

    def number(self, name):
        value = self.get(name)
        return int(value) if value.isdigit() else 0

    def bytes(self):
        out = b"".join(n.encode("latin-1") + b": " + v + b"\r\n" for n, v in self.head) + b"\r\n" + self.body
        if self.files:
            out += b"\r\n" + b"".join(data + b"\r\n" for _, data in self.files)
        return out

    @property
    def unread(self):
        return self.get("X-Unread") == b"true"

    def mark(self, unread):
        self.head = [f for f in self.head if f[0] != "X-Unread"] + ([("X-Unread", b"true")] if unread else [])

    def time(self):
        text = self.get("Date").decode("latin-1")
        for layout in DATES:
            try:
                return int(datetime.strptime(text, layout).replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                continue
        try:
            return int(email.utils.parsedate_to_datetime(text).timestamp())
        except (TypeError, ValueError, IndexError):
            return 0

    def text(self):
        charset = re.search(rb'charset="?([\w-]+)', self.get("Content-Type"))
        if charset and charset[1].lower() == b"utf-8":
            return self.body.decode("utf-8", "replace").replace("\r\n", "\n")
        return decoded(self.body).replace("\r\n", "\n")

    def subject(self):
        """The subject without the mark for urgent mail, and that mark."""
        text = word(self.get("Subject"))
        found = LEVEL.match(text)
        return (text[found.end():], (found[1] or "R").upper()) if found else (text, "R")

    def summary(self):
        subject, level = self.subject()
        text = self.text()
        return {"time": self.time(), "from": shown(word(self.get("From"))), "to": [shown(word(a)) for a in self.all("To")], "cc": [shown(word(a)) for a in self.all("Cc")],
                "subject": subject, "level": level, "unread": self.unread, "files": len(self.files), "preview": " ".join(text[:400].split())[:120]}

    def content(self):
        return {**self.summary(), "text": self.text(), "files": [{"name": n, "size": len(d)} for n, d in self.files]}


def new_mid():
    return base64.b32encode(secrets.token_bytes(10)).decode()[:12]


def compose(call, to, cc, subject, text, level="R", files=(), draft=False, kind="Private", now=None):
    """A new message, checked by the rules of Winlink unless it is only a draft."""
    if draft:
        def kept(raw):
            return [a for a in re.split(r"[\s,;]+", str(raw or "").translate(PLAIN)) if a.isascii()][:50]
        to, cc = kept(to), kept(cc)
    else:
        to, cc = addresses(to), addresses(cc)
        if not to:
            raise MailError("wl_to")
        if not str(subject).strip():
            raise MailError("wl_subject")
        if not str(text).strip():
            raise MailError("wl_text")
    subject = " ".join(str(subject).translate(PLAIN).split())[:100]
    if level in LEVELS:
        subject = "//WL2K %s/ %s" % (level, subject)
    text = re.sub(r"\r\n|\r|\n", "\r\n", str(text)).rstrip() + "\r\n"
    try:
        charset, body = "ISO-8859-1", text.translate(PLAIN).encode("latin-1")
    except UnicodeEncodeError:
        charset, body = "utf-8", text.encode()
    head = quoted(subject)
    if len(head) > 128 and not draft:
        raise MailError("wl_long")
    fields = [("Mid", new_mid()), ("Body", str(len(body))), ("Content-Transfer-Encoding", "8bit"), ("Content-Type", "text/plain; charset=" + charset),
              ("Date", datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).strftime(DATES[0])), ("From", call), ("Mbo", call), ("Subject", head)]
    fields += [("To", a) for a in to] + [("Cc", a) for a in cc] + [("Type", kind)]
    clean = []
    for name, data in files:
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name)).strip()[-60:] or "file"
        clean.append((name, data))
        fields.append(("File", "%d %s" % (len(data), quoted(name))))
    message = Message([(n, v.encode("ascii", "replace")) for n, v in fields], body, clean)
    if not draft and len(zlib.compress(message.bytes(), 9)) > LARGEST:
        raise MailError("wl_big")
    return message


def position(call, lat, lon, comment, now=None):
    """The message to QTH that shows a station on the map of Winlink."""
    def part(value, digits, signs):
        minutes = round(abs(value) * 60, 4)
        return "%0*d-%07.4f%s" % (digits, minutes // 60, minutes % 60, signs[value < 0])
    lines = ["DATE: " + datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).strftime(DATES[0]), "LATITUDE: " + part(lat, 2, "NS"), "LONGITUDE: " + part(lon, 3, "EW")]
    comment = " ".join(str(comment or "").translate(PLAIN).split())[:80]
    return compose(call, "QTH", "", "POSITION REPORT", "\n".join(lines + (["COMMENT: " + comment] if comment else [])), kind="Position Report", now=now)


class Mailbox:
    """The folders of one callsign."""

    def __init__(self, path, folders=()):
        self.path, self.own, self._seen = Path(path), [f["id"] for f in folders], {}
        for box in FIXED:
            (self.path / box).mkdir(parents=True, exist_ok=True, mode=0o700)

    def boxes(self):
        return [*FIXED, *self.own]

    def _dir(self, box):
        if box not in self.boxes():
            raise MailError("invalid")
        return self.path / box

    def _file(self, box, mid):
        if not MID.fullmatch(str(mid)):
            raise MailError("invalid")
        return self._dir(box) / (mid + ".b2f")

    def read(self, box, mid):
        try:
            return Message.parse(self._file(box, mid).read_bytes())
        except OSError:
            raise MailError("wl_gone")

    def write(self, box, message, mid=None):
        path = self._file(box, mid or message.get("Mid").decode("latin-1"))
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(message.bytes())
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return path.stem

    def rows(self, box):
        """What the list shows. Each file is only read once, until it changes."""
        found, now = [], {}
        folder = self._dir(box)
        for path in folder.glob("*.b2f") if folder.is_dir() else ():
            if not MID.fullmatch(path.stem):
                continue
            try:
                stat = path.stat()
                key = (stat.st_mtime_ns, stat.st_size)
                row = self._seen.get(path)
                if not row or row[0] != key:
                    message = Message.parse(path.read_bytes())
                    info = {"mid": path.stem, "box": box, "size": stat.st_size, **message.summary()}
                    row = (key, info, " ".join([info["from"], *info["to"], *info["cc"], info["subject"], message.text()]).casefold())
            except OSError:
                continue  # moved away at this moment
            now[path] = row
            found.append(row)
        self._seen = {**{p: r for p, r in self._seen.items() if p.parent != folder}, **now}
        return found

    def list(self, box, search="", since=0):
        if box in FILTERS:
            rows = [r for b in self.boxes() if b not in ("trash", "drafts") for r in self.rows(b)]
            rows = [r for r in rows if {"today": r[1]["time"] >= since, "files": r[1]["files"], "urgent": r[1]["level"] in LEVELS}[box]]
        else:
            rows = self.rows(box)
        words = search.casefold().split()
        return sorted((r[1] for r in rows if all(w in r[2] for w in words)), key=lambda r: (-r["time"], r["mid"]))

    def counts(self, since=0):
        """All messages and the unread ones of each folder; of the filters only how many there are."""
        rows = {b: [r[1] for r in self.rows(b)] for b in self.boxes()}
        result = {b: [len(found), sum(r["unread"] for r in found)] for b, found in rows.items()}
        for name in FILTERS:
            result[name] = [len(self.list(name, since=since)), 0]
        return result

    def mark(self, box, mid, unread):
        message = self.read(box, mid)
        if message.unread != unread:
            message.mark(unread)
            self.write(box, message, mid)

    def move(self, box, mid, to):
        target = self._file(to, mid)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.replace(self._file(box, mid), target)
        except OSError:
            raise MailError("wl_gone")

    def delete(self, box, mid):
        try:
            self._file(box, mid).unlink()
        except OSError:
            raise MailError("wl_gone")

    def drop(self, folder):
        """An own folder goes, its messages go to the trash."""
        for row in self.rows(folder):
            self.move(folder, row[1]["mid"], "trash")
        shutil.rmtree(self._dir(folder), ignore_errors=True)
        self.own.remove(folder)
