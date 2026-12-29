"""Copies the prepared backup to a USB stick. Started as root by systemd, see install.sh; the web server has no rights for it.

Usage: python3 -I stick.py SOURCE STATE

Only sticks are used: never the disk the system runs from, even if that one is connected by USB. Nothing else on the
stick is touched, everything goes into the folder EasyRIG-Backup.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

FOLDER = "EasyRIG-Backup"
KEEP = 7
KINDS = ("vfat", "exfat", "ntfs", "ext4", "ext3", "ext2", "btrfs", "f2fs", "xfs")
OUTSIDE = ("/media/", "/mnt/", "/run/media/")  # where sticks are, everything else belongs to the system


def tree(disk):
    yield disk
    for child in disk.get("children") or []:
        yield from tree(child)


def sticks(disks):
    """Partitions of USB disks that are no part of the system, from the answer of lsblk."""
    found = []
    for disk in disks:
        parts = list(tree(disk))
        used = [m for p in parts for m in [p.get("mountpoint"), *(p.get("mountpoints") or [])] if m]
        if disk.get("tran") != "usb" or disk.get("type") != "disk" or any(not (m + "/").startswith(OUTSIDE) for m in used):
            continue
        found += [(p["name"], p.get("label") or "") for p in parts if p.get("fstype") in KINDS and str(p.get("ro")) in ("0", "False", "None")]
    return found


def copy(source, owner, target):
    """Only ordinary files of EasyRIG; links are not followed."""
    for path, folders, names, place in os.fwalk(source, follow_symlinks=False):
        here = os.path.join(target, os.path.relpath(path, source))
        for folder in folders:
            os.makedirs(os.path.join(here, folder), exist_ok=True)
        for name in names:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=place)
            with os.fdopen(fd, "rb") as old:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != owner:
                    continue
                with open(os.path.join(here, name), "wb") as new:
                    shutil.copyfileobj(old, new)
                    new.flush()
                    os.fsync(new.fileno())


def fill(source, mount):
    """Put the day into the folder on the stick and throw away the oldest ones."""
    owner = os.lstat(source).st_uid
    day = next(d for d in sorted(os.listdir(source), reverse=True) if re.fullmatch(r"\d{4}-\d\d-\d\d", d))
    size = sum(os.lstat(os.path.join(p, n)).st_size for p, _, names in os.walk(source) for n in names)
    if shutil.disk_usage(mount).free < size + 10_000_000:
        return "full"
    folder = os.path.join(mount, FOLDER)
    if os.path.islink(folder):
        return "failed"
    os.makedirs(folder, exist_ok=True)
    new, done = os.path.join(folder, "new.tmp"), os.path.join(folder, day)
    if os.path.islink(new) or os.path.islink(done):
        return "failed"
    shutil.rmtree(new, ignore_errors=True)
    os.mkdir(new)
    copy(os.path.join(source, day), owner, new)
    shutil.rmtree(done, ignore_errors=True)
    os.rename(new, done)
    for old in sorted((d for d in os.listdir(folder) if re.fullmatch(r"\d{4}-\d\d-\d\d", d)), reverse=True)[KEEP:]:
        shutil.rmtree(os.path.join(folder, old), ignore_errors=True)
    return "ok"


def run(source, disks, mount_at):
    word, name = "none", ""
    for device, label in sticks(disks):
        name = label or os.path.basename(device)
        if subprocess.run(["mount", "-o", "nosuid,nodev,noexec", device, mount_at], capture_output=True).returncode:
            word = "failed"
            continue
        try:
            word = fill(source, mount_at)
        except (OSError, StopIteration) as err:
            print("stick:", err, file=sys.stderr)
            word = "failed"
        finally:
            os.sync()
            if subprocess.run(["umount", mount_at], capture_output=True).returncode and word == "ok":
                word = "failed"
        if word == "ok":
            break
    return word, name


def main(source, state):
    answer = subprocess.run(["lsblk", "-Jpo", "NAME,TYPE,TRAN,RO,FSTYPE,LABEL,MOUNTPOINT"], capture_output=True, text=True)
    disks = json.loads(answer.stdout or "{}").get("blockdevices") or []
    mount_at = tempfile.mkdtemp(prefix="easyrig-stick-", dir="/run")
    try:
        word, name = run(source, disks, mount_at)
    finally:
        os.rmdir(mount_at)
    with open(state + ".new", "w") as f:
        json.dump({"word": word, "when": int(time.time()), "name": name}, f)
    os.chmod(state + ".new", 0o644)
    os.replace(state + ".new", state)


if __name__ == "__main__":
    main(*sys.argv[1:3])
