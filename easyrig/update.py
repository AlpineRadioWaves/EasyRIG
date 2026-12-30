"""Looks for a newer version on GitHub and asks the installer to fetch it.

The web server runs without root rights and cannot install anything itself. It only
creates an empty file; systemd then starts the installer that belongs to root.

Started from a folder that came with git (simulation.sh), it uses git instead and starts again.
"""

import asyncio
import json
import logging
import os
import re
import time
import subprocess
from pathlib import Path

import aiohttp

from . import __version__

log = logging.getLogger("easyrig.update")
REPO = "AlpineRadioWaves/EasyRIG"
URL = "https://api.github.com/repos/%s/contents/easyrig/changes.json?ref=main" % REPO
CHANGES = Path(__file__).parent / "changes.json"
TOKEN = Path("/etc/easyrig.token")  # only needed while the repository is private
STATE = Path("/run/easyrig-update/state")
PARTS = {"download": (3, 60), "start": (90, 99)}  # when git does it
RUNNING = ("download", "packages", "hamlib", "install", "start")


class UpdateError(Exception):
    pass


def number(version):
    return tuple(int(n) for n in version.split("."))


def check_changes(data):
    """The list comes from the network, so nothing unexpected may get through to the page."""
    clean = []
    for entry in data[:50]:
        if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", entry["version"]) or not re.fullmatch(r"\d{4}-\d\d-\d\d", entry["date"]):
            raise ValueError("version")
        notes = {lang: [str(line)[:300] for line in lines[:20]] for lang, lines in entry["notes"].items()}
        clean.append({"version": entry["version"], "date": entry["date"], "notes": notes})
    if not clean:
        raise ValueError("empty")
    return clean


def percent(path):
    """install.sh writes two numbers, but this may be the moment before."""
    try:
        reached, end = (max(0, min(100, int(n))) for n in path.read_text().split())
    except (OSError, ValueError):
        return [0, 3]
    return [reached, max(reached, end)]


class Updater:
    def __init__(self, restart=None):
        self.git = Path(os.environ["EASYRIG_GIT"]) if os.environ.get("EASYRIG_GIT") else None  # set by simulation.sh
        self.restart, self.word, self._task = restart, "", None
        # Set by the systemd unit; without it nobody would react to the request.
        self.request = Path(os.environ["EASYRIG_UPDATE"]) if os.environ.get("EASYRIG_UPDATE") else None
        self.installed = check_changes(json.loads(CHANGES.read_text("utf-8")))
        self.found, self.checked = None, 0

    def info(self):
        latest = self.found[0]["version"] if self.found else None
        news = [e for e in self.found or [] if number(e["version"]) > number(__version__)]
        return {"version": __version__, "installed": self.installed, "latest": latest, "news": news,
                "checked": int(self.checked), "possible": self.request is not None or self.git is not None, "git": self.git is not None, "state": self.state(), "progress": self.progress(), "reason": self.reason()}

    def state(self):
        if self.git:
            return self.word
        if self.request and self.request.exists():
            return "download"
        try:
            word = STATE.read_text().strip()
        except OSError:
            return ""
        return word if word in RUNNING or word == "failed" else ""

    def progress(self):
        """[percent reached, percent at the end of this step] while an update runs."""
        word = self.state()
        if word not in RUNNING:
            return None
        if self.git:
            return list(PARTS[word])
        if self.request.exists():
            return [0, 3]
        return percent(STATE.parent / "progress")

    def reason(self):
        """Why the last update failed: German, English, the last line of the program that failed."""
        if self.git or self.state() != "failed":
            return []
        try:
            return [line[:300] for line in (STATE.parent / "reason").read_text("utf-8", "replace").splitlines()[:3]]
        except OSError:
            return []

    async def _run(self, *command):
        """git with the access the user has set up himself; it must never wait for a password here."""
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")}
        proc = await asyncio.create_subprocess_exec("git", "-C", str(self.git), *command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = (await asyncio.wait_for(proc.communicate(), 120))[0].decode("utf-8", "replace")
        if proc.returncode:
            log.warning("git %s: %s", command[0], out.strip()[-500:])
            raise UpdateError("git")
        return out

    async def _pull(self):
        try:
            await self._run("pull", "--ff-only", "-q", "origin", "main")
            self.word = "start"
            await asyncio.sleep(1)
            self.restart()
        except (UpdateError, OSError, asyncio.TimeoutError):
            self.word = "failed"

    async def check(self):
        if self.git:
            try:
                await self._run("fetch", "-q", "origin", "main")
                self.found = check_changes(json.loads(await self._run("show", "FETCH_HEAD:easyrig/changes.json")))
            except (OSError, asyncio.TimeoutError):
                raise UpdateError("git")
            except (ValueError, KeyError, TypeError, AttributeError):
                raise UpdateError("github")
            self.word, self.checked = "", time.time()
            return
        headers = {"Accept": "application/vnd.github.raw", "User-Agent": "EasyRIG/" + __version__}
        try:
            headers["Authorization"] = "Bearer " + TOKEN.read_text().strip()
        except OSError:
            pass
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), trust_env=True) as http:
                async with http.get(URL, headers=headers) as answer:
                    if answer.status in (401, 404):
                        raise UpdateError("private")
                    if answer.status != 200:
                        raise UpdateError("github")
                    raw = b""
                    async for part in answer.content.iter_chunked(65536):  # read(n) may stop early
                        raw += part
                        if len(raw) > 2_000_000:  # before 0.66.0 only 500,000
                            raise UpdateError("github")
            self.found = check_changes(json.loads(raw))
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise UpdateError("network")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise UpdateError("github")
        self.checked = time.time()

    def install(self):
        if self.git:
            if self.word not in RUNNING:
                self.word, self._task = "download", asyncio.ensure_future(self._pull())
            return
        if not self.request:
            raise UpdateError("manual")
        if self.state() in RUNNING:
            return
        self.request.touch()
