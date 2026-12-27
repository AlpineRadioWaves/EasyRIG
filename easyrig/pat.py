"""Pat, the program that talks to Winlink (https://getpat.io, MIT licence).

Only the published files are used and the one in the folder mac, each one checked with the sum below.
python3 -m easyrig.pat FOLDER downloads it for this computer.
"""

import asyncio
import gzip
import hashlib
import io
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

VERSION = "1.0.1"  # 1.1.0 cannot connect by PACTOR (https://github.com/la5nta/pat/issues/591)
URL = "https://github.com/la5nta/pat/releases/download/v%s/" % VERSION
FILES = {
    ("Linux", "x86_64"): ("pat_1.0.1_linux_amd64.tar.gz", "af1febc55db4fbfaf316327770880f0a7cffab7cc189886053b07f7c91ac76d5"),
    ("Linux", "aarch64"): ("pat_1.0.1_linux_arm64.tar.gz", "28f9dc654224e01a44932ac907baf9f0f53607100161704e8dd937bbe10bd11a"),
    ("Linux", "armv7l"): ("pat_1.0.1_linux_armhf.deb", "df10de04905ee3f39896204f73236a95d276400de85655696bc9917268c3f4d3"),
    # Only for Intel. The one for Apple silicon comes with EasyRIG, see mac/build-pat.sh.
    ("Darwin", "x86_64"): ("pat_1.0.1_darwin_amd64.pkg", "dd057ce6987d2094d81a1a988d0b7c24a059952cdb09a358be26b4f82c2cd5ee"),
}


APPLE = (Path(__file__).parent.parent / "mac" / ("pat-%s-arm64.gz" % VERSION), "22bd0e516f3d4d5f26c9bc418d1ca19341998716c8fe50bfe9cd073def2d6334")


class PatError(Exception):
    """str(error) is a word that the page can translate."""


def apple():
    """A Mac with Apple silicon, even if this Python is one for Intel."""
    return platform.system() == "Darwin" and (platform.machine() == "arm64" or "ARM64" in platform.version().upper())


def program():
    """The name of the file; the versions for the two kinds of Mac must not be mixed up."""
    return "pat-" + VERSION + ("-arm64" if apple() else "")


def wanted():
    system, machine = platform.system(), platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64", "armv8l": "armv7l"}.get(machine, machine)
    if machine == "aarch64" and struct.calcsize("P") == 4:
        machine = "armv7l"  # 32 bit system on a 64 bit kernel
    if (system, machine) not in FILES:
        raise PatError("wl_nopat")
    return FILES[system, machine]


def find(folder):
    """The installed program: from the installer, or loaded by EasyRIG itself."""
    for place in (os.environ.get("EASYRIG_PAT"), folder):
        path = Path(place or "/nonexistent") / program()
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
            import lzma  # not every Python has it, and only this package needs it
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
    """Get, check and store the program. Returns its path."""
    folder = Path(folder)
    if apple():
        name, checksum = APPLE
        try:
            data = name.read_bytes()
        except OSError:
            raise PatError("wl_load")
    else:
        name, checksum = wanted()
        data = await _download(name)
    if hashlib.sha256(data).hexdigest() != checksum:
        raise PatError("wl_load")

    def store():
        content = gzip.decompress(data) if apple() else unpack(name, data)
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".pat-")
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        os.chmod(tmp, 0o755)
        target = folder / program()
        os.replace(tmp, target)
        for old in folder.glob("pat-*"):
            if old != target:
                old.unlink()
        return target

    try:
        return await asyncio.get_running_loop().run_in_executor(None, store)
    except (OSError, EOFError, ValueError, StopIteration, AttributeError, ImportError, struct.error, zlib.error, tarfile.TarError, xml.ParseError):
        raise PatError("wl_load")


async def _download(name):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=600, sock_read=30), trust_env=True) as http:
            async with http.get(URL + name) as answer:
                if answer.status != 200:
                    raise PatError("wl_load")
                return await answer.read()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
        raise PatError("wl_load")


if __name__ == "__main__":
    if not (Path(sys.argv[1]) / program()).exists():
        try:
            asyncio.run(fetch(sys.argv[1]))
        except PatError as err:
            sys.exit("Pat: " + str(err))
