"""Records what the simulation answers, for the demo on the web (see build.py). Everything in it is invented.

record.py <folder>  starts EasyRIG with --sim, looks at every page and writes the answers there.
"""

import asyncio
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from easyrig import awards, bands, places  # noqa: E402
from easyrig.device import free_port  # noqa: E402

PAGES = {"phone": 30, "cw": 45, "ft": 60, "psk": 45, "rtty": 45, "sstv": 128, "freedv": 45, "js8": 120, "wspr": 120}  # seconds; ft, js8, wspr: whole periods
MINE = ("rig", "rotor", "antenna", "sdr", "webcam", "turn", "spots", "winlink", "cluster", "tx")  # demo.js does these itself or needs them only once


def invented_log(count):
    """QSOs with callsigns that nobody has: suffixes with Q are not given out."""
    random.seed(7)
    f = lambda n, v: "<%s:%d>%s" % (n, len(str(v)), v) if v else ""
    where = [("DL", 230, 9, 47, 9), ("OE", 206, 5, 47, 14), ("K", 291, 8, 40, -80), ("W", 291, 6, 38, -100), ("JA", 339, 5, 36, 139), ("I", 248, 5, 43, 11), ("SP", 269, 4, 52, 19), ("HB9", 287, 3, 47, 8), ("PA", 263, 3, 52, 5), ("VE", 1, 3, 45, -75),
             ("F", 227, 4, 47, 2), ("G", 223, 4, 52, -1), ("VK", 150, 3, -34, 151), ("ZL", 170, 2, -37, 175), ("PY", 108, 2, -23, -46), ("ZS", 462, 1, -26, 28), ("OK", 503, 3, 50, 15), ("SM", 284, 2, 59, 18), ("EA", 281, 4, 40, -4), ("LA", 266, 2, 60, 11),
             ("9A", 497, 2, 45, 16), ("S5", 499, 2, 46, 15), ("HA", 239, 3, 47, 19), ("YO", 275, 2, 45, 26), ("LZ", 212, 2, 43, 25), ("SV", 236, 2, 38, 24), ("TF", 242, 1, 64, -21), ("EA8", 29, 1, 28, -16), ("4X", 336, 1, 32, 35), ("HL", 137, 1, 37, 127), ("LU", 100, 1, -35, -58), ("BY", 318, 1, 40, 116), ("UN", 130, 1, 43, 77), ("VU", 324, 1, 13, 77)]
    states = {291: "was", 1: "rac", 318: "wapc", 339: "waja", 248: "waip", 269: "polska", 287: "h26", 263: "wap"}
    bands = [("80m", 3.7, 3.55, 3.573), ("40m", 7.13, 7.02, 7.074), ("30m", 0, 10.11, 10.136), ("20m", 14.21, 14.03, 14.074), ("17m", 18.13, 18.08, 18.1), ("15m", 21.28, 21.03, 21.074), ("12m", 24.95, 24.9, 24.915), ("10m", 28.5, 28.03, 28.074), ("6m", 50.15, 50.09, 50.313)]
    names = "Hans Anna Peter John Mary Luis Marco Yuki Piotr Jan Eva Tom Erik Ana Petr Sven Rita Paul Mia Karl".split()
    out, when = ["invented<EOH>"], datetime.now(timezone.utc) - timedelta(days=900)
    for _ in range(count):
        when += timedelta(minutes=random.expovariate(1 / (900 * 1440 / count)))
        if when > datetime.now(timezone.utc):
            break
        pre, dxcc, _, lat, lon = random.choices(where, [w[2] for w in where])[0]
        call = pre + ("" if pre[-1].isdigit() and pre not in ("S5", "9A") else str(random.randint(1, 9))) + "Q" + "".join(random.choices("ABCDEFGHJKLMNPRSTVWXYZ", k=2))
        band, *freqs = random.choices(bands, (2, 5, 1, 9, 3, 6, 2, 5, 1))[0]
        kind = random.choices((0, 1, 2), (4, 2, 4))[0] if freqs[0] else random.choice((1, 2))
        lon2, lat2 = lon + random.uniform(-3, 3) + 180, lat + random.uniform(-2, 2) + 90
        grid = "%c%c%d%d%c%c" % (65 + int(lon2 / 20), 65 + int(lat2 / 10), lon2 % 20 // 2, lat2 % 10, 97 + int(lon2 % 2 * 12), 97 + int(lat2 % 1 * 24))
        r = [f("CALL", call), f("QSO_DATE", when.strftime("%Y%m%d")), f("TIME_ON", when.strftime("%H%M%S")), f("BAND", band), f("FREQ", "%.4f" % (freqs[kind] + random.randint(0, 9) / 1000)), f("MODE", ("SSB", "CW", "FT8")[kind]),
             f("RST_SENT", ("59", "599", "%+03d" % random.randint(-20, 9))[kind]), f("RST_RCVD", ("59", "599", "%+03d" % random.randint(-20, 9))[kind]), f("NAME", random.choice(names)), f("GRIDSQUARE", grid if random.random() < .8 else ""), f("DXCC", dxcc)]
        if dxcc in states and random.random() < .9:
            r.append(f("STATE", random.choice([k for k in awards.DATA[states[dxcc]] if k not in ("HK", "MO", "TW", "AK", "HI")])))
        if dxcc == 291:
            r.append(f("CQZ", {"K": 5, "W": 3}[pre]))
        if dxcc == 230 and random.random() < .7:
            r.append(f("DARC_DOK", random.choice("ABCDEFGHI") + "%02d" % random.randint(1, 30)))
        for chance, name, value in ((.55, "LOTW_QSL_RCVD", "Y"), (.2, "QSL_RCVD", "Y"), (.1, "SOTA_REF", "%s-%03d" % (random.choice(("OE/ST", "DM/BW", "HB/ZH", "S5/JA")), random.randint(1, 90))), (.14, "POTA_REF", "%s-%04d" % (random.choice(("DE", "AT", "US", "GB")), random.randint(1, 200))), (.05, "IOTA", "EU-%03d" % random.randint(1, 120))):
            if random.random() < chance:
                r.append(f(name, value))
        out.append("".join(r) + "<EOR>")
    return "\n".join(out)


class Recorder:
    def __init__(self, folder, base, http):
        self.folder, self.base, self.http = Path(folder), base, http
        self.answers = {}

    async def call(self, method, path, data=None):
        async with self.http.request(method, self.base + "/api/" + path, json=data) as r:
            return r.status, (await r.json() if "json" in r.content_type else None)

    async def keep(self, path):
        status, data = await self.call("GET", path)
        if status == 200 and data is not None:
            self.answers[path] = data
        else:
            print("not there:", path, status)
        return data

    async def raw(self, path, name):
        async with self.http.get(self.base + "/api/" + path) as r:
            if r.status == 200:
                (self.folder / name).write_bytes(await r.read())
            return r.status == 200

    async def page(self, page, seconds):
        """What the server says while a page is open, and what can be heard."""
        url = self.base.replace("http", "ws", 1)
        async with self.http.ws_connect(url + "/ws", max_msg_size=0) as ws, self.http.ws_connect(url + "/ws/audio", max_msg_size=0) as audio:
            await ws.send_json({"dev": "page", "cmd": page})
            await ws.send_json({"dev": "place", "cmd": page})
            if page == "wspr":
                await ws.send_json({"dev": "wspr", "cmd": "awake"})
            state, sound, said = {}, bytearray(), []

            def learn(data):
                for key, value in data.items():
                    if isinstance(value, dict) and isinstance(state.get(key), dict):
                        state[key].update(value)
                    else:
                        state[key] = value

            settle = time.time() + 4
            if page in ("ft", "js8", "wspr"):
                step = 60 if page == "ft" else seconds
                settle = (int(settle / step) + 1) * step
            begin = None
            while True:
                now = time.time()
                if begin is None and now >= settle:
                    begin, first = settle, json.loads(json.dumps({k: v for k, v in state.items() if k not in ("lines", "sstv_rows")}))
                if begin and now >= begin + seconds:
                    break
                jobs = [asyncio.ensure_future(x.receive()) for x in (ws, audio)] if not said and not sound and begin is None and not getattr(self, "jobs", None) else self.jobs
                self.jobs = jobs
                await asyncio.wait(jobs, timeout=0.05, return_when=asyncio.FIRST_COMPLETED)
                for i, x in enumerate((ws, audio)):
                    if not self.jobs[i].done():
                        continue
                    msg = self.jobs[i].result()
                    self.jobs[i] = asyncio.ensure_future(x.receive())
                    if i:
                        if begin and msg.type == aiohttp.WSMsgType.BINARY:
                            sound += msg.data
                        continue
                    data = json.loads(msg.data)
                    learn(data)
                    if begin:
                        data = {k: v for k, v in data.items() if k not in MINE}
                        if data:
                            said.append([round(time.time() - begin, 2), data])
            for job in self.jobs:
                job.cancel()
            self.jobs = None
            print(page, len(said), "messages", len(sound), "bytes of sound")
            (self.folder / (page + ".json")).write_text(json.dumps({"seconds": seconds, "begin": begin, "state": first, "said": said}, ensure_ascii=False, separators=(",", ":")), "utf-8")
            (self.folder / (page + ".pcm")).write_bytes(sound)
            return first


async def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data, port = tempfile.mkdtemp(), free_port()
    server = subprocess.Popen([sys.executable, "-m", "easyrig", "--sim", "--data", data, "--https-port", str(port), "--http-port", "0"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        code = ""
        while not code:
            code = (re.search(r"first login: (\d{6})", server.stdout.readline()) or ["", ""])[1]
        await asyncio.sleep(3)
        import ssl
        tls = ssl.create_default_context(cafile=str(next(Path(data).rglob("ca*.crt"), None) or next(Path(data).rglob("*ca*.pem"))))
        base = "https://localhost:%d" % port
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=tls), headers={"Origin": base}) as http:
            r = Recorder(folder, base, http)
            print("setup", (await r.call("POST", "setup", {"code": code, "password": "demo demo demo", "call": "OE4JHW", "remember": False}))[0])
            await r.call("POST", "guided", {"done": True})
            settings = (await r.call("GET", "settings"))[1]
            print("station", (await r.call("PUT", "station", {**settings["station"], "call": "OE4JHW", "locator": "JN87dq", "country": "AT", "iaru": "1", "itu": "28", "cq": "15", "timezone": "Europe/Vienna", "units": "km", "name": "", "qth": ""})))
            usual = settings["rig"], settings["rotor"], settings["antenna"], settings["sdr"], settings["tx"]
            radio = next(m for m in (await r.call("GET", "models"))[1] if m["id"] == 1042)
            for path, data_ in (("rig", {**usual[0], "model": radio["id"], "port": "/dev/simulation0", "baud": 38400}),
                                ("rotor", {**usual[1], "enabled": True, "model": 603, "port": "/dev/simulation2", "baud": 9600, "overlap": 45, "park": 0}),
                                ("antenna", {**usual[2], "enabled": True, "port": "/dev/simulation3"}), ("audio", {"device": "sim:codec"}),
                                ("sdr", {**usual[3], "enabled": True, "source": "sdr", "device": "driver=sdrplay,serial=SIM1", "name": "SDRplay RSP1A (Simulation)", "span": 100000}),
                                ("tx", {**usual[4], "enabled": True})):
                print(path, (await r.call("PUT", path, data_))[0])
            await r.call("POST", "winlink/connect", {"profile": "p0", "modem": "sim", "lang": "en"})
            async with http.post(base + "/api/log/import", data=invented_log(1400).encode()) as answer:
                print("log", (await answer.text()).splitlines()[-1])
            await asyncio.sleep(20)  # spots come in
            await r.keep("models/%d" % radio["id"])
            r.answers["bands"] = [list(b) for b in bands.BANDS]
            r.answers["places"] = {page: {b[0]: places.place(page, b[0], 1, mode) for b in bands.BANDS} for page, mode in (("phone", ""), ("cw", ""), ("ft", "FT8"), ("psk", "BPSK31"), ("rtty", ""), ("sstv", ""), ("freedv", ""), ("js8", ""), ("wspr", "WSPR"))}
            for path in ("me settings models about spots xota weather busy leave draft filters eq cw rtty psk system update sets backup webcam sdr winlink?since=0 album forms worked lotw lines".split()):
                await r.keep(path)
            for kind in ("pactor", "packet", "varahf", "varafm", "ardop"):
                await r.keep("gateways/%s/own" % kind)
                await r.keep("gateways/%s" % kind)
            r.answers["awards"], book = {}, awards.Awards(next(Path(data).rglob("logbook.sqlite3")))
            await r.keep("awards?mode=&by=both&band=")
            for award in awards.AWARDS:  # the table comes from here, the counting is done by demo.js
                got = (await r.call("GET", "awards/%s?mode=&by=both&band=" % award[0]))[1]
                book._read("JN87DQ")
                r.answers["awards"][award[0]] = {"rows": [{k: v for k, v in row.items() if k != "cells" and v != ""} for row in got["rows"]], "total": got["total"],
                                                 "keys": {q["id"]: keys if keys is None else sorted(keys) for q in book.rows for keys in (award[3](q),) if keys is None or keys}}
            r.answers["kinds"] = {q["id"]: awards.class_of(q) for q in book.rows}
            book.close()
            r.answers["log"] = [{k: v for k, v in q.items() if v not in ("", None) and k != "owner"} for q in sum([(await r.call("GET", "log?limit=500&skip=%d" % n))[1]["rows"] for n in (0, 500, 1000)], [])]
            for page, seconds in PAGES.items():
                r.answers["state_" + page] = await r.page(page, seconds)
            await r.keep("sstv")
            await r.keep("wspr")
            await r.keep("lines")
            pictures = (r.answers["sstv"] or {}).get("pictures", [])
            for p in pictures:
                await r.raw("sstv/picture/" + p["id"], "sstv-%s.jpg" % p["id"])
            for box in ("in", "out", "sent", "drafts", "archive", "trash"):
                got = (await r.call("GET", "winlink/%s?since=0" % box))[1]
                if got:
                    r.answers["winlink/%s?since=0" % box] = got
                    for row in got["rows"] if isinstance(got, dict) else got:
                        await r.keep("winlink/%s/%s" % (box, row["mid"]))
            (folder / "answers.json").write_text(json.dumps(r.answers, ensure_ascii=False, separators=(",", ":")), "utf-8")
    finally:
        server.terminate()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
