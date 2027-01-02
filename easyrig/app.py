"""Web server: pages, API and the two WebSockets (state and audio)."""

import asyncio
import base64
import collections
import contextlib
import copy
import io
import json
import logging
import os
import re
import shutil
import socket
import ssl
import struct
import tempfile
import time
import types
import zipfile
from pathlib import Path
from urllib.parse import quote, urlsplit

from aiohttp import WSMsgType, web

from . import __version__, audio, auth, ft, hamlib
from .certs import Certificates, CertError, host_label, local_addresses
from .config import DEFAULTS, Config
from .countries import country
from .device import NoDevice
from .door import Door
from .lookup import SERVICES, Lookup
from .lotw import LotwError
from .origin import Origins
from .localweather import LocalWeather
from .logbook import Logbook, LogError
from .mailbox import MailError
from . import acme, ardop, atlas, awards, backup, beacon, bluetooth, camera, closing, diary, club, cluster, cw, cwread, drafts, eq, export, files, filters, finder, forms, freedv, js8, js8text, logins, mfa, net, network, places, prefs, qr, reach, restore, psk, rtty, sstv, mail, packet, pactor, pat, ptlevel, rotor, sculan, sdr, sets, tx, ultrabeam, vara, winlink
from .rig import FTDX10, Rig, check_connectors, check_settings
from .tasks import end, gone, within
from .system import System, characters, memory, size
from .weather import WAVES, Sun, Weather, place
from .xota import Xota
from .update import RUNNING, Updater, UpdateError
from .upload import Uploader, UploadError

ALONE = 600  # seconds without any open page, then the decoders rest
log = logging.getLogger("easyrig")
STATIC = Path(__file__).parent / "static"
OPEN = {"/api/me", "/api/login", "/api/setup", "/api/logout", "/api/forgot", "/api/reset", "/api/busy"}
# All that the users of a club station may do, everything else is for the administrator.
FOR_USERS = re.compile(r"GET (/api/about|/ws|/ws/audio|/ws/spectrum|/ws/camera|/ws/mic|/api/(spots|lines|worked(/(grids|calls))?|weather|local(/rain(/\d)?)?|sun/\w+(/film)?|xota|settings|js8(/box)?|wspr|rtty|psk|sstv|sstv/picture/\d+|album(/\d+)?|lotw|awards(/\w+(/qsos)?)?|log|log/atlas|log/mail|log/sync|log/export\.\w+|call|lookup|update|easyrig-ca\.crt|cw|eq|filters|prefs|draft|net|gateways/\w+(/own)?|forms(/page|/ask)?|winlink(/\w+(/[\w-]+(/\d+)?)?)?))"
                       r"|POST /api/(guided|album|lotw/\w+|spot|test|js8/length|psk/sound|sstv/picture|log|log/import|log/mail|log/send|log/sync|log/\d+/send|net/\w+|password|mfa/(begin|confirm|off|spare)|winlink/\w+)|PUT /api/(operator|services|lotw|cw|eq|prefs|filters/(dx|ota)|draft/(qso|mail)|rtty|psk|sstv/picture/\d+|log/\d+)|DELETE /api/(log|album)/\d+")
# The station itself is not for a QSL manager who may not transmit; what comes over the live connection is refused there.
NOT_AT_DESK = re.compile(r"GET /ws/(mic|audio|spectrum)|POST /api/(js8/length|psk/sound|sstv/picture|net/\w+|test|winlink/connect)")
# The test mode: what would go out to others or change the real logbook. The radio itself is guarded in tx.py.
NOT_IN_TEST = re.compile(r"POST /api/(spot|log/(import|send|sync|\d+/send)|lotw/(sync|all|send)|winlink/connect)|(PUT|DELETE) /api/log/\d+|GET /ws/modem(/level)?")
PATIENCE = 10  # seconds for one message to one page
SAME_WAY, TOLD = 90, 12 * 3600  # seconds: somebody else with the address of a connection that broke off so shortly before; and until the administrator hears of it again
LOG_MAILS, LOG_BYTES = 10, 15_000_000  # logbooks by mail: so many for each user in an hour, and the largest
OWN_PICTURES = 200  # so many a user can keep for sending
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; connect-src 'self' wss:; img-src 'self' data:; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
}


def called(config, user):
    """The name that a person sees; the built-in account goes by the callsign of the owner."""
    return club.owner(config) if user == auth.ADMIN else user


def file_name(call, kind):
    """A logbook as a file: "oe4jhw.adi"."""
    return "%s.%s" % (re.sub(r"[^a-z0-9]+", "-", call.lower()).strip("-") or "log", kind)


def problem(word, status=400):
    return web.json_response({"error": word}, status=status)


SIM_PORTS = ("CP2105 Enhanced COM Port", "CP2105 Standard COM Port", "FT232R USB UART", "PL2303 Serial")  # for trying the settings without any device


def serial_ports(sim=False):
    by_id = sorted(Path("/dev/serial/by-id").glob("*")) if Path("/dev/serial/by-id").is_dir() else []
    ports = [{"id": str(p), "name": p.name.replace("usb-", "", 1).replace("_", " ")} for p in by_id]
    seen = {str(p.resolve()) for p in by_id}
    for pattern in ("ttyUSB*", "ttyACM*", "ttyAMA*"):
        ports += [{"id": str(p), "name": p.name} for p in sorted(Path("/dev").glob(pattern)) if str(p) not in seen]
    # On a Mac, only for the simulation so far.
    ports += [{"id": str(p), "name": p.name[3:]} for p in sorted(Path("/dev").glob("cu.*")) if not re.search("bluetooth|debug|wlan", p.name, re.I)]
    if sim and not ports:
        ports = [{"id": "/dev/simulation%d" % i, "name": name + " (Simulation)"} for i, name in enumerate(SIM_PORTS)]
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
        self.acme, self._fetching = acme.Keeper(self.config, self.certs, lambda: None), None
        self._hunt = 0  # where we were as a Hound before another page
        self._rescued("", self.config, self.log)
        self._copying, self._copy_error = asyncio.Lock(), ""
        self.rig, self.audio = Rig(self.config, sim), audio.AudioHub(sim)
        self.rotor = rotor.Rotor(self.config, sim, self.rig.changed)
        self.antenna = self.sdr = self.tx = self.cluster = self.cw = None  # need the running loop
        self.rotors = []
        self.audio.device = self.config["audio"]["device"]
        self.audio.ears = self.rig.ears
        self.sessions, self.throttle, self.logins = auth.Sessions(self.config), auth.Throttle(), logins.Logins(self.config.dir)
        self.guesses, self.fresh_keys = auth.Throttle(), {}  # of the second step, by user; and keys that no app has confirmed yet
        self.touched, self.warned = {}, set()  # when somebody did something the last time, by login; who has been asked whether he is still there
        self.seats, self.put_out = {True: club.Seat(), False: club.Seat()}, {}  # administrators, users; put_out: whose login ended because somebody else took the seat
        self._noted, self._lost = {}, {}  # when it was written down that two have the same address; address -> [(user, time)]: connections that broke off without a word
        self.turns, self.people = club.Turns(self.config), {}  # people: open connection -> (token, user)
        self.members, self._members_lock = {}, None  # own logbook and accounts of each user
        self.club_book = None  # the same for the club station as a whole
        self.codes, self.mails, self._mailing, self._posted = mail.Codes(), auth.Throttle(), set(), {}
        self.sockets, self.models, self._tasks = {}, [], []
        self._finding = False
        self.reach = reach.Reach()
        self.books = {}  # user -> logbook -> its state, see Logbook.turn()
        self._gateways = {}  # modem, service codes -> (when, stations, for which locator)
        self.bluetooth = bluetooth.Bluetooth(self.sim)
        self.updater, self.system, self.origins = Updater(self._restart, self.config), System(), Origins()
        self.pretend = {"rows": [{"id": "00000000-0000-4000-8000-000000000001", "device": "eth0", "kind": "lan", "name": "LAN", "mac": "02:00:00:00:00:01", "auto": True, "now": "192.168.1.50", "prefix": 24,
                                  "gateway": "192.168.1.1", "servers": ["192.168.1.1"], "dns": [], "address": "", "fixed": 24}], "state": {}, "addresses": ["192.168.1.50"]}
        self.done, self.restart = asyncio.Event(), False
        self.lookup, self.weather, self.sun = Lookup(self.config), Weather(self.config), Sun()
        self.local = LocalWeather(self.config)
        self.sets = sets.Sets(self.config)
        self.xota = Xota()
        self.forms = forms.Library(self.config.dir / "winlink" / "forms")
        self.uploader = self.winlink = None  # need the running loop
        self.ssl = None

    # -- start and stop ---------------------------------------------------

    def app(self):
        app = web.Application(middlewares=[self.guard], client_max_size=32 * 1024 * 1024)
        r = app.router
        r.add_get("/", self.page)
        r.add_get("/terminal", self.terminal_page)
        r.add_get("/api/me", self.me)
        r.add_get("/api/busy", self.busy)
        r.add_get("/api/weather", self.get_weather)
        r.add_get("/api/local", self.get_local)
        r.add_get("/api/local/rain", self.get_rain)
        r.add_get(r"/api/local/rain/{number:[0-8]}", self.get_rain_tile)
        r.add_get(r"/api/sun/{wave:\w+}{film:(/film)?}", self.get_sun)
        r.add_get("/api/xota", self.get_xota)
        r.add_post("/api/export", self.export_settings)
        r.add_get("/api/sets", self.get_sets)
        r.add_post("/api/sets", self.save_set)
        r.add_post(r"/api/sets/{id:\w+}/load", self.load_set)
        r.add_delete(r"/api/sets/{id:\w+}", self.delete_set)
        r.add_post("/api/import", self.import_settings)
        r.add_get("/api/system", self.get_system)
        r.add_put("/api/remote", self.put_remote)
        r.add_get("/api/network", self.get_network)
        r.add_put("/api/network", self.put_network)
        r.add_post(r"/api/network/{action:keep|back}", self.settle_network)
        r.add_post("/api/system/{action}", self.power)
        r.add_get("/ws/terminal", self.ws_terminal)
        r.add_get("/ws/modem", self.ws_modem)
        r.add_get("/ws/modem/level", self.ws_level)
        r.add_post("/api/setup", self.setup)
        r.add_post("/api/login", self.login)
        r.add_post("/api/logout", self.logout)
        r.add_post("/api/forgot", self.forgot)
        r.add_post("/api/reset", self.reset)
        r.add_put("/api/mail", self.put_mail)
        r.add_post("/api/password", self.password)
        r.add_post("/api/mfa/begin", self.mfa_begin)
        r.add_post("/api/mfa/confirm", self.mfa_confirm)
        r.add_post("/api/mfa/off", self.mfa_off)
        r.add_post("/api/mfa/spare", self.mfa_spare)
        r.add_post("/api/mfa/user", self.mfa_user)
        r.add_put("/api/mfa", self.put_mfa)
        r.add_get("/api/settings", self.settings)
        r.add_put("/api/club", self.put_club)
        r.add_post("/api/club/end", self.end_turn)
        r.add_post("/api/users", self.put_user)
        r.add_delete("/api/users", self.del_user)
        r.add_put("/api/owner", self.put_owner)
        r.add_put("/api/station", self.put_station)
        r.add_put("/api/operator", self.put_operator)
        r.add_put("/api/targets", self.put_targets)
        r.add_put("/api/rig", self.put_rig)
        r.add_put("/api/rotor", self.put_rotor)
        r.add_put("/api/antenna", self.put_antenna)
        r.add_put("/api/audio", self.put_audio)
        r.add_get("/api/sdr", self.get_sdr)
        r.add_put("/api/sdr", self.put_sdr)
        r.add_put("/api/tx", self.put_tx)
        r.add_put("/api/keyer", self.put_keyer)
        r.add_put("/api/connectors", self.put_connectors)
        r.add_get("/api/logins", self.get_logins)
        r.add_get("/api/rtty", self.get_rtty)
        r.add_get("/api/sstv", self.get_sstv)
        r.add_post("/api/sstv/picture", self.post_picture)
        r.add_get(r"/api/sstv/picture/{id:\d+}", self.get_picture)
        r.add_put(r"/api/sstv/picture/{id:\d+}", self.put_picture)
        r.add_delete(r"/api/sstv/picture/{id:\d+}", self.delete_picture)
        r.add_get("/api/album", self.get_album)
        r.add_post("/api/album", self.post_album)
        r.add_get(r"/api/album/{id:\d+}", self.get_own_picture)
        r.add_delete(r"/api/album/{id:\d+}", self.delete_own_picture)
        r.add_put("/api/rtty", self.put_rtty)
        r.add_get("/api/js8", self.get_js8)
        r.add_get("/api/wspr", self.get_wspr)
        r.add_get("/api/js8/box", self.get_js8_box)
        r.add_post("/api/js8/length", self.js8_length)
        r.add_get("/api/psk", self.get_psk)
        r.add_put("/api/psk", self.put_psk)
        r.add_post("/api/psk/sound", self.psk_sound)
        r.add_get("/api/cw", self.get_cw)
        r.add_put("/api/cw", self.put_cw)
        r.add_get("/api/eq", self.get_eq)
        r.add_put("/api/eq", self.put_eq)
        r.add_get("/api/filters", self.get_filters)
        r.add_get("/api/prefs", self.get_prefs)
        r.add_put("/api/prefs", self.put_prefs)
        r.add_put("/api/filters/{kind}", self.put_filters)
        r.add_get("/api/draft", self.get_draft)
        r.add_put("/api/draft/{kind}", self.put_draft)
        r.add_get("/api/net", self.get_net)
        r.add_post("/api/net/{action}", self.do_net)
        r.add_get("/api/backup", self.get_backup)
        r.add_post("/api/backup", self.post_backup)
        r.add_put("/api/backup", self.put_backup)
        r.add_post("/api/rescued", self.read_rescued)
        r.add_post("/api/samevpn", self.read_same_way)
        r.add_get("/api/leave", self.get_leave)
        r.add_put("/api/leave", self.put_leave)
        r.add_put("/api/cluster", self.put_cluster)
        r.add_get("/api/lines", self.get_lines)
        r.add_get("/api/worked", self.get_worked)
        r.add_get("/api/worked/grids", self.get_grids)
        r.add_get("/api/worked/calls", self.get_slots)
        r.add_get("/api/log/atlas", self.get_atlas)
        r.add_get("/api/spots", self.get_spots)
        r.add_get("/api/models", self.get_models)
        r.add_post("/api/rig/find", self.find_rig)
        r.add_post(r"/api/{device:rotor|antenna}/find", self.find_device)
        r.add_post("/api/spot", self.post_spot)
        r.add_get("/api/about", self.get_about)
        r.add_post("/api/guided", self.guided)
        r.add_get("/api/models/{id:\\d+}", self.get_model)
        r.add_get("/api/log", self.get_log)
        r.add_post("/api/log", self.add_log)
        r.add_post("/api/test", self.post_test)
        r.add_put(r"/api/log/{id:\d+}", self.edit_log)
        r.add_delete(r"/api/log/{id:\d+}", self.del_log)
        r.add_get("/api/log/export.{kind:adi|csv|cbr}", self.export_log)
        r.add_get("/api/log/mail", self.get_log_mail)
        r.add_post("/api/log/mail", self.post_log_mail)
        r.add_post("/api/log/import", self.import_log)
        r.add_get("/api/lotw", self.get_lotw)
        r.add_put("/api/lotw", self.put_lotw)
        r.add_post("/api/lotw/{what:cert|sync|all|send}", self.post_lotw)
        r.add_get("/api/awards", self.get_awards)
        r.add_get("/api/awards/{id}", self.get_award)
        r.add_get("/api/awards/{id}/qsos", self.get_award_qsos)
        r.add_get("/api/easyrig-ca.crt", self.get_ca)
        r.add_get("/api/certificate", self.get_certificate)
        r.add_post("/api/certificate", self.post_certificate)
        r.add_put("/api/certificate", self.put_acme)
        r.add_delete("/api/certificate", self.delete_certificate)
        r.add_get("/api/update", self.get_update)
        r.add_post("/api/update/check", self.check_update)
        r.add_post("/api/update/channel", self.choose_updates)
        r.add_post("/api/update/install", self.install_update)
        r.add_post(r"/api/log/{id:\d+}/send", self.send_log)
        r.add_post("/api/log/send", self.send_logs)
        r.add_get("/api/log/sync", self.get_log_sync)
        r.add_post("/api/log/sync", self.post_log_sync)
        r.add_get("/api/call", self.get_call)
        r.add_get("/api/lookup", self.get_lookup)
        r.add_put("/api/services", self.put_services)
        r.add_put("/api/modems", self.put_modems)
        r.add_post("/api/modems/probe", self.probe_modem)
        r.add_get("/api/bluetooth", self.get_bluetooth)
        r.add_get("/api/diary", self.get_diary)
        r.add_post("/api/diary/mail", self.post_diary_mail)
        r.add_post("/api/bluetooth", self.post_bluetooth)
        r.add_get(r"/api/gateways/{modem:\w+}", self.get_gateways)
        r.add_get(r"/api/gateways/{modem:\w+}/own", self.get_own_gateways)
        r.add_get("/api/winlink", self.get_winlink)
        r.add_get("/api/forms", self.get_forms)
        r.add_get("/api/forms/page", self.get_form_page)
        r.add_get("/api/forms/ask", self.get_form_ask)
        r.add_post(r"/api/forms/{action:load|add|drop}", self.do_forms)
        r.add_get(r"/api/winlink/{box:\w+}", self.get_mails)
        r.add_get(r"/api/winlink/{box:\w+}/{mid:[\w-]+}", self.get_mail)
        r.add_get(r"/api/winlink/{box:\w+}/{mid:[\w-]+}/{index:\d+}", self.get_attachment)
        r.add_post(r"/api/winlink/{action:\w+}", self.do_winlink)
        r.add_get("/ws", self.ws_state)
        r.add_get("/ws/audio", self.ws_audio)
        r.add_get("/ws/spectrum", self.ws_spectrum)
        r.add_get("/ws/camera", self.ws_camera)
        r.add_get("/api/webcam", self.get_webcam)
        r.add_put("/api/webcam", self.put_webcam)
        r.add_get("/ws/mic", self.ws_mic)
        r.add_static("/static/", STATIC)
        return app

    async def run(self):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.certs.ensure)
        self.ssl = await loop.run_in_executor(None, self.certs.context)
        runner = web.AppRunner(self.app(), access_log=None)
        await runner.setup()
        await self.origins.refresh()  # the first visitor already has to be known as one from home
        door = Door(runner.server, self.https_port, lambda address: self.certs.outside() if self.origins.where(address) == "net" else self.ssl)
        door.open()
        redirect = None
        if self.http_port:
            plain = web.Application()
            plain.router.add_get(r"/.well-known/acme-challenge/{token:[\w-]{1,200}}", self.answer_acme)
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
        self.sdr = sdr.Sdr(self.config, self.sim, self.rig, self.rig.changed)
        self.cameras = camera.Cameras(self.config, self.sim, self.rig.changed)
        self.tx = tx.Transmitter(self.config, self.sim, self.rig, self.antenna, self.audio, self.rig.changed)
        self._resume_tests()
        self.tx.ended, self.tx.echo = self._let_go, self._echo
        self.tx.may = lambda user, band: club.may_send(self.config, user, band)
        self.cw = cw.Cw(self.config, self.sim, self.rig, self.tx, self.rig.changed)
        self.cw.start_task()
        self.ft = ft.Digital(self.config, self.sim, self.rig, self.audio, self.tx, self.rig.changed, lambda user: any(who == user for _, who in self.people.values()), self._keep_fox,
                             lambda grid: reach.way(place(self.config["station"]["locator"]), place(grid))[0] if place(self.config["station"]["locator"] or "") and place(grid) else None, self._who_is, self._ft_done)
        self.ft.start()
        shared = (self.config, self.sim, self.rig, self.audio, self.tx, self.rig.changed, lambda: any(not club.at_desk(self.config, who) for _, who in self.people.values()), lambda: self.ft.state["gain"], self.ft.measure)
        self.rtty, self.psk, self.sstv = rtty.Rtty(*shared), psk.Psk(*shared), sstv.Sstv(*shared)
        self.psk.level = self.sstv.level = self.ft.level
        self.ft.level.testing = lambda: self.tx.state["test"]
        self.js8 = js8.Js8(*shared[:6], lambda user: any(who == user for _, who in self.people.values()), *shared[7:])
        self.js8.level = self.ft.level
        self.wspr = beacon.Beacon(*shared[:6], lambda user: any(who == user and ws.get("page") == "wspr" for ws, (_, who) in self.people.items()), *shared[7:])
        self.wspr.level = self.ft.level
        self.cwread = cwread.CwReader(self.config, self.sim, self.rig, self.audio, self.tx, self.rig.changed)
        self.freedv = freedv.FreeDV(self.sim, self.rig, self.audio, self.tx, self.rig.changed, self.ft.level, lambda: self.ft.state["gain"])
        self._receiving = asyncio.Lock()
        self.cluster = cluster.Cluster(self.config, self.sim, self.rig.changed)
        self.cluster.start()
        if not self.sim:
            await pactor.recover(Path(self.config.dir))
        for device in (self.rig, self.rotor, self.antenna):
            device.start()
        self.uploader = Uploader(self.config, self.log, self.sim)
        self.closing = closing.Closing(self.rig, self.rotor, self.antenna, lambda: self.system.ask("poweroff"), self.rig.changed)
        self._leveling = None  # whoever sets the levels of the PACTOR modem just now
        self.winlink = winlink.Winlink(self.config, self.config, self.sim, self, auth.ADMIN)
        self._members_lock = asyncio.Lock()
        await self._sync_members()
        await self.origins.refresh()
        self._tasks = [asyncio.ensure_future(self._steady(work)) for work in (self._watch_networks, self._broadcast, self._housekeeping, self._announce, self.uploader.run, self._night, self.acme.watch, self._clock, self._backups, self.cameras.watch,
                                                                              diary.Watch(self._note).beat)]
        try:
            await self.done.wait()
        finally:
            await self.rtty.stop()
            await self.psk.stop()
            await self.js8.stop()
            await self.wspr.stop()
            await self.sstv.stop()
            await self.freedv.stop()
            await self.cwread.stop()
            await self.ft.stop()
            await self.tx.stop()  # before everything else
            await self.cw.close()
            await self.winlink.close()
            await self.bluetooth.close()
            await end(*self._tasks, self.closing._task)
            for ws in list(self.people):
                await ws.close(code=1001)
            for member in [*self.members.values(), *filter(None, [self.club_book])]:
                await member.close()
            await self.audio.close()
            await self.sdr.stop()
            await self.cameras.stop()
            await self.cluster.stop()
            for device in (self.antenna, self.rotor, self.rig):
                await device.stop()
            door.close()
            await runner.cleanup()
            self.logins.close()
            if redirect:
                await redirect.cleanup()

    def _restart(self):
        """After an update from git; whoever has started EasyRIG starts it again."""
        self.restart = True
        self.done.set()

    # -- from where somebody comes -------------------------------------------

    async def _watch_networks(self):
        while True:
            await asyncio.sleep(30)
            await self.origins.refresh()

    def _where(self, request):
        return self.origins.where(request.remote, request.headers)

    def _barred(self, user, where):
        """Why this user (None: anybody) may not come from there, or ''."""
        if where != "local" and not self.config["remote"]["enabled"]:
            return "rem_off"
        access = (club.find_user(self.config, user) or {}).get("access", "both") if user and user != auth.ADMIN else "both"
        if access == "local" and where != "local":
            return "rem_user"
        return "loc_user" if access == "remote" and where == "local" else ""

    def _login_of(self, user):
        """Where the password of this user lies, and his second step."""
        return self.config["auth"] if user == auth.ADMIN else club.find_user(self.config, user)

    def _second(self, user, where):
        """What a login from there needs besides the password: "code", "setup" (he has none yet, but has to) or ''."""
        rule = self.config["mfa"]
        if where == "local" or where == "vpn" and not rule["vpn"]:
            return ""
        return "code" if (self._login_of(user) or {}).get("mfa") else "" if not rule["on"] else "code" if mfa.offered(self._login_of(user)) else "setup"

    def _unproved(self, token, user, where):
        """Logged in at home without the second step, and now from the internet: once more, please."""
        return "mfa_again" if user and self._second(user, where) and not self.sessions.proved(token) else ""

    async def _only_proved(self):
        """After the rule has changed: whoever is there without the second step has to go."""
        for ws, (token, user) in list(self.people.items()):
            if self._unproved(token, user, ws["where"]):
                await self._hang_up(lambda other, who, gone=token: other == gone, "mfa_again")

    def _arrive(self, ws, request):
        ws["where"], ws["address"], ws["came"] = self._where(request), request.remote, time.monotonic()
        if request["user"] not in {user for _, user in self.people.values()}:
            log.info("%s is here, from %s, %s", called(self.config, request["user"]), request.remote, ws["where"])
        self.people[ws] = (request["token"], request["user"])
        if club.is_admin(self.config, request["user"]) and network.state(self.system.network_dir).get("word") == "trying":
            self._keeping = asyncio.ensure_future(self._came_back(ws, request))

    def _same_way(self, ws, user):
        """With WireGuard every device needs a key and an address of its own. Two with the same one take the connection away from
        each other, and both pages stand still. That cannot be seen for certain: behind a router that makes the connection for a
        whole network it is normal. So the administrator is only told."""
        if ws["where"] != "vpn":
            return
        now, address = time.monotonic(), ws["address"]
        lost = self._lost[address] = [(who, at) for who, at in self._lost.get(address, []) if now - at < SAME_WAY]
        others = {who for other, (_, who) in self.people.items() if other is not ws and other["where"] == "vpn" and other["address"] == address} | {who for who, _ in lost}
        others.discard(user)
        if not others:
            return
        names = sorted({called(self.config, who) for who in (user, *others)}, key=str.casefold)
        kept, key = self.config["samevpn"], (address, *names)
        if now - self._noted.get(key, -TOLD) > 600:
            self._noted[key] = now
            log.warning("%s come from the same VPN address %s: do they use the same WireGuard access?", " and ".join(names), address)
        found = kept["found"]
        if address not in kept["quiet"] and time.time() - kept["read"].get(address, 0) > TOLD and (not found or found["address"] != address or found["users"] != names):
            self.config["samevpn"] = {**kept, "found": {"address": address, "users": names, "time": int(time.time())}}
            self.config.save()
            self._warn_same_way()

    def _warn_same_way(self):
        found = self._told_same_way()
        for ws in list(self.sockets):
            if found and club.is_admin(self.config, self.people.get(ws, ("", ""))[1]):
                self._say(ws, {"samevpn": found})

    def _told_same_way(self):
        kept = self.config["samevpn"]
        return kept["found"]

    async def read_same_way(self, request):
        """Read. quiet: never again for this address."""
        kept, quiet = self.config["samevpn"], (await request.json()).get("quiet") is True
        at = [kept["found"]["address"]] if kept["found"] else []
        self.config["samevpn"] = {"found": None, "read": dict([*kept["read"].items(), *((a, int(time.time())) for a in at)][-50:]), "quiet": [*kept["quiet"], *(at if quiet else [])][-50:]}
        self.config.save()
        return web.json_response({"ok": True})

    def _parted(self, ws, person):
        """For the log file: how a page has ended."""
        if not person:
            return  # put out, that is there already
        user, lost = person[1], ws.close_code in (None, 1006)
        if lost:
            self._lost.setdefault(ws["address"], []).append((user, time.monotonic()))
        log.info("page of %s %s, %s", called(self.config, user), "lost the connection" if lost else "closed", ws["address"])

    async def _came_back(self, ws, request):
        """Whoever logs in over the changed connection confirms it, whatever page he looks at."""
        await asyncio.sleep(7)
        if ws in self.people:
            await self._network(request)

    def _remote(self, request):
        people = {(user, ws["where"], ws["address"]) for ws, (_, user) in self.people.items()}
        return {**self.config["remote"], "mfa": self._rule(), "you": self._where(request), "people": [{"user": u, "from": f, "address": a} for u, f, a in sorted(people)]}

    async def put_remote(self, request):
        data = await request.json()
        enabled, url = bool(data.get("enabled")), str(data.get("url", self.config["remote"].get("url", "")) or "").strip().rstrip("/")
        if url and "://" not in url:
            url = "https://" + url
        if url and not re.fullmatch(r"https://([A-Za-z0-9.-]{1,200}|\[[0-9A-Fa-f:]{2,45}\])(:\d{1,5})?(/[A-Za-z0-9._~/-]{0,100})?", url):
            return problem("rem_url")
        if not enabled and self._where(request) != "local":
            return problem("rem_self")  # would lock himself out
        self.config["remote"] = {"enabled": enabled, "url": url}
        self.config.save()
        for ws, (_, user) in list(self.people.items()):
            if self._barred(user, ws["where"]):
                await self._hang_up(lambda token, who, gone=ws: self.people.get(gone) == (token, who) and self._barred(who, gone["where"]))
        return web.json_response(self._remote(request))

    async def get_about(self, request):
        """Where EasyRIG can be reached; the address for outside only counts while remote operation is on."""
        names = (await self._hash(self.certs.info))["names"]
        port = "" if self.https_port == 443 else ":%d" % self.https_port
        local = ["https://%s%s" % ("[%s]" % n if ":" in n else n, port) for n in names if n not in ("localhost", "127.0.0.1", "::1") and not n.lower().startswith("fe80")]
        remote = self.config["remote"]
        return web.json_response({"remote": remote["enabled"], "local": local, "url": remote.get("url", "") if remote["enabled"] else ""})

    async def _steady(self, work):
        """What has to run as long as the server does. An error in there must not leave all pages standing still."""
        while True:
            try:
                await work()
                return
            except Exception:
                log.exception("%s ended, it starts again", getattr(work, "__name__", work))
                await asyncio.sleep(1)

    def _note(self):
        """Once in a while for the log file: whether something grows."""
        people = sorted({called(self.config, user) for _, user in list(self.people.values())})
        try:
            size = "%d MB" % (memory() / 1e6)
        except (OSError, ValueError, IndexError):
            size = "?"
        return "memory %s, connections %d, users: %s" % (size, len(self.people), ", ".join(people) or "-")

    def _say(self, ws, data):
        """To one page, without waiting for it. Whoever does not take it is cut off after a while: then his page connects
        again by itself instead of standing still."""
        out = ws.setdefault("out", collections.deque())
        out.append(data)
        if not ws.get("writer"):
            ws["writer"] = asyncio.ensure_future(self._write(ws, out))

    @staticmethod
    def _busy(ws):
        room = ws.get("room")
        return bool(ws.get("writer")) or bool(room) and not room()

    async def _write(self, ws, out):
        """One after the other: two at the same time would mix up the compression of some versions of aiohttp."""
        why = ""
        try:
            while out and not why:
                if len(out) > 300:
                    why = "too slow"
                else:
                    await asyncio.wait_for(ws.send_json(out.popleft()), PATIENCE)
        except (ConnectionError, RuntimeError, asyncio.TimeoutError) as err:
            why = type(err).__name__
        except Exception:
            log.exception("sending failed")
            why = "error"
        finally:
            ws["writer"] = None
        if why:
            out.clear()
            if self.sockets.pop(ws, None) is not None:
                log.info("connection of %s cut off: %s", called(self.config, self.people.get(ws, ("", "?"))[1]), why)
            if ws.get("line"):
                ws["line"].abort()
        else:
            self.rig.changed.set()  # what has changed meanwhile

    @staticmethod
    def _give_way(request):
        """For sound and pictures. On a narrow line they get only what is left, or everything else would wait behind them
        for many seconds. Returns a function that tells whether there is room for the next piece."""
        line = request.transport
        plug = line.get_extra_info("socket") if line else None
        if plug is not None:
            with contextlib.suppress(OSError):
                plug.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32768)
        return lambda: line is None or line.get_write_buffer_size() < 12000

    async def _broadcast(self):
        """Send changes to all open pages, at most ten times a second."""
        while True:
            await self.rig.changed.wait()
            self.rig.changed.clear()
            new, self.cluster.fresh = self.cluster.fresh, []
            if new:
                await self._tell({"spots": new[-200:]})
            lines, self.ft.fresh = self.ft.fresh, []
            if lines:
                await self._tell({"lines": lines})
            told, self.js8.fresh = self.js8.fresh, {}
            if told:
                await self._tell({"js8_news": list(told.values())}, "js8")
            text, self.rtty.fresh = self.rtty.fresh, []
            if text:
                await self._tell({"rtty_text": text})
            text, self.psk.fresh = self.psk.fresh, []
            phases, self.psk.phases = self.psk.phases, []
            news = {**({"psk_text": text} if text else {}), **({"psk_phase": phases} if phases else {}), **({"psk_signals": self.psk.signals} if self.psk.signals_new else {})}
            self.psk.signals_new = False
            if news:
                await self._tell(news)
            rows, self.sstv.fresh = self.sstv.fresh, []
            if rows:  # only where they are looked at, they need some bandwidth
                await self._tell({"sstv_rows": rows, "sstv": {"rx": self.sstv.state["rx"]}}, "sstv", True)
            r, p = self.rtty.state, self.psk.state
            self.tx.look(self.ft.span() if self.ft.state.get("on") else self.js8.span() if self.js8.state["on"] else self.wspr.span() if self.wspr.state["on"] else (r["low"] - 50, r["shift"] + 100) if r["on"] else (p["hz"] - 100, 200) if p["on"] else (1100, 1300) if self.sstv.state["on"] else (1050, 900) if self.freedv.state["on"] else None)
            for ws, last in list(self.sockets.items()):
                self._push(ws, last)
            await asyncio.sleep(0.1)

    def _push(self, ws, last):
        """What has changed since the last time. A page that is still busy with that gets it later, and then at once."""
        if self._busy(ws):
            return
        diff, user = {}, self.people.get(ws, ("", ""))[1]
        radio, sender = self.rig, self.tx
        if self.tx.state["test"]:  # who tries something out sees his radio transmit, all others see it as it really is
            mine = self.tx.state["user"] == user
            radio = types.SimpleNamespace(state={**self.rig.state, "ptt": True, "meters": self.tx.meters}) if mine else self.rig
            sender = self.tx if mine else types.SimpleNamespace(state={**self.tx.state, "on": False, "user": ""})
        mine = self.winlink if user == auth.ADMIN else getattr(self.members.get(user), "winlink", None)
        for name, device in (("book", types.SimpleNamespace(state=self.books.get(user, {}))), *([("winlink", types.SimpleNamespace(state={**mine.state, "drives": mine.levels()}))] if mine else []), *([("webcam", self.cameras)] if self._may_look(user) else []), ("rig", radio), ("test", types.SimpleNamespace(state={"on": user in self.tests})), ("rotor", self.rotor), ("antenna", self.antenna), ("sdr", self.sdr), ("tx", sender), ("cluster", self.cluster), ("ft", self.ft), ("rtty", self.rtty), ("psk", self.psk), ("js8", self.js8), ("wspr", self.wspr), ("sstv", self.sstv), ("freedv", self.freedv), ("cwread", self.cwread), ("cw", self.cw), *([("closing", self.closing)] if club.is_admin(self.config, user) else [])):
            seen = last.setdefault(name, {})
            changed = {k: v for k, v in device.state.items() if k not in seen or seen[k] != v}
            if changed:
                seen.update(changed)
                diff[name] = changed
        if diff:
            self._say(ws, diff)

    async def _housekeeping(self):
        while True:
            for _ in range(20):
                await asyncio.sleep(3)
                if network.state(self.system.network_dir).get("word") == "trying":
                    break  # there may be a new address, and the certificate has to contain it
            else:
                self.rig.save_memory()
            try:
                if await asyncio.get_running_loop().run_in_executor(None, self.certs.ensure):
                    self.certs.reload()
                    log.info("certificate renewed")
            except (RuntimeError, OSError, ssl.SSLError) as err:
                log.error("certificate: %s", err)

    # -- club station: who is at the station --------------------------------

    async def _clock(self):
        shown, count = None, 0
        while True:
            await asyncio.sleep(1)
            for token, _ in list(self.people.values()):
                user = self.sessions.user(token)  # an open page keeps its login alive
                if user:
                    self.logins.seen(token, called(self.config, user))
            await self._one_each()
            await self._idle()
            for user in {user for _, user in self.people.values()}:
                now = {which: self._book_for(user, which).log.turn() for which in self._logs(user) if user == auth.ADMIN or user in self.members}
                if self.books.get(user) != now:  # the open pages mark who is in the log
                    self.books[user] = now
                    self.rig.changed.set()
            if not self.config["club"]["on"]:
                continue
            away = {user for ws, (_, user) in self.people.items() if ws["where"] != "local"}
            present = {user for _, user in self.people.values()}
            over = self.turns.tick(present, present - away)
            if over:
                await self._send_away(over, True)
            count += 1
            if (self.turns.holder, self._bosses()) != shown or count % 30 == 0:
                shown = self.turns.holder, self._bosses()
                await self._tell()

    def _touch(self, token):
        """Somebody has clicked, typed or logged a QSO: he is still there."""
        self.touched[token] = time.monotonic()
        if token in self.warned:
            self.warned.discard(token)
            for ws in [ws for ws in self.sockets if self.people.get(ws, ("",))[0] == token]:
                self._say(ws, {"idle": None})

    async def _idle(self):
        """Whoever does nothing for a while is logged out, if this is switched on. Transmitting and a running Winlink connection count as well.
        A minute before that the page asks. A page that has just come back gets the time to tell that somebody is there."""
        now, limit = time.monotonic(), self.config["club"]["idle_minutes"] * 60
        self.touched = {token: when for token, when in self.touched.items() if self.sessions.user(token)}
        self.warned &= set(self.touched)
        for token, user in set(self.people.values()):
            pages = [ws for ws, person in self.people.items() if person[0] == token]
            mine, state = self if user == auth.ADMIN else self.members.get(user), self.tx.state
            sends = state["user"] == user if state["on"] else self.rig.state["ptt"] and any(ws["where"] == "local" for ws in pages)  # at the radio itself
            if token not in self.touched or not self.config["club"]["idle"] or sends or mine and mine.winlink and mine.winlink.busy():
                self._touch(token)
                continue
            left = self.touched[token] + limit - now
            if left <= 0 and min(now - ws.get("came", 0) for ws in pages) > 15:
                log.info("%s is logged out, nothing done for %d minutes", called(self.config, user), limit // 60)
                await self._leave(token, user, "idle")
            elif 0 < left <= min(60, limit / 2) and token not in self.warned:
                self.warned.add(token)
                for ws in [ws for ws in pages if ws in self.sockets]:
                    self._say(ws, {"idle": left})

    async def _send_away(self, user, over=False):
        """Log a user out everywhere. over: tell him that his time has run out."""
        if user in self.members:
            self.members[user].winlink.cut("over")
        self.sessions.drop_user(user)
        for seat in self.seats.values():
            if seat.user == user:
                seat.leave(seat.token)
        self.logins.left(user=called(self.config, user))
        await self._hang_up(lambda token, who: who == user, over)
        await self._end_test(user)

    def _seat_of(self, user):
        """One for administrators, one for users, and one for each QSL manager who only works in the logbooks."""
        admin = club.is_admin(self.config, user)
        return self.seats.setdefault("desk " + user if not admin and club.at_desk(self.config, user) else admin, club.Seat())

    def _sign(self, user):
        """Somebody's callsign, or his name if he has none."""
        name = called(self.config, user)
        config = self.config if user == auth.ADMIN else self.members[user].config if user in self.members else None
        return name if club.is_call(name) or not config else config["station"]["call"] or name

    def _occupied(self, token, user):
        """If only one may be there at a time: {} or who is. Whoever is there already stays. An administrator can send a user away."""
        if not self.config["club"]["on"] or self.config["club"]["two"] or club.at_desk(self.config, user):
            return {}
        admin = club.is_admin(self.config, user)
        mine, other = self.seats.get(admin), self.seats.get(not admin)
        if mine and mine.token == token and not mine.free() or not other or other.free() or other.token == token or other.user == user:
            return {}
        return {"error": "user_here" if admin else "occupied", "user": self._sign(other.user), "seconds": None}

    def _seat(self, token, user):
        """Never two administrators at the same time, and never two users: {} or the reason why this browser has to wait."""
        occupied = self._occupied(token, user)
        if occupied:
            return occupied
        admin = club.is_admin(self.config, user)
        seat = self._seat_of(user)
        if not admin and seat.user != user:  # whose turn it is among the users has been decided before
            seat.leave(seat.token)
        if seat.take(token, user):
            return {}
        return {"error": "elsewhere"} if seat.user == user else {"error": "admin_here", "user": called(self.config, seat.user)}

    async def _put_out(self, token):
        """The one on the seat has to go, because somebody else logs in."""
        for seat in list(self.seats.values()):
            if token and seat.token == token:
                user = seat.user
                log.info("%s is logged out, somebody else takes over", called(self.config, user))
                seat.leave(token)
                self.put_out[auth.Sessions._key(token)] = time.monotonic()
                self.put_out = dict(list(self.put_out.items())[-50:])
                self.sessions.drop(token)
                self.logins.left(token)
                await self._hang_up(lambda other, who: other == token)
                if user not in {who for _, who in self.people.values()}:
                    await self._end_test(user)

    async def _one_each(self):
        """Somebody may have become an administrator while he was here. Whoever has no seat goes."""
        for token, user in set(self.people.values()):
            if self.sessions.user(token) == user and self._seat(token, user):
                await self._hang_up(lambda other, who, gone=token: other == gone)

    async def _hang_up(self, which, over=False):
        gone = [ws for ws, person in self.people.items() if which(*person)]
        for ws in gone:
            await self.tx.release(ws)
        for ws in gone:
            self.people.pop(ws, None)
            state = self.sockets.pop(ws, None) is not None
            try:
                if over and state:
                    await asyncio.wait_for(ws.send_json({"over": over}), 3)
                await asyncio.wait_for(ws.close(code=4001), 3)
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                pass

    def _bosses(self):
        """The administrators who have a page open. They have no turn of their own."""
        return sorted({self._sign(user) for _, user in list(self.people.values()) if club.is_admin(self.config, user)})

    def _turn(self, ws=None):
        """Who is at the station: everybody who is there sees the others."""
        if not self.config["club"]["on"]:
            return {"turn": None}
        return {"turn": {"user": self.turns.holder, "left": self.turns.left(), "sign": self._sign(self.turns.holder) if self.turns.holder else "", "admins": self._bosses()}}

    async def _tell(self, news=None, page="", spare=False):
        """spare: pictures, which may have a gap where the line is too narrow."""
        for ws in list(self.sockets):
            if (not page or ws.get("page") == page) and not (spare and self._busy(ws)):
                self._say(ws, news or self._turn(ws))

    async def _sync_members(self):
        """Uploads of a user go on while somebody else is at the station."""
        async with self._members_lock:
            wanted = [u["name"] for u in self.config["club"]["users"]] if self.config["club"]["on"] else []
            for name in [n for n in self.members if n not in wanted]:
                await self.members.pop(name).close()
            for name in wanted:
                if name not in self.members:
                    self.members[name] = club.Member(self.config, name, self.sim, self)
                    self._rescued(name, self.members[name].config, self.members[name].log)
            if self.config["club"]["on"] and not self.club_book:
                self.club_book = club.Member(self.config, None, self.sim, self)
                self._rescued("club", self.club_book.config, self.club_book.log)
            elif self.club_book and not self.config["club"]["on"]:
                old, self.club_book = self.club_book, None
                await old.close()

    def _mine(self, request):
        """Settings, logbook, callbook access and uploads of whoever is asking."""
        return self if request["user"] == auth.ADMIN else self.members[request["user"]]

    def _logs(self, user):
        """The logbooks this user may use, the first one is the usual one."""
        if not self.club_book or not self.config["club"]["call"]:
            return ["own"]
        if user == auth.ADMIN:
            return ["own", "club"] if not self.config["club"]["owner"] else ["club"] if self.log.empty() else ["club", "own"]
        return club.logs_of(club.find_user(self.config, user) or {})

    def _others(self, user):
        """The logbooks that only a QSL manager sees besides: "u:" and whose it is."""
        if not club.is_keeper(self.config, user):
            return []
        mine = self._logs(user)
        quiet = {auth.ADMIN} if "own" not in self._logs(auth.ADMIN) else set()  # he is the club, and there is nothing in a logbook of his own
        return [b for b in ("own", "club") if b not in mine and user != auth.ADMIN and (b == "own" or self.club_book and self.config["club"]["call"])] + ["u:" + n for n in (auth.ADMIN, *sorted(self.members, key=str.casefold)) if n != user and n not in quiet and (n == auth.ADMIN or "own" in club.logs_of(club.find_user(self.config, n) or {}) or not (club.find_user(self.config, n) or {}).get("club"))]

    def _foreign(self, request):
        """Has the page chosen the logbook of somebody else?"""
        wanted = request.query.get("log") or ""
        return wanted.startswith("u:") and wanted in self._others(request["user"])

    def _book(self, request):
        """The logbook that the page has chosen, as far as it is allowed."""
        wanted = request.query.get("log")
        if wanted and wanted in self._others(request["user"]):
            return self._book_for(wanted[2:], "own") if wanted.startswith("u:") else self._book_for(request["user"], wanted)
        return self._book_of(request, wanted)

    def _keeps(self, user):
        """May change everything in the common logbook, too."""
        return club.is_admin(self.config, user) or club.is_keeper(self.config, user)

    def _book_of(self, request, wanted):
        logs = self._logs(request["user"])
        return self._book_for(request["user"], wanted if wanted in logs else logs[0])

    def _book_for(self, user, which):
        return self.club_book if which == "club" else self if user == auth.ADMIN else self.members[user]

    async def put_club(self, request):
        try:
            new = club.check_settings({**{key: self.config["club"][key] for key in ("call", "two", "idle", "idle_minutes")}, **await request.json()})
        except (ValueError, TypeError) as err:
            return problem("call" if str(err) == "call" else "invalid")
        old = self.config["club"]
        if club.station(self.config) or old["owner"]:
            new["call"] = old["call"]  # comes from the list of users
        if new["on"] and old["call"] and not new["call"] and any("club" in club.logs_of(u) for u in old["users"]):
            return problem("clubcall")
        before = self.cluster.login()
        self.config["club"] = {**old, **new}
        self.config.save()
        if self.cluster.login() != before:
            await self.cluster.restart()
        self.turns.changed(old["minutes"])
        if not new["on"]:
            for user in old["users"]:
                self.turns.forget(user["name"])
                await self._send_away(user["name"])
        await self._sync_members()
        await self._tell()
        return web.json_response(self._club())

    def _club(self):
        """For the settings page: names only, never the hashes. person: the name that each of them can change himself, too."""
        last = self.logins.latest()
        person = lambda name: self.members[name].config["station"].get("name", "") if name in self.members else ""
        return {**self.config["club"], "users": [{"name": u["name"], "person": person(u["name"]), "email": u.get("email", ""), "log": u.get("log", "own"), "access": u.get("access", "both"), "admin": bool(u.get("admin")),
                                                 "qsl": bool(u.get("qsl")), "bands": u.get("bands"), "club": bool(u.get("club")), "word": bool(u.get("hash")), "mfa": bool(u.get("mfa")), "last": last.get(u["name"], 0)} for u in self.config["club"]["users"]],
                "own": {"name": club.owner(self.config), "club": bool(self.config["club"]["owner"]), "person": self.config["station"]["name"], "mfa": bool(self.config["auth"].get("mfa")), "last": last.get(club.owner(self.config), 0)}}

    async def end_turn(self, request):
        user = self.turns.holder
        if user:
            self.turns.leave(used_up=True)
            await self._send_away(user, True)
            await self._tell()
        return web.json_response({"ok": True})

    async def put_user(self, request):
        """A new user, or changes to an old one; then an empty password means "leave it".

        One of them can be the club station: its name is the callsign of the common logbook. Without a password nobody can log in as the club.
        """
        data = await request.json()
        try:
            name = club.user_name(data.get("name"))
        except ValueError:
            return problem("name")
        if name.casefold() == club.owner(self.config).casefold() and not club.find_user(self.config, name):
            return problem("usertaken")
        old, station, was_name = club.find_user(self.config, name), club.station(self.config), str(data.get("was") or "").strip().casefold()
        common = bool(data["club"]) if "club" in data else bool(old and old.get("club"))
        if common:
            if not club.is_call(name):
                return problem("call")
            if self.config["club"]["owner"] or station and was_name != station["name"].casefold() and old is not station:
                return problem("clubtwice")
            if old and old is not station and was_name != old["name"].casefold():
                return problem("usertaken")
            old = station or old
        password, email, books = str(data.get("password") or ""), str(data.get("email") or "").strip(), data.get("log", "own")
        if email and not mail.is_address(email):
            return problem("email")
        if common:  # QSOs that it has made as an ordinary user stay within reach
            books = "both" if old and old["name"] in self.members and (old.get("log", "own") == "both" or self.members[old["name"]].log.find(limit=1)[0]) else "club"
        access = data.get("access", "both")
        if books not in club.LOGS or access not in club.ACCESS:
            return problem("invalid")
        try:
            bands = club.check_bands(data.get("bands"))
        except (ValueError, TypeError):
            return problem("invalid")
        if name == request["user"] and access == ("local" if self._where(request) != "local" else "remote"):
            return problem("rem_self")
        if books != "own" and not common and not (old and old is not station and old.get("log", "own") == books) and (not self.config["club"]["call"] or old and old is station):
            return problem("clubcall")
        if len(password) < auth.MIN_LENGTH and (password or not old and not common):
            return problem("short")
        hashed = await self._hash(auth.hash_password, password) if password else {}
        old = club.find_user(self.config, old["name"]) if old else None
        if not old and not hashed and not common:
            return problem("short")  # deleted in the meantime
        was = old and (club.at_desk(self.config, old["name"]), bool(old.get("qsl")))
        users = [u for u in self.config["club"]["users"] if u is not old]
        login, admin = self.cluster.login(), bool(data.get("admin"))
        if old and common and old["name"] != name:
            await self._move_user(old["name"], name)
        elif old:
            name = old["name"]
        self.config["club"]["users"] = sorted(users + [{**(old or {}), "name": name, "email": email, "log": books, "access": access, "admin": admin, "qsl": bool(data.get("qsl")), "bands": bands, "club": common, **hashed}], key=lambda u: u["name"].casefold())
        if common or old and old.get("club"):
            self.config["club"]["call"] = name if common else ""
        self.config.save()
        if self.cluster.login() != login:
            await self.cluster.restart()
        if hashed or (old and old.get("email", "") != email):
            self.codes.drop(name)
        if old and (hashed or old.get("log", "own") != books or old.get("access", "both") != access or bool(old.get("admin")) != admin or was != (club.at_desk(self.config, name), bool(data.get("qsl")))):
            if admin or club.at_desk(self.config, name):
                self.turns.forget(name)  # no time limit any more
            await self._send_away(name)
        await self._sync_members()
        if "person" in data and name in self.members:
            mine = self.members[name].config
            mine["station"] = {**mine.data["station"], "name": station_details({"name": data["person"]})["name"]}
            mine.save()
        return web.json_response(self._club())

    async def _move_user(self, old, new):
        """Another name for the same user: his folder goes along."""
        self.turns.forget(old)
        self.codes.drop(old)
        await self._send_away(old)
        if old in self.members:
            await self.members.pop(old).close()
        before, after = club.folder(self.config, old), club.folder(self.config, new)
        if before.exists() and not after.exists():
            before.rename(after)
            mine = club.UserConfig(self.config, new)
            if mine.data["station"]["call"].casefold() == old.casefold():
                mine.data["station"]["call"] = new
                mine.save()
        self.logins.rename(old, new)

    async def put_owner(self, request):
        """Another callsign for the built-in account, which only he himself can change. In older installations it is called "admin"."""
        if request["user"] != auth.ADMIN:
            return problem("forbidden", 403)
        data = await request.json()
        name, old = str(data.get("name") or "").strip().upper(), club.owner(self.config)
        if not club.is_call(name):
            return problem("call")
        if club.find_user(self.config, name):
            return problem("usertaken")
        common, call = bool(data.get("club", self.config["club"]["owner"])), self.config["club"]["call"]
        if common and not self.config["club"]["owner"] and (club.station(self.config) or call and call != name):
            return problem("clubtwice")
        login, station = self.cluster.login(), {**self.config["station"], "call": self.config["station"]["call"] or name}
        if common or self.config["club"]["owner"]:
            self.config["club"] = {**self.config["club"], "owner": common, "call": name if common else ""}
        if "person" in data:
            station["name"] = station_details({"name": data["person"]})["name"]
        self.config["station"], self.config["owner"] = station, name
        self.config.save()
        self.logins.rename(old, name)
        if self.cluster.login() != login:
            await self.cluster.restart()
        log.info("%s goes by the name %s now", old, name)
        await self._tell()
        return web.json_response(self._club())

    async def del_user(self, request):
        old, login = club.find_user(self.config, request.query.get("name", "")), self.cluster.login()
        if not old and not self.config["club"]["owner"] and not club.station(self.config) and request.query.get("name", "") == self.config["club"]["call"]:
            self.config["club"]["call"] = ""  # entered before the club station was one of the users
            self.config.save()
            if self.cluster.login() != login:
                await self.cluster.restart()
        if old:
            if old.get("club"):
                self.config["club"]["call"] = ""  # the common logbook stays on the computer
            self.config["club"]["users"] = [u for u in self.config["club"]["users"] if u is not old]
            self.config.save()
            self.turns.forget(old["name"])
            self.codes.drop(old["name"])
            await self._send_away(old["name"])
            await self._sync_members()
            club.forget_accounts(self.config, old["name"])
            if self.cluster.login() != login:
                await self.cluster.restart()
            await self._tell()
        return web.json_response(self._club())

    # -- forgotten password -------------------------------------------------

    def _reset_possible(self):
        return bool(self.config["club"]["on"] and self.config["mail"]["host"])

    def _named(self, who):
        """Users by name or mail address; several may share an address."""
        who = str(who or "").strip()
        user = club.find_user(self.config, who)
        return [user] if user else [u for u in self.config["club"]["users"] if who and u.get("email", "").casefold() == who.casefold()]

    async def forgot(self, request):
        """The answer is always the same, so nobody learns which names exist."""
        data = await request.json()
        if not self._reset_possible():
            return problem("invalid")
        if self.mails.wait(request.remote):
            return web.json_response({"error": "wait", "seconds": self.mails.wait(request.remote)}, status=429)
        self.mails.failed(request.remote)  # every request counts
        lang = str(data.get("lang") or "en")
        for user in self._named(data.get("user"))[:10]:
            code = self.codes.create(user["name"]) if user.get("email") else None
            if code:
                task = asyncio.ensure_future(self._mail_code(user["email"], lang, user["name"], code))
                self._mailing.add(task)  # somebody has to hold it until it is done
                task.add_done_callback(self._mailing.discard)
        return web.json_response({"ok": True})

    async def _mail_code(self, address, lang, name, code):
        body = mail.text(lang, "m_text").replace("{user}", name).replace("{code}", code)
        try:
            await self._hash(mail.send, dict(self.config["mail"]), address, mail.text(lang, "m_subject"), body)
        except mail.MailError as err:
            log.warning("mail with a code could not be sent: %s", err)

    async def reset(self, request):
        data, who = await request.json(), request.remote
        if self.throttle.wait(who):
            return web.json_response({"error": "wait", "seconds": self.throttle.wait(who)}, status=429)
        password, code = str(data.get("password") or ""), re.sub(r"\s", "", str(data.get("code") or ""))
        if len(password) < auth.MIN_LENGTH:
            return problem("short")
        user = next((u for u in self._named(data.get("user")) if self.codes.right(u["name"], code)), None)
        if not user or not self._reset_possible():
            self.throttle.failed(who)
            return problem("code", 403)
        self.codes.drop(user["name"])
        self.throttle.ok(who)
        user.update(await self._hash(auth.hash_password, password))
        self.config.save()
        await self._send_away(user["name"])
        return web.json_response({"ok": True})

    async def put_mail(self, request):
        """Store the mail server and try it with a mail to the sender."""
        data = await request.json()
        try:
            conf = mail.check_settings(data, self.config["mail"])
        except (ValueError, TypeError) as err:
            return problem("email" if str(err) == "email" else "invalid")
        self.config["mail"] = conf
        self.config.save()
        if conf["host"]:
            lang = str(data.get("lang") or "en")
            try:
                worked = await self._hash(mail.send, dict(conf), conf["sender"], mail.text(lang, "m_test"), mail.text(lang, "m_testT"), True)
            except mail.MailError as err:
                word = str(err)
                if word == "login":
                    word = mail.provider(conf["host"]) or word
                return web.json_response({"error": "mail_" + word, "detail": err.detail}, status=502)
            if worked != conf and self.config["mail"] == conf:  # another port or encryption was right
                self.config["mail"] = worked
                self.config.save()
        return web.json_response(self._mail())

    def _mail(self):
        """For the settings page, without the password."""
        return {**{k: v for k, v in self.config["mail"].items() if k != "password"}, "stored": bool(self.config["mail"]["password"])}

    async def _announce(self):
        """Make easyrig.local reachable even if the computer has another name."""
        proc, known = None, None
        try:
            while not self.sim and host_label() != "easyrig":
                address = next((a for a in local_addresses() if ":" not in a), None)
                if address and (address != known or (proc and proc.returncode is not None)):
                    if proc and proc.returncode is None:
                        proc.terminate()
                        await gone(proc)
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
        if path in OPEN and path not in ("/api/me", "/api/logout") and self._barred(None, self._where(request)):
            return problem("rem_off", 403)
        if needs_login:
            token = request.cookies.get(auth.COOKIE)
            user = self.sessions.user(token)
            if not user or (user != auth.ADMIN and user not in self.members):
                return problem("login", 401)
            barred = self._barred(user, self._where(request)) or self._unproved(token, user, self._where(request))
            if barred:
                return problem(barred, 401)
            if not club.is_admin(self.config, user):
                if not FOR_USERS.fullmatch("%s %s" % (request.method, path)):
                    return problem("admin", 403)
                desk = club.at_desk(self.config, user)
                if desk and NOT_AT_DESK.fullmatch("%s %s" % (request.method, path)):
                    return problem("desk", 403)
                refused = {} if desk else self._occupied(token, user) or self.turns.take(user, self._where(request) == "local")
                if refused:
                    return web.json_response(refused, status=401)
            refused = self._seat(token, user)
            if refused:
                return web.json_response(refused, status=401)
            if user in self.tests and NOT_IN_TEST.fullmatch("%s %s" % (request.method, path)):
                return problem("test_no", 409)
            request["token"], request["user"] = token, user
            self.logins.seen(token, called(self.config, user), self._where(request), request.remote)
        try:
            response = await handler(request)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return problem("invalid")
        if not response.prepared:
            for name, value in HEADERS.items():
                response.headers.setdefault(name, value)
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
        token = request.cookies.get(auth.COOKIE)
        user = self.sessions.user(token)
        gone = not user and token and auth.Sessions._key(token) in self.put_out
        if user != auth.ADMIN and user not in self.members:
            user = None
        barred = self._barred(user, self._where(request)) or self._unproved(token, user, self._where(request))
        user = None if barred else user
        admin = club.is_admin(self.config, user)
        desk = bool(user) and club.at_desk(self.config, user)
        refused = self._occupied(token, user) or self.turns.take(user, self._where(request) == "local") if user and not admin and not desk else {}
        refused = refused or (self._seat(token, user) if user else {})
        answer = {"version": __version__, "sim": self.sim, "setup": not self.config["auth"], "login": bool(user) and not refused,
                  "club": self.config["club"]["on"], "reset": self._reset_possible()}
        if answer["setup"]:
            answer["ask"] = self.config["owner"] is None
        if barred:
            answer["why"] = {"error": barred}
        elif refused:
            answer["why"] = refused
        elif gone:
            answer["why"] = {"error": "taken"}
        elif user:
            answer.update(station=(self if user == auth.ADMIN else self.members[user]).config["station"], user=user, admin=admin, owner=self.config["owner"] or "",
                          guide=not (self if user == auth.ADMIN else self.members[user]).config["guided"],
                          targets=self.config["targets"])
            if admin and self._told_same_way():
                answer["samevpn"] = self._told_same_way()
            if admin and self.config["rescued"]:
                answer["rescued"] = self.config["rescued"]
            if admin and (await self._hash(self.certs.own_days) or 99) <= 14:
                answer["certificate"] = await self._hash(self.certs.own_info)
            if admin and self.system.requests:  # can be switched off from here
                answer["leave"] = self.config["leave"]
            own = answer["station"]["call"]
            answer["logs"] = [{"id": b, "call": own if b == "own" else self.config["club"]["call"]} for b in self._logs(user)]
            for b in self._others(user):  # for the pages with the logbook only, see logNow() in app.js
                whose = b[2:] if b.startswith("u:") else ""
                book = self._book_for(whose, "own") if whose else self._book_for(user, b)
                answer["logs"].append({"id": b, "other": True, "call": book.config["station"]["call"] or called(self.config, whose), "name": book.config["station"]["name"] if whose else ""})
            answer["mfa"] = {**mfa.info(self._login_of(user)), "must": self.config["mfa"]["on"], "ask": bool(self._second(user, self._where(request)))}
            answer.update(desk=desk, keeper=club.is_keeper(self.config, user))
        return web.json_response(answer)

    def _let_in(self, user, remember, proved=False):
        """Without "remember" the browser forgets the cookie when it is closed. With the second step it is asked again after a week."""
        response, seconds = web.json_response({"ok": True}), auth.PROVED_SECONDS if proved else auth.REMEMBER_SECONDS
        token = self.sessions.create(user, remember, proved, seconds)
        self._seat_of(user).take(token, user)
        response.set_cookie(auth.COOKIE, token, max_age=seconds if remember else None, path="/",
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
        if self.config["owner"] is None:
            call = str(data.get("call", "")).strip().upper()
            if not club.is_call(call):
                return problem("call")
            self.config["owner"] = call
            if not self.config["station"]["call"]:
                self.config["station"] = {**self.config["station"], "call": call}
        self.throttle.ok(who)
        self.config["auth"] = await self._hash(auth.hash_password, password)
        self.config["setup_code"] = ""
        self.config.save()
        return self._let_in(auth.ADMIN, data.get("remember") is True)

    async def busy(self, request):
        """For the login page: who is at the station, and how much longer? Names are not told to the open internet."""
        busy = None
        if self.config["club"]["on"]:
            if self.turns.holder:
                busy = {"seconds": self.turns.left()}
            elif any(club.is_admin(self.config, user) for _, user in self.people.values()):
                busy = {"admin": True}  # he has no limit
            there = {user for _, user in self.people.values() if not club.at_desk(self.config, user)} | ({self.turns.holder} if self.turns.holder else set())
            if not self.config["club"]["two"]:  # only one at a time: as long as his seat is kept, nobody else can log in
                kept = {seat.user for seat in self.seats.values() if not seat.free() and not club.at_desk(self.config, seat.user)}
                if busy or kept:
                    busy, there = {**(busy or {}), "one": True}, there | kept
            there = sorted(there, key=str.casefold)
            if busy and self._where(request) != "net":
                busy["users"] = [self._sign(user) + (" (Admin)" if club.is_admin(self.config, user) else "") for user in there]
        return web.json_response({"busy": busy})

    async def get_xota(self, request):
        return web.json_response({**await self.xota.report(self.cluster.latest()), "cluster": bool(self.cluster.state["enabled"])})

    async def get_weather(self, request):
        report = await self.weather.report()
        return web.json_response(report) if report else problem("wx", 502)

    async def get_local(self, request):
        """The weather at the station."""
        return web.json_response(await self.local.report())

    async def get_rain(self, request):
        return web.json_response(await self.local.radar())

    async def get_rain_tile(self, request):
        raw = await self.local.tile(int(request.match_info["number"]))
        return web.Response(body=raw, content_type="image/png", headers={"Cache-Control": "private, max-age=300"}) if raw else problem("sun", 502)

    async def get_sun(self, request):
        wave, film = request.match_info["wave"], bool(request.match_info["film"])
        if wave not in WAVES or (film and not WAVES[wave][1]):
            raise web.HTTPNotFound()
        path = await self.sun.file(wave, film)
        if not path:
            return problem("sun", 502)
        return web.FileResponse(path, headers={"Content-Type": "video/mp4" if film else "image/jpeg", "Cache-Control": "private, max-age=300"})

    async def login(self, request):
        data, who = await request.json(), request.remote
        if self.throttle.wait(who):
            return web.json_response({"error": "wait", "seconds": self.throttle.wait(who)}, status=429)
        known = []
        if not self.config["club"]["on"] or str(data.get("user", "")).strip().casefold() == club.owner(self.config).casefold():
            known.append((auth.ADMIN, self.config["auth"]))
        if self.config["club"]["on"]:  # restored settings can bring a user with the callsign of the owner, then the password decides
            found = club.find_user(self.config, data.get("user", ""))
            known += [(found["name"], found)] if found else []
        # An unknown name takes as long as a wrong password, so names cannot be tried out.
        for name, stored in known or [(None, self.config["auth"])]:
            right = await self._hash(auth.check_password, str(data.get("password", "")), stored)
            if right:
                break
        if not right or not name:
            self.throttle.failed(who)
            self.logins.failed(called(self.config, known[0][0]) if known else "", self._where(request), who)
            return problem("password", 403)
        if name != auth.ADMIN and name not in self.members:
            return problem("password", 403)  # removed in the meantime
        barred = self._barred(name, self._where(request))
        if barred:
            return problem(barred, 403)
        step = self._second(name, self._where(request))
        if step:
            refused = self._second_step(name, step, data.get("second"), request)
            if refused:
                return refused
        self.throttle.ok(who)
        occupied = self._occupied(request.cookies.get(auth.COOKIE), name)
        if occupied:
            if not club.is_admin(self.config, name) or data.get("take") is not True:
                return web.json_response(occupied, status=409)
            await self._put_out(self.seats[False].token)
            self.turns.leave()
            await self._tell()
        if not club.is_admin(self.config, name) and not club.at_desk(self.config, name):
            refused = self.turns.take(name, self._where(request) == "local")
            if refused:
                return web.json_response(refused, status=409)
        seat, mine = self._seat_of(name), request.cookies.get(auth.COOKIE)
        # Another administrator is only put out after a second question. The same person on another device needs none, nor does this browser itself.
        if not seat.free() and seat.user != name and seat.token != mine and club.is_admin(self.config, name) and data.get("take") is not True:
            return web.json_response({"error": "admin_here", "user": called(self.config, seat.user)}, status=409)
        await self._put_out(seat.token)
        if mine:
            await self._put_out(mine)  # the same browser may have been here under another name
        if step:
            if not mfa.right(self._login_of(name) or {}, data.get("second")):
                return problem("mfa_code", 403)  # the same code twice at the same moment
            self.config.save()
        return self._let_in(name, data.get("remember") is True, bool(step))

    def _second_step(self, name, step, code, request):
        """The password was right. None if the code is, too; otherwise the answer."""
        who = request.remote
        if self.guesses.wait(name):  # also for guesses from many addresses
            return web.json_response({"error": "wait", "seconds": self.guesses.wait(name)}, status=429)
        if not mfa.clean(code):
            return problem("mfa" if step == "code" else "mfa_setup", 403)
        stored = self._login_of(name)
        if mfa.right(copy.deepcopy(stored), code):  # used up only when he really gets in: before that he may be asked whether to log somebody out
            self.guesses.ok(name)
            return None
        self.throttle.failed(who)
        self.guesses.failed(name)
        self.logins.failed(called(self.config, name), self._where(request), who, "code")
        return problem("mfa_code", 403)

    # -- the second step ----------------------------------------------------

    async def _confirmed(self, request, data, code=False):
        """Changing it needs the password once more, and a code if somebody comes from outside. Returns the answer if something is wrong."""
        user, stored = request["user"], self._login_of(request["user"])
        if self.guesses.wait(user):
            return web.json_response({"error": "wait", "seconds": self.guesses.wait(user)}, status=429)
        if not stored or not await self._hash(auth.check_password, str(data.get("password") or ""), stored):
            self.guesses.failed(user)
            return problem("password", 403)
        if code and stored.get("mfa") and self._where(request) != "local":
            right = mfa.right(stored, data.get("code"))
            self.config.save()
            if not right:
                self.guesses.failed(user)
                return problem("mfa_code", 403)
        self.guesses.ok(user)
        return None

    async def mfa_begin(self, request):
        data, user = await request.json(), request["user"]
        wrong = await self._confirmed(request, data, True)
        if wrong:
            return wrong
        return web.json_response(self._fresh_key(user))

    def _key_text(self, user, key):
        """What the QR code says."""
        return mfa.address(key, called(self.config, user)[:20], self._station_name())

    def _station_name(self):
        """What tells this EasyRIG from another one in the app: somebody may have several. Most have a computer name of their own, and an administrator can choose another one."""
        return self.config["mfa"]["name"] or " ".join(filter(None, (mfa.plain(self.config["club"]["call"] or self.config["station"]["call"])[:12], host_label()[:14])))

    def _fresh_key(self, user):
        """For the app. It counts when the first code was right. Who has got one by mail sees the same again."""
        key = mfa.offered(self._login_of(user)) or mfa.secret()
        self.fresh_keys[user] = (key, time.monotonic() + 900)
        return {"secret": key, "qr": qr.encode(self._key_text(user, key)), "name": "EasyRIG %s (%s)" % (self._station_name(), called(self.config, user))}

    async def _mail_key(self, user, lang):
        address = user.get("email", "")
        if not address or not self.config["mail"]["host"]:
            return problem("mfa_mail")
        key = mfa.offer(user)
        self.config.save()
        self.fresh_keys.pop(user["name"], None)
        body = mail.text(lang, "mk_text").replace("{user}", user["name"]).replace("{key}", " ".join(re.findall(".{4}", key)))
        try:
            await self._hash(mail.send, dict(self.config["mail"]), address, mail.text(lang, "mk_subject"), body, False, [("EasyRIG-2FA.png", qr.png(qr.encode(self._key_text(user["name"], key))))])
        except mail.MailError as err:
            user.pop("offer", None)
            self.config.save()
            return web.json_response({"error": "lg_mail", "detail": err.detail or str(err)}, status=502)
        return web.json_response({"to": address})

    async def mfa_confirm(self, request):
        """The app has the key: its first code proves that. Nothing is switched on before."""
        return self._first_code(request["user"], await request.json(), request["token"])

    def _first_code(self, user, data, token=""):
        key, until = self.fresh_keys.get(user, ("", 0))
        if until < time.monotonic():
            return problem("mfa_late")
        if self.guesses.wait(user):
            return web.json_response({"error": "wait", "seconds": self.guesses.wait(user)}, status=429)
        step = mfa.match(key, mfa.clean(data.get("code")))
        if not step:
            self.guesses.failed(user)
            return problem("mfa_code", 403)
        self.guesses.ok(user)
        del self.fresh_keys[user]
        codes = mfa.begin(self._login_of(user), key, step)
        if token:
            self.sessions.prove(token)
        self.config.save()
        log.info("%s has set up the second step", called(self.config, user))
        return web.json_response({"codes": codes})

    async def mfa_off(self, request):
        data, user = await request.json(), request["user"]
        if self.config["mfa"]["on"] and self._second(user, self._where(request)):
            return problem("mfa_self")
        wrong = await self._confirmed(request, data, True)
        if wrong:
            return wrong
        self._login_of(user).pop("mfa", None)
        self.config.save()
        log.info("%s has switched off the second step", called(self.config, user))
        return web.json_response({"ok": True})

    async def mfa_spare(self, request):
        wrong = await self._confirmed(request, await request.json(), True)
        if wrong:
            return wrong
        stored = self._login_of(request["user"])
        if not stored.get("mfa"):
            return problem("invalid")
        codes = mfa.spares(stored)
        self.config.save()
        return web.json_response({"codes": codes})

    async def put_mfa(self, request):
        """The rule for everybody. Nobody can shut himself out with it."""
        data = await request.json()
        before, self.config["mfa"] = self.config["mfa"], {"on": data.get("on") is True, "vpn": data.get("vpn") is True, "name": mfa.plain(str(data.get("name", self.config["mfa"]["name"]) or ""))}
        if self._unproved(request["token"], request["user"], self._where(request)):
            self.config["mfa"] = before
            return problem("mfa_self")
        self.config.save()
        await self._only_proved()
        return web.json_response(self._rule())

    def _rule(self):
        names = [(club.owner(self.config), self.config["auth"]), *((u["name"], u) for u in self.config["club"]["users"] if self.config["club"]["on"] and u.get("hash") and u.get("access", "both") != "local")]
        return {**self.config["mfa"], "usual": self._station_name(), "without": [name for name, stored in names if not stored.get("mfa")]}

    async def mfa_user(self, request):
        """The administrator helps: sets it up together with the user, gives him a code for the first time, or the phone is lost."""
        data = await request.json()
        user = club.find_user(self.config, data.get("name") or "")
        if not user:
            return problem("invalid")
        if data.get("what") in ("begin", "confirm", "mail"):
            if user.get("mfa") or not user.get("hash"):
                return problem("invalid")  # has to be reset first; without a password nobody can log in
            if data["what"] == "mail":
                return await self._mail_key(user, str(data.get("lang") or "en"))
            return web.json_response(self._fresh_key(user["name"])) if data["what"] == "begin" else self._first_code(user["name"], data)
        if data.get("what") == "ticket":
            code = mfa.ticket(user)
            self.config.save()
            return web.json_response({"code": code})
        if data.get("what") != "reset":
            return problem("invalid")
        user.pop("mfa", None)
        user.pop("ticket", None)
        user.pop("offer", None)
        self.config.save()
        log.info("%s has reset the second step of %s", called(self.config, request["user"]), user["name"])
        await self._send_away(user["name"])
        return web.json_response(self._club())

    async def logout(self, request):
        token = request.cookies.get(auth.COOKIE)
        user = self.sessions.user(token)
        if user:
            log.info("%s logs out", called(self.config, user))
        await self._leave(token, user)
        response = web.json_response({"ok": True})
        response.del_cookie(auth.COOKIE, path="/")
        return response

    async def _leave(self, token, user, why=False):
        """One browser is logged out, by himself or because nobody was there any more."""
        self.sessions.drop(token)
        if token:
            for seat in self.seats.values():
                seat.leave(token)
            self.logins.left(token)
            await self._hang_up(lambda other, who: other == token, why)
        if user not in {who for _, who in self.people.values()}:
            await self._end_test(user)
        if user and user == self.turns.holder and user not in {who for _, who in self.people.values()}:
            self.turns.leave()
            await self._tell()

    async def password(self, request):
        data, user = await request.json(), request["user"]
        stored = self.config["auth"] if user == auth.ADMIN else club.find_user(self.config, user)
        if not stored or not await self._hash(auth.check_password, str(data.get("old", "")), stored):
            await asyncio.sleep(1)
            return problem("password", 403)
        if len(str(data.get("new", ""))) < auth.MIN_LENGTH:
            return problem("short")
        stored.update(await self._hash(auth.hash_password, str(data["new"])))
        self.config.save()
        remember, proved = auth.Sessions._key(request["token"]) in self.config["remembered"], self.sessions.proved(request["token"])
        await self._send_away(user)
        return self._let_in(user, remember, proved)

    # -- settings ---------------------------------------------------------

    def _operator(self, mine, request):
        return {**mine.config["station"], "email": (club.find_user(self.config, request["user"]) or {}).get("email", "")}

    async def settings(self, request):
        mine = self._mine(request)
        services = {**mine.lookup.info(), **mine.uploader.info()}
        if not club.is_admin(self.config, request["user"]):
            return web.json_response({"operator": self._operator(mine, request), "services": services, "winlink": self._account(mine)})
        info = await self._tls_info()
        return web.json_response({
            "operator": None if mine is self else self._operator(mine, request), "station": self.config["station"], "rig": self.config["rig"], "rotor": self.config["rotor"], "antenna": self.config["antenna"], "rotors": self.rotors, "audio": self.config["audio"], "sdr": self.config["sdr"], "sculan": self._sculan_info(), "tx": self.config["tx"], "keyer": self.config["keyer"], "cluster": self._cluster_info(), "system": self.system.info(), "remote": self._remote(request), "services": services,
            "ports": serial_ports(self.sim), "sounds": await audio.list_devices(self.sim), "tls": info, "club": self._club(), "mail": self._mail(), "modems": self.config["modems"], "pactor_models": [{"id": k, "name": n, "level": l, "baud": b} for k, (n, l, b) in pactor.MODELS.items()], "winlink": self._account(mine), "direwolf": bool(packet.program()), "ardop": bool(ardop.find(Path(self.config.dir) / "ardop")),
            "club_services": {**self.club_book.lookup.info(), **self.club_book.uploader.info()} if self.club_book else None})

    async def put_operator(self, request):
        """Call, name and mail address of a user; the place of the station is up to the administrator."""
        data, mine = await request.json(), self._mine(request)
        email, entry = data.get("email"), club.find_user(self.config, request["user"])
        if email is not None:
            email = str(email).strip()
            if email and not mail.is_address(email):
                return problem("email")
        call = str(data.get("call", "")).strip().upper()
        if call and not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            return problem("call")
        if mine is self:
            return problem("invalid")
        mine.config["station"] = {**mine.config.data["station"], "call": call, "name": station_details(data)["name"],
                                  **({"own_units": data["units"]} if data.get("units") in ("km", "mi") else {})}
        mine.config.save()
        if email is not None and entry and entry.get("email", "") != email:
            entry["email"] = email
            self.config.save()
            self.codes.drop(entry["name"])
        return web.json_response({**mine.config["station"], "email": (entry or {}).get("email", "")})

    async def guided(self, request):
        """The assistant is finished, put off, or shall come again."""
        mine = self._mine(request)
        mine.config["guided"] = (await request.json()).get("done") is not False
        mine.config.save()
        return web.json_response({})

    async def _receive(self, page):
        """The pages for FT8, PSK and RTTY always receive. What belongs to no open page ends when the radio goes to another one."""
        async with self._receiving:
            decoders = {"ft": self.ft, "js8": self.js8, "wspr": self.wspr, "psk": self.psk, "rtty": self.rtty, "sstv": self.sstv, "freedv": self.freedv, "cw": self.cwread}
            shown = {ws.get("page") for ws in self.sockets}
            for name, decoder in decoders.items():
                on = decoder.state["on"]
                if on and name not in shown and decoder is self.sstv and self.sstv.waiting() and not shown & {"ft", "js8", "wspr", "psk", "rtty", "freedv"}:
                    continue
                if name == page and not on and decoder.state.get("possible", True):
                    await within(decoder.receive(True), 10, "starting to receive " + name)
                elif on and not decoder.state["sending"] and (not self.sockets or name not in shown and page in ("phone", *decoders)):
                    await within(decoder.receive(False), 25, "ending to receive " + name)
        return ""

    async def _night(self):
        """Pictures are also received while nobody looks, if somebody wants that and the radio is where they are sent."""
        while True:
            await asyncio.sleep(5)
            s, shown = self.sstv, {ws.get("page") for ws in self.sockets}
            if "sstv" in shown or self.tx.state["on"]:
                continue
            wanted = s.waiting() and not shown & {"ft", "js8", "wspr", "psk", "rtty", "freedv"}
            if wanted != s.state["on"] and (wanted or not self.sockets):
                async with self._receiving:
                    await within(s.receive(wanted), 25, "receiving pictures")

    async def _place(self, data):
        """Somebody opened a page or chose a band there: to the frequency and the mode that belong to it."""
        page, band = str(data.get("cmd")), str(data.get("band") or "")
        if page not in ("phone", "cw", "ft", "js8", "wspr", "psk", "rtty", "sstv", "freedv") or band and band not in (self.rig.caps or {}).get("bands", []):
            return "invalid"
        if self.rig.state["status"] != "online":
            return ""
        if self.tx.state["on"] or self.rig.state["ptt"]:
            return "transmitting"
        stay = data.get("stay") is True
        if self.ft.state["role"] != "normal" and not band:  # DXpeditions are not on the usual frequency
            there = self.rig.state["mode"].startswith("PKT")
            if page != "ft" and there:
                self._hunt = self.rig.state["freq"]
            elif page == "ft" and there:
                return ""
            elif page == "ft" and self._hunt:
                word = await self.rig.command({"cmd": "freq", "value": self._hunt}) or await self.rig.command({"cmd": "mode", "value": "PKTUSB", "stay": True})
                if not word:
                    await self.rig.wide()
                return word
        if page == "rtty" and stay and self.rig.state["mode"] in ("RTTY", "RTTYR"):
            return await self.rtty.command(None, "", {"cmd": "mode"})  # keeps the signal at its place
        mode = self.ft.state["mode"] if page == "ft" else self.wspr.state["mode"] if page == "wspr" else self.psk.state["mode"]
        word = await places.suit(self.rig, page, self.config["station"].get("iaru") or 1, mode, band, stay)
        if page in ("ft", "js8", "wspr", "psk", "rtty", "sstv", "freedv"):
            await self.rig.usb_sound()
        if not word and page in ("ft", "js8", "wspr", "psk", "sstv", "freedv") and self.rig.state["mode"] not in sstv.FM:
            await self.rig.wide()
        return word

    async def find_rig(self, request):
        """Look on which port the chosen radio answers. The connection to the present one rests meanwhile."""
        data = await request.json()
        try:
            conf = check_settings({**data, "port": "", "baud": 0}, self.models)
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err) in ("model", "civ") else "invalid")
        if self._finding:
            return problem("find_busy", 409)
        if self.tx.state["on"] or self.tx.lent() or self.rig.state["ptt"]:
            return problem("transmitting", 409)
        ports = serial_ports(self.sim)
        if self.sim:
            await asyncio.sleep(1.5)
            return web.json_response({"port": ports[0]["id"], "name": ports[0]["name"], "baud": 38400, "freq": self.rig.state["freq"]})
        others = [self.config[k]["port"] for k in ("rotor", "antenna") if self.config[k]["enabled"]] + [self.config["keyer"]["port"]]
        others += [self.config["modems"]["pactor"]["port"]] if self.config["modems"]["pactor"]["enabled"] else []
        if not finder.order(ports, conf["name"], others):
            return problem("find_ports", 404)
        self._finding = True
        try:
            caps = await hamlib.model_caps(conf["model"])
            await self.rig.stop()
            found = await finder.find(conf["model"], conf["name"], ports, others, conf["civ"], caps["slow"], caps["baud"])
        except NoDevice as err:
            return problem("find_" + str(err), 500)
        finally:
            self._finding = False
            await self.rig.restart()
        return web.json_response(found) if found else problem("find_none", 404)

    async def find_device(self, request):
        """The same for the rotator and the antenna. They are only asked where they are, nothing moves."""
        which, data = request.match_info["device"], await request.json()
        try:
            if which == "rotor":
                conf = next(r for r in self.rotors if r["id"] == int(data.get("model") or 0))
                if not conf["serial"]:
                    return problem("find_net")
            else:
                conf = {k: v for k, v in ultrabeam.check_settings({**data, "enabled": False, "port": ""}, self.sim).items() if k != "enabled"}
        except (StopIteration, ValueError, TypeError, KeyError):
            return problem("invalid")
        if self._finding:
            return problem("find_busy", 409)
        if self.tx.state["on"] or self.tx.lent() or self.rig.state["ptt"]:
            return problem("transmitting", 409)
        ports = serial_ports(self.sim)
        if self.sim:
            await asyncio.sleep(1.5)
            port = ports[min(len(ports) - 1, 2 if which == "rotor" else 3)]
            return web.json_response({"port": port["id"], "name": port["name"], **({"baud": conf["baud"], "az": 315} if which == "rotor" else {"model": "SteppIR" if conf["ctl"] == "sir" else "Ultrabeam", "khz": 14200})})
        others = [self.config[k]["port"] for k in ("rig", "rotor", "antenna", "keyer") if k != which and (k in ("rig", "keyer") or self.config[k]["enabled"])] + [self.config["modems"]["pactor"]["port"]]
        if not finder.order(ports, "", others):
            return problem("find_ports", 404)
        device, self._finding = getattr(self, which), True
        try:
            await device.stop()
            found = await (finder.find_rotor(conf["id"], conf["baud"], ports, others) if which == "rotor" else finder.find_antenna(conf, ports, others))
        except NoDevice as err:
            return problem("find_" + str(err), 500)
        finally:
            self._finding = False
            await device.restart()
        return web.json_response(found) if found else problem("find_none", 404)

    async def put_targets(self, request):
        """The buttons in the rotator panel. They belong to the station and are the same for everybody."""
        try:
            self.config["targets"] = rotor.check_targets((await request.json())["targets"])
        except (ValueError, TypeError, KeyError, AttributeError):
            return problem("target")
        self.config.save()
        return web.json_response(self.config["targets"])

    async def put_station(self, request):
        data = await request.json()
        call, locator = str(data.get("call", "")).strip().upper(), str(data.get("locator", "")).strip()
        if call and not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            return problem("call")
        if locator and not re.fullmatch(r"[A-Ra-r]{2}\d{2}([A-Xa-x]{2}(\d{2})?)?", locator):
            return problem("locator")
        locator, before = locator[:4].upper() + locator[4:].lower(), self.cluster.login()
        try:
            self.config["station"] = {"call": call, "locator": locator, **station_details(data)}
        except ValueError:
            return problem("invalid")
        self.config.save()
        if self.cluster.login() != before:
            await self.cluster.restart()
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

    async def put_connectors(self, request):
        """Names of the antenna connectors of the radio in use, and the bands on which each may transmit."""
        if self.rig.state["status"] != "online" or not self.rig.caps["ants"]:
            return problem("offline")
        try:
            conf = check_connectors(await request.json(), [n for n, _ in self.rig.caps["ants"]], self.rig.caps["bands"])
        except (ValueError, TypeError, AttributeError):
            return problem("invalid")
        await self.tx.release()
        self.config["connectors"][str(self.config["rig"]["model"] or FTDX10)] = conf
        self.config.save()
        self.rig.name_antennas()
        return web.json_response(conf)

    async def get_logins(self, request):
        return web.json_response(self.logins.list(str(request.query.get("user") or "")[:60], request.query.get("failed") == "1"))

    def _own_port(self, name, port):
        """Two devices on one serial port would disturb each other."""
        for other in ("rig", "rotor", "antenna", "keyer"):
            conf = self.config[other]
            if other != name and port.startswith("/dev/") and conf.get("enabled", True) and conf["port"] and os.path.realpath(conf["port"]) == os.path.realpath(port):
                raise ValueError("port_used")

    async def put_rotor(self, request):
        try:
            old = self.config["rotor"]
            conf = rotor.check_settings(await request.json(), self.rotors, self.sim)
            conf["speed"] = old.get("speed") if conf["model"] == old["model"] else None  # chosen in the panel of the rotator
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
        if device and device not in [d["id"] for d in await audio.list_devices(self.sim)]:
            return problem("device")
        self.config["audio"] = {"device": device}
        self.config.save()
        await self.audio.configure(device)
        return web.json_response(self.config["audio"])

    async def get_sdr(self, request):
        """The receivers that are plugged in; looking takes a few seconds."""
        return web.json_response(self.sdr.with_own(await sdr.list_devices(self.sim)))

    async def put_sdr(self, request):
        try:
            data = await request.json()
            unit = sculan.check_settings(data.get("lan") or {}, self.config["sculan"]) if "lan" in data else self.config["sculan"]
            conf = sdr.check_settings(data, self.config["sdr"])
            if conf["enabled"] and conf["source"] == "lan" and not unit["host"] and not self.sim:
                raise ValueError("sdr_choose")
        except (ValueError, TypeError, AttributeError) as err:
            return problem(str(err) if str(err) in ("sdr_choose", "sdr_address") else "invalid")
        self.config["sculan"] = unit
        before = self.rig.wants_scope()
        self.config["sdr"] = conf
        self.config.save()
        await self.sdr.stop()
        if self.rig.wants_scope() != before:  # another way to the radio
            await self.tx.release()
            await self.rig.restart()
        await self.sdr.restart()
        return web.json_response({**conf, "lan": self._sculan_info()})

    def _sculan_info(self):
        c = self.config["sculan"]
        return {**{k: v for k, v in c.items() if k != "password"}, "stored": bool(c["password"])}

    async def put_tx(self, request):
        try:
            conf = tx.check_settings(await request.json())
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err).startswith("tx_") else "invalid")
        await self.tx.release()
        self.config["tx"] = conf
        self.config.save()
        self.tx.reset()
        await self.tx.fit()
        return web.json_response(conf)

    async def put_keyer(self, request):
        """Where the key of the radio is. Kept apart from the texts, which everybody has for himself."""
        try:
            conf = cw.check_settings(await request.json())
            if conf["port"]:
                self._own_port("keyer", conf["port"])
                pact = self.config["modems"]["pactor"]
                if pact["enabled"] and pact["port"] and os.path.realpath(pact["port"]) == os.path.realpath(conf["port"]):
                    raise ValueError("port_used")
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err) in ("port", "port_used") else "invalid")
        await self.tx.release()
        self.config["keyer"] = conf
        self.config.save()
        await self.cw.restart()  # saved in any case; the page shows whether the key is connected
        return web.json_response(conf)

    async def get_cw(self, request):
        return web.json_response(self._mine(request).config["cw"])

    async def put_cw(self, request):
        mine = self._mine(request)
        try:
            mine.config["cw"] = cw.check_texts(await request.json())
        except (ValueError, TypeError, AttributeError) as err:
            return problem("cw_char" if str(err) == "cw_char" else "invalid")
        mine.config.save()
        return web.json_response(mine.config["cw"])

    async def get_eq(self, request):
        return web.json_response(self._mine(request).config["eq"])

    async def put_eq(self, request):
        mine = self._mine(request)
        try:
            mine.config["eq"] = eq.check(await request.json())
        except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
            return problem("invalid")
        mine.config.save()
        return web.json_response(mine.config["eq"])

    async def get_prefs(self, request):
        return web.json_response(prefs.show(self._mine(request).config["page"], request.query.get("device", "")))

    async def put_prefs(self, request):
        """Volume, microphone, colours, language and how the pages are arranged."""
        mine = self._mine(request)
        try:
            new = prefs.change(mine.config["page"], await request.json())
        except (ValueError, TypeError, AttributeError, KeyError):
            return problem("invalid")
        if new != mine.config["page"]:
            mine.config["page"] = new
            mine.config.save()
        return web.json_response({"ok": True})

    async def get_filters(self, request):
        return web.json_response(self._mine(request).config["filters"])

    async def put_filters(self, request):
        mine, kind = self._mine(request), request.match_info["kind"]
        if kind not in filters.LISTS:
            return problem("invalid")
        try:
            found = filters.check(kind, await request.json())
        except (ValueError, TypeError, AttributeError, KeyError):
            return problem("invalid")
        mine.config["filters"] = {**mine.config["filters"], kind: found}
        mine.config.save()
        return web.json_response(found)

    async def get_draft(self, request):
        return web.json_response(drafts.Drafts(self._mine(request).config.dir).load())

    async def put_draft(self, request):
        """Comes about once a second while somebody is writing."""
        kind = request.match_info["kind"]
        if kind not in ("qso", "mail"):
            return problem("invalid")
        try:
            entry = drafts.check(kind, await request.json())
        except (ValueError, TypeError, AttributeError):
            return problem("invalid")
        await self._hash(drafts.Drafts(self._mine(request).config.dir).save, kind, entry)
        return web.json_response({})

    # -- backups ----------------------------------------------------------

    def _rescued(self, name, config, log_):
        """Remember what was damaged until an administrator has read it."""
        found = [{"what": what, "name": name, "day": day} for what, day in (("settings", config.rescued), ("log", log_.rescued)) if day is not None]
        if found:
            self.config["rescued"] = [*self.config["rescued"], *found][-20:]
            self.config.save()

    def _quiet(self):
        return not self.rig.state["ptt"] and not any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())])

    async def _backups(self):
        """Every day once. Not right after the start: a Raspberry Pi does not know the time before it is in the network."""
        await asyncio.sleep(300)
        while True:
            pause = 60
            if self._quiet() and time.strftime("%Y-%m-%d") not in backup.days(self.config.dir):
                await self._backup()
                pause = 3600 if self._copy_error else 60
            await asyncio.sleep(pause)

    async def _backup(self):
        async with self._copying:
            root, self._copy_error = self.config.dir, ""
            try:
                await self._hash(backup.make, root)
                if self.config["backup"]["stick"] and self.system.requests:
                    logs = [("station", root / "logbook.sqlite3", self.config["station"]), *((c["station"]["call"] or name, c.dir / "logbook.sqlite3", c["station"]) for name, c in
                            [*((n, m.config) for n, m in self.members.items()), *([("club", self.club_book.config)] if self.club_book else [])])]
                    await self._hash(backup.prepare, root, export.collect(self.config), logs)
                    (self.system.requests / "stick").touch()
            except (backup.BackupError, OSError, ValueError) as err:
                self._copy_error = str(err) if isinstance(err, backup.BackupError) else "bk_failed"
                log.error("backup: %s", err)

    def _backup_info(self):
        days = backup.days(self.config.dir)
        try:
            when = int((self.config.dir / backup.FOLDER / days[0]).stat().st_ctime) if days else 0
        except OSError:
            when = 0
        return {"days": days, "when": when, "error": self._copy_error, "stick": self.config["backup"]["stick"] if self.system.requests else None,
                "last": backup.stick(), "busy": self._copying.locked() or bool(self.system.requests and (self.system.requests / "stick").exists())}

    async def get_backup(self, request):
        return web.json_response(self._backup_info())

    async def post_backup(self, request):
        if not self._quiet():
            return problem("transmitting" if self.rig.state["ptt"] else "wl_wait")
        if not self._copying.locked():
            await self._backup()
        return problem(self._copy_error) if self._copy_error else web.json_response(self._backup_info())

    async def put_backup(self, request):
        self.config["backup"] = {"stick": (await request.json()).get("stick") is True}
        self.config.save()
        return web.json_response(self._backup_info())

    async def read_rescued(self, request):
        self.config["rescued"] = []
        self.config.save()
        return web.json_response({})

    async def get_leave(self, request):
        """What somebody should know who wants to switch off the computer: who else is there, and does he sit beside it?"""
        others = sorted({user for token, user in self.people.values() if user != request["user"]}, key=str.casefold)
        return web.json_response({"others": others, "local": self._where(request) == "local", "before": self.closing.possible()})

    async def put_leave(self, request):
        self.config["leave"] = {"ask": (await request.json()).get("ask") is True}
        self.config.save()
        return web.json_response(self.config["leave"])

    async def get_rtty(self, request):
        """The texts of the user and what was received before the page was opened."""
        return web.json_response({**self._mine(request).config["rtty_texts"], "text": list(self.rtty.text)})

    async def put_rtty(self, request):
        mine = self._mine(request)
        try:
            mine.config["rtty_texts"] = rtty.check_texts(await request.json())
        except (ValueError, TypeError, AttributeError) as err:
            return problem("rtty_char" if str(err) == "rtty_char" else "invalid")
        mine.config.save()
        return web.json_response(mine.config["rtty_texts"])

    def _album(self, request):
        """The own pictures of a user, ready to be sent."""
        return sstv.Album(self._mine(request).config.dir / "album", OWN_PICTURES)

    async def get_album(self, request):
        return web.json_response({"pictures": self._album(request).list[::-1]})

    async def post_album(self, request):
        raw = await request.read()
        if not 100 < len(raw) < 4_000_000 or not raw.startswith(b"\xff\xd8\xff"):  # the page makes a JPEG of everything
            return problem("invalid")
        album = self._album(request)
        album.add(raw)
        return web.json_response({"pictures": album.list[::-1]})

    async def get_own_picture(self, request):
        path = self._album(request).path(request.match_info["id"])
        return web.FileResponse(path, headers={"Content-Type": "image/jpeg", "Cache-Control": "private, max-age=86400"}) if path else problem("gone", 404)

    async def delete_own_picture(self, request):
        album = self._album(request)
        if not album.path(request.match_info["id"]):
            return problem("gone", 404)
        album.remove(request.match_info["id"])
        return web.json_response({"pictures": album.list[::-1]})

    async def get_sstv(self, request):
        """The pictures, what has been received of the present one, and the modes."""
        s = self.sstv
        return web.json_response({"pictures": s.album.list[::-1], "rows": s.seen, "modes": sstv.names() if not s.state["error"] else [], "remove": club.is_admin(self.config, request["user"])})

    async def post_picture(self, request):
        """What a user wants to send, as raw rows of red, green and blue. Nothing is transmitted by this."""
        if self.sstv.state["error"]:
            return problem(self.sstv.state["error"])
        try:
            self.sstv.prepare(request["user"], request.query.get("mode", ""), await request.read())
        except ValueError:
            return problem("invalid")
        return web.json_response({})

    async def get_picture(self, request):
        path = self.sstv.album.path(request.match_info["id"])
        if not path:
            return problem("gone", 404)
        return web.FileResponse(path, headers={"Content-Type": "image/jpeg", "Cache-Control": "private, max-age=31536000, immutable"})

    async def put_picture(self, request):
        """The callsign that somebody has read in the picture."""
        call = str((await request.json()).get("call") or "").strip().upper()
        if not sstv.CALL.fullmatch(call):
            return problem("call")
        try:
            self.sstv.album.name(request.match_info["id"], call)
        except StopIteration:
            return problem("gone", 404)
        return web.json_response({})

    async def delete_picture(self, request):
        try:
            self.sstv.album.remove(request.match_info["id"])
        except StopIteration:
            return problem("gone", 404)
        return web.json_response({})

    async def get_js8(self, request):
        """The messages of the last while."""
        return web.json_response(self.js8.reader.messages)

    async def get_js8_box(self, request):
        """The mailbox: what is for this user, and what is kept for others."""
        call, admin = self._on_air(request["user"], request.query.get("log"))[0], club.is_admin(self.config, request["user"])
        return web.json_response([{**r, "own": self.js8.owns(r, call, False)} for r in reversed(self.js8.box.rows) if self.js8.owns(r, call, admin)])

    async def js8_length(self, request):
        """How long it takes to send this text, before anybody sends it."""
        data, s = await request.json(), self.js8.state
        text, to = js8text.clean(str(data.get("text") or "")[:1000]), str(data.get("to") or "").upper()
        if text is None:
            return problem("js8_char")
        via = str(data.get("via") or "").upper()
        if via and js8.is_station(via) and js8.is_station(to):
            text, to = "%s>%s %s" % (via, to, text), via
        call, grid = self._on_air(request["user"], data.get("log"))
        parts = len(await self._hash(js8text.frames, text, call or "OE1AAA", grid, to if js8text.is_call(to) else "", s["speed"])) if text else 0
        return web.json_response({"parts": parts, "seconds": parts * js8.SPEEDS[s["speed"]].period, "text": text, "long": parts > js8.LONGEST})

    async def get_psk(self, request):
        return web.json_response({**self._mine(request).config["psk_texts"], "text": list(self.psk.text), "signals": self.psk.signals})

    async def put_psk(self, request):
        mine = self._mine(request)
        try:
            mine.config["psk_texts"] = psk.check_texts(await request.json())
        except (ValueError, TypeError, AttributeError) as err:
            return problem("psk_char" if str(err) == "psk_char" else "invalid")
        mine.config.save()
        return web.json_response(mine.config["psk_texts"])

    async def psk_sound(self, request):
        """To practise: how a text sounds. Nothing is transmitted."""
        text = psk.clean((await request.json()).get("text") or "")
        if text is None:
            return problem("psk_char")
        if not text.strip() or len(text) > psk.SOUND:
            return problem("rtty_long" if text.strip() else "invalid")
        return web.json_response(await self._hash(psk.practice, text, self.psk.state["hz"], self.psk.state["mode"]))

    def _cluster_info(self):
        c = self.config["cluster"]
        return {**{k: v for k, v in c.items() if k != "password"}, "stored": bool(c["password"])}

    async def put_cluster(self, request):
        try:
            conf = cluster.check_settings(await request.json(), self.config["cluster"])
        except (ValueError, TypeError) as err:
            return problem(str(err) if str(err) in ("dx_host", "call") else "invalid")
        old, self.config["cluster"] = self.config["cluster"], conf
        self.config.save()
        if {**old, "age": 0} == {**conf, "age": 0}:  # no reason to log in again
            self.cluster.state["age"] = conf["age"]
            self.rig.changed.set()
        else:
            await self.cluster.restart()
        return web.json_response(self._cluster_info())

    async def post_spot(self, request):
        """Somebody announces a station himself, with the callsign of the club or the station."""
        data = await request.json()
        try:
            result = await self.cluster.spot(data.get("khz"), data.get("call"), data.get("text"))
        except cluster.SpotError as err:
            return problem(str(err))
        log.info("spot of %s by %s: %s", data.get("call"), request["user"], result)
        return web.json_response({"result": result, "as": self.cluster.expected()})

    async def get_spots(self, request):
        return web.json_response(self.cluster.latest())

    async def get_models(self, request):
        return web.json_response(self.models)

    async def get_model(self, request):
        if self.sim:
            return web.json_response({"baud": 0})
        caps = await hamlib.model_caps(request.match_info["id"])
        return web.json_response({"baud": caps["baud"]})

    async def _tls_info(self):
        return {**await self._hash(self.certs.info), "own": await self._hash(self.certs.own_info), "ip": await self._hash(self.certs.own_info, "ip"), "acme": {**self.acme.info(), "ports": [self.https_port, self.http_port]}}

    async def get_certificate(self, request):
        return web.json_response(await self._tls_info())

    async def put_acme(self, request):
        """Certificates from Let's Encrypt, from now on by themselves. The first one is fetched at once, the page asks how it goes."""
        try:
            conf = acme.check_settings(await request.json())
        except ValueError as err:
            return problem(str(err) if str(err).startswith("acme_") else "invalid")
        was, self.config["acme"] = self.config["acme"], conf
        self.config.save()
        self.acme.state.clear()
        if was["on"] and not conf["on"]:
            await self._hash(self.certs.drop)
        if not (conf["on"] and conf["ip"]):
            await self._hash(self.certs.drop, "ip")
        if conf["on"]:
            log.info("%s wants certificates of Let\'s Encrypt for %s", called(self.config, request["user"]), ", ".join([*conf["names"], *(["the public address"] if conf["ip"] else [])]))
            self._fetching = asyncio.ensure_future(self.acme.look(True))
            await asyncio.sleep(0)
        return web.json_response(await self._tls_info())

    async def answer_acme(self, request):
        """Let's Encrypt asks at port 80 whether this name really leads to here."""
        answer = self.acme.tokens.get(request.match_info["token"])
        return web.Response(text=answer) if answer else web.Response(status=404)

    async def _by_hand(self):
        """An uploaded certificate, or none: then nothing is fetched any more."""
        if self.config["acme"]["on"]:
            self.config["acme"] = {**self.config["acme"], "on": False}
            self.config.save()
            self.acme.state.clear()
            await self._hash(self.certs.drop, "ip")

    async def post_certificate(self, request):
        """A certificate of the administrator, for the names in it. It counts at once, for every new connection."""
        data = await request.json()
        try:
            files = [base64.b64decode(str(f), validate=True) for f in data.get("files") or []]
            if not 0 < len(files) <= 10 or sum(map(len, files)) > 500_000:
                raise CertError("tls_cert")
            await self._hash(self.certs.upload, files, str(data.get("password") or "")[:200])
        except (ValueError, TypeError):
            return problem("tls_cert")
        except CertError as err:
            return problem(str(err))
        except RuntimeError as err:
            log.warning("certificate: %s", err)
            return problem("tls_bad")
        log.info("%s has uploaded a certificate for %s", called(self.config, request["user"]), ", ".join(self.certs.own_info()["names"]))
        await self._by_hand()
        return web.json_response(await self._tls_info())

    async def delete_certificate(self, request):
        await self._by_hand()
        await self._hash(self.certs.drop)
        log.info("%s has removed the uploaded certificate", called(self.config, request["user"]))
        return web.json_response(await self._tls_info())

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

    async def choose_updates(self, request):
        try:
            self.updater.choose((await request.json()).get("testing") is True)
        except UpdateError as err:
            return problem(str(err))
        return web.json_response(self.updater.info())

    async def install_update(self, request):
        if self.rig.state["ptt"]:
            return problem("transmitting")
        if self.system.busy():
            return problem("sys_update")
        try:
            self.updater.install()
        except UpdateError as err:
            return problem(str(err))
        return web.json_response(self.updater.info())

    # -- the computer: only administrators get here, see guard() ------------

    async def export_settings(self, request):
        """With the passwords of all accounts only for somebody who knows his own, not just finds an open page."""
        data, user = await request.json(), request["user"]
        secrets = data.get("passwords") is True
        if secrets:
            stored = self.config["auth"] if user == auth.ADMIN else club.find_user(self.config, user)
            if not stored or not await self._hash(auth.check_password, str(data.get("password", "")), stored):
                await asyncio.sleep(1)
                return problem("password", 403)
        text = json.dumps(export.collect(self.config, secrets), ensure_ascii=False, indent=2) + "\n"
        return web.Response(text=text, content_type="application/json", headers={"Content-Disposition": 'attachment; filename="easyrig-settings.json"', "Cache-Control": "no-store"})

    def _stored(self, name, look=False):
        """The settings of a user, or of the club (None), whether he is there at the moment or not."""
        member = self.members.get(name) if name else self.club_book
        if member:
            return member.config
        if look and not (club.folder(self.config, name) / "config.json").exists():
            return copy.deepcopy(DEFAULTS)  # only looking must not create anything
        return club.UserConfig(self.config, name)

    async def import_settings(self, request):
        """First only tell what is in the file; with "apply" and the own password take it over and start again."""
        data, user = await request.json(), request["user"]
        if not isinstance(data, dict):
            return problem("imp_file")
        sounds = [d["id"] for d in await audio.list_devices(self.sim)]
        try:
            found, report = restore.plan(data.get("file"), self.config, user, sim=self.sim, models=self.models, rotors=self.rotors, sounds=sounds, details=station_details, stored=lambda name: self._stored(name, True))
        except ValueError as err:
            return problem(str(err) if str(err).startswith("imp_") else "imp_file")
        if data.get("apply") is not True:
            return web.json_response(report)
        stored = self.config["auth"] if user == auth.ADMIN else club.find_user(self.config, user)
        if not stored or not await self._hash(auth.check_password, str(data.get("password", "")), stored):
            await asyncio.sleep(1)
            return problem("password", 403)
        if any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())]):
            return problem("wl_wait")
        await self.tx.release()
        before = self.config.dir / "before-import.json"  # the way back, only readable for EasyRIG
        with open(os.open(before, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(export.collect(self.config, True), f, ensure_ascii=False, indent=2)
        restore.apply(found, self.config, self._stored)
        asyncio.get_running_loop().call_later(1, self._restart)
        return web.json_response(report)

    async def get_sets(self, request):
        return web.json_response(self.sets.list())

    async def save_set(self, request):
        data = await request.json()
        try:
            self.sets.save(data.get("name"), str(data.get("id") or ""))
        except ValueError as err:
            return problem(str(err))
        except (StopIteration, KeyError):
            raise web.HTTPNotFound()
        return web.json_response(self.sets.list())

    async def delete_set(self, request):
        try:
            self.sets.delete(request.match_info["id"])
        except (KeyError, FileNotFoundError):
            raise web.HTTPNotFound()
        return web.json_response(self.sets.list())

    async def load_set(self, request):
        """Like an import, but from this computer: devices that are not plugged in yet are taken over, and transmitting is allowed or not as it was saved."""
        which = request.match_info["id"]
        try:
            raw = self.sets.open(which)
        except KeyError:
            raise web.HTTPNotFound()
        saved = raw.get("station") or {}
        sounds = [d["id"] for d in await audio.list_devices(self.sim)] + [str((saved.get("audio") or {}).get("device") or "")]
        try:
            found, report = restore.plan(raw, self.config, request["user"], sim=self.sim, models=self.models, rotors=self.rotors, sounds=sounds, details=station_details, stored=lambda name: self._stored(name, True))
        except ValueError as err:
            return problem(str(err) if str(err).startswith("imp_") else "imp_file")
        if any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())]):
            return problem("wl_wait")
        await self.tx.release()
        station = found["station"]
        if "tx" in station:
            station["tx"]["enabled"] = (saved.get("tx") or {}).get("enabled") is True
        if "winlink" in station:  # the numbers of messages must never be used twice
            now = self.config["winlink"]
            numbers = {p["id"]: p["number"] for p in (now, *now["others"])}
            for p in (station["winlink"], *station["winlink"]["others"]):
                p["number"] = max(p["number"], numbers.get(p["id"], 1))
        self.sets.keep_last()
        restore.apply(found, self.config, self._stored)
        self.config["set"] = which if which != sets.LAST else ""
        self.config.save()
        log.warning("set %s loaded by %s", which, request["user"])
        asyncio.get_running_loop().call_later(1, self._restart)
        return web.json_response(report)

    async def get_diary(self, request):
        """The log file, for looking into a fault. Only for administrators: there are names and addresses in it."""
        text = await asyncio.get_running_loop().run_in_executor(None, diary.read, self.config.dir)
        return web.Response(body=text, content_type="text/plain", charset="utf-8", headers={"Content-Disposition": 'attachment; filename="easyrig-log.txt"'})

    async def post_diary_mail(self, request):
        """The same by mail, to whoever shall look at it."""
        data = await request.json()
        to, lang, who = str(data.get("to") or "").strip(), str(data.get("lang") or "en"), request["user"]
        word = self._may_mail(who, to)
        if word:
            return problem(word, 429 if word == "lg_often" else 400)

        def work():
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as box:
                box.writestr("easyrig-log.txt", diary.read(self.config.dir))
            mail.send(dict(self.config["mail"]), to, "EasyRIG %s: %s %s" % (__version__, mail.text(lang, "diary"), self.config["station"]["call"]), mail.text(lang, "m_diaryT"), files=[("easyrig-log.zip", packed.getvalue())])
        self._posted[who].append(time.monotonic())
        try:
            await self._hash(work)
        except mail.MailError as err:
            return web.json_response({"error": "lg_mail", "detail": err.detail or str(err)}, status=502)
        return web.json_response({"to": to})

    async def get_system(self, request):
        if not self.system.requests:
            return problem("sys_no")
        load = await asyncio.get_running_loop().run_in_executor(None, self.system.load)
        return web.json_response({"load": load, "packages": self.system.packages()})

    # -- address and name of this computer ------------------------------------

    async def _network(self, request):
        """For the page. An administrator who comes back over the changed connection thereby confirms it."""
        found = {"can": self.sim or self.system.requests is not None, "host": host_label(), "port": self.https_port}
        if self.sim:
            return {**found, **self.pretend}
        run = asyncio.get_running_loop().run_in_executor
        rows, state = await run(None, network.connections), network.state(self.system.network_dir)
        if state.get("word") == "trying" and time.time() - state["time"] > 6 and self.system.requests:
            here = (request.transport and request.transport.get_extra_info("sockname") or [""])[0].replace("::ffff:", "")
            row = next((c for c in rows or [] if c["device"] == state.get("device")), None)
            if row and here and row["now"] == here and row["address"] == state.get("address"):
                (self.system.requests / "network-keep").touch()
        return {**found, "rows": rows, "state": state, "outside": network.container(), "addresses": await run(None, local_addresses)}

    async def get_network(self, request):
        return web.json_response(await self._network(request))

    async def put_network(self, request):
        """Asks for another address or name. The rest is done by network.py as root, this program could not."""
        try:
            want = network.check(await request.json())
        except (ValueError, TypeError, AttributeError) as err:
            word = str(err)
            return problem(word if word.startswith("nw_") else "invalid")
        if self.tx.state["on"] or self.rig.state["ptt"]:
            return problem("transmitting")
        if self.sim:
            self._pretend(want)
            return web.json_response(await self._network(request))
        if not self.system.requests:
            return problem("sys_no")
        if self.updater.state() in RUNNING or self.system.busy():
            return problem("sys_update")
        if network.state(self.system.network_dir).get("word") == "trying":
            return problem("wait")
        log.warning("network: %s, asked for by %s from %s", want, request["user"], request.remote)
        files.write(self.system.requests / "network", json.dumps(want))
        return web.json_response(await self._network(request))

    async def settle_network(self, request):
        if not self.system.requests:
            return problem("sys_no")
        (self.system.requests / ("network-" + request.match_info["action"])).touch()
        return web.json_response({"ok": True})

    def _pretend(self, want):
        """The simulation has a connection that does not exist."""
        row = self.pretend["rows"][0]
        if "name" in want:
            self.pretend["state"] = {"word": "named", "name": want["name"]}
            return
        row.update(auto=want["auto"], address=want["address"], fixed=want["prefix"], dns=want["dns"], now=want["address"] or "192.168.1.50", gateway=want["gateway"] or "192.168.1.1", servers=want["dns"] or ["192.168.1.1"])
        self.pretend["state"] = {"word": "kept", "address": want["address"], "device": row["device"]}

    async def power(self, request):
        """poweroff: with "before" the antenna, the rotator or the radio first, see closing.py. stay: no, the computer stays on."""
        action, before = request.match_info["action"], []
        if action == "stay":
            await self.closing.stop()
            return web.json_response({"ok": True})
        if action in ("poweroff", "reboot") and self.closing.busy():
            return problem("wait")
        if action == "poweroff" and request.can_read_body:
            try:
                before = [s for s in (await request.json()).get("before") or [] if s in closing.STEPS]
            except (ValueError, TypeError, AttributeError):
                return problem("invalid")
        if action in ("poweroff", "reboot") and self.system.requests and self.tx.state["on"]:
            await self.tx.release()
            for _ in range(20):  # the radio tells a moment later that it receives
                if not self.rig.state["ptt"]:
                    break
                await asyncio.sleep(0.1)
        if self.rig.state["ptt"]:
            return problem("transmitting")
        if self.updater.state() in RUNNING or self.system.busy():
            return problem("sys_update")
        if before and self.tx.lent():
            return problem("tx_lent")
        try:
            if before and self.system.requests:
                self.closing.begin(before)
            else:
                self.system.ask(action)
        except (ValueError, OSError):
            return problem("sys_no")
        log.warning("%s requested by %s from %s", action, request["user"], request.remote)
        return web.json_response({"ok": True})

    async def terminal_page(self, request):
        # The terminal emulator sets its colours with a style element of its own.
        return web.FileResponse(STATIC / "terminal.html", headers={
            "Content-Security-Policy": HEADERS["Content-Security-Policy"] + "; style-src 'self' 'unsafe-inline'"})

    async def ws_modem(self, request):
        """A terminal to the PACTOR modem, not to the computer. Only for administrators and only for trying:
        as soon as the modem keys the radio it is stopped, because here none of the protections apply."""
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=65536, compress=False)
        await ws.prepare(request)
        user, token, modem = request["user"], request["token"], None
        try:
            conf = winlink.check_modems({"pactor": {"port": request.query.get("port"), "baud": request.query.get("baud")}})["pactor"]
            if not conf["port"]:
                raise NoDevice("cable")
            if self.tx.lent() or self.tx.state["on"] or any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())]):
                raise NoDevice("wait")
            modem = await pactor.terminal(conf["port"], conf["baud"])
        except (NoDevice, ValueError, TypeError) as err:
            await ws.send_json({"error": {"wait": "wl_wait"}.get(str(err), "md_" + str(err)) if isinstance(err, NoDevice) else "invalid"})
            await ws.close()
            return ws
        self._arrive(ws, request)
        log.warning("terminal to the modem opened by %s from %s", user, request.remote)
        await ws.send_json({"port": conf["port"].rsplit("/", 1)[-1], "baud": 0 if pactor.remote(conf["port"]) else conf["baud"], "signals": modem.signals()})

        async def show():
            while True:
                data = await modem.read()
                if not data:
                    await ws.send_json({"error": "r_cable"})
                    break
                await ws.send_bytes(data)
            await ws.close()

        async def guard():
            while self.sessions.user(token) == user and club.is_admin(self.config, user):
                if self.rig.state["ptt"] and not self.tx.state["on"]:
                    await modem.write(b"\r\x1bDD\r")
                    log.warning("the modem was transmitting, terminal closed")
                    await ws.send_json({"error": "md_sent"})
                    break
                await asyncio.sleep(0.1)
            await ws.close()

        tasks = [asyncio.ensure_future(show()), asyncio.ensure_future(guard())]
        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    self._touch(token)
                    await modem.write(msg.data)
        except (ConnectionError, OSError, NoDevice):
            pass
        finally:
            self.people.pop(ws, None)
            await end(*tasks)
            await modem.close()
            log.warning("terminal to the modem closed (%s)", user)
        return ws

    async def ws_level(self, request):
        """The levels of the PACTOR modem, with a test signal. Only for administrators. Whoever leaves ends the signal."""
        ws = web.WebSocketResponse(heartbeat=4, max_msg_size=4096, compress=False)
        await ws.prepare(request)
        user, token, conf = request["user"], request["token"], self.config["modems"]["pactor"]
        news = asyncio.Event()
        levels = ptlevel.Levels(conf, Path(self.config.dir), self.config["station"]["call"], self.rig, self.tx, lambda state: news.set(),
                                ptlevel.Invented(self.rig, conf) if self.sim and not Path(conf["port"] or "/nowhere").exists() else None)
        try:
            if not conf["port"] and not self.sim:
                raise NoDevice("cable")
            if self._leveling or self.tx.lent() or self.tx.state["on"] or any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())]):
                raise NoDevice("wait")
            self._leveling = levels
            await levels.open()
        except NoDevice as err:
            await levels.close()
            self._leveling = None if self._leveling is levels else self._leveling
            await ws.send_json({"closed": {"wait": "wl_wait"}.get(str(err), "md_" + str(err))})
            await ws.close()
            return ws
        self._arrive(ws, request)

        async def show():
            while self.sessions.user(token) == user and club.is_admin(self.config, user):
                try:
                    await asyncio.wait_for(news.wait(), 2)
                    news.clear()
                    await ws.send_json(levels.state)
                except asyncio.TimeoutError:
                    pass
            await ws.close()

        task = asyncio.ensure_future(show())
        try:
            async for msg in ws:
                try:
                    data = json.loads(msg.data)
                    if "tune" in data:
                        await (levels.tune(data["tune"]) if data["tune"] else levels.stop())
                    elif data.get("save"):
                        self.config["modems"] = {**self.config["modems"], "pactor": {**self.config["modems"]["pactor"], **{k: levels.state[k] for k in ("fsk", "psk")}}}
                        self.config.save()
                        await ws.send_json({"saved": True})
                    else:
                        await levels.set(data["kind"], data["value"])
                except (ValueError, TypeError, KeyError):
                    continue
        except NoDevice as err:
            with contextlib.suppress(ConnectionError, RuntimeError):
                await ws.send_json({"closed": "md_" + str(err)})
        except (ConnectionError, OSError):
            pass
        finally:
            self.people.pop(ws, None)
            await end(task)
            await asyncio.shield(asyncio.ensure_future(levels.close()))
            self._leveling = None
            await ws.close()
        return ws

    async def ws_terminal(self, request):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=1024 * 1024, compress=False)
        await ws.prepare(request)
        user, token = request["user"], request["token"]
        try:
            if not self.system.requests:
                raise OSError("not installed")
            reader, writer = await self.system.terminal()
        except (OSError, asyncio.TimeoutError) as err:
            log.warning("terminal: %s", err)
            await ws.send_json({"error": "sys_no"})
            await ws.close()
            return ws
        self._arrive(ws, request)
        log.warning("terminal opened by %s from %s", user, request.remote)

        async def show():
            while True:
                data = await reader.read(16384)
                if not data:
                    break
                await ws.send_bytes(data)
            await ws.close()

        async def allowed():
            """Who loses the rights loses the terminal, too."""
            while self.sessions.user(token) == user and club.is_admin(self.config, user):
                await asyncio.sleep(2)
            await ws.close()

        tasks = [asyncio.ensure_future(show()), asyncio.ensure_future(allowed())]
        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    self._touch(token)
                    writer.write(characters(msg.data))
                elif msg.type == WSMsgType.TEXT:
                    try:
                        writer.write(size(*json.loads(msg.data)["size"]))
                    except (ValueError, TypeError, KeyError):
                        continue
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            self.people.pop(ws, None)
            writer.close()
            await end(*tasks)
            log.warning("terminal closed (%s)", user)
        return ws

    # -- Winlink ------------------------------------------------------------

    @staticmethod
    def _account(mine):
        own = mine.config["winlink"]
        return {"call": mine.winlink.call, "own": own["call"], "password": bool(own["password"]), "modems": mine.winlink.modems(), "profile": own["id"], "profiles": mine.winlink.list_profiles()}

    async def put_modems(self, request):
        try:
            new = winlink.check_modems(await request.json())
        except (ValueError, TypeError, AttributeError) as err:
            return problem("port" if str(err) == "port" else "invalid")
        port = new["pactor"]["port"]
        if port and port in {self.config[name]["port"] for name in ("rig", "rotor", "antenna", "keyer")}:
            return problem("port_used")
        if new["pactor"]["enabled"] and not (port and new["pactor"]["model"]):
            return problem("port" if not port else "model")
        if any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())]):
            return problem("wl_wait")
        self.config["modems"] = new
        self.config.save()
        return web.json_response(self.config["modems"])

    async def get_bluetooth(self, request):
        """What the search shows; a page asks every second, nothing happens by it."""
        return web.json_response(self.bluetooth.info())

    async def post_bluetooth(self, request):
        """Look for devices, pair one or forget it. Only for administrators, like all settings."""
        data = await request.json()
        what, which, air = data.get("do"), str(data.get("id") or ""), self.bluetooth
        if what in ("open", "seek"):
            await (air.open() if what == "open" else air.seek())
        elif what == "pair":
            await air.pair(which)
        elif what == "forget":
            if self.tx.lent():
                return problem("wl_wait")
            await air.forget(which)
        elif what == "answer":
            air.reply(data.get("value"))
        else:
            return problem("invalid")
        return web.json_response(air.info())

    async def probe_modem(self, request):
        """Ask the modem who it is; nothing is transmitted. Works in the simulation, too."""
        data = await request.json()
        try:
            conf = winlink.check_modems({"pactor": data})["pactor"]
            if not conf["port"]:
                return problem("port")
            if self.tx.lent() or any(w and w.busy() for w in [self.winlink, *(m.winlink for m in self.members.values())]):
                return problem("wl_wait")
            if self.sim and conf["port"][3:] == bluetooth.EXAMPLES[0][0]:
                return web.json_response({"baud": conf["baud"], "name": pactor.MODELS["dr9400"][0], "net": {"lan": "192.168.1.60"}, "text": ["Simulation"]})
            return web.json_response(await pactor.probe(conf["port"], conf["baud"]))
        except NoDevice as err:
            return problem("md_" + str(err))
        except (ValueError, TypeError, AttributeError, OSError):
            return problem("invalid")

    async def get_gateways(self, request):
        """Asked at most every six hours, the list is the same for everybody."""
        modem = request.match_info["modem"]
        if modem not in winlink.RADIO:
            return problem("invalid", 404)
        which = modem, self._mine(request).winlink.codes()
        kept, basis = self._gateways.get(which), (self.config["station"]["locator"], self.config["modems"]["packet"]["speed"])
        if not kept or "fresh" in request.query or time.time() - kept[0] > 21600 or kept[2] != basis:
            try:
                rows = await self._mine(request).winlink.gateways(modem)
            except (MailError, pat.PatError) as err:
                return problem(str(err))
            except (ValueError, KeyError, TypeError):
                return problem("wl_list")
            kept = self._gateways[which] = (time.time(), rows, basis)
        return web.json_response({"time": int(kept[0]), **await self._reachable(modem, kept[1])})

    async def get_own_gateways(self, request):
        """What this user has stored himself; needs no internet."""
        modem = request.match_info["modem"]
        if modem not in winlink.RADIO:
            return problem("invalid", 404)
        return web.json_response(await self._reachable(modem, self._mine(request).winlink.own_frequencies(modem)))

    async def _reachable(self, modem, rows):
        """The same stations with the probability to reach them at this hour, where the ionosphere matters."""
        if modem not in reach.NEED:
            return {"rows": rows, "rated": "no"}
        now, watts = time.gmtime(), self.config["tx"]["powers"]["winlink"]  # a hundred watts are the usual full power
        width = lambda r: r["station"].get("width") if "station" in r else vara.width_of(r["modes"]) if modem == "varahf" else ardop.width_of(r["modes"]) if modem == "ardop" else None
        found = await self.reach.rate(place(self.config["station"]["locator"]), [(place(r["grid"][:6]) or place(r["grid"][:4]), r["khz"], reach.need(modem, width(r))) for r in rows], watts, now)
        if found is None:
            return {"rows": rows, "rated": "missing"}
        return {"rows": [{**r, "rel": f and f[0], "snr": f and f[1]} for r, f in zip(rows, found)], "rated": "yes", "hour": now.tm_hour, "watts": watts}

    @staticmethod
    def _since(request):
        """Midnight where the user is."""
        text = request.query.get("since", "")
        return int(text) if re.fullmatch(r"\d{1,11}", text) else int(time.time()) - 86400

    async def get_winlink(self, request):
        mine, since, modem = self._mine(request).winlink, self._since(request), self.config["modems"]["pactor"]
        answer = await self._hash(mine.info, since)
        return web.json_response({**answer, **({"pactor": {k: modem[k] for k in ("port", "baud", "model")}} if club.is_admin(self.config, request["user"]) else {})})

    async def get_mails(self, request):
        box, search, since = self._mine(request).winlink.box(), request.query.get("q", "")[:100], self._since(request)
        try:
            rows = await self._hash(box.list, request.match_info["box"], search, since)
        except MailError as err:
            return problem(str(err))
        return web.json_response({"rows": rows[:2000]})

    async def get_mail(self, request):
        box, mid = request.match_info["box"], request.match_info["mid"]
        try:
            message = self._mine(request).winlink.box().read(box, mid)
        except MailError as err:
            return problem(str(err))
        found, form = await self._hash(forms.attached, message.files), None
        if found:
            known = await self._hash(self.forms.page, found["show"])
            answer = await self._hash(self.forms.page, found["reply"]) if found["reply"] and box not in ("out", "drafts") else None
            form = {"name": found["show"], "page": bool(known), "reply": bool(answer), "values": [] if known else [[k, v] for k, v in found["values"].items() if v.strip()][:300]}
        return web.json_response({"box": box, "mid": mid, "size": len(message.bytes()), **message.content(), "form": form})

    async def get_attachment(self, request):
        """Never shown as a page: whatever is in there comes from outside."""
        try:
            files = self._mine(request).winlink.box().read(request.match_info["box"], request.match_info["mid"]).files
            name, data = files[int(request.match_info["index"])]
        except (MailError, IndexError):
            return problem("wl_gone", 404)
        return web.Response(body=data, content_type="application/octet-stream", headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""), "Content-Security-Policy": "sandbox"})

    # Forms: everybody may fill them in, only an administrator loads or adds some.

    def _who(self, request, zone):
        """What the forms want to know about the station."""
        mine, where = self._mine(request), self.config["station"]["locator"]
        lat, lon = place(where) or (None, None)
        zone = int(zone) if re.fullmatch(r"-?\d{1,3}", str(zone)) else 0
        return {"call": mine.winlink.call or "NOCALL", "locator": where, "lat": lat, "lon": lon, "seq": mine.config["winlink"].get("number", 1), "now": time.time(), "zone": zone}

    def _received(self, request, box, mid):
        """A message with a form: the form, and the message for the answer."""
        message = self._mine(request).winlink.box().read(box, mid)
        found, content = forms.attached(message.files), message.content()
        if not found:
            raise MailError("fo_gone")
        return found, {**{k: content[k] for k in ("subject", "from", "text", "time")}, "mid": mid, "files": len(message.files), "xml": found["xml"]}

    def _answer(self, found):
        """The template that belongs to an answer."""
        path = self.forms.page(found["reply"])
        if not path:
            raise MailError("fo_gone")
        return forms.Template(self.forms, path)

    async def get_forms(self, request):
        return web.json_response(await self._hash(lambda: {"version": self.forms.version(), "packs": self.forms.packs(), "folders": self.forms.catalog()}))

    async def get_form_page(self, request):
        """The page of a form, to be filled in or to look at. It comes from outside and has scripts: see forms.py."""
        ask, who = request.query, self._who(request, request.query.get("zone", ""))

        def make():
            if "mid" not in ask:
                path, values, original = self.forms.template(ask.get("id", "")).fill, None, None
            else:
                found, original = self._received(request, ask.get("box", ""), ask["mid"])
                path, values = self._answer(found).fill if "reply" in ask else self.forms.page(found["show"]), found["values"]
            if not path:
                raise MailError("fo_gone")
            return forms.page(path, who, values, original)
        try:
            text = await self._hash(make)
        except MailError as err:
            return problem(str(err), 404)
        return web.Response(text=text, content_type="text/html", charset="utf-8", headers={"Content-Security-Policy": forms.POLICY, "X-Frame-Options": "SAMEORIGIN"})

    async def get_form_ask(self, request):
        """A few templates have no page; then EasyRIG asks for the blanks itself."""
        who = self._who(request, "")

        def make():
            template = self.forms.template(request.query.get("id", ""))
            return {"page": bool(template.fill), "questions": [] if template.fill else forms.questions(template, who)}
        try:
            return web.json_response(await self._hash(make))
        except MailError as err:
            return problem(str(err), 404)

    def _filled(self, request, data):
        """Text and attachments of a form that was filled in; the page puts them into the window for writing."""
        found = original = None
        if data.get("mid"):
            found, original = self._received(request, str(data.get("box")), str(data["mid"]))
        template = self._answer(found) if found else self.forms.template(str(data.get("id")))
        fields, answers = data.get("fields") or [], data.get("answers") or {}
        if len(fields) > 5000 or sum(len(str(v)) for _, v in fields) > 5_000_000:
            raise MailError("wl_big")
        who = self._who(request, data.get("zone", ""))
        made, number = forms.build(self.forms, template, {k: v for k, v in fields}, who, answers, original)
        if number != who["seq"]:
            mine = self._mine(request)
            mine.config["winlink"]["number"] = number % 1_000_000
            mine.config.save()
        return {**made, "files": [{"name": n, "data": base64.b64encode(d).decode()} for n, d in made["files"]]}

    async def do_forms(self, request):
        action, data = request.match_info["action"], await request.json()
        try:
            if action == "load":
                await self.forms.load()
            elif action == "add":
                await self._hash(self.forms.add, base64.b64decode(data["data"], validate=True))
            else:
                await self._hash(self.forms.drop, str(data.get("pack")))
        except MailError as err:
            return problem(str(err))
        except (ValueError, TypeError, KeyError, AttributeError):
            return problem("invalid")
        return await self.get_forms(request)

    async def do_winlink(self, request):
        mine, action, data = self._mine(request).winlink, request.match_info["action"], await request.json()
        result = {}
        try:
            if action not in ("profile", "account", "forget", "disconnect", "answer", "message", "drive"):
                mine.same(data.get("profile"))  # that of a message is checked while it is written
            if action == "message":
                files = [(str(f["name"]), base64.b64decode(f["data"], validate=True)) for f in (data.get("files") or [])[:20]]
                result = {"mid": await self._hash(mine.write, data, files)}
                mine.touch()
            elif action == "form":
                result = await self._hash(self._filled, request, data)
            elif action == "report":
                mine.report(data.get("lat"), data.get("lon"), data.get("comment"))
            elif action == "move":
                mine.move(data["items"], data.get("to"))
            elif action == "mark":
                mine.mark(data["box"], data["mid"], bool(data.get("unread")))
            elif action == "folder":
                result = mine.add_folder(data.get("name", ""))
            elif action == "drop":
                mine.drop_folder(data.get("id"))
            elif action == "contacts":
                mine.save_contacts(data["contacts"])
            elif action == "account":
                result = mine.save_account(data)
            elif action == "profile":
                mine.switch(data.get("id"))
            elif action == "forget":
                mine.drop_profile(data.get("id"))
            elif action == "keep":
                result = mine.save_frequency(data.get("modem"), data)
            elif action == "unkeep":
                mine.drop_frequency(data.get("id"))
            elif action == "connect":
                mine.connect(data.get("modem"), str(data.get("lang", "en")), data.get("station"))
            elif action == "station":
                if data.get("modem") not in winlink.RADIO:
                    raise MailError("invalid")
                station = mine.keep_station(data["modem"], data.get("station"))
                result = {"ok": True, "tune": "wl_wait" if mine.busy() else await mine.choose(data["modem"], station)}
            elif action == "disconnect":
                await mine.disconnect()
            elif action == "drive":
                mine.drive(data.get("modem"), data.get("value"))
            elif action == "answer":
                await mine.answer(data.get("id"), data.get("value"))
            else:
                return problem("invalid", 404)
        except MailError as err:
            return problem(str(err))
        except (ValueError, TypeError, KeyError, AttributeError):
            return problem("invalid")
        return web.json_response(result)

    # -- logbook ----------------------------------------------------------

    @staticmethod
    def _filters(request):
        return {k: request.query.get(k, "")[:40] for k in ("call", "band", "mode", "start", "end")}

    async def get_log(self, request):
        mine = self._book(request)
        limit = request.query.get("limit", "")
        limit = min(500, int(limit)) if re.fullmatch(r"[1-9]\d{0,3}", limit) else 500
        skip = request.query.get("skip", "")
        total, rows = mine.log.find(limit=limit, skip=int(skip) if re.fullmatch(r"\d{1,8}", skip) else 0, **self._filters(request))
        if request["user"] in self.tests and not (skip.isdigit() and int(skip)):
            rows = [{**row, "id": -row["id"], "test": True} for row in self.tests[request["user"]].find(limit=limit, **self._filters(request))[1]] + rows
        return web.json_response({"total": total, "rows": rows, "stopped": mine.uploader.stopped(),
                                  "services": mine.uploader.usable(), "confirm": mine.uploader.lotw.can_ask()})

    async def get_atlas(self, request):
        """The log as a map, for the same selection as the list. With "at" the QSOs at one place."""
        log_, at = self._book(request).log, request.query.get("at", "")[:20]
        groups = log_.spread(**self._filters(request))
        answer, ids = await self._hash(atlas.collect, groups, at)
        if not at:
            return web.json_response(answer)
        rows = log_.rows(sorted(ids, reverse=True)[:200])
        rows.sort(key=lambda q: q["time"], reverse=True)
        for q in rows:
            there = country(q["call"]) or {}
            q.update(at=(atlas.spot(q["call"], q["locator"]) or [""])[0], code=there.get("code", "") if there.get("name") == q["country"] else "")
        return web.json_response({"rows": rows})

    async def get_call(self, request):
        """What is known about a callsign while it is being typed."""
        mine = self._book(request)
        call = request.query.get("call", "").upper()
        if not re.fullmatch(r"[A-Z0-9/]{1,20}", call):
            return problem("call")
        there = country(call)
        area = there and cluster.locate(call, there, "")  # better than the middle of a large country
        return web.json_response({"country": {**there, "at": area[:2]} if area else there, "known": mine.log.known(call) if len(call) > 2 else {}})

    async def get_lookup(self, request):
        """The same from QRZ.com and HamQTH; slower, so the page asks separately."""
        mine = self._mine(request)
        if (mine is not self or self.config["club"]["owner"]) and self.club_book and not mine.lookup.configured():
            mine = self.club_book  # no accounts of his own: those of the club
        call = request.query.get("call", "").upper()
        if not re.fullmatch(r"[A-Z0-9/]{3,20}", call):
            return problem("call")
        return web.json_response(await mine.lookup.find(call))

    async def put_services(self, request):
        # Only an administrator sets up the accounts of the club.
        common = request.query.get("log") == "club" and self.club_book and club.is_admin(self.config, request["user"])
        mine = self.club_book if common else self._mine(request)
        data = await request.json()
        stored = {}
        for service in SERVICES:
            if service not in data:
                continue  # every service has its own form
            new, old = data[service] or {}, mine.config["services"][service]
            user, password = str(new.get("user", "")).strip()[:60], str(new.get("password", ""))[:200]
            # An empty password field means "leave it", an empty user name deletes the account.
            stored[service] = {"user": user, "password": password or (old["password"] if user == old["user"] else "")} if user else {"user": "", "password": ""}
        mine.config["services"].update(stored)
        sending = {}
        if {"wavelog", "clublog", "qrzlog"} & set(data):
            sending = await mine.uploader.save(data)  # saves the settings
        else:
            mine.config.save()
        mine.lookup.reset()
        return web.json_response({"services": {**mine.lookup.info(), **mine.uploader.info()},
                                  "result": {**(await mine.lookup.test([s for s in SERVICES if s in data]) if stored else {}), **sending}})

    async def add_log(self, request):
        if self._foreign(request):
            return problem("admin", 403)  # what he works himself does not belong there
        mine = self._book(request)
        data = await request.json()
        rig = self.rig.state
        if rig["status"] == "online":
            data.setdefault("freq", self.rig.tx_freq())
            data.setdefault("mode", rig["mode"])
        if not data.get("mode"):
            return problem("mode")
        try:
            new = self._keep(request, mine, data)
        except LogError as err:
            return problem(str(err))
        if not new:
            return problem("known", 409)
        return web.json_response({"id": new})

    async def get_net(self, request):
        return web.json_response(net.Net(self._mine(request).config.dir).show())

    async def do_net(self, request):
        """The net that this user leads; see net.py."""
        mine, action = net.Net(self._mine(request).config.dir), request.match_info["action"]
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError
            if action == "start":
                logs = self._logs(request["user"])
                mine.start(data.get("name"), data["log"] if data.get("log") in logs else logs[0])
            elif action == "end":
                return web.json_response(await self._end_net(request, mine, data.get("keep") is True))
            else:
                running = mine.load()["net"]
                book, rig = self._book_of(request, running and running["log"]), self.rig.state
                online = rig["status"] == "online"
                mode = rig["mode"] if online and rig["mode"] in ("USB", "LSB", "AM", "FM", "CW", "CWR") else "SSB"
                mine.step(action, data, (self.rig.tx_freq() if online else 0, mode), book.log.known)
        except net.NetError as err:
            return problem(str(err))
        except (ValueError, TypeError, KeyError, AttributeError):
            return problem("invalid")
        return web.json_response(mine.show())

    async def _end_net(self, request, mine, keep):
        """Into the log, or nowhere. If the power fails in between, the same QSOs are found again and not stored twice."""
        logged = 0
        if keep:
            book = self._book_of(request, (mine.load()["net"] or {}).get("log"))
            for qso in mine.qsos():
                logged += bool(self._keep(request, book, qso, qso["time"]))
        mine.finish()
        return {**mine.show(), "logged": logged}

    async def _who_is(self, user, book, call):
        """Name and locator for FT8: first what stands in the log, then QRZ.com or HamQTH, if somebody has an account there."""
        request = {"user": user}
        mine, found = self._mine(request), self._book_of(request, book).log.known(call)
        if not (found["name"] and found["locator"]) or "/" in call:
            if (mine is not self or self.config["club"]["owner"]) and self.club_book and not mine.lookup.configured():
                mine = self.club_book
            more = (await mine.lookup.find(call))["found"]
            found = {k: found.get(k) or more.get(k, "") for k in ("name", "locator")}
        if "/" in call:
            found["locator"] = ""  # portable: not at the home location
        return found

    def _ft_done(self, user, book, call, band, mode):
        return self._book_of({"user": user}, book).log.has(call, band, mode) or user in self.tests and self.tests[user].has(call, band, mode)

    async def _keep_fox(self, user, book, qso):
        """A QSO of the Fox: he does not ask."""
        request = {"user": user}
        self._keep(request, self._book_of(request, book), qso)

    def _keep(self, request, mine, data, when=None):
        """A new QSO. None if it is in the log already."""
        data.pop("time", None)  # always the server's UTC
        began = data.pop("began", None)  # FT8: when the QSO began
        if isinstance(began, int) and 0 <= time.time() - began < 3600:
            data["time"] = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(began))
        if when:
            data["time"] = when
        data["operator"] = data["owner"] = ""
        data["mygrid"] = self.config["station"]["locator"]  # the station may move later
        self._touch(request["token"])
        if request["user"] in self.tests:
            return self.tests[request["user"]].add(data)  # nowhere else, and it is gone when the test mode ends
        if mine is self.club_book:
            data["operator"] = self._mine(request).config["station"]["call"]
            data["owner"] = "" if request["user"] == auth.ADMIN else request["user"]
        new = mine.log.add(data)
        if new:
            mine.uploader.logged(new)
        return new

    # -- the test mode of a user: nothing is transmitted, nothing gets into the logbook, nothing is announced ----

    def _resume_tests(self):
        """After a restart whoever was only trying something out must not transmit suddenly."""
        self.tests, path = {}, Path(self.config.dir) / "testing"
        with contextlib.suppress(OSError, ValueError, TypeError):
            for user in json.loads(path.read_text()):
                self._begin_test(str(user))

    def _begin_test(self, user):
        self.tests[user] = Logbook(tempfile.mkdtemp(prefix="easyrig-test-"))
        self.tx.testing.add(user)

    def _mark_tests(self):
        path = Path(self.config.dir) / "testing"
        if self.tests:
            path.write_text(json.dumps(sorted(self.tests)))
        else:
            path.unlink(missing_ok=True)

    async def _silence(self, user, forget=False):
        """Everything that this user has on the air or that would send by itself for him."""
        if self.ft.state["user"] == user:
            await self.ft.silence(forget)
        for one in (self.js8, self.wspr):
            if one.state["user"] == user:
                one.cut()
        if self.tx.state["on"] and self.tx.state["user"] == user:
            await self.tx.release()

    async def _end_test(self, user):
        if user not in self.tests:
            return
        await self._silence(user, True)
        self.tx.testing.discard(user)
        book = self.tests.pop(user)
        self._mark_tests()
        book.close()
        shutil.rmtree(book.path.parent, True)
        log.info("test mode of %s is over", called(self.config, user))
        self.rig.changed.set()

    async def post_test(self, request):
        user, on = request["user"], (await request.json()).get("on") is True
        if on and user not in self.tests:
            mine = self.winlink if user == auth.ADMIN else self.members[user].winlink
            if self.tx.lent() and mine and mine.busy():
                return problem("tx_lent")
            if self.ft.open_for(user):
                return problem("test_ask", 409)
            await self._silence(user)
            self._begin_test(user)
            if self.tx.state["on"] and self.tx.state["user"] == user and not self.tx.state["test"]:
                await self.tx.release()  # pressed in this very moment
            self._mark_tests()
            log.info("test mode of %s begins", called(self.config, user))
            self.rig.changed.set()
        elif not on:
            await self._end_test(user)
        return web.json_response({"on": user in self.tests})

    async def send_logs(self, request):
        """Several QSOs, those of a page of the logbook, to all services."""
        mine, ids = self._book(request), (await request.json()).get("ids")
        if not isinstance(ids, list) or len(ids) > 100 or not all(type(i) is int for i in ids):
            return problem("invalid")
        try:
            return web.json_response({"queued": mine.uploader.send_all(mine.log.rows(list(dict.fromkeys(ids))))})
        except UploadError as err:
            return problem("send_" + err.word)

    async def get_log_sync(self, request):
        """What the services do not have yet, and whether confirmations can be fetched."""
        mine = self._book(request)
        if mine is self.club_book and not self._keeps(request["user"]):
            return problem("admin", 403)
        return web.json_response({"services": mine.uploader.missing(), "confirm": mine.uploader.lotw.can_ask()})

    async def post_log_sync(self, request):
        """All that has never been sent. The page has shown before how many that are."""
        mine, data = self._book(request), await request.json()
        wanted = data.get("services")
        if mine is self.club_book and not self._keeps(request["user"]):
            return problem("admin", 403)
        if "mark" in data or "unmark" in data:
            try:
                return web.json_response({"marked": mine.uploader.mark(str(data.get("mark") or data.get("unmark")), "mark" in data)})
            except UploadError as err:
                return problem("send_" + err.word)
        if not isinstance(wanted, list):
            return problem("invalid")
        try:
            return web.json_response({"queued": mine.uploader.send_missing(wanted)})
        except LotwError as err:
            return problem("lotw_" + err.word)

    async def send_log(self, request):
        mine = self._book(request)
        try:
            mine.uploader.send(int(request.match_info["id"]), str((await request.json()).get("service", "")))
        except UploadError as err:
            return problem("send_" + err.word)
        return web.json_response({"ok": True})

    def _may_change(self, request, book, number):
        """In the common logbook users only correct their own QSOs, a QSL manager all of them."""
        return book is not self.club_book or self._keeps(request["user"]) or book.log.owner(number) == request["user"]

    async def edit_log(self, request):
        book, number, data = self._book(request), int(request.match_info["id"]), await request.json()
        if not self._may_change(request, book, number):
            return problem("admin", 403)
        try:
            entry = book.log.update(number, data)
        except LogError as err:
            return problem(str(err), 409 if str(err) == "known" else 400)
        if not entry:
            return problem("gone", 404)
        return web.json_response(entry)

    async def del_log(self, request):
        book, number = self._book(request), int(request.match_info["id"])
        if (book is self.club_book or self._foreign(request)) and not club.is_admin(self.config, request["user"]):
            return problem("admin", 403)  # users never delete anything in the common logbook, and nobody but an administrator in that of somebody else
        return web.json_response({"ok": book.log.delete(number)})

    async def export_log(self, request):
        mine, kind, station = self._book(request), request.match_info["kind"], self._book(request).config["station"]
        filters = self._filters(request)
        try:
            if kind == "adi":
                text = await self._hash(lambda: mine.log.adif(station, **filters))
            elif kind == "cbr":
                more = {k: request.query.get(k, "")[:60] for k in ("contest", "sent", "power")}
                text = await self._hash(lambda: mine.log.cabrillo(station, **more, **filters))
            else:
                text = await self._hash(lambda: mine.log.csv(**filters))
        except LogError as err:
            return problem(str(err))
        return web.Response(text=text, content_type="text/csv" if kind == "csv" else "text/plain", charset="utf-8",
                            headers={"Content-Disposition": 'attachment; filename="%s"' % file_name(station["call"], "log" if kind == "cbr" else kind)})

    async def get_log_mail(self, request):
        """Whether mail can be sent, and the usual address: that of the user, for "admin" that of the station."""
        own = (club.find_user(self.config, request["user"]) or {}).get("email", "")
        return web.json_response({"ready": bool(self.config["mail"]["host"]), "to": own or (self.config["mail"]["sender"] if request["user"] == auth.ADMIN else "")})

    def _may_mail(self, who, to):
        """'' or the reason why not. The mail goes out in the name of the owner, so nobody may flood others with it."""
        now = time.monotonic()
        if not mail.is_address(to):
            return "email"
        if not self.config["mail"]["host"]:
            return "lg_nomail"
        self._posted[who] = [t for t in self._posted.get(who, []) if now - t < 3600]
        return "lg_often" if len(self._posted[who]) >= LOG_MAILS else ""

    async def post_log_mail(self, request):
        """The logbook as ADIF by mail, with the filters of the export."""
        data = await request.json()
        to, lang, who, now = str(data.get("to") or "").strip(), str(data.get("lang") or "en"), request["user"], time.monotonic()
        word = self._may_mail(who, to)
        if word:
            return problem(word, 429 if word == "lg_often" else 400)
        mine, filters = self._book(request), self._filters(request)
        count = mine.log.find(limit=1, **filters)[0]
        if not count:
            return problem("lg_none")
        station = mine.config["station"]
        content = (await self._hash(lambda: mine.log.adif(station, **filters))).encode("utf-8")
        name = file_name(station["call"], "adi")
        if len(content) > 1_000_000:
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as box:
                box.writestr(name, content)
            name, content = name[:-3] + "zip", packed.getvalue()
        if len(content) > LOG_BYTES:
            return problem("lg_big")
        self._posted[who].append(now)
        text = mail.text(lang, "m_logT").replace("{call}", station["call"]).replace("{count}", str(count))
        try:
            await self._hash(lambda: mail.send(dict(self.config["mail"]), to, mail.text(lang, "m_log") + " " + station["call"], text, files=[(name, content)]))
        except mail.MailError as err:
            return web.json_response({"error": "lg_mail", "detail": err.detail or str(err)}, status=502)
        return web.json_response({"to": to, "count": count})

    # -- Logbook of the World ---------------------------------------------

    def _lotw(self, request):
        """Only an administrator looks after the account of the club."""
        common = request.query.get("log") == "club" and self.club_book and club.is_admin(self.config, request["user"])
        return (self.club_book if common else self._mine(request)).uploader.lotw

    async def get_lotw(self, request):
        return web.json_response(self._lotw(request).info())

    async def put_lotw(self, request):
        mine = self._lotw(request)
        try:
            mine.save(await request.json())
        except LotwError as err:
            return problem(err.word)
        return web.json_response(mine.info())

    async def post_lotw(self, request):
        mine, what, result = self._lotw(request), request.match_info["what"], {}
        wanted = request.query.get("log") or "own"
        other = what != "cert" and wanted != "own" and club.is_keeper(self.config, request["user"]) and wanted in self._others(request["user"]) + self._logs(request["user"])
        if other:  # he sends and fetches with the account of whoever has that logbook, but never sees or changes it
            mine = self._book(request).uploader.lotw
        data = await request.json() if request.can_read_body else {}
        try:
            if what == "cert":
                p12 = str(data.get("p12") or "")
                if not 100 < len(p12) < 200_000 or not re.fullmatch(r"[A-Za-z0-9+/=]+", p12):
                    return problem("tqsl_file")
                await mine.take(p12, str(data.get("password") or "")[:200])
            elif what == "send":
                result["queued"] = mine.send()
            else:
                result = await mine.sync(what == "all")
        except LotwError as err:
            return web.json_response({"error": "lotw_" + err.word if not err.word.startswith("tqsl") else err.word, "detail": err.detail}, status=400)
        return web.json_response({**({} if other else mine.info()), "result": result})

    @staticmethod
    def _award(request):
        """What of the log counts: the kind of mode, the way of confirmation, the band."""
        wanted = {k: request.query.get(k, "")[:20] for k in ("mode", "by", "band")}
        return {"mode": wanted["mode"] if wanted["mode"] in ("CW", "PH", "DG") else "", "by": wanted["by"] if wanted["by"] in awards.PROOF else "both", "band": wanted["band"]}

    async def get_awards(self, request):
        mine = self._book(request)
        return web.json_response(await self._hash(lambda: mine.log.awards.overview(mine.config["station"], **self._award(request))))

    async def get_award(self, request):
        mine, award = self._book(request), request.match_info["id"]
        if award not in awards.BY_ID:
            return problem("invalid", 404)
        return web.json_response(await self._hash(lambda: mine.log.awards.one(award, mine.config["station"], **self._award(request))))

    async def get_award_qsos(self, request):
        """The QSOs behind a field of the table; without a key those that lack the information."""
        mine, award = self._book(request), request.match_info["id"]
        if award not in awards.BY_ID:
            return problem("invalid", 404)
        asked = self._award(request)
        ids = await self._hash(lambda: mine.log.awards.qsos(award, request.query.get("key"), mine.config["station"], asked["mode"], asked["band"]))
        return web.json_response({"total": len(ids), "rows": mine.log.rows(ids[:200])})

    async def import_log(self, request):
        """Answers line by line: how far it is, and at last the result."""
        mine = self._book(request)
        if mine is self.club_book and not self._keeps(request["user"]):
            return problem("admin", 403)
        raw = bytearray()
        async for part in request.content.iter_chunked(1 << 18):  # large logs have more than what is allowed elsewhere
            raw += part
            if len(raw) > 200 * 1024 * 1024:
                return problem("lg_large", 413)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
        del raw
        state = [0, 0]

        def tell(*now):
            state[:] = now

        # The import goes on to its end even if the page is closed.
        work = asyncio.ensure_future(self._hash(mine.log.import_text, text, tell))
        answer = web.StreamResponse(headers={**HEADERS, "Content-Type": "application/x-ndjson", "Cache-Control": "no-store"})
        await answer.prepare(request)
        line = lambda data: answer.write(json.dumps(data).encode() + b"\n")
        while not work.done():
            await asyncio.wait([work], timeout=0.25)
            if not work.done():
                await line({"done": state[0], "total": state[1]})
        try:
            await line(work.result())
        except LogError as err:
            await line({"error": str(err)})
        except Exception:
            log.exception("import")
            await line({"error": "other"})
        await answer.write_eof()
        return answer

    # -- live connections -------------------------------------------------

    def _on_air(self, user, book):
        """Callsign and locator for FT8: those of the club station or of the user, where the antenna is."""
        logs, station = self._logs(user), self.config["station"]
        mine = station if user == auth.ADMIN else self.members[user].config["station"]
        call = self.config["club"]["call"] if (book if book in logs else logs[0]) == "club" else mine["call"]
        return call, station["locator"][:4].upper()

    async def _js8(self, ws, user, data):
        call, grid = self._on_air(user, data.get("log"))
        return await self.js8.command(ws, user, {**data, "call": call, "admin": club.is_admin(self.config, user)}, call, grid)

    async def get_wspr(self, request):
        return web.json_response(self.wspr.rows)

    async def get_lines(self, request):
        return web.json_response(self.ft.lines)

    async def get_grids(self, request):
        """Where stations on the map of the spots are, from the logbook."""
        calls = [c.upper() for c in request.query.get("calls", "").split(",") if re.fullmatch(r"[A-Za-z0-9/]{3,20}", c)][:500]
        grids = self._book(request).log.grids(calls)
        return web.json_response({call: at for call, at in ((c, place(g)) for c, g in grids.items()) if at})

    async def get_slots(self, request):
        """For the tick beside a callsign: where this station is in the log already."""
        calls = [c.upper() for c in request.query.get("calls", "").split(",") if re.fullmatch(r"[A-Za-z0-9/]{3,20}", c)][:400]
        return web.json_response(self._book(request).log.slots(calls))

    async def get_worked(self, request):
        return web.json_response(self._book(request).log.worked())

    async def ws_state(self, request):
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=4096)
        await ws.prepare(request)
        last, ws["line"], ws["room"] = {}, request.transport, self._give_way(request)
        self.sockets[ws] = last
        self._arrive(ws, request)
        self._say(ws, self._turn(ws))
        self._same_way(ws, request["user"])
        self.rig.changed.set()
        slow, page = set(), None

        async def run(data):
            if club.at_desk(self.config, request["user"]):
                error = None if data["cmd"] == "beat" or data.get("dev") == "page" else "desk"
            elif data.get("dev") == "cw":
                error = await self.cw.command(ws, request["user"], {**data, "near": ws["where"] == "local"})
            elif data.get("dev") == "cwread":
                error = await self.cwread.command(data)
            elif data.get("dev") == "rtty":
                error = await self.rtty.command(ws, request["user"], data)
            elif data.get("dev") == "js8":
                error = await self._js8(ws, request["user"], data)
            elif data.get("dev") == "wspr":
                before = self.wspr.state["mode"]
                locator = (self.config["station"]["locator"] or "")[:6]
                error = await self.wspr.command(request["user"], data, self._on_air(request["user"], data.get("log"))[0], locator[:4].upper() + locator[4:].lower())
                if not error and ws.get("page") == "wspr" and self.wspr.state["mode"] != before and self.rig.state["band"] == "160 m":
                    error = await self._place({"cmd": "wspr"})  # only there each has a place of its own
            elif data.get("dev") == "psk":
                before = self.psk.state["mode"]
                error = await self.psk.command(ws, request["user"], data)
                if not error and self.psk.state["mode"] != before:
                    error = await self._place({"cmd": "psk"})  # the faster ones have their place a little higher
            elif data.get("dev") == "sstv":
                if data["cmd"] == "set" and "always" in (data.get("value") or {}) and not club.is_admin(self.config, request["user"]):
                    error = "admin"
                else:
                    error = await self.sstv.command(ws, request["user"], {**data, "call": self._on_air(request["user"], data.get("log"))[0]})
            elif data.get("dev") == "place":
                error = await self._place(data)
            elif data.get("dev") == "page":
                ws["page"] = data["cmd"]
                error = await self._receive(data["cmd"])
            elif data.get("dev") == "ft":
                error = await self.ft.command(data, request["user"], *self._on_air(request["user"], data.get("log")))
            elif data.get("dev") == "sdr" and data["cmd"] == "gain" and not club.is_admin(self.config, request["user"]):
                error = "admin"
            else:
                if not data.get("dev"):
                    self.tx.turn_to(ws.get("page"))
                if data["cmd"] == "power" and not data.get("dev"):
                    log.info("%s switches the radio %s", called(self.config, request["user"]), "on" if data.get("value") else "off")
                error = await {"rotor": self.rotor, "antenna": self.antenna, "sdr": self.sdr, "tx": self.tx}.get(str(data.get("dev")), self.rig).command(data)
            if data.get("dev") in (None, "", "page", "place") and not club.at_desk(self.config, request["user"]):
                self.tx.turn_to(ws.get("page"))
                await self.tx.fit()
            if error and not ws.closed:
                last.clear()  # show the real state again
                self._say(ws, {"error": error, "dev": str(data.get("dev") or "rig")[:10]})
                self.rig.changed.set()
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if isinstance(data, dict) and isinstance(data.get("cmd"), str):
                    if data.get("dev") == "here":
                        self._touch(request["token"])
                    elif data.get("dev") == "antenna" or data.get("dev") in ("cw", "cwread", "rtty", "psk", "js8", "wspr", "sstv") and data["cmd"] != "beat":  # its controller may take seconds, and STOP must not wait for that
                        slow.add(asyncio.ensure_future(run(data)))
                        slow = {task for task in slow if not task.done()}
                    elif data.get("dev") == "page":  # the receivers are the same for all users: what is done for one of them must not stop the others
                        page = asyncio.ensure_future(run(data))
                        slow.add(page)
                    else:
                        if page and data.get("dev") != "tx":
                            await asyncio.wait({page}, timeout=2)
                            page = None
                        await run(data)
        finally:
            await self.tx.release(ws)  # he was sending in telegraphy
            asyncio.get_running_loop().call_later(ALONE, lambda: asyncio.ensure_future(self._receive("")))
            self.rtty.gone(ws)
            self.psk.gone(ws)
            self.js8.gone(ws)
            self.sstv.gone(ws)
            self.sockets.pop(ws, None)
            self._parted(ws, self.people.pop(ws, None))
        return ws

    def _echo(self, user, piece):
        """The sidetone goes only to the one who sends, if he wants it. None: that was all."""
        for ws, (_, who) in self.people.items():
            queue = ws.get("echo")
            if who == user and queue is not None:
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(piece)

    async def ws_audio(self, request):
        """The sound of the radio. After "freedv" from the page: on the left that sound, on the right the speech read from it."""
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=1024, compress=False)
        await ws.prepare(request)
        self._arrive(ws, request)
        room = self._give_way(request)

        async def pump(source, again=True):
            queue, shown, before = source.listen(), None, 0 if source is self.freedv else 1
            if again:
                await ws.send_json({"freedv": source is self.freedv, "channels": 1})
            try:
                while True:
                    try:
                        channels, data = await asyncio.wait_for(queue.get(), 2)
                        if shown:
                            shown = None
                            await ws.send_json({"error": ""})
                        if channels != before:
                            before = channels
                            await ws.send_json({"channels": channels})
                        if room():
                            await ws.send_bytes(data)
                    except asyncio.TimeoutError:
                        if self.audio.error and self.audio.error != shown:
                            shown = self.audio.error
                            await ws.send_json({"error": shown})
            finally:
                if source is self.freedv:
                    source.leave(queue)
                else:
                    await source.leave(queue)

        async def echo():
            queue = ws["echo"]
            while True:
                piece = await queue.get()
                if piece is None:
                    await ws.send_json({"echo": "end"})
                elif room():
                    await ws.send_bytes(piece)

        source, side = self.audio, None
        task = asyncio.ensure_future(pump(source, False))
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT and msg.data in ("echo", "no echo"):
                    await end(side)
                    ws["echo"], side = (asyncio.Queue(50), asyncio.ensure_future(echo())) if msg.data == "echo" else (None, None)
                    continue
                wanted = self.freedv if msg.type == WSMsgType.TEXT and msg.data == "freedv" and self.freedv.state["on"] else self.audio
                if wanted is not source:
                    source = wanted
                    await end(task)
                    task = asyncio.ensure_future(pump(source))
        finally:
            self.people.pop(ws, None)
            await end(side)
            await end(task)
        return ws

    def _may_look(self, user):
        return club.is_admin(self.config, user) or self.config["webcam"]["users"]

    async def get_webcam(self, request):
        await self.cameras.look()
        return web.json_response(self.cameras.listed())

    async def put_webcam(self, request):
        try:
            conf = camera.check_settings(await request.json())
        except (ValueError, TypeError, AttributeError):
            return problem("invalid")
        await self.cameras.configure(conf)
        for ws, last in self.sockets.items():
            if not self._may_look(self.people.get(ws, ("", ""))[1]) and last.pop("webcam", None):
                asyncio.ensure_future(self._no_camera(ws))
        return web.json_response(self.cameras.listed())

    async def _no_camera(self, ws):
        """It may no longer be seen by this user, so its tab goes away."""
        with contextlib.suppress(ConnectionError, RuntimeError):
            self._say(ws, {"webcam": {"cams": []}})

    async def ws_camera(self, request):
        """The pictures of one camera, each a JPEG. As soon as nobody is connected here, the camera is switched off."""
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=1024, compress=False)
        await ws.prepare(request)
        self._arrive(ws, request)
        source = self.cameras.camera(request.query.get("id")) if self._may_look(request["user"]) else None
        if not source:
            self.people.pop(ws, None)
            await ws.close()
            return ws
        pictures, room = source.listen(), self._give_way(request)

        async def pump():
            while self._may_look(request["user"]) and self.cameras.camera(source.name) is source:
                what = await pictures.get()
                if isinstance(what, str):
                    await ws.send_json({"error": what})
                elif room():
                    await ws.send_bytes(what)
            await ws.close()

        task = asyncio.ensure_future(pump())
        try:
            async for _ in ws:
                pass
        finally:
            self.people.pop(ws, None)
            source.leave(pictures)
            await end(task)
        return ws

    async def ws_spectrum(self, request):
        """Binary lines: start and width in Hz (two doubles), then the levels, see sdr_worker."""
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=1024, compress=False)
        await ws.prepare(request)
        self._arrive(ws, request)
        lines, room = self.sdr.listen(), self._give_way(request)

        async def pump():
            while True:
                line = await lines.get()
                if room():
                    await ws.send_bytes(line)

        task = asyncio.ensure_future(pump())
        try:
            async for _ in ws:
                pass
        finally:
            self.people.pop(ws, None)
            await end(task)
            self.sdr.leave(lines)
        return ws

    async def _let_go(self, ws):
        """The button on that page is not pressed any more, whatever the page thinks."""
        if ws in (self.ft, self.rtty, self.psk, self.js8, self.wspr, self.sstv):
            ws.cut()
            return
        await self.freedv.cut(ws)
        try:
            await asyncio.wait_for(ws.send_json({"ended": True}), 1)
        except (ConnectionError, RuntimeError, asyncio.TimeoutError):
            pass  # already gone

    @staticmethod
    def _line(request):
        """How long a message to this page and back takes at the moment, for the log. Only Linux tells."""
        try:
            raw = request.transport.get_extra_info("socket").getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 104)
            rtt, swing = struct.unpack_from("II", raw, 68)
            return "line %d ms +-%d, %d repeated" % (rtt / 1000, swing / 1000, struct.unpack_from("I", raw, 100)[0])
        except (AttributeError, OSError, struct.error):
            return "line unknown"

    async def ws_mic(self, request):
        """The microphone of one page. {"ptt": true} switches to transmit, with "freedv" in digital voice; binary messages are 16 kHz mono audio."""
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=16384, compress=False, autoclose=False)  # first receive, then say goodbye
        await ws.prepare(request)
        self._arrive(ws, request)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    if not self.freedv.speech(ws, msg.data):
                        self.tx.audio(ws, msg.data)
                elif msg.type == WSMsgType.TEXT:
                    try:
                        said = json.loads(msg.data)
                        wanted = said.get("ptt")
                    except (ValueError, AttributeError):
                        continue
                    began, was = time.monotonic(), self.tx.state["on"]
                    if wanted is True:
                        if said.get("freedv"):
                            error = await self.freedv.press(ws, request["user"], self._on_air(request["user"], said.get("log"))[0] or "")
                        else:
                            error = await self.tx.press(ws, request["user"])
                        if error:
                            await ws.send_json({"error": error})
                    else:
                        await self.freedv.release(ws)
                        await self.tx.release(ws)
                    if self.tx.state["on"] != was:
                        log.info("%s after %d ms, %s", "transmitting" if self.tx.state["on"] else "receiving", (time.monotonic() - began) * 1000, self._line(request))
        finally:
            await self.tx.release(ws)
            await self.freedv.cut(ws)
            self.people.pop(ws, None)
            await ws.close()
        return ws
