"""Name, location and locator of a station from QRZ.com and HamQTH, with the user's own accounts."""

import asyncio
import logging
import re
import time
import xml.etree.ElementTree as ElementTree

import aiohttp

from . import __version__

log = logging.getLogger("easyrig")
SERVICES = ("qrz", "hamqth")  # asked in this order
NAMES = {"qrz": "QRZ.com", "hamqth": "HamQTH"}
URLS = {"qrz": "https://xmldata.qrz.com/xml/current/", "hamqth": "https://www.hamqth.com/xml.php"}
KEEP = 24 * 3600
FIELDS = ("name", "qth", "locator")


class LookupFailed(Exception):
    """The reason is a word that the page translates: password, blocked, network or answer."""


class SessionEnded(Exception):
    pass


def parse_xml(raw):
    """All elements of the answer as one dict, without namespaces."""
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise LookupFailed("answer")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        raise LookupFailed("answer")
    return {el.tag.rsplit("}", 1)[-1].lower(): (el.text or "").strip() for el in root.iter()}


def tidy(text):
    """Many entries are written in capitals only."""
    text = " ".join(text.split())[:60]
    return text.title() if text.isupper() else text


def grid(text):
    return text[:4].upper() + text[4:6].lower() if re.match(r"[A-Ra-r]{2}\d{2}([A-Xa-x]{2}|$)", text) else ""


class Lookup:
    def __init__(self, config):
        self.config = config
        self.reset()

    def reset(self):
        self._sessions, self._failed, self._cache = {}, {}, {}
        self._limited = False
        self._locks = {service: asyncio.Lock() for service in SERVICES}

    def info(self):
        """For the settings page; passwords never leave the server."""
        return {s: {"user": self.config["services"][s]["user"], "stored": bool(self.config["services"][s]["password"])} for s in SERVICES}

    def configured(self):
        return [s for s in SERVICES if self.config["services"][s]["user"] and self.config["services"][s]["password"]]

    async def _ask(self, service, params):
        # QRZ.com takes the password in the body, HamQTH only documents it in the address. Never log either.
        method = {"qrz": "POST", "hamqth": "GET"}[service]
        how = {"data": params} if method == "POST" else {"params": params}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), trust_env=True,
                                             headers={"User-Agent": "EasyRIG/" + __version__}) as http:
                async with http.request(method, URLS[service], allow_redirects=False, **how) as answer:
                    if answer.status != 200:
                        raise LookupFailed("network")
                    raw = b""
                    async for part in answer.content.iter_chunked(65536):
                        raw += part
                        if len(raw) > 300_000:
                            raise LookupFailed("answer")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise LookupFailed("network") from None
        return parse_xml(raw)

    async def _login(self, service):
        if service in self._sessions:
            return self._sessions[service]
        if service in self._failed:
            raise LookupFailed(self._failed[service])  # asking again with a wrong password gets the account blocked
        account = self.config["services"][service]
        if service == "qrz":
            data = await self._ask(service, {"username": account["user"], "password": account["password"], "agent": "EasyRIG-" + __version__})
            session = data.get("key")
            self._limited = "non-subscriber" in data.get("subexp", "").lower()
        else:
            data = await self._ask(service, {"u": account["user"], "p": account["password"]})
            session = data.get("session_id")
        if not session:
            error = data.get("error", "").lower()
            reason = "blocked" if "refused" in error else "password" if "password" in error or "username" in error else "answer"
            if reason != "answer":
                self._failed[service] = reason
            log.warning("%s: login failed (%s)", NAMES[service], reason)
            raise LookupFailed(reason)
        self._sessions[service] = session
        return session

    async def _query(self, service, call):
        session = await self._login(service)
        if service == "qrz":
            data = await self._ask(service, {"s": session, "callsign": call})
        else:
            data = await self._ask(service, {"id": session, "callsign": call, "prg": "EasyRIG"})
        error = data.get("error", "").lower()
        if "not found" in error:
            return {}
        if "refused" in error:
            self._failed[service] = "blocked"
            self._sessions.pop(service, None)
            raise LookupFailed("blocked")
        if error or (service == "qrz" and not data.get("key")):
            self._sessions.pop(service, None)
            raise SessionEnded
        if service == "qrz":
            # Without coordinates of its own QRZ.com reports the middle of the country, which is no locator.
            place = data.get("grid", "") if data.get("geoloc", "").lower() not in ("dxcc", "none", "state") else ""
            return {"name": tidy(data.get("nickname") or data.get("fname", "")), "qth": tidy(data.get("addr2", "")), "locator": grid(place)}
        return {"name": tidy(data.get("nick") or data.get("adr_name", "")), "qth": tidy(data.get("qth") or data.get("adr_city", "")),
                "locator": grid(data.get("grid", ""))}

    async def _one(self, service, call):
        async with self._locks[service]:
            kept = self._cache.get((service, call))
            if kept and kept[0] > time.monotonic():
                return kept[1]
            try:
                found = await self._query(service, call)
            except SessionEnded:
                try:
                    found = await self._query(service, call)
                except SessionEnded:
                    raise LookupFailed("answer")
            if len(self._cache) > 1000:
                self._cache.clear()
            self._cache[service, call] = (time.monotonic() + KEEP, found)
            return found

    async def find(self, call):
        """The second service fills what the first one does not know."""
        call = call.upper()
        base = max(call.split("/"), key=len)
        found, sources, errors = {}, [], {}
        for service in self.configured():
            if all(found.get(f) for f in FIELDS):
                break
            try:
                data = await self._one(service, base)
            except LookupFailed as err:
                errors[service] = str(err)
                continue
            new = {f: v for f, v in data.items() if v and not found.get(f)}
            if new:
                found.update(new)
                sources.append(NAMES[service])
        if "/" in call:
            found = {f: v for f, v in found.items() if f == "name"}  # portable: not at the home location
        return {"found": found, "sources": sources if found else [], "errors": errors}

    async def test(self, which=SERVICES):
        """Log in to these services, as far as they are set up, and say how it went."""
        result = {}
        for service in self.configured():
            if service not in which:
                continue
            async with self._locks[service]:
                self._failed.pop(service, None)
                self._sessions.pop(service, None)
                try:
                    await self._login(service)
                    result[service] = "limited" if service == "qrz" and self._limited else "ok"
                except LookupFailed as err:
                    result[service] = str(err)
        return result
