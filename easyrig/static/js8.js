// The page JS8: waterfall with whoever has been heard, the list of stations, and what they write as a chat. The modem and the texts are at the station, see js8.py.
import { Fall, LOW, HIGH } from "/static/digital.js";
import { called } from "/static/called.js";

const SPEEDS = [[4, "Slow", 30, 25], [0, "Normal", 15, 50], [1, "Fast", 10, 80], [2, "Turbo", 6, 160], [8, "Ultra", 4, 250]]; // number, name, seconds, Hz
const ASKS = ["SNR?", "GRID?", "INFO?", "STATUS?", "HEARING?"];
const MOST = 300, BOX = "\u0000"; // BOX: the mailbox, among the conversations
const base = (call) => (call ? call.split("/").sort((a, b) => b.length - a.length)[0] : "");
const signed = (db) => (db === null || db === undefined ? "" : `${db < 0 ? "−" : "+"}${String(Math.abs(db)).padStart(2, "0")}`);
const clock = (seconds) => new Date(seconds * 1000).toISOString().slice(11, 16);
/** Kept while the page is drawn anew. */
const keep = { messages: new Map(), typed: "", with: "", via: {}, box: [], boxed: 0, leave: { at: "", to: "", text: "" }, open: [], seen: {}, wrong: "", loaded: false };

export function js8Page(ctx) {
  const { h, t, api, fail, rig, tx, js8, rotor, me, press, command, receiver, live, update, note, logId, mine, way, enter, here, lang } = ctx;
  const send = (cmd, value, more) => command({ dev: "js8", cmd, value, log: logId(), ...more });
  const speed = () => SPEEDS.find((s) => s[0] === js8.speed) || SPEEDS[1];
  const button = (label, act, title) => h("button.b", { type: "button", onclick: act, title: title || null }, label);
  const tell = (word) => { keep.wrong = word ? fail(word) : ""; update(); };

  // -- speed, and what goes by itself
  const speeds = SPEEDS.map(([number, name]) => { const b = button(name, () => send("set", { speed: number })); live(() => { press(b, js8.speed === number); b.disabled = !!js8.sending; }); return b; });
  const each = h("span.quiet"), next = h("span.quiet");
  const turn = (key, label, title) => { const box = h("input", { type: "checkbox", onchange: () => send(key, box.checked) }); live(() => { box.checked = !!js8[key]; }); return h("label.row", { title }, label, box); };
  live(() => { each.textContent = `${speed()[2]} ${t("jsEach")}`; next.textContent = js8.beacon && js8.next ? `${t("jsNext")} ${clock(js8.next)} UTC` : ""; next.hidden = !next.textContent; });

  // -- waterfall
  const canvas = h("canvas", { width: 1500, height: 110, role: "img", "aria-label": t("wf") }), hint = h("p"), marks = h("div"), own = h("div.jsmark.tx", null, h("b", null, "TX"));
  const fall = new Fall(canvas, () => speed()[2]);
  receiver.tap = (block) => { if (js8.on && !tx.on) fall.feed(block); };
  const at = (hz) => (hz - LOW) / (HIGH - LOW) * 100 + "%";
  const box = h("div.ftfall.jsfall", { title: t("jsClick"), onclick: (e) => {
    const r = box.getBoundingClientRect(), hz = LOW + (e.clientX - r.left) / r.width * (HIGH - LOW);
    if (!js8.sending) send("set", { hz: Math.round(Math.max(LOW, Math.min(HIGH - speed()[3], hz - speed()[3] / 2))) });
  } }, canvas, marks, own, hint);

  // -- stations
  const list = h("tbody"), none = h("p.quiet"), many = h("span.quiet"), stations = h("div.jslist", null, h("table.jsheard", null, h("thead", null, h("tr", null, h("th", null, t("callsign")), h("th", null, "Locator"), h("th.n", null, "dB"), h("th.n", null, t("wlFar")), h("th.n", null, t("wlDeg")), h("th.n", null, "Hz"), h("th.n", null, "UTC"))), list), none);
  const heard = () => {
    const rows = js8.stations || [], now = JSON.stringify([rows, keep.with]);
    none.hidden = rows.length > 0;
    none.textContent = t(js8.on ? "jsNone" : "ftOff");
    many.textContent = rows.length ? `${rows.length}, ${t("jsHour")}` : "";
    if (list.dataset.now === now) return;
    list.dataset.now = now;
    const last = list.contains(document.activeElement) ? document.activeElement.dataset.call : "";
    list.replaceChildren(...rows.map((s) => {
      const there = way(s.grid);
      return h("tr" + (s.call === keep.with ? ".here" : ""), { onclick: () => talk(s.call) }, h("td", null, h("button.call", { type: "button", "data-call": s.call, onclick: (e) => { e.stopPropagation(); talk(s.call); } }, s.call), ctx.tick?.(s.call)), h("td", null, s.grid), h("td.n", null, signed(s.db)),
        h("td.n", null, there ? there.far : ""), h("td.n", null, there ? `${there.heading}°` : ""), h("td.n", null, s.hz), h("td.n", null, clock(s.time)));
    }));
    if (last) list.querySelector(`[data-call="${last}"]`)?.focus({ preventScroll: true });
    // In the waterfall only who was there in the last three minutes, and names that do not cover each other.
    const young = rows.filter((s) => Date.now() / 1000 - s.time < 180).sort((a, b) => a.hz - b.hz);
    let end = -Infinity;
    marks.replaceChildren(...young.map((s) => {
      const free = s.hz > end, m = h("div.jsmark", null, free && h("b", null, s.call));
      if (free) end = s.hz + 28 * s.call.length;
      m.style.left = at(s.hz);
      m.style.width = SPEEDS.find((x) => x[0] === s.speed)[3] / (HIGH - LOW) * 100 + "%";
      return m;
    }));
  };
  const point = button("", () => { const there = way(js8.stations.find((s) => s.call === keep.with)?.grid); if (there) command({ dev: "rotor", cmd: "turn", value: there.heading }); });
  const cq = button(t("jsCq"), () => go(`CQ CQ CQ ${js8.grid || ""}`.trim(), "")), who = button(t("jsWho"), () => begin("ask"), t("jsWhoN"));

  // -- the chat
  const my = () => base(js8.call || mine());
  const partner = (m) => { if (m.sent && / \*DE\* /.test(m.text)) return ""; const other = m.sent ? m.to : m.de; return !other || other.startsWith("@") || !m.sent && base(m.to) !== my() ? "" : other; };
  const picks = h("div.row.jstabs", { role: "group", "aria-label": t("jsTalks") }), chat = h("div.jschat", { role: "log", "aria-label": t("jsTalks"), tabindex: 0 });
  const newest = (call) => Math.max(0, ...[...keep.messages.values()].filter((m) => partner(m) === call && !m.sent).map((m) => m.id));
  const fresh = () => keep.box.filter((r) => r.kind === "in" && r.new && r.own).length;
  const unread = (call) => call === BOX ? fresh() : [...keep.messages.values()].filter((m) => !m.sent && partner(m) === call && m.id > (keep.seen[call] || 0)).length;
  const words = (m) => [m.cmd, m.value, m.text, m.cmd.startsWith("CQ") || m.cmd === "HEARTBEAT" ? m.grid : ""].filter((x) => x && x.trim()).join(" ") || "…";
  const bubble = (m) => {
    const all = !keep.with, last = m.id === Math.max(...keep.messages.keys()), running = m.sent && !m.done;
    const more = [clock(m.time), m.sent ? (running ? `${t("jsPart")} ${js8.part} ${t("jsOf")} ${js8.parts}` : t(m.lost ? "jsCut" : "jsSent")) : `${signed(m.db)} dB`, !m.sent && !m.done && "…", m.via && `${t("jsVia")} ${m.via}`, m.came && !m.lost && t(m.came === "there" ? "jsThere" : "jsPassed"), !m.sent && m.lost && m.done && t("jsLost"), m.ok === false && !m.lost && t("jsWrong")];
    const names = all && h("div.jsnames", null, m.de ? h("button.call", { type: "button", onclick: () => m.sent || talk(m.de) }, m.de) : "?", m.to && ` → ${m.to}`);
    return h("div.jsm" + (m.sent ? ".me" : "") + (running && last ? ".run" : "") + (!m.sent && base(m.to) === my() ? ".mine" : ""), { "data-id": m.id }, names, h("div", { lang: "en" }, words(m)), h("small", null, more.filter(Boolean).join(" · ")), offers(m) && !fetched(m) && h("button.b.small.jsget", { type: "button", onclick: () => fetchFrom(m) }, t("jsFetch")));
  };
  // Another station keeps something for us: "YES MSG ID 7", or "... NEXT MSG ID 8" behind the last one.
  const offers = (m) => !m.sent && m.done && base(m.to) === my() && /^MSG ID (\d+)|NEXT MSG ID (\d+)/.exec(m.text)?.slice(1).find(Boolean) || "";
  const fetchFrom = (m) => { const via = m.via; begin("send", `QUERY MSG ${offers(m)}`, { to: m.de, via }); };
  const fetched = (m) => [...keep.messages.values()].some((x) => x.sent && x.id > m.id && !x.lost && x.to === m.de && x.text === `QUERY MSG ${offers(m)}`);
  const shown = () => [...keep.messages.values()].filter((m) => !keep.with || partner(m) === keep.with);
  const low = () => chat.scrollHeight - chat.scrollTop - chat.clientHeight < 40;
  const drawTabs = () => {
    for (const m of keep.messages.values()) { const p = partner(m); if (p && !keep.open.includes(p) && !(keep.shut?.[p] >= m.id)) keep.open.push(p); }
    if (keep.with && keep.with !== BOX) keep.seen[keep.with] = newest(keep.with);
    picks.replaceChildren(...["", BOX, ...keep.open].map((call) => {
      const count = call && call !== keep.with ? unread(call) : 0, b = h("button.b.small", { type: "button", onclick: () => talk(call) }, call === BOX ? `✉ ${t("jsBox")}` : call || t("all"), count > 0 && h("span.badge", null, count));
      press(b, keep.with === call);
      return b;
    }), ...(!keep.with || keep.with === BOX ? [] : [h("button.b.small", { type: "button", title: t("jsShut"), "aria-label": t("jsShut"), onclick: () => { const gone = keep.with; (keep.shut ||= {})[gone] = Math.max(0, ...keep.messages.keys()); keep.open = keep.open.filter((c) => c !== gone); talk(""); } }, "×")]));
  };
  const day = (seconds) => { const d = new Date(seconds * 1000), today = new Date().toISOString().slice(0, 10) === d.toISOString().slice(0, 10); return `${today ? "" : d.toLocaleDateString(lang(), { day: "numeric", month: "short", timeZone: "UTC" }) + ", "}${clock(seconds)}`; };
  const drawBox = () => {
    const line = (r, names, more, ...acts) => h("div.jsletter" + (r.new && r.kind === "in" ? ".mine" : ""), null, h("div", null, h("b", null, names), " ", h("small.quiet", null, more.filter(Boolean).join(" · ")), h("div", { lang: "en" }, r.text)), h("div.row", null, acts));
    const gone = (r) => h("button.b.small", { type: "button", title: t("del"), "aria-label": `${t("del")}: ${r.de}`, onclick: () => send("box", { do: "remove", id: r.id }) }, "×");
    const ours = keep.box.filter((r) => r.kind === "in"), held = keep.box.filter((r) => r.kind === "held"), waits = held.filter((r) => r.new).length, news = fresh();
    const offered = [...new Map([...keep.messages.values()].filter((m) => offers(m) && !fetched(m) && Date.now() / 1000 - m.time < 86400).map((m) => [m.de + offers(m), m])).values()];
    chat.replaceChildren(...offered.map((m) => h("div.jsletter.mine", null, h("div", null, t("jsKeeps").replace("{call}", m.de)), h("div.row", null, h("button.b.small", { type: "button", onclick: () => fetchFrom(m) }, t("jsFetch"))))),
      h("div.row.apart", null, h("b", null, t("jsMine")), h("span.quiet", null, news ? `${news} ${t("jsNew")}` : "")),
      ...(ours.length ? ours.map((r) => line(r, r.own ? r.de : `${r.de} → ${r.to}`, [day(r.time), r.via && `${t("jsVia")} ${r.via}`], h("button.b.small", { type: "button", onclick: () => { if (r.new) send("box", { do: "read", id: r.id }); if (r.via) keep.via[r.de] = r.via; talk(r.de); input.focus(); } }, t("jsReply")), gone(r))) : [h("p.quiet", null, t("jsEmpty"))]),
      h("div.row.apart", null, h("b", null, t("jsHeld")), h("span.quiet", null, waits ? `${waits} ${t("jsWaits")}` : "")),
      ...(held.length ? held.map((r) => line(r, `${r.de} → ${r.to}`, [day(r.time), t(r.new ? "jsWaits" : "jsGiven")], gone(r))) : [h("p.quiet", null, t("jsEmpty"))]));
  };
  const loadBox = async () => {
    const turn = keep.boxed = js8.box;
    try {
      const got = await api("GET", `js8/box?log=${encodeURIComponent(logId())}`);
      if (keep.boxed !== turn || !chat.isConnected) return;
      keep.box = got;
      drawTabs();
      if (keep.with === BOX) drawChat();
    } catch { keep.boxed = 0; }
  };
  const drawChat = (end) => {
    chat.classList.toggle("jsbox", keep.with === BOX);
    if (keep.with === BOX) { drawBox(); return; }
    const down = end || low(), rows = shown();
    chat.replaceChildren(...(rows.length ? rows.map(bubble) : [h("p.quiet", null, t(keep.with ? "jsEmpty" : "jsNone"))]));
    if (down) chat.scrollTop = chat.scrollHeight;
  };
  const talk = (call) => {
    keep.with = call;
    if (call && call !== BOX && !keep.open.includes(call)) keep.open.push(call);
    const old = [...keep.messages.values()].filter((m) => !m.sent && m.via && partner(m) === call).at(-1);
    if (old && !(call in keep.via)) keep.via[call] = old.via; // answer the way it came
    drawTabs();
    drawChat(true);
    measure();
    update();
  };
  const put = (news) => {
    for (const m of news) keep.messages.set(m.id, m);
    while (keep.messages.size > MOST) keep.messages.delete(keep.messages.keys().next().value);
  };
  ctx.onNews((news) => {
    if (keep.messages.size && news[0].id < Math.min(...keep.messages.keys()) - MOST) keep.messages.clear();
    put(news);
    drawTabs();
    if (keep.with === BOX) { drawBox(); return; }
    const down = low();
    if (chat.querySelector("p")) { drawChat(true); return; }
    for (const m of news) {
      const old = chat.querySelector(`[data-id="${m.id}"]`);
      if (!shown().includes(m)) continue;
      if (old) old.replaceWith(bubble(m)); else chat.append(bubble(m));
    }
    if (down) chat.scrollTop = chat.scrollHeight;
  });
  const load = async () => {
    try {
      const got = await api("GET", "js8");
      keep.messages.clear();
      put(got);
      if (!keep.loaded) { keep.loaded = true; for (const m of got) { const p = partner(m); if (p) keep.seen[p] = m.id; } }
      drawTabs();
      drawChat(true);
    } catch { /* comes with the next message */ }
  };

  // -- sending
  let beat = 0, asked = 0, count = 0;
  const ours = () => js8.sending && js8.user === me.user;
  const pulse = () => { // tells the station that somebody is still looking
    if (!here() || !chat.isConnected || !js8.sending && Date.now() - (keep.began || 0) > 4000) { clearInterval(beat); beat = 0; return; }
    if (++count % 2 === 0) send("beat");
  };
  const begin = (cmd, value, more) => {
    if (js8.sending) { tell("transmitting"); return; }
    tell("");
    keep.began = Date.now();
    send(cmd, value, more);
    if (!beat) beat = setInterval(pulse, 500);
  };
  const go = (text, to) => begin("send", text, { to: to ?? keep.with, via: to === undefined ? keep.via[keep.with] || "" : "" });
  // -- which way, and leaving a message in the mailbox of a station
  const path = h("div.row.jsway", null);
  const ways = () => {
    const call = keep.with, now = keep.via[call] || "", others = (js8.stations || []).filter((s) => s.call !== call && base(s.call) !== my()).map((s) => s.call).slice(0, 3);
    if (now && !others.includes(now)) others.splice(2, 1, now);
    const state = JSON.stringify([call, now, others, !!js8.sending]);
    path.hidden = !call || call === BOX || !others.length;
    if (path.dataset.now === state) return;
    path.dataset.now = state;
    path.replaceChildren(h("span.quiet", null, t("jsWay")), ...["", ...others].map((via) => {
      const b = h("button.b.small", { type: "button", disabled: !!js8.sending, onclick: () => { keep.via[call] = via; measure(); update(); } }, via ? `${t("jsVia")} ${via}` : t("jsDirect"));
      press(b, via === now);
      return b;
    }));
  };
  const field = (key, name, more) => { const f = h("input.i", { "aria-label": name, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", value: keep.leave[key], oninput: () => { keep.leave[key] = f.value; update(); }, onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); leave(); } }, ...more }); return f; };
  const at1 = field("at", t("jsAt"), { maxlength: 11, list: "jsnear" }), for1 = field("to", t("jsFor"), { maxlength: 11, list: "jsnear" }), text1 = field("text", t("jsText"), { maxlength: 300, placeholder: t("jsText"), class: "i jstype" });
  const near = h("datalist", { id: "jsnear" });
  const leave = () => {
    const { at: where, to, text } = keep.leave;
    if (!where.trim() || !to.trim() || !text.trim()) return;
    keep.left = { ...keep.leave };
    if (base(where.trim().toUpperCase()) === my()) { tell(""); keep.began = Date.now(); send("store", keep.left); } else begin("store", keep.left);
    if (!keep.wrong) keep.leave.text = text1.value = "";
  };
  const leaves = h("button.b.main", { type: "button", onclick: leave }, t("jsStore")), stop2 = h("button.b.halt", { type: "button", onclick: () => halt() }, `${t("stop")} (ESC)`);
  const has = button("", () => begin("send", "QUERY MSGS", { to: keep.leave.at.trim().toUpperCase() }));
  const mail = h("div.jsleave", null, h("div.row.jswho", null, h("label.row", null, h("span.quiet", null, t("jsAt")), at1), h("label.row", null, h("span.quiet", null, t("jsFor")), for1), has), h("div.jsgo", null, text1, leaves, stop2), near);
  const halt = () => { send("halt"); tell(""); };
  const long = h("span.quiet.jslong");
  const measure = async () => {
    const text = input.value.trim(), turn = ++asked;
    if (!text) { long.textContent = ""; long.className = "quiet jslong"; return; }
    await new Promise((yes) => setTimeout(yes, 250));
    if (turn !== asked) return;
    try {
      const got = await api("POST", "js8/length", { text, to: keep.with, via: keep.via[keep.with] || "", log: logId() });
      if (turn !== asked) return;
      long.textContent = got.seconds < 100 ? `${got.seconds} s` : `${Math.floor(got.seconds / 60)}:${String(got.seconds % 60).padStart(2, "0")} min`;
      long.title = `${got.parts} × ${speed()[2]} s`;
      long.className = got.long ? "warn jslong" : "quiet jslong";
      if (keep.wrong && keep.bad) { keep.bad = false; tell(""); }
    } catch (err) { if (turn === asked) { long.textContent = ""; keep.bad = true; tell(err.message); } }
  };
  const input = h("input.i.jstype", { maxlength: 400, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", value: keep.typed, oninput: () => { keep.typed = input.value; measure(); }, onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } } });
  const submit = () => {
    if (!input.value.trim() || keep.bad) return;
    go(input.value);
    keep.sent = input.value;
    if (!keep.wrong) { input.value = keep.typed = ""; measure(); }
    input.focus();
  };
  const goes = h("button.b.main", { type: "button", onclick: submit }, t("cwSend")), stop = h("button.b.halt", { type: "button", onclick: halt }, `${t("stop")} (ESC)`);
  const asks = ASKS.map((word) => button(word, () => go(word), t("js" + word.slice(0, -1))));
  const past = h("b"), bar = h("div.track.jsbar", { "aria-hidden": true }, past);
  const into = button(t("piLog"), () => {
    const call = keep.with, theirs = [...keep.messages.values()].filter((m) => !m.sent && partner(m) === call), s = js8.stations.find((x) => x.call === call);
    const told = theirs.filter((m) => m.value && /SNR$/.test(m.cmd)).at(-1)?.value, had = s?.db ?? theirs.at(-1)?.db;
    enter({ call, locator: s?.grid || "", rst_sent: had === undefined || had === null ? "" : (had < 0 ? "-" : "+") + String(Math.abs(had)).padStart(2, "0"), rst_rcvd: told || "" });
  });
  const info = h("input.i", { maxlength: 60, autocomplete: "off", spellcheck: "false", placeholder: "FTDX10, 20 W, DIPOLE", onchange: () => send("set", { info: info.value }), onkeydown: (e) => { if (e.key === "Enter") info.blur(); } });
  live(() => { if (document.activeElement !== info) info.value = js8.info || ""; });

  const error = h("p.error.note", { role: "alert" }), locked = h("div.alarm", { role: "alert" }), why = h("p"), mode = h("div.row"), modeText = h("p.warn"), late = h("p.warn");
  locked.append(why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  const change = h("button.b.small", { type: "button", onclick: () => command({ dev: "place", cmd: "js8" }) }, t("pkMode"));
  mode.append(modeText, change);
  let before = "";
  live(() => {
    hint.hidden = !!js8.on;
    hint.textContent = t("ftOff");
    own.style.left = at(js8.hz);
    own.style.width = speed()[3] / (HIGH - LOW) * 100 + "%";
    heard();
    if (js8.box && keep.boxed !== js8.box) loadBox();
    ways();
    const inBox = keep.with === BOX, someone = keep.with && !inBox, calls = (js8.stations || []).map((s) => s.call).join();
    if (near.dataset.now !== calls) { near.dataset.now = calls; near.replaceChildren(...calls.split(",").filter(Boolean).map((c) => h("option", { value: c }))); }
    if (inBox && !keep.leave.at && js8.stations?.length && document.activeElement !== at1) keep.leave.at = at1.value = js8.stations[0].call;
    mail.hidden = !inBox;
    typing.hidden = asking.hidden = inBox;
    has.hidden = !keep.leave.at.trim() || base(keep.leave.at.trim().toUpperCase()) === my();
    has.textContent = t("jsHas").replace("{call}", keep.leave.at.trim().toUpperCase());
    const on = !!js8.sending, online = rig.status === "online", fits = ["PKTUSB", "USB"].includes(rig.mode), there = someone && way(js8.stations?.find((s) => s.call === keep.with)?.grid);
    point.hidden = !someone || !rotor.enabled || !there;
    point.textContent = `${t("jsTurn")} ${keep.with}`;
    point.disabled = rotor.status !== "online";
    into.hidden = !someone;
    input.placeholder = keep.with ? `${t("jsTo")} ${keep.with}` : t("jsToAll");
    for (const b of asks) b.disabled = on || !someone;
    for (const b of [cq, who, goes, leaves, has]) b.disabled = on;
    past.style.width = on && js8.parts ? js8.part / js8.parts * 100 + "%" : "0";
    if (note() && keep.sent && Date.now() - keep.began < 3000) { // refused: what was written is not lost
      if (!input.value) input.value = keep.typed = keep.sent;
      keep.sent = "";
    }
    if (note() && keep.left && Date.now() - keep.began < 3000) {
      if (!text1.value) text1.value = keep.leave.text = keep.left.text;
      keep.left = null;
    }
    error.textContent = keep.wrong || note() || (js8.note ? fail(js8.note) : "");
    error.hidden = !error.textContent;
    locked.hidden = !tx.stop;
    if (tx.stop) why.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr}` : "");
    mode.hidden = !online || rig.mode === "PKTUSB" && tx.enabled;
    modeText.textContent = !fits ? t("e_ft_mode") : tx.enabled ? "" : t("txIsOff");
    modeText.hidden = !modeText.textContent;
    change.hidden = rig.mode === "PKTUSB";
    late.hidden = Math.abs(js8.late ?? 0) < 1.2;
    late.textContent = t("ftClock");
    const now = [js8.part, js8.parts, js8.sending].join();
    if (now !== before) { before = now; const run = [...keep.messages.values()].filter((m) => m.sent && !m.done).at(-1), old = run && chat.querySelector(`[data-id="${run.id}"]`); if (old) old.replaceWith(bubble(run)); }
    if (ours() && !beat && Date.now() - (keep.began || 0) < 600000) beat = setInterval(pulse, 500);
    if (on && js8.user !== me.user) { error.hidden = false; error.textContent = `${t("cwOn")} ${called(me, js8.user)}`; }
  });

  const pressed = (e) => {
    if (!chat.isConnected) { document.removeEventListener("keydown", pressed); return; }
    if (e.key === "Escape" && !document.querySelector("dialog[open]")) halt();
  };
  document.addEventListener("keydown", pressed);
  let moved = 0;
  const awake = () => { if ((js8.auto || js8.beacon || js8.relay) && Date.now() - moved > 20000) { moved = Date.now(); send("awake"); } }; // somebody is here
  const typing = h("div.jsgo", null, input, long, goes, stop), asking = h("div.row", null, h("span.quiet", null, t("jsAsk")), asks);
  const page = h("section.panel.tight.js8", { "aria-label": "JS8call", onpointermove: awake, onkeydown: awake }, h("div.row.apart", null, h("div.row", null, ctx.digi(), speeds, each), h("div.row.jsself", null, turn("auto", t("jsAuto"), t("jsAutoN")), turn("relay", t("jsRelay"), t("jsRelayN")), turn("beacon", t("jsBeacon"), t("jsBeaconN")), next)),
    h("div", null, box, h("div.scale", { "aria-hidden": true }, [200, 760, 1320, 1880, 2440, 3000].map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))), late,
    h("div.jspair", null, h("div.jscol", null, h("div.row.apart", null, h("h2", null, t("jsHeard")), many), stations, h("div.row", null, cq, who, point), h("label.jsinfo", { title: t("jsInfoN") }, h("span.quiet", null, t("jsInfo")), info)),
      h("div.jscol", null, h("div.row.apart", null, picks, into), chat, bar, locked, mode, error, path, typing, asking, mail)));
  keep.boxed = 0;
  setTimeout(() => { send("awake"); drawTabs(); drawChat(true); load(); if (input.value) measure(); });
  if (ours()) beat = setInterval(pulse, 500);
  return page;
}
