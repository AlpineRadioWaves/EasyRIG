"""Looks for a newer version on GitHub and asks the installer to fetch it.

The web server runs without root rights and cannot install anything itself. It only
creates an empty file; systemd then starts the installer that belongs to root.
"""

import asyncio
import json
import os
import re
import time
from pathlib import Path

import aiohttp

from . import __version__

REPO = "AlpineRadioWaves/EasyRIG"
URL = "https://api.github.com/repos/%s/contents/easyrig/changes.json?ref=main" % REPO
CHANGES = Path(__file__).parent / "changes.json"
TOKEN = Path("/etc/easyrig.token")  # only needed while the repository is private
STATE = Path("/run/easyrig-update/state")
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


class Updater:
    def __init__(self):
        # Set by the systemd unit; without it nobody would react to the request.
        self.request = Path(os.environ["EASYRIG_UPDATE"]) if os.environ.get("EASYRIG_UPDATE") else None
        self.installed = check_changes(json.loads(CHANGES.read_text("utf-8")))
        self.found, self.checked = None, 0

    def info(self):
        latest = self.found[0]["version"] if self.found else None
        news = [e for e in self.found or [] if number(e["version"]) > number(__version__)]
        return {"version": __version__, "installed": self.installed, "latest": latest, "news": news,
                "checked": int(self.checked), "possible": self.request is not None, "state": self.state()}

    def state(self):
        if self.request and self.request.exists():
            return "download"
        try:
            word = STATE.read_text().strip()
        except OSError:
            return ""
        return word if word in RUNNING or word == "failed" else ""

    async def check(self):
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
                        if len(raw) > 500_000:
                            raise UpdateError("github")
            self.found = check_changes(json.loads(raw))
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise UpdateError("network")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise UpdateError("github")
        self.checked = time.time()

    def install(self):
        if not self.request:
            raise UpdateError("manual")
        if self.state() in RUNNING:
            return
        self.request.touch()
