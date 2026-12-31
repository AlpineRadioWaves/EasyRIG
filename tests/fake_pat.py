"""Stands in for the program Pat: the same arguments, web address and WebSocket, but no Winlink behind it.

FAKE_PAT chooses what happens: good, login, refused, silent, crash, new (asks about the account first).
"""

import asyncio
import json
import os
import signal
import sys
from pathlib import Path

from aiohttp import web

MAIL = (b"Mid: ABCDEFGHIJKL\r\nBody: 7\r\nDate: 2026/12/27 10:00\r\nFile: 3 =?ISO-8859-1?q?B=E4r.txt?=\r\nFrom: SMTP:max@example.org\r\nMbo: SMTP\r\nSubject: =?ISO-8859-1?q?Gr=FC=DFe?=\r\n"
        b"To: OE1ABC\r\nType: Private\r\nX-Unread: true\r\n\r\nHallo \xfc\r\n\x00\x01\x02\r\n")
KIND = os.environ.get("FAKE_PAT", "good")
option = lambda name: sys.argv[sys.argv.index(name) + 1]
config = json.loads(Path(option("--config")).read_text())
box = Path(option("--mbox")) / config["mycall"]
pages, answers, stopped = set(), None, []


async def tell(**news):
    for ws in list(pages):
        await ws.send_json(news)


async def ws(request):
    page = web.WebSocketResponse()
    await page.prepare(request)
    await page.send_json({"MyCall": config["mycall"]})
    pages.add(page)
    async for msg in page:
        news = json.loads(msg.data)
        if "prompt_response" in news:
            await answers.put(news["prompt_response"])
    pages.discard(page)
    return page


async def connect(request):
    url = (await request.post())["url"]
    (box.parent / "seen.json").write_text(json.dumps({"url": url, "config": config, "mode": oct(Path(option("--config")).stat().st_mode & 0o777)}))
    if KIND == "crash":
        os.kill(os.getpid(), signal.SIGKILL)
    if KIND == "new":
        await tell(Prompt={"id": "7", "kind": "pre-account-activation", "message": ""})
        if (await answers.get())["value"] != "confirmed":
            return web.Response(status=500)
    print("2026/12/27 10:00:00 Connecting to wl2k (telnet)...", flush=True)
    await tell(Status={"dialing": True, "connected": False})
    if KIND == "refused":
        print("2026/12/27 10:00:00 Unable to establish connection to remote: dial tcp: refused", flush=True)
        return web.Response(status=500)
    if KIND == "silent":
        while not stopped:
            await asyncio.sleep(0.05)
        print("2026/12/27 10:00:00 Connect cancelled", flush=True)
        return web.Response(status=500)
    if KIND == "busy":
        await tell(Prompt={"id": "9", "kind": "busy-channel", "message": "Waiting for clear channel..."})
        if (await answers.get())["value"] != "continue":
            return web.Response(status=500)
    await tell(Status={"dialing": False, "connected": True})
    print("2026/12/27 10:00:00 Connected to OE3XEC (pactor)", flush=True)
    if KIND == "early":  # some PACTOR modems say so while they are still calling, and nobody answers
        await asyncio.sleep(float(os.environ.get("FAKE_SLOW", 0)))
        print(">FF", flush=True)
        print("2026/12/27 10:00:00 Exchange failed: connection lost", flush=True)
        return web.Response(status=500)
    print("[WL2K-5.0-B2FWIHJM$]", flush=True)
    await asyncio.sleep(float(os.environ.get("FAKE_SLOW", 0)))
    if KIND == "login":
        print("2026/12/27 10:00:00 Exchange failed: [1] Secure login failed - account password does not match.", flush=True)
        return web.Response(status=500)
    for path in sorted((box / "out").glob("*.b2f")):
        for sent in (10, 100):
            await tell(Progress={"mid": path.stem, "subject": "//WL2K P/ out", "bytes_total": 100, "bytes_transferred": sent, "sending": True, "receiving": False, "done": sent == 100})
        path.rename(box / "sent" / path.name)
    (box / "in" / "ABCDEFGHIJKL.b2f").write_bytes(MAIL)
    await tell(Progress={"mid": "ABCDEFGHIJKL", "subject": "Hi", "bytes_total": 9, "bytes_transferred": 9, "sending": False, "receiving": True, "done": True})
    await tell(UpdateMailbox=True)
    return web.json_response({"NumReceived": 1})


async def status(_):
    return web.json_response({"connected": False})


async def rmslist(request):
    """Two stations as Pat lists them, the closer one last."""
    if request.query["mode"] == "packet":
        return web.json_response([{"callsign": "OE1XIK-10", "gridsquare": "JN88EH", "distance": 5, "azimuth": 10, "modes": modes, "freq": {"hz": 144825000, "khz": 144825}} for modes in ("Packet 1200", "Packet 9600")])
    if request.query["mode"] in ("varahf", "varafm"):
        return web.json_response([{"callsign": "S57MK", "gridsquare": "JN76NE", "distance": 5, "azimuth": 10, "modes": modes, "freq": {"hz": 3591500, "khz": 3591.5}} for modes in ("VARA", "VARA 500", "Robust Packet")])
    if request.query["mode"] != "pactor":
        return web.Response(status=500)
    freq = lambda khz: {"hz": int(khz * 1000), "khz": khz, "desc": ""}
    return web.json_response([{"callsign": "OE3XEC", "gridsquare": "JN78LC", "distance": 145.2, "azimuth": 325.7, "modes": "Pactor 2,3,4", "freq": freq(3608.5), "dial": freq(3607)},
                              {"callsign": "OE6XPR", "gridsquare": "JN76US", "distance": 38.4, "azimuth": 359.8, "modes": "Pactor 2,3", "freq": freq(3598.5), "dial": freq(3597)}])


async def disconnect(request):
    stopped.append(1)
    return web.json_response({})


async def main():
    global answers
    answers = asyncio.Queue()
    app = web.Application()
    app.add_routes([web.get("/ws", ws), web.post("/api/connect", connect), web.post("/api/disconnect", disconnect), web.get("/api/status", status), web.get("/api/rmslist", rmslist)])
    runner = web.AppRunner(app)
    await runner.setup()
    host, port = config["http_addr"].split(":")
    await web.TCPSite(runner, host, int(port)).start()
    await asyncio.sleep(60)

if __name__ == "__main__":
    asyncio.run(main())
