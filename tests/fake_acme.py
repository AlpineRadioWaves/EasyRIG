"""A small authority that talks ACME as Let's Encrypt does: looks at the signatures, at the proof on TLS or HTTP, and signs."""

import base64
import hashlib
import http.server
import json
import socket
import ssl
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path


def raw(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class FakeAcme:
    def __init__(self, folder, tls, web):
        """folder: with middle.crt and middle.key, see chain() of the tests. tls, web: the ports that are looked at, 0: closed."""
        self.folder, self.tls, self.web, self.seen, self.orders, self.refuse, self.count, self.jwk = Path(folder), tls, web, [], {}, None, 0, None
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, code, content, kind="application/json", **more):
                body = content.encode() if isinstance(content, str) else json.dumps(content).encode()
                self.send_response(code)
                fake.count += 1
                fake.nonce = "n%d" % fake.count
                for key, value in {"Content-Type": kind, "Content-Length": str(len(body)), "Replay-Nonce": fake.nonce, **more}.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/dir":
                    return self.reply(200, {**{k: fake.url + "/" + k for k in ("newNonce", "newAccount", "newOrder")}, "meta": {"profiles": {"shortlived": "x", "classic": "y"}}})
                self.reply(200, "", "text/plain")

            def do_POST(self):
                said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                head = json.loads(raw(said["protected"]))
                assert head["url"] == fake.url + self.path and head["nonce"] == fake.nonce, head
                fake.jwk = head.get("jwk") or fake.jwk
                assert ("jwk" in head) == (self.path == "/newAccount")
                fake.check(said)
                if fake.count % 4 == 3:  # now and then, as the real one
                    return self.reply(400, {"type": "urn:ietf:params:acme:error:badNonce", "detail": "again"}, "application/problem+json")
                code, content, kind = fake.answer(self.path, json.loads(raw(said["payload"])) if said["payload"] else None)
                self.reply(code, content, kind, **({"Location": "%s/order/%d" % (fake.url, len(fake.orders) - 1) if self.path == "/newOrder" else fake.url + "/account"} if code == 201 else {}))

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.http.server_port
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()

    def check(self, said):
        """The signature, with the key of the account."""
        x, y, sign = raw(self.jwk["x"]), raw(self.jwk["y"]), raw(said["signature"])
        whole = lambda n: (lambda b: b"\x02" + bytes([len(b)]) + b)(n.lstrip(b"\0") if n.lstrip(b"\0")[0] < 128 else b"\0" + n.lstrip(b"\0"))
        der = whole(sign[:32]) + whole(sign[32:])
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "sig").write_bytes(b"\x30" + bytes([len(der)]) + der)
            (Path(d) / "pub").write_bytes(bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004") + x + y)
            subprocess.run(["openssl", "dgst", "-sha256", "-verify", d + "/pub", "-keyform", "DER", "-signature", d + "/sig"], input=(said["protected"] + "." + said["payload"]).encode(), check=True, capture_output=True)
        self.thumb = base64.urlsafe_b64encode(hashlib.sha256(json.dumps(self.jwk, sort_keys=True, separators=(",", ":")).encode()).digest()).rstrip(b"=").decode()

    def look(self, kind, name, token):
        """Goes there as somebody from the internet."""
        want = token + "." + self.thumb
        try:
            if kind == "http-01":
                return urllib.request.urlopen("http://127.0.0.1:%d/.well-known/acme-challenge/%s" % (self.web, token), timeout=5).read().decode() == want
            context = ssl.create_default_context()
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
            context.set_alpn_protocols(["acme-tls/1"])
            with socket.create_connection(("127.0.0.1", self.tls), 5) as plain, context.wrap_socket(plain, server_hostname=name) as s:
                return s.selected_alpn_protocol() == "acme-tls/1" and hashlib.sha256(want.encode()).digest() in s.getpeercert(True)
        except OSError:
            return False

    def answer(self, path, payload):
        what, _, rest = path[1:].partition("/")
        if what == "newAccount":
            assert payload["termsOfServiceAgreed"]
            return 201, {"status": "valid"}, "application/json"
        if what == "newOrder":
            if self.refuse:
                return 429, {"type": "urn:ietf:params:acme:error:" + self.refuse, "detail": "not now"}, "application/problem+json"
            n = str(len(self.orders))
            self.orders[n] = {"status": "pending", "names": payload["identifiers"], "profile": payload.get("profile"), "proved": {}}
            return 201, self.order(n), "application/json"
        n, _, i = rest.partition("/")
        order = self.orders[n]
        if what == "authz":
            return 200, self.grant(n, i), "application/json"
        if what in ("tls-alpn-01", "http-01"):
            name = order["names"][int(i)]
            asked = ".".join(reversed(name["value"].split("."))) + ".in-addr.arpa" if name["type"] == "ip" else name["value"]
            order["proved"][i] = self.look(what, asked, "token%s-%s" % (n, i))
            self.seen.append((what, name["value"], order["proved"][i]))
            order["status"] = "invalid" if not all(order["proved"].values()) else "ready" if len(order["proved"]) == len(order["names"]) else "pending"
            return 200, {"status": "processing"}, "application/json"
        if what == "finalize":
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "csr").write_bytes(raw(payload["csr"]))
                names = ",".join(("IP:" if x["type"] == "ip" else "DNS:") + x["value"] for x in order["names"])
                (Path(d) / "ext").write_text("subjectAltName=critical," + names + "\n")
                order["cert"] = subprocess.run(["openssl", "x509", "-req", "-inform", "DER", "-in", d + "/csr", "-days", "6" if order["profile"] else "64", "-extfile", d + "/ext", "-set_serial", "7",
                                                "-CA", str(self.folder / "middle.crt"), "-CAkey", str(self.folder / "middle.key")], check=True, capture_output=True, text=True).stdout + (self.folder / "middle.crt").read_text()
            order["status"] = "valid"
        if what == "cert":
            return 200, order["cert"], "application/pem-certificate-chain"
        return 200, self.order(n), "application/json"

    def grant(self, n, i):
        proved = self.orders[n]["proved"].get(i)
        status = "pending" if proved is None else "valid" if proved else "invalid"
        return {"status": status, "identifier": self.orders[n]["names"][int(i)], "challenges": [
            {"type": k, "url": "%s/%s/%s/%s" % (self.url, k, n, i), "token": "token%s-%s" % (n, i), **({"error": {"type": "urn:ietf:params:acme:error:connection", "detail": "refused"}} if proved is False else {})} for k in ("http-01", "tls-alpn-01", "dns-01")]}

    def order(self, n):
        order = self.orders[n]
        return {"status": order["status"], "authorizations": ["%s/authz/%s/%d" % (self.url, n, i) for i in range(len(order["names"]))], "finalize": "%s/finalize/%s" % (self.url, n), "certificate": "%s/cert/%s" % (self.url, n)}
