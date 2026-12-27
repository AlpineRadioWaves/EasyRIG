"""Collects the abilities of all radios and rotators from the installed Hamlib .

EASYRIG_HAMLIB=/opt/easyrig/hamlib/bin python3 tools/make_devices.py
"""

import asyncio
import gzip
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from easyrig import hamlib  # noqa: E402


NOT_ROTORS = {"Celestron", "Meade", "iOptron", "Sky-Watcher", "FLIR"}  # telescopes and cameras


def list_rotors():
    base, here = Path(hamlib.tool("rotctl")).parent.parent, Path(__file__).parent
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["gcc", str(here / "rotors.c"), "-I%s/include" % base, "-L%s/lib" % base, "-Wl,-rpath,%s/lib" % base, "-lhamlib", "-o", tmp + "/rotors"], check=True)
        text = subprocess.run([tmp + "/rotors"], check=True, capture_output=True, text=True).stdout
    found = []
    for line in text.splitlines():
        number, maker, name, status, low, high, baud, can_set, serial = line.split("\t")
        low, high = float(low), float(high)
        # Not the dummy, no telescopes, nothing that only turns in elevation.
        if number != "1" and maker not in NOT_ROTORS and high - low >= 90 and can_set == "1" and not re.search(r"elevation$", name):
            found.append({"id": int(number), "maker": maker, "name": name, "status": status, "min": low, "max": high, "baud": int(baud), "serial": serial == "1"})
    return sorted(found, key=lambda x: (x["maker"].lower(), hamlib.natural(x["name"])))


async def main():
    radios = [{**m, "caps": await hamlib.model_caps(m["id"])} for m in await hamlib.list_models()]
    rotors = list_rotors()
    raw = json.dumps({"radios": radios, "rotors": rotors}, separators=(",", ":"), sort_keys=True).encode()
    (Path(hamlib.__file__).parent / "devices.json.gz").write_bytes(gzip.compress(raw, 9, mtime=0))
    print(len(radios), "radios,", len(rotors), "rotators")


asyncio.run(main())
