"""The forms of Winlink: a template with rules, an HTML page to fill in and one to look at the result.

They come from Winlink, not from us, and contain scripts. So the page shows them in a frame without
any rights: no cookies, no network, no access to EasyRIG. What somebody enters comes back as a
message to the page, and from it this file makes text and attachment like Winlink Express does.
"""

import asyncio
import base64
import html
import io
import json
import logging
import mimetypes
import re
import shutil
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import aiohttp

from . import __version__
from .mailbox import MailError

log = logging.getLogger("easyrig.forms")
SOURCES = ("https://downloads.winlink.org/User%20Programs/Standard_Forms.zip",
           "https://codeload.github.com/islandmagic/winlink-standard-forms/zip/HEAD")  # a mirror, usually older
MOST_ZIP, MOST_FILES, MOST_BYTES, MOST_FILE = 40_000_000, 6000, 150_000_000, 8_000_000
KINDS = {".txt", ".0", ".html", ".htm", ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".dat", ".json", ".csv"}
MARK = "Standard_Forms_Version.dat"
NAME = re.compile(r"RMS_Express_Form_.*\.xml", re.I)

# Runs before the scripts of the form. Without rights a page may not even touch its storage, and
# sending has to go to the window around it.
SHIM = """<script>(function () {
  function memory() { var d = {}; return { getItem: function (k) { return k in d ? d[k] : null; }, setItem: function (k, v) { d[k] = String(v); }, removeItem: function (k) { delete d[k]; }, clear: function () { d = {}; }, key: function (i) { return Object.keys(d)[i] || null; }, get length() { return Object.keys(d).length; } }; }
  ["localStorage", "sessionStorage"].forEach(function (n) { try { Object.defineProperty(window, n, { value: memory(), configurable: true }); } catch (e) {} });
  try { Object.defineProperty(document, "cookie", { value: "", writable: true }); } catch (e) {}
  var ask = window.confirm;  // many forms explain here which window of Winlink Express comes next
  window.confirm = function (text) { return /close the (open )?browser/i.test(text) || ask.call(window, text); };
  function send(form, by) {
    var list = [];
    new FormData(form).forEach(function (v, k) { if (typeof v === "string") list.push([k, v]); });
    if (by && by.name) list.push([by.name, by.value]);
    parent.postMessage({ easyrig: "form", fields: list }, "*");
  }
  window.addEventListener("submit", function (e) { if (!e.defaultPrevented) { e.preventDefault(); send(e.target, e.submitter); } });
  HTMLFormElement.prototype.submit = function () { send(this); };
})();</script>"""
RIGHTS = "allow-scripts allow-forms allow-modals allow-downloads allow-popups allow-popups-to-escape-sandbox"  # never allow-same-origin
POLICY = ("sandbox " + RIGHTS + "; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' data:; "
          "img-src data: blob:; font-src data:; media-src data:; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")


def decode(data):
    for charset in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(charset)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


# -- the files on the disk ----------------------------------------------------


def unpack(data, folder):
    """Replace the standard forms or add a pack of others. Returns the name of the pack, '' for the standard ones."""
    folder = Path(folder)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise MailError("fo_zip")
    with archive:
        entries = [e for e in archive.infolist() if not e.is_dir()]
        files = {}
        for entry in entries:
            parts = PurePosixPath(entry.filename.replace("\\", "/")).parts
            if not parts or "__MACOSX" in parts or parts[-1].startswith("."):
                continue
            if any(p in ("..", "/") or re.search(r'[\x00-\x1f:<>"|?*]', p) for p in parts):
                raise MailError("fo_zip")
            if Path(parts[-1]).suffix.lower() in KINDS:
                files[parts] = entry
        if not files or len(files) > MOST_FILES or sum(e.file_size for e in files.values()) > MOST_BYTES or any(e.file_size > MOST_FILE for e in files.values()):
            raise MailError("fo_zip")
        marks = [p for p in files if p[-1].lower() == MARK.lower()]
        root = marks[0][:-1] if marks else next(iter(files))[:1] if len({p[0] for p in files}) == 1 and all(len(p) > 1 for p in files) else ()
        chosen = {p[len(root):]: e for p, e in files.items() if p[:len(root)] == root}
        if not any(p[-1].lower().endswith(".txt") for p in chosen):
            raise MailError("fo_zip")
        pack = "" if marks else re.sub(r"[^\w .-]", "", root[0] if root else "").strip(" .")[:60] or "Forms"
        folder.mkdir(parents=True, exist_ok=True)
        new = Path(tempfile.mkdtemp(dir=folder, prefix=".new-"))
        try:
            for parts, entry in chosen.items():
                place = new.joinpath(*parts)
                place.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source:
                    content = source.read(MOST_FILE + 1)
                if len(content) > MOST_FILE:  # whatever the archive says
                    raise MailError("fo_zip")
                place.write_bytes(content)
            target = folder / "own" / pack if pack else folder / "standard"
            target.parent.mkdir(exist_ok=True)
            old = folder / (".old-%d" % time.time_ns())
            if target.exists():
                target.rename(old)
            new.rename(target)
            shutil.rmtree(old, ignore_errors=True)
        except (OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as err:
            log.warning("forms: %s", err)
            raise MailError("fo_zip")
        finally:
            shutil.rmtree(new, ignore_errors=True)
    return pack


async def fetch(folder):
    for url in SOURCES:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, sock_read=30), trust_env=True) as http:
                async with http.get(url, headers={"User-Agent": "EasyRIG/" + __version__}) as answer:
                    if answer.status != 200:
                        raise OSError("status %d" % answer.status)
                    data = bytearray()
                    async for part in answer.content.iter_chunked(1 << 16):
                        data += part
                        if len(data) > MOST_ZIP:
                            raise OSError("too large")
            if await asyncio.get_running_loop().run_in_executor(None, lambda: standard_only(bytes(data), folder)):
                return
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, MailError) as err:
            log.warning("forms from %s: %s", url, err or type(err).__name__)
    raise MailError("fo_load")


def standard_only(data, folder):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if not any(name.lower().endswith(MARK.lower()) for name in archive.namelist()):
            raise MailError("fo_zip")
    unpack(data, folder)
    return True


class Library:
    """All forms that are there, for all users the same."""

    def __init__(self, folder):
        self.folder, self._known, self._stamp = Path(folder), None, None
        self._loading = None

    async def load(self):
        """Several may ask at the same time, one download is enough."""
        if not self._loading or self._loading.done():
            self._loading = asyncio.ensure_future(fetch(self.folder))
        await asyncio.shield(self._loading)
        self._known = None

    def add(self, data):
        pack = unpack(data, self.folder)
        self._known = None
        return pack

    def drop(self, pack):
        place = self.folder / "own" / pack
        if pack not in self.packs():
            raise MailError("invalid")
        shutil.rmtree(place)
        self._known = None

    def packs(self):
        own = self.folder / "own"
        return sorted((p.name for p in own.iterdir() if p.is_dir()), key=str.casefold) if own.is_dir() else []

    def version(self):
        try:
            return decode((self.folder / "standard" / MARK).read_bytes()).strip()[:20]
        except OSError:
            return ""

    def _scan(self):
        """name in the list -> template; and all pages and answers by their file name, because templates only give that."""
        if self._known:
            return self._known
        templates, pages = {}, {}
        for root in (self.folder / "standard", *(self.folder / "own" / p for p in self.packs())):
            for path in sorted(root.rglob("*")) if root.is_dir() else ():
                kind = path.suffix.lower()
                if kind in (".html", ".htm", ".0"):
                    pages.setdefault(path.name.lower(), path)
                elif kind == ".txt" and re.search(r"^\s*msg\s*:", decode(path.read_bytes()), re.I | re.M):
                    # Some packs contain a whole copy of themselves in one of their folders.
                    parts = path.relative_to(root).parts
                    twins = (root.joinpath(*parts[i:]) for i in range(1, len(parts) - 1))
                    if not any(t.is_file() and t.read_bytes() == path.read_bytes() for t in twins):
                        templates[path.relative_to(self.folder).as_posix()] = path
        self._known = templates, pages
        return self._known

    def catalog(self):
        """Folders with their forms."""
        folders = {}
        for name, path in self._scan()[0].items():
            parts = name.split("/")[1:]
            folders.setdefault(" / ".join(re.sub(r"[ _]*forms?$", "", p, flags=re.I) or p for p in parts[:-1]) or "Winlink", []).append({"id": name, "name": path.stem.replace("_", " ")})
        return [{"name": n, "forms": sorted(f, key=lambda e: e["name"].casefold())} for n, f in sorted(folders.items(), key=lambda e: e[0].casefold())]

    def template(self, name):
        path = self._scan()[0].get(name)
        if not path:
            raise MailError("fo_gone")
        return Template(self, path)

    def page(self, name, beside=None):
        """A file that a template or a message names; it never leads out of the library."""
        name = name.strip().replace("\\", "/").split("/")[-1]
        if not name:
            return None
        for full in (name, name + ".html", name + ".0"):
            if beside:
                for path in beside.iterdir():
                    if path.name.lower() == full.lower() and path.is_file():
                        return path
            found = self._scan()[1].get(full.lower())
            if found:
                return found
        return None


class Template:
    def __init__(self, library, path):
        self.path, self.text = path, decode(path.read_bytes())
        found = re.search(r"^\s*form\s*:(.*)$", self.text, re.I | re.M)
        fill, _, show = (found.group(1) if found else "").partition(",")
        self.fill, self.show = library.page(fill, path.parent), library.page(show, path.parent)
        found = re.search(r"^\s*replytemplate\s*:(.*)$", self.text, re.I | re.M)
        self.reply = library.page(found.group(1), path.parent) if found else None


# -- tags and variables --------------------------------------------------------


def replace(text, values, opening, closing, wrap=str):
    """<Name> or {Name}, whatever the case; what is not known stays."""
    known = {k.lower(): v for k, v in values.items()}
    pattern = re.compile(re.escape(opening) + r"\s*([\w-]+)\s*" + re.escape(closing))
    return pattern.sub(lambda m: wrap(known[m.group(1).lower()]) if m.group(1).lower() in known else m.group(0), text)


def variables(text, values, opening, closing, wrap=str, missing=None):
    known = {k.lower(): v for k, v in values.items()}
    # Scripts have braces with "var" in them, too: {var line = 1}
    pattern = re.compile(re.escape(opening) + r"\s*var\s+([^<>{}=;,()\r\n]+?)\s*" + re.escape(closing), re.I)
    return pattern.sub(lambda m: wrap(known[m.group(1).lower()]) if m.group(1).lower() in known else m.group(0) if missing is None else missing, text)


def tags(who, original=None):
    """who: call, locator, lat, lon, seq, now, zone (minutes east of UTC)."""
    utc = datetime.fromtimestamp(who["now"], timezone.utc)
    here = datetime.fromtimestamp(who["now"] + who["zone"] * 60, timezone.utc)
    lat, lon = who["lat"], who["lon"]
    place = lat is not None
    degrees = lambda v, letters: "%02d-%05.2f%s" % (int(abs(v)), abs(v) % 1 * 60, letters[v < 0])
    found = {
        "MsgSender": who["call"], "Callsign": who["call"], "ProgramVersion": "EasyRIG " + __version__, "SeqNum": "%03d" % who["seq"],
        "DateTime": here.strftime("%Y-%m-%d %H:%M:%S"), "UDateTime": utc.strftime("%Y-%m-%d %H:%M:%SZ"), "Date": here.strftime("%Y-%m-%d"), "UDate": utc.strftime("%Y-%m-%dZ"),
        "UDTG": utc.strftime("%d%H%MZ %b %Y").upper(), "Time": here.strftime("%H:%M:%S"), "UTime": utc.strftime("%H:%M:%SZ"),
        "Day": DAYS[here.weekday()], "UDay": DAYS[utc.weekday()],
        # From the locator of the station, so it is no fix of a GPS and the form has to say so.
        "GPSValid": "NO", "GridSquare": who["locator"], "Latitude": "%.4f" % lat if place else "", "Longitude": "%.4f" % lon if place else "",
        "GPSLatitude": "%.4f" % lat if place else "", "GPSLongitude": "%.4f" % lon if place else "", "GPS_SIGNED_DECIMAL": "%.4f %.4f" % (lat, lon) if place else "",
        "GPS_DECIMAL": "%.4f%s %.4f%s" % (abs(lat), "NS"[lat < 0], abs(lon), "EW"[lon < 0]) if place else "", "GPS": degrees(lat, "NS") + " " + degrees(lon, "EW") if place else "",
        "InternetAvailable": "NO", "MsgIsReply": "True" if original else "False", "MsgIsForward": "False", "MsgIsAcknowledgement": "False", "decimal_separator": ".",
        "MsgTo": "", "MsgCc": "", "MsgSubject": "", "MsgBody": "", "MsgP2P": "False", "Speed": "", "Course": "", "Sender": who["call"],
    }
    if original:
        when = datetime.fromtimestamp(original["time"], timezone.utc)
        found.update({"MsgOriginalSubject": original["subject"], "MsgOriginalSender": original["from"], "MsgOriginalBody": original["text"], "MsgOriginalID": original["mid"],
                      "MsgOriginalDate": when.strftime("%Y-%m-%d %H:%M:%S"), "MsgOriginalUtcDate": when.strftime("%Y-%m-%dZ"), "MsgOriginalUtcTime": when.strftime("%H:%M:%SZ"),
                      "MsgOriginalLocalDate": when.strftime("%Y-%m-%d"), "MsgOriginalLocalTime": when.strftime("%H:%M:%S"), "MsgOriginalDTG": when.strftime("%d%H%MZ %b %Y").upper(),
                      "MsgOriginalSize": str(len(original["text"])), "MsgOriginalAttachmentCount": str(original["files"]), "MsgOriginalXML": original.get("xml", "")})
    return found


DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


# -- pages ----------------------------------------------------------------------


def page(path, who, values=None, original=None):
    """The HTML of a form, filled in and safe to be shown in a frame."""
    text = decode(path.read_bytes())
    safe = lambda v: html.escape(str(v), quote=True)

    def inline(found):
        name = found.group(1).replace("%20", " ").replace("\\", "/").split("/")[-1]
        beside = path.parent / name
        if not name or not beside.is_file() or beside.stat().st_size > 1_000_000:
            return found.group(0)
        return "data:%s;base64,%s" % (mimetypes.guess_type(name)[0] or "application/octet-stream", base64.b64encode(beside.read_bytes()).decode())

    text = re.sub(r"\{FormFolder\}[\\/]?([^\"'()<>]+)", inline, text, flags=re.I)
    text = replace(text, {k: v for k, v in tags(who, original).items() if k != "MsgOriginalXML"}, "{", "}", safe)
    text = variables(text, values or {}, "{", "}", safe, "")
    text = re.sub(r"(<meta[^>]+charset=[\"']?)[\w-]+", r"\1utf-8", text, flags=re.I)
    head = re.search(r"<head[^>]*>", text, re.I)
    at = head.end() if head else 0
    return text[:at] + SHIM + text[at:]


ASK = re.compile(r"<(ask|select)\s+([^,<>]+)(?:,([^<>]*))?>", re.I)


def questions(template, who):
    """For the few templates without a page: what has to be asked."""
    found, seen = [], set()
    text = replace(template.text, tags(who), "<", ">")
    for match in re.finditer(ASK.pattern + r"|<\s*var\s+([^<>\r\n]+?)\s*>", text, re.I):
        kind, prompt, more, name = match.groups()
        key = match.group(0)
        if key in seen:
            continue
        seen.add(key)
        if name:
            found.append({"key": key, "label": name.replace("_", " "), "kind": "line"})
        elif kind.lower() == "ask":
            found.append({"key": key, "label": prompt.strip(), "kind": "text" if (more or "").strip().upper() == "MU" else "line"})
        else:
            found.append({"key": key, "label": prompt.strip(), "kind": "choice", "choices": [[o.partition("=")[2].strip() or o.strip(), o.partition("=")[0].strip()] for o in (more or "").split(",") if o.strip()]})
    return found


# -- the message ----------------------------------------------------------------


def build(library, template, fields, who, answers=None, original=None):
    """fields: what the page of the form sent. Returns the message and the change of the counter."""
    values = {str(k).strip().lower(): str(v) for k, v in fields.items() if str(k).strip()}
    fixed = tags(who, original)
    defaults = {"msgsender": who["call"], "msgisreply": fixed["MsgIsReply"], "msgisforward": "False", "msgisacknowledgement": "False", "msgseqnum": "0", "txtstr": "",
                "msgto": "", "msgcc": "", "msgsubject": "", "msgbody": "", "msgp2p": "", "templateversion": library.version()}
    if original:
        defaults["msgoriginalbody"] = original["text"]
    values = {**defaults, **values}
    made, body, seq, inside = {"to": "", "cc": "", "subject": "", "readonly": False}, [], who["seq"], False
    for line in template.text.splitlines():
        for key, value in (answers or {}).items():
            line = line.replace(key, str(value))
        line = variables(replace(line, fixed, "<", ">"), values, "<", ">", str, "")
        if inside:
            body.append(line)
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "msg":
            inside = True
            if value:
                body.append(value)
        elif key in ("def", "define") and "=" in value:
            name, _, value = value.partition("=")
            values[name.strip().lower()] = value.strip()
        elif key in ("subject", "subj"):
            made["subject"] = value
        elif key in ("to", "cc"):
            made[key] = value
        elif key == "readonly":
            made["readonly"] = value.lower() in ("yes", "true")
        elif key in ("seqinc", "seqset"):
            number = int(value) if re.fullmatch(r"-?\d{1,6}", value) else 1
            seq = number if key == "seqset" else seq + number
            fixed["SeqNum"] = "%03d" % seq
    text = "\n".join(body)
    if original and not re.search(r"<\s*(var\s+)?(msgoriginalbody|message)\s*>", template.text, re.I):  # most answers contain it already
        text += "\n--- %s %s wrote: ---\n%s\n" % (fixed["MsgOriginalDate"], original["from"], "\n".join(">" + line for line in original["text"].splitlines()))
    made["to"] = made["to"] or values["msgto"]
    made["cc"] = made["cc"] or values["msgcc"]
    made["subject"] = made["subject"] or values["msgsubject"]
    files = []
    for key in sorted(k for k in values if k.startswith("attached_text")):
        content, name = values.pop(key), values.pop(key.replace("attached_text", "attached_file", 1), "")
        if content.strip():
            files.append((name.strip() or "FormData.txt", content.encode()))
    if template.show:
        name = "RMS_Express_Form_" + template.show.stem + ".xml"
        files.append((name if len(name) < 256 else template.show.stem + ".xml", _xml(template, values, who)))
    return {**made, "text": text.strip("\n") + "\n", "files": files}, seq


def _xml(template, values, who):
    head = {"xml_file_version": "1.0", "rms_express_version": "EasyRIG " + __version__, "submission_datetime": time.strftime("%Y%m%d%H%M%S", time.gmtime(who["now"])), "senders_callsign": who["call"],
            "grid_square": who["locator"], "display_form": template.show.name, "reply_template": template.reply.name if template.reply else ""}
    clean = lambda v: re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", v)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<RMS_Express_Form>", "    <form_parameters>"]
    lines += ["        <%s>%s</%s>" % (k, escape(clean(v)), k) for k, v in head.items()]
    lines += ["    </form_parameters>", "    <variables>"]
    # Names that XML does not allow cannot come from a page that works with Winlink Express.
    lines += ["        <%s>%s</%s>" % (k, escape(clean(v.strip())), k) for k, v in sorted(values.items()) if re.fullmatch(r"[a-z_][\w.-]*", k)]
    return ("\n".join(lines + ["    </variables>", "</RMS_Express_Form>"]) + "\n").encode()


def attached(files):
    """The form in a message: names of the pages and what was entered. None if there is none."""
    data = next((d for n, d in files if NAME.fullmatch(n)), None)
    if not data or len(data) > 2_000_000 or re.search(rb"<!(DOCTYPE|ENTITY)", data, re.I):  # nobody needs these, but they can do harm
        return None
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError):
        try:
            root = ElementTree.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", decode(data)))
        except (ElementTree.ParseError, ValueError):
            return None
    if root.tag != "RMS_Express_Form":
        return None
    part = lambda name: {e.tag: e.text or "" for e in root.find(name) if isinstance(e.tag, str)} if root.find(name) is not None else {}
    head = part("form_parameters")
    return {"show": head.get("display_form", ""), "reply": head.get("reply_template", ""), "values": part("variables"), "xml": decode(data)}
