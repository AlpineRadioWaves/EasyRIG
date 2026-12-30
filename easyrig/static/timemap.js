// The map of the time zones: every place in the colour of its present distance to UTC, with the time in some cities.
import { LAND } from "/static/world.js";
import { worldMap } from "/static/map.js";
import tzlookup from "/static/tz.js";

// English name, German one if it differs, latitude, longitude; the first ones get their label before the others.
const CITIES = [["London", "", 51.5, -0.1], ["New York", "", 40.7, -74], ["Tokyo", "Tokio", 35.7, 139.7], ["Sydney", "", -33.9, 151.2], ["Los Angeles", "", 34.1, -118.2], ["Moscow", "Moskau", 55.8, 37.6],
  ["Vienna", "Wien", 48.2, 16.4], ["Beijing", "Peking", 39.9, 116.4], ["Delhi", "", 28.6, 77.2], ["São Paulo", "", -23.6, -46.6], ["Cape Town", "Kapstadt", -33.9, 18.4], ["Honolulu", "", 21.3, -157.9],
  ["Auckland", "", -36.8, 174.8], ["Dubai", "", 25.2, 55.3], ["Chicago", "", 41.9, -87.6], ["Denver", "", 39.7, -105], ["Anchorage", "", 61.2, -149.9], ["Halifax", "", 44.6, -63.6], ["Reykjavik", "", 64.1, -21.9],
  ["Nairobi", "", -1.3, 36.8], ["Lagos", "", 6.5, 3.4], ["Cairo", "Kairo", 30, 31.2], ["Buenos Aires", "", -34.6, -58.4], ["Lima", "", -12, -77], ["Perth", "", -32, 115.9], ["Singapore", "Singapur", 1.3, 103.8],
  ["Novosibirsk", "Nowosibirsk", 55, 82.9], ["Vladivostok", "Wladiwostok", 43.1, 131.9], ["Yakutsk", "Jakutsk", 62, 129.7], ["Azores", "Azoren", 37.7, -25.7], ["Caracas", "", 10.5, -66.9], ["Mexico City", "Mexiko-Stadt", 19.4, -99.1],
  ["Vancouver", "", 49.3, -123.1], ["Winnipeg", "", 49.9, -97.1], ["Toronto", "", 43.7, -79.4], ["St. John's", "", 47.6, -52.7], ["Nuuk", "", 64.2, -51.7], ["Madrid", "", 40.4, -3.7], ["Paris", "", 48.9, 2.4], ["Berlin", "", 52.5, 13.4],
  ["Rome", "Rom", 41.9, 12.5], ["Athens", "Athen", 38, 23.7], ["Istanbul", "", 41, 29], ["Kyiv", "Kiew", 50.5, 30.5], ["Helsinki", "", 60.2, 24.9], ["Stockholm", "", 59.3, 18.1], ["Lisbon", "Lissabon", 38.7, -9.1], ["Warsaw", "Warschau", 52.2, 21],
  ["Tehran", "Teheran", 35.7, 51.4], ["Karachi", "", 24.9, 67], ["Dhaka", "", 23.8, 90.4], ["Kathmandu", "", 27.7, 85.3], ["Colombo", "", 6.9, 79.9], ["Bangkok", "", 13.8, 100.5], ["Jakarta", "", -6.2, 106.8], ["Hong Kong", "Hongkong", 22.3, 114.2],
  ["Seoul", "", 37.6, 127], ["Manila", "", 14.6, 121], ["Darwin", "", -12.5, 130.8], ["Adelaide", "", -34.9, 138.6], ["Brisbane", "", -27.5, 153], ["Port Moresby", "", -9.4, 147.2], ["Nouméa", "", -22.3, 166.5], ["Suva", "", -18.1, 178.4],
  ["Apia", "", -13.8, -171.8], ["Papeete", "", -17.5, -149.6], ["Easter Island", "Osterinsel", -27.1, -109.4], ["Santiago", "", -33.4, -70.7], ["Bogotá", "", 4.7, -74.1], ["Manaus", "", -3.1, -60], ["Dakar", "", 14.7, -17.5],
  ["Casablanca", "", 33.6, -7.6], ["Addis Ababa", "Addis Abeba", 9, 38.7], ["Johannesburg", "", -26.2, 28], ["Kinshasa", "", -4.3, 15.3], ["Mauritius", "", -20.2, 57.5], ["Antananarivo", "", -18.9, 47.5], ["Riyadh", "Riad", 24.7, 46.7],
  ["Tashkent", "Taschkent", 41.3, 69.2], ["Yekaterinburg", "Jekaterinburg", 56.8, 60.6], ["Irkutsk", "", 52.3, 104.3], ["Magadan", "", 59.6, 150.8], ["Kamchatka", "Kamtschatka", 53, 158.7]];
// Seven colours in turn, so that neighbours differ clearly.
const COLOURS = [[214, 82, 84], [226, 148, 66], [214, 200, 82], [88, 168, 98], [86, 190, 196], [92, 116, 214], [196, 126, 206]];
const forHour = (hour) => COLOURS[((hour % 7) + 7) % 7];

/** Minutes ahead of UTC at this moment, or null if the browser does not know the zone. */
export function ahead(zone, now = new Date()) {
  try {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" }).formatToParts(now).map((x) => [x.type, Number(x.value)]));
    return Math.round((Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - Math.floor(now / 6e4) * 6e4) / 6e4);
  } catch { return null; }
}
export const zoneAt = (lat, lon) => { try { return tzlookup(lat, lon); } catch { return ""; } };
export const utcName = (min) => (min ? `UTC${min < 0 ? "−" : "+"}${Math.floor(Math.abs(min) / 60)}${min % 60 ? ":" + String(Math.abs(min) % 60).padStart(2, "0") : ""}` : "UTC");

const atSea = (hour) => (hour ? `Etc/GMT${hour > 0 ? "-" : "+"}${Math.abs(hour)}` : "Etc/GMT"); // the sign is the other way round there

export function timeMap({ h, g, t, lang, home, zone: own }) {
  const now = () => new Date(), clock = (zone, seconds) => now().toLocaleTimeString("en-GB", { timeZone: zone, hourCycle: "h23", hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}) });
  const offsets = new Map(), offset = (zone) => { if (!offsets.has(zone)) offsets.set(zone, ahead(zone)); return offsets.get(zone); };
  const cities = CITIES.map(([en, de, lat, lon]) => ({ name: lang === "de" && de ? de : en, also: en, lat, lon, zone: zoneAt(lat, lon) }));
  let chosen = own || Intl.DateTimeFormat().resolvedOptions().timeZone, marked = "", timer = 0;
  const { box, svg, dots, view, sky, look } = worldMap({ h, g }, t("tzMap"), home, (dot) => { marked = chosen = dot.city.zone; tell(dot.city.name); });
  // The whole world below, and the part in view as sharp as the screen shows it.
  const whole = g("image", { preserveAspectRatio: "none" }), part = g("image", { preserveAspectRatio: "none" }), before = svg.querySelector(".borders"), land = new Path2D(LAND);
  svg.insertBefore(whole, before);
  svg.insertBefore(part, before);
  svg.classList.add("zones");
  const paint = (image, x0, y0, w, high, wide) => {
    const W = Math.round(wide), H = Math.round(wide * high / w);
    if (!W || !H) return;
    const canvas = document.createElement("canvas"), all = document.createElement("canvas");
    canvas.width = all.width = W;
    canvas.height = all.height = H;
    const c = canvas.getContext("2d"), pixels = c.createImageData(W, H), d = pixels.data;
    for (let y = 0, i = 0; y < H; y++) {
      const lat = 90 - (y0 + (y + 0.5) / H * high) / 500 * 180;
      for (let x = 0; x < W; x++, i += 4) {
        const zone = tzlookup(lat, (x0 + (x + 0.5) / W * w) / 1000 * 360 - 180), min = offset(zone);
        // Zones with half hours are striped in the colours of both neighbours.
        const rgb = min === null ? [128, 128, 128] : forHour(min % 60 && (x + y) % 10 < 5 ? Math.ceil(min / 60) : Math.floor(min / 60));
        d[i] = rgb[0]; d[i + 1] = rgb[1]; d[i + 2] = rgb[2];
        d[i + 3] = marked && zone !== marked ? 95 : 235;
      }
    }
    all.getContext("2d").putImageData(pixels, 0, 0);
    // At sea it is the longitude that counts.
    for (let hour = -12; hour <= 12; hour++) {
      const at = (lon) => ((Math.max(-180, Math.min(180, lon)) + 180) / 360 * 1000 - x0) / w * W, left = at(hour * 15 - 7.5);
      c.globalAlpha = marked && marked !== atSea(hour) ? 0.12 : marked ? 0.6 : 0.25;
      c.fillStyle = `rgb(${forHour(hour)})`;
      c.fillRect(left, 0, at(hour * 15 + 7.5) - left, H);
    }
    c.scale(W / w, H / high);
    c.translate(-x0, -y0);
    c.clip(land, "evenodd");
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, W, H);
    c.globalAlpha = 1;
    c.drawImage(all, 0, 0);
    for (const [key, value] of Object.entries({ x: x0, y: y0, width: w, height: high, href: canvas.toDataURL() })) image.setAttribute(key, value);
  };
  const sharp = () => { if (box.isConnected) paint(part, view.x, view.y, view.w, view.w * 0.44, Math.min(2000, svg.getBoundingClientRect().width * Math.min(2, devicePixelRatio || 1))); };
  view.moved = () => { clearTimeout(timer); timer = setTimeout(sharp, 90); };
  const redraw = () => { paint(whole, 0, 0, 1000, 500, 1000); sharp(); };

  const label = h("strong"), time = h("strong.tztime"), more = h("span.quiet");
  const tell = (name = "") => {
    const min = offset(chosen), sea = /^Etc/.test(chosen);
    const long = min === null ? "" : new Intl.DateTimeFormat(lang, { timeZone: chosen, timeZoneName: "long" }).formatToParts(now()).find((p) => p.type === "timeZoneName")?.value || "";
    label.textContent = name || (sea ? "" : chosen.split("/").pop().replaceAll("_", " "));
    more.textContent = [sea ? "" : chosen, sea ? "" : long, min === null ? "" : utcName(min)].filter((x, i, all) => x && all.indexOf(x) === i).join(", ");
    tick();
    redraw();
    for (const el of dots.children) el.classList.toggle("open", !!name && el.city.name === name);
  };
  const tick = () => { time.textContent = offset(chosen) === null ? "" : `${clock(chosen, true)}, ${now().toLocaleDateString(lang, { timeZone: chosen, weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" })}`; };
  let from = null;
  svg.addEventListener("pointerdown", (e) => { from = [e.clientX, e.clientY]; });
  box.addEventListener("click", (e) => { // before the map looks for a city there
    if (!svg.contains(e.target) || from && Math.hypot(e.clientX - from[0], e.clientY - from[1]) > 5) return;
    const r = svg.getBoundingClientRect(), x = view.x + (e.clientX - r.left) / r.width * view.w, y = view.y + (e.clientY - r.top) / r.height * view.w * 0.44;
    const lon = x / 1000 * 360 - 180, zone = zoneAt(90 - y / 500 * 180, lon);
    marked = chosen = /^Etc/.test(zone) ? atSea(Math.round(lon / 15)) : zone;
    tell();
  }, true);
  dots.replaceChildren(...[...cities].reverse().map((city) => {
    const dot = g("g", { class: "dot city" }, g("circle", { r: 2.6, class: "spot" }), g("text", { x: 10, y: 4, class: "who" }));
    return Object.assign(dot, { at: [(city.lon + 180) / 360 * 1000, (90 - city.lat) / 180 * 500], city });
  }));
  const names = () => { for (const el of dots.children) el.querySelector(".who").textContent = `${el.city.name} ${offset(el.city.zone) === null ? "" : clock(el.city.zone)}`; };

  const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : [], last = (z) => z.split("/").pop().replaceAll("_", " ");
  const plain = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").replaceAll("_", " ").toLowerCase();
  const find = h("input.i", { type: "search", placeholder: t("tzFind"), "aria-label": t("tzFind"), list: "tzlist", autocomplete: "off", spellcheck: "false", oninput: () => {
    const wanted = plain(find.value.trim());
    if (!wanted) { if (marked) { marked = ""; redraw(); } return; }
    if (wanted.length < 2) return;
    const starts = (s) => plain(s).startsWith(wanted), city = cities.find((c) => starts(c.name) || starts(c.also)), zone = !city && (zones.find((z) => starts(last(z))) || zones.find((z) => plain(z).includes(wanted)));
    if (!city && !zone) return;
    marked = chosen = city ? city.zone : zone;
    tell(city ? city.name : "");
  } });
  const list = h("datalist", { id: "tzlist" }, [...new Set([...cities.map((c) => c.name), ...zones.map(last)])].sort().map((name) => h("option", { value: name })));
  // The hours below, each about where it belongs.
  const strip = h("div.tzstrip");
  const hours = () => strip.replaceChildren(...Array.from({ length: 24 }, (_, i) => i - 11).map((hour) => {
    const cell = h("div", null, h("b", null, hour ? (hour > 0 ? "+" : "−") + Math.abs(hour) : "UTC"), h("span", null, new Date(Date.now() + hour * 36e5).toISOString().slice(11, 16)));
    cell.style.background = `rgb(${forHour(hour)})`;
    return cell;
  }));
  let minute = "";
  const start = () => {
    names();
    hours();
    sky();
    look();
    tell(cities.find((c) => c.zone === chosen)?.name);
    const every = setInterval(() => {
      if (!box.isConnected) { clearInterval(every); return; }
      tick();
      const m = now().toISOString().slice(0, 16);
      if (m === minute) return;
      minute = m;
      if (/[05]$/.test(m)) { offsets.clear(); redraw(); sky(); } // summer time may have begun
      names();
      hours();
    }, 1000);
  };
  return { box: h("div.stack.close", null, h("div.row.apart.tzhead", null, h("div.row", null, label, time, more), h("div.row", null, find, list)), box, strip), start };
}
