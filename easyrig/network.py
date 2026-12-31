"""Address and name of the computer EasyRIG runs on.

Two halves. The web server imports this file: it only reads, and puts what somebody wants into a small file. systemd then
starts this file as root, see install.sh:

    python3 -I network.py REQUESTS STATE     do what the file in the folder REQUESTS says
    python3 -I network.py --boot STATE       after a start: undo a change nobody has confirmed

A new address can lock everybody out. So it is only kept if somebody confirms it within five minutes, which happens by
itself when an administrator comes back over the changed connection. Otherwise everything returns to what it was before.
Whatever comes from the web server is checked again here.

Linux has several programs that look after the network. These four are known here:
NetworkManager (Raspberry Pi OS since 2023, most desktops), systemd-networkd (Ubuntu Server, also by way of netplan),
ifupdown with /etc/network/interfaces (Debian without a desktop) and dhcpcd (Raspberry Pi OS until 2023).
"""

import glob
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
OTHER = re.compile(r"(networkd|ifupdown|dhcpcd):([A-Za-z0-9._-]{1,15})")
INTERFACES, DHCPCD, NETWORKD = "/etc/network/interfaces", "/etc/dhcpcd.conf", "/etc/systemd/network"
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
    if not (UUID.fullmatch(str(raw.get("id") or "")) or OTHER.fullmatch(str(raw.get("id") or ""))):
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
    """What is connected just now: [{id, device, kind, name, mac, now, gateway, dns, auto, ...}]. Only what can be changed here."""
    found = _managed()
    return sorted(found + _others({c["device"] for c in found}), key=lambda c: (c["kind"], c["device"]))


def _managed():
    """What NetworkManager looks after."""
    if not shutil.which("nmcli"):
        return []
    good, text = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CON-UUID,CONNECTION", "device", wait=10)
    if not good:
        return []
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
    return found


def _json(*args):
    try:
        return json.loads(run("ip", "-j", *args, wait=10)[1] or "[]")
    except ValueError:
        return []


def _others(known):
    """What one of the other programs looks after."""
    routes, found = _json("-4", "route", "show", "default"), []
    for face in _json("addr"):
        device = face.get("ifname", "")
        mine = [a for a in face.get("addr_info", []) if a.get("family") == "inet" and _usable(a)]
        if device in known or not mine or face.get("link_type") != "ether" or not _real(device):
            continue
        how = _keeper(device)
        if not how:
            continue
        first = next((a for a in mine if not a.get("secondary")), mine[0])
        auto = _stanza(device) == "dhcp" if how == "ifupdown" else bool(first.get("dynamic"))
        servers = _servers(device)
        found.append({"id": "%s:%s" % (how, device), "device": device, "kind": "wlan" if os.path.isdir("/sys/class/net/%s/wireless" % device) or device.startswith("wl") else "lan", "name": how, "mac": face.get("address", "").upper(),
                      "auto": auto, "now": first["local"], "prefix": first["prefixlen"], "gateway": next((r["gateway"] for r in routes if r.get("dev") == device and "gateway" in r), ""), "servers": servers,
                      "dns": [] if auto else servers, "address": "" if auto else first["local"], "fixed": first["prefixlen"]})
    return found


def _usable(a):
    """169.254... is what a device gives itself when nobody answers."""
    return a.get("scope") == "global" and not a.get("local", "").startswith("169.254.")


def _real(device):
    """A network card, or what a virtual machine or a container has instead. Not a bridge, a VPN or the like."""
    return not re.match(r"(docker|br-|veth|virbr|vmnet|vnet|tun|tap|wg|zt|tailscale|dummy|bond|team)", device) and not any(
        os.path.exists("/sys/class/net/%s/%s" % (device, part)) for part in ("bridge", "master", "bonding", "tun_flags"))


def _keeper(device):
    """Which program looks after this one. "" if it cannot be told for sure, then nothing is touched."""
    if container():
        return ""  # there the address is given from outside, and what is changed inside would be gone after a restart
    if shutil.which("networkctl"):
        for line in run("networkctl", "list", "--no-legend", "--no-pager", wait=10)[1].splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1] == device and parts[4] in ("configured", "configuring"):
                return "networkd"
    if shutil.which("ifup") and _stanza(device):
        return "ifupdown"
    if shutil.which("dhcpcd") and os.path.exists(DHCPCD) and run("systemctl", "is-active", "--quiet", "dhcpcd", wait=10)[0]:
        return "dhcpcd"
    return ""


def container():
    """Inside LXC, Docker and the like."""
    try:
        with open("/run/systemd/container", encoding="ascii", errors="replace") as f:
            return bool(f.read().strip())
    except OSError:
        return False


def _servers(device):
    found = []
    if shutil.which("resolvectl"):
        good, text = run("resolvectl", "dns", device, wait=10)
        found = re.findall(r"\b\d+\.\d+\.\d+\.\d+\b", text.split(":", 1)[-1]) if good else []
    if not found:
        try:
            with open("/etc/resolv.conf", encoding="utf-8", errors="replace") as f:
                found = re.findall(r"^\s*nameserver\s+(\d+\.\d+\.\d+\.\d+)", f.read(), re.M)
        except OSError:
            pass
    return [d for d in dict.fromkeys(found) if not d.startswith("127.")][:3]


def _interfaces():
    """/etc/network/interfaces and what it includes."""
    found, todo = [], [INTERFACES]
    while todo and len(found) < 50:
        path = todo.pop(0)
        if path in found or not os.path.isfile(path):
            continue
        found.append(path)
        for word, what in re.findall(r"^\s*(source|source-directory)\s+(\S+)", _text(path), re.M):
            what = os.path.join(os.path.dirname(path), what)
            todo += sorted(glob.glob(what)) if word == "source" else sorted(p for p in glob.glob(os.path.join(what, "*")) if re.fullmatch(r"[A-Za-z0-9_-]+", os.path.basename(p)))
    return found


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except OSError:
        return ""


def _stanza(device):
    """dhcp or static, "" if the device does not stand in there exactly once or in another way."""
    found = [m for path in _interfaces() for m in re.findall(r"^\s*iface\s+%s\s+inet\s+(\w+)" % re.escape(device), _text(path), re.M)]
    return found[0] if len(found) == 1 and found[0] in ("dhcp", "static") else ""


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
        kept = self.before(want["id"], here["device"])
        if not kept:
            self.say("failed")
            return
        self.write("undo.json", {"id": want["id"], "device": here["device"], **kept}, 0o600)
        until = int(time.time()) + self.patience
        self.say("trying", until=until, address=want["address"], device=here["device"], old=here["now"])
        time.sleep(1.5)  # the page still has to learn that it begins
        if not self.change(want, here["device"]):
            self.restore()
            self.say("failed")
            return
        until = int(time.time()) + self.patience
        self.say("trying", until=until, address=want["address"], device=here["device"], old=here["now"])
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

    def before(self, name, device):
        """What has to be kept to undo the change."""
        if UUID.fullmatch(name):
            kept = _values(run("nmcli", "-t", "-f", ",".join(KEYS), "connection", "show", "uuid", name)[1])
            return {"values": {k: kept.get(k, "") for k in KEYS}} if "ipv4.method" in kept else None
        files = {"networkd": [self.own(device)], "ifupdown": [*_interfaces(), "/etc/resolv.conf"], "dhcpcd": [DHCPCD]}[name.split(":")[0]]
        # A link is not a file of its own: whoever has made it looks after what it points to.
        return {"files": {path: _text(path) if os.path.exists(path) else None for path in files if not os.path.islink(path)}}

    def change(self, want, device):
        fixed = "%s/%d" % (want["address"], want["prefix"])
        if UUID.fullmatch(want["id"]):
            return self.apply(want["id"], device, {
                "ipv4.method": "auto" if want["auto"] else "manual", "ipv4.addresses": "" if want["auto"] else fixed, "ipv4.gateway": want["gateway"],
                "ipv4.dns": ",".join(want["dns"]), "ipv4.ignore-auto-dns": "yes" if want["auto"] and want["dns"] else "no"})
        how = want["id"].split(":")[0]
        if how == "networkd":
            old = _networkd_file(device)
            if re.search(r"^\s*(VLAN|Bridge|Bond|MACVLAN|IPVLAN|VRF|Tunnel)\s*=", old, re.M):
                print("more than an address is set up for this device", flush=True)
                return False
            # An own file whose name comes first: it alone counts for this device, whether the others were made by netplan or by hand.
            lines = ["# Written by EasyRIG, see SYSTEM in its settings. Without this file everything is as before.", "[Match]", "Name=" + device, "", "[Network]"]
            lines += ["DHCP=yes"] if want["auto"] else ["Address=" + fixed, *(["Gateway=" + want["gateway"]] if want["gateway"] else [])]
            lines += ["DNS=" + d for d in want["dns"]] + (["", "[DHCPv4]", "UseDNS=no"] if want["auto"] and want["dns"] else [])
            os.makedirs(NETWORKD, exist_ok=True)
            put(self.own(device), "\n".join(lines) + "\n")
        elif how == "ifupdown":
            path = next((p for p in _interfaces() if re.search(r"^\s*iface\s+%s\s+inet\s" % re.escape(device), _text(p), re.M)), None)
            if not path:
                return False
            run("ifdown", "--force", device)
            put(path, interfaces(_text(path), device, want))
            if want["dns"] and not want["auto"] and not shutil.which("resolvconf") and not os.path.islink("/etc/resolv.conf"):
                put("/etc/resolv.conf", "".join("nameserver %s\n" % d for d in want["dns"]))
        else:
            put(DHCPCD, dhcpcd(_text(DHCPCD), device, want))
        return self.renew(how, device, "" if want["auto"] else want["address"])

    @staticmethod
    def own(device):
        return os.path.join(NETWORKD, "05-easyrig-%s.network" % device)

    @staticmethod
    def renew(how, device, address):
        """Let the program read its files again. address: what the device must have afterwards, "" for any."""
        if how == "networkd":
            if not run("networkctl", "reload")[0] or not run("networkctl", "reconfigure", device)[0]:
                run("systemctl", "restart", "systemd-networkd")
        elif how == "ifupdown":
            run("ip", "-4", "addr", "flush", "dev", device, "scope", "global")
            print(run("ifup", "--force", device)[1][-500:], flush=True)
        else:
            run("ip", "-4", "addr", "flush", "dev", device, "scope", "global")
            run("systemctl", "restart", "dhcpcd")
        for _ in range(45):
            now = [a.get("local") for face in _json("-4", "addr", "show", "dev", device) for a in face.get("addr_info", []) if _usable(a)]
            if now and (not address or address in now):
                return True
            time.sleep(1)
        print("no address:", now, flush=True)
        return False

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
        if "values" in old:
            self.apply(old["id"], old["device"], old["values"])
        else:
            how = old["id"].split(":")[0]
            if how == "ifupdown":
                run("ifdown", "--force", old["device"])
            for path, text in old["files"].items():
                if text is None:
                    if os.path.exists(path):
                        os.unlink(path)
                elif _text(path) != text:
                    put(path, text)
            self.renew(how, old["device"], "")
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


def put(path, text):
    """Replaces a file of the system, with the rights it had."""
    mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else 0o644
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".easyrig-")
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:  # /etc/resolv.conf can be mounted from elsewhere
        if os.path.exists(tmp):
            os.unlink(tmp)
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)


def _networkd_file(device):
    """What systemd-networkd goes by just now."""
    found = re.search(r"Network File:\s*(\S+)", run("networkctl", "status", device, "--no-pager", wait=10)[1])
    return _text(found[1]) if found and found[1].startswith("/") else ""


GONE = ("address", "netmask", "gateway", "broadcast", "network", "dns-nameservers", "dns-nameserver", "dns-search")
BEGINS = ("iface", "auto", "allow-", "mapping", "source", "no-auto-down", "no-scripts", "rename", "template")


def interfaces(text, device, want):
    """/etc/network/interfaces with another address for one device. Everything else stays, also what the device needs besides."""
    out, inside = [], False
    for line in text.splitlines():
        words = line.split()
        if words and words[0].startswith(BEGINS):
            inside = words[:3] == ["iface", device, "inet"]
            if inside:
                out.append("iface %s inet %s" % (device, "dhcp" if want["auto"] else "static"))
                if not want["auto"]:
                    out.append("    address %s/%d" % (want["address"], want["prefix"]))
                    out += ["    gateway " + want["gateway"]] if want["gateway"] else []
                    out += ["    dns-nameservers " + " ".join(want["dns"])] if want["dns"] else []
                continue
        elif inside and words and words[0] in GONE:
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def dhcpcd(text, device, want):
    """/etc/dhcpcd.conf with another address for one device."""
    out, inside = [], False
    for line in text.splitlines():
        words = line.split()
        if words and words[0] in ("interface", "profile", "ssid", "arping"):
            inside = words[:2] == ["interface", device]
        if inside and re.match(r"\s*(static\s+(ip_address|routers|domain_name_servers)=|nooption\s+domain_name_servers|# EasyRIG)", line):
            continue
        out.append(line)
    text = re.sub(r"\n*interface %s\s*(?=\Z)" % re.escape(device), "", "\n".join(out)).rstrip("\n")  # an empty block of an earlier change
    if want["auto"] and not want["dns"]:
        return text + "\n"
    lines = ["", "interface " + device, "# EasyRIG, see SYSTEM in its settings"]
    if not want["auto"]:
        lines += ["static ip_address=%s/%d" % (want["address"], want["prefix"]), *(["static routers=" + want["gateway"]] if want["gateway"] else [])]
    return text + "\n".join(["", *lines, *(["static domain_name_servers=" + " ".join(want["dns"])] if want["dns"] else [])]) + "\n"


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
