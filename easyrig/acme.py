"""Certificates from Let's Encrypt (ACME, RFC 8555), for names and for the public IP address, and always new ones in time.

Let's Encrypt looks at the address itself, either at port 443 (TLS-ALPN-01, RFC 8737) or at port 80 (HTTP-01). So one of the two
has to lead to EasyRIG from the internet. The work is done by openssl, as for the certificate that EasyRIG makes itself.
"""

import asyncio
import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import ssl
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .certs import CertError, _run, _write_private

log = logging.getLogger("easyrig.acme")
DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"
WHO = "https://api.ipify.org"  # tells the public address; only asked if no name leads to it
PATIENCE = 90  # seconds for one check
KINDS = ("tls-alpn-01", "http-01")
MOST = 5  # names
LATER = (3600, 6 * 3600, 24 * 3600)  # after a failure; Let's Encrypt allows only a few an hour
WORDS = {"rateLimited": "acme_limit", "dns": "acme_dns", "caa": "acme_dns", "connection": "acme_reach", "tls": "acme_reach", "unauthorized": "acme_reach", "incorrectResponse": "acme_reach",
         "rejectedIdentifier": "acme_name", "unsupportedIdentifier": "acme_name"}


class AcmeError(Exception):
    """The reason is a word that the page translates. detail: what Let's Encrypt said."""

    def __init__(self, word, detail=""):
        super().__init__(word)
        self.detail = detail


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def check_names(raw):
    """Names that a public authority can know."""
    names = list(dict.fromkeys(n.lower().rstrip(".") for n in re.split(r"[\s,;]+", str(raw or "")) if n))
    for name in names:
        name = re.sub(r"^https?://", "", name)
        if not re.fullmatch(r"(?=.{4,190}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", name) or re.search(r"\.(local|lan|home|internal|intranet|localhost|arpa|test|example|invalid)$", name):
            raise ValueError("acme_local")
    if len(names) > MOST:
        raise ValueError("acme_name")
    return [re.sub(r"^https?://", "", n) for n in names]


def is_address(name):
    try:
        return bool(ipaddress.ip_address(name))
    except ValueError:
        return False


def public_address(names):
    """Where the names lead to, as far as that is an address in the internet. Else a service says it."""
    for name in names:
        try:
            for *_, place in socket.getaddrinfo(name, 443, socket.AF_INET, socket.SOCK_STREAM):
                if ipaddress.ip_address(place[0]).is_global:
                    return place[0]
        except OSError:
            continue
    try:
        with urllib.request.urlopen(WHO, timeout=15) as answer:
            found = answer.read(100).decode("ascii", "replace").strip()
        if ipaddress.ip_address(found).is_global:
            return found
    except (OSError, ValueError):
        pass
    raise AcmeError("acme_ip")


def greeting(name):
    """What a server is asked for when Let's Encrypt wants to see the proof."""
    return ipaddress.ip_address(name).reverse_pointer if is_address(name) else name


def proof(name, answer):
    """A certificate that only holds the answer for TLS-ALPN-01."""
    with tempfile.TemporaryDirectory() as folder:
        conf, key, cert = (Path(folder) / n for n in ("conf", "key", "cert"))
        conf.write_text("[req]\ndistinguished_name = dn\nprompt = no\nx509_extensions = v3\n[dn]\nCN = EasyRIG\n[v3]\nsubjectAltName = %s:%s\n1.3.6.1.5.5.7.1.31 = critical,DER:04:20:%s\n" % (
            "IP" if is_address(name) else "DNS", name, hashlib.sha256(answer.encode()).hexdigest()))
        _write_private(key, _run("ecparam", "-name", "prime256v1", "-genkey", "-noout"))
        _run("req", "-x509", "-new", "-sha256", "-key", str(key), "-out", str(cert), "-days", "2", "-config", str(conf))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
    context.set_alpn_protocols(["acme-tls/1"])
    return context


class Client:
    """Talks to the authority. Everything here waits, so it belongs into a thread."""

    def __init__(self, key, directory=""):
        self.key, self.nonce, self.account = Path(key), "", ""
        if not self.key.exists():
            _write_private(self.key, _run("ecparam", "-name", "prime256v1", "-genkey", "-noout"))
        point = base64.b64decode("".join(_run("pkey", "-in", str(self.key), "-pubout").split("-----")[2].split()))[-64:]
        self.jwk = {"crv": "P-256", "kty": "EC", "x": b64(point[:32]), "y": b64(point[32:])}
        self.thumb = b64(hashlib.sha256(json.dumps(self.jwk, sort_keys=True, separators=(",", ":")).encode()).digest())
        self.places = self._open(directory or os.environ.get("EASYRIG_ACME") or DIRECTORY)[0]

    def _open(self, url, data=None):
        """(content, headers)"""
        ask = urllib.request.Request(url, data, {"User-Agent": "EasyRIG", **({"Content-Type": "application/jose+json"} if data else {})})
        try:
            with urllib.request.urlopen(ask, timeout=30) as answer:
                raw, heads = answer.read(1_000_000), answer.headers
        except urllib.error.HTTPError as err:
            raw, heads = err.read(100_000), err.headers
            self.nonce = heads.get("Replay-Nonce") or ""
            try:
                said = json.loads(raw)
            except ValueError:
                raise AcmeError("acme_net", "HTTP %d" % err.code) from None
            raise self._problem(said) from None
        except (OSError, ValueError) as err:
            raise AcmeError("acme_net", str(getattr(err, "reason", err))) from None
        self.nonce = heads.get("Replay-Nonce") or self.nonce
        if "json" in heads.get("Content-Type", ""):
            return json.loads(raw), heads
        return raw.decode("ascii", "replace"), heads

    @staticmethod
    def _problem(said):
        first = (said.get("subproblems") or [said])[0]
        kind = str(first.get("type") or said.get("type") or "").rsplit(":", 1)[-1]
        error = AcmeError(WORDS.get(kind, "acme_other"), str(first.get("detail") or said.get("detail") or kind)[:300])
        error.kind = kind
        return error

    def _sign(self, data):
        """openssl packs the two numbers into DER, here they are needed as they are."""
        with tempfile.NamedTemporaryFile() as out:
            _run("dgst", "-sha256", "-sign", str(self.key), "-out", out.name, data=data)
            der = Path(out.name).read_bytes()
        parts, at = [], 2
        for _ in range(2):
            size = der[at + 1]
            parts.append(der[at + 2:at + 2 + size].lstrip(b"\0").rjust(32, b"\0"))
            at += 2 + size
        return b"".join(parts)

    def ask(self, url, payload=None):
        """payload None: only read it"""
        for attempt in range(3):
            if not self.nonce:
                self._open(self.places["newNonce"])
            head = {"alg": "ES256", "nonce": self.nonce, "url": url, **({"kid": self.account} if self.account else {"jwk": self.jwk})}
            self.nonce = ""
            parts = b64(json.dumps(head).encode()), "" if payload is None else b64(json.dumps(payload).encode())
            try:
                return self._open(url, json.dumps({"protected": parts[0], "payload": parts[1], "signature": b64(self._sign(".".join(parts)))}).encode())
            except AcmeError as err:
                if getattr(err, "kind", "") != "badNonce" or attempt == 2:
                    raise

    def _wait(self, url, first, goal):
        until, now = time.monotonic() + PATIENCE, first
        while now["status"] not in goal:
            if now["status"] == "invalid":
                raise self._problem(next((c["error"] for c in now.get("challenges", []) if c.get("error")), now.get("error") or {}))
            if time.monotonic() > until:
                raise AcmeError("acme_reach", "timeout")
            time.sleep(2)
            now = self.ask(url)[0]
        return now

    def order(self, names, kind, show):
        """(certificates, key). show(kind, name, token, answer): has to be seen from outside from then on."""
        if not self.account:
            self.account = self.ask(self.places["newAccount"], {"termsOfServiceAgreed": True})[1]["Location"]
        profile = {"profile": "shortlived"} if any(map(is_address, names)) and "shortlived" in self.places.get("meta", {}).get("profiles", {}) else {}
        order, heads = self.ask(self.places["newOrder"], {"identifiers": [{"type": "ip" if is_address(n) else "dns", "value": n} for n in names], **profile})
        place = heads["Location"]
        for url in order["authorizations"]:
            grant = self.ask(url)[0]
            if grant["status"] == "valid":
                continue
            task = next((c for c in grant["challenges"] if c["type"] == kind), None)
            if not task:
                raise AcmeError("acme_other", kind)
            show(kind, grant["identifier"]["value"], task["token"], task["token"] + "." + self.thumb)
            self.ask(task["url"], {})
            self._wait(url, self.ask(url)[0], ("valid",))
        key = _run("ecparam", "-name", "prime256v1", "-genkey", "-noout")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "key"
            _write_private(path, key)
            request = _run("req", "-new", "-sha256", "-key", str(path), "-subj", "/", "-addext", "subjectAltName=" + ",".join(("IP:" if is_address(n) else "DNS:") + n for n in names))
        order = self._wait(place, self.ask(place)[0], ("ready", "valid"))
        if order["status"] == "ready":
            order = self._wait(place, self.ask(order["finalize"], {"csr": b64(base64.b64decode("".join(request.split("-----")[2].split())))})[0], ("valid",))
        return self.ask(order["certificate"])[0], key


def check_settings(raw):
    names = check_names(raw.get("names"))
    on, ip = raw.get("on") is True, raw.get("ip") is True
    if on and not names and not ip:
        raise ValueError("acme_name")
    if on and raw.get("agreed") is not True:
        raise ValueError("acme_agree")
    return {"on": on, "names": names, "ip": ip, "agreed": raw.get("agreed") is True}


class Keeper:
    """Gets the certificates and renews them. "own": for the names, "ip": for the address, which only gets one for six days."""

    def __init__(self, config, certs, told):
        self.config, self.certs, self.told = config, certs, told
        self.tokens, self.busy, self.state = {}, False, {}  # token -> answer for port 80; slot -> what went wrong
        self._lock = asyncio.Lock()

    def _show(self, kind, name, token, answer):
        if kind == "http-01":
            self.tokens[token] = answer
        else:
            self.certs.proofs[greeting(name)] = proof(name, answer)

    def _get(self, names):
        client, trouble = Client(self.certs.dir / "acme.key"), None
        for kind in KINDS:
            try:
                return client.order(names, kind, self._show)
            except AcmeError as err:
                log.info("%s over %s: %s %s", ", ".join(names), kind, err, err.detail)
                trouble = trouble or err
                if str(err) != "acme_reach":
                    raise
            finally:
                self.tokens.clear()
                self.certs.proofs.clear()
        raise trouble

    def _wanted(self, slot):
        conf = self.config["acme"]
        if slot == "own":
            return conf["names"]
        return [public_address(conf["names"])] if conf["ip"] else []

    def _slot(self, slot):
        """Renew this one if it is time. Returns the names if there is a new one."""
        names = self._wanted(slot)
        if not names or self.certs.fresh(slot, names):
            return None
        certs, key = self._get(names)
        self.certs.store(slot, certs, key)
        return names

    async def look(self, force=False):
        """Is something due? After a failure it waits longer and longer, unless somebody has just asked for it."""
        conf = self.config["acme"]
        if not conf["on"] or self._lock.locked():
            return
        async with self._lock:
            for slot in ("own", "ip"):
                was, now = self.state.get(slot, {}), time.monotonic()
                if not force and was.get("error") and now < was["next"]:
                    continue
                self.busy = True
                try:
                    names = await asyncio.get_running_loop().run_in_executor(None, self._slot, slot)
                    self.state.pop(slot, None)
                    if names:
                        log.info("new certificate for %s", ", ".join(names))
                except Exception as err:  # the web page must go on, whatever happens here
                    word, fails = str(err) if isinstance(err, (AcmeError, CertError)) else "acme_other", was.get("fails", 0) + 1
                    log.warning("certificate (%s): %s %s", slot, err, getattr(err, "detail", ""))
                    self.state[slot] = {"error": word, "detail": getattr(err, "detail", "") or ("" if isinstance(err, (AcmeError, CertError)) else str(err)[:300]), "fails": fails, "next": now + LATER[min(fails, len(LATER)) - 1]}
                finally:
                    self.busy = False
                    self.told()

    async def watch(self):
        await asyncio.sleep(60 + secrets.randbelow(240))  # not everybody at the same moment
        while True:
            await self.look()
            await asyncio.sleep(1800)

    def info(self):
        return {**self.config["acme"], "busy": self.busy or self._lock.locked(), "trouble": {k: {"error": v["error"], "detail": v["detail"]} for k, v in self.state.items()}}
