// The page WSPR: a beacon with little power, whoever has been heard, and reports to WSPRnet. The work is done at the station, see beacon.py.
import { Fall } from "/static/digital.js";
import { called } from "/static/called.js";

const LOW = 1390, HIGH = 1610, PERCENT = [10, 20, 25, 33, 50], WATTS = [1, 2, 5, 10, 20, 50];
const two = (n) => String(n).padStart(2, "0");
const signed = (db) => `${db < 0 ? "−" : "+"}${two(Math.abs(db))}`;
const clock = (seconds) => new Date(seconds * 1000).toISOString().slice(11, 16);
const keep = { rows: [], count: -1, text: "" }; // while the page is drawn anew

export function wsprPage(ctx) {
  const { h, t, api, fail, rig, tx, wspr, me, command, receiver, live, options, way, here, lang, logId } = ctx;
  const send = (cmd, value) => command({ dev: "wspr", cmd, value, log: logId() });
  const set = (values) => send("set", values), number = (n, digits = 0) => n.toLocaleString(lang(), { maximumFractionDigits: digits });
  const on = () => !!wspr.sending;

  // -- period
  const what = h("span.quiet"), past = h("div"), seconds = h("strong");
  const clockwork = setInterval(() => { if (!canvas.isConnected) { clearInterval(clockwork); return; } tick(); }, 250);
  const tick = () => {
    const slot = wspr.slot || 120, now = Date.now() / 1000 % slot;
    past.style.width = now / slot * 100 + "%";
    past.style.background = on() ? "var(--bad)" : wspr.on ? "var(--good)" : "var(--quiet)";
    what.textContent = on() ? `${t("cwOn")}: ${wspr.sending}` : t(wspr.on ? "ftSlotRx" : "ftOff");
    seconds.textContent = `${Math.floor(now)} / ${slot} s`;
  };
  const kinds = h("select.i.digilen", { "aria-label": t("ftPeriod"), title: t("ftPeriod"), onchange: () => { kinds.blur(); set({ kind: kinds.value }); } });
  live(() => {
    const all = wspr.kinds || [];
    kinds.hidden = !all.length;
    kinds.disabled = on();
    if (kinds.dataset.now !== all.join()) { kinds.dataset.now = all.join(); kinds.replaceChildren(...options(all.map((k) => [k, k / 60 + " min"]), wspr.kind)); }
    if (document.activeElement !== kinds) kinds.value = wspr.kind;
    tick();
  });

  // -- waterfall: only the 200 Hz in which all the beacons are
  const canvas = h("canvas", { width: 1200, height: 130, role: "img", "aria-label": t("wf") }), marks = h("div"), own = h("div.jsmark.tx", null, h("b", null, "TX"));
  const fall = new Fall(canvas, () => wspr.slot || 120, LOW, HIGH, 16384);
  receiver.tap = (block) => { if (wspr.on && !tx.on) fall.feed(block); };
  const at = (hz) => (hz - LOW) / (HIGH - LOW) * 100 + "%";
  const box = h("div.ftfall.wsfall", { title: t("wsClick"), onclick: (e) => {
    const r = box.getBoundingClientRect(), hz = Math.round(LOW + (e.clientX - r.left) / r.width * (HIGH - LOW));
    if (!on()) set({ hz: Math.max(1410, Math.min(1590, hz)), auto: false });
  } }, canvas, marks, own);

  // -- the beacon
  const flip = (label, title, read, write) => { const i = h("input", { type: "checkbox", onchange: () => { const now = i.checked; i.checked = !now; write(now); } }); live(() => { i.checked = !!read(); }); return h("label.row", { title }, i, label); };
  const pick = (key, label, list, name) => { const s = h("select.i", { onchange: () => { s.blur(); set({ [key]: Number(s.value) }); } }, options(list.map((v) => [v, name(v)]), "")); live(() => { s.disabled = on(); if (document.activeElement !== s) s.value = wspr[key]; }); return ctx.field(label, s); };
  const beacon = flip(h("strong", null, t("wsSelf")), t("wsSelfN"), () => wspr.beacon, (now) => { keep.text = ""; send("beacon", now); });
  const spot = h("input.i", { type: "number", min: 1410, max: 1590, step: 1, onchange: () => set({ hz: Number(spot.value), auto: false }), onkeydown: (e) => { if (e.key === "Enter") spot.blur(); } });
  const auto = flip(t("wsAuto"), t("wsAutoN"), () => wspr.auto, (now) => set({ auto: now }));
  const says = h("strong", { lang: "en" }), real = h("span.quiet"), next = h("span"), halt = h("button.b.halt", { type: "button", onclick: () => send("halt") }, `${t("stop")} (ESC)`);
  live(() => {
    const spotty = document.activeElement === spot;
    if (!spotty) spot.value = wspr.hz ?? "";
    spot.disabled = on() || wspr.auto;
    says.textContent = wspr.text || "…";
    real.textContent = wspr.power ? `${number(wspr.power, 1)} W = ${wspr.dbm} dBm` : "";
    next.textContent = on() ? `${t("cwOn")} …` : wspr.beacon && wspr.next ? `${t("wsNext")}: ${clock(wspr.next)} UTC` : t("wsOff");
    halt.disabled = !on() && !wspr.beacon;
    own.hidden = wspr.auto && !on();
    own.style.left = at((wspr.hz || 1500) - 3);
    own.style.width = 6 / (HIGH - LOW) * 100 + "%";
  });

  // -- reports
  const report = flip(t("wsReport"), t("wsReportN"), () => wspr.report, (now) => set({ report: now })), told = h("span.quiet", { role: "status" });
  live(() => {
    const s = wspr.told;
    told.textContent = !wspr.report ? "" : !s ? t("wsWait") : s.word ? `${t("e_" + s.word)}${s.waiting ? ` (${s.waiting})` : ""}` : `${clock(s.time)} UTC: ${s.count} ${t("wsTold")}`;
  });

  // -- who has been heard
  const list = h("tbody"), none = h("p.quiet"), many = h("span.quiet");
  const draw = () => {
    const rows = keep.rows.filter((r) => r.band === rig.band && r.mode === wspr.mode).reverse();
    none.hidden = rows.length > 0;
    none.textContent = t(wspr.on ? "wsNone" : "ftOff");
    const day = rows.filter((r) => Date.now() / 1000 - r.time < 86400), calls = new Set(day.map((r) => r.call).filter(Boolean)), far = Math.max(0, ...day.map((r) => way(r.grid)?.km || 0));
    many.textContent = calls.size ? `${calls.size} ${t("netSt")}${far ? `, ${t("wsFar")} ${way.say(far)}` : ""}` : "";
    list.replaceChildren(...rows.slice(0, 200).map((r, i) => {
      const there = way(r.grid);
      return h("tr" + (i && rows[i - 1].time !== r.time ? ".cut" : ""), null, h("td", null, clock(r.time)), h("td", null, h("strong", null, r.call || "<…>")), h("td.n", null, signed(r.db)), h("td.n", null, number(r.dt, 1)), h("td.n", null, (r.freq / 1e6).toFixed(6)),
        h("td.n", null, r.drift || 0), h("td", null, r.grid), h("td.n", null, r.dbm === null ? "" : `${r.dbm} dBm`), h("td.n", null, there ? there.far : ""), h("td.n", null, there ? `${there.heading}°` : ""), h("td", null, r.country));
    }));
    const last = rows[0]?.time, letter = 1950 / (box.clientWidth || 1000); // Hz that a letter of the name covers
    let end = -Infinity;
    marks.replaceChildren(...rows.filter((r) => r.time === last && Date.now() / 1000 - r.time < 900).sort((a, b) => a.freq - b.freq).map((r) => { const free = r.freq > end, m = h("div.jsmark", null, free && h("b", null, r.call)); if (free) end = r.freq + letter * r.call.length; m.style.left = at(r.freq - r.dial - 3); m.style.width = 6 / (HIGH - LOW) * 100 + "%"; return m; }));
  };
  let band = "";
  const load = async () => {
    keep.count = wspr.count;
    try { keep.rows = await api("GET", "wspr"); } catch { keep.count = -1; }
    if (list.isConnected) draw();
  };
  live(() => {
    if (wspr.count !== undefined && keep.count !== wspr.count) load();
    const now = [rig.band, wspr.mode, wspr.on].join();
    if (now !== band) { band = now; draw(); }
  });

  // -- what is wrong
  const error = h("p.error.note", { role: "alert" }), why = h("p"), locked = h("div.alarm", { role: "alert" }, why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  const wrong = h("p.warn"), mode = h("div.row", null, wrong, h("button.b.small", { type: "button", onclick: () => command({ dev: "place", cmd: "wspr" }) }, t("pkMode"))), late = h("p.warn", null, t("ftClock"));
  live(() => {
    error.textContent = ctx.note() || (wspr.note ? fail(wspr.note) : "") || (on() && wspr.user !== me.user ? `${t("cwOn")} ${called(me, wspr.user)}` : "");
    error.hidden = !error.textContent;
    locked.hidden = !tx.stop;
    if (tx.stop) why.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr}` : "");
    mode.hidden = rig.status !== "online" || ["PKTUSB", "USB"].includes(rig.mode);
    wrong.textContent = t("e_ft_mode");
    late.hidden = Math.abs(wspr.late ?? 0) < 1.5;
  });
  const pressed = (e) => {
    if (!canvas.isConnected) { document.removeEventListener("keydown", pressed); return; }
    if (e.key === "Escape" && here() && !document.querySelector("dialog[open]") && (on() || wspr.beacon)) send("halt");
  };
  document.addEventListener("keydown", pressed);
  let moved = 0;
  const awake = () => { if (wspr.beacon && Date.now() - moved > 20000) { moved = Date.now(); send("awake"); } }; // somebody is here
  setTimeout(() => send("awake"));

  const heads = [["UTC"], [t("callsign")], ["dB", 1], ["DT", 1], ["MHz", 1], ["Drift", 1], ["Locator"], [t("power"), 1], [t("wlFar"), 1], [t("wlDeg"), 1], [t("ctry")]];
  return h("div.wspr", { onpointermove: awake, onkeydown: awake },
    h("section.panel.tight", { "aria-label": "WSPR" }, h("div.row.apart", null, h("div.row", null, ctx.digi(), kinds), h("div.row.period", null, what, h("div.track", null, past), seconds)), box,
      h("div.scale", { "aria-hidden": true }, [1390, 1445, 1500, 1555, 1610].map((f) => h("span", null, f === HIGH ? f + " Hz" : f))), late),
    h("section.panel.tight.wsown", null, h("div.row.apart", null, h("div.row", null, beacon, next), halt),
      h("div.wsset", null, pick("watts", t("power"), WATTS, (w) => w + " W"), pick("percent", t("wsShare"), PERCENT, (p) => p + " %"), ctx.field("Tx Hz", spot), auto),
      h("div.row", null, h("span.quiet", null, t("wsSays")), says, real), locked, mode, error),
    h("section.panel.tight", null, h("div.row.apart", null, h("div.row", null, h("h2", null, t("jsHeard")), many), h("div.row", null, told, report, h("a", { href: "https://www.wsprnet.org/drupal/wsprnet/spotquery", target: "_blank", rel: "noopener noreferrer" }, t("wsWho")))),
      h("div.wslist", { tabindex: 0 }, h("table.jsheard", null, h("thead", null, h("tr", null, heads.map(([name, right]) => h(right ? "th.n" : "th", null, name)))), list), none)));
}
