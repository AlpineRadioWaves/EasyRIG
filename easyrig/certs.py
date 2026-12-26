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
import subprocess
from pathlib import Path

CA_DAYS = 3650
SERVER_DAYS = 730  # Apple devices refuse more than 825 days
RENEW_BEFORE = datetime.timedelta(days=30)
NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
        "169.254.0.0/16", "127.0.0.0/8", "fc00::/7", "::1/128"]
_NETS = [ipaddress.ip_network(n) for n in NETS]


def _run(*args):
    done = subprocess.run(["openssl", *args], capture_output=True, text=True)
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


class Certificates:
    def __init__(self, data_dir):
        self.dir = Path(data_dir) / "tls"
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.ca_key, self.ca = self.dir / "ca.key", self.dir / "ca.crt"
        self.key, self.cert = self.dir / "server.key", self.dir / "server.crt"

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

    # -- details ----------------------------------------------------------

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
