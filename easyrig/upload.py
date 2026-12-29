"""Sends logged QSOs to Wavelog or Cloudlog and to Club Log.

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
import xml.etree.ElementTree as ElementTree

import aiohttp

from . import __version__
from .lotw import Lotw, LotwError

log = logging.getLogger("easyrig")
SERVICES = ("wavelog", "clublog")
CLUBLOG = "https://clublog.org/realtime.php"
PACE = {"wavelog": 1, "clublog": 10}  # seconds between two QSOs; Club Log wants no batches here
RETRY = (30, 120, 600, 1800)


class UploadError(Exception):
    """word: translated by the page. detail: what the service said."""

    def __init__(self, word, detail=""):
        super().__init__(word)
        self.word, self.detail = word, detail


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


async def request(method, url, **how):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), trust_env=True,
                                         headers={"User-Agent": "EasyRIG/" + __version__}) as http:
            async with http.request(method, url, allow_redirects=False, **how) as answer:
                raw = b""
                async for part in answer.content.iter_chunked(65536):
                    raw += part
                    if len(raw) > 1_000_000:
                        raise UploadError("answer")
                if answer.status in (301, 302, 303, 307, 308):
                    raise UploadError("redirect")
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


async def send_clublog(conf, record):
    status, text = await request("POST", CLUBLOG, data={
        "email": conf["email"], "password": conf["password"], "callsign": conf["call"], "adif": record, "api": conf["key"]})
    said = plain(text)
    if status == 200:
        return said if "modified" in said.lower() else ""
    if status == 403:
        raise UploadError("stop", said)
    if status == 400:
        raise UploadError("rejected", said)
    raise UploadError("network", said)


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
        return bool(c["url"] and c["key"] and c["station"]) if service == "wavelog" else bool(c["email"] and c["password"] and c["call"] and c["key"])

    def info(self):
        """For the settings page, without the secrets."""
        w, c = self.conf("wavelog"), self.conf("clublog")
        return {"wavelog": {"url": w["url"], "stored": bool(w["key"]), "station": w["station"], "stations": w["stations"], "auto": w["auto"], "ready": self.ready("wavelog")},
                "clublog": {"email": c["email"], "stored": bool(c["password"]), "call": c["call"], "key_stored": bool(c["key"]), "auto": c["auto"], "ready": self.ready("clublog")},
                "lotw": self.lotw.info()}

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
        if self.sim and service == "clublog":
            raise UploadError("sim")
        if self.conf(service)["stopped"]:
            raise UploadError("stopped")
        self.log.set_upload(qso_id, service, "wait")
        self._free[service] = 0
        self.wake()

    def wake(self):
        self._wake.set()

    async def save(self, data):
        """Store what the settings page sends and check it as far as the service allows. Returns {service: word}."""
        result = {}
        new, old = data.get("wavelog") or {}, self.conf("wavelog")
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

        new, old = data.get("clublog") or {}, self.stored("clublog")
        email = text("email")
        if email:
            same = email == old["email"]
            conf = {"email": email, "password": str(new.get("password") or "")[:200] or (old["password"] if same else ""),
                    "call": text("call", 20).upper(), "key": text("key", 100) or old["key"], "auto": bool(new.get("auto", True)), "stopped": ""}
            if conf == {**old, "stopped": "", "auto": conf["auto"]}:
                conf["stopped"] = old["stopped"]  # nothing corrected, so a refused login stays refused
            self.config["services"]["clublog"] = conf
            result["clublog"] = ("email" if not re.fullmatch(r"[^@\s]+@[^@\s]+", email) else "call" if not re.fullmatch(r"[A-Z0-9/]{3,20}", conf["call"])
                                 else "missing" if not self.ready("clublog") else "stopped" if conf["stopped"] else "stored")
            if result["clublog"] in ("email", "call"):
                conf[result["clublog"]] = ""
        else:
            self.config["services"]["clublog"] = {"email": "", "password": "", "call": "", "key": old["key"], "auto": True, "stopped": ""}
        self.config.save()
        self._free, self._trouble = dict.fromkeys(SERVICES, 0), dict.fromkeys(SERVICES, 0)
        self.wake()
        return result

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
        return self.ready(service) and not self.conf(service)["stopped"] and not (self.sim and service == "clublog")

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
            remark = await (send_wavelog if service == "wavelog" else send_clublog)(conf, record)
            self.log.set_upload(qso["id"], service, "ok", remark)
            self._trouble[service] = 0
        except UploadError as err:
            log.warning("%s: %s %s", service, err.word, err.detail)
            if err.word == "network":
                self._free[service] = time.monotonic() + RETRY[min(self._trouble[service], len(RETRY) - 1)]
                self._trouble[service] += 1
            elif err.word == "stop":
                current = self.stored(service)
                if {k: v for k, v in self.conf(service).items() if k != "stopped"} == {k: v for k, v in conf.items() if k != "stopped"}:
                    current["stopped"] = err.detail or "403"
                    self.config.save()
            else:
                self.log.set_upload(qso["id"], service, "rejected", err.detail or err.word)
