// The weather at the station: the small panel above the clock and the window behind it. Sun and moon are reckoned here, the rest comes from the server.
import { heaven, mapX } from "/static/map.js";
import { CITIES } from "/static/cities.js";

const RAD = Math.PI / 180;
/** Minutes ahead of UTC at this moment, or null if the browser does not know the zone. */
export function ahead(zone, now = new Date()) {
  try {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" }).formatToParts(now).map((x) => [x.type, Number(x.value)]));
    return Math.round((Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - Math.floor(now / 6e4) * 6e4) / 6e4);
  } catch { return null; }
}

// -- sun and moon -----------------------------------------------------------

const height = (body, at) => Math.asin(Math.sin(at.lat * RAD) * Math.sin(body.lat * RAD) + Math.cos(at.lat * RAD) * Math.cos(body.lat * RAD) * Math.cos((at.lon - body.lon) * RAD)) / RAD;
/** When it rises and sets on the day that begins at this time; either may be missing. edge: the height at which it counts. */
function riseSet(which, at, from, edge) {
  const up = (ms) => height(heaven(ms)[which], at) - edge, found = { rise: null, set: null };
  for (let ms = from, was = up(from); ms < from + 864e5; ms += 6e5) {
    const is = up(ms + 6e5), kind = was < 0 && is >= 0 ? "rise" : was >= 0 && is < 0 ? "set" : "";
    if (kind && !found[kind]) {
      let a = ms, b = ms + 6e5;
      while (b - a > 15e3) { const half = (a + b) / 2; if ((up(half) >= 0) === (is >= 0)) b = half; else a = half; }
      found[kind] = b;
    }
    was = is;
  }
  return found;
}
/** The beginning of the day in this zone. */
const dayOf = (ms, zone) => { const off = (ahead(zone, new Date(ms)) || 0) * 6e4; return Math.floor((ms + off) / 864e5) * 864e5 - off; };
export const sunTimes = (at, ms, zone) => riseSet("sun", at, dayOf(ms, zone), -0.833);
const moonTimes = (at, ms, zone) => riseSet("moon", at, dayOf(ms, zone), 0.125);
function nextFull(ms) {
  for (let at = ms, was = heaven(ms).waxing; at < ms + 31 * 864e5; at += 36e5) {
    const is = heaven(at + 36e5).waxing;
    if (was && !is) return at + 36e5;
    was = is;
  }
  return null;
}
function moonName({ lit, waxing }) { return lit < 0.03 ? "New" : lit > 0.97 ? "Full" : Math.abs(lit - 0.5) < 0.07 ? (waxing ? "First" : "Last") : waxing ? "Wax" : "Wane"; }

// -- signs and words ----------------------------------------------------------

const KINDS = { 0: "clear", 1: "part", 2: "part", 3: "cloud", 45: "fog", 48: "fog", 51: "drizzle", 53: "drizzle", 55: "drizzle", 56: "ice", 57: "ice", 61: "rain", 63: "rain", 65: "rain", 66: "ice", 67: "ice",
  71: "snow", 73: "snow", 75: "snow", 77: "snow", 80: "shower", 81: "shower", 82: "shower", 85: "snow", 86: "snow", 95: "storm", 96: "storm", 99: "storm" };
const kindOf = (code) => KINDS[code] || "cloud";
const CLOUD = "M7 17.500a4 4 0 0 1-.4-7.980A5.500 5.500 0 0 1 17.200 9a4.300 4.300 0 0 1-.4 8.500z", RAYS = "M12 1.800v2.400M12 19.800v2.400M1.800 12h2.400M19.800 12h2.400M4.800 4.800l1.700 1.700M17.500 17.500l1.700 1.700M4.800 19.200l1.700-1.700M17.500 6.500l1.700-1.700";
export function sign(g, code, day, size = 24) {
  const kind = kindOf(code), up = "translate(0 -3)", sun = (move) => g("g", { transform: move }, g("path", { d: RAYS, class: "wsun line" }), g("circle", { cx: 12, cy: 12, r: 4.8, class: "wsun" })), moon = (move) => g("path", { d: "M19.500 14.800A8 8 0 0 1 9.200 4.500a8 8 0 1 0 10.300 10.300z", class: "wmoon", transform: move });
  const cloud = (move) => g("path", { d: CLOUD, class: "wcloud", transform: move || "" }), below = (d, cls) => g("path", { d, class: `${cls} line` });
  const parts = kind === "clear" ? [day ? sun("") : moon("")] : kind === "part" ? [day ? sun("translate(7.500 -1) scale(.68)") : moon("translate(8.500 -1) scale(.62)"), cloud("translate(-1 2.500)")]
    : kind === "cloud" ? [cloud()] : kind === "fog" ? [cloud(up), below("M4 17.500h16M6 21h12", "wfog")] : kind === "drizzle" ? [cloud(up), below("M9 18l-.5 1.500M14.500 18l-.5 1.500", "wrain")]
    : kind === "rain" ? [cloud(up), below("M8 17.500l-1.300 4M12.500 17.500l-1.300 4M17 17.500l-1.300 4", "wrain")] : kind === "shower" ? [day ? sun("translate(8 -2) scale(.6)") : moon("translate(9 -2) scale(.55)"), cloud("translate(-1 -1.500)"), below("M8 18l-1 3.500M13 18l-1 3.500", "wrain")]
    : kind === "storm" ? [cloud(up), g("path", { d: "M12.500 14.500l-3 4.300h2.600l-1.300 4 4.400-5.300h-2.700l1.500-3z", class: "wsun" })] : kind === "ice" ? [cloud(up), below("M8 17.500l-1.300 4", "wrain"), below("M14 17.500v4M12.300 18.500l3.400 2M15.700 18.500l-3.400 2", "wsnow")]
    : [cloud(up), below("M8 17.500v4M6.300 18.500l3.400 2M9.700 18.500l-3.400 2M16 17.500v4M14.300 18.500l3.400 2M17.700 18.500l-3.400 2", "wsnow")];
  return g("svg", { viewBox: "0 0 24 24", width: size, height: size, class: "wsign", "aria-hidden": "true" }, ...parts);
}
/** An arrow that flies with the wind. */
const arrow = (g, from, size = 16) => g("svg", { viewBox: "0 0 24 24", width: size, height: size, class: "warrow", "aria-hidden": "true" }, g("path", { d: "M12 2l5.500 19L12 17l-5.500 4z", transform: `rotate(${from + 180} 12 12)` }));
const raise = (g, up) => g("svg", { viewBox: "0 0 24 24", width: 20, height: 20, class: "wsign", "aria-hidden": "true" }, g("path", { d: "M6.500 17a5.500 5.500 0 0 1 11 0z", class: "wsun" }), g("path", { d: `M2 20.500h20${up ? "M12 9V2.500M9 5.500l3-3 3 3" : "M12 2.500V9M9 6l3 3 3-3"}`, class: "wsun line" }));

export function units(miles, lang) {
  const n = (x, digits = 0) => (x === null || x === undefined ? "–" : x.toLocaleString(lang, { maximumFractionDigits: digits, minimumFractionDigits: digits }).replace("-", "−"));
  const degrees = (c, f) => (c === null || c === undefined ? "–" : n(Math.round(f ? c * 1.8 + 32 : c) || 0)) + "°", [one, two] = miles ? ["F", "C"] : ["C", "F"];
  // Always both scales, the usual one first.
  return { n, temp: (c) => degrees(c, miles), first: (c) => degrees(c, miles) + one, other: (c) => degrees(c, !miles) + two, both: (c) => `${degrees(c, miles)}${one} / ${degrees(c, !miles)}${two}`, wind: miles ? "mph" : "km/h", speed: (k) => `${n(k === null || k === undefined ? k : miles ? k / 1.609344 : k)} ${miles ? "mph" : "km/h"}`, sight: (m) => (m === null || m === undefined ? "–" : miles ? `${n(m / 1609.344)} mi` : `${n(m / 1000)} km`), unit: `°${one} / °${two}` };
}

/** The small panel. got: gives what the server has said, home: the place, open: what a click does. */
export function weatherBar({ h, g, t, lang, live, got, home, zone, miles, open }) {
  const bar = h("section.panel.wbar", { role: "button", tabindex: 0, title: t("wtTitle"), "aria-label": t("wtTitle"), onclick: open, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } } });
  let drawn = "";
  live(() => {
    const at = home(), w = got(), now = w?.now, minute = Math.floor(Date.now() / 6e4), key = [at?.lat, at?.lon, w?.asked, now?.time, minute, miles()].join();
    bar.hidden = !at;
    if (!at || key === drawn) return;
    drawn = key;
    const u = units(miles(), lang), { rise, set } = sunTimes(at, Date.now(), zone()), clock = (ms) => (ms ? new Date(ms).toLocaleTimeString("en-GB", { timeZone: zone(), hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "–");
    bar.replaceChildren(h("span", { title: now ? t("wk_" + kindOf(now.code)) : t("wtNone") }, now && sign(g, now.code, now.day, 26), h("span.wboth", null, h("strong", null, now ? u.first(now.temp) : "–°"), now && h("span", null, u.other(now.temp)))),
      h("span", { title: t("wtWind") + (now ? `, ${t("wtGust")} ${u.speed(now.gusts)}` : "") }, now && now.from !== null && arrow(g, now.from), now ? u.speed(now.wind) : "–"),
      h("span", { title: t("wtUp") }, raise(g, true), clock(rise)), h("span", { title: t("wtDown") }, raise(g, false), clock(set)));
  });
  return bar;
}

// -- the window ---------------------------------------------------------------

const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
export function weatherWindow({ h, g, t, lang, api, got, home, zone, miles, name }) {
  const at = home(), u = units(miles, lang), body = h("div.wxin"), w = got() || {}, now = w.now, ms = Date.now();
  const clock = (time) => (time ? new Date(time).toLocaleTimeString("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "–");
  const { rise, set } = sunTimes(at, ms, zone), hours = (w.hours || []).filter((x) => x.time * 1000 > ms - 36e5), hour = hours[0] || {}, today = (w.days || [])[0] || {};
  const box = (area, title, ...inside) => h(`section.wcard.w-${area}`, null, h("h3", null, title), ...inside);
  const lines = (...rows) => h("dl", null, rows.map(([a, b]) => h("div", null, h("dt", null, a), h("dd", null, b))));
  const scale = (part, cls) => h("div.wscale." + cls, null, Object.assign(h("i"), { style: `left:${Math.min(98, Math.max(2, part * 100))}%` }));
  const small = (area, title, value, note, ...more) => box(area, title, h("strong.wbig", null, value), note && h("p", null, note), ...more);

  const head = h("div.whead", null, h("h2", null, name), h("div.wnow", null, now ? u.both(now.temp) : "–°"), h("div", null, now ? t("wk_" + kindOf(now.code)) : t("wtNone")),
    now && h("div", null, `${t("wtFeel")} ${u.both(now.feels)}   ↑ ${u.both(today.high)}   ↓ ${u.both(today.low)}`));

  // The next hours, with sunrise and sunset where they belong.
  let mode = "temp";
  const strip = h("div.whours"), heading = h("h3", null, t("wtHours")), pick = h("div.wpick", { role: "group" }, [["temp", t("wtTemp")], ["rain", t("wtRain")], ["wind", t("wtWind")]].map(([key, label]) => h("button", { type: "button", "aria-pressed": key === mode ? "true" : "false", onclick: (e) => {
    mode = key;
    for (const b of pick.children) b.setAttribute("aria-pressed", b === e.currentTarget ? "true" : "false");
    fill();
  } }, label)));
  const fill = () => {
    heading.textContent = `${t("wtHours")} (${{ temp: u.unit, rain: "%", wind: u.wind }[mode]})`;
    const cells = hours.slice(0, 25).map((x, i) => ({ at: x.time * 1000, cell: h("div", null, h("b", null, i ? clock(x.time * 1000) : t("wtNow")), mode === "wind" ? arrow(g, x.from || 0, 22) : sign(g, x.code, x.day, 28),
      h("strong", null, mode === "temp" ? u.temp(x.temp) : mode === "rain" ? `${u.n(x.chance)} %` : u.n(miles ? x.wind / 1.609344 : x.wind)), mode === "temp" && h("small", null, u.other(x.temp)), mode === "rain" && h("small", null, `${u.n(x.rain, 1)} mm`), mode === "wind" && h("small", null, `${t("wtGust")} ${u.n(miles ? x.gusts / 1.609344 : x.gusts)}`)) }));
    const tomorrow = sunTimes(at, ms + 864e5, zone), last = cells.at(-1)?.at || 0;
    for (const [time, up] of [[rise, true], [set, false], [tomorrow.rise, true], [tomorrow.set, false]]) if (time > ms && time < last) cells.push({ at: time, cell: h("div.wedge", null, h("b", null, clock(time)), raise(g, up), h("strong", null, t(up ? "wtUp" : "wtDown"))) });
    strip.replaceChildren(...cells.sort((a, b) => a.at - b.at).map((c) => c.cell));
  };
  if (hours.length) fill(); else strip.append(h("p", null, t("wtNone")));

  const days = w.days || [], low = Math.min(...days.map((d) => d.low ?? 99)), high = Math.max(...days.map((d) => d.high ?? -99)), part = (x) => (x - low) / Math.max(1, high - low) * 100;
  const list = h("section.wcard.w-days", null, h("h3", null, t("wtDays")), days.map((d, i) => {
    const wet = d.chance >= 10 && h("small", null, `${d.chance} %`), from = part(d.low), to = part(d.high);
    return h("div.wxday", null, h("b", null, i ? new Date((d.time + (w.offset || 0)) * 1000).toLocaleDateString(lang, { weekday: "short", timeZone: "UTC" }) : t("wtToday")), h("span", { title: t("wk_" + kindOf(d.code)) }, sign(g, d.code, 1, 26), wet), h("span.quiet", null, u.temp(d.low), h("small", null, u.other(d.low))),
      h("div.wrange", null, Object.assign(h("i"), { style: `left:${from}%;right:${100 - to}%` }), !i && now && Object.assign(h("em"), { style: `left:${Math.min(100, Math.max(0, part(now.temp)))}%` })), h("strong", null, u.temp(d.high), h("small", null, u.other(d.high))));
  }));

  const dial = (from, speed) => g("svg", { viewBox: "0 0 120 120", class: "wdial", role: "img", "aria-label": `${from}°` }, ...Array.from({ length: 60 }, (_, i) => g("path", { d: "M60 10v6", transform: `rotate(${i * 6} 60 60)`, class: i % 15 ? "" : "main" })),
    ...[["N", 60, 31], [t("cE"), 93, 64], ["S", 60, 97], ["W", 27, 64]].map(([word, x, y]) => g("text", { x, y }, word)), g("path", { d: "M60 6l6 13h-4.500v82h-3V19H54z", class: "needle", transform: `rotate(${from + 180} 60 60)` }), g("circle", { cx: 60, cy: 60, r: 20, class: "hub" }), g("text", { x: 60, y: 66, class: "speed" }, u.n(miles ? speed / 1.609344 : speed)));
  const wind = box("wind", t("wtWind"), now ? h("div.wtwo", null, lines([t("wtWind"), u.speed(now.wind)], [t("wtGust"), u.speed(now.gusts)], [t("wtDir"), `${u.n(now.from)}° ${POINTS[Math.round((now.from || 0) / 22.5) % 16].replaceAll("E", t("cE"))}`]), dial(now.from || 0, now.wind)) : h("p", null, "–"));

  const aqi = w.air?.aqi ?? null, level = aqi === null ? 0 : [20, 40, 60, 80, 100, Infinity].findIndex((x) => aqi <= x) + 1;
  const air = small("air", t("wtAir"), u.n(aqi), aqi === null ? t("wtNone") : t("wa_" + level), aqi !== null && scale(aqi / 110, "aqi"), aqi !== null && h("p.quiet", null, `PM2.5 ${u.n(w.air.pm25)}, PM10 ${u.n(w.air.pm10)}, O₃ ${u.n(w.air.ozone)}, NO₂ ${u.n(w.air.no2)} µg/m³`));

  const moon = heaven(ms), full = nextFull(ms), hangs = moonTimes(at, ms, zone), wide = 40 * Math.abs(1 - 2 * moon.lit), right = moon.waxing === at.lat >= 0 ? 1 : 0;
  const disc = g("svg", { viewBox: "0 0 84 84", class: "wmoondisc", "aria-hidden": "true" }, g("circle", { cx: 42, cy: 42, r: 40, class: "dark" }), g("path", { d: `M42 2A40 40 0 0 ${right} 42 82A${wide} 40 0 0 ${moon.lit > 0.5 ? right : 1 - right} 42 2Z`, class: "lit" }));
  const luna = box("moon", t("wm_" + moonName(moon)), h("div.wtwo", null, lines([t("wtLit"), `${u.n(moon.lit * 100)} %`], [t("wtMoonUp"), clock(hangs.rise)], [t("wtMoonDown"), clock(hangs.set)], [t("wtFull"), full ? new Date(full).toLocaleDateString(lang, { day: "numeric", month: "short", timeZone: zone }) : "–"]), disc));

  // How high the sun stands during this day.
  const from = dayOf(ms, zone), way = Array.from({ length: 97 }, (_, i) => height(heaven(from + i * 9e5).sun, at)), top = Math.max(Math.abs(Math.max(...way)), Math.abs(Math.min(...way)), 10), y = (deg) => 40 - deg / top * 34, stands = height(moon.sun, at);
  const sun = box("sun", t("wtSun"), lines([t("wtUp"), clock(rise)], [t("wtDown"), clock(set)]), g("svg", { viewBox: "0 0 200 80", class: "wpath", "aria-hidden": "true" }, g("path", { d: "M" + way.map((deg, i) => `${(i / 96 * 200).toFixed(1)} ${y(deg).toFixed(1)}`).join("L") }), g("path", { d: "M0 40H200", class: "horizon" }), g("circle", { cx: (ms - from) / 864e5 * 200, cy: y(stands), r: 5, class: stands > -0.8 ? "up" : "down" })));
  const uv = hour.uv ?? null, burn = uv === null ? 0 : uv < 3 ? 1 : uv < 6 ? 2 : uv < 8 ? 3 : uv < 11 ? 4 : 5;

  // The radar in the usual projection of web maps.
  const canvas = h("canvas"), when = h("span.quiet"), radar = box("radar", t("wtRadar"), canvas, h("p", null, when));
  const draw = async () => {
    const [{ LAND, BORDERS }, rain] = await Promise.all([import("/static/coast.js"), api("GET", "local/rain").catch(() => null)]);
    if (!canvas.isConnected) return;
    const W = canvas.clientWidth || 340, H = canvas.clientHeight || 420, sharp = Math.min(2, devicePixelRatio || 1), world = 8192, c = canvas.getContext("2d");
    const X = (lon) => (lon + 180) / 360 * world, Y = (lat) => (1 - Math.asinh(Math.tan(Math.max(-84, Math.min(84, lat)) * RAD)) / Math.PI) / 2 * world, x0 = X(at.lon) - W / 2, y0 = Y(at.lat) - H / 2;
    canvas.width = W * sharp;
    canvas.height = H * sharp;
    c.scale(sharp, sharp);
    c.fillStyle = "#1c3c58";
    c.fillRect(0, 0, W, H);
    const trace = (text, close) => {
      c.beginPath();
      for (const line of text.split("|")) {
        const steps = line.match(/-?\d+/g);
        let lon = 0, lat = 0;
        for (let i = 0; i < steps.length; i += 2) {
          lon += Number(steps[i]) / 50; lat += Number(steps[i + 1]) / 50;
          const x = X(lon) - x0, yy = Y(lat) - y0;
          if (i) c.lineTo(x, yy); else c.moveTo(x, yy);
        }
        if (close) c.closePath();
      }
    };
    trace(LAND, true);
    c.fillStyle = "#54685f";
    c.fill("evenodd");
    trace(BORDERS, false);
    c.strokeStyle = "rgba(220, 230, 235, .55)";
    c.lineWidth = 0.8;
    c.stroke();
    if (rain) {
      const size = world / 2 ** rain.zoom;
      c.globalAlpha = 0.85;
      const shown = await Promise.all(Array.from({ length: 9 }, (_, i) => new Promise((done) => {
        const img = new Image();
        img.onload = () => { c.drawImage(img, (rain.x + i % 3) * size - x0, (rain.y + Math.floor(i / 3)) * size - y0, size, size); done(1); };
        img.onerror = () => done(0);
        img.src = `/api/local/rain/${i}?${rain.time}`;
      })));
      c.globalAlpha = 1;
      when.textContent = shown.some(Boolean) ? `${clock(rain.time * 1000)}` : t("wtNone");
    } else when.textContent = t("wtNone");
    c.font = "600 12px B612, sans-serif";
    c.lineWidth = 3;
    c.strokeStyle = "rgba(15, 25, 32, .8)";
    const word = (text, x, yy) => { c.strokeText(text, x, yy); c.fillText(text, x, yy); };
    for (const [en, de, lat, lon] of CITIES) {
      const x = X(lon) - x0, yy = Y(lat) - y0;
      if (x < 5 || x > W - 50 || yy < 12 || yy > H - 8 || Math.hypot(x - W / 2, yy - H / 2) < 24) continue;
      c.fillStyle = "#fff";
      c.beginPath(); c.arc(x, yy, 2.5, 0, 7); c.fill();
      word(lang === "de" && de ? de : en, x + 6, yy + 4);
    }
    c.fillStyle = "#ffb454";
    c.beginPath(); c.arc(W / 2, H / 2, now ? 21 : 15, 0, 7); c.fill();
    c.fillStyle = "#15181b";
    c.textAlign = "center";
    if (now) { c.fillText(u.first(now.temp), W / 2, H / 2 - 2); c.fillText(u.other(now.temp), W / 2, H / 2 + 11); } else c.fillText("+", W / 2 + 1, H / 2 + 4);
  };
  const by = (text, url) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);
  body.append(head, h("section.wcard.w-hours", null, h("div.row.apart", null, heading, pick), strip),
    h("div.wcol", null, air, wind, luna, h("div.wpair", null, sun, small("uv", t("wtUv"), u.n(uv), uv === null ? "" : t("wu_" + burn), uv !== null && scale(uv / 12, "uv")))), list,
    h("div.wcol", null, radar, h("div.wpair", null, small("feel", t("wtFeel"), now ? u.both(now.feels) : "–"), small("hum", t("wtHum"), now ? `${u.n(now.humidity)} %` : "–", `${t("wtDew")} ${u.both(hour.dew)}`), small("press", t("wtPress"), now ? u.n(now.pressure) : "–", "hPa"), small("sight", t("wtSight"), u.sight(hour.sight)))),
    h("p.wby", null, by("Weather data by Open-Meteo.com", "https://open-meteo.com/"), " (CC BY 4.0), ", by("Radar by RainViewer", "https://www.rainviewer.com/"), w.asked ? `, ${clock(w.asked * 1000)}` : ""));
  body.classList.add(now && !now.day ? "night" : !now || ["clear", "part"].includes(kindOf(now.code)) ? "fair" : "dull");
  return { box: body, start: () => draw().catch(() => { when.textContent = t("wtNone"); }) };
}
