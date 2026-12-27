"""Winlink for one user: his mailbox, and the connection that carries the mail.

Pat is started for a connection and ended after it. It listens on this computer only and
tells about the progress on a WebSocket.
"""

import asyncio
import json
import logging
import os
import re
import secrets
import shutil
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import aiohttp

from . import mailbox, pat
from .mailbox import MailError, Mailbox, Message, compose
from .tasks import end

log = logging.getLogger("easyrig.winlink")
CMS = "cms.winlink.org:8772"
SILENCE = 180  # seconds without a sign of life, then the connection is ended
MOST_FILES = 5_000_000  # bytes, far more than Winlink takes
IDLE = {"phase": "idle", "modem": "", "since": 0, "now": None, "sent": 0, "received": 0, "ask": None, "log": [], "error": "", "detail": "", "seq": 0}
MODEMS = ("telnet",)


def check_modems(raw):
    return {"telnet": {"enabled": bool((raw.get("telnet") or {}).get("enabled"))}}


def base_call(call):
    """OE4JHW/P writes from the mailbox of OE4JHW."""
    parts = [p for p in str(call).upper().split("/") if re.search(r"\d", p) and re.search(r"[A-Z]", p)]
    return max(parts, key=len) if parts else ""


class Winlink:
    def __init__(self, config, main, sim, changed):
        self.config, self.main, self.sim, self.changed = config, main, sim, changed
        self.home = Path(config.dir) / "winlink"
        self.state = dict(IDLE)
        self._task = self._box = self._http = None
        self._base, self._answers, self._late = "", {}, None

    # -- account and mailbox ------------------------------------------------

    @property
    def call(self):
        return self.config["winlink"]["call"] or base_call(self.config["station"]["call"])

    def box(self):
        path = self.home / "mail" / (self.call or "none").replace("/", "_")
        folders = self.config["winlink"]["folders"]
        if not self._box or self._box.path != path:
            self._box = Mailbox(path, folders)
        return self._box

    def modems(self):
        """What the page offers. The simulation has an additional one without the internet."""
        return (["sim"] if self.sim else []) + [m for m in MODEMS if self.main["modems"][m]["enabled"]]

    def info(self, since=0):
        mine = self.config["winlink"]
        return {"call": self.call, "own": mine["call"], "password": bool(mine["password"]), "folders": mine["folders"], "contacts": mine["contacts"], "modems": self.modems(),
                "counts": self.box().counts(since), "locator": self.main["station"]["locator"]}

    def save_account(self, raw):
        call, password = str(raw.get("call", "")).strip().upper(), str(raw.get("password", "")).strip()
        if call and not re.fullmatch(mailbox.CALL, call):
            raise MailError("call")
        if len(password) > 40 or not password.isascii() or not password.isprintable():
            raise MailError("invalid")
        self._free()
        old, before = self.config["winlink"], self.call
        self.config["winlink"] = {**old, "call": call}
        # An empty field means "leave it", but a password only fits to its callsign.
        self.config["winlink"]["password"] = "" if raw.get("forget") else password or (old["password"] if self.call == before else "")
        self.config.save()
        self.touch()

    def save_contacts(self, raw):
        seen = {}
        for entry in raw[:500]:
            name, where = " ".join(str(entry.get("name", "")).split())[:60], mailbox.shown(mailbox.address(entry.get("address", "")))
            seen[where.casefold()] = {"name": name, "address": where}
        self.config["winlink"]["contacts"] = sorted(seen.values(), key=lambda c: (c["name"] or c["address"]).casefold())
        self.config.save()

    def add_folder(self, name):
        folders, name = self.config["winlink"]["folders"], " ".join(str(name).split())[:30]
        if not name or len(folders) >= 50 or name.casefold() in {f["name"].casefold() for f in folders}:
            raise MailError("wl_folder")
        new = {"id": "f" + secrets.token_hex(4), "name": name}
        folders.append(new)
        self.config.save()
        self.box().own.append(new["id"])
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

    def connect(self, modem, lang="en"):
        self._free()
        if modem not in self.modems():
            raise MailError("invalid")
        if modem != "sim":
            if not self.call:
                raise MailError("wl_call")
            if len(self.main["station"]["locator"]) < 6:
                raise MailError("wl_loc")
        self.state.update({**IDLE, "seq": self.state["seq"], "phase": "start", "modem": modem, "since": int(time.time())})
        self._answers = {}
        self._task = asyncio.ensure_future(self._run(self._pretend(lang) if modem == "sim" else self._session(modem)))
        self.touch()

    async def _run(self, work):
        error, detail = "other", ""
        try:
            error, detail = await work
        except (pat.PatError, MailError) as err:
            error = str(err)
        except asyncio.CancelledError:
            error = "stopped"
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
        if self._http and self.state["phase"] in ("dial", "online"):
            self.touch(phase="ending")
            try:
                async with self._http.post(self._base + "disconnect") as answer:
                    await answer.read()
                self._late = asyncio.get_running_loop().call_later(8, self._task.cancel)  # Pat may wait for the other side much longer
                return
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass
        if self.busy():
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
            self._note("l_load", "Pat " + pat.VERSION)
            self.touch(phase="load")
            found = await pat.fetch(folder)
        return found

    async def _session(self, modem):
        program = await self._program()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        work = Path(tempfile.mkdtemp(dir=self.home, prefix="run-"))
        process = None
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            settings = {"mycall": self.call, "secure_login_password": self.config["winlink"]["password"], "locator": self.main["station"]["locator"][:6],
                        "http_addr": "127.0.0.1:%d" % port, "auto_download_size_limit": -1, "version_reporting_disabled": True, "listen": []}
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
                raise pat.PatError("wl_rosetta" if err.errno == 86 else "wl_start")
            return await self._talk(process, port, modem)
        finally:
            self._http = None
            if process and process.returncode is None:
                process.kill()  # everything received is already on the disk
                await process.wait()
            shutil.rmtree(work, ignore_errors=True)

    async def _talk(self, process, port, modem):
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
                    del lines[:-300]
                pending = pending[-4096:]

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=5)) as http:
            listener = asyncio.ensure_future(listen())
            watcher = call = ws = None
            try:
                for _ in range(150):
                    if process.returncode is not None:
                        break
                    try:
                        ws = await http.ws_connect("http://127.0.0.1:%d/ws" % port)
                        break
                    except aiohttp.ClientError:
                        await asyncio.sleep(0.1)
                if not ws:
                    log.error("Pat: %s", lines[-3:])
                    raise pat.PatError("wl_start")
                self._http = http
                watcher = asyncio.ensure_future(self._watch(ws, alive))
                self._note("l_dial", CMS.split(":")[0])
                self.touch(phase="dial")
                target = "telnet://%s:CMSTelnet@%s/wl2k" % (quote(self.call, safe=""), CMS)

                async def ring():
                    async with http.post(self._base + "connect", data={"url": target}) as answer:
                        return answer.status == 200

                call = asyncio.ensure_future(ring())
                while not call.done():
                    await asyncio.wait({call}, timeout=1)
                    if self.state["ask"]:
                        alive[0] = time.monotonic()
                    if time.monotonic() - alive[0] > SILENCE:
                        return "wl_silent", ""
                try:
                    good = call.result()
                except aiohttp.ClientError:
                    good = False
                await asyncio.sleep(0.3)  # the last news may still be on their way
            finally:
                await end(call, watcher, listener)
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
            for start, error in (("Unable to establish connection to remote: ", "wl_net"), ("Exchange failed: ", "wl_lost")):
                if line.startswith(start):
                    return error, line[len(start):]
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
            if (news.get("Status") or {}).get("connected") and self.state["phase"] == "dial":
                self._note("l_online")
                self.touch(phase="online")
            step = news.get("Progress")
            if step and step.get("mid"):
                kind = "received" if step["receiving"] else "sent"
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
                else:
                    reply("")  # there was no password: the server refuses, and the page tells why
            if news.get("PromptAbort") and self.state["ask"] and news["PromptAbort"]["id"] == self.state["ask"]["id"]:
                self.touch(ask=None)
            if news.get("UpdateMailbox"):
                self.touch()

    # -- simulation -------------------------------------------------------------

    async def _pretend(self, lang):
        """An invented station that has mail. What is in the outbox stays there, nothing leaves this computer."""
        box, language = self.box(), "de" if lang == "de" else "en"
        self._note("l_dial", "EasyRIG")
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
