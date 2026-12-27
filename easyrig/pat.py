"""Pat, the program that talks to Winlink (https://getpat.io, MIT licence).

Only the published files are used, each one checked with the sum below.
python3 -m easyrig.pat FOLDER downloads it for this computer.
"""

import asyncio
import gzip
import hashlib
import io
import lzma
import os
import platform
import struct
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as xml
import zlib
from pathlib import Path

import aiohttp

VERSION = "1.1.0"
URL = "https://github.com/la5nta/pat/releases/download/v%s/" % VERSION
FILES = {
    ("Linux", "x86_64"): ("pat_1.1.0_linux_amd64.tar.gz", "0154a384b251be7ea31ddcbaed13ccf1cd3732a29392e883970b7b3e4340755a"),
    ("Linux", "aarch64"): ("pat_1.1.0_linux_arm64.tar.gz", "c41f4439cc54246fad161ff020ca110f9927c1e5448477d5dffe97a0d4016c9a"),
    ("Linux", "armv7l"): ("pat_1.1.0_linux_armhf.deb", "e0a7a5b4dffd3f077fdb9c97ebf98763d83fc06159a6208350d66eed35544be1"),
    # There is only one for Intel; a Mac with its own chip runs it with Rosetta.
    ("Darwin", "x86_64"): ("pat_1.1.0_darwin_amd64.pkg", "2e91cbcbfc307a1a37baa6cfc78d203934a2d16668b141ae70d864f4d142b849"),
}


class PatError(Exception):
    """str(error) is a word that the page can translate."""


def wanted():
    system, machine = platform.system(), platform.machine().lower()
    if system == "Darwin":
        machine = "x86_64"
    machine = {"amd64": "x86_64", "arm64": "aarch64", "armv8l": "armv7l"}.get(machine, machine)
    if machine == "aarch64" and struct.calcsize("P") == 4:
        machine = "armv7l"  # 32 bit system on a 64 bit kernel
    if (system, machine) not in FILES:
        raise PatError("wl_nopat")
    return FILES[system, machine]


def find(folder):
    """The installed program: from the installer, or loaded by EasyRIG itself."""
    for place in (os.environ.get("EASYRIG_PAT"), folder):
        path = Path(place or "/nonexistent") / ("pat-" + VERSION)
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def _from_tar(data, kind):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:" + kind) as tar:
        for member in tar:
            if member.isfile() and member.name.split("/")[-1] == "pat" and "completion" not in member.name:
                return tar.extractfile(member).read()
    raise PatError("wl_load")


def _from_deb(data):
    at = 8
    while at + 60 <= len(data):
        name, size = data[at:at + 16].decode().strip().rstrip("/"), int(data[at + 48:at + 58])
        if name == "data.tar.xz":
            return _from_tar(lzma.decompress(data[at + 60:at + 60 + size]), "")
        at += 60 + size + size % 2
    raise PatError("wl_load")


def _from_pkg(data):
    """A package for macOS: an archive with an index in XML, in there a cpio archive."""
    _, head, _, packed, _, _ = struct.unpack(">4sHHQQI", data[:28])
    index = xml.fromstring(zlib.decompress(data[head:head + packed]))
    place = next(f.find("data") for f in index.iter("file") if f.findtext("name") == "Payload")
    start = head + packed + int(place.findtext("offset"))
    archive, at = gzip.decompress(data[start:start + int(place.findtext("length"))]), 0
    while archive[at:at + 6] == b"070707":
        long, size = int(archive[at + 59:at + 65], 8), int(archive[at + 65:at + 76], 8)
        name = archive[at + 76:at + 75 + long].decode()
        if name.endswith("/bin/pat"):
            return archive[at + 76 + long:at + 76 + long + size]
        at += 76 + long + size
    raise PatError("wl_load")


def unpack(name, data):
    return _from_deb(data) if name.endswith(".deb") else _from_pkg(data) if name.endswith(".pkg") else _from_tar(data, "gz")


async def fetch(folder):
    """Download, check and store the program. Returns its path."""
    name, checksum = wanted()
    folder = Path(folder)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=600, sock_read=30), trust_env=True) as http:
            async with http.get(URL + name) as answer:
                if answer.status != 200:
                    raise PatError("wl_load")
                data = await answer.read()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
        raise PatError("wl_load")
    if hashlib.sha256(data).hexdigest() != checksum:
        raise PatError("wl_load")

    def store():
        program = unpack(name, data)
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".pat-")
        with os.fdopen(fd, "wb") as f:
            f.write(program)
        os.chmod(tmp, 0o755)
        target = folder / ("pat-" + VERSION)
        os.replace(tmp, target)
        for old in folder.glob("pat-*"):
            if old != target:
                old.unlink()
        return target

    try:
        return await asyncio.get_running_loop().run_in_executor(None, store)
    except (OSError, ValueError, StopIteration, AttributeError, struct.error, zlib.error, lzma.LZMAError, tarfile.TarError, xml.ParseError):
        raise PatError("wl_load")


if __name__ == "__main__":
    if not (Path(sys.argv[1]) / ("pat-" + VERSION)).exists():
        try:
            asyncio.run(fetch(sys.argv[1]))
        except PatError as err:
            sys.exit("Pat: " + str(err))
