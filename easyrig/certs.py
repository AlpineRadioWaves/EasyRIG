"""HTTPS for a device without a public name.

Every installation makes its own small certificate authority (CA) once and signs
the web server's certificate with it. Users install the CA certificate on their
devices one time; the server certificate can then be renewed without a new warning.
The CA is limited to local names and private addresses.
"""

import datetime
import ipaddress
import os
import re
import secrets
import socket
import ssl
import subprocess
from pathlib import Path

CA_DAYS = 3650
SERVER_DAYS = 730  # Apple devices refuse more than 825 days
RENEW_BEFORE = datetime.timedelta(days=30)
NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
        "169.254.0.0/16", "127.0.0.0/8", "fc00::/7", "::1/128"]
_NETS = [ipaddress.ip_network(n) for n in NETS]


class CertError(Exception):
    """The reason is a word that the page translates."""


def _run(*args, data=None, password=""):
    done = subprocess.run(["openssl", *args], capture_output=True, text=True, input=data, env={**os.environ, "EASYRIG_PASS": password})
    if done.returncode:
        raise RuntimeError("openssl %s: %s" % (args[0], done.stderr.strip()[-400:]))
    return done.stdout


def _write_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def host_label():
    name = socket.gethostname().split(".")[0].lower()
    return name if re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", name) else "easyrig"


def local_addresses():
    """Private addresses of this computer, the one used for the network first."""
    found = []
    for family, target in ((socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))  # sends nothing, only picks the route
                found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        out = subprocess.run(["ip", "-o", "addr"], capture_output=True, text=True).stdout
        found += re.findall(r"inet6? ([0-9a-fA-F.:]+)", out)
    except OSError:
        pass
    result = []
    for text in found:
        address = ipaddress.ip_address(text)
        if address.is_loopback or address.is_link_local:
            continue
        if any(address in net for net in _NETS if net.version == address.version):
            if text not in result:
                result.append(text)
    return result


CERT = re.compile(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)
KEY = re.compile(r"-----BEGIN ((?:RSA |EC |ENCRYPTED )?PRIVATE KEY)-----.+?-----END \1-----", re.S)


def _try(*args, data, password=""):
    """What openssl makes of these bytes, or ''."""
    done = subprocess.run(["openssl", *args], capture_output=True, input=data, env={**os.environ, "EASYRIG_PASS": password})
    return "" if done.returncode else done.stdout.decode("ascii", "replace")


def _unpack(files, password):
    """Certificates and keys as text, whatever kind of file they come in: PEM, DER or PKCS#12."""
    certs, keys, locked = [], [], False
    for data in files:
        if b"-----BEGIN" in data:
            text = data.decode("latin-1").replace("\r\n", "\n")
        else:
            text = _try("x509", "-inform", "DER", data=data)
            for old in ((), ("-legacy",)):  # older programs make files that openssl 3 only reads when told so
                text = text or _try("pkcs12", *old, "-nodes", "-passin", "env:EASYRIG_PASS", data=data, password=password)
            text = text or _try("pkey", "-inform", "DER", "-passin", "env:EASYRIG_PASS", data=data, password=password or "-")  # last: it would only take the key out of a PKCS#12 file
            locked = locked or not text and data[:1] == b"\x30"
        certs += CERT.findall(text)
        keys += [m.group(0) for m in KEY.finditer(text)]
    plain = []
    for key in keys:
        open_ = _try("pkey", "-passin", "env:EASYRIG_PASS", data=key.encode(), password=password or "-")
        locked = locked or not open_
        plain += [open_] if open_ else []
    if locked and not (certs and plain):
        raise CertError("tls_pass")
    return list(dict.fromkeys(certs)), plain


def _facts(cert):
    text = _run("x509", "-noout", "-subject", "-issuer", "-nameopt", "RFC2253", data=cert)
    subject, issuer = (re.search(r"^%s=\s*(.*)$" % what, text, re.M)[1] for what in ("subject", "issuer"))
    return subject, issuer


def names_of(cert):
    """The names and addresses in a certificate."""
    try:
        text = _run("x509", "-noout", "-ext", "subjectAltName", data=cert)
    except RuntimeError:
        return []
    return [n.lower() for n in re.findall(r"(?:DNS|IP Address):([^,\s]+)", text)]


def covers(names, host):
    """Is this certificate good for that name? *.example.org stands for one part."""
    host = host.lower().rstrip(".")
    return host in names or "." in host and "*." + host.split(".", 1)[1] in names


def check_upload(files, password=""):
    """(certificate with what belongs to it, key), ready for the web server. Raises CertError."""
    certs, keys = _unpack(files, password)
    if not certs:
        raise CertError("tls_cert")
    if not keys:
        raise CertError("tls_key")
    public = {_run("x509", "-noout", "-pubkey", data=c): c for c in reversed(certs)}
    found = next(((public[p], k) for k in keys for p in [_run("pkey", "-pubout", data=k)] if p in public), None)
    if not found:
        raise CertError("tls_pair")
    leaf, key = found
    chain, facts = [leaf], {c: _facts(c) for c in certs}
    while facts[chain[-1]][0] != facts[chain[-1]][1]:  # up to the top, in order; the last one signs itself and is not needed
        above = next((c for c in certs if c not in chain and facts[c][0] == facts[chain[-1]][1] != facts[c][1]), None)
        if not above:
            break
        chain.append(above)
    now = Certificates._now()
    begun, until = Certificates._dates(leaf)
    if not begun <= now + datetime.timedelta(days=1) or until <= now:
        raise CertError("tls_old")
    if not names_of(leaf):
        raise CertError("tls_names")
    return "\n".join(chain) + "\n", key


def _outer(name):
    """Is that an address, and one in the internet (True) or at home (False)? None: a name."""
    try:
        return ipaddress.ip_address(name).is_global
    except ValueError:
        return None


class Certificates:
    def __init__(self, data_dir):
        self.dir = Path(data_dir) / "tls"
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.ca_key, self.ca = self.dir / "ca.key", self.dir / "ca.crt"
        self.key, self.cert = self.dir / "server.key", self.dir / "server.crt"
        self.own_key, self.own_cert = self.dir / "own.key", self.dir / "own.crt"  # uploaded by the administrator, or from Let's Encrypt
        self._more = {}  # "own", and "ip" for the public address -> (names, context)
        self.proofs, self._mains = {}, []  # what Let's Encrypt wants to see, by name; and the contexts of the web server

    def names(self):
        host = host_label()
        names = ["easyrig.local", host, host + ".local", "localhost", "127.0.0.1", "::1"]
        return list(dict.fromkeys(names + local_addresses()))

    def ensure(self):
        """Create or renew what is missing or outdated. True if something changed."""
        if not (self.ca.exists() and self.ca_key.exists()) or self._ca_outdated():
            self._make_ca()
            self._make_server()
            return True
        if not (self.cert.exists() and self.key.exists()) or self._server_outdated():
            self._make_server()
            return True
        return False

    def info(self):
        return {"until": self._until(self.cert).date().isoformat(), "names": self._cert_names(),
                "fingerprint": self._fingerprint(self.ca)}

    # -- uploaded by the administrator -------------------------------------

    def context(self):
        """For the web server. Whoever asks for a name of the uploaded certificate gets that one. All others, and with that the local
        names and addresses, get the one of EasyRIG: so nobody is shut out by a wrong certificate."""
        self._mains = [self._main(False), self._main(True)]
        for slot in ("own", "ip"):
            try:
                self._load(slot)
            except (OSError, ssl.SSLError, RuntimeError):
                self._more.pop(slot, None)  # the one of EasyRIG still works
        return self._mains[0]

    def outside(self):
        """The same for connections from the internet: there the public address counts, at home the local ones."""
        return self._mains[1]

    def reload(self):
        """After the one of EasyRIG has been renewed."""
        for main in self._mains:
            main.load_cert_chain(self.cert, self.key)

    def _main(self, outside):
        main = self._own_context(self.cert, self.key)

        def choose(connection, name, _):
            proof = self.proofs.get((name or "").lower())
            if proof:
                connection.context = proof
                return
            for names, context in list(self._more.values()):
                # Whoever comes by an address instead of a name does not say so.
                if covers(names, name) if name else any(_outer(n) is outside for n in names):
                    connection.context = context
                    return

        main.sni_callback = choose
        return main

    def _own_context(self, cert, key):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        return context

    def _paths(self, slot):
        return self.dir / (slot + ".crt"), self.dir / (slot + ".key")

    def _load(self, slot):
        cert, key = self._paths(slot)
        if cert.exists() and key.exists():
            self._more[slot] = names_of(cert.read_text()), self._own_context(cert, key)
        else:
            self._more.pop(slot, None)

    def upload(self, files, password=""):
        self._keep("own", *check_upload(files, password))

    def store(self, slot, certs, key):
        """From Let's Encrypt"""
        self._keep(slot, *check_upload([certs.encode(), key.encode()]))

    def _keep(self, slot, cert, key):
        paths = self._paths(slot)
        new = self.dir / "new.crt", self.dir / "new.key"
        try:
            _write_private(new[0], cert)
            _write_private(new[1], key)
            self._own_context(*new)  # does the web server take it?
            os.replace(new[1], paths[1])
            os.replace(new[0], paths[0])
        except ssl.SSLError:
            raise CertError("tls_bad") from None
        finally:
            for path in new:
                path.unlink(missing_ok=True)
        self._load(slot)

    def drop(self, slot="own"):
        self._more.pop(slot, None)
        for path in self._paths(slot):
            path.unlink(missing_ok=True)

    def fresh(self, slot, names):
        """Is it for these names, and is more than a third of its time left? That suits all lengths, they get shorter over the years."""
        if slot not in self._more or set(self._more[slot][0]) != set(names):
            return False
        begun, until = self._dates(self._paths(slot)[0].read_text())
        return until - self._now() > (until - begun) / 3

    def own_info(self, slot="own"):
        """None, or what the page shows of it. alone: what lies between it and a known authority may be missing."""
        if slot not in self._more:
            return None
        text = self._paths(slot)[0].read_text()
        subject, issuer = _facts(CERT.search(text)[0])
        by = dict(part.split("=", 1) for part in re.split(r"(?<!\\),", issuer) if "=" in part)
        until = self._dates(text)[1]
        return {"names": self._more[slot][0], "until": until.date().isoformat(), "days": (until - self._now()).days, "by": ", ".join(filter(None, (by.get("O"), by.get("CN")))) or issuer,
                "alone": len(CERT.findall(text)) < 2 and subject != issuer}

    def own_days(self):
        """Days that the uploaded one is still good for, or None."""
        return (self._dates(self.own_cert.read_text())[1] - self._now()).days if "own" in self._more else None

    # -- details ----------------------------------------------------------

    @staticmethod
    def _dates(cert):
        text = _run("x509", "-noout", "-startdate", "-enddate", data=cert)
        return [datetime.datetime.strptime(d.strip(), "%b %d %H:%M:%S %Y GMT") for d in re.findall(r"=(.*)", text)]

    @staticmethod
    def _until(path):
        text = _run("x509", "-in", str(path), "-noout", "-enddate").split("=", 1)[1].strip()
        return datetime.datetime.strptime(text, "%b %d %H:%M:%S %Y GMT")

    @staticmethod
    def _fingerprint(path):
        return _run("x509", "-in", str(path), "-noout", "-fingerprint", "-sha256").split("=", 1)[1].strip()

    @staticmethod
    def _now():
        return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    def _cert_names(self):
        try:
            return (self.dir / "server.names").read_text().split()
        except OSError:
            return []

    def _ca_outdated(self):
        try:
            host = (self.dir / "ca.host").read_text().strip()
        except OSError:
            host = ""
        # The CA must outlive the server certificates it signs.
        return host != host_label() or self._until(self.ca) - self._now() < datetime.timedelta(days=60)

    def _server_outdated(self):
        missing = set(self.names()) - set(self._cert_names())
        return bool(missing) or self._until(self.cert) - self._now() < RENEW_BEFORE

    def _make_ca(self):
        host = host_label()
        permitted = ["permitted;DNS.0 = local", "permitted;DNS.1 = localhost", "permitted;DNS.2 = " + host]
        for i, net in enumerate(_NETS):
            permitted.append("permitted;IP.%d = %s/%s" % (i, net.network_address, net.netmask))
        conf = self.dir / "ca.cnf"
        conf.write_text("\n".join([
            "[req]", "distinguished_name = dn", "x509_extensions = v3", "prompt = no",
            "[dn]", "O = EasyRIG", "CN = EasyRIG %s %s" % (host, secrets.token_hex(3)),
            "[v3]", "basicConstraints = critical,CA:TRUE,pathlen:0",
            "keyUsage = critical,keyCertSign,cRLSign", "subjectKeyIdentifier = hash",
            "nameConstraints = critical,@limits", "[limits]", *permitted, ""]))
        self._new_key(self.ca_key)
        _run("req", "-x509", "-new", "-sha256", "-key", str(self.ca_key), "-out", str(self.ca),
             "-days", str(CA_DAYS), "-config", str(conf))
        conf.unlink()
        (self.dir / "ca.host").write_text(host + "\n")

    def _make_server(self):
        names = self.names()
        alt = []
        for i, name in enumerate(names):
            try:
                ipaddress.ip_address(name)
                alt.append("IP.%d = %s" % (i, name))
            except ValueError:
                alt.append("DNS.%d = %s" % (i, name))
        conf, csr = self.dir / "server.cnf", self.dir / "server.csr"
        conf.write_text("\n".join([
            "[req]", "distinguished_name = dn", "prompt = no", "[dn]", "O = EasyRIG", "CN = easyrig.local",
            "[v3]", "basicConstraints = critical,CA:FALSE", "keyUsage = critical,digitalSignature",
            "extendedKeyUsage = serverAuth", "subjectKeyIdentifier = hash",
            "authorityKeyIdentifier = keyid", "subjectAltName = @alt", "[alt]", *alt, ""]))
        self._new_key(self.key)
        _run("req", "-new", "-sha256", "-key", str(self.key), "-out", str(csr), "-config", str(conf))
        _run("x509", "-req", "-sha256", "-in", str(csr), "-CA", str(self.ca), "-CAkey", str(self.ca_key),
             "-set_serial", "0x" + secrets.token_hex(15), "-days", str(SERVER_DAYS),
             "-extfile", str(conf), "-extensions", "v3", "-out", str(self.cert))
        conf.unlink()
        csr.unlink()
        (self.dir / "server.names").write_text("\n".join(names) + "\n")

    @staticmethod
    def _new_key(path):
        _write_private(path, _run("ecparam", "-name", "prime256v1", "-genkey", "-noout"))
