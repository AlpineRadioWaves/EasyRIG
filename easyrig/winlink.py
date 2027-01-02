"""Winlink for one user: his mailbox, and the connection that carries the mail.

Pat is started for a connection and ended after it. It listens on this computer only and
tells about the progress on a WebSocket.
"""

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

import aiohttp

from . import ardop, mailbox, packet, pactor, pat, reach, vara
from .device import NoDevice
from .mailbox import MailError, Mailbox, Message, compose
from .tasks import end, gone
from .weather import place

log = logging.getLogger("easyrig.winlink")
CMS = "cms.winlink.org:8772"
SLOW = 600  # the same by radio, where a large message at the lowest speed takes its time
CALLING = 240  # by radio: seconds of calling until the other side must have said something
SILENCE = 180  # seconds without a sign of life, then the connection is ended
MOST_FILES = 5_000_000  # bytes, far more than Winlink takes
IDLE = {"phase": "idle", "link": {}, "modem": "", "since": 0, "now": None, "sent": 0, "received": 0, "ask": None, "log": [], "error": "", "detail": "", "station": "", "seq": 0}
MODEMS = ("telnet", "varahf", "varafm", "ardop", "pactor", "packet")
RADIO = {"pactor": (1800, 30_000), "packet": (1800, 1_300_000), "varahf": (1800, 54_000), "varafm": (28_000, 1_300_000), "ardop": (1800, 54_000)}  # these transmit; kHz
PUBLIC = "PUBLIC"
PROFILES, SAVED = 20, 200  # at most so many for one user, and own frequencies in one profile
ALONE = 60  # seconds without an open page of this user, then a connection by radio ends
DRIVEN = ("varahf", "varafm", "ardop")  # their sound comes from this computer, with a level of its own
GOODBYE = {"telnet": 8, "pactor": 90, "packet": 60, "varahf": 60, "varafm": 60, "ardop": 60}  # seconds that a polite end may take


def check_modems(raw):
    return {"telnet": {"enabled": bool((raw.get("telnet") or {}).get("enabled"))}, "pactor": pactor.check_settings(raw.get("pactor") or {}), "packet": packet.check_settings(raw.get("packet") or {}),
            **{k: vara.check_settings(raw.get(k) or {}) for k in ("varahf", "varafm")}, "ardop": ardop.check_settings(raw.get("ardop") or {})}


def base_call(call):
    """OE4JHW/P writes from the mailbox of OE4JHW."""
    parts = [p for p in str(call).upper().split("/") if re.search(r"\d", p) and re.search(r"[A-Z]", p)]
    return max(parts, key=len) if parts else ""


def check_station(modem, raw):
    """Callsign and channel of the other side, kept for the next time."""
    raw = raw if isinstance(raw, dict) else {}
    call = str(raw.get("call", "")).strip().upper()
    try:
        khz = float(raw.get("khz") or 0)
    except (ValueError, TypeError):
        khz = 0
    if not re.fullmatch(mailbox.CALL, call) or not re.search(r"\d", call):
        raise MailError("wl_station")
    low, high = RADIO[modem]
    if not low <= khz <= high:
        raise MailError("wl_channel")
    station = {"call": call, "khz": round(khz, 3)}
    if modem in ("varahf", "varafm", "ardop"):
        kinds, usual = {"varahf": (vara.HF, 2300), "varafm": (vara.FM, "narrow"), "ardop": (ardop.WIDTHS, 500)}[modem]
        width = raw.get("width") or usual
        if not isinstance(width, (int, str)) or width not in kinds:
            raise MailError("invalid")
        station["width"] = width
    if modem == "packet":
        via = str(raw.get("via") or "").upper().replace(",", " ").split()
        if len(via) > 7 or any(not re.fullmatch(packet.VIA, v) for v in via):
            raise MailError("wl_via")
        station["via"] = " ".join(via)
    if modem in ("packet", "varafm"):
        try:
            shift = float(raw.get("shift") or 0)
        except (ValueError, TypeError):
            shift = 99_999
        if abs(shift) > 60_000:
            raise MailError("wl_channel")
        station["shift"] = round(shift, 3)
    return station


def check_contacts(raw):
    seen = {}
    for entry in raw[:500]:
        name, where = " ".join(str(entry.get("name", "")).split())[:60], mailbox.shown(mailbox.address(entry.get("address", "")))
        seen[where.casefold()] = {"name": name, "address": where}
    return sorted(seen.values(), key=lambda c: (c["name"] or c["address"]).casefold())


def check_saved(modem, raw):
    """An own frequency: the station, a name for it and, for the probability, where it is."""
    grid, name = str(raw.get("grid") or "").strip(), " ".join(str(raw.get("name") or "").split())[:40]
    if modem not in RADIO:
        raise MailError("invalid")
    if grid and not place(grid):
        raise MailError("locator")
    return {"modem": modem, "name": name, "grid": grid[:4].upper() + grid[4:].lower(), "station": check_station(modem, raw.get("station"))}


def new_profile(call="", name=""):
    return {"id": "p" + secrets.token_hex(4), "name": name, "call": call, "password": "", "folders": [], "contacts": [], "stations": {}, "number": 1, "saved": [], "codes": PUBLIC}


def check_codes(text):
    """The service codes: which stations Winlink lists. PUBLIC are those of amateur radio."""
    codes = list(dict.fromkeys(str(text or "").upper().replace(",", " ").split())) or [PUBLIC]
    if len(codes) > 10 or not all(re.fullmatch(r"[A-Z0-9-]{2,20}", c) for c in codes):
        raise MailError("wl_codes")
    return " ".join(codes)


class Winlink:
    def __init__(self, config, main, sim, desk, user=None):
        """desk: the server with the radio, the antenna and everybody who has the page open."""
        self.config, self.main, self.sim, self.desk, self.user, self.changed = config, main, sim, desk, user, desk.rig.changed
        self.home = Path(config.dir) / "winlink"
        self.state, self._radio = dict(IDLE), None  # _radio: the modem that is connected just now
        self._task = self._http = None
        self._boxes, self._lock = {}, threading.Lock()  # messages are written in a thread, no profile may change meanwhile
        self._base, self._answers, self._late = "", {}, None
        self._cut = ""

    # -- account and mailbox ------------------------------------------------

    @property
    def call(self):
        return self.call_of(self.config["winlink"])

    def call_of(self, profile):
        return profile["call"] or base_call(self.config["station"]["call"])

    def box(self, profile=None):
        """The mailbox of the profile in use, or of another one. Each callsign has a folder of its own on the disk."""
        profile = profile or self.config["winlink"]
        key = (profile["id"], self.call_of(profile))
        if key not in self._boxes:
            self._boxes[key] = Mailbox(self.home / "mail" / (key[1] or "none").replace("/", "_"), profile["folders"])
        found = self._boxes[key]
        found.own = [f["id"] for f in profile["folders"]]
        return found

    # -- profiles: the one in use lies in the settings themselves, the others in a list

    def profiles(self):
        mine = self.config["winlink"]
        return [{k: v for k, v in mine.items() if k != "others"}, *mine["others"]]

    def same(self, profile):
        """Another page may have changed the profile: nothing is sent or moved in the wrong one."""
        if profile is not None and profile != self.config["winlink"]["id"]:
            raise MailError("wl_profile")

    def codes(self):
        return self.config["winlink"].get("codes") or PUBLIC

    def list_profiles(self):
        """For the switch: with the unread messages, sorted so that nothing jumps."""
        found = []
        for p in self.profiles():
            box = self.box(p)
            unread = sum(r[1]["unread"] for b in ("in", *box.own) for r in box.rows(b))
            found.append({"id": p["id"], "name": p["name"], "call": self.call_of(p), "own": p["call"], "password": bool(p["password"]), "codes": p.get("codes") or PUBLIC, "active": p["id"] == self.config["winlink"]["id"], "unread": unread})
        return sorted(found, key=lambda p: ((p["name"] or p["call"]).casefold(), p["id"]))

    def switch(self, which):
        self._free()
        with self._lock:
            every = self.profiles()
            new = next((p for p in every if p["id"] == which), None)
            if not new:
                raise MailError("invalid")
            self.config["winlink"] = {**new, "others": [p for p in every if p is not new]}
            self.config.save()
        self.touch(**{k: IDLE[k] for k in ("phase", "link", "modem", "now", "sent", "received", "log", "error", "detail", "station")})  # what happened belongs to the other one

    def drop_profile(self, which):
        """Its settings go. The messages stay on the disk and are there again with the callsign."""
        self._free()
        every = self.profiles()
        gone = next((p for p in every if p["id"] == which), None)
        if not gone or len(every) < 2:
            raise MailError("invalid")
        if gone["id"] == self.config["winlink"]["id"]:
            self.switch(next(p["id"] for p in every if p is not gone))
        box = self.box(gone)
        for folder in list(box.own):  # nobody would know the names of these any more
            for row in box.rows(folder):
                box.move(folder, row[1]["mid"], "archive")
        self.config["winlink"]["others"] = [p for p in self.config["winlink"]["others"] if p["id"] != which]
        self.config.save()
        self._boxes.pop((gone["id"], self.call_of(gone)), None)
        self.touch()

    # -- own frequencies

    def save_frequency(self, modem, raw):
        new, mine = check_saved(modem, raw), self.config["winlink"]
        rest = [s for s in mine["saved"] if s["id"] != raw.get("id")]
        if len(rest) >= SAVED:
            raise MailError("wl_many")
        new = {"id": raw["id"] if len(rest) < len(mine["saved"]) else "s" + secrets.token_hex(4), **new}
        mine["saved"] = sorted([*rest, new], key=lambda s: (s["modem"], s["station"]["khz"], s["station"]["call"]))
        self.config.save()
        return new

    def drop_frequency(self, which):
        self.config["winlink"]["saved"] = [s for s in self.config["winlink"]["saved"] if s["id"] != which]
        self.config.save()

    def own_frequencies(self, modem):
        """As rows of the list of stations, seen from here."""
        home, found = place(self.main["station"]["locator"]), []
        for s in self.config["winlink"]["saved"]:
            if s["modem"] == modem:
                there = place(s["grid"])
                km, deg = reach.way(home, there) if home and there else (None, None)
                found.append({"id": s["id"], "name": s["name"], "station": s["station"], "call": s["station"]["call"], "khz": s["station"]["khz"], "grid": s["grid"], "km": km, "deg": deg})
        return found

    def modems(self):
        """What the page offers. The simulation has an additional one without the internet."""
        return (["sim"] if self.sim else []) + [m for m in MODEMS if self.main["modems"][m]["enabled"]]

    def keep_station(self, modem, raw):
        """Kept for the next time."""
        station = check_station(modem, raw)
        if self.config["winlink"]["stations"].get(modem) != station:
            self.config["winlink"]["stations"] = {**self.config["winlink"]["stations"], modem: station}
            self.config.save()
        return station

    def info(self, since=0):
        mine = self.config["winlink"]
        return {"call": self.call, "own": mine["call"], "password": bool(mine["password"]), "folders": mine["folders"], "contacts": mine["contacts"], "modems": self.modems(),
                "stations": mine["stations"], "profile": mine["id"], "name": mine["name"], "profiles": self.list_profiles(), "counts": self.box().counts(since), "locator": self.main["station"]["locator"]}

    def save_account(self, raw):
        call, password = str(raw.get("call", "")).strip().upper(), str(raw.get("password", "")).strip()
        if call and not re.fullmatch(mailbox.CALL, call):
            raise MailError("call")
        if len(password) > 40 or not password.isascii() or not password.isprintable():
            raise MailError("invalid")
        codes = check_codes(raw["codes"]) if "codes" in raw else None
        self._free()
        which, name = raw.get("id"), " ".join(str(raw.get("name") or "").split())[:40]
        mine = self.config["winlink"]
        if which == "":
            if len(self.profiles()) >= PROFILES:
                raise MailError("wl_many")
            target = new_profile()
        else:
            target = next((p for p in (mine, *mine["others"]) if p["id"] == (which or mine["id"])), None)
            if not target:
                raise MailError("invalid")
        new = call or base_call(self.config["station"]["call"])
        if any(self.call_of(p) == new for p in self.profiles() if p["id"] != target["id"]):
            raise MailError("wl_twice")  # both would have the same mailbox
        before = self.call_of(target)
        # An empty field means "leave it", but a password only fits to its callsign.
        target["password"] = "" if raw.get("forget") else password or (target["password"] if new == before else "")
        target["call"] = call
        if "name" in raw:
            target["name"] = name
        if codes:
            target["codes"] = codes
        if which == "":
            mine["others"].append(target)
        self.config.save()
        self.touch()
        return {"id": target["id"]}

    def save_contacts(self, raw):
        self.config["winlink"]["contacts"] = check_contacts(raw)
        self.config.save()

    def add_folder(self, name):
        folders, name = self.config["winlink"]["folders"], " ".join(str(name).split())[:30]
        if not name or len(folders) >= 50 or name.casefold() in {f["name"].casefold() for f in folders}:
            raise MailError("wl_folder")
        new = {"id": "f" + secrets.token_hex(4), "name": name}
        folders.append(new)
        self.config.save()
        self.box()
        self.touch()
        return new

    def drop_folder(self, folder):
        if folder not in self.box().own:
            raise MailError("invalid")
        self.box().drop(folder)
        self.config["winlink"]["folders"] = [f for f in self.config["winlink"]["folders"] if f["id"] != folder]
        self.config.save()
        self.touch()

    def write(self, raw, files):
        """Store a message in the outbox or as a draft, instead of the draft it was before."""
        with self._lock:
            self.same(raw.get("profile"))
            return self._write(raw, files)

    def _write(self, raw, files):
        if not self.call:
            raise MailError("wl_call")
        if sum(len(d) for _, d in files) > MOST_FILES:
            raise MailError("wl_big")
        box, draft, old = self.box(), bool(raw.get("draft")), str(raw.get("replaces") or "")
        for item in (raw.get("keep") or [])[:20]:  # attachments of the draft, or of a message that is forwarded
            kept = box.read(item["box"], item["mid"]).files
            if not isinstance(item["index"], int) or not 0 <= item["index"] < len(kept):
                raise MailError("invalid")
            files = [*files, kept[item["index"]]]
        text = str(raw.get("text", ""))
        if len(text) > 200_000:
            raise MailError("wl_big")
        message = compose(self.call, raw.get("to"), raw.get("cc"), raw.get("subject", ""), text, str(raw.get("level", "R")), files, draft)
        if any("SIMULATION" in (word.upper() for word in str(raw.get(k) or "").split()) for k in ("to", "cc")):
            message.head.append(("X-P2Ponly", b"true"))  # an answer to an invented message: Pat does not hand it to the servers
        mid = box.write("drafts" if draft else "out", message)
        if old and old != mid:
            try:
                box.delete("drafts", old)
            except MailError:
                pass
        return mid  # runs in a thread, so the caller tells the pages

    def report(self, lat, lon, comment):
        if not self.call:
            raise MailError("wl_call")
        lat, lon = float(lat), float(lon)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise MailError("invalid")
        self.box().write("out", mailbox.position(self.call, lat, lon, comment))
        self.touch()

    def move(self, items, to):
        for item in items[:1000]:
            if "out" in (item["box"], to):
                self._free()  # it may be on its way at this moment
            if to == "out":
                raise MailError("invalid")  # only through the form, which checks it
            if to is None:
                self.box().delete(item["box"], item["mid"])
            else:
                self.box().move(item["box"], item["mid"], to)
        self.touch()

    def mark(self, box, mid, unread):
        self.box().mark(box, mid, unread)
        self.touch()

    def touch(self, **news):
        self.state.update(news, seq=self.state["seq"] + 1)
        self.changed.set()

    # -- connection -----------------------------------------------------------

    def busy(self):
        return bool(self._task and not self._task.done())

    def _free(self):
        if self.busy():
            raise MailError("wl_wait")

    def connect(self, modem, lang="en", station=None):
        self._free()
        if modem not in self.modems():
            raise MailError("invalid")
        if modem in RADIO:
            station = self.keep_station(modem, station)
            if modem == "pactor" and not self.sim and (not self.main["modems"][modem]["port"] or not self.main["modems"][modem]["model"]):
                raise MailError("wl_modem")
        if modem != "sim":
            if not self.call:
                raise MailError("wl_call")
            if len(self.main["station"]["locator"]) < 6:
                raise MailError("wl_loc")
        self.state.update({**IDLE, "seq": self.state["seq"], "phase": "start", "modem": modem, "since": int(time.time()), "station": station["call"] if modem in RADIO else ""})
        self._answers, self._cut, self._link = {}, "", ""
        self._task = asyncio.ensure_future(self._run(self._pretend(lang, modem, station) if modem == "sim" or self.sim and modem in RADIO else self._by_radio(modem, station) if modem in RADIO else self._session(modem)))
        self.touch()

    async def _run(self, work):
        error, detail = "other", ""
        try:
            error, detail = await work
        except (pat.PatError, MailError) as err:
            error = str(err)
        except NoDevice as err:
            error = "md_" + str(err)
        except asyncio.CancelledError:
            error, detail = self._cut or "stopped", ""
        except Exception:
            log.exception("winlink")
        finally:
            if self._late:
                self._late.cancel()
            self._note("done" if not error else "l_stop" if error == "stopped" else "l_fail")
            self.touch(phase="done" if not error else "failed", error=error, detail=detail[:200], now=None, ask=None)

    def _note(self, key, text=""):
        """One line of the log; the page translates the key."""
        self.state["log"] = [*self.state["log"], {"at": int(time.time()), "key": key, "text": text[:120]}][-200:]
        self.changed.set()

    async def disconnect(self):
        """The first time politely; whoever asks again does not want to wait."""
        if not self.busy():
            return
        if self.state["modem"] in RADIO and self.state["phase"] == "dial":
            self.cut("stopped")  # there is nobody to say goodbye to
            return
        if self._http and self.state["phase"] in ("dial", "online"):
            self.touch(phase="ending")
            try:
                async with self._http.post(self._base + "disconnect") as answer:
                    await answer.read()
                self._late = asyncio.get_running_loop().call_later(GOODBYE.get(self.state["modem"], 8), self._task.cancel)  # Pat may wait for the other side much longer
                return
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass
        if self.busy():
            self._task.cancel()

    def cut(self, why=""):
        """At once: something is wrong, or the user may not be at the station any more."""
        if self.busy() and self.state["modem"] in RADIO:
            self._cut = why
            self._task.cancel()

    async def close(self):
        await end(self._task)

    async def answer(self, which, value):
        ask = self.state["ask"]
        if ask and ask["id"] == which and which in self._answers:
            self._answers.pop(which)(str(value)[:200])
            self.touch(ask=None)

    async def _program(self):
        folder = Path(self.main.dir) / "pat"
        found = pat.find(folder)
        if not found:
            if self.busy():  # not for the list of stations
                self._note("l_load", "Pat " + pat.VERSION)
                self.touch(phase="load")
            found = await pat.fetch(folder)
        return found

    def _status(self, **news):
        self.state["link"] = {**self.state["link"], **news}
        self.changed.set()

    def _modem(self, modem, station):
        conf, desk = self.main["modems"][modem], self.desk
        if modem in ("varahf", "varafm"):
            return vara.Modem(modem, conf, station["width"], self.call, Path(self.main.dir) / "xara", desk.audio, desk.tx, desk.rig, self._status, self.cut)
        if modem == "ardop":
            return ardop.Modem(conf, station["width"], self.call, Path(self.main.dir) / "ardop", desk.audio, desk.tx, desk.rig, self._status, self.cut)
        if modem == "pactor":
            return pactor.LineModem(conf, Path(self.main.dir), self.cut, self._status)
        return packet.Modem(conf, self.call, self.home / "direwolf", desk.audio, desk.tx, desk.rig, lambda call, level: self._note("l_heard", "%s, %d" % (call, level)), self.cut)

    async def _tune(self, rig, dial, shift, modes, width):
        """Returns the mode. With a shift VFO A listens and VFO B transmits."""
        mode = next((m for m in modes if m in rig.caps["modes"]), None)
        steps = [{"cmd": "split", "value": False}] if rig.state["split"] else []
        steps += [{"cmd": "freq", "value": dial}, {"cmd": "mode", "value": mode, "stay": True}]
        if shift:
            steps += [{"cmd": "copy"}, {"cmd": "split", "value": True}, {"cmd": "freq", "vfo": "B", "value": dial + shift}]
        for msg in steps:
            word = await rig.command(msg)
            if word:
                raise MailError("wl_shift" if shift and word == "invalid" and msg["cmd"] != "mode" else word)
        widths = [w for w in rig.caps["widths"].get(mode, []) if w >= width]
        if width and widths and rig.state["width"] != min(widths):
            await rig.command({"cmd": "width", "value": min(widths)})  # a narrow filter from CW would cut the signal

    async def _by_radio(self, modem, station):
        """Tune the radio and guard it during the connection. It stays on that frequency afterwards."""
        desk, link, rig = self.desk, self._modem(modem, station), self.desk.rig
        centre, shift = round(station["khz"] * 1000), round(station.get("shift", 0) * 1000)
        dial, low, high = centre - link.tone, centre + shift - link.half, centre + shift + link.half
        word = desk.tx.may_lend(low, high)
        if word:
            raise MailError(word)
        self._note("l_check", pactor.MODELS[link.conf["model"]][0] if modem == "pactor" else "Direwolf, %d Bd" % link.conf["speed"] if modem == "packet" else "ardopcf " + ardop.VERSION if modem == "ardop" else "xara " + vara.VERSION)
        await link.check()
        await rig.hush(False)  # it answers again
        alone, calm = None, False
        try:
            self._note("l_tune", "%.3f kHz" % (dial / 1000))
            await self._tune(rig, dial, shift, link.modes, link.width)
            if modem == "pactor" and link.conf.get("jack", True):
                word = await rig.modem_sound(True)
                if word:
                    raise MailError(word)
            else:
                await rig.usb_sound()
            await self._antenna()
            word = desk.tx.barred(self.user) or await desk.tx.lend(dial + shift, low, high, self._stop_modem, link.modes)
            if word:
                raise MailError(word)
            await link.begin()
            self._radio = link
            alone = asyncio.ensure_future(self._alone())
            result = await self._session(modem, station, link)
            calm = True
            return result
        finally:
            self._radio = None
            back = asyncio.ensure_future(self._hand_back(link, alone, calm))
            while not back.done():  # whoever is in a hurry has to wait for this
                try:
                    await asyncio.shield(back)
                except asyncio.CancelledError:
                    pass

    async def _hand_back(self, link, alone, calm):
        rig = self.desk.rig
        await end(alone)
        if getattr(link, "gone", False):
            await rig.hush(True)  # nobody can tell the modem to stop, so the radio must not send what it wants
            self._note("l_gone")
            self.touch(phase="ending")
        quiet = await link.finish(calm)
        if not quiet:
            await rig.hush(True)
            self._note("l_loud")
            self._note("l_low")
        await self.desk.tx.take_back()
        for _ in range(30):  # the last burst may still be on the air
            if not rig.state["ptt"]:
                break
            await asyncio.sleep(0.1)
        if await rig.modem_sound(False):
            self._note("l_rear")
        if quiet:
            await rig.hush(False)
        if rig.state["split"]:
            await rig.command({"cmd": "split", "value": False})

    async def choose(self, modem, station):
        """The radio goes to a station as soon as it is chosen. Returns an error word or ''."""
        rig, link = self.desk.rig, self._modem(modem, station)
        if rig.state["status"] != "online":
            return ""  # choosing one is possible without a radio, too
        try:
            await self._tune(rig, round(station["khz"] * 1000) - link.tone, 0, link.modes, link.width)
        except MailError as err:
            return str(err)
        return ""

    def drive(self, modem, level):
        """How loud the sound of VARA and ARDOP is for the radio, in dB; works at once during a connection, too."""
        level, modems = int(level), self.main["modems"]
        if modem not in DRIVEN or not vara.LOWEST <= level <= 0:
            raise MailError("invalid")
        if self.desk.tx.barred(self.user):
            raise MailError("tx_user")
        self.main["modems"] = {**modems, modem: {**modems[modem], "drive": level}}
        self.main.save()
        if self._radio and self.state["modem"] == modem:
            self._radio.drive(level)
        self.changed.set()

    def levels(self):
        return {modem: self.main["modems"][modem]["drive"] for modem in DRIVEN}

    def _stop_modem(self, why):
        self.cut("stop_" + why if why else "stopped")

    async def _antenna(self):
        """The elements need some seconds after a change of the band."""
        for turn in range(240):
            state = self.desk.antenna.state
            if turn > 6 and not (state["enabled"] and state["status"] == "online" and state["moving"]):
                return
            await asyncio.sleep(0.25)

    async def _alone(self):
        """Nobody transmits here unattended."""
        since = time.monotonic()
        while True:
            await asyncio.sleep(1)
            if any(user == self.user for _, user in self.desk.people.values()):
                since = time.monotonic()
            elif time.monotonic() - since > ALONE:
                self.cut("wl_alone")
                return

    async def gateways(self, modem):
        """The stations that Winlink lists for this modem; Pat knows how to ask for them."""
        self._free()
        if len(self.main["station"]["locator"]) < 6:
            raise MailError("wl_loc")
        try:
            async with self._pat() as (http, _, _):
                async with http.get(self._base + "rmslist", params={"mode": modem}, timeout=aiohttp.ClientTimeout(total=90)) as answer:
                    if answer.status != 200:
                        raise MailError("wl_list")
                    rows = await answer.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise MailError("wl_list")
        found = []
        speed = "Packet %d" % self.main["modems"]["packet"]["speed"]
        for r in rows or []:
            if modem == "packet" and r["modes"] != speed or modem in ("varahf", "varafm") and not vara.width_of(str(r["modes"])) or modem == "ardop" and not ardop.width_of(str(r["modes"])):
                continue
            found.append({"call": str(r["callsign"])[:15], "khz": round(float(r["freq"]["khz"]), 3), "grid": str(r["gridsquare"])[:8], "modes": str(r["modes"])[:40],
                          "km": round(r["distance"]) if r.get("distance") is not None else None, "deg": round(r["azimuth"]) % 360 if r.get("azimuth") is not None else None})
        return sorted(found, key=lambda r: (r["km"] is None, r["km"], r["call"], r["khz"]))

    @contextlib.asynccontextmanager
    async def _pat(self, link=None):
        """Pat, running as long as somebody is in here. Gives the session for its web address, its last lines and its last sign of life."""
        program = await self._program()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        work = Path(tempfile.mkdtemp(dir=self.home, prefix="run-"))
        process = None
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            settings = {"mycall": self.call, "secure_login_password": self.config["winlink"]["password"], "locator": self.main["station"]["locator"][:6],
                        "service_codes": self.codes().split(), "http_addr": "127.0.0.1:%d" % port, "auto_download_size_limit": -1, "version_reporting_disabled": True, "listen": []}
            if link:
                settings.update(link.pat(work))
            fd = os.open(work / "config.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(settings, f)
            self.box()  # makes the folders
            own = {k: str(self.home / "pat") for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "HOME")}
            (self.home / "pat").mkdir(exist_ok=True, mode=0o700)
            try:
                process = await asyncio.create_subprocess_exec(
                    str(program), "--config", str(work / "config.json"), "--mbox", str(self.home / "mail"), "--log", str(work / "pat.log"), "--event-log", str(work / "events.json"),
                    "--forms", str(work / "forms"), "http", stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                    env={**{k: v for k, v in os.environ.items() if not k.startswith("EASYRIG")}, **own}, cwd=str(work))
            except OSError as err:
                log.error("Pat: %s", err)
                raise pat.PatError("wl_start")
            async with self._open(process, port) as opened:
                yield opened
        finally:
            self._http = None
            if process and process.returncode is None:
                await gone(process)  # everything received is already on the disk
            await asyncio.get_running_loop().run_in_executor(None, os.sync)
            shutil.rmtree(work, ignore_errors=True)

    @contextlib.asynccontextmanager
    async def _open(self, process, port):
        self._base, lines, alive = "http://127.0.0.1:%d/api/" % port, [], [time.monotonic()]

        async def listen():
            pending = b""
            while True:
                data = await process.stdout.read(4096)
                if not data:
                    return
                alive[0] = time.monotonic()
                *whole, pending = re.split(rb"[\r\n]+", pending + data)
                for line in whole:
                    lines.append(line.decode("utf-8", "replace").strip())
                    self._heard(lines[-1])
                    del lines[:-300]
                pending = pending[-4096:]

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=5)) as http:
            listener = asyncio.ensure_future(listen())
            try:
                for _ in range(150):
                    if process.returncode is not None:
                        break
                    try:
                        async with http.get(self._base + "status") as answer:
                            await answer.read()
                        yield http, lines, alive
                        return
                    except aiohttp.ClientConnectorError:
                        await asyncio.sleep(0.1)
                log.error("Pat: %s", lines[-3:])
                raise pat.PatError("wl_start")
            finally:
                await end(listener)

    def _heard(self, line):
        """Connected by radio only counts once the other side has said something.

        Pat believes some PACTOR modems, which tell so while they are still calling. What comes from the other
        side stands in its output without the time in front, our own answers begin with ">".
        """
        if re.match(r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d ", line):
            if " Connected to " in line:
                self._link = "open"
        elif self._link == "open" and line and not line.startswith((">", "NOTE:")):
            self._online()

    def _online(self):
        self._link = "real"
        if self.state["phase"] == "dial":
            self._note("l_online")
            self.touch(phase="online")

    def _target(self, modem, station):
        if modem == "telnet":
            return CMS.split(":")[0], "telnet://%s:CMSTelnet@%s/wl2k" % (quote(self.call, safe=""), CMS)
        if modem == "packet":
            path = [*station["via"].split(), station["call"]]
            return "%s, %s kHz" % (" via ".join([station["call"], ", ".join(path[:-1])] if path[1:] else path), station["khz"]), "ax25+agwpe:///" + "/".join(path)
        name = "%s, %.1f kHz" % (station["call"], station["khz"])
        if modem == "varahf":
            return "%s, %d Hz" % (name, station["width"]), "varahf:///%s?bw=%d" % (station["call"], station["width"])
        if modem == "ardop":
            return "%s, %d Hz" % (name, station["width"]), "ardop:///%s?bw=%dMAX" % (station["call"], station["width"])
        return name, "%s:///%s" % (modem, station["call"])

    async def _session(self, modem, station=None, link=None):
        async with self._pat(link) as (http, lines, alive):
            watcher = call = None
            try:
                ws = await http.ws_connect(self._base[:-4] + "ws")
                self._http = http
                watcher = asyncio.ensure_future(self._watch(ws, alive))
                name, target = self._target(modem, station)
                self._note("l_dial", name)
                self.touch(phase="dial")

                async def ring():
                    async with http.post(self._base + "connect", data={"url": target}) as answer:
                        return answer.status == 200

                call, begun = asyncio.ensure_future(ring()), time.monotonic()
                while not call.done():
                    await asyncio.wait({call}, timeout=1)
                    if self.state["ask"]:
                        alive[0] = begun = time.monotonic()
                    if modem in RADIO and self._link != "real" and time.monotonic() - begun > CALLING:
                        return "wl_noanswer", ""
                    if time.monotonic() - alive[0] > (SLOW if modem in RADIO else SILENCE):
                        return "wl_silent", ""
                try:
                    good = call.result()
                except aiohttp.ClientError:
                    good = False
                await asyncio.sleep(0.3)  # the last news may still be on their way
            finally:
                await end(call, watcher)
        text = [line[20:] if re.match(r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d ", line) else line for line in lines]
        return ("", "") if good else self._reason(text)

    def _reason(self, lines):
        """Pat only tells in its log what went wrong."""
        whole = "\n".join(lines)
        if self.state["phase"] == "ending" or "Connect cancelled" in whole:
            return "stopped", ""
        if re.search(r"secure login failed", whole, re.I):
            return "wl_login", ""
        for line in reversed(lines):
            failed = re.match(r"(?:pactor|AGWPE TNC|vara|ARDOP TNC) initialization failed: (.*)", line)
            if failed:
                return "md_silent" if self.state["modem"] == "pactor" else "wl_lost", failed.group(1)
            for start, error in (("Unable to establish connection to remote: ", "wl_noanswer" if self.state["modem"] in RADIO else "wl_net"), ("Exchange failed: ", "wl_lost" if self.state["modem"] not in RADIO or self._link == "real" else "wl_noanswer")):
                if line.startswith(start):
                    return error, "" if error == "wl_noanswer" and line.endswith("connection lost") else line[len(start):]  # there was none
        return "wl_lost", ""

    async def _watch(self, ws, alive):
        """News of Pat: state, progress, questions."""
        counted = set()
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                break
            alive[0] = time.monotonic()
            news = json.loads(msg.data)
            if news.get("Ping"):
                alive[0] -= 1  # no sign of the other side
                await ws.send_json({"Pong": True})
            if (news.get("Status") or {}).get("connected") and self.state["modem"] not in RADIO:
                self._online()
            step = news.get("Progress")
            if step and step.get("mid"):
                self._online()  # nothing moves without the other side
                kind = "received" if step["receiving"] else "sent"
                if step["done"]:  # Pat has written it, but it may not be on the disk yet
                    asyncio.get_running_loop().run_in_executor(None, os.sync)
                percent = 100 if step["done"] else min(99, round(100 * step["bytes_transferred"] / max(1, step["bytes_total"])))
                subject = mailbox.LEVEL.sub("", step["subject"], 1) if mailbox.LEVEL.match(step["subject"]) else step["subject"]
                self.state["now"] = {"kind": kind, "subject": subject[:120], "percent": percent}
                if step["done"] and (kind, step["mid"]) not in counted:
                    counted.add((kind, step["mid"]))
                    self.state[kind] += 1
                    self._note("l_" + kind, subject)
                    self.touch()
                self.changed.set()
            ask = news.get("Prompt")
            if ask:
                def reply(value, which=ask["id"]):
                    asyncio.ensure_future(ws.send_json({"prompt_response": {"id": which, "value": value}}))
                if ask["kind"] in ("pre-account-activation", "account-activation"):
                    self._answers = {ask["id"]: reply}
                    self.touch(ask={"id": ask["id"], "kind": "new" if ask["kind"].startswith("pre") else "mail"})
                elif ask["kind"] == "busy-channel":  # Pat calls as soon as the frequency is free, or if somebody says so
                    self._answers = {ask["id"]: reply}
                    self._note("l_wait")
                    self.touch(ask={"id": ask["id"], "kind": "busy"})
                else:
                    reply("")  # there was no password: the server refuses, and the page tells why
            if news.get("PromptAbort") and self.state["ask"] and news["PromptAbort"]["id"] == self.state["ask"]["id"]:
                self.touch(ask=None)
            if news.get("UpdateMailbox"):
                self.touch()

    # -- simulation -------------------------------------------------------------

    async def _pretend(self, lang, modem="sim", station=None):
        """An invented station that has mail. What is in the outbox stays there, nothing leaves this computer."""
        if not station:
            return await self._invented(lang)
        rig = self.desk.rig  # the invented radio is really tuned, a modem that may be there is left alone
        try:
            modes, _, tone = packet.SPEEDS[self.main["modems"]["packet"]["speed"]][:3] if modem == "packet" else (("PKTFM", "FM"), 0, 0) if modem == "varafm" else (pactor.Modem.modes, 0, pactor.CENTRE)
            self._note("l_tune", "%.3f kHz" % (station["khz"] - tone / 1000))
            await self._tune(rig, round(station["khz"] * 1000) - tone, round(station.get("shift", 0) * 1000), modes, 0)
            return await self._invented(lang, modem, station)
        finally:
            if rig.state["split"]:
                await rig.command({"cmd": "split", "value": False})

    async def _invented(self, lang, modem="", station=None):
        box, language = self.box(), "de" if lang == "de" else "en"
        self._note("l_dial", self._target(modem, station)[0] + " (Simulation)" if station else "EasyRIG")
        self.touch(phase="dial")
        await asyncio.sleep(1.5)
        self._note("l_online")
        self.touch(phase="online")
        await asyncio.sleep(1)
        waiting = len(box.rows("out"))
        if waiting:
            self._note("l_kept", str(waiting))
        known = {r[1]["mid"] for b in box.boxes() for r in box.rows(b)}
        for number, (sender, subject, text, level, files, age) in enumerate(EXAMPLES[language]):
            mid = "SIMULATION%02d" % number
            if mid in known:
                continue
            for percent in range(0, 100, 20):
                if modem == "pactor":
                    self._status(**pactor.told(bytes([0, 3, percent // 20]) + b"\0"))
                self.state["now"] = {"kind": "received", "subject": subject, "percent": percent}
                self.changed.set()
                await asyncio.sleep(0.2)
            message = compose(sender, self.call or "N0CALL", "", subject, text, level, files, now=time.time() - age)
            message.head = [(n, mid.encode() if n == "Mid" else v) for n, v in message.head]
            message.mark(True)
            box.write("in", message)
            self.state["received"] += 1
            self._note("l_received", subject)
            self.touch(now={"kind": "received", "subject": subject, "percent": 100})
        await asyncio.sleep(0.5)
        return "", ""


EXAMPLES = {
    "de": [
        ("SIMULATION", "Wetterbericht (erfunden)", "Dies ist eine erfundene Nachricht der Simulation.\n\nWind West 12 Knoten, später drehend auf Süd.\nSicht gut, 1021 hPa.", "R", [], 200000),
        ("SIMULATION", "Bilder vom Fieldday (erfunden)", "Dies ist eine erfundene Nachricht der Simulation, mit einem Anhang zum Ausprobieren.", "R", [("liste.txt", "Antenne\nMast\nAkku\nLog\n".encode())], 90000),
        ("SIMULATION", "Übung: Lagebericht (erfunden)", "Übung, Übung, Übung.\n\nDies ist eine erfundene Nachricht der Simulation. Sie zeigt, wie dringende Nachrichten aussehen.", "P", [], 5000),
        ("SIMULATION", "Sked am Sonntag auf 80 m (erfunden)", "Hallo,\n\npasst dir 19:00 Lokalzeit? Ich bin auf 3,650 MHz plus/minus QRM.\nFalls die Bedingungen schlecht sind, probieren wir danach 40 m.\n\n73", "R", [], 600),
    ],
    "en": [
        ("SIMULATION", "Weather report (invented)", "This is an invented message of the simulation.\n\nWind west 12 knots, later turning south.\nGood visibility, 1021 hPa.", "R", [], 200000),
        ("SIMULATION", "Field day pictures (invented)", "This is an invented message of the simulation, with an attachment to try out.", "R", [("list.txt", b"Antenna\nMast\nBattery\nLog\n")], 90000),
        ("SIMULATION", "Exercise: situation report (invented)", "Exercise, exercise, exercise.\n\nThis is an invented message of the simulation. It shows what urgent messages look like.", "P", [], 5000),
        ("SIMULATION", "Sked on Sunday on 80 m (invented)", "Hello,\n\ndoes 19:00 local time suit you? I am on 3.650 MHz plus or minus QRM.\nIf conditions are poor we try 40 m after that.\n\n73", "R", [], 600),
    ],
}
