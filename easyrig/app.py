"""Web server: pages, API and the two WebSockets (state and audio)."""

import asyncio
import json
import logging
import os
import re
import ssl
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from . import __version__, audio, auth, hamlib
from .certs import Certificates, host_label, local_addresses
from .config import Config
from .countries import country
from .lookup import SERVICES, Lookup
from .logbook import Logbook, LogError
from . import rotor, ultrabeam
from .rig import Rig, check_settings
from .tasks import end
from .update import Updater, UpdateError
from .upload import Uploader, UploadError

log = logging.getLogger("easyrig")
STATIC = Path(__file__).parent / "static"
OPEN = {"/api/me", "/api/login", "/api/setup"}
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; connect-src 'self' wss:; img-src 'self' data:; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
}


def problem(word, status=400):
    return web.json_response({"error": word}, status=status)


def serial_ports():
    by_id = sorted(Path("/dev/serial/by-id").glob("*")) if Path("/dev/serial/by-id").is_dir() else []
    ports = [{"id": str(p), "name": p.name.replace("usb-", "", 1).replace("_", " ")} for p in by_id]
    seen = {str(p.resolve()) for p in by_id}
    for pattern in ("ttyUSB*", "ttyACM*", "ttyAMA*"):
        ports += [{"id": str(p), "name": p.name} for p in sorted(Path("/dev").glob(pattern)) if str(p) not in seen]
    return ports


def station_details(data):
    """Everything about the station but call and locator; all of it may stay empty."""
    def text(key):
        return " ".join(str(data.get(key) or "").split())[:60]

    def whole(key, low, high):
        value = str(data.get(key) or "").strip()
        if not value:
            return ""
        if not re.fullmatch(r"-?\d{1,5}", value) or not low <= int(value) <= high:
            raise ValueError(key)
        return int(value)

    def pattern(key, allowed):
        value = str(data.get(key) or "")
        if value and not re.fullmatch(allowed, value):
            raise ValueError(key)
        return value

    altitude = str(data.get("altitude", "")).strip()
    return {
        "name": text("name"), "qth": text("qth"), "country": pattern("country", r"[A-Z]{2}"),
        "altitude": 0 if altitude == "0" else whole("altitude", -500, 9000),
        "iaru": whole("iaru", 1, 3), "itu": whole("itu", 1, 90), "cq": whole("cq", 1, 40),
        "timezone": pattern("timezone", r"[A-Za-z0-9_+/-]{1,64}"), "units": "mi" if data.get("units") == "mi" else "km",
    }


class Server:
    def __init__(self, data_dir, sim=False, https_port=443, http_port=80):
        self.config, self.sim = Config(data_dir), sim
        self.https_port, self.http_port = https_port, http_port
        self.log, self.certs = Logbook(data_dir), Certificates(data_dir)
        self.rig, self.audio = Rig(self.config, sim), audio.AudioHub(sim)
        self.rotor = rotor.Rotor(self.config, sim, self.rig.changed)
        self.antenna = None  # needs the running loop
        self.rotors = []
        self.audio.device = self.config["audio"]["device"]
        self.sessions, self.throttle = auth.Sessions(), auth.Throttle()
        self.sockets, self.models, self._tasks = {}, [], []
        self.updater = Updater()
        self.lookup = Lookup(self.config)
        self.uploader = None  # needs the running loop
        self.ssl = None

    # -- start and stop ---------------------------------------------------

    def app(self):
        app = web.Application(middlewares=[self.guard], client_max_size=32 * 1024 * 1024)
        r = app.router
        r.add_get("/", self.page)
        r.add_get("/api/me", self.me)
        r.add_post("/api/setup", self.setup)
        r.add_post("/api/login", self.login)
        r.add_post("/api/logout", self.logout)
        r.add_post("/api/password", self.password)
        r.add_get("/api/settings", self.settings)
        r.add_put("/api/station", self.put_station)
        r.add_put("/api/rig", self.put_rig)
        r.add_put("/api/rotor", self.put_rotor)
        r.add_put("/api/antenna", self.put_antenna)
        r.add_put("/api/audio", self.put_audio)
        r.add_get("/api/models", self.get_models)
        r.add_get("/api/models/{id:\\d+}", self.get_model)
        r.add_get("/api/log", self.get_log)
        r.add_post("/api/log", self.add_log)
        r.add_delete("/api/log/{id:\\d+}", self.del_log)
        r.add_get("/api/log/export.{kind:adi|csv}", self.export_log)
        r.add_post("/api/log/import", self.import_log)
        r.add_get("/api/easyrig-ca.crt", self.get_ca)
        r.add_get("/api/update", self.get_update)
        r.add_post("/api/update/check", self.check_update)
        r.add_post("/api/update/install", self.install_update)
        r.add_post(r"/api/log/{id:\d+}/send", self.send_log)
        r.add_get("/api/call", self.get_call)
        r.add_get("/api/lookup", self.get_lookup)
        r.add_put("/api/services", self.put_services)
        r.add_get("/ws", self.ws_state)
        r.add_get("/ws/audio", self.ws_audio)
        r.add_static("/static/", STATIC)
        return app

    async def run(self):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.certs.ensure)
        self.ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
        self.ssl.load_cert_chain(self.certs.cert, self.certs.key)
        runner = web.AppRunner(self.app(), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, port=self.https_port, ssl_context=self.ssl).start()
        redirect = None
        if self.http_port:
            plain = web.Application()
            plain.router.add_route("*", "/{path:.*}", self.to_https)
            redirect = web.AppRunner(plain, access_log=None)
            await redirect.setup()
            await web.TCPSite(redirect, port=self.http_port).start()
        if self.sim:
            self.models = [{k: v for k, v in r.items() if k != "caps"} for r in hamlib.devices()["radios"]]
        else:
            self.models = await hamlib.list_models()
        self.rotors = hamlib.devices()["rotors"]
        self.antenna = ultrabeam.Ultrabeam(self.config, self.sim, self.rig, self.rig.changed)
        for device in (self.rig, self.rotor, self.antenna):
            device.start()
        self.uploader = Uploader(self.config, self.log, self.sim)
        self._tasks = [asyncio.ensure_future(t) for t in (self._broadcast(), self._housekeeping(), self._announce(), self.uploader.run())]
        try:
            await asyncio.Event().wait()
        finally:
            await end(*self._tasks)
            for ws in list(self.sockets):
                await ws.close(code=1001)
            await self.audio.close()
            for device in (self.antenna, self.rotor, self.rig):
                await device.stop()
            await runner.cleanup()
            if redirect:
                await redirect.cleanup()

    async def _broadcast(self):
        """Send changes to all open pages, at most ten times a second."""
        while True:
            await self.rig.changed.wait()
            self.rig.changed.clear()
            for ws, last in list(self.sockets.items()):
                await self._push(ws, last)
            await asyncio.sleep(0.1)

    async def _push(self, ws, last):
        diff = {}
        for name, device in (("rig", self.rig), ("rotor", self.rotor), ("antenna", self.antenna)):
            seen = last.setdefault(name, {})
            changed = {k: v for k, v in device.state.items() if k not in seen or seen[k] != v}
            if changed:
                seen.update(changed)
                diff[name] = changed
        if diff:
            try:
                await asyncio.wait_for(ws.send_json(diff), 5)
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                self.sockets.pop(ws, None)

    async def _housekeeping(self):
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(60)
            self.rig.save_memory()
            try:
                if await loop.run_in_executor(None, self.certs.ensure):
                    self.ssl.load_cert_chain(self.certs.cert, self.certs.key)
                    log.info("certificate renewed")
            except (RuntimeError, OSError, ssl.SSLError) as err:
                log.error("certificate: %s", err)

    async def _announce(self):
        """Make easyrig.local reachable even if the computer has another name."""
        proc, known = None, None
        try:
            while not self.sim and host_label() != "easyrig":
                address = next((a for a in local_addresses() if ":" not in a), None)
                if address and (address != known or (proc and proc.returncode is not None)):
                    if proc and proc.returncode is None:
                        proc.terminate()
                        await proc.wait()
                    proc, known = await asyncio.create_subprocess_exec(
                        "avahi-publish", "-a", "-R", "easyrig.local", address,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL), address
                await asyncio.sleep(30)
        except OSError:
            log.info("avahi-publish not found, easyrig.local is not announced")
        finally:
            if proc and proc.returncode is None:
                proc.terminate()

    # -- access -----------------------------------------------------------

    @web.middleware
    async def guard(self, request, handler):
        path = request.path
        origin = request.headers.get("Origin")
        if (request.method not in ("GET", "HEAD") or path.startswith("/ws")) and (
                origin is None or urlsplit(origin).netloc != request.host):
            return problem("origin", 403)
        needs_login = path.startswith(("/api/", "/ws")) and path not in OPEN
        if needs_login and not self.sessions.valid(request.cookies.get(auth.COOKIE)):
            return problem("login", 401)
        try:
            response = await handler(request)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return problem("invalid")
        if not response.prepared:
            response.headers.update(HEADERS)
            response.headers.setdefault("Cache-Control", "no-store" if path.startswith("/api/") else "no-cache")
        return response

    async def to_https(self, request):
        host = re.sub(r":\d+$", "", request.host)
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}|\[[0-9a-fA-F:.]+\]", host):
            return web.Response(status=400)
        port = "" if self.https_port == 443 else ":%d" % self.https_port
        return web.Response(status=307, headers={"Location": "https://%s%s/" % (host, port)})

    async def page(self, request):
        return web.FileResponse(STATIC / "index.html")

    async def me(self, request):
        login = self.sessions.valid(request.cookies.get(auth.COOKIE))
        answer = {"version": __version__, "sim": self.sim, "setup": not self.config["auth"], "login": login}
        if login:
            answer["station"] = self.config["station"]
        return web.json_response(answer)

    def _let_in(self):
        response = web.json_response({"ok": True})
        response.set_cookie(auth.COOKIE, self.sessions.create(), max_age=auth.SESSION_SECONDS, path="/",
                            httponly=True, secure=True, samesite="Strict")
        return response

    async def _hash(self, function, *args):
        return await asyncio.get_running_loop().run_in_executor(None, function, *args)

    async def setup(self, request):
        """First start: the code shown by the installer allows to set the password."""
        if self.config["auth"]:
            return problem("done", 409)
        data, who = await request.json(), request.remote
        if self.throttle.wait(who):
            return web.json_response({"error": "wait", "seconds": self.throttle.wait(who)}, status=429)
        if str(data.get("code", "")).strip() != self.config["setup_code"]:
            self.throttle.failed(who)
            return problem("code", 403)
        password = str(data.get("password", ""))
        if len(password) < auth.MIN_LENGTH:
            return problem("short")
        self.throttle.ok(who)
        self.config["auth"] = await self._hash(auth.hash_password, password)
        self.config["setup_code"] = ""
        self.config.save()
        return self._let_in()

    async def login(self, request):
        data, who = await request.json(), request.remote
        if self.throttle.wait(who):
            return web.json_response({"error": "wait", "seconds": self.throttle.wait(who)}, status=429)
        if not await self._hash(auth.check_password, str(data.get("password", "")), self.config["auth"]):
            self.throttle.failed(who)
            return problem("password", 403)
        self.throttle.ok(who)
        return self._let_in()

    async def logout(self, request):
        self.sessions.drop(request.cookies.get(auth.COOKIE))
        response = web.json_response({"ok": True})
        response.del_cookie(auth.COOKIE, path="/")
        return response

    async def password(self, request):
        data = await request.json()
        if not await self._hash(auth.check_password, str(data.get("old", "")), self.config["auth"]):
            await asyncio.sleep(1)
            return problem("password", 403)
        if len(str(data.get("new", ""))) < auth.MIN_LENGTH:
            return problem("short")
        self.config["auth"] = await self._hash(auth.hash_password, str(data["new"]))
        self.config.save()
        self.sessions.clear()
        for ws in list(self.sockets):
            await ws.close(code=4001)
        return self._let_in()

    # -- settings ---------------------------------------------------------

    async def settings(self, request):
        info = await self._hash(self.certs.info)
        return web.json_response({
            "station": self.config["station"], "rig": self.config["rig"], "rotor": self.config["rotor"], "antenna": self.config["antenna"], "rotors": self.rotors, "audio": self.config["audio"], "services": {**self.lookup.info(), **self.uploader.info()},
            "ports": serial_ports(), "sounds": await audio.list_devices(), "tls": info})

    async def put_station(self, request):
        data = await request.json()
        call, locator = str(data.get("call", "")).strip().upper(), str(data.get("locator", "")).strip()
        if call and not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            return problem("call")
        if locator and not re.fullmatch(r"[A-Ra-r]{2}\d{2}([A-Xa-x]{2}(\d{2})?)?", locator):
            return problem("locator")
        locator = locator[:4].upper() + locator[4:].lower()
        try:
            self.config["station"] = {"call": call, "locator": locator, **station_details(data)}
        except ValueError:
            return problem("invalid")
        self.config.save()
        return web.json_response(self.config["station"])

    async def put_rig(self, request):
        try:
            conf = check_settings(await request.json(), self.models)
            self._own_port("rig", conf["port"])
            self.config["rig"] = conf
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err) in ("model", "port", "port_used", "baud", "civ") else "invalid")
        self.config.save()
        await self.rig.restart()
        return web.json_response(self.config["rig"])

    def _own_port(self, name, port):
        """Two devices on one serial port would disturb each other."""
        for other in ("rig", "rotor", "antenna"):
            conf = self.config[other]
            if other != name and port.startswith("/dev/") and conf.get("enabled", True) and conf["port"] and os.path.realpath(conf["port"]) == os.path.realpath(port):
                raise ValueError("port_used")

    async def put_rotor(self, request):
        try:
            conf = rotor.check_settings(await request.json(), self.rotors, self.sim)
            if conf["enabled"]:
                self._own_port("rotor", conf["port"])
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err) in ("model", "port", "port_used") else "invalid")
        self.config["rotor"] = conf
        self.config.save()
        await self.rotor.restart()
        return web.json_response(conf)

    async def put_antenna(self, request):
        try:
            conf = ultrabeam.check_settings(await request.json(), self.sim)
            if conf["enabled"]:
                self._own_port("antenna", conf["port"])
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err) in ("port", "port_used") else "invalid")
        self.config["antenna"].update(conf)
        self.config.save()
        await self.antenna.restart()
        return web.json_response(self.config["antenna"])

    async def put_audio(self, request):
        device = str((await request.json()).get("device", ""))
        if device and device not in [d["id"] for d in await audio.list_devices()]:
            return problem("device")
        self.config["audio"] = {"device": device}
        self.config.save()
        await self.audio.configure(device)
        return web.json_response(self.config["audio"])

    async def get_models(self, request):
        return web.json_response(self.models)

    async def get_model(self, request):
        if self.sim:
            return web.json_response({"baud": 0})
        caps = await hamlib.model_caps(request.match_info["id"])
        return web.json_response({"baud": caps["baud"]})

    async def get_ca(self, request):
        return web.Response(body=self.certs.ca.read_bytes(), headers={
            "Content-Type": "application/x-x509-ca-cert", "Content-Disposition": 'attachment; filename="easyrig-ca.crt"'})

    # -- updates ----------------------------------------------------------

    async def get_update(self, request):
        return web.json_response(self.updater.info())

    async def check_update(self, request):
        try:
            await self.updater.check()
        except UpdateError as err:
            return problem(str(err), 502)
        return web.json_response(self.updater.info())

    async def install_update(self, request):
        if self.rig.state["ptt"]:
            return problem("transmitting")
        try:
            self.updater.install()
        except UpdateError as err:
            return problem(str(err))
        return web.json_response(self.updater.info())

    # -- logbook ----------------------------------------------------------

    @staticmethod
    def _filters(request):
        return {k: request.query.get(k, "")[:40] for k in ("call", "band", "mode", "start", "end")}

    async def get_log(self, request):
        limit = request.query.get("limit", "")
        limit = min(500, int(limit)) if re.fullmatch(r"[1-9]\d{0,3}", limit) else 500
        total, rows = self.log.find(limit=limit, **self._filters(request))
        return web.json_response({"total": total, "rows": rows, "stopped": self.uploader.stopped()})

    async def get_call(self, request):
        """What is known about a callsign while it is being typed."""
        call = request.query.get("call", "").upper()
        if not re.fullmatch(r"[A-Z0-9/]{1,20}", call):
            return problem("call")
        return web.json_response({"country": country(call), "known": self.log.known(call) if len(call) > 2 else {}})

    async def get_lookup(self, request):
        """The same from QRZ.com and HamQTH; slower, so the page asks separately."""
        call = request.query.get("call", "").upper()
        if not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            return problem("call")
        return web.json_response(await self.lookup.find(call))

    async def put_services(self, request):
        data = await request.json()
        stored = {}
        for service in SERVICES:
            new, old = data.get(service) or {}, self.config["services"][service]
            user, password = str(new.get("user", "")).strip()[:60], str(new.get("password", ""))[:200]
            # An empty password field means "leave it", an empty user name deletes the account.
            stored[service] = {"user": user, "password": password or (old["password"] if user == old["user"] else "")} if user else {"user": "", "password": ""}
        self.config["services"].update(stored)
        sending = await self.uploader.save(data)  # saves the settings
        self.lookup.reset()
        return web.json_response({"services": {**self.lookup.info(), **self.uploader.info()},
                                  "result": {**await self.lookup.test(), **sending}})

    async def add_log(self, request):
        data = await request.json()
        rig = self.rig.state
        if rig["status"] == "online":
            data.setdefault("freq", rig["freq"])
            data.setdefault("mode", rig["mode"])
        if not data.get("mode"):
            return problem("mode")
        data.pop("time", None)  # always the server's UTC
        try:
            new = self.log.add(data)
        except LogError as err:
            return problem(str(err))
        if not new:
            return problem("known", 409)
        self.uploader.logged(new)
        return web.json_response({"id": new})

    async def send_log(self, request):
        try:
            self.uploader.send(int(request.match_info["id"]), str((await request.json()).get("service", "")))
        except UploadError as err:
            return problem("send_" + err.word)
        return web.json_response({"ok": True})

    async def del_log(self, request):
        return web.json_response({"ok": self.log.delete(int(request.match_info["id"]))})

    async def export_log(self, request):
        kind = request.match_info["kind"]
        if kind == "adi":
            text = self.log.adif(self.config["station"], **self._filters(request))
        else:
            text = self.log.csv(**self._filters(request))
        return web.Response(text=text, content_type="text/csv" if kind == "csv" else "text/plain", charset="utf-8",
                            headers={"Content-Disposition": 'attachment; filename="easyrig-log.%s"' % kind})

    async def import_log(self, request):
        raw = await request.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
        return web.json_response(await self._hash(self.log.import_adif, text))

    # -- live connections -------------------------------------------------

    async def ws_state(self, request):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=4096)
        await ws.prepare(request)
        last = {}
        self.sockets[ws] = last
        await self._push(ws, last)
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if isinstance(data, dict) and isinstance(data.get("cmd"), str):
                    error = await {"rotor": self.rotor, "antenna": self.antenna}.get(str(data.get("dev")), self.rig).command(data)
                    if error:
                        last.clear()  # show the real state again
                        await ws.send_json({"error": error, "dev": str(data.get("dev") or "rig")[:10]})
                        await self._push(ws, last)
        finally:
            self.sockets.pop(ws, None)
        return ws

    async def ws_audio(self, request):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=1024, compress=False)
        await ws.prepare(request)
        queue = self.audio.listen()

        async def pump():
            shown = None
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), 2)
                    if shown:
                        shown = None
                        await ws.send_json({"error": ""})
                    await ws.send_bytes(data)
                except asyncio.TimeoutError:
                    if self.audio.error and self.audio.error != shown:
                        shown = self.audio.error
                        await ws.send_json({"error": shown})

        task = asyncio.ensure_future(pump())
        try:
            async for _ in ws:
                pass
        finally:
            await end(task)
            await self.audio.leave(queue)
        return ws
