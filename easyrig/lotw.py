"""Exchange with the Logbook of the World (LoTW) by the ARRL.

QSOs are signed by the library of TQSL (tqsl_worker.py) and go out in batches; confirmations come back
as a report and are put into the log. LoTW takes the account and its password only as part of the address,
so that address must never get into a message or a log file.
"""

import asyncio
import gzip
import html
import json
import logging
import os
import re
import sys
import tempfile
import time

import aiohttp

from . import __version__, tqsl_worker

log = logging.getLogger("easyrig")
UPLOAD = "https://lotw.arrl.org/lotw/upload"
REPORT = "https://lotw.arrl.org/lotwuser/lotwreport.adi"
GATHER = 600  # seconds: QSOs are collected that long, LoTW wants no single ones
BATCH = 1000
PAUSE = 10  # between two batches
DAY = 24 * 3600
# What LoTW calls the state or province, for the countries that have such a field.
STATE = {291: "US_STATE", 6: "US_STATE", 110: "US_STATE", 1: "CA_PROVINCE", 15: "RU_OBLAST", 54: "RU_OBLAST", 61: "RU_OBLAST", 126: "RU_OBLAST",
         318: "CN_PROVINCE", 150: "AU_STATE", 339: "JA_PREFECTURE", 5: "FI_KUNTA", 224: "FI_KUNTA"}


class LotwError(Exception):
    """word: translated by the page. detail: what TQSL or LoTW said."""

    def __init__(self, word, detail=""):
        super().__init__(word)
        self.word, self.detail = word, detail


def field(name, value):
    return "<%s:%d>%s" % (name, len(value), value) if value else ""


def adif_of(q):
    """Only what LoTW wants to know. My own place comes from the station location."""
    mhz = "%g" % round(q["freq"] / 1e6, 6) if q["freq"] else ""
    return "".join((field("CALL", q["call"]), field("QSO_DATE", q["time"][:10].replace("-", "")), field("TIME_ON", q["time"][11:19].replace(":", "")), field("BAND", q["band"].replace(" ", "")),
                    field("FREQ", mhz), field("FREQ_RX", q["freq_rx"]), field("MODE", q["mode"]), field("SUBMODE", q["submode"]), field("PROP_MODE", q["prop"]), field("SAT_NAME", q["sat"]))) + "<EOR>\n"


def mark(text):
    """Call, date and time from the text of a record that TQSL did not take."""
    found = dict(re.findall(r"^(\w+): (.*)$", text, re.M))
    return found.get("CALL", "").upper(), found.get("QSO_DATE", ""), found.get("TIME_ON", ""), found.get("BAND", "").lower()


class Lotw:
    def __init__(self, config, logbook, sim):
        self.config, self.log, self.sim = config, logbook, sim
        self.folder = os.path.join(config.dir, "tqsl")
        self.certs, self._wake, self._due, self._busy = [], asyncio.Event(), None, asyncio.Lock()
        self.last = None  # what became of the last action by itself: [word, detail]

    @property
    def conf(self):
        return self.config["services"]["lotw"]

    # -- the library ------------------------------------------------------

    async def _worker(self, what, data):
        os.makedirs(self.folder, 0o700, exist_ok=True)
        work = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.tqsl_worker", self.folder, what, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=64 * 1024 * 1024)
        work.stdin.write(json.dumps(data).encode() + b"\n")
        return work, await self._line(work)

    async def _line(self, work):
        try:
            raw = await asyncio.wait_for(work.stdout.readline(), 300)
            answer = json.loads(raw)
        except (asyncio.TimeoutError, ValueError):
            await self._end(work)
            raise LotwError("tqsl", "TQSL") from None
        if "error" in answer:
            await self._end(work)
            word, _, detail = answer["error"].partition(": ")
            raise LotwError(word, detail)
        return answer

    @staticmethod
    async def _end(work):
        try:
            work.stdin.close()
            await asyncio.wait_for(work.wait(), 5)
        except (asyncio.TimeoutError, OSError):
            work.kill()
            await work.wait()

    async def look(self):
        """Which certificates are there?"""
        if tqsl_worker.library() and os.path.isdir(os.path.join(self.folder, "certs")):
            work, answer = await self._worker("list", {})
            await self._end(work)
            self.certs = answer["certs"]

    async def take(self, p12, password):
        """The file of TQSL with the certificate, as base64."""
        async with self._busy:
            work, answer = await self._worker("take", {"p12": p12, "password": password})
            await self._end(work)
            self.certs = answer["certs"]
        if not self.certs:
            raise LotwError("tqsl_nocert")

    def cert(self):
        """The certificate for the own callsign, the one that is valid longest."""
        call = self.config["station"]["call"]
        good = [c for c in self.certs if c["call"] == call and not (c["expired"] or c["replaced"] or c["waiting"])]
        return max(good, key=lambda c: c["until"], default=None)

    def ready(self):
        return self.cert() is not None

    def can_ask(self):
        return bool(self.conf["user"] and self.conf["password"])

    def info(self):
        """For the settings page, without the password."""
        c, cert = self.conf, self.cert()
        return {"user": c["user"], "stored": bool(c["password"]), "auto": c["auto"], "state": c["state"], "state_wanted": bool(cert and cert["dxcc"] in STATE), "certs": self.certs, "ready": self.ready(),
                "library": bool(tqsl_worker.library()), "synced": c["synced"], "missing": self.log.count_unsent("lotw", cert["first"], cert["last"]) if cert else 0, "last": self.last}

    def save(self, new):
        old = self.conf
        user = str(new.get("user") or "").strip()[:60]
        password = str(new.get("password") or "")[:200] or (old["password"] if user == old["user"] else "")
        state = str(new.get("state") or "").strip().upper()
        if state and not re.fullmatch(r"[A-Z0-9]{1,4}", state):
            raise LotwError("invalid")
        fresh = user != old["user"]
        self.config["services"]["lotw"] = {**old, "user": user, "password": password if user else "", "auto": bool(new.get("auto")), "state": state, "stopped": "",
                                           **({"since": "", "since_call": "", "synced": 0} if fresh else {})}
        self.config.save()
        self._wake.set()

    # -- sending ----------------------------------------------------------

    def logged(self, qso_id):
        if self.conf["auto"] and self.ready() and not self.sim:
            self.log.set_upload(qso_id, "lotw", "wait")
            self._due = self._due or time.monotonic() + GATHER
            self._wake.set()

    def send(self, qso_id=None):
        """One QSO that the user has chosen, or all that have never been sent."""
        if self.sim:
            raise LotwError("sim")
        cert = self.cert()
        if not cert:
            raise LotwError("unset")
        if qso_id is None:
            count = self.log.queue_unsent("lotw", cert["first"], cert["last"])
        else:
            self.log.set_upload(qso_id, "lotw", "wait")
            count = 1
        self._due = time.monotonic()
        self._wake.set()
        return count

    def _place(self, cert, grid):
        s = self.config["station"]
        zones = {key: str(s.get(name) or "") for key, name in (("ITUZ", "itu"), ("CQZ", "cq"))}
        place = {"CALL": cert["call"], "DXCC": str(cert["dxcc"]), "GRIDSQUARE": grid, **{k: v for k, v in zones.items() if v.isdigit()}}
        if self.conf["state"] and cert["dxcc"] in STATE:
            place[STATE[cert["dxcc"]]] = self.conf["state"]
        return place

    async def _batch(self):
        """Signs and sends the QSOs that wait. Returns whether there are more."""
        cert, home = self.cert(), self.config["station"]["locator"]
        rows = self.log.all_waiting("lotw", BATCH)
        if not rows:
            return False
        if not cert:
            raise LotwError("tqsl_nocert")
        grid = rows[0]["mygrid"] or home  # a file is for one place only
        rows = [q for q in rows if (q["mygrid"] or home) == grid]
        with tempfile.TemporaryDirectory(dir=self.folder) as folder:
            path = os.path.join(folder, "log.adi")
            with open(path, "w", encoding="ascii", errors="replace") as file:
                file.write("EasyRIG\n<EOH>\n" + "".join(adif_of(q) for q in rows))
            work, answer = await self._worker("sign", {"adif": path, "place": self._place(cert, grid), "call": cert["call"], "dxcc": cert["dxcc"]})
            good = False
            try:
                if answer["count"]:
                    await self._post(answer["text"], cert["call"])
                good = True
                work.stdin.write(b"good\n")
                await self._line(work)
            finally:
                if not good:
                    work.stdin.write(b"bad\n")
                await self._end(work)
        refused = {mark(text): why for text, why in answer["refused"]}
        for q in rows:
            why = refused.get((q["call"], q["time"][:10].replace("-", ""), q["time"][11:19].replace(":", ""), q["band"].replace(" ", "").lower()))
            self.log.set_upload(q["id"], "lotw", "rejected" if why and why != "duplicate" else "ok", why if why and why != "duplicate" else "")
        return bool(self.log.all_waiting("lotw", 1))

    async def _request(self, method, url, most, seconds, **how):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=seconds, sock_connect=30), trust_env=True, headers={"User-Agent": "EasyRIG/" + __version__}) as http:
                async with http.request(method, url, allow_redirects=False, **how) as answer:
                    raw = bytearray()
                    async for part in answer.content.iter_chunked(1 << 17):
                        raw += part
                        if len(raw) > most:
                            raise LotwError("answer")
                    if answer.status != 200:
                        raise LotwError("network", "HTTP %d" % answer.status)
                    return raw.decode("utf-8", "replace")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            raise LotwError("network") from None  # the text of the error would hold the address with the password

    async def _post(self, text, call):
        form = aiohttp.FormData()
        name = "%s-%s.tq8" % (re.sub(r"[^a-z0-9]+", "-", call.lower()), time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
        form.add_field("upfile", gzip.compress(text.encode("utf-8")), filename=name, content_type="application/octet-stream")
        said = await self._request("POST", UPLOAD, 1_000_000, 300, data=form)
        if re.search(r"<!--\s*\.UPL\.\s*accepted\s*-->", said):
            return
        found = re.search(r"<!--\s*\.UPLMESSAGE\.\s*(.*?)-->", said, re.S)
        why = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", found[1])).split())[:200] if found else ""
        raise LotwError("refused" if re.search(r"\.UPL\.\s*rejected", said) else "answer", why)

    # -- confirmations ----------------------------------------------------

    async def sync(self, everything=False):
        """Fetches what has been confirmed since the last time. Returns how many QSOs were completed."""
        if self.sim:
            raise LotwError("sim")
        c, call = self.conf, self.config["station"]["call"]
        if not self.can_ask():
            raise LotwError("unset")
        async with self._busy:
            since = c["since"] if c["since"] and c.get("since_call") == call and not everything else "1945-11-15"
            text = await self._request("GET", REPORT, 200 * 1024 * 1024, 1800, params={
                "login": c["user"], "password": c["password"], "qso_query": "1", "qso_qsl": "yes", "qso_qsldetail": "yes", "qso_withown": "yes", "qso_owncall": call, "qso_qslsince": since})
            head = text[:20000]
            if not re.search(r"<eoh>", head, re.I):  # a web page with an explanation
                if re.search(r"password\s+incorrect", head, re.I):
                    self._stop("login")
                    raise LotwError("login")
                raise LotwError("busy" if re.search(r"request\s+limit", head, re.I) else "answer")
            count = await asyncio.get_running_loop().run_in_executor(None, lambda: self.log.import_text(text, known_only=True)) if re.search(r"<eor>", text, re.I) else {"known": 0, "filled": 0, "unknown": 0}
            newest = re.search(r"<APP_LoTW_LASTQSL:(\d+)[^>]*>", head, re.I)
            newest = head[newest.end():newest.end() + int(newest[1])].strip() if newest else ""
            now = self.conf
            if now["user"] == c["user"]:
                self.config["services"]["lotw"] = {**now, "since": newest if re.fullmatch(r"[\d :-]{10,19}", newest) else now["since"], "since_call": call, "synced": int(time.time()), "stopped": ""}
                self.config.save()
            return {key: count.get(key, 0) for key in ("known", "filled", "unknown")}

    def _stop(self, why):
        """A refused login is not tried again and again."""
        self.config["services"]["lotw"] = {**self.conf, "stopped": why}
        self.config.save()

    # -- by itself --------------------------------------------------------

    async def run(self):
        try:
            await self.look()
        except (LotwError, OSError) as err:
            log.warning("LoTW: %s", err)
        if self.log.all_waiting("lotw", 1):
            self._due = time.monotonic() + 30  # left over from the last time
        tried = 0
        while True:
            self._wake.clear()
            now = time.monotonic()
            if self._due is not None and self._due <= now and not self.sim:
                self._due = None
                try:
                    async with self._busy:
                        more = await self._batch()
                    self.last = ["sent", ""]
                    if more:
                        self._due = time.monotonic() + PAUSE
                except (LotwError, OSError) as err:
                    word, detail = getattr(err, "word", "tqsl"), getattr(err, "detail", str(err))
                    log.warning("LoTW: %s %s", word, detail)
                    self.last = [word, detail]
                    if word in ("network", "answer"):
                        self._due = time.monotonic() + GATHER
            if self.can_ask() and not self.sim and not self.conf["stopped"] and self.conf["synced"] and time.time() - self.conf["synced"] > DAY and now - tried > 3600:
                tried = now
                try:
                    await self.sync()
                    self.last = ["synced", ""]
                except LotwError as err:
                    log.warning("LoTW: %s", err.word)
                    self.last = [err.word, err.detail]
            wait = 600 if self._due is None else max(0.05, min(600, self._due - time.monotonic()))
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
