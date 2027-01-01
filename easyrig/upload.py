"""Sends logged QSOs to Wavelog or Cloudlog, to Club Log and to the logbook of QRZ.com.

Every QSO waits in the logbook until the service has accepted it, so nothing is lost
while the network is down. After a refused login nothing more is sent until the
settings change; Club Log blocks the address of anybody who keeps trying.
"""

import asyncio
import html
import json
import logging
import re
import time
import urllib.parse
import xml.etree.ElementTree as ElementTree

import aiohttp

from . import __version__
from .lotw import Lotw, LotwError

log = logging.getLogger("easyrig")
SERVICES = ("wavelog", "clublog", "qrzlog")
CLUBLOG = "https://clublog.org/realtime.php"  # the old way, for those who have not entered a token yet
CLUBAPI = "https://clublog.org/api/v1"
QRZLOG = "https://logbook.qrz.com/api"
QRZ_KEY = r"[A-Za-z0-9\-]{8,60}"
PACE = {"wavelog": 1, "clublog": 2, "qrzlog": 2}  # seconds between two QSOs; Club Log takes 60 a minute
MASS = 500  # Club Log wants larger logs as a file on its page
RETRY = (30, 120, 600, 1800)


class UploadError(Exception):
    """word: translated by the page. detail: what the service said."""

    def __init__(self, word, detail=""):
        super().__init__(word)
        self.word, self.detail, self.wait = word, detail, 0  # wait: seconds the service asks for


def plain(text):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text))).split())[:200]


def base_url(text):
    """https://log.example.org/index.php/api -> https://log.example.org"""
    text = text.strip().rstrip("/")
    if not text:
        return ""
    if not re.match(r"https?://", text, re.I):
        text = "https://" + text
    text = re.sub(r"/index\.php.*$", "", text, flags=re.I)
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9._~\-/]*)?", text, re.I):
        raise UploadError("url")
    return text


async def request(method, url, call="", **how):
    """call: Club Log only lets in programs that name the callsign of their user."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), trust_env=True,
                                         headers={"User-Agent": "EasyRIG/" + __version__ + (" (%s)" % call if call else "")}) as http:
            async with http.request(method, url, allow_redirects=False, **how) as answer:
                raw = b""
                async for part in answer.content.iter_chunked(65536):
                    raw += part
                    if len(raw) > 1_000_000:
                        raise UploadError("answer")
                if answer.status in (301, 302, 303, 307, 308):
                    raise UploadError("redirect")
                if answer.status == 429:
                    err = UploadError("network", plain(raw.decode("utf-8", "replace")))
                    err.wait = min(86400, int(answer.headers.get("Retry-After", "0")) if answer.headers.get("Retry-After", "").isdigit() else 0)
                    raise err
                return answer.status, raw.decode("utf-8", "replace")
    except aiohttp.ClientSSLError:
        raise UploadError("cert") from None
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
        raise UploadError("network") from None


async def wavelog_check(url, key):
    """Is the key allowed to write, and which station locations are there?"""
    status, text = await request("GET", "%s/index.php/api/auth/%s" % (url, key))
    if status in (401, 403):
        raise UploadError("key")
    try:
        if "<!" in text:
            raise ValueError
        auth = {el.tag: (el.text or "").strip() for el in ElementTree.fromstring(text).iter()}
    except (ElementTree.ParseError, ValueError):
        raise UploadError("nolog")  # some web page, but no Wavelog
    if auth.get("status") != "Valid":
        raise UploadError("key")
    if auth.get("rights") != "rw":
        raise UploadError("readonly")
    status, text = await request("GET", "%s/index.php/api/station_info/%s" % (url, key))
    try:
        stations = [{"id": str(int(s["station_id"])), "name": str(s.get("station_profile_name") or "")[:60],
                     "call": str(s.get("station_callsign") or "").upper()[:20], "active": str(s.get("station_active")) == "1"} for s in json.loads(text)][:200]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UploadError("answer")
    if not stations:
        raise UploadError("nostation")
    return stations


async def send_wavelog(conf, record):
    """Returns a remark or nothing; raises UploadError."""
    status, text = await request("POST", conf["url"] + "/index.php/api/qso", json={
        "key": conf["key"], "station_profile_id": conf["station"], "type": "adif", "string": record})
    try:
        answer = json.loads(text)
        said = plain(answer.get("reason") or " ".join(str(m) for m in answer.get("messages") or []))
        state = answer.get("status")
    except (ValueError, AttributeError, TypeError):
        raise UploadError("network" if status >= 500 or status == 429 else "answer")
    if "duplicate" in said.lower():
        return ""
    if status in (401, 403):
        raise UploadError("stop", said)
    if status == 429 or status >= 500:
        raise UploadError("network")
    if state != "created" or said:  # Cloudlog reports a refused QSO as created, with a message
        raise UploadError("rejected", said)
    return ""


def club_error(text):
    """What Club Log says; its firewall answers with a web page instead."""
    try:
        said = json.loads(text)
        return plain(said.get("message") or (said.get("error") if isinstance(said.get("error"), str) else "") or said.get("status") or "")
    except (ValueError, AttributeError):
        return plain(text)


async def clublog_check(conf):
    """Is the token valid?"""
    status, text = await request("GET", CLUBAPI + "/me/usage", conf["call"], headers={"Authorization": "Bearer " + conf["token"]})
    if status == 401:
        raise UploadError("cltoken")
    if status == 403:
        raise UploadError("clblock")
    if status != 200:
        raise UploadError("network")


async def send_clubapi(conf, record):
    status, text = await request("POST", CLUBAPI + "/qso", conf["call"], headers={"Authorization": "Bearer " + conf["token"]}, json={"call": conf["call"], "adif": record})
    said = club_error(text)
    if status in (200, 201):
        try:
            answer = json.loads(text)
            state, warning = answer.get("status"), plain(answer.get("warning") or "")
        except (ValueError, AttributeError):
            raise UploadError("network") from None
        if state == "rejected":
            raise UploadError("rejected", said)
        if answer.get("test_mode"):
            raise UploadError("rejected", said or "test mode")  # nothing is stored with such a token
        return warning
    if status in (401, 403, 404):  # never again before something is corrected, or Club Log blocks the address
        raise UploadError("stop", ("%d %s" % (status, said)).strip())
    if status < 500:
        raise UploadError("rejected", said or str(status))
    raise UploadError("network", said)


async def send_clublog(conf, record):
    if conf["token"]:
        return await send_clubapi(conf, record)
    status, text = await request("POST", CLUBLOG, conf["call"], data={
        "email": conf["email"], "password": conf["password"], "callsign": conf["call"], "adif": record, "api": conf["key"]})
    said = plain(text)
    if status == 200:
        return said if "modified" in said.lower() else ""
    if status == 403:
        raise UploadError("stop", said)
    if status == 400:
        raise UploadError("rejected", said)
    raise UploadError("network", said)


async def ask_qrz(conf, **what):
    """(RESULT, what it says). The answer looks like the address of a page: RESULT=FAIL&REASON=..."""
    status, text = await request("POST", QRZLOG, conf["call"], data={"KEY": conf["key"], **what})
    if status >= 500:
        raise UploadError("network")
    answer = {k.strip().upper(): v[0] for k, v in urllib.parse.parse_qs(text, keep_blank_values=True).items()}
    result = (answer.get("RESULT") or answer.get("STATUS") or "").strip().upper()
    if result not in ("OK", "REPLACE", "FAIL", "AUTH"):
        raise UploadError("network" if status != 200 else "answer")  # perhaps a page about maintenance
    return result, plain(answer.get("REASON", "")).replace(conf["key"], "...")  # the key must not get into the log


def qrz_key_wrong(said):
    return bool(re.search(r"(api|access) ?key|invalid key", said, re.I))


async def qrzlog_check(conf):
    """Does QRZ.com know the key, and does the subscription include it?"""
    result, said = await ask_qrz(conf, ACTION="STATUS")
    if result == "AUTH":
        raise UploadError("qrzsub", said)
    if result == "FAIL":
        raise UploadError("key", said)


async def send_qrzlog(conf, record):
    result, said = await ask_qrz(conf, ACTION="INSERT", ADIF=record)
    if result in ("OK", "REPLACE") or "duplicate" in said.lower():
        return ""
    if result == "AUTH" or qrz_key_wrong(said):
        raise UploadError("stop", said or result)
    raise UploadError("rejected", said)


SENDERS = {"wavelog": send_wavelog, "clublog": send_clublog, "qrzlog": send_qrzlog}


class Uploader:
    def __init__(self, config, logbook, sim, spare_key=lambda: ""):
        # Club Log issues its key for the program, so the users of a club station can use that of the station.
        self.spare_key = spare_key
        self.config, self.log, self.sim = config, logbook, sim
        self.lotw = Lotw(config, logbook, sim)  # goes its own way: in batches, and it brings something back
        self._wake = asyncio.Event()
        self._free = dict.fromkeys(SERVICES, 0)  # when the service may be asked again
        self._trouble = dict.fromkeys(SERVICES, 0)

    def stored(self, service):
        return self.config["services"][service]

    def conf(self, service):
        c = self.stored(service)
        return {**c, "key": c["key"] or self.spare_key()} if service == "clublog" else c

    def ready(self, service):
        c = self.conf(service)
        if service == "qrzlog":
            return bool(c["call"] and c["key"])
        return bool(c["url"] and c["key"] and c["station"]) if service == "wavelog" else bool(c["call"] and (c["token"] or c["email"] and c["password"] and c["key"]))

    def info(self):
        """For the settings page, without the secrets."""
        w, c, q = self.conf("wavelog"), self.conf("clublog"), self.conf("qrzlog")
        return {"wavelog": {"url": w["url"], "stored": bool(w["key"]), "station": w["station"], "stations": w["stations"], "auto": w["auto"], "ready": self.ready("wavelog")},
                "clublog": {"call": c["call"], "stored": bool(c["token"]), "old": self.ready("clublog") and not c["token"], "auto": c["auto"], "ready": self.ready("clublog")},
                "qrzlog": {"call": q["call"], "stored": bool(q["key"]), "auto": q["auto"], "ready": self.ready("qrzlog")},
                "lotw": self.lotw.info()}

    def usable(self):
        """The services a QSO can be sent to."""
        return [s for s in SERVICES if self.ready(s)] + (["lotw"] if self.lotw.ready() else [])

    def stopped(self):
        return {s: self.conf(s)["stopped"] for s in SERVICES if self.conf(s)["stopped"]}

    def logged(self, qso_id):
        """A new QSO. Those from the simulation are invented and stay here."""
        if not self.sim:
            for service in SERVICES:
                if self.ready(service) and self.conf(service)["auto"]:
                    self.log.set_upload(qso_id, service, "wait")
            self.wake()
            self.lotw.logged(qso_id)

    def send(self, qso_id, service):
        """The user asks for one QSO."""
        if service == "lotw":
            try:
                self.lotw.send(qso_id)
            except LotwError as err:
                raise UploadError(err.word) from None
            return
        if service not in SERVICES or not self.ready(service):
            raise UploadError("unset")
        if self.sim and service != "wavelog":
            raise UploadError("sim")
        if self.conf(service)["stopped"]:
            raise UploadError("stopped")
        self.log.set_upload(qso_id, service, "wait")
        self._free[service] = 0
        self.wake()

    def send_all(self, rows):
        """These QSOs to every service that does not have them yet. Returns how many go where."""
        count = {}
        for service in self.usable():
            if self.conf(service)["stopped"] if service != "lotw" else False:
                continue
            if self.sim and service != "wavelog":
                continue
            for q in rows:
                if (q["uploads"].get(service) or [""])[0] in ("", "rejected"):  # what was changed later is there already
                    self.send(q["id"], service)
                    count[service] = count.get(service, 0) + 1
        return count

    def missing(self):
        """How many QSOs each service has never got. many: too many to go one by one."""
        found = {}
        for service in self.usable():
            cert = self.lotw.cert() if service == "lotw" else None
            count = self.log.count_unsent(service, *((cert["first"], cert["last"]) if cert else ("", "")))
            found[service] = {"missing": count, "stopped": self.conf(service)["stopped"] if service in SERVICES else "", "many": service == "clublog" and count > MASS,
                              "marked": self.log.count_marked(service) if service in SERVICES else 0}
        return found

    def mark(self, service, there):
        """The user has brought them there as a file, or takes that back. Returns how many it concerns."""
        if service not in SERVICES or not self.ready(service):
            raise UploadError("unset")
        return self.log.mark_unsent(service) if there else self.log.unmark(service)

    def send_missing(self, wanted):
        """All of them, to these services. Returns how many go where."""
        count = {}
        for service, state in self.missing().items():
            if service not in wanted or not state["missing"] or state["stopped"] or state["many"] or self.sim and service != "wavelog":
                continue
            if service == "lotw":
                count[service] = self.lotw.send()
            else:
                count[service] = self.log.queue_unsent(service, "", "")
                self._free[service] = 0
        self.wake()
        return count

    def wake(self):
        self._wake.set()

    async def save(self, data):
        """Store what the settings page sends and check it as far as the service allows. Returns {service: word}.
        A service that is not mentioned stays as it is."""
        result = {}
        if "wavelog" in data:
            await self._save_wavelog(data["wavelog"] or {}, result)
        if "clublog" in data:
            await self._save_clublog(data["clublog"] or {}, result)
        if "qrzlog" in data:
            await self._save_qrzlog(data["qrzlog"] or {}, result)
        self.config.save()
        self._free, self._trouble = dict.fromkeys(SERVICES, 0), dict.fromkeys(SERVICES, 0)
        self.wake()
        return result

    async def _save_wavelog(self, new, result):
        old = self.conf("wavelog")
        text = lambda key, size=200: str(new.get(key) or "").strip()[:size]
        conf = {"url": "", "key": "", "station": "", "stations": [], "auto": bool(new.get("auto", True)), "stopped": ""}
        if text("url"):
            try:
                conf["url"] = base_url(text("url"))
                # A key only goes to the server it was entered for.
                conf["key"] = text("key", 100) or (old["key"] if conf["url"] == old["url"] else "")
                if not re.fullmatch(r"[A-Za-z0-9_\-]{1,100}", conf["key"]):
                    raise UploadError("key")
                conf["stations"] = await wavelog_check(conf["url"], conf["key"])
                ids = [s["id"] for s in conf["stations"]]
                own = self.config["station"]["call"]
                fits = [s["id"] for s in conf["stations"] if s["call"] == own and s["active"]] + [s["id"] for s in conf["stations"] if s["call"] == own]
                conf["station"] = text("station") if text("station") in ids else (fits or [s["id"] for s in conf["stations"] if s["active"]] or ids)[0]
                result["wavelog"] = "ok"
            except UploadError as err:
                result["wavelog"] = err.word
                if err.word in ("network", "answer") and conf["key"] == old["key"] and conf["url"] == old["url"]:
                    conf.update(station=old["station"], stations=old["stations"])  # only unreachable at the moment
        self.config["services"]["wavelog"] = conf

    async def _save_clublog(self, new, result):
        old = self.stored("clublog")
        text = lambda key, size=200: str(new.get(key) or "").strip()[:size]
        call, token = text("call", 20).upper(), text("token", 200)
        if not call:
            self.config["services"]["clublog"] = {**dict.fromkeys(old, ""), "auto": True}
        elif not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            result["clublog"] = "call"
        elif token and not re.fullmatch(r"cl_[\x21-\x7e]{4,190}", token):
            result["clublog"] = "cltoken"
        else:
            conf = {**old, "call": call, "token": token or old["token"], "auto": bool(new.get("auto", True))}
            if conf["token"]:
                conf.update(email="", password="", key="")  # what the old way needed
            if token:
                conf["stopped"] = ""
            if not conf["token"]:
                same = self.ready("clublog") and call == old["call"]
                result["clublog"] = "clnew" if same or old["email"] else "clmissing"
            elif self.sim:
                conf["stopped"], result["clublog"] = "", "stored"
            else:
                try:
                    await clublog_check(conf)
                    conf["stopped"], result["clublog"] = "", "ok"
                except UploadError as err:
                    result["clublog"] = err.word
                    if err.word in ("cltoken", "clblock"):
                        conf["stopped"] = "401" if err.word == "cltoken" else "403"
            self.config["services"]["clublog"] = conf

    async def _save_qrzlog(self, new, result):
        old = self.stored("qrzlog")
        call, key = str(new.get("call") or "").strip().upper()[:20], str(new.get("key") or "").strip()[:100]
        if not call:
            self.config["services"]["qrzlog"] = {"call": "", "key": "", "auto": True, "stopped": ""}
            return
        if not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            result["qrzlog"] = "call"
            return
        key = key or (old["key"] if call == old["call"] else "")  # each logbook there has one callsign and a key of its own
        if not re.fullmatch(QRZ_KEY, key):
            result["qrzlog"] = "key"
            return
        conf = {"call": call, "key": key, "auto": bool(new.get("auto", True)), "stopped": ""}
        if not self.sim:
            try:
                await qrzlog_check(conf)
                result["qrzlog"] = "ok"
            except UploadError as err:
                result["qrzlog"] = err.word
                if err.word in ("key", "qrzsub"):
                    conf["stopped"] = err.detail or err.word
                elif key == old["key"]:
                    conf["stopped"] = old["stopped"]
        self.config["services"]["qrzlog"] = conf

    async def run(self):
        lotw = asyncio.ensure_future(self.lotw.run())
        try:
            await self._run()
        finally:
            lotw.cancel()
            await asyncio.gather(lotw, return_exceptions=True)

    async def _run(self):
        while True:
            self._wake.clear()
            for service in SERVICES:
                await self._next(service)
            now = time.monotonic()
            due = [self._free[s] - now for s in SERVICES if self._active(s) and self.log.waiting(s)]
            try:
                await asyncio.wait_for(self._wake.wait(), max(0.05, min(due)) if due else None)
            except asyncio.TimeoutError:
                pass

    def _active(self, service):
        return self.ready(service) and not self.conf(service)["stopped"] and not (self.sim and service != "wavelog")

    async def _next(self, service):
        if not self._active(service) or time.monotonic() < self._free[service]:
            return
        qso = self.log.waiting(service)
        if not qso:
            return
        conf = dict(self.conf(service))
        # Wavelog and Cloudlog count characters, others bytes.
        record = self.log.record(qso, self.config["station"], count_bytes=service != "wavelog")
        self._free[service] = time.monotonic() + PACE[service]
        try:
            remark = await SENDERS[service](conf, record)
            self.log.set_upload(qso["id"], service, "ok", remark)
            self._trouble[service] = 0
        except UploadError as err:
            log.warning("%s: %s %s", service, err.word, err.detail)
            if err.word == "network":
                self._free[service] = time.monotonic() + max(err.wait, RETRY[min(self._trouble[service], len(RETRY) - 1)])
                self._trouble[service] += 1
            elif err.word == "stop":
                current = self.stored(service)
                if {k: v for k, v in self.conf(service).items() if k != "stopped"} == {k: v for k, v in conf.items() if k != "stopped"}:
                    current["stopped"] = err.detail or "403"
                    self.config.save()
            else:
                self.log.set_upload(qso["id"], service, "rejected", err.detail or err.word)
