"""Operating FT8, FT4, FT2, JT9, JT65, FST4 and Q65: the periods, the course of a QSO and what the page shows.

The course follows WSJT-X. Every transmission goes through tx.py, so all protections apply here, too.
On top of that sending ends when nobody has a page open or nobody has touched anything for a while.
"""

import array
import asyncio
import json
import logging
import math
import random
import re
import shutil
import tempfile
import time
from pathlib import Path

import aiohttp
import yarl

from . import files, fox, ftx
from .bands import band_of
from .countries import country
from .level import AutoLevel, scaled
from .tasks import end, gone

log = logging.getLogger("easyrig.ft")
CALL = re.compile(r"(?:[A-Z0-9]{1,4}/)?(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,8}(?:/[A-Z0-9]{1,4})?")
GRID = re.compile(r"[A-R]{2}\d\d")
REPORT = re.compile(r"(R?)([+-]\d\d)")
CHUNK = 640
KEEP = 400  # lines
CALLS = 4  # so often the automatic operation sends the same to somebody who does not answer
AVOID = 600  # seconds until it tries him again
CONTINENTS = ("EU", "NA", "SA", "AF", "AS", "OC", "AN")


def base(call):
    return max(call.strip("<>").split("/"), key=len) if call else ""


def pieces(text):
    """A Fox answers two stations at once: "K1ABC RR73; W9XYZ <KH7Z> -08" are two messages."""
    m = re.fullmatch(r"(\S+) RR73; (\S+) <([^<> ]+)> ([+-]\d\d)", text.strip())
    return ["%s %s RR73" % (m[1], m[3]), "%s %s %s" % (m[2], m[3], m[4])] if m else [text]


def understand(text):
    """What a message says: to, from, and the kind: cq, grid, report, roger, rr73, 73, other."""
    words = text.upper().split()
    nothing = {"kind": "other", "to": "", "de": "", "grid": "", "report": ""}
    calls = [w.strip("<>") for w in words]
    if len(words) >= 2 and words[0] == "CQ":
        # CQ K1ABC FN42, CQ DX K1ABC FN42, CQ 290 K1ABC; the word in between is never a whole call
        at = 1 if CALL.fullmatch(calls[1]) else 2
        if at < len(calls) and CALL.fullmatch(calls[at]):
            grid = calls[at + 1] if at + 1 < len(calls) and GRID.fullmatch(calls[at + 1]) else ""
            return {**nothing, "kind": "cq", "de": calls[at], "grid": grid}
        return nothing
    if not 2 <= len(words) <= 3 or not (CALL.fullmatch(calls[0]) or calls[0] == "...") or not CALL.fullmatch(calls[1]):
        return nothing
    found = {**nothing, "to": calls[0], "de": calls[1]}
    extra = words[2] if len(words) == 3 else ""
    report = REPORT.fullmatch(extra)
    if report:
        return {**found, "kind": "roger" if report.group(1) else "report", "report": report.group(2)}
    if extra in ("RR73", "RRR"):
        return {**found, "kind": "rr73"}
    if extra == "73":
        return {**found, "kind": "73"}
    if not extra or GRID.fullmatch(extra):
        return {**found, "kind": "grid", "grid": extra}
    return nothing
WIDTH = {"FT8": 50, "FT4": 83}  # Hz on the air, where it is not what the tones take


class Digital:
    def __init__(self, config, sim, rig, sound, sender, changed, present, keep=None, distance=None, who_is=None, done=None):
        self.config, self.sim, self.rig, self.sound, self.sender, self.changed = config, sim, rig, sound, sender, changed
        self.present = present  # is a page of this user open?
        self.keep, self.distance = keep, distance or (lambda grid: None)  # keep(user, book, qso) puts a QSO of the Fox into the log
        self.who_is, self.done = who_is, done  # who_is(user, book, call) finds name and locator; done(user, book, call, band, mode): worked before?
        self._asking, self._same, self._avoid = None, ("", 0, 0), {}
        self.fox, self._book, self._unkept = fox.Fox(), None, []
        self.lines, self.fresh, self._number = [], [], 0
        self._tasks, self._decoding, self._wider, self._sending = [], None, None, None
        self._buffer, self._end, self._idle = array.array("h"), 0.0, 0
        self._tones, self._took, self._touched, self._closing, self._cut = {}, {}, 0.0, False, False
        self._band, self._asked, self._began, self._texts, self._folder = "", False, 0.0, {}, None
        self.world = World() if sim else None
        self.state = {"possible": sim or ftx.available(), "on": False, "mode": "FT8", "kind": "", "kinds": [], "slot": 15.0, "wide": 50, "watch": 360, "call": "", "grid": "", "enabled": False, "sending": "", "tune": False,
                      "next": 6, "texts": [""] * 6, "his": "", "his_grid": "", "his_name": "", "robot": "off", "autolog": False, "report": "", "got": "", "tx_hz": 1500, "rx_hz": 1500, "even": True,
                      "hold": False, "auto": True, "first": False, "gain": 0.2, "capture": None, "ask": None, "note": "", "user": "", "late": None,
                      "role": "normal", "super": sim or bool(ftx.fox_decoder()), "sign": None, "fox": None,
                      "fox_set": {"slots": 2, "order": "random", "max_db": 30, "auto": True, **(config["ft"].get("fox") or {})}}
        self._fox_hz, self._tries, self._proof = 0, 0, None  # where the Fox has answered us; how often we have confirmed it
        saved = config["ft"]
        self.level = AutoLevel(config, rig, lambda levels: self._put(levels=levels))
        if not sim:
            self.level.output = self._louder
        self.state.update(level_auto=bool(saved.get("level_auto", True)), levels=self.level.levels())
        self.state.update({k: saved[k] for k in ("gain", "hold", "auto", "first", "autolog") if k in saved})

    def hunting(self):
        """Working somebody else's DXpedition as a Hound."""
        return self.state["role"] in ("hound", "super")

    def is_fox(self):
        return self.state["role"] == "fox"

    def span(self):
        """Lowest frequency and width of what we send, for the limits of the band."""
        if self.is_fox():
            return fox.LOW, fox.APART * (self.state["fox_set"]["slots"] - 1) + WIDTH["FT8"]
        return self.state["tx_hz"], self._wide()

    @property
    def mode(self):
        return ftx.mode_of(self.state["mode"], self.state["kind"])

    def _wide(self):
        return WIDTH.get(self.state["mode"], self.mode.wide)

    def _shape(self):
        """What the page has to know about the mode."""
        name = self.state["mode"]
        self._put(slot=self.mode.slot, wide=self._wide(), watch=self.mode.watch, kinds=list(ftx.KINDS.get(name, ())))

    def _put(self, **values):
        self.state.update(values)
        self.changed.set()

    def _keep(self, ask):
        """The question whether to log survives a power failure."""
        path = self.config.dir / "ft-ask.json"
        try:
            if ask:
                files.write(path, json.dumps(ask))
            else:
                path.unlink(missing_ok=True)
        except OSError as err:
            log.warning("ft: %s", err)

    def start(self):
        try:
            ask = json.loads((self.config.dir / "ft-ask.json").read_text())
            if all(isinstance(ask[k], str) for k in ("call", "locator", "mode", "band", "rst_sent", "rst_rcvd", "user")) and time.time() - int(ask["began"]) < 86400:
                self._number = int(ask["id"])
                self._put(ask={**ask, "freq": int(ask["freq"])})
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self._tasks = [asyncio.ensure_future(self._periods())]

    async def stop(self):
        await self._halt()
        await self.receive(False)
        await end(*self._tasks)

    # -- commands -----------------------------------------------------------

    async def command(self, msg, user, call, grid):
        """Returns an error word or ''."""
        s, kind, value = self.state, msg.get("cmd"), msg.get("value")
        if not s["possible"]:
            return "ft_none"
        if kind == "present":  # the page is open, nobody has touched anything
            return ""
        self._book = msg.get("log")
        if msg.get("by") != "clock":  # the page itself has stored a QSO: that is nobody who watches
            self._touched = time.time()
        if kind == "awake":  # somebody moves the mouse there
            return ""
        if (call, grid[:4]) != (s["call"], s["grid"]) and not s["enabled"]:
            self._put(call=call, grid=grid[:4])
            self._write()
            if self.is_fox():
                self._new_fox()
        try:
            return await getattr(self, "_do_" + str(kind))(value, user) or ""
        except (AttributeError, ValueError, TypeError, KeyError, StopIteration):
            log.info("ft command: %s", msg)
            return "invalid"

    async def _do_mode(self, value, user, stay=False):
        if value not in ftx.NAMES:
            return "invalid"
        await self._change(value, str(self.config["ft"].get("kinds", {}).get(value) or ftx.USUAL.get(value, "")))
        return "" if stay else await self._go(self.rig.state["band"])

    async def _do_length(self, value, user):
        """One of the kinds of FST4 and Q65: the length of the period, and for Q65 how far apart the tones are."""
        name = self.state["mode"]
        if value not in ftx.KINDS.get(name, ()):
            return "invalid"
        await self._change(name, value)
        self.config["ft"] = {**self.config["ft"], "kinds": {**self.config["ft"].get("kinds", {}), name: value}}
        self.config.save()

    async def _change(self, name, kind):
        if (name, kind) != (self.state["mode"], self.state["kind"]):
            await self._halt()
            on = self.state["on"]
            await self.receive(False)
            self._took = {}
            self._put(mode=name, kind=kind, role="normal", sign=None)
            self._shape()
            self._put(tx_hz=self._fit(self.state["tx_hz"]))
            self._write()
            if self._tasks:  # it would first wait for the end of a period of the old mode
                await end(self._tasks[0])
                self._tasks[0] = asyncio.ensure_future(self._periods())
            if on:
                await self.receive(True)

    async def _do_kind(self, value, user):
        """Only the mode: the frequency comes with the page, or from a spot that may be somewhere else, for example that of a DXpedition."""
        return await self._do_mode(value, user, True)

    async def _do_role(self, value, user):
        """normal, or somebody who works a DXpedition: hound, and super for one that sends SuperFox. fox: being the DXpedition."""
        s = self.state
        if value not in ("normal", "hound", "super", "fox") or value != "normal" and s["mode"] != "FT8":
            return "invalid"
        if value == "super" and not s["super"]:
            return "ft_super"
        if value != s["role"]:
            before = s["role"]
            await self._halt()
            self._forget()
            self._put(role=value, sign=None, fox=None, next=1 if value in ("hound", "super") else 6)
            if self.world:
                self.world.role, self.world.me = value, s["call"]
            if value == "fox":
                self._new_fox()
                self._put(even=True)
            if "fox" in (value, before) and (value == "normal" or self._usual()):
                word = await self._go(self.rig.state["band"])
                return "" if word == "ft_band" else word  # on this band the operator has to choose

    def _new_fox(self):
        self.fox = fox.Fox(self.state["call"], self.state["grid"], self.distance)
        if self.world:
            self.world.me = self.state["call"]
        self._show_fox()

    def _show_fox(self):
        if self.is_fox():
            self._put(fox=self.fox.show(self.state["fox_set"]["order"], self.rig.state["band"]))

    def _usual(self):
        """Is this one of the usual FT8 frequencies? A Fox has no business there."""
        return any(abs(self.rig.tx_freq() - khz * 1000) < fox.APARTNESS for khz in ftx.DIAL["FT8"].values())

    async def _do_fox(self, value, user):
        """The settings of the Fox."""
        new = {**self.state["fox_set"]}
        if "slots" in value:
            new["slots"] = max(1, min(fox.SLOTS, int(value["slots"])))
        if "max_db" in value:
            new["max_db"] = max(-30, min(30, int(value["max_db"])))
        if value.get("order") in fox.ORDERS:
            new["order"] = value["order"]
        if "auto" in value:
            new["auto"] = value["auto"] is True
        self._put(fox_set=new)
        self.config["ft"] = {**self.config["ft"], "fox": new}
        self.config.save()
        self._show_fox()

    async def _do_fox_want(self, value, user):
        self.fox.want(str(value))
        self._show_fox()

    async def _do_fox_drop(self, value, user):
        self.fox.drop(str(value))
        self._show_fox()

    async def _do_band(self, value, user):
        await self._halt()
        return await self._go(value)

    async def _go(self, band):
        """The usual frequency of this mode on this band, in the data mode of the radio."""
        khz = (fox.DIAL if self.is_fox() else ftx.DIAL[self.state["mode"]]).get(band)
        if not khz:
            return "ft_band"
        modes = self.rig.caps["modes"] if self.rig.caps else []
        word = await self.rig.command({"cmd": "freq", "value": round(khz * 1000)})
        wanted = next((m for m in ("PKTUSB", "USB") if m in modes), None)
        if not word and wanted and self.rig.state["mode"] != wanted:
            word = await self.rig.command({"cmd": "mode", "value": wanted, "stay": True})
        if not word:
            await self.rig.wide()
        return word

    async def _do_enable(self, value, user):
        if not value:
            self._put(enabled=False, robot="off")
            return ""
        if self.state["robot"] == "answer" and self.state["next"] == 6:
            return ""  # it is waiting for somebody who calls CQ; sending now would be a CQ of our own
        return await self._go_on_air(user)

    async def _do_robot(self, value, user):
        """Fully automatic: answer those who call CQ, or call CQ. Never remembered, and it ends like everything else when nobody is there any more."""
        s = self.state
        if value not in ("off", "answer", "cq") or value != "off" and s["role"] != "normal":
            return "invalid"
        if value == "off":
            self._put(robot="off", enabled=s["enabled"] and s["next"] != 6)  # a QSO that is going on is still finished
            return ""
        if not s["call"]:
            return "ft_call"
        word = self.sender.refusal(data=True)
        if word and word != "transmitting":
            return word
        self._same, self._avoid = ("", 0, 0), {}
        self._put(robot=value, user=user, note="")
        await self.receive(True)
        if value == "cq" and not s["enabled"]:
            return self._call_cq()
        self._band = self.rig.state["band"]
        if value == "answer":
            if s["next"] == 6:
                self._cut = True  # a CQ that is just being sent ends now
                self._put(enabled=False)
            self._robot([line for line in self.lines if not line["tx"] and line["mode"] == s["mode"] and time.time() - line["time"] / 1000 < 2 * self.mode.slot])  # who called a moment ago

    def _call_cq(self):
        self._forget()
        self._put(next=6)
        word = self._enable(self.state["user"])
        if word:
            self._put(robot="off", note=word)
        return word

    def _meant(self, line):
        """A CQ for everybody or for us. "CQ DX", "CQ NA" or "CQ JA" may be meant for others."""
        words = line["text"].upper().split()
        if len(words) < 3 or CALL.fullmatch(words[1].strip("<>")):
            return True
        word, ours, theirs = words[1], (country(self.state["call"]) or {}).get("cont"), (country(line["de"]) or {}).get("cont")
        if word == "DX":
            return bool(ours and theirs) and ours != theirs
        return word == ours if word in CONTINENTS else word in ("POTA", "SOTA", "WWFF", "BOTA", "IOTA", "QRP")

    def _robot(self, new):
        """After each period: is there something to do?"""
        s, now = self.state, time.time()
        if s["robot"] == "off" or s["enabled"] or self._closing:
            return
        word = self._allowed()
        if word:
            self._put(robot="off", note=word)
            return
        busy = lambda call: self._avoid.get(base(call), 0) > now
        to_us = [line for line in new if line["me"] and line["de"] and line["kind"] in ("grid", "report") and not busy(line["de"])]
        if s["robot"] == "cq" and not to_us:
            self._call_cq()
            return
        others = [line for line in new if line["kind"] == "cq" and base(line["de"]) != base(s["call"]) and not busy(line["de"]) and self._meant(line)
                  and not (self.done and self.done(s["user"], self._book, line["de"], line["band"], line["mode"]))]
        chosen = to_us[0] if to_us else max(others, key=lambda line: line["db"] or -30, default=None)
        if chosen:
            self._take(chosen)
            word = self._enable(s["user"]) if s["next"] != 6 else ""
            if word:
                self._put(robot="off", note=word)

    def _give_up(self, which):
        """The automatic operation has said this often enough."""
        s = self.state
        before, at, count = self._same
        self._same = (s["his"], which, count + 1 if (before, at) == (s["his"], which) else 1)
        if s["robot"] == "off" or which > 3 or self._same[2] < CALLS:
            return
        self._avoid[base(s["his"])] = time.time() + AVOID
        self._forget()
        self._finish()

    def _enable(self, user):
        s = self.state
        if not s["call"]:
            return "ft_call"
        word = self.sender.refusal(data=True)
        if word and word != "transmitting":
            return word
        if self.is_fox():
            if self._usual():
                return "ft_fox_place"
        elif not s["texts"][s["next"] - 1]:
            return "ft_his"
        limit = self.config["tx"]["seconds"]
        if limit and self.mode.length >= limit:
            return "ft_long"
        self._band, self._closing = self.rig.state["band"], False
        self._put(enabled=True, user=user, note="")
        return ""

    async def _go_on_air(self, user):
        word = self._enable(user)
        if not word:
            await self.receive(True)
        return word

    async def _do_halt(self, value, user):
        await self._halt()

    async def _do_cq(self, value, user):
        if self.hunting():
            return "ft_hound"  # there only the Fox calls CQ
        if self.is_fox():
            return await self._go_on_air(user)  # he does so by himself whenever a signal is free
        self._forget()
        self._put(next=6, robot="off" if self.state["robot"] == "answer" else self.state["robot"])  # whoever presses this wants to call himself
        return await self._go_on_air(user)

    async def _do_pick(self, value, user):
        """Double click on a line."""
        if self.is_fox():
            return "invalid"
        line = next(line for line in self.lines if line["id"] == value)
        if line["tx"] or not line["de"] or base(line["de"]) == base(self.state["call"]):
            return ""
        self._put(user=user)
        self._take(line)
        return "" if self.state["next"] == 6 else await self._go_on_air(user)  # after a 73 there is nothing left to say

    async def _do_next(self, value, user):
        self._closing = False
        number = int(value) if 1 <= int(value) <= 6 else 6
        self._put(next=number if self.state["role"] == "normal" else 3 if number == 3 else 1)  # a Hound has nothing else to say

    async def _do_now(self, value, user):
        await self._do_next(value, user)
        if self.state["next"] == 6 and self.state["robot"] == "answer":
            self._put(robot="off")
        return await self._go_on_air(user)

    async def _do_his(self, value, user):
        call = re.sub(r"\s", "", str(value)).upper()[:12]
        if call and not CALL.fullmatch(call):
            return "call"
        if call != self.state["his"]:
            self._forget()
            self._put(his=call, enabled=False, robot="off", next=1 if call else 6, his_grid=self._heard_grid(call))
            self._write()
            self._look_up(user)

    async def _do_his_grid(self, value, user):
        grid = str(value).strip().upper()[:6]
        self._put(his_grid=grid if GRID.match(grid) else "")

    async def _do_his_name(self, value, user):
        self._put(his_name=" ".join(str(value).split())[:60])

    def _heard_grid(self, call):
        """Whoever answers with a report does not tell his locator, but perhaps he has done so before."""
        return next((line["grid"] for line in reversed(self.lines) if call and line["de"] == call and line["grid"]), "")

    def _look_up(self, user):
        call = self.state["his"]
        if self._asking and not self._asking.done():
            self._asking.cancel()
        if self.who_is and call and user:
            self._asking = asyncio.ensure_future(self._ask_who(user, call))

    async def _ask_who(self, user, call):
        try:
            found = await self.who_is(user, self._book, call)
        except Exception as err:  # it is only a help
            log.info("name of the station: %s", err)
            return
        s, ask = self.state, self.state["ask"]
        if s["his"] == call:
            self._put(his_name=s["his_name"] or found.get("name", ""), his_grid=self._better(s["his_grid"], found.get("locator", "")))
        if ask and ask["call"] == call:  # that took longer than the QSO
            self._put(ask={**ask, "name": ask.get("name") or found.get("name", ""), "locator": self._better(ask["locator"], found.get("locator", ""))})
            self._keep(self.state["ask"])

    @staticmethod
    def _better(heard, known):
        """What was heard counts; the other one is taken if nothing was heard, or if it only tells the same place more exactly."""
        return known if not heard or known[:4].upper() == heard[:4].upper() and len(known) > len(heard) else heard

    async def _do_report(self, value, user):
        self._put(report="%+03d" % max(-30, min(30, int(value))))
        self._write()

    async def _do_text(self, value, user):
        """Own words for the last two messages."""
        number, text = int(value["number"]), " ".join(str(value["text"]).upper().split())[:37]
        if number not in (5, 6):
            return "invalid"
        if text and not await self._tones_for(text):
            return "ft_text"
        self._texts[number] = text
        self._write()

    async def _do_tx_hz(self, value, user):
        self._put(tx_hz=self._fit(int(value)))

    def _fit(self, hertz):
        """Inside the sound, also with its highest tone."""
        return max(200, min(2900, 3000 - self._wide(), hertz)) if self.mode.slow else max(200, min(2900, hertz))

    async def _do_rx_hz(self, value, user):
        self._put(rx_hz=max(200, min(2900, int(value))))

    async def _do_even(self, value, user):
        self._put(even=bool(value))

    async def _flag(self, name, value):
        self._put(**{name: value})
        self.config["ft"] = {**self.config["ft"], name: value}
        self.config.save()

    async def _do_hold(self, value, user):
        await self._flag("hold", bool(value))

    async def _do_auto(self, value, user):
        await self._flag("auto", bool(value))

    async def _do_first(self, value, user):
        await self._flag("first", bool(value))

    async def _do_autolog(self, value, user):
        await self._flag("autolog", bool(value))

    async def _do_level_auto(self, value, user):
        if value and not self.state["level_auto"]:
            self.level.adopt(self.state["gain"])
        await self._flag("level_auto", bool(value))

    async def _do_gain(self, value, user):
        await self._flag("gain", max(0.0, min(1.0, float(value))))

    async def measure(self):
        """The recording level, also for RTTY."""
        if self.state["capture"] is None:
            self._put(capture=60 if self.sim else await capture_level(self.sound.device))

    async def _do_capture(self, value, user):
        if self.sim:
            self._put(capture=int(value))
        else:
            self._put(capture=await capture_level(self.sound.device, max(0, min(100, int(value)))))

    def _louder(self, way):
        """For Auto-Level: the output of the sound card, 1 louder, -1 quieter."""
        self._mixing = asyncio.ensure_future(playback_step(self.sound.device, way))

    async def _do_log(self, value, user):
        """Someone wants to log now, or the question has been answered."""
        if value:
            if self.is_fox():
                return "invalid"  # goes by itself
            if not self.state["his"]:
                return "ft_his"
            self._asked = False
            self._ask(user)
        else:
            self._put(ask=None)
            self._keep(None)

    async def _do_asked(self, value, user):
        """This question has been answered. There may be another one already."""
        if self.state["ask"] and self.state["ask"]["id"] == value:
            self._put(ask=None)
            self._keep(None)

    async def _do_tune(self, value, user):
        if not value or self.state["tune"]:
            await self._halt()
            return ""
        if self._sending and not self._sending.done():
            return "transmitting"
        word = self.sender.refusal(data=True)
        if word:
            return word
        self._cut = False
        self._sending = asyncio.ensure_future(self._carrier(user))

    # -- receiving ------------------------------------------------------------

    async def receive(self, on):
        if on == self.state["on"]:
            return
        if on:
            self._buffer, self._end, self._idle = array.array("h"), 0.0, time.time()
            self._folder = tempfile.mkdtemp(prefix="easyrig-ft-")
            if self.sim:
                self.sound.scene = self.world.scene
                self.world.mode = self.mode
                self.world.sounds.clear()
                self._put(capture=self.state["capture"] if self.state["capture"] is not None else 60)
            else:
                self._put(capture=await capture_level(self.sound.device))
            self._put(on=True, note="")
            self._tasks.append(asyncio.ensure_future(self._listen()))
        else:
            self._put(on=False, enabled=False, robot="off")
            task = self._tasks.pop() if len(self._tasks) > 1 else None
            await end(*filter(None, [task, self._decoding, self._wider]))
            self._decoding = self._wider = None
            if self.world and self.sound.scene == self.world.scene:
                self.sound.scene = None
            shutil.rmtree(self._folder, True)

    async def _listen(self):
        queue, mode = self.sound.listen(), self.mode
        change, per_second = ftx.resampler(mode), ftx.WORK * mode.stretch
        try:
            while True:
                channels, data = await queue.get()
                samples = array.array("h", data)
                if channels == 2:
                    samples = samples[self.rig.main_ear()::2]
                if not self.sim:  # invented messages need no decoder
                    self._buffer += change.feed(samples)
                    self._end = time.time()
                    if len(self._buffer) > (mode.slot + 6) * per_second:
                        del self._buffer[:int(3 * per_second)]
        finally:
            await self.sound.leave(queue)

    def _depth(self):
        """As thorough as this computer manages in time; while transmitting the answer has to be ready."""
        mode = self.mode
        room = mode.slot - mode.listen + 1.0 if self.state["enabled"] else mode.slot * 0.75
        return next((d for d in ((3,) if mode.name == "FST4" else (3, 2)) if self._took.get(d, 0) <= room), 1)

    async def _decode(self, start):
        s, mode = self.state, self.mode
        begun, depth, early = time.time(), self._depth(), 0.25 if mode.stretch == 2 else 0.0
        if self.sim:
            await asyncio.sleep(0.1)
            found = self.world.heard(start, mode)
            signed = ("3Y0QQ", "000000") if s["role"] == "super" and round(start / 15) % 2 == 0 else None
        else:
            per_second = ftx.WORK * mode.stretch
            # The buffer ends at self._end; a little later than that in truth, because sound cards deliver in pieces.
            first = len(self._buffer) - round((self._end - 0.05 - start + early) * per_second)
            piece = self._buffer[max(0, first):]
            if first < 0:
                piece = array.array("h", bytes(-2 * first)) + piece
            piece = piece[:int(mode.slot * per_second)]
            progress = {1: 1, 2: 1, 3: 3, 4: 4, 5: 5}.get(s["next"], 0) if s["his"] else 0
            # FST4 takes long over the whole band: while transmitting first the own place, so that the answer is ready in time, then the rest.
            near, where = mode.name == "FST4" and s["enabled"], s["rx_hz"] if s["his"] else s["tx_hz"]
            signed = None
            try:
                fox = asyncio.ensure_future(ftx.decode_fox(self._folder, piece, start)) if s["role"] == "super" else None
                try:
                    found = await ftx.decode(self._folder, piece, mode, early, (3 if mode.slot >= 60 and self._took.get("near", 0) < 7.5 else 1) if near else depth, where if near else s["rx_hz"], s["call"], s["grid"], s["his"], s["his_grid"], progress, near)
                finally:
                    more, signed = [], None
                    if fox:
                        got = (await asyncio.gather(fox, return_exceptions=True))[0]
                        if isinstance(got, BaseException):
                            log.warning("SuperFox: %s", got or "too slow")
                        else:
                            more, signed = got
                found = more + found
            except (asyncio.TimeoutError, OSError) as err:
                log.warning("decoder: %s", str(err) or "too slow")
                self._took[depth] = 99
                return
            took = time.time() - begun
            if near:
                self._took["near"] = max(took, self._took.get("near", 0))
            else:
                self._took[depth] = took if depth not in self._took else 0.6 * self._took[depth] + 0.4 * took
        band = band_of(self.rig.state["freq"])
        if signed:
            self._check(*signed, start)
        # The callsign of a Fox comes as a short code that only those can read who have heard it before.
        fill = (lambda text: text.replace(" ... ", " %s " % s["his"])) if self.hunting() and s["his"] else lambda text: text
        new = [self._line(start, fill(text), band, db=g["db"], dt=g["dt"], hz=g["hz"]) for g in found for text in pieces(g["text"])]
        if new:
            late = sorted(g["dt"] for g in found)[len(found) // 2]
            self._put(late=late)  # many stations far off: our own clock is wrong
        self._show(new)
        self._follow(new)
        if not self.sim and near:
            self._wider = asyncio.ensure_future(self._rest(start, mode, piece, early, band, {line["text"] for line in new}))

    async def _rest(self, start, mode, piece, early, band, known):
        """What else there was on the band."""
        folder = Path(self._folder) / "rest"
        folder.mkdir(exist_ok=True)
        try:
            found = await ftx.decode(folder, piece, mode, early, 1, 1600, self.state["call"], self.state["grid"])
        except (asyncio.TimeoutError, OSError) as err:
            log.warning("decoder: %s", str(err) or "too slow")
            return
        new = [self._line(start, g["text"], band, db=g["db"], dt=g["dt"], hz=g["hz"]) for g in found if g["text"] not in known]
        self._show(new)
        self._follow([line for line in new if line["me"]])

    def _check(self, call, code, start):
        """Is this SuperFox genuine? The Northern California DX Foundation gives out the signatures, its server knows them."""
        if code == "000000":
            self._put(sign={"call": call, "word": "none"})
        elif not self._proof or self._proof.done():
            self._proof = asyncio.ensure_future(self._prove(call, code, start))

    async def _prove(self, call, code, start):
        url, word = "https://www.9dx.cc/check/%s/%s/%s.text" % (call.replace("/", "%2F"), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)), code), "unknown"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8), trust_env=True) as http, http.get(yarl.URL(url, encoded=True)) as answer:
                text = (await answer.content.read(1024)).decode("ascii", "replace").strip() if answer.status == 200 else ""
                word = "good" if text.endswith(" VERIFIED") else "bad" if text.endswith(" INVALID") else "unknown"
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            log.info("signature: %s", err)
        self._put(sign={"call": call, "word": word})

    def _line(self, start, text, band, db=None, dt=None, hz=0, tx=False):
        what = understand(text)
        self._number += 1
        land = country(what["de"]) if what["de"] else None
        mine = base(self.state["call"])
        return {"id": self._number, "time": int(start * 1000), "db": db, "dt": dt, "hz": hz, "text": text, "tx": tx, "band": band, "mode": self.state["mode"], **what,
                "me": bool(mine) and not tx and base(what["to"]) == mine, "country": land["name"] if land else "", "code": land["code"] if land else ""}

    def _show(self, new):
        self.lines = (self.lines + new)[-KEEP:]
        self.fresh += new
        if new:
            self.changed.set()

    # -- the course of a QSO ----------------------------------------------------

    def _forget(self):
        self._closing = self._asked = False
        self._began = 0.0
        self._put(his="", his_grid="", his_name="", report="", got="", note="")
        self._write()

    def _write(self):
        """The six messages."""
        s = self.state
        me, his, report = s["call"], s["his"], s["report"] or "-10"
        first, grid = me, s["grid"]
        if s["mode"] in ("JT9", "JT65"):  # a call like OE4JHW/P only fits where nothing else is said, otherwise the plain one is sent
            his, me, grid = base(his), base(me), "" if "/" in me else grid
        texts = ["%s %s %s" % (his, first, grid), "%s %s %s" % (his, me, report), "%s %s R%s" % (his, me, report), "%s %s %s" % (his, me, "RRR" if s["mode"] in ("JT9", "JT65") else "RR73"), "%s %s 73" % (his, me)]
        texts = [" ".join(t.split()) if his and me else "" for t in texts] + [("CQ %s %s" % (first, grid)).strip() if first else ""]
        for number, text in self._texts.items():
            if text and (number == 6 or his):
                texts[number - 1] = text
        self._put(texts=texts)

    def _free(self, *but):
        """A place where nobody else has been heard calling in the last minutes, for a Hound above the Fox. but: not there either."""
        low, since, taken = 1000 if self.state["role"] == "hound" else 300, time.time() - max(90, 3 * self.mode.slot), list(but)
        for line in self.lines:
            if not line["tx"] and line["time"] / 1000 > since and (int(line["time"] / 1000 / self.mode.slot + 0.01) % 2 == 0) == self.state["even"]:
                taken.append(line["hz"])
        places, apart = [hz for hz in range(low, max(low + 10, min(2701, 2950 - self._wide())), 10)], max(60, self._wide() + 10)
        random.shuffle(places)
        return max(places, key=lambda hz: min([apart, *(abs(hz - t) for t in taken)]))

    def _take(self, line):
        """Work the station of this line."""
        s = self.state
        if base(line["de"]) != base(s["his"]):
            self._forget()
        number = int(line["time"] / 1000 / self.mode.slot + 0.01)
        self._put(his=line["de"], his_grid=line["grid"] or s["his_grid"] or self._heard_grid(line["de"]), report="%+03d" % max(-30, min(30, line["db"] or 0)), rx_hz=line["hz"], even=number % 2 == 1,
                  tx_hz=s["tx_hz"] if s["hold"] or self.hunting() else self._fit(line["hz"]), note="")
        if self.hunting() and not (s["hold"] and s["tx_hz"] >= 1000):
            self._put(tx_hz=self._free())
        self._closing = False
        if line["me"]:
            self._answer(line)
        else:
            self._put(next=1)
        self._write()
        if not s["his_name"]:
            self._look_up(s["user"])

    def _answer(self, line):
        """What comes next after a message to us."""
        kind = line["kind"]
        if self.hunting():
            if kind == "report":
                if self.state["next"] != 3:
                    self._tries = 0
                self._fox_hz = line["hz"]
                self._put(next=3, got=line["report"])
            elif kind == "rr73":
                self._ask(self.state["user"])
                self._put(enabled=False, next=1)
            return
        if kind == "grid":
            self._put(next=2)
        elif kind == "report":
            self._put(next=3, got=line["report"])
        elif kind == "roger":
            self._closing = False
            self._put(next=4, got=line["report"])
        elif kind == "rr73":
            self._ask(self.state["user"])
            self._put(next=5)
        elif kind == "73":
            self._ask(self.state["user"])
            self._finish()

    def _follow(self, new):
        s = self.state
        if self.is_fox():
            for line in new:
                if line["me"] and line["de"]:
                    self.fox.hear(line)
            self._show_fox()
            return
        if not s["auto"] and s["role"] == "normal" and s["robot"] == "off":
            return
        his = base(s["his"])
        ours = [line for line in new if line["me"]]
        answer = next((line for line in ours if his and base(line["de"]) == his), None)
        if answer:
            if s["enabled"] or self._closing:
                self._put(rx_hz=answer["hz"], note="" if s["note"] == "ft_busy" else s["note"])
                self._answer(answer)
                self._write()
        elif self.hunting():
            return  # the Fox works others all the time
        elif s["enabled"] and s["next"] == 6 and (s["first"] or s["robot"] != "off") and any(line["kind"] in ("grid", "report", "roger") for line in ours):  # a late 73 is no call
            self._take(next(line for line in ours if line["kind"] in ("grid", "report", "roger")))
        elif s["enabled"] and s["next"] in (1, 2):
            line = next((line for line in new if his and base(line["de"]) == his), None)
            if line and line["to"] and s["robot"] != "off":
                self._put(enabled=False, note="")  # works somebody else: there are others to call
            elif line and line["to"]:
                # Go on calling, he may be next. But not where the one he works just now may be transmitting.
                aside = not s["hold"] and abs(s["tx_hz"] - line["hz"]) < max(60, self._wide())
                self._put(note="ft_busy", tx_hz=self._free(line["hz"]) if aside else s["tx_hz"])
            elif line and s["note"] == "ft_busy":
                self._put(note="")  # he is free again
        self._robot(new)

    def _finish(self):
        self._closing = False
        self._put(enabled=False, next=6)
        if self.state["robot"] == "cq":
            self._call_cq()

    def _ask(self, user):
        """The QSO is complete: the page asks whether it shall be logged."""
        s = self.state
        if self._asked:
            return
        self._asked = True
        self._avoid[base(s["his"])] = time.time() + 3600
        if s["ask"] and (s["robot"] != "off" or s["autolog"]) and self.keep:  # the page has not stored the last one: it must not get lost
            old = s["ask"]
            self._unkept.append((old["user"], self._book, {k: old.get(k, "") for k in ("call", "locator", "name", "mode", "freq", "rst_sent", "rst_rcvd", "began")}))
            self._storing = asyncio.ensure_future(self._store())
        self._number += 1
        self._put(ask={"id": self._number, "call": s["his"], "locator": s["his_grid"], "name": s["his_name"], "mode": s["mode"], "freq": self.rig.tx_freq() + s["tx_hz"], "band": band_of(self.rig.tx_freq()),
                       "rst_sent": s["report"], "rst_rcvd": s["got"], "began": int(self._began or time.time()), "user": user})
        self._keep(self.state["ask"])

    # -- sending ------------------------------------------------------------------

    def cut(self):
        """tx.py has ended the transmission."""
        self._cut = True
        self._put(enabled=False, robot="off")

    def open_for(self, user):
        """A QSO of this user is not in the logbook yet."""
        return bool(self.state["ask"] and self.state["user"] == user or any(who == user for who, _, _ in self._unkept))

    async def silence(self, forget=False):
        """The one this belongs to begins or ends the test mode. forget: what was invented must not end in the real logbook."""
        await self._halt()
        if forget:
            self._unkept[:] = [entry for entry in self._unkept if entry[0] != self.state["user"]]
            self._asked = False
            self._put(ask=None)
            self._keep(None)

    async def _halt(self):
        self._put(enabled=False, robot="off")
        self._cut = True
        if self._sending and not self._sending.done():
            await self.sender.release(self)
            await asyncio.wait({self._sending}, timeout=3)

    async def _tones_for(self, text):
        key = (self.mode.name if self.mode.slow or self.mode.name == "FT8" else "FT4", text)
        if key not in self._tones:
            tones = None
            if self.sim:
                tones = fake_tones(text, self.mode)
            else:
                mine = self.state["call"]
                # A call with a prefix does not fit into every message; in brackets it is sent as a short code.
                forms = [text] + ([text.replace(mine, "<%s>" % mine)] if "/" in mine else []) + ([text.rsplit(" ", 1)[0]] if "/" in mine and text.startswith("CQ ") else [])
                for form in forms:
                    tones = tones or await ftx.tones_of(form, self.mode)
            if len(self._tones) > 60:
                self._tones.clear()
            self._tones[key] = tones
        return self._tones[key]

    def _allowed(self):
        """Why sending ends without anybody having touched a button."""
        s = self.state
        if self.rig.state["band"] != self._band:
            return "ft_moved"
        if time.time() - self._touched > self.mode.watch:
            return "ft_watch"
        if not self.present(s["user"]):
            return "ft_alone"
        if self.is_fox() and self._usual():
            return "ft_fox_place"
        return ""

    async def _periods(self):
        while True:
            slot = self.mode.slot
            number = int(time.time() // slot)
            start = number * slot
            try:
                await self._period(number, start)
            except asyncio.CancelledError:
                raise
            except Exception:  # whatever one period brings, the next one comes
                log.exception("period")
            await asyncio.sleep(max(0.01, start + slot - time.time()))

    async def _period(self, number, start):
        s, mode = self.state, self.mode
        if s["enabled"] and (number % 2 == 0) == s["even"]:
            # The answer to what has just been decoded may still begin a little late.
            if self._decoding and not self._decoding.done():
                await asyncio.wait({self._decoding}, timeout=max(0.01, start + self._latest() - time.time()))
            if self._closing:
                self._finish()  # they have not asked again
            if s["robot"] == "answer" and s["next"] == 6:
                self._put(enabled=False)  # never a CQ of our own
            if s["enabled"] and time.time() < start + self._latest() + 0.3 and not (self._sending and not self._sending.done()):
                self._cut = False
                self._sending = asyncio.ensure_future(self._transmit(start))
                return
        if not s["on"]:
            return
        await asyncio.sleep(max(0, start + mode.listen - time.time()))
        if s["on"] and self.mode is mode and not s["sending"]:
            if self._decoding and not self._decoding.done():
                await asyncio.wait({self._decoding}, timeout=1)
            self._decoding = asyncio.ensure_future(self._decode(start))

    def _latest(self):
        mode = self.mode
        return min(4.0 if mode.slot >= 60 else 2.0, mode.slot - mode.length - 0.15)

    async def _transmit(self, start):
        if self.is_fox():
            await self._transmit_fox(start)
            return
        s, mode, text = self.state, self.mode, self.state["texts"][self.state["next"] - 1]
        word = self._allowed()
        tones = await self._tones_for(text) if text and not word else None
        if not tones:
            self._put(enabled=False, robot="off", note=word or "ft_text")
            return
        which, hertz = s["next"], s["tx_hz"]
        if s["role"] == "hound" and which == 3:  # on the frequency of the Fox; from the third time on beside it, others may be there, too
            hertz = self._fox_hz if self._tries < 2 else self._fox_hz + (300 if self._fox_hz <= 600 else -300)
            self._tries += 1
        samples = await asyncio.get_running_loop().run_in_executor(None, ftx.sound, tones, mode, hertz) if mode.slow else ftx.sound(tones, mode, hertz)
        word = await self.sender.press(self, s["user"], data=True)
        if word:
            self._put(enabled=False, robot="off", note=word)
            return
        if not self._began and which < 6:
            self._began = start
        self._put(sending=text)
        self._show([self._line(start, text, band_of(self.rig.tx_freq()), hz=hertz, tx=True)])
        try:
            whole = await self._play(self._in_time(samples, start))
        finally:
            await self.sender.release(self)
            self._put(sending="")
        if self.sim and whole:
            self.world.told(text, start, mode, hertz)
        if whole and s["next"] == which:
            self._sent(which)

    def _in_time(self, samples, start):
        lag = time.time() - start - self.mode.start
        if lag > 0 and self.mode.stretch == 1:
            return samples[int(lag * ftx.RATE):]  # what follows stays in time, the others read it anyway
        return array.array("h", bytes(2 * int(-lag * ftx.RATE))) + samples if lag < 0 else samples

    async def _transmit_fox(self, start):
        """Up to five signals at once, each weaker accordingly."""
        s, chosen, band = self.state, self.state["fox_set"], self.rig.state["band"]
        word = self._allowed()
        if word:
            self._put(enabled=False, note=word)
            return
        messages, tones = self.fox.compose(chosen["slots"], chosen["order"], chosen["max_db"], chosen["auto"], band), []
        for message in list(messages):
            one = await self._tones_for(message[0])
            if one:
                tones.append(one)
                continue
            log.info("cannot be sent: %s", message[0])
            messages.remove(message)
            for w in message[1]:  # a callsign that does not fit into any message
                self.fox.work = [other for other in self.fox.work if other is not w]
        if not messages:
            return self._show_fox()
        many = len(tones)
        samples = await asyncio.get_running_loop().run_in_executor(None, together, tones, self.mode)
        word = await self.sender.press(self, s["user"], data=True)
        if word:
            self._put(enabled=False, note=word)
            return
        self._put(sending=" + ".join(text for text, _ in messages))
        self._show([self._line(start, text, band_of(self.rig.tx_freq()), hz=fox.LOW + fox.APART * i, tx=True) for i, (whole, _) in enumerate(messages) for text in pieces(whole)])
        self._show_fox()
        try:
            whole = await self._play(self._in_time(samples, start), steady=many == 1)
        finally:
            await self.sender.release(self)
            self._put(sending="")
        if whole:
            for w in self.fox.sent(messages, band):
                self._unkept.append((s["user"], self._book, {"call": w["call"], "locator": w["grid"], "mode": s["mode"], "freq": self.rig.tx_freq() + w["hz"], "rst_sent": w["sent"], "rst_rcvd": w["got"], "began": int(w["began"])}))
            if self.sim:
                for text, _ in messages:
                    for one in pieces(text):
                        self.world.told(one, start, self.mode, fox.LOW)
            await self._store()
        self._show_fox()

    async def _store(self):
        """Into the log. What cannot be written stays here and is tried again after the next transmission."""
        while self._unkept and self.keep:
            try:
                await self.keep(*self._unkept[0])
            except Exception:
                log.exception("QSO not in the log: %s", self._unkept[0][2])
                self._put(note="ft_fox_log")
                return
            self._unkept.pop(0)
        if self.state["note"] == "ft_fox_log":
            self._put(note="")

    def _sent(self, which):
        if which == 4:
            self._ask(self.state["user"])
            self._closing = True  # one more period: they may not have read it
        elif which == 5:
            self._finish()
        elif which < 4:
            self._give_up(which)

    async def _play(self, samples, steady=True):
        """Pass the sound on in time. False if it has been cut off."""
        loop = asyncio.get_running_loop()
        begun, sent, auto, last = loop.time(), 0, self.level.active(), None
        if auto:
            self.level.begin("ft", steady)
        while sent < len(samples):
            if self._cut:
                break
            gain = self.level.value() if auto and self.state["level_auto"] else self.state["gain"]
            self.sender.audio(self, scaled(samples[sent:sent + CHUNK], gain if last is None else last, gain))
            last = gain
            sent += CHUNK
            # A quarter of a second ahead, so that a short hiccup of this computer is not heard.
            await asyncio.sleep(max(0, begun + sent / ftx.RATE - 0.25 - loop.time()))
        if auto and self.state["level_auto"]:
            self.level.end()
        if not self._cut:
            await asyncio.sleep(max(0, begun + len(samples) / ftx.RATE + 0.15 - loop.time()))
        return not self._cut

    async def _carrier(self, user):
        """A steady tone for tuning, ten seconds at most."""
        word = await self.sender.press(self, user, data=True)
        if word:
            self._put(note=word)
            return
        self._put(tune=True, note="")
        step = 2 * math.pi * self.state["tx_hz"] / ftx.RATE
        try:
            await self._play(array.array("h", [int(32000 * math.sin(step * i)) for i in range(10 * ftx.RATE)]))
        finally:
            await self.sender.release(self)
            self._put(tune=False)


def together(tones, mode):
    """The signals of the Fox side by side. Together they never get louder than one alone."""
    sounds = [ftx.sound(one, mode, fox.LOW + fox.APART * i) for i, one in enumerate(tones)]
    return sounds[0] if len(sounds) == 1 else array.array("h", [sum(values) // len(sounds) for values in zip(*sounds)])


# -- level of the sound card ------------------------------------------------------

def mixer(device):
    """Asks amixer about this sound card; None if that is not possible."""
    m = re.search(r"CARD=([^,]+)", device or "")
    if not m or not shutil.which("amixer"):
        return None

    async def ask(*args):
        proc = await asyncio.create_subprocess_exec("amixer", "-c", m.group(1), *args, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            return (await asyncio.wait_for(proc.communicate(), 5))[0].decode(errors="replace")
        except asyncio.TimeoutError:
            log.warning("amixer does not answer")
            return ""
        finally:
            await gone(proc)
    return ask


async def capture_level(device, value=None):
    """Read or set the recording level in percent; None if this sound card has none."""
    ask = mixer(device)
    if not ask:
        return None
    name, level = find_capture(await ask("scontents"))
    if name is None or value is None:
        return level
    return find_capture(await ask("sset", name, "capture", "%d%%" % value))[1]


async def playback_step(device, way):
    """Makes the output of the sound card louder (1) or quieter (-1) by 6 dB, and switches it on."""
    ask = mixer(device)
    name, decibels = find_playback(await ask("scontents")) if ask else (None, False)
    if name:
        found = await ask("sset", name, "playback", ("6dB" if decibels else "15%") + ("+" if way > 0 else "-"), *(("unmute",) if way > 0 else ()))
        log.info("output of the sound card: %s", " ".join(found.split())[-120:])


def find_playback(text):
    """The first control that can set the output, and whether it knows decibels."""
    for part in re.split(r"(?m)^(?=Simple mixer control )", text):
        name, level = re.match(r"Simple mixer control ('[^']+',\d+)", part), re.search(r"Playback[^\n\[]*\[\d+%\]( \[-?[\d.]+dB\])?", part)
        if name and level and re.search(r"Capabilities:.*\b(pvolume|volume)", part):
            return name.group(1), bool(level.group(1))
    return None, False


def find_capture(text):
    """The first control that can set the recording level."""
    for part in re.split(r"(?m)^(?=Simple mixer control )", text):
        name, level = re.match(r"Simple mixer control ('[^']+',\d+)", part), re.search(r"Capture[^\n\[]*\[(\d+)%\]", part)
        if name and level and re.search(r"Capabilities:.*\bcvolume", part):
            return name.group(1), int(level.group(1))
    return None, None


# -- an invented band for the simulation ---------------------------------------------

def fake_tones(text, mode):
    """Looks like the real thing in the waterfall, but means nothing."""
    rnd = random.Random(text)
    if mode.slow:
        data = [rnd.randrange(mode.kinds) for _ in range(mode.count)]
        return [0 if c == "1" else tone for c, tone in zip(ftx.SYNC65, data)] if mode.name == "JT65" else [0 if i % 8 == 0 else tone for i, tone in enumerate(data)]
    if mode.name == "FT8":
        sync, data = [3, 1, 4, 0, 6, 5, 2], [rnd.randrange(8) for _ in range(58)]
        return sync + data[:29] + sync + data[29:] + sync
    data = [rnd.randrange(4) for _ in range(87)]
    return [0, 0, 1, 3, 2, *data[:29], 1, 0, 2, 3, *data[29:58], 2, 3, 1, 0, *data[58:], 3, 2, 0, 1, 0]


class World:
    """Stations that do not exist. They call CQ, work each other and answer whoever calls them."""

    PLACES = (("F5", "JN18"), ("SP9", "KO00"), ("LA3", "JO59"), ("JA5", "PM74"), ("UR6", "KN78"), ("EA4", "IN80"), ("PA3", "JO22"), ("G4", "IO91"), ("I2", "JN45"),
              ("ZS2", "KF26"), ("DJ2", "JO31"), ("K9", "EN52"), ("VK7", "QE37"), ("OK6", "JN79"), ("PY2", "GG66"), ("OH4", "KP32"), ("EI6", "IO63"), ("SV3", "KM18"))

    def __init__(self):
        self.rnd, self.mode, self.waiting, self.sounds = random.Random(), ftx.MODES["FT8"], {}, {}
        self.gone = set()  # who has worked us as the Fox
        self.role, self.fox = "normal", {"call": "3Y0QQ", "grid": "CD53", "hz": 512, "odd": 0, "db": -11}  # there is no such expedition
        self.me = ""
        self.stations = []
        for at, (prefix, grid) in enumerate(self.PLACES):
            letters = "Q" + "".join(self.rnd.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(2))
            self.stations.append({"call": prefix + letters, "grid": grid, "hz": 330 + at * 137 + self.rnd.randrange(60), "odd": at % 2, "db": self.rnd.randrange(-20, 6)})

    def _fox(self, number):
        """What the Fox sends: his answer to us, or to those who do not exist either."""
        told = self.waiting.get((self.fox["call"], number))
        if told:
            return told
        rnd = random.Random("fox %d" % number)
        one, two = (rnd.choice([s for s in self.stations if s["odd"]])["call"] for _ in range(2))
        return "CQ 3Y0QQ CD53" if rnd.random() < 0.6 or one == two else "%s RR73; %s <3Y0QQ> %+03d" % (one, two, rnd.randrange(-20, -4))

    def _say(self, station, number):
        """What this station sends in this period, always the same when asked again."""
        told = self.waiting.get((station["call"], number))
        if told:
            return told
        rnd = random.Random("%s %d" % (station["call"], number // 8))
        if rnd.random() < 0.55:
            return "CQ %s %s" % (station["call"], station["grid"])
        if rnd.random() < 0.35:
            return ""
        other = rnd.choice([s for s in self.stations if s["odd"] != station["odd"]])
        step = number // 2 % 4
        return "%s %s %s" % (other["call"], station["call"], (station["grid"], "%+03d" % other["db"], "R%+03d" % other["db"], "RR73")[step])

    def _hounds(self, number):
        """They call us as the Fox, and answer when it is their turn."""
        for i, station in enumerate(self.stations):
            told = self.waiting.get((station["call"], number))
            if number % 2 and (told or random.Random("%s %d" % (station["call"], number // 24)).random() < 0.5 and station["call"] not in self.gone):
                yield {**station, "hz": max(1010, station["hz"])}, told or "%s %s %s" % (self.me, station["call"], station["grid"])

    def on_air(self, number):
        if self.role == "fox":
            yield from self._hounds(number)
            return
        if self.role != "normal":
            if number % 2 == 0:
                yield ({**self.fox, "hz": 750} if self.role == "super" else self.fox), self._fox(number)
            for station in self.stations:
                if number % 2 and station["odd"] and self.rnd.random() < 0.8:
                    yield {**station, "hz": max(1010, station["hz"])}, "3Y0QQ %s %s" % (station["call"], station["grid"])
            return
        for station in self.stations:
            if number % 2 == station["odd"]:
                text = self._say(station, number)
                if text:
                    yield station, text

    def heard(self, start, mode):
        number = round(start / mode.slot)
        return [{"db": max(-24, s["db"] + random.randrange(-2, 3)), "dt": round(random.uniform(-0.1, 0.4), 1), "hz": s["hz"], "text": text} for s, text in self.on_air(number)]

    def told(self, text, start, mode, hertz):
        """Somebody hears us and answers in the next period."""
        what, number = understand(text), round(start / mode.slot) + 1
        for key in [k for k in self.waiting if k[1] < number - 6]:
            del self.waiting[key]
        if self.role == "fox":
            station = next((s for s in self.stations if s["call"] == what["to"]), None)
            if station and what["kind"] == "report" and random.random() < 0.8:
                self.waiting[(station["call"], number)] = "%s %s R%+03d" % (self.me, station["call"], random.randrange(-18, 2))
            elif station and what["kind"] == "rr73":
                self.gone.add(station["call"])
            return
        if self.role != "normal":
            if what["to"] == self.fox["call"] and random.random() < 0.6:  # not every call is heard in the crowd
                other = random.choice([s for s in self.stations if s["odd"]])["call"]
                self.waiting[(self.fox["call"], number)] = "%s RR73; %s <3Y0QQ> %+03d" % ((other, what["de"], random.randrange(-20, -4)) if what["kind"] == "grid" else (what["de"], other, -12))
            return
        if what["kind"] == "cq":
            choice = [s for s in self.stations if s["odd"] == number % 2]
            station = random.choice(choice) if choice and random.random() < 0.7 else None
            answer = station and "%s %s %s" % (what["de"], station["call"], station["grid"])
        else:
            station = next((s for s in self.stations if s["call"] == what["to"]), None)
            report = "%+03d" % random.randrange(-18, 2)
            answer = station and {"grid": "%s %s %s" % (what["de"], what["to"], report), "report": "%s %s R%s" % (what["de"], what["to"], report),
                                  "roger": "%s %s RR73" % (what["de"], what["to"]), "rr73": "%s %s 73" % (what["de"], what["to"])}.get(what["kind"])
        if answer:
            self.waiting[(station["call"], number)] = answer

    def scene(self, begin, count):
        """The sound of the band from this moment on, for the waterfall."""
        mode, out = self.mode, array.array("h")
        while len(out) < count:
            now = begin + len(out) / ftx.RATE
            number = int(now // mode.slot)
            if number not in self.sounds:
                for old in [n for n in self.sounds if n < number - 1]:
                    del self.sounds[old]
                self.sounds[number] = self._mix(number)
            sound = self.sounds[number]
            at = int((now - number * mode.slot) * ftx.RATE)
            piece = sound[at:at + count - len(out)]
            out += piece if len(piece) else array.array("h", bytes(2))
        return out

    def _mix(self, number):
        mode = self.mode
        total, at = int(mode.slot * ftx.RATE), int(mode.start * ftx.RATE)
        rnd = random.Random(number)
        noise = [rnd.gauss(0, 260) for _ in range(4001)]
        parts = [(10 ** (s["db"] / 20) * 0.05, ftx.sound(fake_tones(text, mode), mode, s["hz"])) for s, text in list(self.on_air(number))[:3 if mode.slow else 8]]
        out = [noise[i * 7919 % 4001] for i in range(total)]
        for gain, sound in parts:
            stop = min(total, at + len(sound))
            out[at:stop] = [a + gain * b for a, b in zip(out[at:stop], sound)]
        return array.array("h", [int(max(-32000, min(32000, v))) for v in out])
