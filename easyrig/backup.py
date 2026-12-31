"""Copies of settings, logbooks and mail, one for each day, in the folder backup beside them.

If a file turns out to be damaged when EasyRIG starts, the last good copy takes its place. A stick is only served in
addition: for it a folder with files that can be read anywhere is prepared, and stick.py copies it as root.
"""

import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

from . import files

log = logging.getLogger("easyrig.backup")
KEEP = 7
DAY = re.compile(r"\d{4}-\d\d-\d\d")
FOLDER = "backup"
OUT = "stick"  # what goes to the stick
# Certificates and what can be downloaded again are not copied; the last ones belong to what is just going on.
SKIP = {FOLDER, "tls", "forms", "pat", "direwolf", "transmitting", "testing"}
ROOM = 100_000_000  # bytes that have to stay free
STATE = Path("/run/easyrig-update/stick")  # written by stick.py


class BackupError(Exception):
    pass


def days(root):
    folder = Path(root) / FOLDER
    return sorted((p.name for p in folder.iterdir() if p.is_dir() and DAY.fullmatch(p.name)), reverse=True) if folder.is_dir() else []


def copy_log(source, target):
    """A logbook in use must not be copied like a file."""
    old, new = sqlite3.connect(source), sqlite3.connect(target)
    try:
        old.backup(new)
        new.execute("PRAGMA journal_mode=DELETE")
    finally:
        new.close()
        old.close()
    os.chmod(target, 0o600)
    files.settle(target)


def _all(root):
    for place, folders, names in os.walk(root):
        folders[:] = [f for f in folders if f not in SKIP and not f.startswith((".", "run-"))]
        for name in names:
            if name in SKIP or name.startswith(".") or name.endswith(("-wal", "-shm", "-journal", ".broken")):
                continue
            path = Path(place) / name
            if path.is_file() and not path.is_symlink():
                yield path


def make(root, day=None):
    """The copy for today. What has not changed since the last one takes no room again."""
    root, day = Path(root), day or time.strftime("%Y-%m-%d")
    folder = root / FOLDER
    folder.mkdir(mode=0o700, exist_ok=True)
    if shutil.disk_usage(folder).free < ROOM:
        raise BackupError("bk_full")
    before, new = next(iter(days(root)), None), folder / ".new"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(mode=0o700)
    try:
        for path in _all(root):
            part = path.relative_to(root)
            target = new / part
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                if path.suffix == ".sqlite3":
                    copy_log(path, target)
                    if not _sound(target):  # the good copies must stay the latest ones
                        raise BackupError("bk_failed")
                    continue
                stat, old = path.stat(), folder / before / part if before else None
                if path.suffix == ".b2f" and old and old.is_file() and (old.stat().st_size, old.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns):
                    os.link(old, target)
                    continue
                shutil.copy2(path, target)
                files.settle(target)
            except FileNotFoundError:
                continue  # a message was moved in this moment
        for place, _, _ in os.walk(new):
            files.settle(place)
        shutil.rmtree(folder / day, ignore_errors=True)
        os.replace(new, folder / day)
        files.settle(folder)
    except (OSError, sqlite3.Error, BackupError) as err:
        shutil.rmtree(new, ignore_errors=True)
        log.error("backup: %s", err)
        raise BackupError("bk_failed")
    for old in days(root)[KEEP:]:
        shutil.rmtree(folder / old, ignore_errors=True)
    return day


def _home(path):
    """The folder with the backups for a file: that of EasyRIG itself, also for the files of a user."""
    return next((p for p in Path(path).parents if (p / FOLDER).is_dir()), None)


def copies(path):
    """The copies of a file, the latest first: (day, path)."""
    root = _home(path)
    for day in days(root) if root else ():
        found = root / FOLDER / day / Path(path).relative_to(root)
        if found.is_file():
            yield day, found


def aside(path):
    """A damaged file is kept, somebody may still want to have a look at it."""
    for end in ("", "-wal", "-shm"):
        old = Path(str(path) + end)
        if old.exists():
            os.replace(old, str(path) + end + ".broken")


def rescue_settings(path):
    """The settings cannot be read. Returns the last good ones and their day."""
    for day, found in copies(path):
        try:
            data = json.loads(found.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data:
            aside(path)
            log.error("%s is damaged, using the copy of %s", path, day)
            return data, day
    aside(path)
    log.error("%s is damaged and there is no copy", path)
    return {}, ""


def _sound(path):
    try:
        db = sqlite3.connect(path)
        try:
            return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            db.close()
    except sqlite3.DatabaseError:
        return False


def _save(broken, path):
    """What can still be read of a damaged logbook goes into the copy."""
    saved, new = 0, sqlite3.connect(path)
    try:
        there = [r[1] for r in new.execute("PRAGMA table_info(qso)")]
        old = sqlite3.connect(broken)
        try:
            columns = [r[1] for r in old.execute("PRAGMA table_info(qso)") if r[1] in there and r[1] != "id"]
            for way in ("ASC", "DESC"):  # from both ends up to the damage
                try:
                    for row in old.execute("SELECT %s FROM qso ORDER BY id %s" % (", ".join(columns), way)):
                        saved += new.execute("INSERT OR IGNORE INTO qso (%s) VALUES (%s)" % (", ".join(columns), ", ".join("?" * len(columns))), row).rowcount
                except sqlite3.DatabaseError:
                    pass
        finally:
            old.close()
        new.commit()
    except sqlite3.DatabaseError:
        pass
    finally:
        new.close()
    return saved


def check_log(path):
    """Before a logbook is opened. Returns the day of the copy that had to take its place, "" if there was none, None if all is well."""
    path = Path(path)
    if not path.exists() or _sound(path):
        return None
    aside(path)
    broken = Path(str(path) + ".broken")
    for end in ("-wal", "-shm"):  # sqlite wants these names to read it once more
        if Path(str(path) + end + ".broken").exists():
            os.replace(str(path) + end + ".broken", str(broken) + end)
    day = ""
    for day_, found in copies(path):
        if _sound(found):
            copy_log(found, path)
            day = day_
            break
    if day:
        log.error("%s is damaged, using the copy of %s and %d newer QSOs", path, day, _save(broken, path))
    else:
        log.error("%s is damaged and there is no copy", path)
    return day


# -- the stick ---------------------------------------------------------------

def adif(path, station):
    """A whole logbook as text, read from a copy so that nobody has to wait."""
    from .logbook import Logbook

    with tempfile.TemporaryDirectory(dir=Path(path).parent, prefix=".log-") as folder:
        copy_log(path, Path(folder) / "logbook.sqlite3")
        log_ = Logbook(folder)
        try:
            return log_.adif(station)
        finally:
            log_.close()


def prepare(root, settings, logs, day=None):
    """Files for the stick. Anybody can read them there, so the settings come without passwords. logs: name, file and station of each logbook."""
    root = Path(root)
    out, day = root / FOLDER / OUT, day or time.strftime("%Y-%m-%d")
    shutil.rmtree(out, ignore_errors=True)
    place = out / day
    place.mkdir(mode=0o700, parents=True)
    files.write(place / "easyrig-settings.json", json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
    for name, path, station in logs:
        if Path(path).exists():
            files.write(place / ("logbook-%s.adi" % (re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "station")), adif(path, station))
    for path in _all(root):
        if path.suffix == ".b2f" and path.parent.name not in ("trash", "drafts"):
            target = place / "winlink" / path.parent.parent.name / path.parent.name / path.name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copy2(path, target)
    return out


def stick():
    """What has become of the last copy to a stick: {"word", "when", "name"}."""
    try:
        found = json.loads(STATE.read_text("utf-8"))
        if found["word"] in ("ok", "none", "full", "failed"):
            return {"word": found["word"], "when": int(found["when"]), "name": str(found.get("name") or "")[:40]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None
