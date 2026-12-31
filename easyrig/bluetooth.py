"""Bluetooth of the computer EasyRIG runs on: look for devices, pair them, and open the serial line of one.

BlueZ, the Bluetooth service of Linux, is asked over D-Bus. What little of that protocol is needed is here, so no
additional package is. The serial line itself is a socket of the kernel, on the channel the device tells (SDP).
"""

import asyncio
import itertools
import logging
import os
import re
import socket
import struct
import time

from .device import NoDevice

log = logging.getLogger("easyrig.bluetooth")
SERIAL = 0x1101  # "Serial Port", the service such devices offer
SEEK, PATIENCE, IDLE = 25, 75, 120  # seconds: of looking, for pairing, until everything is closed because nobody looks any more
AGENT = "/easyrig/agent"
MODEM = re.compile(r"PXdragon|P4dragon|PTC-?I|\bSCS\b", re.I)
ADDRESS = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")
NAMES = {}  # address -> name, of everything seen


# -- D-Bus ----------------------------------------------------------------------

class BusError(Exception):
    def __init__(self, name, text=""):
        super().__init__(name, text)
        self.name = name


FIXED = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d", "h": "I"}
ALIGN = {"y": 1, "b": 4, "n": 2, "q": 2, "i": 4, "u": 4, "x": 8, "t": 8, "d": 8, "h": 4, "s": 4, "o": 4, "g": 1, "v": 1, "a": 4, "(": 8, "{": 8}


def split(signature):
    """The complete types of a signature: "sa{sv}(ii)" -> ["s", "a{sv}", "(ii)"]"""
    found, at = [], 0
    while at < len(signature):
        end = at
        while signature[end] == "a":
            end += 1
        if signature[end] in "({":
            depth = 0
            while True:
                depth += {"(": 1, "{": 1, ")": -1, "}": -1}.get(signature[end], 0)
                if not depth:
                    break
                end += 1
        found.append(signature[at:end + 1])
        at = end + 1
    return found


def put(out, kind, value):
    out += bytes(-len(out) % ALIGN[kind[0]])
    if kind in FIXED:
        out += struct.pack("<" + FIXED[kind], value)
    elif kind in "so":
        data = value.encode()
        out += struct.pack("<I", len(data)) + data + b"\0"
    elif kind == "g":
        out += bytes([len(value)]) + value.encode() + b"\0"
    elif kind == "v":
        put(out, "g", value[0])
        put(out, *value)
    elif kind[0] == "a":
        at = len(out)
        out += bytes(4)
        out += bytes(-len(out) % ALIGN[kind[1]])
        start = len(out)
        for each in value.items() if kind[1] == "{" else value:
            put(out, kind[1:], each)
        out[at:at + 4] = struct.pack("<I", len(out) - start)
    else:
        for part, each in zip(split(kind[1:-1]), value):
            put(out, part, each)


class Reader:
    def __init__(self, data, order="<"):
        self.data, self.at, self.order = data, 0, order

    def raw(self, count):
        if self.at + count > len(self.data):
            raise ValueError("short")
        self.at += count
        return self.data[self.at - count:self.at]

    def get(self, kind):
        self.raw(-self.at % ALIGN[kind[0]])
        if kind in FIXED:
            value = struct.unpack(self.order + FIXED[kind], self.raw(ALIGN[kind]))[0]
            return bool(value) if kind == "b" else value
        if kind in "sog":
            size = self.raw(1)[0] if kind == "g" else self.get("u")
            return self.raw(size + 1)[:-1].decode("utf-8", "replace")
        if kind == "v":
            return self.get(split(self.get("g"))[0])
        if kind[0] == "a":
            size = self.get("u")
            self.raw(-self.at % ALIGN[kind[1]])
            end, found = self.at + size, []
            while self.at < end:
                found.append(self.get(kind[1:]))
            return dict(found) if kind[1] == "{" else found
        return tuple(self.get(part) for part in split(kind[1:-1]))


class Bus:
    """The system bus. answer(member, args) is called for calls to our agent, news(path, member, args) for signals."""

    def __init__(self, answer, news):
        self._answer, self._news, self._serial, self._waiting = answer, news, itertools.count(1), {}
        self._reader = self._writer = self._task = None

    async def open(self):
        where = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/run/dbus/system_bus_socket")
        path = re.search(r"unix:path=([^,;]+)", where)
        self._reader, self._writer = await asyncio.wait_for(asyncio.open_unix_connection(path.group(1) if path else "/run/dbus/system_bus_socket"), 5)
        self._writer.write(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\n")
        if not (await asyncio.wait_for(self._reader.readline(), 5)).startswith(b"OK"):
            raise ConnectionError("not let in")
        self._writer.write(b"BEGIN\r\n")
        self._task = asyncio.ensure_future(self._listen())
        await self.call("/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello", to="org.freedesktop.DBus")

    def _send(self, kind, fields, signature="", args=()):
        body, serial = bytearray(), next(self._serial)
        for part, value in zip(split(signature), args):
            put(body, part, value)
        if signature:
            fields = {**fields, 8: ("g", signature)}
        head = bytearray(struct.pack("<cBBBII", b"l", kind, 0, 1, len(body), serial))
        put(head, "a(yv)", list(fields.items()))
        head += bytes(-len(head) % 8)
        self._writer.write(bytes(head + body))
        return serial

    async def call(self, path, interface, member, signature="", *args, to="org.bluez", most=10):
        serial = self._send(1, {1: ("o", path), 2: ("s", interface), 3: ("s", member), 6: ("s", to)}, signature, args)
        self._waiting[serial] = done = asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(done, most)
        finally:
            self._waiting.pop(serial, None)

    async def _listen(self):
        try:
            while True:
                start = await self._reader.readexactly(16)
                order = "<" if start[:1] == b"l" else ">"
                size, serial, fields = struct.unpack(order + "III", start[4:])
                rest = await self._reader.readexactly(fields + -fields % 8 + size)
                front = Reader(start + rest[:fields], order)
                front.at = 12
                head = dict(front.get("a(yv)"))
                body = Reader(rest[fields + -fields % 8:], order)
                args = [body.get(part) for part in split(head.get(8, ""))]
                if start[1] in (2, 3):
                    done = self._waiting.get(head.get(5))
                    if done and not done.done():
                        done.set_result(args) if start[1] == 2 else done.set_exception(BusError(head.get(4, ""), str(args[0]) if args else ""))
                elif start[1] == 4:
                    self._news(head.get(1), head.get(3), args)
                elif start[1] == 1:
                    asyncio.ensure_future(self._reply(head, serial, args, bool(start[2] & 1)))
        except (OSError, EOFError, ValueError):
            pass
        finally:
            for done in self._waiting.values():
                if not done.done():
                    done.set_exception(ConnectionError("the bus is gone"))

    async def _reply(self, head, serial, args, silent):
        fields = {5: ("u", serial), 6: ("s", head.get(7, ""))}
        try:
            if head.get(2) != "org.bluez.Agent1" or head.get(1) != AGENT:
                raise BusError("org.freedesktop.DBus.Error.UnknownMethod")
            signature, answer = await self._answer(head.get(3), args)
            if not silent:
                self._send(2, fields, signature, answer)
        except BusError as err:
            if not silent:
                self._send(3, {**fields, 4: ("s", err.name)})

    def close(self):
        if self._task:
            self._task.cancel()
        if self._writer:
            self._writer.close()


# -- looking for devices and pairing -----------------------------------------------

EXAMPLES = [("AA:BB:CC:00:94:00", "SCS PXdragon 9400 on BT-USB (Simulation)", -48), ("AA:BB:CC:00:00:01", "Headset (Simulation)", -71)]


class Bluetooth:
    """For the settings. Opened when somebody looks, and closed again when nobody does any more."""

    def __init__(self, sim=False):
        self.sim, self._bus, self._things, self._adapter, self._lock, self._tasks, self._asked, self._seen = sim, None, {}, "", asyncio.Lock(), {}, None, 0.0
        self.state = {"problem": "", "seeking": False, "busy": "", "ask": None, "error": "", "detail": "", "paired": ""}
        self._known, self._refused = set(), False  # paired in the simulation; somebody pressed "cancel"

    def info(self):
        """What the page shows; it asks every second while somebody looks."""
        self._seen = time.monotonic()
        if self.sim:
            found = [{"id": a, "name": n, "rssi": r, "paired": a in self._known, "modem": bool(MODEM.search(n))} for a, n, r in EXAMPLES if self.state["seeking"] or self._things or a in self._known]
        else:
            found = []
            for path, faces in self._things.items():
                d = faces.get("org.bluez.Device1")
                if d and path.startswith(self._adapter + "/") and ADDRESS.fullmatch(d.get("Address", "")) and (d.get("Paired") or "RSSI" in d):
                    name = str(d.get("Alias") or d.get("Name") or "")[:60]
                    if "Name" in d:
                        NAMES[d["Address"]] = name
                    found.append({"id": d["Address"], "name": name, "rssi": d.get("RSSI"), "paired": bool(d.get("Paired")), "modem": bool(MODEM.search(name))})
        found.sort(key=lambda d: (not d["modem"], not d["paired"], -(d["rssi"] if d["rssi"] is not None else -200), d["name"]))
        return {**self.state, "devices": found}

    async def open(self):
        async with self._lock:
            self._seen = time.monotonic()
            if self.sim or self._bus:
                return
            self.state.update(problem="", error="", ask=None)
            bus = Bus(self._agent, self._news)
            try:
                await bus.open()
                for rule in ("type='signal',sender='org.bluez',interface='org.freedesktop.DBus.ObjectManager'", "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',path_namespace='/org/bluez'"):
                    await bus.call("/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", rule, to="org.freedesktop.DBus")
                self._things = (await bus.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]
                adapters = sorted(p for p, faces in self._things.items() if "org.bluez.Adapter1" in faces)
                if not adapters:
                    raise BusError("no adapter")
                self._adapter = adapters[0]
            except (OSError, EOFError, BusError, asyncio.TimeoutError) as err:
                log.info("no Bluetooth: %s", err)
                bus.close()
                self._things = {}
                self.state["problem"] = "btno"
                return
            self._bus = bus
            try:
                await bus.call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", "os", AGENT, "KeyboardDisplay")
                await bus.call("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", "o", AGENT)
            except (OSError, BusError, asyncio.TimeoutError) as err:
                log.warning("no questions when pairing: %s", err)
            self._start("idle", self._idle())

    def _start(self, name, work):
        if name in self._tasks and not self._tasks[name].done():
            work.close()
            return False
        self._tasks[name] = asyncio.ensure_future(work)
        return True

    async def _idle(self):
        while time.monotonic() - self._seen < IDLE:
            await asyncio.sleep(5)
        await self.close()

    async def close(self):
        me = asyncio.current_task()
        for task in self._tasks.values():
            if task is not me:
                task.cancel()
        self._tasks = {}
        if self._bus:
            self._bus.close()  # BlueZ stops looking and forgets the agent by itself
        self._bus, self._things = None, {}
        self.state.update(seeking=False, busy="", ask=None)

    def _news(self, path, member, args):
        if member == "InterfacesAdded":
            self._things.setdefault(args[0], {}).update(args[1])
        elif member == "InterfacesRemoved":
            for face in args[1]:
                self._things.get(args[0], {}).pop(face, None)
        elif member == "PropertiesChanged" and path in self._things:
            box = self._things[path].setdefault(args[0], {})
            box.update(args[1])
            for key in args[2]:
                box.pop(key, None)

    # -- what the page wants -------------------------------------------------------

    async def seek(self):
        await self.open()
        self.state.update(error="", detail="")
        if not self.state["problem"] and not self.state["busy"]:
            self._start("seek", self._seek())

    async def _seek(self):
        self.state["seeking"] = True
        try:
            if self.sim:
                self._things = {"/": {}}
                await asyncio.sleep(6)
                return
            await self._power()
            await self._bus.call(self._adapter, "org.bluez.Adapter1", "SetDiscoveryFilter", "a{sv}", {"Transport": ("s", "bredr")})  # only these can have a serial line
            await self._bus.call(self._adapter, "org.bluez.Adapter1", "StartDiscovery")
            await asyncio.sleep(SEEK)
            await self._bus.call(self._adapter, "org.bluez.Adapter1", "StopDiscovery")
        except BusError as err:
            if not err.name.endswith("InProgress"):
                log.warning("cannot look for devices: %s", err)
                self.state["error"] = self.state["error"] or "btno"
        except (NoDevice, OSError, asyncio.TimeoutError) as err:
            self.state["error"] = str(err) if isinstance(err, NoDevice) else "btno"
        finally:
            self.state["seeking"] = False

    async def _power(self):
        if self._things.get(self._adapter, {}).get("org.bluez.Adapter1", {}).get("Powered"):
            return
        try:
            await self._bus.call(self._adapter, "org.freedesktop.DBus.Properties", "Set", "ssv", "org.bluez.Adapter1", "Powered", ("b", True))
        except BusError as err:
            log.warning("cannot switch Bluetooth on: %s", err)
            raise NoDevice("btoff")

    def _path(self, address):
        return "%s/dev_%s" % (self._adapter, address.replace(":", "_"))

    async def pair(self, address):
        await self.open()
        if self.state["problem"] or self.state["busy"] or not ADDRESS.fullmatch(address):
            return
        self.state.update(busy=address, error="", detail="", ask=None, paired="")
        self._refused = False
        self._start("pair", self._pair(address))

    async def _pair(self, address):
        try:
            if self.sim:
                await asyncio.sleep(2)
                self._known.add(address)
                self.state["paired"] = address
                return
            seeking = self._tasks.get("seek")
            if seeking and not seeking.done():  # looking at the same time makes pairing fail
                seeking.cancel()
                try:
                    await self._bus.call(self._adapter, "org.bluez.Adapter1", "StopDiscovery")
                except BusError:
                    pass
            await self._power()
            path = self._path(address)
            if not self._things.get(path, {}).get("org.bluez.Device1", {}).get("Paired"):
                try:
                    await self._bus.call(path, "org.bluez.Device1", "Pair", most=PATIENCE)
                except (BusError, asyncio.TimeoutError) as err:
                    if not getattr(err, "name", "").endswith("AlreadyExists"):
                        log.warning("pairing with %s: %s", address, err)
                        # Some simple adapters only do that together with the serial line.
                        if self._refused or not await self._try(address):
                            raise
            try:
                await self._bus.call(path, "org.freedesktop.DBus.Properties", "Set", "ssv", "org.bluez.Device1", "Trusted", ("b", True))
            except BusError as err:
                log.info("not trusted: %s", err)
            self.state["paired"] = address
        except (BusError, OSError, asyncio.TimeoutError) as err:
            why = getattr(err, "name", "") or type(err).__name__
            self.state["error"] = "" if self._refused else "btpin" if "Authentication" in why else "btaway" if "ConnectionAttempt" in why or "NotAvailable" in why or "UnknownObject" in why else "btpair"
            self.state["detail"] = "" if self._refused else " ".join([why.rsplit(".", 1)[-1], *err.args[1:2]])[:120]
        except NoDevice as err:
            self.state["error"] = str(err)
        finally:
            self.state.update(busy="", ask=None)

    async def _try(self, address):
        """Open the serial line and close it again. BlueZ asks for the code meanwhile, if one is needed."""
        try:
            line = await asyncio.get_running_loop().run_in_executor(None, dial, address)
        except NoDevice:
            return False
        line.close()
        return True

    async def forget(self, address):
        await self.open()
        self._known.discard(address)
        if not self._bus or not ADDRESS.fullmatch(address):
            return
        try:
            await self._bus.call(self._adapter, "org.bluez.Adapter1", "RemoveDevice", "o", self._path(address))
        except (BusError, OSError, asyncio.TimeoutError) as err:
            log.info("cannot forget %s: %s", address, err)

    def reply(self, value):
        """To the question that the page shows: a code, or True and False."""
        if self._asked and not self._asked.done():
            self._refused = self._refused or not value
            self._asked.set_result(value)

    # -- questions of BlueZ --------------------------------------------------------

    async def _agent(self, member, args):
        no = BusError("org.bluez.Error.Rejected")
        if member in ("Release", "Cancel"):
            if self._asked and not self._asked.done():
                self._asked.set_result(None)
            return "", ()
        if not self.state["busy"] or not args or args[0] != self._path(self.state["busy"]):
            raise no  # nobody has asked for this one here
        if member in ("DisplayPinCode", "DisplayPasskey"):  # to be entered at the other side
            self.state["ask"] = {"kind": "show", "code": str(args[1]) if member == "DisplayPinCode" else "%06d" % args[1]}
            return "", ()
        if member in ("RequestAuthorization", "AuthorizeService"):
            return "", ()
        kinds = {"RequestPinCode": "pin", "RequestPasskey": "pin", "RequestConfirmation": "same"}
        if member not in kinds:
            raise no
        self._asked = asyncio.get_running_loop().create_future()
        self.state["ask"] = {"kind": kinds[member], "code": "%06d" % args[1] if member == "RequestConfirmation" else "1234" if member == "RequestPinCode" else ""}  # the usual one of such adapters
        try:
            value = await asyncio.wait_for(self._asked, PATIENCE)
        except asyncio.TimeoutError:
            value = None
        finally:
            self.state["ask"] = None
        if member == "RequestConfirmation":
            if value is True:
                return "", ()
        elif value and member == "RequestPinCode":
            return "s", (str(value)[:16],)
        elif re.fullmatch(r"\d{1,6}", str(value or "")):
            return "u", (int(value),)
        raise no


# -- the serial line ----------------------------------------------------------------

def _element(data, at=0):
    """One data element of SDP: (value, where the next one begins). Sequences are lists, UUIDs numbers."""
    kind, size, at = data[at] >> 3, data[at] & 7, at + 1
    if size > 4:
        count = 1 << (size - 5)
        size, at = int.from_bytes(data[at:at + count], "big"), at + count
    else:
        size = 0 if not kind else 1 << size
    if at + size > len(data):
        raise ValueError("short")
    part = data[at:at + size]
    if kind in (6, 7):
        value, inner = [], 0
        while inner < len(part):
            each, inner = _element(part, inner)
            value.append(each)
        return value, at + size
    if kind == 3:
        return int.from_bytes(part[:4] if size == 16 else part, "big"), at + size
    return int.from_bytes(part, "big") if kind in (1, 2, 5) else part, at + size


def channels(data):
    """The RFCOMM channels in the attribute lists of an SDP answer."""
    found = []

    def walk(value):
        if isinstance(value, list):
            if len(value) >= 2 and value[0] == 3 and isinstance(value[1], int) and 1 <= value[1] <= 30:
                found.append(value[1])
            for each in value:
                walk(each)
    walk(_element(data)[0])
    return found


def _channel(address):
    """On which channel the device offers its serial line."""
    with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP) as s:
        s.settimeout(12)
        s.connect((address, 1))
        lists, more = b"", b"\0"
        for number in range(1, 9):
            asked = b"\x35\x03\x19" + struct.pack(">H", SERIAL) + b"\x02\x00" + b"\x35\x03\x09\x00\x04" + more
            s.send(struct.pack(">BHH", 6, number, len(asked)) + asked)
            answer = s.recv(2048)
            if len(answer) < 8 or answer[0] != 7:
                break
            count = int.from_bytes(answer[5:7], "big")
            lists, more = lists + answer[7:7 + count], answer[7 + count:]
            if more[:1] in (b"", b"\0"):
                break
        found = channels(lists) if lists else []
        return found[0] if found else 1


def dial(address):
    """A connected socket. Blocks, so it runs in a thread."""
    if not hasattr(socket, "AF_BLUETOOTH"):
        raise NoDevice("btno")
    try:
        try:
            channel = _channel(address)
        except (ValueError, IndexError):
            channel = 1
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        try:
            s.settimeout(12)
            s.connect((address, channel))
        except BaseException:
            s.close()
            raise
        return s
    except PermissionError:
        raise NoDevice("rights")
    except OSError as err:
        log.info("Bluetooth %s: %s", address, err)
        raise NoDevice("btno" if err.errno in (97, 93) else "busy" if err.errno == 16 else "bt")
