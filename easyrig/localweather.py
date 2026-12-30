"""The weather at the station: Open-Meteo for the forecast and the air, RainViewer for the radar picture.

Nothing is fetched in the background: only while a page of EasyRIG is open and what is known is old.
The services get the place of the station, rounded to about a kilometre, and nothing else.
"""

import asyncio
import json
import logging
import math
import time
from urllib.parse import urlencode, urlsplit

import aiohttp

from . import __version__
from .weather import place

log = logging.getLogger("easyrig.localweather")
FORECAST = "https://api.open-meteo.com/v1/forecast"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
RADAR = "https://api.rainviewer.com/public/weather-maps.json"
RADAR_HOST = ".rainviewer.com"
AGES = {"forecast": 900, "air": 3600, "radar": 300}  # seconds until it is asked again
KEEP = 3 * 3600  # seconds, after that it is no longer the weather of now
AGAIN = 120  # seconds after a failure
MOST = 2_000_000  # bytes
ZOOM = 5  # one picture of the radar is 11.25 degrees wide
NOW = {"temp": "temperature_2m", "feels": "apparent_temperature", "humidity": "relative_humidity_2m", "day": "is_day", "rain": "precipitation", "code": "weather_code",
       "clouds": "cloud_cover", "pressure": "pressure_msl", "wind": "wind_speed_10m", "from": "wind_direction_10m", "gusts": "wind_gusts_10m"}
HOUR = {"temp": "temperature_2m", "chance": "precipitation_probability", "rain": "precipitation", "code": "weather_code", "wind": "wind_speed_10m", "from": "wind_direction_10m",
        "gusts": "wind_gusts_10m", "day": "is_day", "dew": "dew_point_2m", "sight": "visibility", "uv": "uv_index"}
DAY = {"code": "weather_code", "high": "temperature_2m_max", "low": "temperature_2m_min", "chance": "precipitation_probability_max", "rain": "precipitation_sum", "uv": "uv_index_max",
       "gusts": "wind_gusts_10m_max"}
AIRS = {"aqi": "european_aqi", "pm10": "pm10", "pm25": "pm2_5", "ozone": "ozone", "no2": "nitrogen_dioxide"}


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def table(part, names):
    """Lists below each other become one entry for each time."""
    times = part["time"]
    if not isinstance(times, list) or not times or not all(number(t) for t in times):
        raise ValueError("no times")
    columns = {key: part.get(name) if isinstance(part.get(name), list) else [] for key, name in names.items()}
    return [{"time": t, **{key: number(column[i]) if i < len(column) else None for key, column in columns.items()}} for i, t in enumerate(times[:400])]


def parse_forecast(text):
    data = json.loads(text)
    now = {"time": number(data["current"]["time"]), **{key: number(data["current"].get(name)) for key, name in NOW.items()}}
    if now["temp"] is None:
        raise ValueError("no temperature")
    return {"offset": int(data.get("utc_offset_seconds") or 0), "now": now, "hours": table(data["hourly"], HOUR)[:48], "days": table(data["daily"], DAY)[:10]}


def parse_air(text):
    current = json.loads(text)["current"]
    return {key: number(current.get(name)) for key, name in AIRS.items()}


def parse_radar(text):
    data = json.loads(text)
    host, last = str(data["host"]), data["radar"]["past"][-1]
    where, path = urlsplit(host), str(last["path"])
    if where.scheme != "https" or not (where.hostname or "").endswith(RADAR_HOST) or not path.startswith("/"):
        raise ValueError("host")
    return {"time": int(last["time"]), "url": host + path}


class LocalWeather:
    def __init__(self, config):
        self.config = config
        self._known, self._tried, self._tiles, self._locks = {}, {}, {}, {}

    def where(self):
        at = place(self.config["station"]["locator"])
        return at and (round(at[0], 2), round(at[1], 2))

    async def _load(self, url):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), trust_env=True, headers={"User-Agent": "EasyRIG/" + __version__}) as http, http.get(url, allow_redirects=False) as answer:
            if answer.status != 200:
                raise ValueError("status %d" % answer.status)
            raw = b""
            async for part in answer.content.iter_chunked(65536):
                raw += part
                if len(raw) > MOST:
                    raise ValueError("too long")
            return raw

    async def _get(self, name, url, parse):
        """What is known, renewed if it is old. Several pages at once ask only once."""
        key = (name, self.where())
        async with self._locks.setdefault(name, asyncio.Lock()):
            now = time.monotonic()
            if (key not in self._known or now - self._known[key][0] > AGES[name]) and now - self._tried.get(key, -AGAIN) >= AGAIN:
                try:
                    got = parse((await self._load(url)).decode("utf-8", "replace"))
                    self._known = {k: v for k, v in self._known.items() if k[0] != name}  # that of another place is of no use
                    self._known[key] = (now, time.time(), got)
                    self._tried.pop(key, None)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as err:
                    log.warning("%s: %s", name, str(err)[:200] or type(err).__name__)
                    self._tried[key] = now
        kept = self._known.get(key)
        return kept if kept and time.monotonic() - kept[0] < KEEP else None

    async def report(self):
        at = self.where()
        if not at:
            return {"place": None}
        here = {"latitude": at[0], "longitude": at[1]}
        forecast, air = await asyncio.gather(
            self._get("forecast", FORECAST + "?" + urlencode({**here, "current": ",".join(NOW.values()), "hourly": ",".join(HOUR.values()), "daily": ",".join(DAY.values()),
                                                                 "timezone": "auto", "timeformat": "unixtime", "forecast_days": 10, "forecast_hours": 26}, safe=","), parse_forecast),
            self._get("air", AIR + "?" + urlencode({**here, "current": ",".join(AIRS.values())}, safe=","), parse_air))
        return {"place": at, "asked": int(forecast[1]) if forecast else 0, **(forecast[2] if forecast else {}), "air": air[2] if air else None}

    # -- the radar ----------------------------------------------------------

    def corner(self):
        """The picture in the upper left corner of nine, with the station in the middle one."""
        lat, lon = self.where()
        lat, size = math.radians(max(-84, min(84, lat))), 2 ** ZOOM
        x, y = (lon + 180) / 360 * size, (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * size
        return int(x) - 1, max(0, min(size - 3, int(y) - 1))

    async def radar(self):
        if not self.where():
            return None
        got = await self._get("radar", RADAR, parse_radar)
        if not got or time.time() - got[2]["time"] > KEEP:
            return None
        x, y = self.corner()
        return {"time": got[2]["time"], "zoom": ZOOM, "x": x, "y": y}

    async def tile(self, number):
        """One of the nine pictures, from the upper left to the lower right."""
        if not self.where() or not await self.radar():
            return None
        url, (x, y) = self._known[("radar", self.where())][2]["url"], self.corner()
        key = "%s/512/%d/%d/%d/2/1_1.png" % (url, ZOOM, (x + number % 3) % 2 ** ZOOM, y + number // 3)
        if key not in self._tiles:
            try:
                raw = await self._load(key)
                if not raw.startswith(b"\x89PNG"):
                    raise ValueError("no picture")
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
                log.warning("radar: %s", str(err)[:200] or type(err).__name__)
                return None
            self._tiles = {k: v for k, v in self._tiles.items() if k.startswith(url)}  # the older ones are not needed any more
            self._tiles[key] = raw
        return self._tiles[key]
