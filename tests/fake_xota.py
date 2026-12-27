"""The spot servers of BOTA, POTA, TOTA and WWFF, with entries in the form the real ones send."""

import datetime
import json

from aiohttp import web


def files(now):
    def ago(minutes):
        return now - datetime.timedelta(minutes=minutes)
    iso = "%Y-%m-%dT%H:%M:%S"
    return {
        "pota": json.dumps([
            {"spotId": 1, "activator": "OE1ABC/P", "frequency": "14244", "mode": "SSB", "reference": "AT-0001", "name": "Donau-Auen", "locationDesc": "AT-NO", "spotTime": ago(5).strftime(iso), "spotter": "DL1XYZ", "comments": "59 <b>loud</b>"},
            {"spotId": 2, "activator": "KH6ABC", "frequency": "14066.5", "mode": "CW", "reference": "US-0052", "name": "Hawaii Volcanoes", "locationDesc": "US-HI", "spotTime": ago(9).strftime(iso), "spotter": "W1AW", "comments": None},
            {"spotId": 3, "activator": "W1ABC", "frequency": "7032", "mode": "CW", "reference": "US-1234", "name": "Gone", "locationDesc": "US-ME", "spotTime": ago(20).strftime(iso), "spotter": "W1AW", "comments": "cq"},
            {"spotId": 4, "activator": "W1ABC", "frequency": "7032", "mode": "CW", "reference": "US-1234", "name": "Gone", "locationDesc": "US-ME", "spotTime": ago(3).strftime(iso), "spotter": "W1AW", "comments": "QRT tnx"},
            {"spotId": 5, "activator": "W9ABC", "frequency": "", "mode": "", "reference": "US-1"}, {"broken": True}]),
        "wwff": json.dumps([
            {"id": 1, "activator": "OE1ABC/P", "frequency_khz": 14244.2, "mode": "SSB", "reference": "OEFF-0005", "reference_name": "Donau-Auen", "remarks": "", "spotter": "DL1XYZ", "spot_time": int(ago(6).timestamp())},
            {"id": 2, "activator": "PY2ABC", "frequency_khz": 28074, "mode": "OTHER", "reference": "PYFF-0569", "reference_name": "Parque", "remarks": "", "spotter": "PY1AA", "spot_time": int(ago(30).timestamp())},
            {"id": 3, "activator": "F5ABC", "frequency_khz": 7144, "mode": "SSB", "reference": "FFF-0001", "reference_name": "Old", "remarks": "", "spotter": "F1AA", "spot_time": int(ago(200).timestamp())}]),
        "bota": json.dumps([
            {"call": "M0ABC/P", "comment": "CQ", "freq": 7.16, "mode": None, "spotter": "G4AAA", "time": ago(2).strftime(iso) + ".313Z", "type": "Live", "references": [{"reference": "B/G-2114", "name": "Pillbox"}, {"reference": "B/G-2115", "name": "Pillbox 2"}]},
            {"call": "M0TST", "comment": "", "freq": 7.1, "mode": "SSB", "spotter": "G4AAA", "time": ago(2).strftime(iso) + ".313Z", "type": "Test", "references": [{"reference": "B/G-0001", "name": "x"}]},
            {"call": "M0QRT", "comment": "", "freq": 7.1, "mode": "SSB", "spotter": "G4AAA", "time": ago(2).strftime(iso) + ".313Z", "type": "QRT", "references": [{"reference": "B/G-0002", "name": "x"}]}]),
        "tota": json.dumps({"updated": "2026-12-27 16:19:14", "spots": [{"time": ago(37).strftime("%H:%M"), "call": "OK1ABC", "ref": "OKR-0502", "freq": "145525.000", "comment": "FM CQ TOTA"}]}),
    }


class FakeSpots:
    def __init__(self):
        self.asked, self.down = [], set()

    async def answer(self, request):
        name = request.path.strip("/")
        self.asked.append(name)
        if name in self.down:
            return web.Response(status=503)
        return web.Response(text=files(datetime.datetime.now(datetime.timezone.utc))[name], content_type="text/html")

    async def start(self, port):
        app = web.Application()
        app.router.add_get("/{path:.*}", self.answer)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()
        return {name: "http://127.0.0.1:%d/%s" % (port, name) for name in ("bota", "pota", "tota", "wwff")}
