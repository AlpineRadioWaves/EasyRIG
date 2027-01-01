// The logbook as a map: every place with a line from the station, as on the globe or on the round map around the station.
import { worldMap, mapX, mapY } from "/static/map.js";
import { bearing, landAround } from "/static/azimuth.js";

const RAD = Math.PI / 180, HALF = 20015; // km half the way round the earth

/** The shortest way between two places as a path on the flat map, in pieces where it crosses the edge. */
export function arc(a, b) {
  const unit = (p) => [Math.cos(p.lat * RAD) * Math.cos(p.lon * RAD), Math.cos(p.lat * RAD) * Math.sin(p.lon * RAD), Math.sin(p.lat * RAD)];
  const u = unit(a), v = unit(b), angle = Math.acos(Math.min(1, Math.max(-1, u[0] * v[0] + u[1] * v[1] + u[2] * v[2])));
  if (angle < 1e-4) return "";
  const steps = Math.max(2, Math.ceil(angle / RAD / 4));
  let path = "", last = null;
  for (let i = 0; i <= steps; i++) {
    const f = i / steps, s = Math.sin((1 - f) * angle) / Math.sin(angle), e = Math.sin(f * angle) / Math.sin(angle), p = u.map((x, k) => s * x + e * v[k]);
    const x = mapX(Math.atan2(p[1], p[0]) / RAD), y = mapY(Math.atan2(p[2], Math.hypot(p[0], p[1])) / RAD);
    if (last && Math.abs(x - last[0]) > 500) { // over the date line: to the edge, and on from the other one
      const over = x < 500 ? 1000 : -1000, part = ((over > 0 ? 1000 : 0) - last[0]) / (x + over - last[0]), cut = (last[1] + (y - last[1]) * part).toFixed(1);
      path += `L${over > 0 ? 1000 : 0} ${cut}M${over > 0 ? 0 : 1000} ${cut}`;
    }
    path += `${last ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    last = [x, y];
  }
  return path;
}

/** ctx: h, g, t, store, press, home(), miles(), lang, nation(q), fetch(at), note(text). Returns the box and show(). */
export function logAtlas(ctx) {
  const { h, g, t, store, press, lang } = ctx, R = 240, C = 250;
  let data = { points: [] }, chosen = null, at = "", flat = null, lines = null, mark = null, dots = null, turn = 0;
  const km = (part) => `${Math.round(part * HALF / (ctx.miles() ? 1.609344 : 1)).toLocaleString(lang)} ${ctx.miles() ? "mi" : "km"}`;
  const round = () => store.get("atlasround") === "1" && !!ctx.home(), paths = () => store.get("atlaslines") !== "0";
  const way = (p) => { const home = ctx.home(); return home && p ? bearing(home, p.lat, p.lon) : null; };
  const place = h("div.atlasmap"), list = h("div.atlaslist", { role: "list" }), title = h("strong"), shut = h("button.b.small", { type: "button", title: t("hide"), "aria-label": t("hide"), onclick: () => open("") }, "×"), here = h("div.atlashere", { hidden: true }, h("div.row.apart", null, title, shut), list), detail = h("div.atlasone", { role: "status" }), sums = h("div.atlassums");
  const world = h("button.b.small", { type: "button", onclick: () => turnTo(false) }, t("atlWorld")), disc = h("button.b.small", { type: "button", onclick: () => turnTo(true) }, t("atlRound"));
  const switched = h("input", { type: "checkbox", checked: paths(), onchange: () => { store.set("atlaslines", switched.checked ? "1" : "0"); draw(); } });
  const turnTo = (on) => { store.set("atlasround", on ? "1" : ""); frame(); };

  const spot = (p) => {
    const size = Math.min(7, 3.2 + Math.log2(p.n) * 0.7), name = `${p.call}${p.n > 1 ? ` (${p.n} QSOs)` : ""}${p.known ? "" : `\n${t("mAbout")}`}`;
    const el = g("g", { class: `dot qso${p.known ? "" : " about"}${p.key === (at || chosen?.at) ? " open" : ""}`, "data-key": p.key }, g("title", {}, name), g("circle", { r: size.toFixed(1), class: "spot" }));
    const w = round() && way(p);
    el.at = w ? [C + R * w[1] * Math.sin(w[0]), C - R * w[1] * Math.cos(w[0])] : [mapX(p.lon), mapY(p.lat)];
    return el;
  };
  const pathTo = (p) => { const home = ctx.home(), w = round() && way(p); return !home ? "" : w ? `M${C} ${C}L${(C + R * w[1] * Math.sin(w[0])).toFixed(1)} ${(C - R * w[1] * Math.cos(w[0])).toFixed(1)}` : arc(home, p); };
  /** What lies on the map. */
  const draw = () => {
    const now = data.points.find((p) => p.key === (at || chosen?.at));
    lines.setAttribute("d", paths() ? data.points.map(pathTo).join("") : "");
    mark.setAttribute("d", now ? pathTo(now) : "");
    dots.replaceChildren(...[...data.points].reverse().sort((a, b) => (a === now) - (b === now)).map(spot));
    if (flat) flat.arrange(); else for (const el of dots.children) el.setAttribute("transform", `translate(${el.at[0].toFixed(1)} ${el.at[1].toFixed(1)})`);
  };
  /** The map itself: the whole world, or everything around the station. */
  const frame = () => {
    press(world, !round());
    press(disc, round());
    disc.disabled = !ctx.home();
    lines = g("path", { class: "qsoway" });
    mark = g("path", { class: "qsoway now" });
    if (round()) {
      flat = null;
      dots = g("g", {});
      const svg = g("svg", { class: "world round", viewBox: "0 0 500 500", role: "group", "aria-label": t("atlRound") }, g("circle", { cx: C, cy: C, r: R, class: "sea" }),
        g("path", { d: landAround(ctx.home(), C, R).join(""), class: "land-area", "fill-rule": "evenodd" }), ...[5000, 10000, 15000].map((d) => g("circle", { cx: C, cy: C, r: R * d / HALF, class: "ring" })), lines, mark, dots,
        g("path", { d: `M${C - 6} ${C}h12M${C} ${C - 6}v12`, class: "home" }), ...[["N", 0, -1], ["E", 1, 0], ["S", 0, 1], ["W", -1, 0]].map(([name, x, y]) => g("text", { x: C + x * (R - 9), y: C + y * (R - 9) + 4, class: "compass" }, name)));
      svg.addEventListener("click", (e) => {
        const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * 500, y = (e.clientY - r.top) / r.height * 500, far = (el) => Math.hypot(el.at[0] - x, el.at[1] - y);
        const best = [...dots.children].sort((a, b) => far(a) - far(b))[0];
        if (best && far(best) * r.width / 500 < 18) open(best.dataset.key);
      });
      place.replaceChildren(svg);
    } else {
      flat = worldMap({ h, g }, t("atlWorld"), ctx.home, (dot) => open(dot.dataset.key));
      dots = flat.dots;
      flat.svg.insertBefore(lines, dots);
      flat.svg.insertBefore(mark, dots);
      const home = ctx.home();
      if (home) { const star = g("g", {}, g("path", { d: "M-6 0h12M0 -6v12", class: "home" })); star.at = [mapX(home.lon), mapY(home.lat)]; dots.before(star); flat.view.moved = () => star.setAttribute("transform", `translate(${star.at[0]} ${star.at[1]}) scale(${flat.view.w / 1000})`); }
      flat.look();
      place.replaceChildren(flat.box);
    }
    draw();
  };
  const line = (q) => h("button.atlasrow" + (q === chosen ? ".on" : ""), { type: "button", role: "listitem", onclick: () => { chosen = q; paint(); draw(); } },
    h("strong", null, q.call), h("span.on", null, q.band), h("span.quiet", null, q.time.slice(0, 10)), h("span.quiet.land", null, ctx.nation(q)), h("span", null, q.submode || q.mode), h("span.quiet", null, q.time.slice(11, 16)));
  const paint = () => {
    const rows = at ? data.here || [] : [], p = data.points.find((x) => x.key === at);
    title.textContent = at ? `${p?.known ? at : t("mAbout")} (${p?.n || rows.length})` : "";
    here.hidden = !at;
    list.replaceChildren(...rows.map(line));
    const q = chosen, spotOf = q && data.points.find((x) => x.key === q.at), w = way(spotOf);
    const cell = (name, value) => value && h("div", null, h("span.quiet", null, name), h("span", null, value));
    detail.hidden = !q;
    if (q) detail.replaceChildren(h("strong.who", null, q.call), ...[cell(t("ctry"), ctx.nation(q)), cell(t("name"), q.name), cell(`${t("band")} / Mode`, `${q.band} · ${q.submode || q.mode}`), cell("RST", [q.rst_sent, q.rst_rcvd].filter(Boolean).join(" / ")), cell("Locator", q.locator),
      w && cell(t("atlWay"), `${spotOf.known ? "" : "≈ "}${km(w[1])}, ${Math.round((w[0] / RAD + 360) % 360)}°`), cell("QSL", ctx.proofs(q))].filter(Boolean));
  };
  /** The QSOs at one place; the same place again or nothing closes them. */
  const open = async (key) => {
    at = at === key ? "" : key;
    chosen = null;
    if (at) {
      const mine = ++turn, got = await ctx.fetch(at).catch((err) => { ctx.note(err); return null; });
      if (mine !== turn || !got) return;
      data.here = got.rows;
      chosen = got.rows[0] || null;
    }
    paint();
    draw();
  };
  const show = (got) => {
    turn++;
    data = got;
    at = "";
    chosen = null;
    const home = ctx.home(), far = home && data.points.reduce((best, p) => { const d = way(p)[1]; return !best || d > best[0] ? [d, p] : best; }, null), n = (x) => x.toLocaleString(lang);
    const cell = (name, value, more) => h("div", null, h("span.quiet", null, name), h("div", null, h("strong", null, value), more && h("span.quiet", null, " " + more)));
    sums.replaceChildren(...[cell(t("atlMapped"), n(data.mapped), `/ ${n(data.total)}`), cell(t("atlLands"), n(data.lands)), cell(t("atlBands"), n(data.bands)), far && cell(t("atlFar"), km(far[0]), far[1].call), cell(t("atlAbout"), n(data.about))].filter(Boolean));
    paint();
    draw();
  };
  const box = h("div.atlas", null, h("div.row.apart", null, h("div.row.two", { role: "group" }, world, disc), h("label.row", null, switched, t("atlLines"))),
    place, here, detail, sums);
  frame();
  return { box, show };
}
