"""Address and name of the computer EasyRIG runs on.

Two halves. The web server imports this file: it only reads, and puts what somebody wants into a small file. systemd then
starts this file as root, see install.sh:

    python3 -I network.py REQUESTS STATE     do what the file in the folder REQUESTS says
    python3 -I network.py --boot STATE       after a start: undo a change nobody has confirmed

A new address can lock everybody out. So it is only kept if somebody confirms it within five minutes, which happens by
itself when an administrator comes back over the changed connection. Otherwise everything returns to what it was before.
Whatever comes from the web server is checked again here. Works with NetworkManager, which Raspberry Pi OS uses since 2023.
"""

import ipaddress
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time

PATIENCE = 300  # seconds to confirm: time enough to log in at the new address
KINDS = {"802-3-ethernet": "lan", "ethernet": "lan", "802-11-wireless": "wlan", "wifi": "wlan"}
KEYS = ("ipv4.method", "ipv4.addresses", "ipv4.gateway", "ipv4.dns", "ipv4.ignore-auto-dns")
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


def run(*args, wait=60):
    """(did it work, what it said)"""
    try:
        done = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=wait, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as err:
        return False, str(err)
    return done.returncode == 0, done.stdout.strip()


def split(line):
    """One line of `nmcli -t`: fields between colons, colons inside are written as \\\\:"""
    return [re.sub(r"\\(.)", r"\1", part) for part in re.split(r"(?<!\\):", line)]


# -- checking -------------------------------------------------------------------

def check(raw):
    """What somebody wants, or ValueError with a word for the page."""
    if "name" in raw:
        name = str(raw["name"]).strip().lower()
        if not NAME.fullmatch(name) or name in ("localhost", "easyrig-setup"):
            raise ValueError("nw_name")
        return {"name": name}
    if not UUID.fullmatch(str(raw.get("id") or "")):
        raise ValueError("invalid")
    clean = {"id": raw["id"], "auto": raw.get("auto") is True, "address": "", "prefix": 24, "gateway": "", "dns": []}
    dns = raw.get("dns") or []
    if not isinstance(dns, list) or len(dns) > 3:
        raise ValueError("nw_dns")
    try:
        clean["dns"] = [str(_host(d)) for d in dns if str(d).strip()]
    except ValueError:
        raise ValueError("nw_dns") from None
    if clean["auto"]:
        return clean
    try:
        address, prefix = _host(raw.get("address")), int(raw.get("prefix"))
        net = ipaddress.IPv4Network("%s/%d" % (address, prefix), strict=False)
    except (ValueError, TypeError):
        raise ValueError("nw_address") from None
    if not 8 <= prefix <= 30 or address in (net.network_address, net.broadcast_address):
        raise ValueError("nw_address")
    if str(raw.get("gateway") or "").strip():
        try:
            gateway = _host(raw["gateway"])
        except ValueError:
            raise ValueError("nw_gateway") from None
        if gateway not in net or gateway == address or gateway in (net.network_address, net.broadcast_address):
            raise ValueError("nw_gateway")
        clean["gateway"] = str(gateway)
    if clean["gateway"] and not clean["dns"]:
        clean["dns"] = [clean["gateway"]]  # without one no name would be found any more, and the router nearly always does it
    clean.update(address=str(address), prefix=prefix)
    return clean


def _host(text):
    address = ipaddress.IPv4Address(str(text).strip())
    if address.is_loopback or address.is_multicast or address.is_link_local or address.is_unspecified or address.is_reserved:
        raise ValueError("no address for a computer")
    return address


# -- reading, no rights needed -----------------------------------------------------

def connections():
    """What is connected just now: [{id, device, kind, name, mac, now, gateway, dns, auto, ...}], None without NetworkManager."""
    if not shutil.which("nmcli"):
        return None
    good, text = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CON-UUID,CONNECTION", "device", wait=10)
    if not good:
        return None
    found = []
    for line in text.splitlines():
        parts = split(line)
        if len(parts) < 5 or parts[1] not in KINDS or not parts[2].startswith("connect") or not UUID.fullmatch(parts[3]):
            continue
        live = _values(run("nmcli", "-t", "-f", "GENERAL.HWADDR,IP4", "device", "show", parts[0], wait=10)[1])
        kept = _values(run("nmcli", "-t", "-f", ",".join(KEYS), "connection", "show", "uuid", parts[3], wait=10)[1])
        address, _, prefix = (_first(live, "IP4.ADDRESS") or "/24").partition("/")
        fixed, _, fixed_prefix = (kept.get("ipv4.addresses") or "").split(",")[0].strip().partition("/")
        dns = [d for d in re.split(r"[,\s]+", kept.get("ipv4.dns") or "") if d]
        auto = kept.get("ipv4.method") != "manual"
        found.append({"id": parts[3], "device": parts[0], "kind": KINDS[parts[1]], "name": parts[4], "mac": live.get("GENERAL.HWADDR", ""), "auto": auto,
                      "now": address, "prefix": int(prefix) if prefix.isdigit() else 24, "gateway": live.get("IP4.GATEWAY", "").replace("--", ""),
                      "servers": [v for k, v in live.items() if k.startswith("IP4.DNS")], "dns": [d for d in dns if "." in d],
                      "address": fixed if not auto else "", "fixed": int(fixed_prefix) if fixed_prefix.isdigit() else 24})
    return sorted(found, key=lambda c: (c["kind"], c["device"]))


def _values(text):
    return {parts[0]: ":".join(parts[1:]) for parts in map(split, text.splitlines()) if len(parts) > 1}


def _first(values, start):
    return next((v for k, v in values.items() if k.startswith(start)), "")


def state(folder):
    """What the other half is doing: {} or {word, until, address, device}."""
    try:
        with open(os.path.join(folder, "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# -- as root ------------------------------------------------------------------------

class Changer:
    def __init__(self, requests, folder, patience=PATIENCE):
        self.requests, self.folder, self.patience = requests, folder, patience
        self.undo = os.path.join(folder, "undo.json")  # there as long as nobody has confirmed

    def take(self):
        """The request, or None. It was written by a program without rights: nothing in it is trusted."""
        path = os.path.join(self.requests, "network")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                text = f.read(4096) if stat.S_ISREG(os.fstat(fd).st_mode) else b""
        except OSError:
            return None
        finally:
            for name in ("network", "network-keep", "network-back"):
                try:
                    os.unlink(os.path.join(self.requests, name))
                except OSError:
                    pass
        try:
            return check(json.loads(text))
        except (ValueError, TypeError, AttributeError):
            return None

    def write(self, name, data, mode=0o644):
        fd, tmp = tempfile.mkstemp(dir=self.folder)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, os.path.join(self.folder, name))

    def say(self, word, **more):
        self.write("state.json", {"word": word, "time": int(time.time()), **more})

    def go(self):
        want = self.take()
        if not want:
            return
        if "name" in want:
            self.rename(want["name"])
            return
        self.restore()  # of two changes in a row the first one counts as not confirmed
        here = next((c for c in connections() or [] if c["id"] == want["id"]), None)
        if not here:
            self.say("failed")
            return
        if not want["auto"] and want["address"] != here["now"] and run("ping", "-c", "2", "-W", "1", want["address"], wait=10)[0]:
            self.say("used", address=want["address"])
            return
        kept = _values(run("nmcli", "-t", "-f", ",".join(KEYS), "connection", "show", "uuid", want["id"])[1])
        if "ipv4.method" not in kept:
            self.say("failed")
            return
        self.write("undo.json", {"id": want["id"], "device": here["device"], "values": {k: kept.get(k, "") for k in KEYS}}, 0o600)
        until = int(time.time()) + self.patience
        self.say("trying", until=until, address=want["address"], device=here["device"], old=here["now"])
        values = {"ipv4.method": "auto" if want["auto"] else "manual", "ipv4.addresses": "" if want["auto"] else "%s/%d" % (want["address"], want["prefix"]),
                  "ipv4.gateway": want["gateway"], "ipv4.dns": ",".join(want["dns"]), "ipv4.ignore-auto-dns": "yes" if want["auto"] and want["dns"] else "no"}
        time.sleep(1.5)  # the page still has to learn that it begins
        if not self.apply(want["id"], here["device"], values):
            self.restore()
            self.say("failed")
            return
        while time.time() < until:
            if os.path.lexists(os.path.join(self.requests, "network-keep")):
                os.unlink(self.undo)
                self.clear()
                self.say("kept", address=want["address"], device=here["device"])
                return
            if os.path.lexists(os.path.join(self.requests, "network-back")):
                break
            time.sleep(0.5)
        self.restore()
        self.clear()
        self.say("back", address=here["now"], device=here["device"])

    def clear(self):
        for name in ("network-keep", "network-back"):
            try:
                os.unlink(os.path.join(self.requests, name))
            except OSError:
                pass

    def apply(self, uuid, device, values):
        # All at once: NetworkManager refuses a fixed address without "manual" and the other way round.
        change = [part for key in ("ipv4.gateway", "ipv4.addresses", "ipv4.method", "ipv4.dns", "ipv4.ignore-auto-dns") for part in (key, values[key])]
        if values["ipv4.method"] == "manual":
            change = [part for key in ("ipv4.addresses", "ipv4.method", "ipv4.gateway", "ipv4.dns", "ipv4.ignore-auto-dns") for part in (key, values[key])]
        good, said = run("nmcli", "connection", "modify", "uuid", uuid, *change)
        if not good:
            print("modify:", said, flush=True)
            return False
        good, said = run("nmcli", "-w", "45", "connection", "up", "uuid", uuid, "ifname", device)
        if not good:
            print("up:", said, flush=True)
        return good

    def restore(self):
        try:
            with open(self.undo, encoding="utf-8") as f:
                old = json.load(f)
        except FileNotFoundError:
            return False
        except (OSError, ValueError) as err:
            print("undo:", err, flush=True)
            return False
        self.apply(old["id"], old["device"], old["values"])
        os.unlink(self.undo)
        return True

    def rename(self, name):
        old = socket.gethostname().split(".")[0]
        if not run("hostnamectl", "set-hostname", name)[0]:
            self.say("failed")
            return
        hosts(old, name)
        if os.path.isdir("/etc/cloud/cloud.cfg.d"):  # or it would give the old name back at the next start
            with open("/etc/cloud/cloud.cfg.d/99-easyrig.cfg", "w") as f:
                f.write("preserve_hostname: true\nmanage_etc_hosts: false\n")
        run("systemctl", "try-restart", "avahi-daemon")
        self.say("named", name=name)
        run("systemctl", "--no-block", "restart", "easyrig")  # its certificate contains the name


def hosts(old, new, path="/etc/hosts"):
    """The own name must be known without asking the network, or sudo becomes slow."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    out, done = [], False
    for line in lines:
        words = line.split("#")[0].split()
        if words[:1] == ["127.0.1.1"]:
            line, done = "127.0.1.1\t" + " ".join([new, *(w for w in words[1:] if w not in (old, new))]), True
        out.append(line)
    if not done:
        out.append("127.0.1.1\t" + new)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write("\n".join(out) + "\n")


def main(args):
    os.makedirs(args[1], mode=0o755, exist_ok=True)
    if args[0] == "--boot":
        change = Changer("/run/easyrig", args[1])
        if change.restore():
            change.say("back")
        elif state(args[1]).get("word") == "trying":
            change.say("back")
        return
    Changer(*args).go()


if __name__ == "__main__":
    main(sys.argv[1:])
