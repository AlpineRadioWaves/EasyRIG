"""Where somebody comes from: the local network, a VPN or the internet.

Only a hint, no replacement for passwords: a router can hide the real address. What looks like the
router itself therefore counts as coming from outside.
"""

import asyncio
import ipaddress
import json
import re
import shutil

TUNNEL = re.compile(r"(wg|tun|tap|utun|tailscale|zt|ppp|ipsec|nordlynx)")  # names of VPN interfaces
SHARED = ipaddress.ip_network("100.64.0.0/10")  # Tailscale
PROXY = ("X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP")


def clean(address):
    try:
        found = ipaddress.ip_address(str(address or "").split("%")[0])
    except ValueError:
        return None
    return getattr(found, "ipv4_mapped", None) or found


def parse_ip(text):
    """`ip -j addr`: [(network, is it a tunnel)]"""
    found = []
    for face in json.loads(text or "[]"):
        for a in face.get("addr_info", []):
            if "local" in a and "prefixlen" in a:
                found.append((ipaddress.ip_network("%s/%d" % (a["local"], a["prefixlen"]), strict=False), bool(TUNNEL.match(face.get("ifname", "")))))
    return found


def parse_ifconfig(text):
    """The same from `ifconfig` of a Mac."""
    found = []
    for part in re.split(r"(?m)^(?=\S)", text):
        tunnel = bool(TUNNEL.match(part))
        for address, mask in re.findall(r"\sinet (\S+) (?:--> \S+ )?netmask 0x([0-9a-f]{8})", part):
            found.append((ipaddress.ip_network("%s/%d" % (address, bin(int(mask, 16)).count("1")), strict=False), tunnel))
        for address, length in re.findall(r"\sinet6 ([0-9a-f:]+)\S* prefixlen (\d+)", part):
            found.append((ipaddress.ip_network("%s/%s" % (address, length), strict=False), tunnel))
    return found


async def _ask(*command):
    if not shutil.which(command[0]):
        return ""
    proc = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    return (await asyncio.wait_for(proc.communicate(), 10))[0].decode(errors="replace")


class Origins:
    def __init__(self):
        self.networks, self.routers = [], set()

    async def refresh(self):
        """Networks come and go: DHCP, a VPN that starts later."""
        try:
            if shutil.which("ip"):
                networks = parse_ip(await _ask("ip", "-j", "addr"))
                gates = [r.get("gateway") for kind in ("-4", "-6") for r in json.loads(await _ask("ip", kind, "-j", "route", "show", "default") or "[]")]
            else:
                networks = parse_ifconfig(await _ask("ifconfig"))
                gates = re.findall(r"gateway: (\S+)", await _ask("route", "-n", "get", "default"))
        except (OSError, ValueError, asyncio.TimeoutError):
            return  # the old ones stay
        self.networks, self.routers = networks, {clean(g) for g in gates} - {None}

    def where(self, address, headers=()):
        """local, vpn (or another private network) or net."""
        peer = clean(address)
        if peer is None or any(name in headers for name in PROXY):
            return "net"  # a proxy or tunnel on this computer passes somebody else on
        if peer.is_loopback:
            return "local"
        if peer in self.routers:
            return "net"
        inside = [tunnel for network, tunnel in self.networks if peer.version == network.version and peer in network]
        if inside:
            return "vpn" if all(inside) else "local"
        if peer.is_link_local:
            return "local"
        if not self.networks and peer.is_private:
            return "local"  # this system does not tell its networks; better than locking everybody out
        return "vpn" if peer.is_private or (peer.version == 4 and peer in SHARED) else "net"
