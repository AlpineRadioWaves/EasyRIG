// The map of the world with day and night, sun and moon. It can be moved and zoomed; what lies on it brings the page.
import { LAND, BORDERS } from "/static/world.js";

const RAD = Math.PI / 180, turned = (deg) => ((deg % 360) + 540) % 360 - 180;
/** Where sun and moon stand in the zenith, good to about half a degree. lit: part of the moon that shines. */
export function heaven(ms) {
  const d = ms / 864e5 - 10957.5, sin = (x) => Math.sin(x * RAD), cos = (x) => Math.cos(x * RAD), tilt = 23.439;
  const place = (l, b) => ({
    lon: turned(Math.atan2(sin(l) * cos(tilt) - Math.tan(b * RAD) * sin(tilt), cos(l)) / RAD - (280.46062 + 360.98564737 * d)),
    lat: Math.asin(sin(b) * cos(tilt) + cos(b) * sin(tilt) * sin(l)) / RAD });
  const a = 357.529 + 0.98560028 * d, sunAt = 280.459 + 0.98564736 * d + 1.915 * sin(a) + 0.02 * sin(2 * a);
  const m = 134.963 + 13.064993 * d, f = 93.272 + 13.22935 * d, e = 297.85 + 12.190749 * d;
  const moonAt = 218.316 + 13.176396 * d + 6.289 * sin(m) + 1.274 * sin(2 * e - m) + 0.658 * sin(2 * e) + 0.214 * sin(2 * m) - 0.186 * sin(a) - 0.114 * sin(2 * f);
  return { sun: place(sunAt, 0), moon: place(moonAt, 5.128 * sin(f) + 0.281 * sin(m + f) + 0.278 * sin(m - f)), lit: (1 - cos(moonAt - sunAt)) / 2, waxing: turned(moonAt - sunAt) > 0 };
}
export const mapX = (lon) => (lon + 180) / 360 * 1000, mapY = (lat) => (90 - lat) / 180 * 500;
/** Everything closer than the given angle to the point opposite the sun, as [area, edge] of a path. */
function night(sun, radius) {
  const lat = -sun.lat, from = Math.abs(lat) < 0.3 ? 0.3 * (lat < 0 ? -1 : 1) : lat, points = [];
  for (let az = 0; az <= 360; az++) {
    const y = Math.asin(Math.sin(from * RAD) * Math.cos(radius * RAD) + Math.cos(from * RAD) * Math.sin(radius * RAD) * Math.cos(az * RAD));
    const x = turned(sun.lon + 180 + Math.atan2(Math.sin(az * RAD) * Math.sin(radius * RAD) * Math.cos(from * RAD), Math.cos(radius * RAD) - Math.sin(from * RAD) * Math.sin(y)) / RAD);
    const last = points.at(-1)?.[0];
    points.push([last === undefined ? x : last + turned(x - last), y / RAD]); // without a jump at the date line
  }
  const round = Math.abs(points.at(-1)[0] - points[0][0]) > 180, path = (list) => "M" + list.map(([x, y]) => `${mapX(x).toFixed(1)} ${mapY(y).toFixed(1)}`).join("L");
  const moved = (by) => points.map(([x, y]) => [x + by, y]);
  if (!round) { const all = [-360, 0, 360].map((by) => path(moved(by)) + "Z").join(""); return [all, all]; }
  if (points.at(-1)[0] < points[0][0]) points.reverse();
  const line = [-360, 0, 360].flatMap((by) => moved(by)), pole = from > 0 ? 90 : -90;
  return [path([...line, [line.at(-1)[0], pole], [line[0][0], pole]]) + "Z", path(line)];
}

/** home: gives the place of the station; pick: gets the point somebody clicked at. Points are groups with "at", their place on the map. */
export function worldMap({ h, g }, label, home, pick) {
  const shade = g("g", { class: "shade" }), dots = g("g", {}), stars = g("g", { "aria-hidden": "true" }), card = h("div.spotcard", { role: "region", hidden: true });
  const svg = g("svg", { class: "world", role: "group", "aria-label": label }, g("rect", { width: 1000, height: 500, class: "sea" }), g("path", { d: LAND, class: "land-area" }), g("path", { d: BORDERS, class: "borders" }), shade, stars, dots);
  // The part that is shown; points and texts keep their size when it gets smaller.
  const view = { x: 0, y: 18, w: 1000 }, zoomed = () => view.w < 999;
  let wide = 0;
  const look = () => {
    view.w = Math.min(1000, Math.max(80, view.w));
    view.x = Math.min(1000 - view.w, Math.max(0, view.x));
    view.y = Math.min(zoomed() ? 500 - view.w * 0.44 : 18, Math.max(zoomed() ? 0 : 18, view.y));
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.w * 0.44}`);
    svg.classList.toggle("zoomed", zoomed());
    minus.disabled = !zoomed();
    if (wide !== view.w) { wide = view.w; view.resized?.(); }
    arrange();
    view.moved?.();
  };
  /** Zoom so that the point under the pointer stays where it is. */
  const zoom = (by, u = 0.5, v = 0.5) => {
    const w = Math.min(1000, Math.max(80, view.w * by));
    view.x += (view.w - w) * u;
    view.y += (view.w - w) * 0.44 * v;
    view.w = w;
    look();
  };
  const plus = h("button.b.small", { type: "button", "aria-label": "Zoom +", onclick: () => zoom(1 / 1.6) }, "+"), minus = h("button.b.small", { type: "button", "aria-label": "Zoom −", onclick: () => zoom(1.6) }, "−");
  const inside = (e) => { const r = svg.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height, r.width]; };
  svg.addEventListener("wheel", (e) => {
    if (!e.ctrlKey && !e.metaKey) return; // the page scrolls
    e.preventDefault(); // otherwise the browser would zoom the page
    if (!e.deltaY) return;
    const [u, v] = inside(e);
    zoom(e.deltaY < 0 ? 1 / 1.25 : 1.25, u, v);
  }, { passive: false });
  let drag = null, moved = false;
  svg.addEventListener("pointerdown", (e) => { drag = zoomed() ? { x: e.clientX, y: e.clientY, from: { ...view } } : null; moved = false; });
  svg.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, size = view.w / inside(e)[2];
    if (!moved && Math.hypot(dx, dy) < 5) return;
    if (!moved) { moved = true; svg.setPointerCapture(e.pointerId); }
    view.x = drag.from.x - dx * size;
    view.y = drag.from.y - dy * size;
    look();
  });
  for (const kind of ["pointerup", "pointercancel"]) svg.addEventListener(kind, () => { drag = null; });
  // The nearest point counts, they can be close together.
  svg.addEventListener("click", (e) => {
    if (moved) { moved = false; return; }
    const [u, v, wide] = inside(e), x = view.x + u * view.w, y = view.y + v * view.w * 0.44;
    const far = (el) => Math.hypot(el.at[0] - x, el.at[1] - y);
    const best = [...dots.children].sort((a, b) => far(a) - far(b))[0];
    if (best && far(best) * wide / view.w < 18) pick(best);
  });
  const box = h("div.spotmap", null, h("div.scroll", null, svg), h("div.zoom", null, plus, minus), card);
  /** Sizes, and the callsigns as far as they do not cover each other; new countries were drawn last and come first here. */
  const arrange = () => {
    const k = view.w / 1000, taken = [...dots.children].map((el) => [el.at[0] - 5 * k, el.at[1] - 5 * k, el.at[0] + 5 * k, el.at[1] + 5 * k]);
    for (const el of [...dots.children].reverse()) {
      const [x, y] = el.at, who = el.querySelector(".who");
      el.setAttribute("transform", `translate(${x} ${y}) scale(${k})`);
      if (!who) continue;
      // On the usual side, or on the other one if something is in the way.
      const long = who.textContent.length * 8 * k, sides = x > 900 ? [-1, 1] : [1, -1];
      const areas = sides.map((side) => { const left = side < 0 ? x - 10 * k - long : x + 10 * k; return [left, y - 6 * k, left + long, y + 6 * k]; });
      const at = areas.findIndex((area) => area[0] >= 0 && area[2] <= 1000 && !taken.some((o) => o[0] < area[2] && o[2] > area[0] && o[1] < area[3] && o[3] > area[1])), free = at >= 0, area = areas[at];
      who.setAttribute("x", 10 * sides[free ? at : 0]);
      who.setAttribute("text-anchor", sides[free ? at : 0] < 0 ? "end" : "start");
      who.style.display = free ? "" : "none";
      if (free) taken.push(area);
    }
    for (const el of stars.children) el.setAttribute("transform", `translate(${el.at[0]} ${el.at[1]}) scale(${k})`);
  };
  const sky = () => {
    const { sun, moon, lit, waxing } = heaven(Date.now()), x = mapX(moon.lon), y = mapY(moon.lat), wide = 9 * Math.abs(1 - 2 * lit), edge = night(sun, 90)[1];
    shade.replaceChildren(...[90, 84, 78, 72].map((r) => g("path", { d: night(sun, r)[0], class: "night" })), g("path", { d: edge, class: "grey wide" }), g("path", { d: edge, class: "grey" }));
    // The bright side of the moon as it is seen from the northern half of the earth.
    const right = waxing ? 1 : 0;
    const star = (at, ...parts) => Object.assign(g("g", {}, ...parts), { at });
    stars.replaceChildren(star([mapX(sun.lon), mapY(sun.lat)], g("circle", { r: 17, class: "glow" }), g("circle", { r: 9, class: "sun" })),
      star([x, y], g("circle", { r: 9, class: "moon" }), g("path", { d: `M0 -9A9 9 0 0 ${right} 0 9A${wide} 9 0 0 ${lit > 0.5 ? right : 1 - right} 0 -9Z`, class: "moonlight" })));
    const at = home();
    if (at) stars.append(star([mapX(at.lon), mapY(at.lat)], g("path", { d: "M-6 0h12M0 -6v12", class: "home" })));
    arrange();
  };
  return { box, svg, dots, card, view, arrange, sky, look };
}

/** What has to be held down for zooming with the wheel. */
export const wheelKey = (lang) => (/Mac|iP/.test(navigator.platform) ? "COMMAND" : lang === "de" ? "STRG" : "CTRL");
