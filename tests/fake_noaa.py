"""What services.swpc.noaa.gov answered on 27 December 2026, shortened."""

import json

from aiohttp import web

SUN = """:Product: Daily Solar Data            DSD.txt
#  Date     10.7cm Number  Hemis. Regions Field   Flux   C  M  X  S  1  2  3
2026 12 14   98     42      240      0    -999      *   0  0  0  1  0  0  0
2026 12 15   93     38       50      1    -999      *   0  0  0  0  0  0  0
2026 12 16   89     25       30      0    -999      *   0  0  0  0  0  0  0
2026 12 17   86     30       50      0    -999      *   0  0  0  0  0  0  0
2026 12 18   86     55       50      2    -999      *   0  0  0  1  0  0  0
2026 12 19   84     43       40      0    -999      *   0  0  0  0  0  0  0
2026 12 20   82     35       40      0    -999      *   0  0  0  0  0  0  0
2026 12 21   84     27       40      0    -999      *   0  0  0  0  0  0  0
2026 12 22   87     15       40      0    -999      *   0  0  0  0  0  0  0
2026 12 23   88     25       40      1    -999      *   0  0  0  1  0  0  0
2026 12 24   92     24       90      1    -999      *   1  0  0  1  0  0  0
2026 12 25   96     24      100      0    -999      *   0  0  0  0  0  0  0
2026 12 26   92     52      180      3    -999      *   4  0  0  1  0  0  0
"""
EARTH = """:Product: Daily Geomagnetic Data          DGD.txt
2026 12 14     8  2 2 3 2 2 2 2 2    12  0 1 1 4 4 3 3 2    10      2.67 2.67 2.33 2.33 2.00 2.67 2.33 2.67
2026 12 15    10  1 2 3 4 2 2 1 2    24  1 2 4 6 5 3 2 2    13      2.00 3.33 3.33 3.67 2.33 2.33 2.00 3.00
2026 12 16     5  1 1 2 2 2 2 1 1    11  2 1 2 5 2 2 2 0     7      1.67 2.33 2.00 2.33 1.33 2.00 1.67 1.67
2026 12 17     4  2 1 1 1 1 2 0 2     4  0 0 1 2 3 2 0 1     5      1.67 1.33 1.33 1.33 1.33 1.67 0.33 2.33
2026 12 18     2  1 1 2 0 1 0 0 0     2  1 0 1 0 1 1 0 0     4      0.33 1.00 1.67 0.67 0.33 1.00 1.00 0.67
2026 12 19     4  0 1 1 3 1 0 1 1     3  0 0 0 3 1 1 1 0     5      0.67 1.00 1.00 2.67 0.67 1.00 2.00 1.33
2026 12 20     4  1 1 1 0 1 1 2 2     3  1 0 3 0 0 1 1 1     6      1.67 1.00 1.33 0.33 0.67 1.00 1.33 3.00
2026 12 21     5  1 2 1 2 2 1 1 1     7  1 1 2 4 1 1 1 1     7      2.33 2.33 1.00 2.33 1.33 1.67 2.00 1.33
2026 12 22     1  0 1 1 0 0 0 0 0     0  0 0 0 0 0 1 0 0     3      0.33 1.00 1.00 0.67 0.33 0.33 0.67 0.67
2026 12 23    11  0 0 1 1 3 4 3 4    22  0 0 0 2 5 6 4 3    16      0.67 0.67 1.33 1.67 3.33 4.67 3.67 4.33
2026 12 24    33  4 5 4 4 4 5 5 3    67  3 5 6 6 7 6 6 3    44      4.33 5.67 4.67 4.00 4.67 5.33 5.67 3.67
2026 12 25     8  2 2 3 2 2 2 2 2    20  2 2 4 5 5 3 1 2    14      3.33 2.67 3.33 2.33 3.00 2.67 2.33 3.00
2026 12 26     4  1 1 1 1 1 1 2 2     6  1 0 2 3 2 2 1 1     5      1.00 1.00 1.33 1.00 0.67 1.33 2.33 1.67
2026 12 27    -1  1 2 1 1-1-1-1-1    -1  0 0 1 4-1-1-1-1     5      1.33 1.33 1.33 1.33-1.00-1.00-1.00-1.00
"""
OUTLOOK = """:Product: 27-day Space Weather Outlook Table 27DO.txt
#  Date       10.7 cm      A Index    Kp Index
2026 Dec 21      80          25          5
2026 Dec 26      84          15          4
2026 Dec 27      84           8          3
2026 Dec 28      90           5          2
2026 Dec 29     100           5          2
2026 Dec 30     110           5          2
2026 Dec 31     120          10          4
2027 Jan 01     125           8          3
2027 Jan 02     125           8          3
2027 Jan 03     120           5          2
2027 Jan 04     120           5          2
2027 Jan 05     120           5          2
2027 Jan 06     120           5          2
2027 Jan 07     110           8          3
2027 Jan 08     105           8          3
2027 Jan 09     105           5          2
2027 Jan 10     100          12          4
2027 Jan 11      95          12          4
2027 Jan 12      90           5          2
2027 Jan 13      85           5          2
2027 Jan 14      85           5          2
2027 Jan 15      85           5          2
2027 Jan 16      85           5          2
"""
POWER = """#Aurora Hemispheric Power Tabular Values
2026-12-27_14:40    2026-12-27_15:43      21      19
2026-12-27_14:45    2026-12-27_15:48      22      19
"""
TIME = "2026-12-27T14:45:00Z"
FILES = {
    "/text/daily-solar-indices.txt": SUN, "/text/daily-geomagnetic-indices.txt": EARTH, "/text/27-day-outlook.txt": OUTLOOK, "/text/aurora-nowcast-hemi-power.txt": POWER,
    "/products/summary/solar-wind-speed.json": '[{"proton_speed": 390, "time_tag": "2026-12-27T14:47:00Z"}]',
    "/products/summary/solar-wind-mag-field.json": '[{"bt": 3, "bz_gsm": -2, "time_tag": "2026-12-27T14:47:00Z"}]',
    "/json/goes/primary/xray-flares-latest.json": '[{"time_tag": "2026-12-27T14:48:00Z", "satellite": 18, "current_class": "B4.5", "max_class": "B6.8"}]',
    "/json/goes/primary/integral-protons-plot-6-hour.json": json.dumps([{"time_tag": TIME, "satellite": 18, "flux": f, "energy": e} for f, e in ((0.3412, ">=10 MeV"), (0.24, ">=100 MeV"))]),
    "/json/goes/primary/integral-electrons-6-hour.json": json.dumps([{"time_tag": TIME, "satellite": 19, "flux": 3945.72, "energy": ">=2 MeV"}]),
    "/json/goes/primary/euvs-6-hour.json": json.dumps([{"time_tag": TIME, "satellite": 19, "line": line, "value": v, "au_factor": 0.967, "flags": {"eclipse": False, "lunar_transit": False, "geocorona": False}}
                                                       for _ in range(200) for line, v in (("256", 0.00011), ("284", 0.0000773), ("304", 0.000564))]),
    "/json/ovation_aurora_latest.json": json.dumps({"Data Format": "[Longitude, Latitude, Aurora]", "coordinates": [[lon, lat, 15 if abs(lat) >= 66 else 3] for lon in range(0, 360, 30) for lat in range(-90, 91)]}),
}


class FakeNoaa:
    def __init__(self):
        self.asked, self.down, self.density = [], False, lambda hour: 1.1e12 if 6 <= hour < 17 else 2.2e11

    async def answer(self, request):
        self.asked.append(request.path)
        if self.down:
            return web.Response(status=503)
        if request.path in FILES:
            raw, part = FILES[request.path].encode(), request.headers.get("Range")
            return web.Response(status=206, body=raw[-int(part.split("-")[1]):]) if part else web.Response(body=raw)
        if request.path.startswith("/products/glotec/geojson_2d_urt/glotec_icao_2") and request.path.endswith("500Z.geojson"):
            hour = int(request.path.split("T")[1][:2])
            return web.json_response({"type": "FeatureCollection", "features": [
                {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon + 2.5, lat + 1.25]},
                 "properties": {"tec": 8.1, "anomaly": 0, "hmF2": 260.0, "NmF2": self.density(hour) if lon == 15 and lat in (45, 47.5) else 1e10, "quality_flag": 0}}
                for lon in range(-180, 180, 5) for lat in [-90 + 2.5 * n for n in range(72)]]})
        return web.Response(status=404)

    async def start(self, port):
        app = web.Application()
        app.router.add_get("/{path:.*}", self.answer)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", port).start()
        return "http://127.0.0.1:%d" % port
