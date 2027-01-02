import { called } from "/static/called.js";
import { weatherBar, weatherWindow } from "/static/localweather.js";
import { equalizer } from "/static/eq.js";
import english from "/static/lang/en.js";
import { Receiver, TOP } from "/static/receiver.js";
import { Fall, LOW, HIGH } from "/static/digital.js";
import { Spectrum } from "/static/spectrum.js";
import { webcamPage, webcamCard, webcamWindow } from "/static/webcam.js";
import { Microphone } from "/static/mic.js";
import { worldMap, wheelKey, mapX, mapY } from "/static/map.js";
import { landAround } from "/static/azimuth.js";
import { logAtlas } from "/static/atlas.js";
import { cwPage } from "/static/cw.js";
import { guidePage } from "/static/guide.js";
import { netPanel } from "/static/net.js";
import { rttyPage } from "/static/rtty.js";
import { sstvPage } from "/static/sstv.js";
import { freedvPanel } from "/static/freedv.js";
import { cwreadPanel } from "/static/cwread.js";
import { awardsPage } from "/static/awards.js";
import { lotwCard } from "/static/lotw.js";
import { pskPage } from "/static/psk.js";
import { js8Page } from "/static/js8.js";
import { wsprPage } from "/static/wspr.js";
import { PROGRAMS as USED, SOURCES as DATA } from "/static/credits.js";
import { read, sideband, showList, syncAll, getConfirmations, konami } from "/static/commands.js";
import { winlinkPage, winlinkCard, modemCards, formsCard } from "/static/winlink.js";
import "/static/drop.js";

// -- helpers ---------------------------------------------------------------

const store = {
  get(key, fallback) { try { return localStorage.getItem("easyrig." + key) ?? fallback; } catch { return fallback; } },
  set(key, value) {
    if (store.get(key) === String(value)) return;
    try { localStorage.setItem("easyrig." + key, value); } catch { /* private window */ }
    prefs.changed(key, String(value));
  },
};
/** The server keeps all that for each user, see prefs.py. The browser only has a copy, so that the page can be drawn at once. */
const prefs = (() => {
  const OWN = ["mic", "comp", "compby", "volume", "silent", "echo", "echoby", "cwloud", "wheel"]; // depends on the device
  const HERE = /^(front|device|prefsof|echo|log\..*|dx|ota|camwin)$/; // means something only in this browser
  const PLAIN = /^[A-Za-z0-9_.]{1,40}$/;
  let user = null, news = {}, timer = 0, device = "";
  const local = () => { try { return Object.fromEntries(Object.keys(localStorage).filter((k) => k.startsWith("easyrig.")).map((k) => [k.slice(8), localStorage.getItem(k)]).filter(([k]) => PLAIN.test(k) && !HERE.test(k))); } catch { return {}; } };
  const sort = (all) => { const parts = { common: {}, own: {} }; for (const [k, v] of Object.entries(all)) parts[OWN.includes(k) ? "own" : "common"][k] = v; return parts; };
  const send = async (leaving) => {
    clearTimeout(timer);
    const now = news;
    if (!user || !Object.keys(now).length) return;
    news = {};
    try {
      const answer = await fetch("/api/prefs", { method: "PUT", keepalive: !!leaving, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ device, ...sort(now) }) });
      if (answer.status >= 500) throw new Error("later");
    } catch { news = { ...now, ...news }; timer = setTimeout(send, 5000); }
  };
  addEventListener("pagehide", () => send(true));
  document.addEventListener("visibilitychange", () => { if (document.hidden) send(true); });
  return {
    changed(key, value) {
      if (HERE.test(key)) return;
      news[key] = value; // before the login: chosen there, so it counts for whoever logs in
      if (user) { clearTimeout(timer); timer = setTimeout(send, 800); }
    },
    /** Before the pages of a user are drawn. True if something is different now. */
    async load(name) {
      if (user === name) return false;
      clearTimeout(timer);
      user = null;
      const chosen = news, before = local();
      try {
        device = localStorage.getItem("easyrig.device") || "";
        if (!device) { device = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join(""); localStorage.setItem("easyrig.device", device); }
        const got = await api("GET", "prefs?device=" + device), last = localStorage.getItem("easyrig.prefsof"), mine = !last || last === name, old = sort(before);
        // Up to 0.72 only the browser had this: the first one to log in takes it along.
        const common = got.any || !mine ? got.common : old.common, own = got.known || !mine || !Object.keys(old.own).length ? got.own : old.own;
        const all = { ...common, ...own };
        for (const key of ["lang", "theme"]) if (!(key in all) && key in before) all[key] = before[key]; // as the login has just looked
        Object.assign(all, chosen);
        for (const key of Object.keys(before)) if (!(key in all)) localStorage.removeItem("easyrig." + key);
        for (const [key, value] of Object.entries(all)) localStorage.setItem("easyrig." + key, value);
        localStorage.setItem("easyrig.prefsof", name);
        user = name;
        const known = { ...got.common, ...(got.known ? got.own : {}) };
        news = Object.fromEntries(Object.entries(all).filter(([key, value]) => PLAIN.test(key) && known[key] !== value));
        send();
        return true;
      } catch { news = chosen; return false; } // as before: what the browser knows
    },
    leave() { user = null; news = {}; clearTimeout(timer); },
    flush: () => send(true),
  };
})();
// One file per language under lang/; only English and the chosen one are loaded.
// In the order of their own names, those with other letters at the end.
const LANGS = { cs: "Čeština", da: "Dansk", de: "Deutsch", en: "English", es: "Español", fr: "Français", hr: "Hrvatski", it: "Italiano", hu: "Magyar",
  nl: "Nederlands", nb: "Norsk", pl: "Polski", pt: "Português", sv: "Svenska", ru: "Русский", zh: "中文", ja: "日本語", ko: "한국어" };
let lang = "en", texts = english;
const t = (key) => texts[key] ?? english[key] ?? key;
const fail = (word) => t(["e_" + word, word, String(word).replace(/^md_/, "r_")].find((key) => /^(e|stop|r)_/.test(key) && english[key]) || "e_other");
async function speak(code) {
  if (!LANGS[code]) return;
  texts = (await import(`/static/lang/${code}.js`)).default;
  lang = code;
}
const wanted = () => (navigator.languages || []).map((l) => l.slice(0, 2).toLowerCase()).map((l) => (["no", "nn"].includes(l) ? "nb" : l)).find((l) => LANGS[l]);

/** h("div.class", { attributes, onclick }, children...) */
function h(tag, attrs, ...children) {
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name);
  if (classes.length) el.className = classes.join(" ");
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "value" || key === "checked" || key === "disabled" || key === "hidden") el[key] = value;
    else if (value !== undefined && value !== null && value !== false) el.setAttribute(key, value === true ? "" : value);
  }
  if (attrs?.type === "checkbox") el.setAttribute("role", "switch"); // it looks like one, too
  el.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}
/** The same for SVG. */
function g(tag, attrs, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  el.append(...children);
  return el;
}
const field = (label, input) => h("label", null, label, input);
const options = (list, value) => list.map(([v, text]) => h("option", { value: v, selected: String(v) === String(value) }, text));
/** A password field with a button that shows what has been typed. */
function visible(input) {
  const eye = h("button.b.small", { type: "button", "aria-pressed": "false", onclick: () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    press(eye, show);
    eye.textContent = t(show ? "hide" : "show");
    input.focus();
  } }, t("show"));
  return h("span.secret", null, input, eye);
}
/** Small drawings instead of words; the word is still there for the tooltip and for screen readers. */
function icon(kind, label, onclick) {
  const paths = { edit: "M4 20l1-4.5L16.5 4a2.1 2.1 0 0 1 3 0l.5.5a2.1 2.1 0 0 1 0 3L8.500 19z M14.500 6l3.500 3.500", del: "M5 5l14 14M19 5L5 19", leave: "M13 4H5v16h8M10 12h11M17 8l4 4-4 4", info: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM12 11v5.500M12 7.500v.01" };
  return h("button.icon." + kind, { type: "button", title: label, "aria-label": label, onclick },
    g("svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor", "stroke-width": kind === "del" ? 3.2 : 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, g("path", { d: paths[kind] })));
}
const press = (el, on) => el.setAttribute("aria-pressed", on ? "true" : "false");

async function api(method, path, body) {
  const raw = body instanceof Blob;
  const answer = await fetch("/api/" + path, {
    method, body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
    headers: body === undefined || raw ? {} : { "Content-Type": "application/json" },
  });
  const data = await answer.json().catch(() => ({}));
  if (answer.status === 401 && me.login) goodbye(data);
  if (!answer.ok) throw Object.assign(new Error(data.error || "other"), data);
  return data;
}

// -- state -----------------------------------------------------------------

const app = document.getElementById("app");
const rig = {}, rotor = {}, antenna = {}, sdr = {}, tx = {}, cluster = {}, ft = {}, winlink = {}, webcam = { cams: [] }, cw = {}, rtty = {}, psk = {}, js8 = {}, wspr = {}, sstv = {}, freedv = {}, cwread = {};
let spots = [], newest = 0; // of the DX cluster
/** A window of its own with a single page in it, see popOut(). */
const WINDOWS = ["cluster", "xota", "weather", "log", "awards", "webcam"], only = WINDOWS.find((id) => location.hash === "#window=" + id) || "";
let me = {}, tab = only || "station", live = [], socket = null, connected = false, capsKey = "", ticker = null;
let message = "", messageOf = "rig", messageTimer = 0, draft = {};
let turn = null, turnAt = 0; // club station: who is at the station, and when we heard it
const receiver = new Receiver(() => update());
/** Receiving never needs a button. Browsers only play sound after a click or a key, so the first one starts it. */
const listen = () => { if (me.login && !me.desk && !only && !receiver.on && !receiver.silent) receiver.start().catch(() => receiver.stop()); };
for (const kind of ["click", "keydown"]) document.addEventListener(kind, (e) => { if (!e.target.closest?.(".sound")) listen(); }, true);
const spectrum = new Spectrum();
const mic = new Microphone(() => update(), (word) => say(fail(word), "mic"));
mic.with = () => (tab === "freedv" ? { freedv: true, log: logNow().id } : {});
let talkedOn = "";
/** The pages with a button for talking, and the modes of the radio that go with them. */
const talks = () => tab === "station" || (tab === "freedv" && freedv.possible);
const spoken = (mode) => (tab === "freedv" ? ["PKTUSB", "PKTLSB"] : VOICE).includes(mode);
/** What is kept takes effect. */
async function adopt() {
  receiver.setVolume(Number(store.get("volume", 0.6)));
  receiver.silence(store.get("silent") === "yes");
  receiver.setEcho({ on: store.get("echo") === "1", volume: Number(store.get("echoby", 0.3)) });
  mic.setGain(Number(store.get("mic", 0.5)));
  mic.setComp({ on: store.get("comp") === "1", amount: Number(store.get("compby", 0.35)) });
  document.documentElement.classList.toggle("light", store.get("theme") === "light");
  const wish = store.get("lang");
  if (wish && wish !== lang && LANGS[wish]) await speak(wish).catch(() => { /* no connection: the language stays */ });
}
/** Who is logged in here? Then with his own settings. */
async function whoAmI() {
  me = await api("GET", "me");
  if (me.login && await prefs.load(me.user)) await adopt();
}
const setComp = (more) => { mic.setComp({ ...mic.comp, ...more }); store.set("comp", mic.comp.on ? "1" : ""); store.set("compby", String(mic.comp.amount)); eq.again(); update(); };

const VOICE = ["USB", "LSB", "AM", "AMN", "FM", "FMN"];
const MAIN = ["LSB", "USB", "CW", "AM", "FM", "RTTY", "PKTUSB"];
/** The names as at the radio. short: only the kind, for its button. Yaesu calls them after the sideband, the others say "reverse". */
const modeName = (m, short) => {
  if (short) return m === "PKTUSB" ? "DATA" : m;
  const side = /^Yaesu (FT-?DX|FT-?(710|891|950|991|2000|450)|FT-?X)/i.test(rig.name || "") ? { CW: "CW-U", CWR: "CW-L", RTTY: "RTTY-L", RTTYR: "RTTY-U" } : { CWR: "CW-R", RTTYR: "RTTY-R" };
  return side[m] || { PKTUSB: "DATA-U", PKTLSB: "DATA-L", PKTFM: "DATA-FM", "FM-D": "DATA-FM", PKTFMN: "DATA-FM-N", "AM-D": "DATA-AM", AMN: "AM-N", FMN: "FM-N" }[m] || m;
};
const showFreq = (hz) => {
  const p = String(Math.floor(hz / 10)).padStart(6, "0");
  return p.slice(0, -5) + "." + p.slice(-5, -2) + "." + p.slice(-2);
};

function say(text, dev = "rig") {
  message = text;
  messageOf = dev;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { message = ""; update(); }, 6000);
  update();
}
function update() { for (const f of live) f(); eq.update(); }

/** A value just changed here wins over the radio's answer for a moment, so controls do not jump back. */
class Hold {
  constructor() { this.until = 0; this.timer = null; this.sent = 0; }
  active() { return Date.now() < this.until; }
  send(make) {
    this.until = Date.now() + 900;
    clearTimeout(this.timer);
    const go = () => { this.sent = Date.now(); command(make()); };
    const wait = this.sent + 90 - Date.now();
    if (wait <= 0) go(); else this.timer = setTimeout(go, wait);
  }
}
const holds = {};
/** Is the wheel turned the other way round? A Mac does so with "natural scrolling", which is its default. The page cannot see it, so there is a switch. */
const mac = /Mac/.test(navigator.platform);
const upwards = (e) => e.deltaY < 0 !== (store.get("wheel", mac ? "1" : "") === "1");
const hold = (name) => (holds[name] ||= new Hold());
const eq = equalizer({ h, g, t, api, fail, mic, tx, icon, update, upwards, live: (f) => live.push(f) });

function command(msg) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(msg));
}

/** Back to the login; why: what the server said, for example that somebody else is at the station. */
function goodbye(why) {
  me = { ...me, login: false, why };
  prefs.leave();
  if (mic.on) mic.stop();
  const old = socket;
  socket = null;
  old?.close();
  draft = {};
  draftsOf = greeted = null;
  typed = "";
  document.querySelector(".twostep")?.close();
  try { delete sessionStorage.later; delete sessionStorage.mfa; } catch { /* nothing kept */ }
  Object.assign(filter, { call: "", band: "", mode: "", start: "", end: "" });
  tab = only || "station";
  setting = "me";
  winlinkPage.open = null;
  turn = null;
  webcam.cams = [];
  camWindow();
  draw();
}
/** Also if the station does not answer: then the browser goes on trying to tell it, but nobody has to wait for that. */
const logout = async () => { await Promise.race([prefs.flush(), new Promise((done) => setTimeout(done, 1500))]); await Promise.race([api("POST", "logout").catch(() => { /* already out */ }), new Promise((done) => setTimeout(done, 3000))]); goodbye(); };
/** Switch the radio off? If EasyRIG has never switched it on, it might stay off. */
function offWindow() {
  const box = h("dialog.panel.leavebox", { "aria-label": t("pwAsk"), onclose: () => box.remove() }, h("h2", null, t("pwAsk")), h("p" + (rig.power?.proven ? "" : ".error"), null, t(rig.power?.proven ? "pwBack" : "pwTry")),
    h("div.leaving", null, h("button.b.halt", { type: "button", onclick: () => { box.close(); command({ cmd: "power", value: false }); } }, t("pwOff")), h("button.b", { type: "button", onclick: () => box.close() }, t("cancel"))));
  document.body.append(box);
  box.showModal();
}

const farewell = async () => {
  await logout();
  app.replaceChildren(h("section.panel.farewell", null, h("div.brand", null, "Easy", h("span", null, "RIG")), h("p", null, t("sysOffOk")), h("p.quiet", null, t("sysOffN"))));
};
const closing = {}; // what happens before the computer goes off, see closing.py
/** How far it is. Whoever loads the page again meanwhile sees it, too. */
function closingWindow() {
  let box = document.querySelector(".closingbox");
  if (!closing.word || !me.leave || only) { box?.close(); return; }
  if (closing.word === "off") { box?.close(); farewell(); return; }
  if (!box) {
    box = h("dialog.panel.leavebox.closingbox", { "aria-label": t("sysOff"), oncancel: (e) => e.preventDefault(), onclose: () => box.remove() });
    document.body.append(box);
    box.showModal();
  }
  const names = { antenna: t("ofAnt").replace("{name}", antenna.name || ""), rotor: t("ofPark"), radio: t("pwOff") }, marks = { wait: "○", run: "●", done: "✓", failed: "✕" };
  const note = h("p.error.note", { role: "alert" }), act = (path, body) => async () => { try { await api("POST", "system/" + path, body); } catch (err) { note.textContent = fail(err.message); } }, stuck = closing.word === "stuck";
  box.replaceChildren(h("h2", null, t("sysOff")), h("div.closingsteps", { role: "status" }, [...Object.entries(closing.steps), ["", "wait"]].map(([step, word]) => h("div." + word, null, h("span", { "aria-hidden": "true" }, marks[word]), step ? names[step] : t("sysOff")))),
    h("p" + (stuck ? ".error" : ".quiet"), null, t(stuck ? "ofStuck" : "ofRun")),
    h("div.leaving", null, stuck && h("button.b.halt", { type: "button", onclick: act("poweroff", { before: [] }) }, t("ofNow")), h("button.b", { type: "button", onclick: act("stay") }, t("ofStay"))), note);
}

/** An administrator can switch off the computer when he leaves. */
async function leaveWindow(sure = false) { // sure: he has asked for switching off, otherwise he is only leaving
  if (document.querySelector(".leavebox")) return;
  const error = h("p.error.note", { role: "alert" }), warn = h("div.stack.close"), buttons = h("div.leaving"), first = h("div.stack.close", { hidden: true }), before = {};
  const off = h("button.b.halt", { type: "button", onclick: async () => {
    off.disabled = true;
    error.textContent = "";
    const wanted = Object.keys(before).filter((step) => before[step].checked);
    if (Object.keys(before).length) store.set("before", JSON.stringify(Object.fromEntries(Object.entries(before).map(([step, on]) => [step, on.checked]))));
    try { await api("POST", "system/poweroff", { before: wanted }); } catch (err) { error.textContent = fail(err.message); off.disabled = false; return; }
    box.close();
    if (!wanted.length) await farewell(); // otherwise closingWindow() shows how far it is
  } }, t("lvOff"));
  const box = h("dialog.panel.leavebox", { "aria-label": t(sure ? "sysOff" : "logout"), onclose: () => box.remove() }, h("h2", null, t(sure ? "sysOff" : "logout")), first, buttons, warn, h("p.quiet", null, t("sysOffN")), error);
  if (!sure) buttons.append(h("button.b.main", { type: "button", onclick: () => { box.close(); logout(); } }, t("lvOnly")));
  buttons.append(off, h("button.b", { type: "button", onclick: () => box.close() }, t("cancel")));
  document.body.append(box);
  box.showModal();
  const { others, local, before: can = {} } = await api("GET", "leave").catch(() => ({ others: [], local: true }));
  const last = (() => { try { return JSON.parse(store.get("before", "{}")) || {}; } catch { return {}; } })();
  const row = (step, text) => { before[step] = h("input", { type: "checkbox", checked: !!last[step] }); return h("label.row", null, before[step], text); };
  const hintRig = can.radio && !can.proven && h("p.warn", { hidden: true }, t("pwTry"));
  const rows = [can.antenna && row("antenna", t("ofAnt").replace("{name}", can.antenna)), can.rotor && (typeof can.park === "number" ? row("rotor", `${t("ofPark")} (${can.park}°)`) : h("p.quiet", null, t("ofNoPark"))), can.radio && row("radio", t("pwOff")), hintRig].filter(Boolean);
  if (hintRig) { const show = () => { hintRig.hidden = !before.radio.checked; }; before.radio.addEventListener("change", show); show(); }
  if (rows.length) { first.append(h("p", null, t("ofAsk")), ...rows); first.hidden = false; }
  warn.append(...(others.length ? [h("p.warn", null, `${t("lvOthers")} ${others.map((user) => called(me, user)).join(", ")}`)] : []), ...(local ? [] : [h("p.warn", null, t("lvFar"))]));
}
// What somebody is writing goes to the server once a second, so that a power failure takes nothing away.
const pageId = (() => { const make = () => Math.random().toString(36).slice(2, 12); if (only) return make(); try { return sessionStorage.page ||= make(); } catch { return make(); } })(); // the same after loading the page again
let draftsOf = null, draftSent = "", mailDraft = null;
const draftNow = () => JSON.stringify(Object.fromEntries(Object.entries(draft).filter(([, v]) => v)));
async function loadDrafts() {
  if (only || draftsOf?.user === me.user) return; // there is no form in it
  const mine = draftsOf = { user: me.user, ready: false };
  try {
    const got = await api("GET", "draft"), now = Date.now() / 1000;
    if (draftsOf !== mine) return;
    // A message that is being written on another page at this moment stays there.
    mailDraft = got.mail && (got.mail.page === pageId || Math.abs(now - got.mail.time) > 40) ? got.mail.data : null;
    draftSent = "{}";
    if (got.qso && draftNow() === "{}" && now - got.qso.time < 43200) {
      draft = { ...got.qso.data };
      draftSent = draftNow();
      if (document.querySelector("form.log")) draw();
    }
    mine.ready = true;
  } catch { if (draftsOf === mine) draftsOf = null; }
}
setInterval(() => {
  if (!me.login || !draftsOf?.ready || draftsOf.user !== me.user) return;
  const now = draftNow();
  if (now === draftSent) return;
  draftSent = now;
  api("PUT", "draft/qso", { page: pageId, data: JSON.parse(now) }).catch(() => { draftSent = ""; });
}, 1000);

/** After a login: the second step, and for an administrator what had to be repaired, and whether there is a new version. */
let greeted = null;
async function greet() {
  if (greeted === me.user) return;
  greeted = me.user;
  await secondWindow();
  if (!me.admin) return;
  if (me.rescued) await rescueWindow(me.rescued);
  if (me.certificate) await oldCertificate(me.certificate);
  if (me.samevpn) await sameWayWindow(me.samevpn);
  try {
    let info = await api("GET", "update");
    if (Date.now() / 1000 - info.checked > 3600) info = await api("POST", "update/check");
    const later = (() => { try { return sessionStorage.later; } catch { return ""; } })();
    if (!info.news.length || later === info.latest || (info.state && info.state !== "failed")) return;
    const calm = () => me.login && tab !== "guide" && !document.querySelector("dialog[open]") && !rig.ptt && !mic.on;
    while (!calm()) { if (!me.login) return; await new Promise((done) => setTimeout(done, 2000)); }
    updateWindow(info);
  } catch { /* no network: the page SYSTEM tells more */ }
}
/** Whoever has no second step yet is asked for it at every login, wherever he comes from. He can put it off, at home he gets in without it. */
let typed = ""; // the password from the login, until the first page is there
function secondWindow() {
  const word = typed;
  typed = "";
  try { if (sessionStorage.mfa) return Promise.resolve(); } catch { /* asks again next time */ }
  if (!me.mfa || me.mfa.set || document.querySelector(".twostep")) return Promise.resolve();
  return new Promise((done) => {
    const close = h("button.b", { type: "button", onclick: () => box.close() }, t("mfaLater"));
    const box = h("dialog.panel.newsbox.twostep", { "aria-label": t("mfaT"), onclose: () => { try { sessionStorage.mfa = "1"; } catch { /* asks again next time */ } box.remove(); done(); } },
      h("p.warn", null, t("mfaWant")), secondCard({ shown: () => { close.hidden = true; }, closed: () => box.close(), word }), h("div", null, close));
    document.body.append(box);
    box.showModal();
  });
}
/** The uploaded certificate has to be replaced soon. Once for each login. */
function oldCertificate(own) {
  delete me.certificate;
  return new Promise((done) => {
    const box = h("dialog.panel.newsbox", { "aria-label": t("tlsOwnT"), onclose: () => { box.remove(); done(); } }, h("h2", null, t("tlsOwnT")), h("p.warn", null, soonOver(own)), h("p", null, own.names.join(", ")),
      h("div.row", null, h("button.b.main", { type: "button", onclick: () => { box.close(); tab = "settings"; setting = "acc"; draw(); } }, t("settings")), h("button.b", { type: "button", onclick: () => box.close() }, t("mfaLater"))));
    document.body.append(box);
    box.showModal();
  });
}
const dayOf = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString(lang, { day: "2-digit", month: "2-digit", year: "numeric" });
const soonOver = (own) => t("tlsSoon").replace("{date}", dayOf(own.until));
/** Two users at the same address of the VPN: probably both devices have the same access, and then both stand still. */
function sameWayWindow(found) {
  delete me.samevpn;
  if (document.querySelector(".sameway")) return Promise.resolve();
  return new Promise((done) => {
    const read = (quiet) => () => { api("POST", "samevpn", { quiet }).catch(() => {}); box.close(); };
    const box = h("dialog.panel.newsbox.sameway", { "aria-label": t("vpT"), onclose: () => { box.remove(); done(); } }, h("h2", null, t("vpT")),
      h("p", null, h("strong", null, found.users.join(", ")), ` (${found.address}, ${new Date(found.time * 1000).toLocaleString(lang, { dateStyle: "short", timeStyle: "short" })})`),
      h("p", null, t("vpN")), h("p", null, h("strong", null, t("vpDo"))), h("p.quiet", null, t("vpFine")),
      h("div.row", null, h("button.b.main", { type: "button", onclick: read(false) }, t("rsOk")), h("button.b", { type: "button", onclick: read(true) }, t("vpQuiet"))));
    document.body.append(box);
    box.showModal();
  });
}
/** While somebody is transmitting or has another window open, it waits. */
async function sameWaySoon(found) {
  me.samevpn = found;
  while (rig.ptt || tx.on || mic.on || tab === "guide" || document.querySelector("dialog[open]")) { await new Promise((ok) => setTimeout(ok, 2000)); if (!me.login || !me.samevpn) return; }
  if (me.samevpn) sameWayWindow(me.samevpn);
}
function rescueWindow(all) {
  return new Promise((done) => {
    const box = h("dialog.panel.newsbox", { "aria-label": t("rsT"), oncancel: (e) => e.preventDefault(), onclose: () => { box.remove(); done(); } }, h("h2", null, t("rsT")), h("p", null, t("rsN")),
      h("ul", null, all.map((r) => h("li", null, h("strong", null, t(r.what === "log" ? "logbook" : "settings")), r.name ? ` (${r.name === "club" ? t("clubCall") : r.name})` : "", ": ", r.day ? `${t("rsFrom")} ${new Date(r.day + "T12:00:00").toLocaleDateString(lang)}` : t("rsNone")))),
      all.some((r) => r.what === "log") && h("p", null, t("rsLogN")),
      h("div", null, h("button.b.main", { type: "button", onclick: async () => { try { await api("POST", "rescued", {}); delete me.rescued; } catch { /* it comes again */ } box.close(); } }, t("rsOk"))));
    document.body.append(box);
    box.showModal();
  });
}
function updateWindow(info) {
  const error = h("p.error.note", { role: "alert" }), others = h("p.warn", { hidden: true });
  const go = h("button.b.main", { type: "button", onclick: async () => {
    go.disabled = true;
    try { await api("POST", "update/install"); } catch (err) { error.textContent = fail(err.message); go.disabled = false; return; }
    box.close();
    tab = "settings";
    setting = "sys";
    draw();
  } }, t("up_go"));
  const box = h("dialog.panel.newsbox", { "aria-label": t("up_new"), onclose: () => { try { sessionStorage.later = info.latest; } catch { /* asks again next time */ } box.remove(); } }, h("h2", null, `${t("up_new")} ${info.latest}${info.untested ? ` (${t("knTag")})` : ""}`), info.untested && h("p.warn", null, t("knOnN")),
    h("div.changes", null, changeList(info.news)), h("p", null, t(info.possible ? "up_note" : "e_manual")), others, error,
    h("div.row", null, info.possible && go, h("button.b", { type: "button", onclick: () => box.close() }, t("upLater"))));
  document.body.append(box);
  box.showModal();
  api("GET", "leave").then((a) => { others.hidden = !a.others.length; others.textContent = `${t("lvOthers")} ${a.others.map((user) => called(me, user)).join(", ")}`; }).catch(() => {});
}
let going = false; // the page loads itself again, nobody closes it
const reload = () => { going = true; location.reload(); };
// The browser only allows its own question here. Whoever then stays on the page is asked ours.
window.addEventListener("beforeunload", (e) => {
  if (going || !me.login || !me.leave?.ask) return;
  e.preventDefault();
  e.returnValue = "";
  setTimeout(() => setTimeout(leaveWindow, 100));
});
/** What is left of the time for transmitting; null: there is no limit. */
const txLeft = () => (tx.left === null ? "∞" : `${Math.floor(tx.left / 60)}:${String(tx.left % 60).padStart(2, "0")}`);
const minutes = (seconds) => `${Math.ceil(seconds / 60)} min`;
/** Why somebody cannot use the station right now. */
const refusal = (e) => {
  const word = e.error || e.message;
  if (word === "wait") return `${t("e_wait")} ${e.seconds}`;
  if (word === "occupied") return `${t("e_occupied")} ${e.user}.${e.seconds === null ? "" : ` ${t("freeIn")} ${minutes(e.seconds)}.`}`;
  if (word === "pause") return `${t("e_pause")} ${minutes(e.seconds)}.`;
  if (word === "user_here") return `${t("e_occupied")} ${e.user}.`;
  if (word === "admin_here") return `${t("e_admin_here")} ${e.user}.`;
  return word === "password" && me.club ? t("s_password") : fail(word);
};
// The logbook in use: the own one or that of the club station, as far as the user may.
// A QSL manager also sees those of the others, but only on the pages that work with the logbook: what he works himself never gets in there.
const logNow = () => { const all = (me.logs || []).filter((l) => !l.other || ["log", "awards"].includes(tab)), id = store.get("log." + me.user); return all.find((l) => l.id === id) || all[0] || { id: "own", call: "" }; };
const inLog = (path) => path + (path.includes("?") ? "&" : "?") + "log=" + encodeURIComponent(logNow().id);
function logPicker() {
  if (!me.club) return null;
  const name = (l) => l.call || called(me, me.user), all = me.logs.filter((l) => !l.other || ["log", "awards"].includes(tab));
  if (all.length < 2) return h("span.quiet", null, `${t("logbook")}: ${name(logNow())}`);
  const pick = h("select.i", { "aria-label": t("logbook"), onchange: () => { store.set("log." + me.user, pick.value); draw(); } },
    options(all.map((l) => [l.id, l.id.startsWith("u:") ? [l.call, l.name].filter(Boolean).join(", ") : `${name(l)} (${t(l.id === "own" ? "lOwn" : "lClub1")})`]), logNow().id));
  pick.style.width = "auto";
  pick.classList.add("slim");
  return pick;
}
/** Whoever clicks, types or turns the wheel is there. The server logs out who does nothing for too long, if that is switched on. */
let hereSeen = Date.now(), hereTold = 0;
const tellHere = () => { if (hereSeen > hereTold && socket?.readyState === WebSocket.OPEN) { hereTold = Date.now(); command({ dev: "here", cmd: "touch" }); } };
for (const kind of ["pointerdown", "keydown", "wheel"]) document.addEventListener(kind, (e) => { if (!e.isTrusted || !me.login) return; hereSeen = Date.now(); if (hereSeen - hereTold > 10000 || document.querySelector(".stillthere")) tellHere(); }, { passive: true, capture: true });
setInterval(tellHere, 10000);
/** Shortly before that: is somebody there? null: yes, in this or another window. */
function stillThere(seconds) {
  document.querySelector(".stillthere")?.close();
  if (!seconds) return;
  const end = performance.now() + seconds * 1000, text = h("p", { role: "timer" });
  const count = () => { text.textContent = t("idAsk").replace("{n}", Math.max(0, Math.ceil((end - performance.now()) / 1000))); };
  count();
  const timer = setInterval(count, 500);
  const box = h("dialog.panel.newsbox.stillthere", { "aria-label": t("idT"), onclose: () => { clearInterval(timer); box.remove(); } }, h("h2", null, t("idT")), text, h("div", null, h("button.b.main", { type: "button", onclick: () => box.close() }, t("idStay"))));
  document.body.append(box);
  box.showModal();
}
const secondsLeft = () => (turn && turn.left !== null ? Math.max(0, turn.left - (performance.now() - turnAt) / 1000) : null);

let testing = false; // the test mode of this user, see post_test in app.py
/** On all pages as long as the test mode is on. */
function testBanner() {
  const error = h("span.error", { role: "alert" });
  return h("div.testing", { role: "status" }, h("strong", null, t("testT")), h("span", null, t("testN")), error, h("button.b", { type: "button", onclick: async () => {
    try { await api("POST", "test", { on: false }); } catch (err) { error.textContent = fail(err.message); }
  } }, t("testEnd")));
}
function connect() {
  if (!me.login) return;
  const ws = socket = new WebSocket(`wss://${location.host}/ws`);
  spotsAsked = false;
  ws.onopen = () => { connected = true; tellHere(); toldPage = ""; tellPage(); update(); };
  ws.onmessage = (e) => {
    const data = JSON.parse(e.data);
    if (data.over) { stillThere(null); goodbye({ error: ["idle", "mfa_again"].includes(data.over) ? data.over : "over" }); return; }
    if ("idle" in data) { stillThere(data.idle); return; }
    if (data.error) { say(fail(data.error), data.dev); return; }
    if (data.samevpn && !only) { sameWaySoon(data.samevpn); return; }
    if ("turn" in data) { turn = data.turn; turnAt = performance.now(); }
    Object.assign(rig, data.rig);
    Object.assign(rotor, data.rotor);
    Object.assign(antenna, data.antenna);
    Object.assign(sdr, data.sdr);
    Object.assign(webcam, data.webcam);
    if (data.test && data.test.on !== testing) { testing = data.test.on; draw(); }
    if (data.book) bookChanged(data.book);
    Object.assign(tx, data.tx);
    Object.assign(cluster, data.cluster);
    Object.assign(ft, data.ft);
    Object.assign(winlink, data.winlink);
    Object.assign(cw, data.cw);
    Object.assign(rtty, data.rtty);
    Object.assign(psk, data.psk);
    Object.assign(js8, data.js8);
    Object.assign(wspr, data.wspr);
    Object.assign(sstv, data.sstv);
    Object.assign(freedv, data.freedv);
    Object.assign(cwread, data.cwread);
    if (data.closing) { Object.assign(closing, data.closing); closingWindow(); }
    if (data.sstv_rows) sstvRows?.(data.sstv_rows);
    if (data.rtty_text) rttyText?.(data.rtty_text);
    if (data.psk_text) pskText?.(data.psk_text);
    if (data.psk_signals || data.psk_phase) pskNews?.(data);
    if (data.js8_news) js8News?.(data.js8_news);
    if (data.lines) { ftLines = [...ftLines, ...data.lines].slice(-400); ftNew?.(data.lines); }
    askLog();
    if (data.spots) { spots = [...data.spots.reverse(), ...spots].slice(0, 1000); newSpots?.(); }
    receiver.mute(!!tx.on || eq.quiet);
    const key = [rig.status, JSON.stringify(rig.caps), rotor.enabled, antenna.enabled, antenna.name, sdr.enabled, sdr.scope, sdr.source, tx.enabled, cluster.enabled, sstv.error, JSON.stringify(webcam.cams)].join();
    if (key !== capsKey) { capsKey = key; if (!["settings", "about", "guide"].includes(tab)) draw(); else app.querySelector("header nav")?.replaceChildren(...tabButtons()); }
    update();
  };
  ws.onclose = async () => {
    if (socket !== ws) return;
    connected = false;
    update();
    setTimeout(async () => {
      const before = me.version;
      try { await whoAmI(); } catch { /* server restarts */ }
      if (me.version !== before) { reload(); return; } // updated: the page itself is old now
      if (me.login) connect(); else draw();
    }, 2000);
  };
}

// -- frame -----------------------------------------------------------------

const DESK = ["cluster", "xota", "weather", "log", "awards", "settings", "about"]; // for a QSL manager who may not transmit
function tabs() {
  return allTabs().filter(([id]) => !me.desk || DESK.includes(id));
}
function allTabs() {
  return [["station", t("phone")], ["freedv", "FreeDV"], ["cw", "CW"], ["digi", "DIGI-MODES"], ["sstv", "SSTV"], ["winlink", "Winlink"], ["cluster", "DX-Cluster"],
    ["xota", "xOTA"], ["weather", t("wx")], ["log", t("logbook")], ["awards", "Awards"], ...(webcam.cams.length || only === "webcam" ? [["webcam", "Webcam"]] : []), ["settings", t("settings")], ["about", "ABOUT"]];
}

/** Somebody logged, changed or deleted something: what marks the stations in the log has to follow. */
let bookState = "", bookTimer = 0, bookNews = null;
function bookChanged(all) {
  const now = JSON.stringify(Object.assign(bookChanged.all ||= {}, all)), first = !bookState;
  if (now === bookState) return;
  bookState = now;
  if (!first) ticksAgain();
  clearTimeout(bookTimer);
  if (!first) bookTimer = setTimeout(() => bookNews?.(), 300);
}

/** One of the pages in a window of its own, for example for a second screen. A second click brings it to the front. */
function popOut(id) {
  const win = window.open(location.pathname + "#window=" + id, "easyrig-" + id, `popup,width=${Math.min(1250, screen.availWidth - 80)},height=${Math.min(900, screen.availHeight - 80)}`);
  if (win) win.focus(); else say(t("popNo"));
}
// Between the windows of this browser. A spot taken in a window of its own is meant for the main one, where the QSO is logged.
const wire = "BroadcastChannel" in window ? new BroadcastChannel("easyrig") : null;
if (!only) {
  const front = () => store.set("front", pageId);
  setTimeout(() => { if (document.hasFocus()) front(); });
  addEventListener("focus", front);
}
const waiting = new Map();
wire?.addEventListener("message", ({ data }) => {
  if (data.done) { clearTimeout(waiting.get(data.done)?.timer); waiting.get(data.done)?.good?.(); waiting.delete(data.done); return; }
  if (only || !data.spot || !me.login || data.user !== me.user) return;
  // With several main windows only the one used last takes it.
  waiting.set(data.id, { timer: setTimeout(() => {
    waiting.delete(data.id);
    wire.postMessage({ done: data.id });
    takeSpot(data.spot, data.more, h("p"));
    if (["settings", "winlink", "guide"].includes(tab)) return; // there somebody may be writing
    if (spotPage && spotPage !== tab) goSpot(data.spot); else draw();
  }, store.get("front") === pageId ? 0 : 150) });
});
/** Hands a spot to the main window. Without one the radio is tuned from here, and the callsign waits on the server. */
function handOver(s, more, said, alone) {
  const id = Math.random().toString(36).slice(2);
  waiting.set(id, { good: said, timer: setTimeout(() => { waiting.delete(id); alone(); }, wire ? 500 : 0) });
  wire?.postMessage({ id, user: me.user, spot: s, more });
}

let spotAt = 0, spotDigi = "", spotPage = ""; // the frequency that was taken from a spot, and the page that suits it
const PAGE_OF = { station: "phone", cw: "cw", digital: "ft", js8: "js8", wspr: "wspr", psk: "psk", rtty: "rtty", sstv: "sstv", freedv: "freedv" };
/** The radio follows the page: mode and frequency. Only when somebody opens it, and never while something transmits. */
function suitMode(id, again) {
  if (!PAGE_OF[id] || rig.status !== "online") return;
  if (rig.ptt || tx.on || cw.on || cw.sending) {
    if (!again) setTimeout(() => { if (tab === id) suitMode(id, true); }, 1500); // leaving a page while talking there ends that first
    return;
  }
  command({ dev: "place", cmd: PAGE_OF[id], stay: id === spotPage && Math.abs(rig.freq - spotAt) < 20 });
}
/** The server receives what the open page shows. */
let toldPage = "";
function tellPage() {
  const page = PAGE_OF[tab] || (tab === "winlink" ? tab : "other");
  if (!connected || page === toldPage) return;
  toldPage = page;
  command({ dev: "page", cmd: page });
}
const placeBand = (page) => (band) => command({ dev: "place", cmd: page, band });

/** Silence without stopping what is received; remembered in this browser. */
function soundButton() {
  const icon = (...paths) => g("svg", { viewBox: "0 0 24 24", width: 20, height: 20, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, ...paths.map((d) => g("path", { d })));
  const button = h("button.b.theme.sound", { type: "button", role: "switch", onclick: () => {
    const silent = receiver.on && !receiver.silent;
    receiver.silence(silent);
    store.set("silent", silent ? "yes" : "no");
    if (!silent && !receiver.on) receiver.start().catch(() => { receiver.stop(); say(fail("other")); });
    update();
  } });
  let drawn = null;
  live.push(() => {
    const on = receiver.on && !receiver.silent;
    if (on === drawn) return;
    drawn = on;
    button.title = t(on ? "sndOff" : "sndOn");
    button.setAttribute("aria-label", t("sndName"));
    button.setAttribute("aria-checked", String(on));
    button.replaceChildren(icon("M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z", ...(on ? ["M15.5 9a4.2 4.2 0 0 1 0 6", "M18 6.5a8 8 0 0 1 0 11"] : ["M16 9.5l5 5M21 9.5l-5 5"])));
  });
  return button;
}

/** An own list, because the one of the system may open upwards. This one always opens downwards. */
function languagePicker() {
  const all = Object.entries(LANGS), items = all.map(([code, name], i) => h("li", { role: "option", id: "lang-" + code, lang: code, "aria-selected": String(code === lang), onclick: () => take(i), onpointermove: () => mark(i) }, name));
  const list = h("ul", { role: "listbox", id: "languages", "aria-label": t("lang"), hidden: true }, items);
  let at = all.findIndex(([code]) => code === lang);
  const mark = (i) => {
    at = Math.min(all.length - 1, Math.max(0, i));
    items.forEach((el, n) => el.classList.toggle("at", n === at));
    button.setAttribute("aria-activedescendant", items[at].id);
  };
  const outside = (e) => { if (!box.contains(e.target)) close(); };
  const close = () => {
    list.hidden = true;
    button.setAttribute("aria-expanded", "false");
    button.removeAttribute("aria-activedescendant");
    document.removeEventListener("pointerdown", outside);
  };
  const open = () => {
    list.hidden = false;
    // As long as there is room below; the rest can be scrolled.
    list.style.maxHeight = Math.max(150, innerHeight - button.getBoundingClientRect().bottom - 14) + "px";
    list.classList.toggle("left", button.getBoundingClientRect().right < list.offsetWidth + 8);
    button.setAttribute("aria-expanded", "true");
    mark(all.findIndex(([code]) => code === lang));
    items[at].scrollIntoView({ block: "nearest" });
    document.addEventListener("pointerdown", outside);
  };
  const take = async (i) => {
    close();
    if (all[i][0] === lang) return;
    try { await speak(all[i][0]); store.set("lang", lang); } catch { /* no connection: the language stays */ }
    draw();
    document.querySelector(".langs > button")?.focus();
  };
  const button = h("button.i", { type: "button", role: "combobox", "aria-haspopup": "listbox", "aria-controls": "languages", "aria-expanded": "false", "aria-label": `${t("lang")}: ${LANGS[lang]}`,
    onclick: () => (list.hidden ? open() : close()),
    onblur: (e) => { if (e.relatedTarget && !box.contains(e.relatedTarget)) close(); }, // not for a click into the list, which takes the focus away as well
    onkeydown: (e) => {
      const go = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
      if (go !== undefined) {
        e.preventDefault();
        if (list.hidden) open(); else mark(go);
      } else if (!list.hidden && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); take(at); }
      else if (!list.hidden && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
      else if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const first = (name) => name.normalize("NFD")[0].toLowerCase() === e.key.toLowerCase();
        const next = [...all.keys()].map((n) => (at + 1 + n) % all.length).find((n) => first(all[n][1]));
        if (next === undefined) return;
        if (list.hidden) open();
        mark(next);
      } else return;
      if (!list.hidden) items[at].scrollIntoView({ block: "nearest" });
    } }, h("span", null, LANGS[lang]), g("svg", { viewBox: "0 0 24 24", width: 14, height: 14, fill: "none", stroke: "currentColor", "stroke-width": 2.6, "aria-hidden": "true" }, g("path", { d: "M5 9l7 7 7-7" })));
  const box = h("div.langs", null, button, list);
  return box;
}

/** Dark or bright, kept in this browser. The sun leads to the bright look, the moon back. */
function themeButton() {
  const root = document.documentElement.classList;
  const icon = (...paths) => g("svg", { viewBox: "0 0 24 24", width: 20, height: 20, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, ...paths.map((d) => g("path", { d })));
  const show = () => {
    const name = t(root.contains("light") ? "thDark" : "thLight");
    button.title = name;
    button.setAttribute("aria-label", name);
    button.replaceChildren(root.contains("light") ? icon("M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z")
      : icon("M16.2 12a4.2 4.2 0 1 1-8.4 0 4.2 4.2 0 0 1 8.4 0z", "M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"));
  };
  const button = h("button.b.theme", { type: "button", onclick: () => { store.set("theme", root.toggle("light") ? "light" : "dark"); show(); } });
  show();
  return button;
}

const open = (id) => { if (tab !== id) suitMode(id); tab = id; draw(); };
/** One tab for all these, with a drop-down for the mode. Each of them still has a page of its own. */
/** The webcam lies over the page that is open, so that nothing has to be left for it. A click on its tab opens and closes it. */
let cams = null, camsOf = "";
function camWindow(flip) {
  const now = JSON.stringify([webcam.cams, lang]);
  const open = () => { camsOf = now; cams = webcamWindow({ h, t, store, closed: () => { cams = null; app.querySelector("header nav")?.replaceChildren(...tabButtons()); } }, webcam.cams); };
  const was = !!cams;
  if (cams && (flip || camsOf !== now)) cams.close();
  if (webcam.cams.length && !only && !cams && was !== !!flip) open();
  if (flip) app.querySelector("header nav")?.replaceChildren(...tabButtons());
}
const DIGI = { FT8: "digital", FT4: "digital", FT2: "digital", JT9: "digital", JT65: "digital", FST4: "digital", Q65: "digital", JS8: "js8", PSK: "psk", RTTY: "rtty", WSPR: "wspr", FST4W: "wspr" }, inDigi = () => Object.values(DIGI).includes(tab);
const digiTitle = (name) => (name === "JS8" ? "JS8call" : name); // in the log it is JS8, as ADIF calls it
const digiName = () => (tab === "digital" ? ft.mode : tab === "wspr" ? wspr.mode : Object.keys(DIGI).find((name) => DIGI[name] === tab));
function openDigi(name) {
  store.set("digi", name);
  if (DIGI[name] === "digital" && ft.mode !== name) ftDo(tab === "digital" ? "mode" : "kind", name); // opening the page tunes the radio
  if (DIGI[name] === "wspr" && wspr.mode !== name) command({ dev: "wspr", cmd: "set", value: { mode: name }, log: logNow().id });
  if (tab !== DIGI[name]) open(DIGI[name]);
}
/** The tab itself opens the mode of a spot that has just been taken, otherwise what this user had there last. */
const lastDigi = () => { if (spotDigi && Math.abs(rig.freq - spotAt) < 20) return spotDigi; const name = store.get("digi"); return DIGI[name] ? name : DIGI[ft.mode] ? ft.mode : "FT8"; };
function digiPick() {
  if (!inDigi()) return null;
  const pick = h("select.i.digimode", { "aria-label": "Mode", onchange: () => { pick.blur(); openDigi(pick.value); } }, Object.keys(DIGI).flatMap((name, i, all) => [i && (DIGI[name] !== DIGI[all[i - 1]] || name === "JT9") ? h("hr") : null, h("option", { value: name }, digiTitle(name))]));
  live.push(() => { pick.disabled = !!(rig.ptt || tx.on); if (document.activeElement !== pick) pick.value = digiName(); });
  return pick;
}
const tabButtons = () => tabs().filter(([id]) => id !== "settings").flatMap(([id, name]) => [id === "cluster" && !me.desk && h("i.navline", { "aria-hidden": "true" }), h("button", { type: "button", "aria-pressed": id === "webcam" ? String(!!cams) : null, "aria-current": tab === id || id === "digi" && inDigi() ? "page" : null, onclick: () => { if (id === "webcam") camWindow(true); else if (id !== "digi") open(id); else if (inDigi()) draw(); else openDigi(lastDigi()); },
  title: WINDOWS.includes(id) ? t("tabWin") : null, oncontextmenu: WINDOWS.includes(id) ? (e) => { e.preventDefault(); popOut(id); } : () => {} }, name)].filter(Boolean));

/** How much of the top row may leave the screen: nothing, or on a small one all but the tabs. */
const topRow = new ResizeObserver(([{ target }]) => {
  // With enough room all is in one row. Otherwise radio, user and logout stay above the tabs. The width does not depend on how it is laid out just now.
  const wide = (box, gap) => [...box.children].reduce((sum, e) => sum + (e.offsetWidth ? e.offsetWidth + gap : 0), 0), style = getComputedStyle(target);
  target.classList.toggle("one", 83 + wide(target.querySelector("nav"), 4) + 14 + wide(target.querySelector(".status"), 12) + 44 + 3 * 14 <= target.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight));
  const nav = target.querySelector("nav"), small = getComputedStyle(nav).flexWrap === "nowrap", all = target.offsetHeight, stays = small ? nav.offsetHeight + 8 : all;
  document.documentElement.style.setProperty("--keep", stays - all + "px");
  const test = app.querySelector("div.testing"); // stays below it
  document.documentElement.style.setProperty("--bar", stays + "px");
  document.documentElement.style.setProperty("--head", stays + (test ? test.offsetHeight + 4 : 0) + "px");
});

function draw() {
  if (only) { tab = only; document.title = `${tabs().find(([id]) => id === only)[1]} - EasyRIG`; }
  tellPage();
  live = [];
  document.documentElement.lang = lang === "zh" ? "zh-Hans" : lang; // decides which form of a character is drawn
  receiver.canvas = null;
  newSpots = bookNews = ftNew = sstvRows = rttyText = pskText = pskNews = js8News = receiver.tap = null;
  if (tab !== "freedv") receiver.want("");
  setTimeout(() => receiver.watch(!me.desk && !!(receiver.tap || receiver.canvas || document.querySelector(".filterset")) && !!me.login));
  if (mic.wanted && (!talks() || tab !== talkedOn || !store.get("latch"))) mic.press(false);
  talkedOn = tab; // the PTT is only on that page, nobody would see it elsewhere
  const watched = spectrum.wanted;
  spectrum.wanted = false;
  setTimeout(() => { if (watched && !spectrum.wanted) spectrum.close(); });
  if (!me.login) { eq.load(null); receiver.on && receiver.stop(); app.replaceChildren(...gate()); return; }
  if (tab === "guide") eq.close(); else eq.load(me.user);
  loadFilters();
  loadDrafts();
  if (tab !== "guide" && !me.guide && !only) greet(); // after the assistant
  if (navigator.userActivation?.hasBeenActive) listen();
  if (only) tab = only;
  else if (me.guide && tab !== "guide") { tab = "guide"; guide = { step: 0 }; }
  camWindow();
  if (tab === "webcam" && !webcam.cams.length && !only) tab = "station"; // unplugged
  if (me.desk && !DESK.includes(tab) && tab !== "guide") tab = "log";
  const pages = { station: stationPage, cw: morsePage, digital: digitalPage, js8: js8Tab, wspr: wsprTab, psk: pskTab, rtty: rttyTab, sstv: sstvTab, freedv: voicePage, cluster: clusterPage, log: logPage, awards: awardsTab, webcam: () => [h("main", null, rigPanel(), webcamPage({ h, t }, webcam.cams)), side()], weather: weatherPage, xota: xotaPage, winlink: mailPage, settings: settingsPage, about: aboutPage, guide: assistant };
  const status = h("span");
  live.push(() => {
    const busy = rig.power?.busy;
    status.textContent = `${rig.name || "Transceiver"} ${t(busy ? (busy === "on" ? "pwRising" : "pwFalling") : ["off", "wake"].includes(rig.error) ? "st_off" : "st_" + (rig.status || "connecting"))}`;
    status.title = rig.status === "offline" && rig.error && !busy ? t("r_" + rig.error) : "";
  });
  // Only for radios that EasyRIG can switch on again.
  const main = h("input", { type: "checkbox", onchange: () => { const on = main.checked; main.checked = !on; if (on) command({ cmd: "power", value: true }); else offWindow(); } }), mains = h("label.row.mains", null, main);
  live.push(() => {
    mains.hidden = !rig.power;
    main.checked = rig.status === "online" || rig.power?.busy === "on";
    main.disabled = !!rig.power?.busy || rig.status === "connecting";
    mains.title = t(rig.status === "online" ? "pwOff" : "pwOn");
    main.setAttribute("aria-label", mains.title);
  });
  const picker = languagePicker();
  // Club station: everybody sees who else is at the station, and a user the rest of his time.
  const time = h("span.time", { role: "timer" });
  live.push(() => {
    const mine = !me.admin && turn?.user === me.user, seconds = secondsLeft(), left = me.desk ? null : seconds, rest = left === null ? "" : `${t("left")} ${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, "0")}`;
    const others = [...(me.admin ? [] : turn?.admins || []), ...(turn?.user && !mine ? [turn.sign || turn.user] : [])], who = others.length ? `${t("atSt")} ${others.join(", ")}` : "";
    time.textContent = (mine ? [rest, who] : [who, rest]).filter(Boolean).join(mine ? "  ·  " : ", ");
    time.hidden = !me.club || !time.textContent;
    time.classList.toggle("soon", left !== null && left < 300);
  });
  const small = (name, onclick, ...paths) => h("button.b.theme", { type: "button", title: name, "aria-label": name, onclick }, g("svg", { viewBox: "0 0 24 24", width: 20, height: 20, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, ...paths.map((d) => g("path", { d }))));
  const out = [small(t("logout"), logout, "M10 4H5v16h5", "M9.500 12H20.500", "M16 7.500l4.500 4.500L16 16.500")];
  if (me.leave) { out.push(small(t("sysOff"), () => leaveWindow(true), "M12 3v9", "M7 6.300a8 8 0 1 0 10 0")); out[1].classList.add("off"); } // only an administrator, and only where it is possible
  const lost = h("div.banner", { role: "alert" }, t("lost"));
  live.push(() => { lost.hidden = connected; });
  const gear = small(t("settings"), () => open("settings"), "M12 8.800a3.200 3.200 0 1 0 0 6.400a3.200 3.200 0 1 0 0-6.400z",
    "M10.400 2.800h3.200l.5 2.600 1.700.7 2.200-1.500 2.300 2.300-1.500 2.200.7 1.700 2.600.5v3.200l-2.600.5-.7 1.700 1.500 2.200-2.300 2.300-2.200-1.500-1.700.7-.5 2.600h-3.200l-.5-2.600-1.700-.7L6 21.200l-2.300-2.300 1.500-2.200-.7-1.700-2.600-.5v-3.200l2.600-.5.7-1.700L3.700 6.900 6 4.600l2.200 1.500 1.700-.7z");
  gear.classList.add("gear");
  if (tab === "settings") gear.setAttribute("aria-current", "page");
  const top = only ? h("header", null, h("div.brand", null, "Easy", h("span", null, "RIG")), h("nav", null, h("strong.alone", null, tabs().find(([id]) => id === only)[1])),
    h("div.status", null, me.sim && h("span.tag", null, t("sim")), status, themeButton()))
    : h("header", null, h("div.brand", null, "Easy", h("span", null, "RIG")),
      h("nav", { hidden: tab === "guide" }, tabButtons()),
      h("div.status", null, me.sim && h("span.tag", null, t("sim")), !me.desk && mains, !me.desk && status, h("span.who", { title: `${t("inAs")} ${called(me, me.user)}` }, h("span", null, `${t("inAs")} `), h("strong", null, called(me, me.user))), time, !me.desk && soundButton(), themeButton(), picker, out),
      tab !== "guide" && tabs().some(([id]) => id === "settings") && gear);
  app.replaceChildren(top, lost, ...(testing ? [testBanner()] : []),
    h("div.page", null, ...pages[tab]().filter((part) => !only || part.tagName !== "ASIDE")), ...(tx.enabled && tab !== "guide" ? [transmitPanel()] : []));
  if (!app.querySelector(".send")) document.documentElement.style.setProperty("--send", "0px");
  topRow.disconnect();
  topRow.observe(top);
  const now = top.querySelector("nav [aria-current]"), row = now?.parentNode;
  if (now) row.scrollLeft = now.offsetLeft - row.offsetLeft - (row.clientWidth - now.offsetWidth) / 2;
  update();
}

// -- space weather ----------------------------------------------------------

const WX_WORDS = ["quiet", "unsettled", "active"];
function weatherPage() {
  // The sun stays where it is while the values are renewed, or its film would stop.
  const values = h("div.asis", null, h("section.panel.wxbands", null, h("h1", null, t("wx")), h("p", null, t("wxLoad")))), below = h("div.asis"), sun = sunPanel();
  const box = h("div.stack.weather", null, h("div.wxtop", null, h("div.cols", null, values, sun)), below);
  const load = async () => {
    try {
      const w = await api("GET", "weather");
      if (!box.isConnected) return;
      const [first, rest] = weatherPanels(w);
      values.replaceChildren(...first);
      below.replaceChildren(...rest.filter(Boolean));
    } catch (err) {
      if (box.isConnected && !box.querySelector(".rates")) values.replaceChildren(h("section.panel", null, h("h1", null, t("wx")), h("p.error", null, fail(err.message)), h("div", null, h("button.b", { type: "button", onclick: load }, t("wxAgain")))));
    }
  };
  setTimeout(load);
  const timer = setInterval(() => { if (box.isConnected) load(); else clearInterval(timer); }, 600000);
  return [h("main", null, rigPanel(), box), side()];
}

function weatherPanels(w) {
  const n = (v, unit = "") => (v === null || v === undefined ? "\u2013" : v.toLocaleString(lang) + (unit && " " + unit));
  const item = (name, value, note, look) => h("div.wx", null, h("dt", null, name), h("dd.value" + (look ? "." + look : ""), null, value), note && h("dd.quiet", null, note));
  const mark = (word) => (word ? h("span.rate." + word, null, t("wx_" + word)) : "\u2013");
  const bands = h("section.panel.wxbands", null, h("div.row.apart", null, h("h1", null, t("wxBands")), h("span.quiet", null, `${t("wxAt")} ${new Date(w.at * 1000).toISOString().slice(11, 16)} UTC`)),
    h("table.short.rates", null, h("thead", null, h("tr", null, h("th", { scope: "col" }, t("band")), h("th", { scope: "col" }, "☀ " + t("wxDay")), h("th", { scope: "col" }, "☾ " + t("wxNight")))),
      h("tbody", null, w.bands.map(([name, day, night]) => h("tr", null, h("th", { scope: "row" }, name.replaceAll("m", " m").replace("-", " \u2013 ")), h("td", null, mark(day)), h("td", null, mark(night)))))),
    !w.place && h("p.error", null, t("wxNoLoc")), h("p", null, t("wxHow")));
  const wild = w.storm?.startsWith("G"), radio = /^[MX]/.test(w.xray || "");
  const sun = h("section.panel", null, h("h2", null, t("wxSun")), h("dl.wxs", null,
    item(t("wxSsn"), n(w.ssn), t("wxUp")), item(t("wxFlux"), n(w.flux), "10,7 cm. ".replace(",", (1.1).toLocaleString(lang)[1]) + t("wxUp")),
    item(t("wxStorm"), !w.storm ? "\u2013" : WX_WORDS.includes(w.storm) ? t("wx_" + w.storm) : w.storm, "NOAA G1 \u2013 G5", wild && "alert"),
    item(t("wxWind"), n(w.wind, "km/s"), t("wxDown")), item(t("wxNoise"), w.noise || "\u2013", t("wxNoiseN"))));
  const more = h("section.panel", null, h("h2", null, t("wxMore")), h("dl.wxs", null,
    item("A-Index", n(w.a), t("wxDown")), item("Kp-Index", n(w.kp), "0 \u2013 9. " + t("wxDown"), w.kp >= 4.67 && "alert"), item(t("wxXray"), w.xray || "\u2013", t("wxXrayN"), radio && "alert"),
    item("foF2", n(w.fof2, "MHz"), t("wxFoN")), item("MUF 3000 km", n(w.muf, "MHz"), t("wxMufN")), item(t("wxBz"), n(w.bz, "nT"), t("wxBzN")),
    item(t("wxProt"), n(w.protons, "pfu"), t("wxProtN"), w.protons >= 10 && "alert"), item(t("wxElec"), n(w.electrons), "\u2265 2 MeV"), item("304 Å", n(w.euv, "µW/m²"), t("wxEuvN")),
    item(t("wxAur"), n(w.power, "GW"), t("wxDown")), item(t("wxLat"), n(w.oval, "°").replace(" °", "°"), t("wxLatN"))));
  return [[bands, sun], [trendPanel(w), more, h("p.quiet", null, t("wxSrc"), " ", h("a", { href: "https://www.swpc.noaa.gov/", target: "_blank", rel: "noreferrer" }, "NOAA Space Weather Prediction Center"), ", ", h("a", { href: "https://sdo.gsfc.nasa.gov/", target: "_blank", rel: "noreferrer" }, "NASA/SDO, AIA, EVE, HMI"))]];
}

const WAVES = { 193: "SDO/AIA 193 Å", 304: "SDO/AIA 304 Å", 171: "SDO/AIA 171 Å", "094": "SDO/AIA 94 Å", hmi: "SDO/HMI" };
/** The sun as NASA sees it: choose the light, look at two at once, or play the film of the last two days. */
function sunPanel() {
  const discs = h("div.discs"), second = h("button.icon", { type: "button", title: t("sunTwo"), "aria-label": t("sunTwo") }, "◫");
  const views = [disc("sun", "193"), disc("sun2", "hmi")];
  const show = () => {
    const two = store.get("suns") === "2";
    press(second, two);
    discs.classList.toggle("both", two);
    discs.replaceChildren(...views.slice(0, two ? 2 : 1));
    for (const v of discs.children) v.load();
  };
  second.onclick = () => { store.set("suns", store.get("suns") === "2" ? "1" : "2"); show(); };
  const panel = h("section.panel.sun", null, h("div.row.apart", null, h("h2", null, t("sunT")), second), discs);
  setTimeout(show);
  const timer = setInterval(() => { if (!panel.isConnected) clearInterval(timer); else for (const v of discs.children) v.load(); }, 600000);
  return panel;
}

function disc(name, first) {
  let wave = store.get(name, first), film = null, asked = 0;
  if (!WAVES[wave]) wave = first;
  const picture = h("img", { alt: "", hidden: true }), round = h("div.disc", null, picture), note = h("p.quiet", { role: "status" });
  const choose = h("select.i", { "aria-label": t("sunT") }, Object.keys(WAVES).sort((a, b) => (b === "193") - (a === "193")).map((w) => h("option", { value: w, selected: w === wave }, t("sun_" + w))));
  const play = h("button.icon", { type: "button" });
  const label = () => {
    play.textContent = film ? "■" : "▶";
    play.title = t(film ? "sunStop" : "sunFilm");
    play.setAttribute("aria-label", play.title);
    play.disabled = wave === "hmi"; // NASA makes no film of it
  };
  const stop = () => { film?.pause(); film?.remove(); film = null; label(); };
  const at = () => WAVES[wave] + " · NASA";
  const view = h("div.sunview", null, h("div.row", null, choose, play), round, note);
  view.load = async () => {
    if (film) return;
    const turn = ++asked, mine = wave;
    try {
      const answer = await fetch("/api/sun/" + mine);
      if (!answer.ok) throw new Error("sun");
      const blob = await answer.blob(), changed = new Date(answer.headers.get("Last-Modified") || NaN);
      const data = await new Promise((done, bad) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = bad; r.readAsDataURL(blob); });
      if (turn !== asked) return;
      picture.src = data;
      picture.alt = t("sun_" + mine);
      picture.hidden = false;
      if (!film) note.textContent = at() + (isNaN(changed) ? "" : " · " + changed.toISOString().slice(11, 16) + " UTC");
    } catch {
      if (turn === asked && !film) { picture.hidden = true; note.textContent = t("e_sun"); }
    }
  };
  choose.onchange = () => { wave = choose.value; store.set(name, wave); stop(); note.textContent = ""; view.load(); };
  play.onclick = () => {
    if (film) { stop(); return view.load(); }
    const mine = film = h("video", { src: `/api/sun/${wave}/film`, loop: true, playsInline: true, hidden: true });
    mine.muted = true;
    note.textContent = t("sunLoad");
    mine.onplaying = () => { mine.hidden = false; note.textContent = at() + " · " + t("sunHours"); };
    mine.onerror = () => { if (film === mine) { stop(); note.textContent = t("e_sun"); } };
    round.append(mine);
    label();
    mine.play().catch(() => {});
  };
  label();
  return view;
}

/** Two charts on one time axis: solar flux as a line, the daily peak of Kp as bars. Hollow is the forecast. */
function trendPanel(w) {
  const days = w.trend, W = 1000, left = 44, right = 8, step = (W - left - right) / days.length, x = (i) => left + step * (i + 0.5);
  if (!days.length) return false;
  const flux = days.flatMap((d) => [d.flux, d.flux_f]).filter((v) => v !== null), low = Math.floor(Math.min(...flux, 100) / 20) * 20, high = Math.ceil(Math.max(...flux, 101) / 20) * 20;
  const yf = (v) => 170 - (v - low) / (high - low) * 150, yk = (v) => 330 - v / 9 * 110;
  const label = (text, at, y, anchor) => g("text", { x: at, y, "text-anchor": anchor, class: "axis" }, text), date = (d) => new Date(d + "T00:00Z").toLocaleDateString(lang, { day: "numeric", month: "numeric", timeZone: "UTC" });
  const grid = (y, text) => [g("line", { x1: left, x2: W - right, y1: y, y2: y, class: "gridline" }), label(text, left - 6, y + 4, "end")];
  const every = Math.max(20, Math.ceil((high - low) / 100) * 20), marks = [];
  for (let v = low; v <= high; v += every) marks.push(...grid(yf(v), v));
  for (const v of [0, 5, 9]) marks.push(...grid(yk(v), v));
  const line = (key, look) => g("polyline", { class: look, points: days.map((d, i) => (d[key] === null ? "" : `${x(i)},${yf(d[key]).toFixed(1)}`)).filter(Boolean).join(" ") });
  const dots = days.flatMap((d, i) => [d.flux !== null && g("circle", { cx: x(i), cy: yf(d.flux), r: 4, class: "fluxdot" }), d.flux_f !== null && g("circle", { cx: x(i), cy: yf(d.flux_f), r: 4, class: "fluxdot fore" })]).filter(Boolean);
  const bars = days.map((d, i) => { const v = d.kp ?? d.kp_f; return v === null ? null : g("rect", { x: x(i) - step / 2 + 2, width: step - 4, y: yk(v), height: Math.max(1, 330 - yk(v)), rx: 2, class: "kpbar" + (v >= 4.67 ? " wild" : "") + (d.kp === null ? " fore" : "") }); }).filter(Boolean);
  const now = days.findIndex((d) => d.day === w.today), names = days.map((d, i) => (i % 5 === now % 5 ? label(i === now ? t("wxToday") : date(d.day), x(i), 350, "middle") : null)).filter(Boolean);
  const info = h("p.quiet", { role: "status" }), pointer = g("line", { y1: 20, y2: 330, class: "pointer" });
  const show = (i) => {
    const d = days[i], f = d.flux ?? d.flux_f, k = d.kp ?? d.kp_f, say = (v, old) => (v === null ? "\u2013" : `${v.toLocaleString(lang)}${old === null ? ` (${t("wxFore")})` : ""}`);
    pointer.setAttribute("x1", x(i));
    pointer.setAttribute("x2", x(i));
    info.textContent = `${new Date(d.day + "T00:00Z").toLocaleDateString(lang, { timeZone: "UTC" })}: ${t("wxFlux")} ${say(f, d.flux)}, Kp ${say(k, d.kp)}`;
  };
  const chart = g("svg", { viewBox: `0 0 ${W} 358`, class: "trend", role: "img", tabindex: 0, "aria-label": t("wxTrend") }, ...marks, pointer, ...bars, line("flux_f", "fluxline fore"), line("flux", "fluxline"), ...dots, ...names);
  let at = Math.max(0, now);
  chart.addEventListener("pointermove", (e) => { const r = chart.getBoundingClientRect(); at = Math.max(0, Math.min(days.length - 1, Math.floor(((e.clientX - r.left) / r.width * W - left) / step))); show(at); });
  chart.addEventListener("keydown", (e) => { const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (by) { e.preventDefault(); at = Math.max(0, Math.min(days.length - 1, at + by)); show(at); } });
  show(at);
  return h("section.panel", null, h("div.row.apart", null, h("h2", null, t("wxTrend")), h("div.legend", null, h("span", null, h("i.lf"), t("wxFlux")), h("span", null, h("i.lk"), t("wxKpDay")), h("span", null, h("i.lh"), t("wxFore")))), h("div.trendbox", null, chart), info);
}

function mailPage() {
  return winlinkPage({ pageId, unfinished: () => { const found = mailDraft; mailDraft = null; return found; }, rig, rotor, tx, command, km: (n) => `${Math.round(me.station.units === "mi" ? n / 1.609344 : n).toLocaleString(lang)} ${me.station.units === "mi" ? "mi" : "km"}`, h, g, t, api, fail, field, options, press, store, winlink, coordinates, admin: me.admin, update, side, rearKnob, lang: () => lang, live: (f) => live.push(f), slim: rigPanel(null, "wlfold"),
    openSettings: () => { tab = "settings"; setting = ["wl_loc"].includes(winlink.error) && me.admin ? "stn" : ["wl_loc"].includes(winlink.error) ? "me" : "wl"; draw(); } });
}

/** The forms before the login: Enter sends them wherever the cursor is, and the cursor stands where something is still missing. */
function gateKeys(form) {
  const enter = (e) => {
    if (!form.isConnected) { document.removeEventListener("keydown", enter, true); return; }
    if (e.key !== "Enter" || e.repeat || e.isComposing || e.ctrlKey || e.altKey || e.metaKey || e.target.closest?.("button, a, select, .langs")) return;
    e.preventDefault();
    const send = form.querySelector("button[type=submit]");
    if (!send.disabled) send.click();
  };
  setTimeout(() => {
    if (!form.isConnected) return;
    document.addEventListener("keydown", enter, true);
    const fields = [...form.querySelectorAll("input.i")], at = document.activeElement;
    if (!at || at === document.body) (fields.find((f) => !f.value) || fields.at(-1))?.focus();
  }, 200); // the browser fills in what it knows a moment later
  return form;
}

/** Two steps for a forgotten password: ask for a code by mail, then enter it with the new password. */
let forgotten = "";
function forgotPage() {
  const note = h("p.error.note", { role: "alert" }), input = (attrs) => h("input.i", { required: true, ...attrs });
  const who = input({ type: "text", autocomplete: "username", autocapitalize: "none", spellcheck: "false", value: forgotten === "ask" ? "" : forgotten });
  const code = input({ inputmode: "numeric", autocomplete: "one-time-code", maxlength: 12 }), one = input({ type: "password", autocomplete: "new-password" });
  const asking = forgotten === "ask", button = h("button.b.main", { type: "submit" }, t(asking ? "sendCode" : "pwChange"));
  const leave = (why) => { forgotten = ""; me.why = why; draw(); };
  const picker = languagePicker();
  return [h("div.gate", null, gateKeys(h("form.panel", { onsubmit: async (e) => {
    e.preventDefault();
    button.disabled = true;
    try {
      if (asking) {
        await api("POST", "forgot", { user: who.value, lang });
        forgotten = who.value.trim();
        draw();
      } else {
        await api("POST", "reset", { user: forgotten, code: code.value, password: one.value });
        leave({ done: true });
      }
    } catch (err) { note.textContent = refusal(err); button.disabled = false; }
  } }, h("div.row.apart", null, h("div.brand", null, "Easy", h("span", null, "RIG")), picker), h("h1", null, t("forgot")), h("p", null, t(asking ? "forgotN" : "codeSent")),
  asking ? field(t("nameOrMail"), who) : [field(t("code"), code), field(t("pwNew"), visible(one))], note, button,
  h("button.b", { type: "button", onclick: () => leave() }, t("back")))))];
}

function gate() {
  if (forgotten && me.reset && !me.setup) return forgotPage();
  const note = h("p.error.note", { role: "alert" }), first = me.setup;
  const input = (attrs) => h("input.i", { required: true, ...attrs });
  const code = input({ inputmode: "numeric", autocomplete: "one-time-code", maxlength: 6 });
  const one = input({ type: "password", autocomplete: first ? "new-password" : "current-password" });
  const two = input({ type: "password", autocomplete: "new-password" });
  const call = me.ask && input({ type: "text", name: "username", autocomplete: "username", autocapitalize: "characters", spellcheck: "false", minlength: 3, maxlength: 20 });
  const button = h("button.b.main", { type: "submit" }, t(first ? "start" : "login"));
  // The second step: the field only appears when the password was right and a code is needed.
  const second = h("input.i", { type: "text", autocomplete: "one-time-code", autocapitalize: "none", spellcheck: "false", maxlength: 14 }), secondBox = field(t("mfaAsk"), second);
  secondBox.hidden = true;
  let over = false; // never two administrators: the other one is logged out, but only after this was asked
  const take = h("button.b", { type: "button", hidden: true, onclick: () => { over = true; form.requestSubmit(); } }, t("admTake"));
  const user = input({ type: "text", name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false" }), stay = h("input", { type: "checkbox" });
  if (me.why?.error && me.why.error !== "login") note.textContent = refusal(me.why);
  // The station is in use: say so before anybody types a password. The server only tells who it is in its own network and over a VPN.
  const busy = h("p.busy", { role: "status", hidden: true });
  let taken = null, since = 0;
  const ask = async () => { try { taken = (await api("GET", "busy")).busy; since = performance.now(); } catch { taken = null; } };
  const count = () => {
    busy.hidden = !taken;
    form.classList.toggle("shut", !!taken?.one); // only one at a time: nothing to fill in as long as somebody is there
    if (taken?.one) one.value = "";
    if (!taken) return;
    const left = taken.seconds === null || taken.seconds === undefined ? null : Math.max(0, taken.seconds - (performance.now() - since) / 1000);
    busy.textContent = [taken.users?.length ? `${t("e_occupied")} ${taken.users.join(", ")}.` : t(taken.admin ? "busyAdm" : "busyN"), left !== null && `${t("busyLeft")} ${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, "0")} min.`].filter(Boolean).join(" ");
  };
  const watch = () => {
    form.classList.add("shut"); // until the answer is here, so that the fields do not flash up
    ask().then(count);
    let n = 0;
    const timer = setInterval(async () => { if (!busy.isConnected) { clearInterval(timer); return; } if (++n % 10 === 0) await ask(); count(); }, 1000);
  };
  if (me.why?.done) { note.textContent = t("pwDone"); note.className = "note good"; }
  const form = h("form.panel", {
    onsubmit: async (e) => {
      e.preventDefault();
      if (first && one.value !== two.value) { note.textContent = t("e_same"); return; }
      button.disabled = true;
      try {
        await api("POST", first ? "setup" : "login", { password: one.value, remember: stay.checked, ...(first ? { code: code.value, call: call?.value } : me.club ? { user: user.value } : {}), ...(over ? { take: true } : {}), ...(second.value ? { second: second.value } : {}) });
        await whoAmI();
        typed = one.value; // for the window of the second step, so that nobody has to type it twice
        draw();
        connect();
      } catch (err) {
        note.textContent = refusal(err);
        note.className = "error note";
        button.disabled = over = false;
        if (["mfa", "mfa_setup", "mfa_code"].includes(err.message)) {
          secondBox.hidden = false;
          second.value = "";
          second.focus();
          if (err.message === "mfa") note.className = "note";
        }
        take.hidden = !["admin_here", "user_here"].includes(err.message);
      }
    },
  },
    h("div.row.apart", null, h("div.brand", null, "Easy", h("span", null, "RIG")), h("div.row", null, themeButton(), languagePicker())),
    busy, first && h("h1", null, t("firstT")), first && h("p", null, t("firstN")),
    me.ask ? [field(t("firstCall"), call), h("p.quiet", null, t("firstCallN"))] : me.club ? field(t("tpUser"), user) : h("input", { type: "text", name: "username", value: "easyrig", autocomplete: "username", hidden: true }),
    first && field(t("code"), code), field(t(first ? "pwNew" : "pw"), visible(one)), first && field(t("pwAgain"), visible(two)), secondBox, h("label.row", null, stay, t("stay")), note, take, button,
    !first && me.reset && h("button.link", { type: "button", onclick: () => { forgotten = "ask"; draw(); } }, t("forgot")));
  if (me.club && !first) watch();
  return [h("div.gate", null, gateKeys(form))];
}

// -- transceiver -----------------------------------------------------------

/** onBand: what a band button does instead of the usual. */
/** Close to the limit of the band, or beyond it. While transmitting it is a big one. */
function edgeNote() {
  const note = h("p.edge", { role: "alert" });
  live.push(() => {
    note.hidden = !tx.edge;
    if (!tx.edge) return;
    note.textContent = t("edge_" + tx.edge);
    note.className = "edge" + (tx.edge === "near" ? "" : " over") + (rig.ptt ? " keyed" : "");
  });
  return note;
}

/** It folds to one line; in FT8 the page then uses the height of the window. Every part keeps its width, so nothing moves when transmitting begins. */
function slimRig(onBand, open) {
  const at = h("strong.slimf"), what = h("span.quiet"), level = h("strong.slimlevel"), note = h("p.error.note", { role: "status" }), powers = ["RFPOWER_METER_WATTS", "RFPOWER_METER"].some((m) => rig.caps.meters?.includes(m)), meter = (rig.caps.smeter || powers) && slimMeter(powers);
  const pick = h("select.i.slim", { "aria-label": t("band"), onchange: () => (onBand || ((value) => command({ cmd: "band", value })))(pick.value) }, options(rig.caps.bands.map((b) => [b, b]), rig.band));
  live.push(() => {
    const m = rig.meters || {};
    at.textContent = showFreq(sending().freq || rig.freq);
    what.textContent = [rig.caps.vfos && vfoName(rig.split ? rig.tx : rig.vfo), modeName(rig.mode), rig.split && "SPLIT"].filter(Boolean).join(", ");
    if (document.activeElement !== pick) pick.value = rig.band;
    if (tx.lent) calmMeters();
    level.textContent = tx.lent ? (calm.s === null ? "" : smeterText(Math.round(calm.s))) : !rig.ptt ? (rig.caps.smeter && rig.s !== null && rig.s !== undefined ? smeterText(rig.s) : "")
      : m.SWR !== undefined ? "SWR " + m.SWR.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : "TX";
    level.classList.toggle("error", keyed());
    note.textContent = messageOf === "rig" ? message : "";
    note.hidden = !note.textContent;
  });
  const voice = talks() && tx.enabled && h("div.row.slimmic", null, micSwitch(), vuMeter(true));
  return h("section.panel.tight", { "aria-label": "Transceiver" }, h("div.row.apart.slimline", null, h("div.row.slimrow", null, at, what, pick), meter, h("div.row.slimrow", null, level, volumeKnob("mini"), powerKnob("mini"), voice, open)), edgeNote(), note);
}

function rigPanel(onBand, fold, own) {
  if (me.desk) return h("span", { hidden: true }); // the station is not his business
  if (only) { // the radio is in the main window, here only what went wrong
    const word = h("p.error.note", { role: "status" });
    live.push(() => { word.textContent = message; word.hidden = !message; });
    return word;
  }
  if (rig.status !== "online") {
    const reason = h("p");
    live.push(() => { reason.textContent = rig.status === "unset" ? t("noRigN") : t(rig.error ? "r_" + rig.error : "st_" + (rig.status || "connecting")); });
    return h("section.panel", null, h("h1", null, t("noRig")), reason,
      me.admin && h("div", null, h("button.b.main", { type: "button", onclick: () => { tab = "settings"; setting = "rig"; draw(); } }, t("goSet"))));
  }
  fold ||= inDigi() ? "ftfold" : "fold." + tab; // each page remembers it for itself
  const folded = store.get(fold, ["wlfold", "fold.webcam", "fold.awards"].includes(fold) ? "1" : "") === "1"; // these pages need the height
  const flip = h("button.b.small.flip", { type: "button", "aria-expanded": String(!folded), onclick: () => { store.set(fold, folded ? "" : "1"); draw(); app.querySelector(".flip")?.focus(); } }, `${t(folded ? "unfold" : "fold")} ${folded ? "▾" : "▴"}`);
  if (folded) return slimRig(onBand, flip);
  const caps = rig.caps, note = h("p.error.note", { role: "status" });
  live.push(() => { note.textContent = messageOf === "rig" ? message : ""; note.hidden = !note.textContent; });
  return h("section.panel.tight", { "aria-label": "Transceiver" },
    h("div.head", null, h("div.headin", null, h("div.top", null, frequency("A"), caps.vfos && frequency("B"), meters()), h("div.edgeline", null, edgeNote()),
    h("div.row.bandrow", null, h("div.row", { role: "group", "aria-label": t("band") }, caps.bands.map((name) => {
      const b = h("button.b", { type: "button", onclick: () => (onBand ? onBand(name) : command({ cmd: "band", value: name })) }, name);
      live.push(() => press(b, rig.band === name));
      return b;
    })), modes(), antennas(), vfos(), flip))),
    controls(own), note);
}

/** One VFO. Both have their fixed place; the one in use is highlighted and can be tuned, a click on the other switches to it, the mouse wheel tunes both. */
function frequency(letter) {
  const used = () => !rig.caps.vfos || rig.vfo === letter;
  const active = () => used() || rig.split || rig.rx === "AB"; // in split A receives and B transmits, both are tuned directly
  const head = h("div.quiet", { onclick: () => { if (rig.rx === "AB" && !rig.split && !used()) command({ cmd: "vfo", value: letter }); } }), box = h("div.freq", { tabindex: 0, role: "spinbutton", "aria-label": t("enterF"), title: t("tuneH") });
  const edit = h("input.i", { type: "text", inputmode: "decimal", "aria-label": t("enterF"), placeholder: "kHz", hidden: true });
  let shown = 0;
  const paint = () => {
    const text = showFreq(shown).padStart(9, "0");
    let power = 10, lead = true;
    const place = [...text].reverse().map((c) => { if (c === ".") return 0; const p = power; power *= 10; return p; }).reverse();
    box.replaceChildren(...[...text].map((c, i) => {
      if (c !== "0" && c !== ".") lead = false;
      const el = h("span" + (lead ? ".lead" : ""), null, c);
      if (place[i]) el.dataset.step = place[i];
      return el;
    }));
    box.setAttribute("aria-valuenow", shown);
    box.setAttribute("aria-valuetext", (shown / 1000).toFixed(2) + " kHz");
  };
  const wait = hold("freq" + letter);
  const tune = (hz) => {
    if (rig.ptt || hz < 10000) return;
    shown = hz;
    paint();
    wait.send(() => ({ cmd: "freq", value: shown, vfo: letter }));
  };
  const turn = (by, size) => tune(shown + by * size);
  box.addEventListener("wheel", (e) => {
    const size = Number(e.target.dataset?.step);
    if (!size || !e.deltaY) return;
    e.preventDefault();
    turn(upwards(e) ? 1 : -1, size);
  }, { passive: false });
  box.addEventListener("click", (e) => {
    if (!active()) { command({ cmd: "vfo", value: letter }); return; }
    const size = Number(e.target.dataset?.step);
    if (!size) return;
    const r = e.target.getBoundingClientRect();
    turn(e.clientY < r.top + r.height / 2 ? 1 : -1, size);
  });
  const open = (start) => { edit.hidden = false; box.hidden = true; edit.value = start; edit.focus(); };
  const shut = () => { edit.hidden = true; box.hidden = false; };
  box.addEventListener("keydown", (e) => {
    if (!active()) { if (e.key === "Enter") command({ cmd: "vfo", value: letter }); return; }
    // No tuning with the arrows: up is the PTT.
    if (/^[0-9]$/.test(e.key)) { e.preventDefault(); open(e.key); }
    else if (e.key === "Enter") open("");
  });
  edit.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { shut(); box.focus(); }
    if (e.key !== "Enter") return;
    const khz = Number(edit.value.trim().replace(",", "."));
    shut();
    box.focus();
    if (khz > 0) tune(Math.round(khz * 100) * 10);
  });
  edit.addEventListener("blur", shut);
  const typing = h("button.b.small", { type: "button", onclick: () => open("") }, "kHz");
  const el = h("div.vfo", null, h("div.row.apart", null, head, typing), box, edit);
  live.push(() => {
    const on = active(), now = used() ? rig : rig.other;
    el.hidden = !now; // some radios only report the VFO in use
    if (!now) return;
    if (!wait.active() && shown !== now.freq) { shown = now.freq; paint(); }
    el.classList.toggle("idle", !on);
    // With both receivers on, mode, band, filter and S-meter belong to the one in orange. A click on the heading changes that.
    const second = on && !used() && !rig.split;
    el.classList.toggle("second", second);
    head.title = second ? t("rxPick") : "";
    typing.classList.toggle("away", !on);
    box.title = t(on ? "tuneH" : "pickV");
    head.replaceChildren([rig.caps.vfos && vfoName(letter), modeName(now.mode), on && (used() ? rig.band : bandOf(now.freq / 1000))].filter(Boolean).join(", "),
      ...(rig.split ? [" ", h("span.badge" + (rig.tx === letter ? ".sends" : ""), null, rig.tx === letter ? "TX" : "RX")] : []));
  });
  return el;
}

/** One place for two displays: the S-meter with the highest value of the last three seconds, and the power while transmitting. */
function slimMeter(powers) {
  const bar = h("div"), peak = h("div.peak"), said = h("strong.slimtx"), scales = [h("div.sscale", { "aria-hidden": true }), h("div.sscale", { "aria-hidden": true })];
  const mark = (text, left, more, look = "") => { const s = h("span" + look + (more ? ".more" : ""), null, text); s.style.left = left + "%"; return s; };
  scales[0].append(...S_MARKS.flatMap((x, i) => (i % 2 ? [] : [mark(x, (i + 1) / 15.6 * 100, !["S1", "S5", "S9", "+40"].includes(x), x[0] === "+" ? ".over" : "")])));
  const box = h("div.slimmeter", { "aria-hidden": true }, h("div.strack", null, h("div.track", null, bar), peak, said), scales);
  let top = null, since = 0, full = 0;
  live.push(() => {
    const m = rig.meters || {}, watts = m.RFPOWER_METER_WATTS, on = keyed() && powers, power = tx.lent ? calm.s : rig.s, none = !on && (keyed() || power === null || power === undefined); // a modem that sends and listens in turn: only the signal, calmly
    box.classList.toggle("away", none);
    box.classList.toggle("sends", on);
    scales[0].hidden = on;
    scales[1].hidden = !on;
    said.hidden = !on;
    if (none) return;
    if (on) {
      const most = watts === undefined ? 100 : rig.watts_top || 100, part = watts === undefined ? m.RFPOWER_METER || 0 : watts / most;
      if (full !== most) { full = most; scales[1].replaceChildren(...[0, 0.2, 0.4, 0.5, 0.6, 0.8, 1].filter((p) => p !== 0.5 || most % 5 === 0).map((p) => mark(String(Math.round(most * p)), Math.max(2, Math.min(97, p * 100)), ![0, 0.5, 1].includes(p), p === 0.5 ? ".half" : ""))); }
      bar.style.width = Math.max(0, Math.min(100, part * 100)) + "%";
      said.textContent = "TX " + (watts !== undefined ? Math.round(watts) + " W" : powerText(m.RFPOWER_METER || 0));
      peak.hidden = true;
      return;
    }
    const now = performance.now();
    if (top === null || power >= top || now - since > 3000) { top = power; since = now; }
    bar.style.width = smeterWidth(power) + "%";
    if (tx.lent && calm.top !== null) top = calm.top;
    peak.style.left = smeterWidth(top) + "%";
    peak.hidden = smeterWidth(top) <= 0;
  });
  return box;
}

// In dB relative to S9: six per S unit, above that steps of ten. The scale begins at S0, the marks at S1.
const STEPS = [...Array.from({ length: 10 }, (_, i) => (i - 9) * 6), 10, 20, 30, 40, 50, 60], S_MARKS = STEPS.slice(1).map((db) => (db > 0 ? "+" + db : "S" + (9 + db / 6)));
const smeterWidth = (db) => Math.max(0, Math.min(100, (db <= 0 ? 9 + db / 6 : 9 + db / 10) / 15.6 * 100));
const smeterText = (db) => (db > 0 ? "S9+" + db : "S" + Math.max(0, Math.round(9 + db / 6)));

/** For a modem that sends and listens in turn: every meter keeps its place and its last value while the other half is going on. */
const calm = { s: null, top: null, since: 0, seen: 0, at: 0, was: false, tx: {}, now: {} };
function calmMeters() {
  const now = performance.now(), on = !!rig.ptt;
  if (on !== calm.was) { calm.was = on; calm.at = now; if (on) calm.now = {}; }
  if (on) {
    for (const [key, value] of Object.entries(rig.meters || {})) calm.now[key] = Math.max(calm.now[key] ?? -Infinity, value); // the highest of this transmission
    if (now - calm.at > 400) calm.tx = { ...calm.now };
  } else if (typeof rig.s === "number" && now - calm.at > 60) {
    // Up at once, down slowly; right after sending it still reads nothing, so it does not fall then.
    const gone = Math.min(1, (now - calm.seen) / 1000);
    if (calm.s === null || rig.s >= calm.s) calm.s = rig.s;
    else if (now - calm.at > 400) calm.s = Math.max(rig.s, calm.s - 24 * gone);
    if (calm.top === null || calm.s >= calm.top || now - calm.since > 2500) { calm.top = calm.s; calm.since = now; }
  }
  calm.seen = now;
}

function meters() {
  const has = (name) => rig.caps.meters.includes(name);
  const bar = h("div"), value = h("span.big"), title = h("span"), peak = h("div.peak");
  bar.style.background = "var(--good)";
  // Peak hold: the highest value stays for three seconds, latched until the button is released.
  let top = null, since = 0;
  const keep = h("button.b.tiny", { type: "button", title: t("peakN"), onclick: () => { store.set("peak", store.get("peak") === "1" ? "" : "1"); top = null; update(); } }, "PEAK HOLD");
  const scale = h("div.sscale", { "aria-hidden": true }, S_MARKS.map((x, i) => { const s = h("span" + (x[0] === "+" ? ".over" : ""), null, x); s.style.left = (i + 1) / 15.6 * 100 + "%"; return s; }));
  const receive = rig.caps.smeter
    ? h("div", null, h("div.row.apart", null, title, h("div.row", null, keep, value)), h("div.strack", null, h("div.track", null, bar), peak), scale)
    : h("p", null, t("noS"));
  // Only what this radio reports gets a bar.
  const list = [
    has("RFPOWER_METER_WATTS") ? ["RFPOWER_METER_WATTS", t("power"), "--bad", (v) => v, (v) => Math.round(v) + " W"]
      : has("RFPOWER_METER") && ["RFPOWER_METER", t("power"), "--bad", (v) => v * 100, (v) => powerText(v)],
    has("ALC") && ["ALC", "ALC", "--accent", (v) => v * 100, (v) => Math.round(v * 100) + " %"],
    has("COMP_METER") && ["COMP_METER", "PROC", "--blue", (v) => (procOff() ? 0 : v * 5), (v) => (procOff() ? t("ntOff") : Math.round(v) + " dB")],
    has("SWR") && ["SWR", "SWR", "--good", (v) => (v - 1) * 25, (v) => v.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })],
  ].filter(Boolean);
  const send = h("div", null, h("div.error.keyed", null, t("localTx")), list.map(([key, name, color, width, text]) => {
    const b = h("div"), v = h("strong");
    b.style.background = `var(${color})`;
    live.push(() => {
      const x = rig.meters[key];
      b.style.width = x === undefined ? 0 : Math.max(0, Math.min(100, width(x))) + "%";
      v.textContent = x === undefined ? "" : text(x);
      if (key === "SWR") b.style.background = x >= (tx.swr || 3) ? "var(--bad)" : "var(--good)";
    });
    return h("div.tx", null, h("span", null, name), h("div.track", null, b), v);
  }));
  const watts = has("RFPOWER_METER_WATTS") ? "RFPOWER_METER_WATTS" : "RFPOWER_METER", half = h("span.rxtx");
  const line = (name, color, read) => { const b = h("div"), v = h("strong"), mark = h("div.peak", { hidden: true }); b.style.background = `var(${color})`; return { mark, el: h("div.tx", null, h("span", null, name), h("div.held", null, h("div.track", null, b), mark), v), show: () => { const [wide, text] = read(); b.style.width = Math.max(0, Math.min(100, wide)) + "%"; v.textContent = text; return b; } }; };
  const of = (key) => { const found = list.find(([k]) => k === key), x = calm.tx[key]; return x === undefined ? [0, "–"] : [found[3](x), found[4](x)]; };
  const both = [rig.caps.smeter && line("S-Meter", "--good", () => (calm.s === null ? [0, "–"] : [smeterWidth(calm.s), smeterText(Math.round(calm.s))])), has(watts) && line(t("power"), "--bad", () => of(watts)), has("ALC") && line("ALC", "--accent", () => of("ALC")), has("SWR") && line("SWR", "--good", () => of("SWR"))].filter(Boolean);
  const steady = h("div.steady", null, h("div.keyed", null, half), both.map((x) => x.el));
  live.push(() => {
    steady.classList.toggle("away", !tx.lent);
    if (!tx.lent) return;
    receive.classList.add("away");
    send.classList.add("away");
    calmMeters();
    half.textContent = rig.ptt ? "TX" : "RX";
    half.classList.toggle("on", !!rig.ptt);
    for (const x of both) x.show();
    if (rig.caps.smeter) { const m = both[0].mark; m.hidden = calm.top === null || smeterWidth(calm.top) <= 0; m.style.left = smeterWidth(calm.top ?? -60) + "%"; }
  });
  live.push(() => {
    if (tx.lent) return;
    calm.s = calm.top = null;
    calm.tx = {};
    receive.classList.toggle("away", !!rig.ptt);
    send.firstChild.textContent = tx.on ? `${t("txOn")}: ${called(me, tx.user)}` : t("localTx");
    send.classList.toggle("away", !rig.ptt);
    title.textContent = rig.caps.dual ? "S-Meter " + vfoName(rig.vfo) : "S-Meter";
    if (rig.s === null || rig.s === undefined || rig.ptt) return;
    const latched = store.get("peak") === "1", now = performance.now();
    if (top === null || rig.s >= top || (!latched && now - since > 3000)) { top = rig.s; since = now; }
    press(keep, latched);
    bar.style.width = smeterWidth(rig.s) + "%";
    peak.style.left = smeterWidth(top) + "%";
    peak.hidden = smeterWidth(top) <= 0;
    value.textContent = smeterText(rig.s);
    keep.textContent = "PEAK " + (latched ? "HOLD " : "") + smeterText(top);
  });
  return h("div.meter", null, receive, send, steady);
}

/** The small menu of a button: right click, long press or the menu key of the keyboard. label: it belongs to a field with text and opens at the pointer. */
function sideMenu(button, entries, label = "") {
  let box = null, timer = 0, swallow = false;
  const away = (e) => { if (!box?.contains(e.target)) close(); };
  const close = () => { box?.remove(); box = null; removeEventListener("pointerdown", away, true); removeEventListener("scroll", close, true); removeEventListener("resize", close); };
  const open = (spot) => {
    if (box || button.disabled) return;
    box = h("div.sidemenu", { role: "menu", "aria-label": label || button.textContent, onkeydown: (e) => {
      const all = [...box.children], at = all.indexOf(document.activeElement);
      if (e.key === "Escape" || e.key === "Tab") { close(); button.focus(); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") all[(at + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus();
      else return;
      e.preventDefault();
      e.stopPropagation(); // the arrow keys do something else on the page
    } }, entries().map(([name, on, go]) => h("button.b", { type: "button", role: "menuitemradio", "aria-checked": String(on), "aria-pressed": String(on), onclick: () => { close(); button.focus(); go(); } }, name)));
    document.body.append(box);
    const field = button.getBoundingClientRect(), at = label && spot?.clientX ? { left: spot.clientX, top: spot.clientY, bottom: spot.clientY } : label ? { left: field.left + 12, top: field.top, bottom: field.top + 8 } : field;
    box.style.left = Math.max(8, Math.min(at.left, innerWidth - box.offsetWidth - 8)) + "px";
    box.style.top = (at.bottom + 4 + box.offsetHeight > innerHeight ? at.top - 4 - box.offsetHeight : at.bottom + 4) + "px";
    addEventListener("pointerdown", away, true);
    addEventListener("scroll", close, true);
    addEventListener("resize", close);
    box.firstChild.focus({ preventScroll: true });
  };
  button.addEventListener("contextmenu", (e) => {
    if (label && !box && String(getSelection())) return; // somebody wants to copy the text that he has marked
    e.preventDefault();
    open(e);
  });
  // Safari on the iPad has no event of its own for a long press.
  button.addEventListener("pointerdown", (e) => { swallow = false; clearTimeout(timer); if (e.pointerType === "touch") timer = setTimeout(() => { swallow = true; open(e); }, 550); });
  for (const end of ["pointerup", "pointercancel", "pointerleave"]) button.addEventListener(end, () => clearTimeout(timer));
  button.addEventListener("click", (e) => { if (swallow) { swallow = false; e.stopImmediatePropagation(); } }, true);
  live.push(() => { if (box && !button.isConnected) close(); });
}

/** Which button a mode belongs to. */
const kindOf = (m) => MAIN.find((x) => x === m) || (/^CW/.test(m) ? "CW" : /^RTTY/.test(m) ? "RTTY" : /^(AM[NS]|SA[MLH]|DSB)$/.test(m) ? "AM" : /^(FMN|WFM)$/.test(m) ? "FM" : m === "ECSSUSB" ? "USB" : m === "ECSSLSB" ? "LSB" : "PKTUSB");
const ORDER = ["CWR", "CW", "RTTY", "RTTYR", "PKTLSB", "PKTUSB"]; // as at the radio: L before U
function modes() {
  const all = rig.caps.modes.filter((m) => /^[A-Z0-9-]+$/.test(m)), set = (value) => command({ cmd: "mode", value }), rank = (m) => (ORDER.indexOf(m) + 1 || 99);
  const row = MAIN.map((m) => [m, all.filter((x) => kindOf(x) === m).sort((x, y) => rank(x) - rank(y))]).filter(([, kinds]) => kinds.length).map(([m, kinds]) => {
    const usual = kinds.includes(m) ? m : kinds[0], more = ["CW", "RTTY", "PKTUSB"].includes(m) ? kinds : kinds.filter((x) => x !== m);
    const b = h("button.b", { type: "button", onclick: () => set(usual) }, modeName(m, true));
    if (kinds.length > 1) {
      b.title = t("modeMore");
      b.setAttribute("aria-haspopup", "menu");
      sideMenu(b, () => more.map((x) => [modeName(x), rig.mode === x, () => set(x)]));
    }
    live.push(() => press(b, kinds.includes(rig.mode)));
    return b;
  });
  return h("div.row", { role: "group", "aria-label": "Mode" }, row);
}

/** The antenna connectors of the radio, only if it has several and tells which one is in use. */
function antennas() {
  if (!rig.caps.ants?.length) return null;
  const box = h("div.row.ants", { role: "group", "aria-label": t("antenna") });
  let made = "", list = [];
  live.push(() => {
    box.hidden = !rig.ant;
    const now = JSON.stringify([rig.ants, typeof rig.ant_rx === "boolean"]);
    if (now !== made) {
      made = now;
      list = (rig.ants || []).map((a) => [a, h("button.b", { type: "button", title: [a.label, a.bands && !a.bands.length && t("anRx")].filter(Boolean).join(", "), onclick: () => command({ cmd: "ant", value: a.n }) }, a.name || a.label)]);
      if (typeof rig.ant_rx === "boolean") list.push([null, h("button.b", { type: "button", title: t("anRx"), onclick: () => command({ cmd: "antrx", value: !rig.ant_rx }) }, "ANT RX")]);
      box.replaceChildren(...list.map(([, b]) => b));
    }
    list.forEach(([a, b]) => { press(b, a ? rig.ant === a.n : rig.ant_rx); b.disabled = !!rig.ptt || !!tx.lent; });
  });
  return box;
}

/** The VFO that transmits: in split the other one. */
const sending = () => (rig.split && rig.tx !== rig.vfo && rig.other) || rig;

/** With a second receiver the two are called as at the radio. */
const vfoName = (letter) => (rig.caps.dual ? { A: "MAIN", B: "SUB" }[letter] : "VFO " + letter);
const vfoText = (key) => (rig.caps?.dual ? t(key).replaceAll("VFO A", "MAIN").replaceAll("VFO B", "SUB") : t(key));

function vfos() {
  if (!rig.caps.vfos) return null;
  const both = rig.caps.receivers;
  return h("div.equal", { role: "group", "aria-label": "VFO" }, ["A", "B"].map((v) => {
    // Two receivers can be on at the same time, two VFOs of one receiver cannot.
    const other = v === "A" ? "B" : "A", on = () => (both ? (rig.split ? "AB" : rig.rx || rig.vfo).includes(v) : rig.vfo === v);
    const b = h("button.b", { type: "button", title: both ? t("rxBoth") : null, onclick: () => {
      if (!both) command({ cmd: "vfo", value: v });
      else if (!on()) command({ cmd: "rx", value: "AB" });
      else if (rig.rx === "AB") command({ cmd: "rx", value: other });
    } }, vfoName(v));
    live.push(() => { press(b, on()); b.disabled = !!rig.split; });
    return b;
  }), rig.caps.copy && h("button.b", { type: "button", title: t("copyVfo"), onclick: () => command({ cmd: "copy" }) }, rig.caps.dual ? "M=S" : "A=B"), rig.caps.split && (() => {
    const b = h("button.b", { type: "button", title: vfoText("splitN"), onclick: () => command({ cmd: "split", value: !rig.split }) }, "SPLIT");
    live.push(() => press(b, !!rig.split));
    return b;
  })());
}

/** How much room the panel for transmitting takes at the bottom. */
const sendRoom = new ResizeObserver(([{ target }]) => document.documentElement.style.setProperty("--send", target.isConnected && !target.hidden ? target.offsetHeight + 16 + "px" : "0px"));

/** The microphone of this computer. */
function micSwitch() {
  const on = h("input", { type: "checkbox", "aria-label": t("txMicOn"), onchange: () => { if (on.checked) mic.start(); else mic.stop(); } }), name = h("span");
  live.push(() => { on.checked = mic.on; name.textContent = t(mic.on ? "micOn" : "micOff"); });
  return h("label.row.micswitch", { title: t("txMicOn") }, on, name);
}

/** How loud the finished sound is, after gain, compressor and equalizer. Also without transmitting. */
function vuMeter(small) {
  const LOWEST = -42, parts = small ? 9 : 18, cells = Array.from({ length: parts }, (_, i) => h("i" + ((at) => (at > -3 ? ".hot" : at > -10 ? ".warm" : ""))(LOWEST * (1 - (i + 1) / parts))));
  const box = h("div.vu" + (small ? ".small" : ""), { role: "img", "aria-label": t("auLevel"), title: t("auLevel") }, h("div.vubar", null, [...cells].reverse()),
    !small && h("div.vuscale", { "aria-hidden": true }, [0, -6, -12, -24, -36].map((db) => { const s = h("span", null, db ? String(db) : "0 dB"); s.style.top = 4 + db / LOWEST * 96 + "%"; return s; })));
  let top = -1, since = 0;
  const timer = setInterval(() => {
    if (!box.isConnected) { clearInterval(timer); return; }
    const now = performance.now(), lit = mic.on ? Math.round(Math.max(0, Math.min(1, 1 - mic.level / LOWEST)) * parts) : 0;
    if (lit >= top || now - since > 1500) { top = lit; since = now; }
    cells.forEach((c, i) => c.classList.toggle("lit", i < lit || (i === top - 1 && top > 0)));
  }, 60);
  return box;
}

/** These pages have their own buttons for stopping and their own place for the reason of a stop. */
const OWN_STOP = { digital: () => ft.sending || ft.tune, js8: () => js8.sending, wspr: () => wspr.sending, psk: () => psk.sending, rtty: () => rtty.sending, sstv: () => sstv.sending, cw: () => /^CW/.test(rig.mode) };
/** The PTT, only on the page for telephony. Elsewhere, while something transmits: stop and the remaining time; and after a stop the reason, which has to be confirmed. */
function transmitPanel() {
  const phone = talks(), reason = h("p"), alarm = h("div.alarm", { role: "alert" }, reason, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  const key = h("button.ptt", { type: "button", "aria-pressed": "false", title: t("txUp"), "aria-keyshortcuts": "ArrowUp" }), latch = h("input", { type: "checkbox", checked: !!store.get("latch"), onchange: () => { mic.press(false); store.set("latch", latch.checked ? "1" : ""); update(); } });
  const left = h("strong.time"), halt = h("button.b.halt", { type: "button", onclick: () => { mic.press(false); command({ dev: "tx", cmd: "stop" }); } }, t("txHalt")), stops = h("div.row.apart", null, left, halt);
  key.addEventListener("contextmenu", (e) => e.preventDefault());
  key.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    e.preventDefault();
    if (latch.checked) { mic.press(!mic.wanted); return; }
    key.setPointerCapture(e.pointerId);
    mic.press(true);
  });
  const loose = () => { if (!latch.checked) mic.press(false); };
  for (const what of ["pointerup", "pointercancel", "lostpointercapture", "blur"]) key.addEventListener(what, loose);
  key.addEventListener("keydown", (e) => { if (e.key !== "Enter") return; e.preventDefault(); if (!e.repeat) mic.press(latch.checked ? !mic.wanted : true); });
  key.addEventListener("keyup", (e) => { if (e.key === "Enter") { e.preventDefault(); loose(); } });
  // The switch lies in the button but is not a part of it: a click there must not transmit.
  const note = h("p.error", { role: "status" }), hint = h("p.quiet", null, t("pttMic")), both = phone && h("div.pttbar", null, key, h("label.row", null, latch, t("txLatch")));
  const box = h("section.panel.send", { "aria-label": t("txG") }, both, phone && hint, stops, alarm, note);
  sendRoom.disconnect();
  sendRoom.observe(box);
  let other = 0;
  live.push(() => {
    const mine = mic.wanted && tx.on, fits = spoken(sending().mode), own = OWN_STOP[tab];
    // What such a page sends itself it also stops itself. A moment's patience, because both messages do not come at the same time.
    if (!tx.on || own?.()) other = 0; else other ||= Date.now();
    const foreign = tx.on && !mine && !mic.ending() && (!own || (other && Date.now() - other > 1500));
    alarm.hidden = !tx.stop || !!own;
    if (tx.stop) reason.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr.toLocaleString(lang, { maximumFractionDigits: 1 })}` : "");
    stops.hidden = !foreign;
    left.textContent = tx.on ? txLeft() : "";
    left.classList.toggle("soon", tx.on && tx.left !== null && tx.left < 15);
    box.hidden = !phone && !foreign && alarm.hidden;
    if (!phone) return;
    key.disabled = !mic.on || !!tx.stop || (tx.on && !mic.wanted && !mic.ending()) || rig.status !== "online" || !fits;
    both.classList.toggle("off", key.disabled);
    both.classList.toggle("on", mine);
    key.title = t(rig.status === "online" && !fits ? (tab === "freedv" ? "e_fdv_mode" : "e_tx_mode") : "txUp");
    key.textContent = mine && tx.left !== null ? `PTT  ${txLeft()}` : "PTT";
    key.classList.toggle("on", mine);
    press(key, mic.wanted);
    hint.hidden = mic.on;
    note.textContent = messageOf === "mic" ? message : "";
    note.hidden = !note.textContent;
  });
  return box;
}
window.addEventListener("blur", () => { if (!store.get("latch")) mic.press(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") mic.press(false); });

/**
 * Arrow up is the PTT wherever there is a transmit button and the microphone is on, no matter what was clicked last: it
 * types nothing. It has to be held for a moment first, so that touching it does not transmit. Latched, any press ends it.
 */
const HOLD = 200;
let upTimer = 0, upSends = false;
const inEq = () => !!document.activeElement?.matches?.(".eqwin input:not([type=checkbox]), .eqwin select");
// In a text of several lines the arrow moves the cursor, and in the settings and in the mail also in fields and lists.
const inText = () => { const at = document.activeElement; return !!at && (at.matches("textarea, iframe, [contenteditable]") || (["settings", "winlink"].includes(tab) && at.matches("input:not([type=checkbox]), select"))); };
const upKey = () => (mic.on && !inEq() && rig.status === "online" && spoken(sending().mode) && !inText() && !document.querySelector("dialog[open], .langs [aria-expanded=true]") && document.querySelector(".send:not([hidden]) .ptt")) || null;
const upOver = () => {
  clearTimeout(upTimer);
  upTimer = 0;
  if (upSends && !store.get("latch")) mic.press(false);
  upSends = false;
};
document.addEventListener("keydown", (e) => {
  // The switches are for the mouse.
  if (e.key === " " && e.target.matches?.("input[type=checkbox]")) e.preventDefault();
  if (e.key === "Escape") { clearTimeout(upTimer); upTimer = 0; }
  if (e.key !== "ArrowUp" || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || !(upKey() || upSends)) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.repeat || upTimer || upSends) return;
  if (mic.wanted) { if (store.get("latch")) mic.press(false); return; }
  if (!upKey().disabled) command({ dev: "tx", cmd: "ready" }); // the station looks at the radio meanwhile
  upTimer = setTimeout(() => {
    upTimer = 0;
    const key = upKey();
    if (!key || key.disabled) return;
    upSends = true;
    mic.press(true);
  }, HOLD);
}, true);
document.addEventListener("keyup", (e) => {
  if (e.key === " " && e.target.matches?.("input[type=checkbox]")) e.preventDefault();
  if (e.key === "ArrowUp") upOver();
}, true);
window.addEventListener("blur", upOver);

/** Usual filter width per mode in Hz, for a click on "Filter"; the nearest one the radio has is taken. */
const USUAL = { USB: 3000, LSB: 3000, CW: 500, CWR: 500, RTTY: 500, RTTYR: 500, PKTUSB: 3000, PKTLSB: 3000, AM: 9000, AMN: 6000, FM: 16000, FMN: 9000, PKTFM: 16000, PKTFMN: 9000 };

/** What this computer does with the sound, what the radio does, and the filter. own: other controls of the radio for transmitting. */
function controls(own) {
  const all = knobList(), make = (...names) => names.map((name) => all[name]?.()).filter(Boolean);
  const group = (look, name, where, list, ...more) => h("div.knobset" + look, null, h("div.knobhead", null, h("strong", null, name), h("span.quiet", null, where), more[0]), h("div.rings", null, list), more[1]);
  const phone = talks(), filter = make("width", "IF", "notch");
  return h("div.zone", null, h("div.zonein", null,
    phone ? group(".voice", t("auT"), t("auIn"), [volumeKnob(), micKnob(), compKnob(), eq.button()], tx.enabled && micSwitch(), vuMeter()) : group("", t("auT"), "", [volumeKnob(), TONES.includes(tab) && tx.enabled && echoKnob()].filter(Boolean)),
    group("", t("rgT"), t("rgAt"), [h("div.rings", null, ...make("NR", "NB", "RF"), ...(own ? own(all) : [powerKnob()].filter(Boolean))), fronts()], tab === "station" && tx.enabled && rig.caps.funcs.includes("COMP") && procSwitch()),
    filter.length > 0 && h("div.filterset", null, filterCurve(filter), h("div.fieldset", null, filter))));
}

const fronts = () => { const both = [frontField("PREAMP", t("preamp"), t("preampN")), frontField("ATT", t("att"), t("attN"))].filter(Boolean); return both.length ? h("div.fronts", null, both) : null; };

/** The voice of this computer: how loud, and how dense. The radio gets the finished sound. */
const micKnob = () => knob({ name: "mic", label: t("mic"), min: 0, max: 1, step: 0.01, usable: () => mic.on, text: (v) => Math.round(v * 100) + " %", read: () => mic.gain, local: (v) => { mic.setGain(v); store.set("mic", String(v)); eq.again(); } });
const compKnob = () => knob({ name: "comp", label: t("comp"), min: 0, max: 1, step: 0.01, usable: () => mic.on, text: (v) => Math.round(v * 100) + " %", read: () => mic.comp.amount, local: (amount) => setComp({ amount }), flip: { read: () => mic.comp.on, write: (on) => setComp({ on }) } });

/** The speech processor in the radio, besides the compressor of this page. */
function procSwitch() {
  const check = h("input", { type: "checkbox", onchange: () => command({ cmd: "func", name: "COMP", value: check.checked }) });
  live.push(() => { check.checked = !!rig.funcs.COMP; check.disabled = keyed(); });
  return h("label.row", null, check, "PROC");
}
/** Some radios report something for it even while it is switched off. */
const procOff = () => rig.funcs.COMP === false;

/** Name -> control, in the usual order; only what this radio has. */
function knobList() {
  const { levels, funcs, widths } = rig.caps, list = {};
  const percent = (v) => Math.round(v * 100) + " %", hertz = (v) => Math.round(v) + " Hz";
  const level = (name, label, text, usable, func, normal, look) => {
    if (!levels[name]) return;
    const { min, max } = levels[name];
    let step = levels[name].step || (max - min) / 100;
    if (step < 1) step = (max - min) / Math.round((max - min) / step); // 0.003922 would end at 99.6 %, 1/255 reaches 100 %
    // Some radios report 1..3200 in steps of 10; the slider should still stop at 1000, not at 1001.
    list[name] = () => knob({ name, label, min: step >= 1 ? Math.ceil(min / step) * step : min, max, step, func: funcs.includes(func) && func, usable, text, look, normal: normal === undefined ? null : () => normal,
      read: () => rig.levels[name], write: (value) => ({ cmd: "level", name, value }) });
  };
  level("RF", t("rfg"), percent, () => true);
  // The radios count these in a few steps.
  const steps = (name) => { const { min = 0, max = 1, step = 0 } = levels[name] || {}; return (v) => (step > 0 && max / step <= 25 ? String(Math.round(v / step)) : percent((v - min) / (max - min))); };
  for (const [name, label] of [["NR", "DNR"], ["NB", "NB"]]) {
    level(name, label, steps(name), () => true, name);
    if (!levels[name] && funcs.includes(name)) list[name] = () => soloSwitch(name, label);
  }
  if (Object.keys(widths).length) {
    // The steps differ from mode to mode, the slider moves along the list.
    const widthsNow = () => widths[rig.mode] || [];
    const closest = (width) => widthsNow().reduce((best, w, i, all) => (Math.abs(w - width) < Math.abs(all[best] - width) ? i : best), 0);
    list.width = () => knob({ name: "width", look: "field", label: t("flt"), min: 0, max: () => Math.max(1, widthsNow().length - 1), step: 1, usable: () => widthsNow().length > 1,
      text: (i) => (hold("width").active() ? widthsNow()[i] ?? rig.width : rig.width) + " Hz", read: () => closest(rig.width), write: (i) => ({ cmd: "width", value: widthsNow()[i] }),
      normal: () => closest(USUAL[rig.mode] || 3000) });
  }
  const filter = () => !!widths[rig.mode];
  level("IF", "Shift", (v) => (v > 0 ? "+" : "") + hertz(v), filter, "", 0, "field");
  level("NOTCHF", "Notch", hertz, filter, "", 1000, "field");
  const auto = ["ANF", "BC"].find((f) => funcs.includes(f)), manual = funcs.includes("MN");
  if (auto || manual) list.notch = () => notchField(auto, manual, list.NOTCHF?.());
  else if (list.NOTCHF) list.notch = list.NOTCHF;
  level("CWPITCH", t("cwPitch"), hertz, () => true, "", 600);
  return list;
}

/** The power in watts as at the radio, or in percent if nobody knows how much it can. part: 0 to 1. */
const powerText = (part, top = rig.watts) => (!top ? Math.round(part * 100) + " %" : (top < 20 ? (part * top).toLocaleString(lang, { maximumFractionDigits: 1 }) : Math.round(part * top)) + " W");

/** The highest power for what is done on this page, see kind_of() in tx.py. */
const KINDS = { digital: "digi", rtty: "digi", psk: "digi", js8: "digi", wspr: "digi", sstv: "sstv", freedv: "freedv", winlink: "winlink" };
const kindNow = () => (tx.lent ? "winlink" : KINDS[tab] || (/^CW/.test(rig.mode) ? "cw" : /^AM/.test(rig.mode) ? "am" : /^(C4)?FM/.test(rig.mode) ? "fm" : /^(PKT|RTTY)/.test(rig.mode) ? "digi" : "ssb"));
function powerKnob(look) {
  const limits = rig.caps?.levels.RFPOWER, most = () => Math.max(limits.min, limits.max * (tx.powers?.[kindNow()] ?? 100) / 100);
  return limits ? knob({ name: "RFPOWER", look, label: t("pwr"), min: limits.min, max: most, step: rig.watts_top > 100 ? 1 / rig.watts_top : 0.01, usable: () => true,
    // Somebody may have turned it up at the radio; then that is what stands here, until EasyRIG transmits.
    text: (v) => powerText(!hold("RFPOWER").active() && rig.levels.RFPOWER > most() + 0.005 ? rig.levels.RFPOWER : v), read: () => rig.levels.RFPOWER, write: (value) => ({ cmd: "level", name: "RFPOWER", value }) }) : null;
}

/** While a modem uses the radio it changes between sending and listening every few seconds; the controls must not flicker with it. */
const keyed = () => !!rig.ptt && !tx.lent;
/** Loudness in this browser, not at the radio. */
const volumeKnob = (look) => knob({ name: "volume", look, label: t("vol"), min: 0, max: 1, step: 0.01, usable: () => true, text: (v) => Math.round(v * 100) + " %",
  read: () => receiver.volume, local: (v) => { receiver.setVolume(v); store.set("volume", String(v)); } });

/** What EasyRIG sends in the digital modes, heard here while it sends. It does not come from the radio. */
const TONES = ["digital", "js8", "wspr", "psk", "rtty", "sstv"];
const echoKnob = (look) => knob({ name: "echo", look, label: t("cwTone"), min: 0, max: 1, step: 0.01, usable: () => true, text: (v) => Math.round(v * 100) + " %",
  read: () => receiver.echo.volume, local: (volume) => { receiver.setEcho({ volume }); store.set("echoby", String(volume)); },
  flip: { read: () => receiver.echo.on, write: (on) => { receiver.setEcho({ on }); store.set("echo", on ? "1" : "0"); update(); } } });

/** For what the radio can only switch on and off. */
function soloSwitch(func, label) {
  const check = h("input", { type: "checkbox", onchange: () => command({ cmd: "func", name: func, value: check.checked }) }), box = h("div.knob.ringed", null, h("div", null, h("label", null, check, label)));
  live.push(() => { check.checked = !!rig.funcs[func]; check.disabled = keyed(); box.classList.toggle("off", keyed()); });
  return box;
}

/** Preamplifier and attenuator of the radio, one field for each position. Yaesu calls the way without preamplifier IPO. */
function frontField(name, label, hint) {
  const all = rig.caps.front?.[name];
  if (!all) return null;
  const track = h("div.ampsteps", { role: "group", "aria-label": label }), box = h("div.front", { title: hint, hidden: true }, h("span", null, label), track);
  let drawn = 0;
  live.push(() => {
    // Some radios have only one preamplifier on 2 m and above.
    const some = name === "PREAMP" && rig.caps.front_vhf && rig.freq >= 144e6 ? all.slice(0, 2) : all, now = rig.front?.[name];
    if (some.length !== drawn) {
      drawn = some.length;
      track.replaceChildren(...some.map(([value, word]) => { const b = h("button", { type: "button", onclick: () => command({ cmd: "front", name, value }) }, word === "ON" ? t("frOn") : word || t("ntOff")); b.value = value; b.classList.toggle("none", !word); return b; }));
    }
    box.hidden = now === undefined || now === null;
    for (const b of track.children) { press(b, Number(b.value) === now); b.disabled = keyed(); }
  });
  return box;
}

/** A switch with three positions: the radio looks for the tone itself, off, or the frequency set here. by: the control for that frequency. */
function notchField(auto, manual, by) {
  const now = () => (rig.funcs.MN ? "manual" : rig.funcs[auto] ? "auto" : "off"), state = h("span"), figure = by?.querySelector("strong"), reset = by?.querySelector(".reset");
  const places = [auto && ["auto", rig.name?.startsWith("Yaesu") ? "DNF" : "AUTO", t("ntAuto")], ["off", t("ntOff"), t("ntOffN")], manual && ["manual", "NOTCH", t("ntMan")]].filter(Boolean);
  const buttons = places.map(([value, name, title]) => h("button", { type: "button", title, onclick: () => { if (now() !== value) command({ cmd: "notch", value }); } }, name));
  const track = h("div.three", { role: "group", "aria-label": "Notch" }, h("i"), buttons), box = h("div.knob.notchfield", null, by?.slider, track, h("div.notchline", null, state, figure, reset));
  track.style.setProperty("--n", places.length);
  box.slider = by?.slider;
  box.auto = () => now() === "auto";
  live.push(() => {
    const at = now(), ok = !keyed() && !!rig.caps.widths[rig.mode];
    track.style.setProperty("--at", places.findIndex(([v]) => v === at));
    track.classList.toggle("on", at !== "off");
    buttons.forEach((b, i) => { press(b, places[i][0] === at); b.disabled = !ok; });
    box.classList.toggle("off", !ok);
    box.classList.toggle("changed", ok && at !== "off");
    state.textContent = at === "auto" ? t("ntAuto") : at === "manual" && by ? "" : at === "off" ? t("ntOffN") : "";
    if (!by) return;
    by.slider.disabled = !ok || at !== "manual";
    figure.hidden = at !== "manual";
    reset.style.visibility = ok && at === "manual" && Number(by.slider.value) !== 1000 ? "visible" : "hidden";
  });
  return box;
}

/**
 * A control: a ring to take hold of ("mini": a small one), or a field beside the filter curve ("field"). Behind both there is
 * a slider nobody sees. It keeps the value and does the work for the wheel, the keys and screen readers.
 */
/** func: the radio can switch it on and off; flip: the same for something in this computer; pull: a field that can be dragged to the sides. */
function knob({ name, label, min, max, step, func, flip, usable, text, read, write, local, normal, pull, look = "ring" }) {
  const slider = h("input.unseen", { type: "range", min, max: typeof max === "function" ? max() : max, step, "aria-label": label });
  const value = look === "field" ? h("strong") : ringFace(slider, look === "mini"), wait = hold(name);
  const show = () => { const now = text(Number(slider.value)); if (look === "field") value.textContent = now; else value.show(now); if (pull) box.style.setProperty("--at", (slider.value - slider.min) / (slider.max - slider.min)); slider.setAttribute("aria-valuetext", now); };
  slider.addEventListener("input", () => { if (local) local(Number(slider.value)); else wait.send(() => write(Number(slider.value))); show(); });
  const check = (func || flip) && h("input", { type: "checkbox", onchange: (e) => (flip ? flip.write(e.target.checked) : command({ cmd: "func", name: func, value: e.target.checked })) });
  const reset = look === "field" && normal && h("button.reset", { type: "button", title: t("norm"), "aria-label": `${label}: ${t("norm")}`, onclick: () => {
    slider.value = normal();
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    if (check?.checked) command({ cmd: "func", name: func, value: false });
  } }, "↺");
  const title = check ? h("label", null, check, label) : h("span", null, label);
  const box = look === "field" ? h("div.knob.field", null, slider, title, value, reset) : h("div.knob.ringed" + (look === "mini" ? ".mini" : ""), null, h("div", null, title), h("div.ringbox", null, slider, value));
  box.slider = slider;
  if (pull) {
    let from = null;
    box.classList.add("pull");
    box.addEventListener("pointerdown", (e) => { if (e.button || slider.disabled || e.target.closest("button")) return; slider.focus({ preventScroll: true }); box.setPointerCapture(e.pointerId); from = [e.clientX, Number(slider.value)]; e.preventDefault(); });
    box.addEventListener("pointermove", (e) => {
      if (!from) return;
      const before = slider.value;
      slider.value = from[1] + (e.clientX - from[0]) / box.clientWidth * (slider.max - slider.min);
      if (slider.value !== before) slider.dispatchEvent(new Event("input", { bubbles: true }));
    });
    for (const what of ["pointerup", "pointercancel", "lostpointercapture"]) box.addEventListener(what, () => { from = null; });
  }
  live.push(() => {
    const ok = usable() && (!keyed() || local || (tx.on && ["RFPOWER", "cwspeed"].includes(name)));
    box.classList.toggle("off", !ok);
    if (check) { check.checked = flip ? flip.read() : !!rig.funcs[func]; check.disabled = !ok; }
    slider.disabled = !ok || (check && !check.checked);
    box.classList.toggle("asleep", ok && slider.disabled);
    if (typeof max === "function") slider.max = max();
    if (!wait.active() && !value.held && read() !== undefined) { slider.value = read(); show(); }
    if (reset) box.classList.toggle("changed", ok && (check ? check.checked : Number(slider.value) !== Number(normal())));
  });
  return box;
}

/** The round face: an arc for the value and the number in the middle. Up or to the right is more. */
function ringFace(slider, small) {
  const at = (degrees, r = 43) => { const a = (degrees - 90) * Math.PI / 180; return `${(50 + r * Math.cos(a)).toFixed(2)} ${(50 + r * Math.sin(a)).toFixed(2)}`; };
  const arc = (to) => `M${at(-135)}A43 43 0 ${to > 45 ? 1 : 0} 1 ${at(to)}`;
  const fill = g("path", { class: "arc" }), mark = g("path", { class: "needle", d: "M50 20V28" }), number = g("text", { x: 50, y: small ? 59 : 57, "text-anchor": "middle" }), unit = g("text", { class: "unit", x: 50, y: 70, "text-anchor": "middle" });
  const face = g("svg", { viewBox: "0 0 100 100", class: "dialring", "aria-hidden": "true" }, g("path", { class: "rail", d: arc(135) }), fill, g("circle", { cx: 50, cy: 50, r: 33 }), ...(small ? [] : [mark]), number, ...(small ? [] : [unit]));
  face.show = (words) => {
    const part = Math.max(0, Math.min(1, (slider.value - slider.min) / (slider.max - slider.min || 1))), to = -135 + 270 * part;
    fill.setAttribute("d", part > 0.004 ? arc(to) : "");
    mark.setAttribute("transform", `rotate(${to.toFixed(1)} 50 50)`);
    const [figure, ...rest] = words.split(" "), named = rest.join(" ");
    number.textContent = figure;
    if (small) return;
    number.setAttribute("y", named && named !== "%" ? 54 : 57);
    if (named === "%") number.append(g("tspan", { class: "percent" }, " %"));
    unit.textContent = named === "%" ? "" : named;
  };
  let from = null;
  face.addEventListener("pointerdown", (e) => {
    if (e.button || slider.disabled) return;
    e.preventDefault();
    slider.focus({ preventScroll: true });
    face.setPointerCapture(e.pointerId);
    from = [e.clientX - e.clientY, Number(slider.value)];
    face.held = true;
  });
  face.addEventListener("pointermove", (e) => {
    if (!from || slider.disabled) return;
    const before = slider.value;
    slider.value = from[1] + (e.clientX - e.clientY - from[0]) / 160 * (slider.max - slider.min);
    if (slider.value !== before) slider.dispatchEvent(new Event("input", { bubbles: true }));
  });
  for (const what of ["pointerup", "pointercancel", "lostpointercapture"]) face.addEventListener(what, () => { from = null; face.held = false; });
  return face;
}

/**
 * What the filter lets through, over the sound that arrives. It is drawn from the settings, not measured. The edges change the width,
 * the area between them the shift, the notch its frequency; all of it through the fields beside it.
 */
function filterCurve(fields) {
  const part = (label) => fields.find((f) => f.slider?.getAttribute("aria-label") === label)?.slider, seeks = fields.find((f) => f.auto);
  const width = part(t("flt")), shift = part("Shift"), notch = part("Notch");
  const canvas = h("canvas", { role: "img", "aria-label": t("flt"), title: t("curveN") }), sound = new Float32Array(512), bars = new Float32Array(56);
  let held = null, view = { from: 0, span: 4400 }; // what the picture shows: always as much on both sides of the middle
  const shape = () => {
    const steps = rig.caps.widths[rig.mode] || [], w = (width && hold("width").active() && steps[width.value]) || rig.width || 0;
    const flat = !/^(USB|LSB|CW|RTTY|PKTUSB|PKTLSB)/.test(rig.mode); // AM and FM: the sound begins at zero
    const middle = /^CW/.test(rig.mode) ? rig.levels.CWPITCH || 600 : /^RTTY/.test(rig.mode) ? 2210 : 1500, moved = shift ? Number(shift.value) : 0;
    const centre = flat ? 0 : middle, low = centre + moved - w / 2, high = centre + moved + w / 2; // with AM and FM the carrier is in the middle and the sound on both sides
    if (!held) { const span = Math.max(flat ? 13000 : /^(CW|RTTY)/.test(rig.mode) ? 1600 : 4400, w * 1.35); view = { from: centre - span / 2, span }; }
    return { steps, flat, middle: centre, moved, low, high, w, notch: notch && !notch.disabled ? Number(notch.value) : null };
  };
  const draw = () => {
    const box = canvas.getBoundingClientRect(), scale = window.devicePixelRatio || 1, W = Math.round(box.width * scale), H = Math.round(box.height * scale);
    if (!W || !H) return;
    if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
    const now = shape(), c = canvas.getContext("2d"), look = getComputedStyle(canvas), color = (name) => look.getPropertyValue(name).trim(), { from, span } = view, X = (f) => (f - from) / span * W, base = H * 0.88, roof = H * 0.14;
    c.clearRect(0, 0, W, H);
    if (receiver.live && !rig.ptt) {
      receiver.fft(receiver.last[0], sound);
      const inside = Array.from(sound).filter((_, i) => i * 15.625 >= (now.flat ? 0 : now.low) && i * 15.625 <= now.high).sort((a, b) => a - b), floor = Math.max(-95, inside[inside.length >> 2] ?? -95);
      for (let i = 0; i < bars.length; i++) {
        let loud = -120, ends = [from + i * span / bars.length, from + (i + 1) * span / bars.length];
        if (now.flat) ends = ends.map(Math.abs).sort((a, b) => a - b);
        for (let k = Math.max(0, Math.floor(ends[0] / 15.625)); k <= ends[1] / 15.625 && k < sound.length; k++) loud = Math.max(loud, sound[k]);
        const want = Math.max(0, Math.min(1, (loud - floor - 4) / 38));
        bars[i] += (want - bars[i]) * (want > bars[i] ? 0.6 : 0.25);
      }
    } else bars.fill(0);
    c.fillStyle = color("--quiet");
    c.globalAlpha = 0.75;
    bars.forEach((v, i) => c.fillRect((i + 0.15) * W / bars.length, base - v * (base - roof), W / bars.length * 0.7, v * (base - roof)));
    c.globalAlpha = 1;
    if (!now.w) return;
    const slope = span * 0.035, dip = span * 0.018;
    // The middle, so that a shift can be seen.
    c.beginPath();
    c.setLineDash([3 * scale, 3 * scale]);
    c.moveTo(W / 2, roof - 9 * scale);
    c.lineTo(W / 2, base);
    c.strokeStyle = color("--quiet");
    c.globalAlpha = 0.45;
    c.lineWidth = scale;
    c.stroke();
    c.setLineDash([]);
    c.globalAlpha = 1;
    c.beginPath();
    c.moveTo(0, base);
    c.lineTo(X(now.low - slope), base);
    c.lineTo(X(now.low), roof);
    if (now.notch !== null && now.notch > now.low && now.notch < now.high) { c.lineTo(X(Math.max(now.low, now.notch - dip)), roof); c.lineTo(X(now.notch), base - 2 * scale); c.lineTo(X(Math.min(now.high, now.notch + dip)), roof); }
    c.lineTo(X(now.high), roof);
    c.lineTo(X(now.high + slope), base);
    c.lineTo(W, base);
    c.strokeStyle = color("--curve");
    c.lineWidth = 2.5 * scale;
    c.lineJoin = "round";
    c.stroke();
    if (seeks?.auto()) { c.fillStyle = color("--accent"); c.font = `700 ${11 * scale}px B612, sans-serif`; c.textAlign = "center"; c.fillText("AUTO", W / 2, roof - 3 * scale); }
    c.fillStyle = color("--heard");
    c.fillRect(X(now.low), H - 7 * scale, X(now.high) - X(now.low), 4 * scale);
  };
  const place = (e) => { const box = canvas.getBoundingClientRect(); return [view.from + (e.clientX - box.left) / box.width * view.span, 9 / box.width * view.span]; };
  /** What lies under the pointer. */
  const under = (e) => {
    const now = shape(), [f, near] = place(e);
    if (now.notch !== null && now.notch > now.low && now.notch < now.high && Math.abs(f - now.notch) < near) return "notch";
    if (width && !width.disabled && (Math.abs(f - now.high) < near || Math.abs(f - now.low) < near)) return "width";
    return shift && !shift.disabled && f > now.low && f < now.high ? "shift" : "";
  };
  const set = (slider, value) => { const before = slider.value; slider.value = value; if (slider.value !== before) { slider.dispatchEvent(new Event("input", { bubbles: true })); draw(); } };
  canvas.addEventListener("pointerdown", (e) => {
    const what = !e.button && under(e);
    if (!what) return;
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    held = { what, from: place(e)[0], shift: Number(shift?.value), notch: Number(notch?.value) };
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!held) { canvas.style.cursor = { notch: "ew-resize", width: "col-resize", shift: "grab" }[under(e)] || "default"; return; }
    const [f] = place(e), now = shape();
    if (held.what === "notch") set(notch, held.notch + f - held.from);
    else if (held.what === "shift") set(shift, held.shift + f - held.from);
    else {
      const want = 2 * Math.abs(f - now.middle - now.moved);
      set(width, now.steps.reduce((best, w, i, all) => (Math.abs(w - want) < Math.abs(all[best] - want) ? i : best), 0));
    }
  });
  for (const what of ["pointerup", "pointercancel", "lostpointercapture"]) canvas.addEventListener(what, () => { held = null; });
  canvas.addEventListener("wheel", (e) => { const slider = under(e) === "notch" ? notch : width; if (slider) turnSlider(e, slider); }, { passive: false });
  const timer = setInterval(() => { if (!canvas.isConnected) clearInterval(timer); else if (!document.hidden) draw(); }, 80);
  return canvas;
}

/** The mouse wheel moves the control under the pointer, about one percent per notch. */
let wheeled = 0;
function turnSlider(e, slider) {
  if (!slider || slider.disabled || !e.deltaY || e.ctrlKey) return; // Ctrl and wheel zooms the page
  e.preventDefault();
  const step = Number(slider.step) || 1, few = (slider.max - slider.min) / step <= 25;
  if (e.timeStamp - wheeled < (few ? 110 : 30)) return; // a trackpad sends far more events than a wheel has notches
  wheeled = e.timeStamp;
  const notch = (slider.dataset.fine ? 1 : Math.max(1, Math.round((slider.max - slider.min) / 100 / step))) * step, before = slider.value;
  slider.value = Number(before) + (upwards(e) ? notch : -notch);
  if (slider.value !== before) slider.dispatchEvent(new Event("input", { bubbles: true }));
}
app.addEventListener("wheel", (e) => turnSlider(e, e.target.closest?.(".knob")?.querySelector("input[type=range]")), { passive: false });

// -- station ---------------------------------------------------------------

/** The spectrum or the sound. */
function receivePanel() {
  if (sdr.scope === false) return null;
  const wide = sdr.enabled && store.get("view") !== "audio";
  if (!sdr.enabled) return h("section.panel.tight", null, h("div.row.controls", null, h("h2", null, t("wf"))), audioView());
  // In the corner of the picture, so that it needs no line of its own. Left the spectrum, right the sound.
  const other = `${t("spec")} / Audio`;
  const turn = h("button.viewturn", { type: "button", role: "switch", "aria-checked": String(!wide), "aria-label": other, title: other, onclick: (e) => { e.stopPropagation(); store.set("view", wide ? "audio" : "sdr"); draw(); } },
    h("span", null, t("spec")), h("i"), h("span", null, "Audio"));
  return h("section.panel.tight", null, wide ? bandView(turn) : audioView(turn));
}

function stationPage() {
  return [h("main", null, rigPanel(), receivePanel(), store.get("net") === "1" ? netPage() : logPanels()), side()];
}

/** A single QSO, or a net that is led from here. */
const logSwap = () => h("div.row.netswap", { role: "group", "aria-label": "QSO / NET" }, [["QSO", ""], ["NET", "1"]].map(([name, value]) => {
  const b = h("button.b.small", { type: "button", onclick: () => { store.set("net", value); draw(); } }, name);
  press(b, (store.get("net") || "") === value);
  return b;
}));
function netPage() {
  return netPanel({ h, t, api, fail, field, icon, inLog, logId: () => logNow().id, picker: logPicker, swap: logSwap(), live: (f) => live.push(f) });
}

/** A callsign that was received goes into the form below; quiet: only if nothing stands there. */
function takeCall(call, quiet) {
  const box = document.querySelector("form.log [data-key=call]");
  if (!box || quiet && (draft.call || box.value.trim() || call === (logNow().call || me.station.call))) return;
  draft.call = box.value = call;
  box.dispatchEvent(new Event("input", { bubbles: true }));
}

/** Digital voice. */
function voicePage() {
  const aside = side();
  if (tx.enabled && freedv.possible) aside.append(levelPanel(() => freedv.on, () => freedv.sending, "freedv"));
  return [h("main", null, rigPanel(placeBand("freedv")), freedvPanel({ h, t, freedv, rig, tx, receiver, press, lang, take: takeCall, live: (f) => live.push(f) }), logPanels()), aside];
}

function morsePage() {
  const page = cwPage({ h, t, sideMenu, api, fail, store, rig, tx, cw, me, press, knob, command, powerKnob, powerText, txLeft, draft: () => draft, mine: () => logNow().call || me.station.call || "", live: (f) => live.push(f), update, options, field, here: () => tab === "cw" && me.login,
    note: () => (messageOf === "cw" ? message : ""), goSettings: () => { tab = "settings"; setting = "tx"; draw(); } });
  return [h("main", null, rigPanel(placeBand("cw"), null, page.knobs), cwreadPanel({ h, t, cwread, rig, tx, receiver, press, lang, take: takeCall, command, live: (f) => live.push(f) }), h("div.cwpair", null, receivePanel(), page.panel), logPanels()), side()];
}

function audioView(turn) {
  const canvas = h("canvas", { width: 900, height: 120, role: "img", "aria-label": t("wf") }), hint = h("p");
  receiver.canvas = canvas;
  live.push(() => {
    hint.hidden = receiver.live && !receiver.error;
    hint.textContent = t(receiver.error ? "a_" + receiver.error : "ftOff");
  });
  const scale = h("div.scale", { "aria-hidden": true }), ears = h("p.ears", { role: "status" });
  let drawn = 0;
  live.push(() => {
    const n = receiver.live ? receiver.channels : 1;
    if (n === drawn) return;
    drawn = n;
    ears.hidden = n < 2;
    ears.textContent = n < 2 ? "" : vfoText("stereo");
    const part = (steps) => steps.map((i) => h("span", null, i * TOP / 4 + " Hz"));
    scale.replaceChildren(...(n < 2 ? part([0, 1, 2, 3, 4]) : ["A", "B"].map((v) => h("div.scale", null, h("strong", null, vfoName(v)), part([1, 2, 3, 4])))));
    scale.classList.toggle("two", n > 1);
  });
  return [h("div.fall", null, canvas, hint, turn), scale, ears];
}

/** What the receiver hears around its frequency, for the marker in the spectrum. */
function passband() {
  if (rig.status !== "online") return {};
  const w = rig.width || 0, up = ["USB", "PKTUSB"].includes(rig.mode), down = ["LSB", "PKTLSB"].includes(rig.mode);
  return { freq: rig.freq, low: rig.freq - (up ? 0 : down ? w : w / 2), high: rig.freq + (down ? 0 : up ? w : w / 2), other: rig.caps?.vfos ? rig.other?.freq : 0 };
}

/** Without a receiver for the whole band: the stations that are announced in the cluster as signals. The younger, the stronger. */
let dxMiddle = 0;
function dxLine() {
  const span = sdr.span || 50000, freq = rig.freq || 14200000, now = Date.now() / 1000, most = (cluster.age || 15) * 60, levels = new Uint8Array(1024);
  if (!dxMiddle || !sdr.fixed || Math.abs(freq - dxMiddle) > span * 0.45) dxMiddle = freq;
  const start = dxMiddle - span / 2, noise = 64;
  for (let i = 0; i < 1024; i++) levels[i] = noise + Math.random() * 5;
  for (const s of scopeSpots(true)) {
    const hz = s.khz * 1000, age = s.program ? Math.min(now - s.time, most * 0.7) : now - s.time;
    if (age > most || hz < start - 4000 || hz > start + span + 4000) continue;
    const kind = dxKind(s), wide = kind === "CW" ? 80 : kind === "PHONE" ? 2400 : /^FT/.test(s.mode) ? 2500 : 300, down = kind === "PHONE" && s.khz < 10000 && s.band !== "60 m";
    const from = Math.floor((hz - (down ? wide : 0) - start) / span * 1024), to = Math.max(from + 1, Math.ceil((hz + (down ? 0 : wide) - start) / span * 1024)), tall = (52 - 34 * age / most) * 2;
    for (let i = Math.max(0, from); i <= Math.min(1023, to); i++) levels[i] = Math.max(levels[i], noise + tall * (kind === "CW" ? 1 : 0.55 + 0.45 * Math.random()));
  }
  return [start, span, levels];
}

let spotsAsked = false; // the older ones; new ones come by themselves
function needSpots() {
  if (spotsAsked || !cluster.enabled) return;
  spotsAsked = true;
  loadWorked();
  api("GET", "spots").then((all) => { spots = all; newSpots?.(); }).catch(() => { spotsAsked = false; });
}

/** Stations of the parks, summits and so on; asked once a minute as long as somebody looks at them. */
let otaSpots = [], otaAsked = 0;
function needOta() {
  if (Date.now() - otaAsked < 60000 || document.hidden) return;
  otaAsked = Date.now();
  api("GET", "xota").then((got) => { otaSpots = got.spots; }).catch(() => {});
}
/** Many are in two programs at once, for example POTA and WWFF: both references belong in the log. */
function otaRefs(s, list) {
  const refs = {};
  for (const x of [s, ...list.filter((x) => x.call === s.call && x.band === s.band && Math.abs(x.khz - s.khz) < 1)]) refs[x.program] ??= x.refs.join(",");
  return refs;
}
const otaPrograms = () => (store.get("otaprogs") || "").split(",").filter((p) => PROGRAMS.includes(p));
/** What the spectrum shows: spots of the cluster by its filter, those of xOTA by program, or both. invented: they are the spectrum itself. */
function scopeSpots(invented) {
  const ota = store.get("otatags") === "on", dxOn = cluster.enabled && (store.get("spottags") !== "off" || invented && !ota), chosen = otaPrograms();
  return [...(ota ? otaSpots.filter((s) => !chosen.length || chosen.includes(s.program)) : []), ...(dxOn ? spots.filter(wantedSpot).sort((a, b) => b.time - a.time) : [])];
}

/** The callsigns of the cluster over the spectrum, as far as there is room; the newest first. */
function spotTags(box, chosen) {
  const place = h("div.spottags"), shown = new Map(), LANES = 4;
  const said = {}; // the frequency and the log show that it worked
  const make = (s) => h("button.spottag", { type: "button", onclick: (e) => { e.stopPropagation(); if (rig.status !== "online" || rig.ptt) { say(t(rig.ptt ? "e_transmitting" : "e_offline")); return; } takeSpot(s, s.program ? otaRefs(s, otaSpots) : {}, said); if (spotPage) goSpot(s); else draw(); } }, s.call, s.program && h("small", null, " " + s.program.toUpperCase()));
  const arrange = () => {
    if (!spectrum.span || document.hidden) return;
    const w = box.clientWidth, oldest = Date.now() / 1000 - (cluster.age || 15) * 60, lanes = Array.from({ length: LANES }, () => []), seen = new Set(), now = new Set();
    if (spectrum.deep) for (const lane of lanes.slice(0, 2)) lane.push([0, (box.querySelector(".viewturn")?.offsetWidth || 0) + 8]); // the switch is there
    for (const s of chosen()) {
      const x = (s.khz * 1000 - spectrum.start) / spectrum.span * w;
      if ((!s.program && s.time < oldest) || x < 0 || x > w || seen.has(s.call)) continue;
      const wide = (s.call.length + (s.program ? s.program.length + 1 : 0)) * 7.4 + 12, left = x + wide > w, from = left ? x - wide : x, lane = lanes.findIndex((all) => all.every(([a, b]) => from > b + 3 || from + wide < a - 3));
      if (lane < 0) continue;
      seen.add(s.call);
      const id = s.program ? `${s.program} ${s.call} ${s.khz}` : s.id;
      now.add(id);
      lanes[lane].push([from, from + wide]);
      let el = shown.get(id);
      if (!el) { el = make(s); shown.set(id, el); place.append(el); }
      el.className = `spottag${s.program ? " ota" : worked.places ? " " + spotValue(s).rank : ""}${left ? " left" : ""}`;
      el.title = `${spotKhz(s)} kHz ${s.mode}, ${s.program ? `${s.program.toUpperCase()} ${s.refs.join(", ")} ${s.name}` : s.code ? countryName(s) : s.country}\nDE ${s.program ? s.by : s.de}: ${s.text}`;
      Object.assign(el.style, { left: from + "px", width: wide + "px", top: lane * 18 + "px" });
    }
    for (const [id, el] of shown) if (!now.has(id)) { el.remove(); shown.delete(id); }
  };
  const timer = setInterval(() => { if (!place.isConnected) clearInterval(timer); else arrange(); }, 200);
  return place;
}

/** Which programs of xOTA the spectrum shows: a small window over the button. */
function programPicker(changed) {
  const name = () => { const now = otaPrograms(); return now.length && now.length < PROGRAMS.length ? now.map((p) => p.toUpperCase()).join(", ") : t("all"); };
  const button = h("button.b.small", { type: "button", "aria-haspopup": "true", "aria-expanded": "false", "aria-label": t("oActivity"), title: t("oActivity"), onclick: () => (pop.hidden ? open() : shut()) }, name() + " ▾");
  const boxes = PROGRAMS.map((p) => [p, h("input", { type: "checkbox", checked: !otaPrograms().length || otaPrograms().includes(p), onchange: () => {
    const on = boxes.filter(([, b]) => b.checked).map(([id]) => id);
    if (!on.length) { boxes.forEach(([, b]) => { b.checked = true; }); on.push(...PROGRAMS); } // nothing at all: that is what the other switch is for
    store.set("otaprogs", on.length === PROGRAMS.length ? "" : on.join(","));
    button.textContent = name() + " ▾";
    changed();
  } })]);
  const pop = h("div.otapop", { hidden: true }, boxes.map(([p, b]) => h("label.row", null, b, p.toUpperCase())));
  const outside = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !place.contains(e.target)) shut(); };
  const open = () => { pop.hidden = false; button.setAttribute("aria-expanded", "true"); document.addEventListener("pointerdown", outside); document.addEventListener("keydown", outside); };
  const shut = () => { pop.hidden = true; button.setAttribute("aria-expanded", "false"); document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", outside); };
  const place = h("div.otaplace", null, button, pop);
  return place;
}

/** Spectrum of the external SDR or the radio. A click tunes the transceiver there, the mouse wheel in small steps. */
function bandView(turn = "") {
  const box = h("div.band", { title: t("specH") }), hint = h("p"), scale = h("div.scale", { "aria-hidden": true });
  const views = [["2D", false], ["3D", true]].map(([name, deep]) => h("button.b.small", { type: "button", "aria-pressed": String(deep === (store.get("scope") === "3D")), onclick: () => { store.set("scope", name); draw(); } }, name));
  spectrum.deep = store.get("scope") === "3D";
  box.classList.toggle("deep", spectrum.deep);
  box.append(...(spectrum.deep ? [spectrum.space] : [spectrum.trace, spectrum.fall]), hint, turn);
  spectrum.marks = passband;
  const invented = sdr.source === "dx";
  spectrum.open(invented ? dxLine : null);
  const tagged = h("input", { type: "checkbox", checked: store.get("spottags") !== "off", onchange: () => { store.set("spottags", tagged.checked ? "" : "off"); label(); } }), withTags = h("label.row.tagged", { title: t("spTagsN") }, tagged, "DX-Cluster");
  const portable = h("input", { type: "checkbox", checked: store.get("otatags") === "on", onchange: () => { store.set("otatags", portable.checked ? "on" : ""); label(); } }), withOta = h("div.row.tagged.otapick", null, h("label.row.tagged", { title: t("spOtaN") }, portable, "xOTA"), programPicker(() => label()));
  let tags = null;
  const label = () => {
    withOta.lastChild.hidden = !portable.checked;
    if (portable.checked) needOta();
    if (tagged.checked && cluster.enabled) needSpots();
    if (tagged.checked && cluster.enabled || portable.checked) { if (!tags) { tags = spotTags(box, () => scopeSpots()); box.append(tags); } }
    else { tags?.remove(); tags = null; }
  };
  withTags.hidden = !cluster.enabled;
  label();
  if (invented) needSpots();
  const step = () => (["CW", "CWR", "RTTY", "RTTYR", "PKTUSB", "PKTLSB"].includes(rig.mode) ? 10 : 100), wait = hold("freqband");
  let wanted = 0;
  const tune = (hz) => {
    if (rig.status !== "online" || rig.ptt || hz < 10000) return;
    wanted = Math.round(hz / step()) * step();
    wait.send(() => ({ cmd: "freq", value: wanted, ...(rig.caps.vfos ? { vfo: rig.vfo } : {}) }));
  };
  box.addEventListener("click", (e) => { const r = box.getBoundingClientRect(); if (spectrum.span) tune(spectrum.at(spectrum.deep ? spectrum.pick(e.clientX - r.left, e.clientY - r.top) : (e.clientX - r.left) / r.width)); });
  box.addEventListener("wheel", (e) => {
    if (!e.deltaY || e.ctrlKey) return;
    e.preventDefault();
    tune((wait.active() ? wanted : rig.freq) + (upwards(e) ? step() : -step()));
  }, { passive: false });
  // Only for the picture, as LEVEL at the radio. 0: as it is found best.
  const look = (name, key, label, min, max, step, unit) => knob({ name, look: "field", label: t(label), min, max, step, pull: true, usable: () => true, text: (v) => (v ? `${v > 0 ? "+" : "−"}${Math.abs(v)} ${unit}` : "Auto"),
    read: () => spectrum[key], normal: () => 0, local: (v) => { spectrum[key] = v; store.set(name, v ? String(v) : ""); update(); if (spectrum.deep) spectrum.render(); } });
  for (const [key, name] of [["light", "speclight"], ["sharp", "specsharp"]]) spectrum[key] = Number(store.get(name)) || 0;
  const looks = h("div.row.looks", null, look("speclight", "light", "specLight", -10, 20, 1, "dB"), look("specsharp", "sharp", "specSharp", -50, 80, 5, "%"));
  const spanName = (hz) => (hz >= 1e6 ? hz / 1e6 + " MHz" : hz / 1e3 + " kHz");
  const spans = h("select.i.slim", { "aria-label": t("specSpan"), onchange: () => command({ dev: "sdr", cmd: "span", value: Number(spans.value) }) });
  const mode = [[false, t("specMid")], [true, t("specFix")]].map(([value, name]) => {
    const b = h("button.b.small", { type: "button", onclick: () => command({ dev: "sdr", cmd: "fixed", value }) }, name);
    live.push(() => press(b, !!sdr.fixed === value));
    return b;
  });
  const labels = [0, 1, 2, 3, 4].map(() => h("span"));
  scale.append(...labels);
  let known = "";
  const timer = setInterval(() => {
    if (!box.isConnected) { clearInterval(timer); return; }
    if (portable.checked) needOta();
    if (spectrum.span) labels.forEach((el, i) => { el.textContent = (spectrum.at(i / 4) / 1000).toFixed(spectrum.span < 40000 ? 1 : 0); });
  }, 250);
  live.push(() => {
    const now = JSON.stringify(sdr.spans);
    if (now !== known) { known = now; spans.replaceChildren(...options(sdr.spans.map((v) => [v, spanName(v)]), sdr.span)); }
    if (document.activeElement !== spans) spans.value = sdr.spans.includes(sdr.span) ? sdr.span : sdr.spans[sdr.spans.length - 1];
    hint.hidden = invented ? cluster.enabled : sdr.status === "online";
    hint.textContent = invented ? t("dxOff") : sdr.error ? t("e_" + sdr.error) : t("st_connecting");
    for (const b of mode) b.hidden = sdr.source === "rig" && !me.sim; // the scope of the radio always follows it
  });
  return [box, scale, h("div.row.apart", null, h("div.row", null, spans, mode, views, withTags, withOta, !invented && looks), h("span." + (invented ? "warn" : "quiet"), null, invented ? t("scDxS") : sdr.name))];
}

function stationZone() {
  try { new Intl.DateTimeFormat("en", { timeZone: me.station.timezone || undefined }); return me.station.timezone || undefined; }
  catch { return undefined; } // this browser does not know the zone
}

// The weather at the station, asked for again every ten minutes while a page is open.
let sky = null, skyNext = 0, skyOf = "";
function loadSky() {
  const place = me.login ? me.station.locator || "" : "";
  if (place !== skyOf) { sky = null; skyNext = 0; skyOf = place; }
  if (!place || Date.now() < skyNext || document.hidden) return;
  skyNext = Date.now() + 12e4; // after a failure
  api("GET", "local").then((got) => { if (skyOf !== place) return; if (got.now || !sky) sky = got; if (got.now) skyNext = Date.now() + 6e5; update(); }).catch(() => {});
}
function skyWindow() {
  if (document.querySelector("dialog.wxbox")) return;
  const win = weatherWindow({ h, g, t, lang, api, got: () => sky, home: () => coordinates(me.station.locator || ""), zone: stationZone(), miles: me.station.units === "mi", name: me.station.qth || me.station.locator });
  const box = h("dialog.panel.wxbox", { "aria-label": t("wtTitle"), onclose: () => box.remove() }, h("button.icon.wclose", { type: "button", title: t("wlClose"), "aria-label": t("wlClose"), onclick: () => box.close() }, "✕"), win.box);
  document.body.append(box);
  box.showModal();
  win.start();
}

let zoneTools = null; // the map of the time zones and what belongs to it, loaded when it is needed first
const zoneCode = async () => (zoneTools = zoneTools || await import("/static/timemap.js"));
async function zoneWindow() {
  const { timeMap } = await zoneCode();
  if (document.querySelector("dialog.tzbox")) return;
  const map = timeMap({ h, g, t, lang, zone: stationZone(), home: () => coordinates(me.station.locator || "") });
  const box = h("dialog.panel.tzbox", { "aria-label": t("tzMap"), onclose: () => box.remove() }, h("div.stack.close", null,
    h("div.row.apart", null, h("h2", null, t("tzMap")), h("button.icon", { type: "button", title: t("wlClose"), "aria-label": t("wlClose"), onclick: () => box.close() }, "✕")), map.box,
    h("p.quiet", null, `${wheelKey(lang)} + ${t("mWheel")}`)));
  document.body.append(box);
  box.showModal();
  map.start();
}

function side() {
  const utc = h("strong"), local = h("strong"), utcDay = h("div.quiet"), localDay = h("div.quiet");
  const day = { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" };
  const tick = () => {
    const now = new Date(), zone = stationZone();
    utc.textContent = now.toISOString().slice(11, 19);
    local.textContent = now.toLocaleTimeString("en-GB", { timeZone: zone, hourCycle: "h23" });
    utcDay.textContent = now.toLocaleDateString(lang, { ...day, timeZone: "UTC" });
    localDay.textContent = now.toLocaleDateString(lang, { ...day, timeZone: zone });
  };
  tick();
  clearInterval(ticker);
  ticker = setInterval(() => { tick(); loadSky(); update(); }, 1000);
  const open = () => zoneWindow().catch(() => {});
  loadSky();
  return h("aside", null, weatherBar({ h, g, t, lang, live: (f) => live.push(f), got: () => sky, home: () => coordinates(me.station.locator || ""), zone: stationZone, miles: () => me.station.units === "mi", open: skyWindow }), h("section.panel.clock", { "aria-label": `${t("clock")}, ${t("tzMap")}`, title: t("tzMap"), role: "button", tabindex: 0, onclick: open, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } } },
    h("div", null, h("div.quiet", null, "UTC"), utc, utcDay), h("div", null, h("div.quiet", null, t("localT")), local, localDay)),
    rotor.enabled && rotorPanel(), antenna.enabled && antennaPanel());
}

// -- rotator and antenna ----------------------------------------------------

/** A line under a panel: what went wrong with the last command. */
function panelNote(dev) {
  const note = h("p.error", { role: "status" });
  live.push(() => { note.textContent = messageOf === dev ? (dev === "antenna" ? message.replace(/ultrabeam/i, antenna.name) : message) : ""; note.hidden = !note.textContent; });
  return note;
}
const reasonOf = (device) => t(device.error === "silent" ? "o_silent" : device.error ? "r_" + device.error : "st_" + (device.status || "connecting"));
// Where the direction buttons point to: Europe, USA, Japan, Australia, South America, Africa, Caribbean, Southeast Asia (texts d0 to d7).
const PLACES = [["d6", 50, 10], ["d0", 39, -95], ["d1", 36, 138], ["d2", -30, 150], ["d3", -15, -55], ["d4", -5, 25], ["d5", 18, -70], ["d7", 10, 105]];
/** Six directions that make sense from here: not the own part of the world. */
function usualTargets(home) {
  if (!home) return [];
  const all = PLACES.map(([key, lat, lon]) => ({ name: t(key), ...path(home, { lat, lon }) }));
  const near = all.reduce((a, b) => (b.km < a.km ? b : a));
  return all.filter((x) => x !== near || near.km > 4500).slice(0, 6);
}
/** The buttons of the rotator panel: what the user has chosen, the usual ones for the rest. */
function targets(home) {
  const usual = usualTargets(home), own = me.targets || [], heading = ({ to }) => {
    const there = coordinates(to);
    return there ? home && path(home, there).heading : Number(to);
  };
  return Array.from({ length: 6 }, (_, i) => (own[i]?.name ? { name: own[i].name, heading: heading(own[i]) } : usual[i])).filter((x) => x && typeof x.heading === "number");
}

function rotorPanel() {
  const at = h("span.big"), info = h("span.quiet.turning", { role: "status" }), byHand = h("span.byhand", { role: "status" }), body = h("div.stack.close.turner"), off = h("p"), home = coordinates(me.station.locator || "");
  const where = (deg, radius) => [100 + radius * Math.sin(deg * Math.PI / 180), 100 - radius * Math.cos(deg * Math.PI / 180)].map((x) => x.toFixed(1));
  const line = (deg, from, to, attrs) => { const [x1, y1] = where(deg, from), [x2, y2] = where(deg, to); return g("line", { x1, y1, x2, y2, ...attrs }); };
  const MAP = 78, arc = (from, to, r) => { const [x1, y1] = where(from, r), [x2, y2] = where(to, r); return `M${x1} ${y1}A${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2} ${y2}`; };
  const lobes = g("g", {}), needle = g("g", {}), aim = g("g", {}), stop = g("g", {});
  const letters = [["cN", 0], ["cE", 90], ["cS", 180], ["cW", 270]].map(([key, deg]) => { const [x, y] = where(deg, 84.5); return g("text", { x, y, "text-anchor": "middle", "dominant-baseline": "central", class: "letter" }, t(key)); });
  const dial = g("svg", { viewBox: "0 0 200 200", class: "dial", role: "img", "aria-label": "Rotor" }, g("title", {}, t("rotN")), g("circle", { cx: 100, cy: 100, r: 98, class: "ring" }), g("circle", { cx: 100, cy: 100, r: MAP, class: "chart" }),
    // The world around the station; the thin circle is half the way to the other side.
    ...(home ? [g("g", { class: "lands", "aria-hidden": "true" }, ...landAround(home, 100, MAP).map((d) => g("path", { d, "fill-rule": "evenodd" }))), g("circle", { cx: 100, cy: 100, r: MAP / 2, class: "half" })] : []),
    ...Array.from({ length: 72 }, (_, i) => line(i * 5, i % 6 ? (i % 2 ? 95 : 93) : 91, 98, { class: i % 6 ? "mark" : "mark long" })),
    ...Array.from({ length: 12 }, (_, i) => i * 30).filter((deg) => deg % 90).map((deg) => { const [x, y] = where(deg, 84.5); return g("text", { x, y, "text-anchor": "middle", "dominant-baseline": "central", class: "degrees" }, String(deg)); }), stop, lobes, aim, needle, g("circle", { cx: 100, cy: 100, r: 3, class: "hub" }), ...letters);
  const lobe = (deg, faint) => { const half = rotor.beam / 2, [x1, y1] = where(deg - half, MAP), [x2, y2] = where(deg + half, MAP); return g("path", { d: `M100 100L${x1} ${y1}A${MAP} ${MAP} 0 ${rotor.beam > 180 ? 1 : 0} 1 ${x2} ${y2}Z`, class: faint ? "lobe faint" : "lobe" }); };
  const input = h("input.i", { type: "text", autocomplete: "off", autocapitalize: "characters", maxlength: 8 });
  const turn = (deg) => command({ dev: "rotor", cmd: "turn", value: deg });
  dial.addEventListener("click", (e) => {
    const box = dial.getBoundingClientRect(), x = e.clientX - box.left - box.width / 2, y = e.clientY - box.top - box.height / 2;
    if (Math.hypot(x, y) < box.width * 0.04 || Math.hypot(x, y) > box.width / 2) return; // the middle has no direction, the corners belong to others
    const deg = (Math.round(Math.atan2(x, -y) * 180 / Math.PI) + 360) % 360;
    input.value = "";
    turn(deg);
  });
  const go = () => {
    const text = input.value.trim().replace("°", "").replace(",", "."), there = coordinates(text), deg = Number(text);
    if (there && home) turn(path(home, there).heading);
    else if (text && deg >= 0 && deg <= 360) turn(Math.round(deg));
    else say(t(there ? "noLoc" : "rotBad"), "rotor");
  };
  // Like the road sign; it is only there when a position has been set.
  const park = h("button.park", { type: "button", hidden: true, onclick: () => turn(rotor.park) }, g("svg", { viewBox: "0 0 24 24", width: 40, height: 40, "aria-hidden": "true" },
    g("rect", { x: 1, y: 1, width: 22, height: 22, rx: 4, fill: "#1c5fc4", stroke: "#fff", "stroke-width": 1.5 }), g("path", { d: "M9 18.5V6h4.2a3.7 3.7 0 0 1 0 7.4H9", fill: "none", stroke: "#fff", "stroke-width": 2.8 })));
  const icon = (...parts) => g("svg", { viewBox: "0 0 24 24", width: 22, height: 22, fill: "none", stroke: "currentColor", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, ...parts);
  // One step below the lowest means: nobody has chosen anything yet, the controller decides.
  const slowest = () => rotor.speeds?.[0] ?? 1;
  const speed = knob({ name: "rotspeed", look: "mini", label: t("rotSpeed"), min: 0, max: () => rotor.speeds?.[1] ?? 4, step: 1, usable: () => rotor.status === "online" && !!rotor.speeds, text: (v) => (v < slowest() ? "–" : String(v)),
    read: () => rotor.speed ?? slowest() - 1, write: (value) => ({ dev: "rotor", cmd: "speed", value: Math.max(slowest(), Math.round(value)) }) });
  body.append(dial, byHand, h("div.row.apart.parkrow", null, speed, park),
    h("div.places", null, targets(home).map(({ name, heading }) => h("button.b", { type: "button", title: heading + "°", onclick: () => turn(heading) }, name))),
    h("form.go", { onsubmit: (e) => { e.preventDefault(); go(); } }, field(t("degLoc"), input),
      h("button.b.sign", { type: "submit", title: t("turn"), "aria-label": t("turn") }, icon(g("path", { d: "M20 12a8 8 0 1 1-2.6-5.9" }), g("path", { d: "M20.5 2.5v4.6h-4.6" }))),
      h("button.b.halt.sign", { type: "button", title: t("stop"), "aria-label": t("stop"), onclick: () => command({ dev: "rotor", cmd: "stop" }) }, icon(g("path", { d: "M8.3 2.8h7.4l5.5 5.5v7.4l-5.5 5.5H8.3l-5.5-5.5V8.3z" }), g("rect", { x: 9, y: 9, width: 6, height: 6, rx: 0.8, fill: "currentColor", stroke: "none" })))));
  let drawn = "";
  live.push(() => {
    const online = rotor.status === "online";
    speed.hidden = !rotor.speeds;
    body.classList.toggle("plain", !rotor.speeds);
    speed.slider.min = slowest() - 1;
    park.hidden = !online || typeof rotor.park !== "number";
    park.title = `${t("rotPark")}: ${rotor.park}°`;
    body.hidden = !online;
    off.hidden = online;
    if (!online) { off.textContent = reasonOf(rotor); at.textContent = info.textContent = byHand.textContent = ""; return; }
    at.textContent = rotor.az + "°";
    const to = rotor.target === null ? "" : `\u2192 ${rotor.target}°`;
    if (info.textContent !== to) { info.textContent = to; info.title = to && `${t("rotNow")} ${rotor.target}°`; }
    byHand.textContent = to || !rotor.hand ? "" : t("rotMan");
    // The UltraBeam can turn its direction round or radiate both ways, so the lobe is not always where the boom points.
    const beam = antenna.status === "online" ? antenna.dir : 0, key = [rotor.az, rotor.target, rotor.stop, rotor.overlap, rotor.over, rotor.beam, beam].join();
    if (key === drawn) return;
    drawn = key;
    lobes.replaceChildren(...(beam === 2 ? [lobe(rotor.az), lobe(rotor.az + 180)] : [lobe(rotor.az + (beam === 1 ? 180 : 0))]));
    needle.replaceChildren(line(rotor.az, 0, MAP, { class: "needle" }), line(rotor.az + 180, 0, 20, { class: "tail" }));
    aim.replaceChildren(...(rotor.target === null ? [] : [line(rotor.target, 0, 98, { class: "aim" })]));
    stop.replaceChildren(...(rotor.overlap ? [g("path", { d: arc(rotor.stop, rotor.stop + rotor.overlap, 96.5), class: rotor.over ? "over now" : "over" })] : []), line(rotor.stop, 89, 100, { class: "end" }));
  });
  return h("section.panel.tight.rotorbox", { "aria-label": "Rotor" }, h("div.row.apart.rothead", null, h("h2", null, "Rotor"), h("div.rotat", null, at, info)), off, body, panelNote("rotor"));
}

function antennaPanel() {
  const at = h("span.big.antfreq", { role: "status", "aria-label": t("antFreq"), title: t("antFreq") }), info = h("p"), off = h("p"), bar = h("div"), track = h("div.track", null, bar);
  bar.className = "fill";
  const send = (cmd, value) => command({ dev: "antenna", cmd, value });
  const sides = [["Normal", 0], ["180°", 1], ["Bi-Dir", 2], ["3/4 \u03bb", 3]].map(([name, value]) => {
    const b = h("button.b", { type: "button", onclick: () => send("dir", value) }, name);
    live.push(() => { press(b, antenna.khz > 0 && antenna.dir === value); b.disabled = !antenna.khz || !!rig.ptt || !!tx.lent; b.hidden = !antenna.dirs.includes(value); });
    return b;
  });
  const follow = h("input", { type: "checkbox", onchange: (e) => send("follow", e.target.checked) });
  const tune = h("button.b", { type: "button", onclick: () => send("tune") });
  // By hand, for example with ice on the elements; with "Offset" it stays for every frequency.
  const nudges = [-100, -50, -25, 25, 50, 100].map((by) => {
    const b = h("button.b.small", { type: "button", "aria-label": `${by} kHz`, onclick: () => send("nudge", by) }, (by > 0 ? "+" : "\u2212") + Math.abs(by));
    live.push(() => { b.disabled = !antenna.khz || !!rig.ptt || !!tx.lent; });
    return b;
  });
  const fixed = h("input", { type: "checkbox", onchange: (e) => send("offset", e.target.checked) }), much = h("strong");
  const retract = h("button.b", { type: "button", onclick: () => confirm(t("antAsk")) && send("retract") }, t("retract"));
  const body = h("div.stack.close", null, h("div.equal.sides", { role: "group", "aria-label": antenna.name }, sides), h("div.equal.nudges", { role: "group", "aria-label": "kHz" }, nudges), h("div.row.apart", { title: t("antOffN") }, h("label.row", null, fixed, "Offset"), much), track, info, h("div.row.apart", null, h("label.row", null, follow, t("follow")), h("div.row", null, tune, retract)));
  live.push(() => {
    const online = antenna.status === "online", khz = Math.round((sending().freq || 0) / 1000);
    body.hidden = !online;
    off.hidden = online;
    if (!online) { off.textContent = reasonOf(antenna); at.textContent = ""; return; }
    at.replaceChildren(antenna.khz ? (antenna.khz / 1000).toFixed(3) : "--.---", h("small", null, " MHz"));
    at.classList.toggle("moves", antenna.moving);
    const word = antenna.moving ? "moving" : antenna.khz ? antenna.note : "retracted";
    info.textContent = word ? t("a_" + word) + (antenna.moving && antenna.progress !== null ? ` (${antenna.progress} %)` : "") : "\u00a0";
    info.classList.toggle("warn", antenna.moving);
    track.hidden = !antenna.moving || antenna.progress === null;
    bar.style.width = (antenna.progress || 0) + "%";
    follow.checked = antenna.follow;
    fixed.checked = antenna.offset_on;
    much.textContent = antenna.offset_on ? `${antenna.offset > 0 ? "+" : antenna.offset < 0 ? "\u2212" : ""}${Math.abs(antenna.offset)} kHz` : "";
    const goal = Math.max(antenna.range[0], Math.min(antenna.range[1], khz + (antenna.offset_on ? antenna.offset : 0)));
    const fits = rig.status === "online" && khz >= antenna.range[0] && khz <= antenna.range[1];
    tune.hidden = !fits || antenna.moving || goal === antenna.khz;
    tune.disabled = !!rig.ptt || !!tx.lent;
    tune.textContent = `${t("antTune")} ${(goal / 1000).toFixed(3)}`;
    retract.disabled = !antenna.khz || !!rig.ptt || !!tx.lent;
  });
  return h("section.panel.tight", { "aria-label": antenna.name }, h("div.row.apart", null, h("h2", null, antenna.name), at), off, body, panelNote("antenna"));
}

const LOG_MODES = ["LSB", "USB", "CW", "AM", "FM", "RTTY", "FT8", "FT4", "FT2", "JT9", "JT65", "FST4", "Q65", "PSK31", "PSK63", "PSK125", "QPSK31", "QPSK63", "SSTV", "JS8", "FREEDV", "DMR", "C4FM", "DSTAR"];
const REFS = ["iota", "sota", "wwff", "pota", "bota", "tota"];
/** The radio's mode as the log knows it; DATA does not say which digital mode it is. */
const logMode = () => ({ CWR: "CW", RTTYR: "RTTY", AMN: "AM", FMN: "FM" }[rig.mode] || (LOG_MODES.includes(rig.mode) ? rig.mode : ""));

let regions = null; // making one takes long, the cluster needs hundreds of names
function countryName(c) {
  if (!c) return "";
  if (regions?.lang !== lang) regions = Object.assign(new Intl.DisplayNames([lang], { type: "region" }), { lang });
  return c.code ? regions.of(c.code) : c.name;
}

/** Great circle: distance in km and heading in degrees. */
function path(from, to) {
  const rad = Math.PI / 180, a = from.lat * rad, b = to.lat * rad, d = (to.lon - from.lon) * rad;
  const angle = Math.acos(Math.min(1, Math.max(-1, Math.sin(a) * Math.sin(b) + Math.cos(a) * Math.cos(b) * Math.cos(d))));
  const heading = Math.atan2(Math.sin(d) * Math.cos(b), Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(d)) / rad;
  return { km: angle * 6371, heading: (Math.round(heading) + 360) % 360 };
}

/** Under the waterfall: the form for the current QSO and beside or below it the latest QSOs. */
/** Pencil and red X of a QSO. In the logbook of a club station users correct their own QSOs, only administrators delete. */
function tools(q, after) {
  const common = logNow().id === "club" || logNow().other;
  return h("div.tools", null,
    (!common || me.admin || me.keeper || q.owner === me.user) && icon("edit", `${t("edit")}: ${q.call}`, () => editQso(q, after)),
    (!common || me.admin) && icon("del", `${t("del")}: ${q.call}`, async () => {
      if (!confirm(`${q.call}, ${q.time.slice(0, 16)} UTC\n${t("delQ")}`)) return;
      try { await api("DELETE", inLog("log/" + q.id)); } catch (err) { alert(fail(err.message)); }
      after();
    }));
}

function editQso(q, after) {
  const text = (key, attrs) => h("input.i", { value: q[key] || "", maxlength: 60, autocomplete: "off", spellcheck: "false", ...attrs });
  const f = { call: text("call", { required: true, maxlength: 20, autocapitalize: "characters" }), rst_sent: text("rst_sent", { maxlength: 6 }), rst_rcvd: text("rst_rcvd", { maxlength: 6 }),
    name: text("name"), qth: text("qth"), locator: text("locator", { maxlength: 8 }), comment: text("comment", { maxlength: 200 }) };
  for (const key of REFS.concat(q.ref ? "ref" : [])) f[key] = text(key);
  const day = h("input.i", { type: "date", required: true, value: q.time.slice(0, 10) }), clock = h("input.i", { type: "time", step: 1, required: true, value: q.time.slice(11, 19) });
  const was = q.submode || q.mode, modes = LOG_MODES.includes(was) ? LOG_MODES : [was, ...LOG_MODES];
  const mode = h("select.i", { required: true }, options(modes.map((m) => [m, m]), was));
  const khz = q.freq ? String(q.freq / 1000) : "", freq = h("input.i", { value: khz, inputmode: "decimal" });
  const band = h("select.i", null, options([...new Set(["", q.band, ...BANDS.map(([b]) => b)])].map((b) => [b, b]), q.band));
  // The frequency decides about the band; without one the band can be chosen.
  const follow = () => { const b = bandOf(Number(freq.value.replace(",", "."))); if (b) band.value = b; band.disabled = !!b; };
  freq.addEventListener("input", follow);
  follow();
  // What only the awards need.
  const a = { state: text("state", { maxlength: 8, autocapitalize: "characters" }), cnty: text("cnty"), dok: text("dok", { maxlength: 12, autocapitalize: "characters" }), cqz: text("cqz", { inputmode: "numeric", maxlength: 2 }), ituz: text("ituz", { inputmode: "numeric", maxlength: 2 }), sat: text("sat", { maxlength: 20, placeholder: "QO-100" }) };
  const proof = ["L", "C", "E", "Q"].map((c) => [c, h("input", { type: "checkbox", checked: (q.confirmed || "").includes(c) })]);
  const extra = h("details.awedit", { open: Object.keys(a).some((k) => q[k]) || !!q.confirmed }, h("summary", null, t("awFor")), h("div.fields", null, field(t("awState"), a.state), field("County / JCC", a.cnty), field("DOK", a.dok), field("CQ", a.cqz), field("ITU", a.ituz), field(t("awSat"), a.sat)),
    h("div.row", null, h("span", null, t("awConf") + ":"), proof.map(([c, box]) => h("label.row", null, box, proofs({ confirmed: c })))));
  const note = h("p.error.note", { role: "alert" });
  const sent = Object.values(q.uploads).some(([state]) => state === "ok");
  const box = h("dialog.panel", { "aria-label": t("edit"), onclose: () => box.remove() }, h("form.stack.close.log", { onsubmit: async (e) => {
    e.preventDefault();
    const now = { ...Object.fromEntries(Object.entries({ ...f, ...a }).map(([key, input]) => [key, input.value])), band: band.value, mode: mode.value,
      time: `${day.value} ${clock.value.length === 5 ? clock.value + ":00" : clock.value}`, freq: freq.value === khz ? q.freq : Math.round(Number(freq.value.replace(",", ".")) * 1000) || 0,
      confirmed: proof.filter(([, box]) => box.checked).map(([c]) => c).join(""), prop: a.sat.value.trim() ? "SAT" : q.prop === "SAT" ? "" : q.prop };
    try { await api("PUT", inLog("log/" + q.id), now); box.close(); after(); } catch (err) { note.textContent = fail(err.message); }
  } }, h("h2", null, `${t("edit")}: ${q.call}`),
  h("div.entry.first", null, field(t("callsign"), f.call), field(t("dateU"), day), field(t("timeU"), clock), field("Mode", mode), field(t("band"), band), field("kHz", freq),
    field("RST " + t("sentL"), f.rst_sent), field("RST " + t("rcvdL"), f.rst_rcvd)),
  h("div.entry.second", null, field(t("name"), f.name), field(t("place"), f.qth), field("Locator", f.locator), field(t("comment"), f.comment)),
  h("div.entry.third", null, REFS.map((key) => field(key.toUpperCase(), f[key])), f.ref && field("REF", f.ref)), extra,
  sent && h("p", null, t("editSent")), note,
  h("div.row", null, h("button.b.main", { type: "submit" }, t("save")), h("button.b", { type: "button", onclick: () => box.close() }, t("cancel")))));
  document.body.append(box);
  box.showModal();
}

function logPanels() {
  const note = h("p.note", { role: "status" }), about = h("p.about"), title = h("h2"), rows = h("tbody"), none = h("p", null, t("noneYet")), stop = h("p.error", { role: "alert", hidden: true });
  const text = (key, attrs) => h("input.i", { "data-key": key, value: draft[key] || "", maxlength: 60, autocomplete: "off", ...attrs, oninput: (e) => { draft[key] = e.target.value; } });
  const call = text("call", { required: true, maxlength: 20, autocapitalize: "characters", spellcheck: "false" });
  const f = { name: text("name"), qth: text("qth"), locator: text("locator", { maxlength: 8 }), comment: text("comment", { maxlength: 200 }) };
  const rst = { rst_sent: text("rst_sent", { maxlength: 6 }), rst_rcvd: text("rst_rcvd", { maxlength: 6 }) };
  const refs = REFS.map((key) => [key, text(key)]);
  const day = h("input.i", { readonly: true, tabindex: -1 }), clock = h("input.i", { readonly: true, tabindex: -1 });
  const freq = text("khz", { inputmode: "decimal" }), band = h("input.i", { readonly: true, tabindex: -1 });
  const mode = h("select.i", { required: true, onchange: () => { draft.mode = mode.value; } }, options([["", t("choose")], ...LOG_MODES.map((m) => [m, m])], draft.mode || ""));
  const link = (name, url) => h("a.b.small", { target: "_blank", rel: "noopener noreferrer" , "data-url": url }, name);
  const links = [link("QRZ.com", "https://www.qrz.com/db/"), link("HamQTH", "https://www.hamqth.com/")];
  const typed = () => call.value.trim().toUpperCase();
  let country = null, turn = 0, timer = 0, source = "";

  // Frequency, mode and report follow the radio until somebody types something else.
  live.push(() => {
    const now = new Date().toISOString(), online = rig.status === "online";
    day.value = now.slice(0, 10).split("-").reverse().join(".");
    clock.value = now.slice(11, 19);
    if (!draft.khz && document.activeElement !== freq) freq.value = online ? (sending().freq / 1000).toFixed(2) : "";
    if (!draft.mode) mode.value = tab === "rtty" ? "RTTY" : tab === "sstv" ? "SSTV" : tab === "freedv" ? "FREEDV" : tab === "js8" ? "JS8" : tab === "psk" && psk.mode ? psk.mode.replace(/^B/, "") : online ? logMode() : "";
    band.value = !draft.khz && online && !rig.split ? rig.band || "" : bandOf(Number(freq.value.replace(",", ".")));
    const usual = /^(CW|RTTY|Q?PSK\d+)$/.test(mode.value) ? "599" : ["FT8", "FT4", "FT2", "JT9", "JT65", "FST4", "Q65", "JS8"].includes(mode.value) ? "" : mode.value === "SSTV" ? "595" : "59";
    for (const key of Object.keys(rst)) if (draft[key] === undefined) rst[key].value = usual;
  });

  let heading = null;
  // Both ways around the earth.
  const turns = [["Short path", 0], ["Long path", 180]].map(([name, more]) => {
    const way = () => (heading + more) % 360, b = h("button.b", { type: "button", hidden: true, onclick: () => command({ dev: "rotor", cmd: "turn", value: way() }) });
    live.push(() => { b.hidden = !rotor.enabled; b.disabled = heading === null || rotor.status !== "online"; b.textContent = `${name} ${heading === null ? "–" : way() + "°"}`; b.title = heading === null ? "" : `${t("rotTo")} ${way()}°`; });
    return b;
  });
  // The time where the other station is; without a locator that of its country or call area.
  let zone = "", sure = false;
  const time = h("span");
  live.push(() => {
    time.hidden = !zone;
    if (!zone) return;
    const now = new Date(), day = (z) => now.toLocaleDateString("en-CA", { timeZone: z });
    time.textContent = `${sure ? "" : "≈ "}${t("hisTime")} ${now.toLocaleTimeString("en-GB", { timeZone: zone, hourCycle: "h23", hour: "2-digit", minute: "2-digit" })}${day(zone) === day(stationZone()) ? "" : ` (${now.toLocaleDateString(lang, { timeZone: zone, weekday: "short" })})`}`;
    time.title = `${zone}, ${zoneTools.utcName(zoneTools.ahead(zone, now))}`;
  });
  const order = () => read(call.value, rig.caps?.bands || [], bandOf);
  const describe = () => {
    heading = null;
    const wish = order();
    if (wish) { // not a callsign: see commands.js
      zone = "";
      for (const a of links) a.hidden = true;
      about.replaceChildren(h("strong.tag.land", null, wish.band || wish.mode || (wish.hz ? `${khzText(wish.hz)} kHz` : wish.word)), h("span", null, "Enter ↵"));
      update();
      return;
    }
    const name = typed(), home = coordinates(me.station.locator || ""), there = coordinates(f.locator.value.trim()), near = there || (country?.at ? { lat: country.at[0], lon: country.at[1] } : country);
    zone = "";
    sure = !!there;
    if (name.length > 2 && near && typeof near.lat === "number") {
      if (!zoneTools) zoneCode().then(describe, () => {});
      else { const z = zoneTools.zoneAt(near.lat, near.lon); if (zoneTools.ahead(z) !== null) zone = z; }
    }
    for (const a of links) { a.hidden = name.length < 3; a.href = a.dataset.url + encodeURIComponent(name); }
    const parts = [];
    if (country) parts.push(h("strong.tag.land", null, countryName(country)), h("span", null, `CQ ${country.cq}, ITU ${country.itu}`));
    else if (name.length > 2) parts.push(h("span", null, t("noC")));
    if (name.length > 2 && (country || there)) {
      if (home) {
        const way = path(home, near);
        heading = way.heading;
        const miles = me.station.units === "mi";
        parts.push(h("span", { title: there ? null : t("short") }, `${there ? "" : "≈ "}${way.heading}°, ${Math.round(miles ? way.km / 1.609344 : way.km).toLocaleString(lang)} ${miles ? "mi" : "km"}`));
      } else parts.push(h("span", null, t("noLoc")));
    }
    parts.push(time);
    if (source) parts.push(h("span", null, source));
    about.replaceChildren(...parts);
    update();
  };
  // The latest QSOs; while one of them is still being sent, look again.
  let again = 0;
  const fill = (log, base, search) => {
    none.hidden = log.rows.length > 0;
    rows.replaceChildren(...log.rows.map((q) => h("tr", null, h("td", null, q.time.slice(0, 16)), h("th", { scope: "row" }, q.call), h("td", null, q.name), h("td", null, q.band),
      h("td", null, q.submode || q.mode), h("td", null, q.rst_sent), h("td", null, q.rst_rcvd), h("td", null, REFS.concat("ref").map((k) => q[k]).filter(Boolean).join(", ")), h("td", null, q.comment), h("td", null, q.test ? h("span.tag.boss", null, "TEST") : h("div.row.sends", null, uploads(q, log.services, history), tools(q, history))))));
    stop.textContent = stoppedText(log.stopped);
    stop.hidden = !stop.textContent;
    clearTimeout(again);
    if (log.rows.some((q) => Object.values(q.uploads).some(([state]) => state === "wait"))) {
      const mine = turn;
      again = setTimeout(async () => {
        if (mine !== turn || !rows.isConnected) return;
        const log = await api("GET", inLog("log?limit=5" + (search ? "&call=" + encodeURIComponent(base) : ""))).catch(() => null);
        if (log && mine === turn) fill(log, base, search);
      }, 3000);
    }
  };
  const history = async () => {
    const name = order() ? "" : typed(), base = name.split("/").reduce((a, b) => (b.length > a.length ? b : a), ""), mine = ++turn, search = name.length > 2;
    try {
      const [info, log] = await Promise.all([name ? api("GET", inLog("call?call=" + encodeURIComponent(name))).catch(() => ({})) : {},
        api("GET", inLog("log?limit=5" + (search ? "&call=" + encodeURIComponent(base) : "")))]);
      if (mine !== turn) return; // a newer callsign is on its way
      country = info.country || null;
      source = "";
      // Fill in what an earlier QSO already told us, but never over something typed.
      for (const [key, value] of Object.entries(info.known || {})) if (!draft[key]) f[key].value = value;
      title.textContent = search ? `${t("withC")} ${base} (${log.total})` : t("lastQ");
      fill(log, base, search);
      describe();
      // A complete callsign: ask QRZ.com and HamQTH for what the own log does not know.
      if (!/\d[A-Z]{1,5}(\/|$)/.test(name) || Object.keys(f).slice(0, 3).every((key) => f[key].value)) return;
      await new Promise((done) => setTimeout(done, 350));
      if (mine !== turn) return;
      const more = await api("GET", "lookup?call=" + encodeURIComponent(name));
      if (mine !== turn) return;
      for (const [key, value] of Object.entries(more.found)) if (!f[key].value && !draft[key]) f[key].value = value;
      const [bad] = Object.entries(more.errors);
      source = more.sources.join(", ") || (bad ? `${SERVICES[bad[0]]}: ${t("s_" + bad[1])}` : "");
      describe();
    } catch { /* the page reconnects by itself */ }
  };
  call.addEventListener("input", () => { country = null; source = ""; turn++; describe(); clearTimeout(timer); timer = setTimeout(history, 250); });
  f.locator.addEventListener("input", describe);
  const clear = () => {
    draft = {};
    source = "";
    for (const input of [call, freq, ...Object.values(f), ...refs.map(([, i]) => i)]) input.value = "";
    country = null;
    update();
    describe();
    history();
    call.focus();
  };

  const obey = (wish) => {
    clear();
    const wrong = doOrder(wish);
    note.className = "note " + (wrong ? "error" : "good");
    note.textContent = wrong || (wish.word ? "" : wish.band || wish.mode || `${khzText(wish.hz)} kHz`);
    if (wish.word === "EASYRIG" && !testing) api("POST", "test", { on: true }).catch((err) => { note.className = "note error"; note.textContent = fail(err.message); });
  };
  call.addEventListener("keydown", (e) => { const wish = e.key === "Enter" && !e.isComposing && order(); if (wish) { e.preventDefault(); obey(wish); } });
  const form = h("form.panel.tight.log", { onsubmit: async (e) => {
    e.preventDefault();
    const wish = order();
    if (wish) { obey(wish); return; }
    const entry = { call: typed(), mode: mode.value, freq: Math.round(Number(freq.value.replace(",", ".")) * 1000) || 0 };
    for (const [key, input] of [...Object.entries(f), ...Object.entries(rst), ...refs]) entry[key] = input.value;
    if (rig.split && !draft.khz && sending() !== rig) entry.freq_rx = (rig.freq / 1e6).toFixed(6);
    try {
      await api("POST", inLog("log"), entry);
      lastLogged = { call: entry.call, khz: entry.freq / 1000, text: entry.mode };
      clear();
      note.className = "note good";
      note.textContent = `${t("logged")} ${entry.call}`;
    } catch (err) {
      note.className = "note error";
      note.textContent = fail(err.message);
    }
  }, onkeydown: (e) => {
    if (e.key !== "Escape") return;
    e.preventDefault();
    note.textContent = "";
    clear();
  } }, h("div.row.apart", null, h("div.row", null, tab === "station" && logSwap(), h("h2", null, t("log")), logPicker()), h("div.row.about-row", null, about, links)),
  h("div.entry.first", null, field(t("callsign"), call), field(t("dateU"), day), field(t("timeU"), clock), field("Mode", mode), field(t("band"), band), field("kHz", freq),
    field("RST " + t("sentL"), rst.rst_sent), field("RST " + t("rcvdL"), rst.rst_rcvd)),
  h("div.entry.second", null, field(t("name"), f.name), field(t("place"), f.qth), field("Locator", f.locator), field(t("comment"), f.comment)),
  h("div.entry.third", null, refs.map(([key, input]) => field(key.toUpperCase(), input))),
  h("div.row", null, h("button.b.main", { type: "submit" }, testing ? `${t("save")} (Test)` : t("save")), h("button.b", { type: "button", title: "ESC", onclick: () => { note.textContent = ""; clear(); } }, t("clear")), spotButton(() => (typed() || !lastLogged ? { call: typed(), khz: Number(freq.value.replace(",", ".")), text: mode.value } : lastLogged)), ...turns, note));

  title.textContent = t("lastQ");
  describe();
  history();
  const past = h("div.stack.close", null, stop, none, h("div.scroll", null, h("table.short", null, h("thead", null, h("tr", null,
    [t("time"), t("callsign"), t("name"), t("band"), "Mode", t("sent"), t("rcvd"), t("refs"), t("comment"), ""].map((x) => h("th", { scope: "col" }, x)))), rows))), flip = h("button.b.small", { type: "button", onclick: () => { store.set("lastq", past.hidden ? "" : "1"); shut(); } });
  const recent = h("section.panel.tight", null, h("div.row.apart", null, title, flip), past);
  const shut = () => { past.hidden = store.get("lastq") === "1"; recent.classList.toggle("grow", !past.hidden); flip.textContent = `${t(past.hidden ? "unfold" : "fold")} ${past.hidden ? "▾" : "▴"}`; flip.setAttribute("aria-expanded", String(!past.hidden)); };
  shut();
  return [form, recent];
}

const khzText = (hz) => (hz / 1000).toLocaleString(lang, { maximumFractionDigits: 3, useGrouping: false });
const orderKit = (more) => ({ h, t, api, fail, inLog, many: (n) => n.toLocaleString(lang), ...more });
/** Carries out what was typed into the callsign field. Returns what went wrong or "". */
function doOrder({ band, there, hz, mode, word }) {
  const kit = orderKit();
  if (word === "TEXT") showList(kit);
  else if (word === "SYNCALL") syncAll(kit);
  else if (word === "GETLOTW") getConfirmations(kit);
  else if (word === "ABOUT") open("about");
  else if (word === "SET") open("settings");
  else if (word === "MIC") mic.start();
  else if (word === "NOMIC") mic.stop();
  else if (word === "KONAMI") {
    if (!me.admin) return t("e_admin");
    konami(kit, () => { tab = "settings"; setting = "sys"; draw(); });
  }
  else if (word === "HELLO JOSHUA") import("/static/joshua.js").then((m) => m.greet(h, t));
  if (word) return "";
  if (rig.status !== "online" || rig.ptt) return t(rig.ptt ? "e_transmitting" : "e_offline");
  if (band) {
    if (!there) return t("cmdNo");
    const page = PAGE_OF[tab];
    command(page && page !== "phone" ? { dev: "place", cmd: page, band } : { cmd: "band", value: band });
    return "";
  }
  const usual = sideband(hz || rig.freq);
  if (mode) {
    const wanted = mode === "SSB" ? usual : mode;
    if (!rig.caps.modes.includes(wanted)) return t("cmdNo");
    command({ cmd: "mode", value: wanted, stay: true });
    return "";
  }
  if (bandOf(hz / 1000) && !rig.caps.bands.includes(bandOf(hz / 1000))) return t("cmdNo");
  spotAt = hz;
  spotPage = tab;
  command({ cmd: "freq", value: hz });
  // On another band the other sideband may be usual.
  if (["USB", "LSB"].includes(rig.mode) && rig.mode !== usual && bandOf(hz / 1000) !== rig.band) command({ cmd: "mode", value: usual, stay: true });
  return "";
}

let lastLogged = null; // to spot a station just after it went into the log
/** The window in which somebody announces a station himself. Nothing goes out before the button in it. */
function spotWindow(start) {
  const call = h("input.i", { value: start.call || "", maxlength: 15, required: true, autocapitalize: "characters", autocomplete: "off", spellcheck: "false" }), khz = h("input.i", { type: "text", inputmode: "decimal", required: true, value: start.khz ? Number(start.khz).toFixed(1).replace(".", lang === "en" ? "." : ",") : "" });
  const text = h("input.i", { maxlength: 30, value: start.text || "", autocomplete: "off" }), error = h("p.error.note", { role: "alert" }), go = h("button.b.main", { type: "submit" }, t("spSend"));
  const close = h("button.b", { type: "button", onclick: () => box.close() }, t("cancel"));
  const box = h("dialog.panel.spotbox", { "aria-label": t("spDo"), onclose: () => box.remove() }, h("form.stack.close", { onsubmit: async (e) => {
    e.preventDefault();
    go.disabled = true;
    error.className = "note";
    error.textContent = "…";
    try {
      const { result } = await api("POST", "spot", { call: call.value, khz: khz.value, text: text.value });
      error.className = "note " + (result === "seen" ? "good" : "warn");
      error.textContent = t("sp_" + result);
      close.textContent = t("hide");
    } catch (err) { error.className = "note error"; error.textContent = fail(err.message); go.disabled = false; }
  } }, h("h2", null, t("spDo")), h("p", null, t("spN"), " ", h("strong", null, cluster.as || "–")), h("div.two", null, field(t("callsign"), call), field("kHz", khz)), field(t("comment"), text), error, h("div.row", null, go, close)));
  document.body.append(box);
  box.showModal();
  (start.call ? text : call).focus();
}
/** The button for it, as long as there is a cluster. */
function spotButton(start, small = false) {
  const b = h("button.b" + (small ? ".small" : ""), { type: "button", onclick: () => spotWindow(start()) }, t("spDo"));
  live.push(() => { b.hidden = !cluster.enabled; b.disabled = cluster.status !== "online"; b.title = b.disabled ? t("e_dx_offline") : ""; });
  return b;
}

const BANDS = [["160 m", 1800, 2000], ["80 m", 3500, 4000], ["60 m", 5060, 5450], ["40 m", 7000, 7300], ["30 m", 10100, 10150], ["20 m", 14000, 14350], ["17 m", 18068, 18168],
  ["15 m", 21000, 21450], ["12 m", 24890, 24990], ["10 m", 28000, 29700], ["6 m", 50000, 54000], ["4 m", 70000, 71000], ["2 m", 144000, 148000], ["70 cm", 420000, 450000], ["23 cm", 1240000, 1300000]];
const bandOf = (khz) => (BANDS.find(([, low, high]) => khz >= low && khz <= high) || [""])[0];

// -- dx cluster ------------------------------------------------------------

let newSpots = null; // draws the table when new ones arrive
const CONTINENTS = ["EU", "NA", "SA", "AF", "AS", "OC", "AN"];
const DX_BANDS = BANDS.map(([name]) => name).filter((b) => !["4 m", "23 cm"].includes(b));
const dx = { bands: [], modes: [], without: [], by: [], to: [], text: "" };
const ota = { programs: [], bands: [], modes: [], conts: [], text: "" };
/** The filters of both pages: what is chosen now, and named ones. The server keeps them for each user. */
const filters = { dx: { now: dx, name: "", own: [], timer: 0 }, ota: { now: ota, name: "", own: [], timer: 0 } };
let filtersOf = null;
const sameFilter = (a, b) => Object.keys(a).every((key) => (key === "text" ? a.text === (b.text || "") : [...a[key]].sort().join() === [...(b[key] || [])].sort().join()));
const takeFilter = (kind, from = {}) => { const now = filters[kind].now; for (const key of Object.keys(now)) now[key] = key === "text" ? from.text || "" : [...(from[key] || [])]; };
const sendFilter = (kind) => { const { now, name, own } = filters[kind]; return api("PUT", "filters/" + kind, { now, name, own }); };
function keepFilter(kind) {
  const f = filters[kind], chosen = f.own.find((o) => o.name === f.name);
  if (chosen && !sameFilter(f.now, chosen)) f.name = "";
  f.bar?.show();
  clearTimeout(f.timer);
  f.timer = setTimeout(() => sendFilter(kind).catch(() => {}), 400);
}
async function loadFilters() {
  if (filtersOf === me.user) return;
  const user = filtersOf = me.user;
  let got;
  try { got = await api("GET", "filters"); } catch { filtersOf = null; return; }
  if (filtersOf !== user) return;
  for (const kind of Object.keys(filters)) {
    let now = got[kind].now;
    if (!now) try { now = JSON.parse(store.get(kind, "{}")); if (Object.keys(now).length) setTimeout(() => keepFilter(kind)); } catch { now = {}; } // before 0.48 the browser kept it
    store.set(kind, "{}");
    takeFilter(kind, now);
    Object.assign(filters[kind], { name: got[kind].name, own: got[kind].own });
  }
  if (tab === "cluster" || tab === "xota") draw();
}
/** Choose, save and delete named filters. */
function filterBar(kind) {
  const f = filters[kind], pick = h("select.i.slim", { "aria-label": t("fiNone"), onchange: () => { const o = f.own.find((x) => x.name === pick.value); if (!o) return; takeFilter(kind, o); f.name = o.name; keepFilter(kind); draw(); } });
  const name = h("input.i.slim", { maxlength: 30, required: true, placeholder: t("fiName"), "aria-label": t("fiName"), autocomplete: "off" }), note = h("span.error", { role: "alert" });
  const save = h("button.b.small", { type: "button", onclick: () => { form.hidden = false; save.hidden = true; name.value = f.last || ""; name.focus(); name.select(); } }, t("fiSave"));
  const shut = () => { form.hidden = true; save.hidden = false; note.textContent = ""; };
  const form = h("form.row.filtername", { hidden: true, onkeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); shut(); } }, onsubmit: async (e) => {
    e.preventDefault();
    const called = name.value.trim().replace(/\s+/g, " "), before = { name: f.name, own: f.own };
    if (!called) return;
    f.own = [...f.own.filter((o) => o.name.toLowerCase() !== called.toLowerCase()), { ...structuredClone(f.now), name: called }].sort((a, b) => a.name.localeCompare(b.name, lang));
    f.name = f.last = called;
    if (f.own.length > 30) { Object.assign(f, before); note.textContent = t("fiMany"); return; }
    clearTimeout(f.timer);
    try { await sendFilter(kind); shut(); } catch (err) { Object.assign(f, before); note.textContent = fail(err.message); }
    bar.show();
  } }, name, h("button.b.small.main", { type: "submit" }, t("save")), h("button.b.small", { type: "button", onclick: shut }, t("cancel")), note);
  const drop = icon("del", t("del"), () => { if (!confirm(`${f.name}: ${t("stDelQ")}`)) return; f.own = f.own.filter((o) => o.name !== f.name); f.name = f.last = ""; keepFilter(kind); });
  const bar = f.bar = { box: h("div.row.filterbar", null, pick, drop, save, form), show: () => {
    if (f.name) f.last = f.name;
    pick.hidden = !f.own.length;
    drop.hidden = !f.name;
    pick.replaceChildren(...options([["", t("fiNone")], ...f.own.map((o) => [o.name, o.name])], f.name));
  } };
  bar.show();
  return bar.box;
}
const keepDx = () => keepFilter("dx");
const dxKind = (s) => (["CW", "PHONE"].includes(s.mode) ? s.mode : "DIGI");
function wantedSpot(s) {
  const one = (list, value) => !list.length || list.includes(value);
  return one(dx.bands, s.band) && one(dx.modes, dxKind(s)) && !dx.without.includes(s.mode) && one(dx.by, s.by) && one(dx.to, s.to) &&
    (!dx.text || `${s.call} ${s.de} ${s.country} ${s.code ? countryName({ code: s.code }) : ""} ${s.text}`.toLowerCase().includes(dx.text.toLowerCase()));
}
/** The mode for a spot, as far as the radio has it. */
function spotMode(s) {
  const side = s.khz < 10000 && s.band !== "60 m" ? "LSB" : "USB";
  const want = s.mode === "CW" ? ["CW"] : ["PHONE", "SSB"].includes(s.mode) ? [s.band === "10 m" && s.khz > 29500 ? "FM" : side] : ["AM", "FM"].includes(s.mode) ? [s.mode] : s.mode === "RTTY" ? ["RTTY", "PKTLSB"] : ["PKTUSB", "USB"];
  return want.find((m) => rig.caps?.modes.includes(m));
}
const spotKhz = (s) => s.khz.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false });
/** Tune to a spot and prepare the log entry. */
function takeSpot(s, more, note) {
  if (me.desk) { note.textContent = t("e_desk"); return; }
  if (rig.status !== "online" || rig.ptt) { say(t(rig.ptt ? "e_transmitting" : "e_offline")); return; }
  const said = () => { note.textContent = `${[s.call, ...Object.entries(more).map(([key, refs]) => `${key.toUpperCase()} ${refs}`)].join(", ")}, ${spotKhz(s)} kHz: ${t("dxTaken")}`; };
  if (only) {
    handOver(s, more, said, () => {
      tuneTo(s);
      api("PUT", "draft/qso", { page: pageId, data: draft = { call: s.call, ...more } }).catch(() => {});
      said();
      note.textContent += `. ${t("popMain")}`;
    });
    return;
  }
  tuneTo(s);
  draft = { call: s.call, ...more };
  said();
}
function tuneTo(s) {
  spotAt = Math.round(s.khz * 1000);
  spotPage = s.mode === "CW" ? "cw" : ["PHONE", "SSB", "AM", "FM"].includes(s.mode) ? "station" : s.mode === "RTTY" ? "rtty" : /^FT/.test(s.mode) || DIGI[s.mode] === "digital" ? "digital" : s.mode === "JS8" ? "js8" : DIGI[s.mode] === "wspr" ? "wspr" : /PSK/.test(s.mode) ? "psk" : s.mode === "SSTV" ? "sstv" : "";
  spotDigi = { digital: DIGI[s.mode] ? s.mode : "FT8", js8: "JS8", wspr: s.mode, psk: "PSK", rtty: "RTTY" }[spotPage] || "";
  command({ cmd: "freq", value: spotAt });
  const mode = spotMode(s);
  if (mode && mode !== rig.mode) command({ cmd: "mode", value: mode, stay: true });
}
/** Change to the page for the mode of a spot that has just been taken. */
function goSpot(s) {
  if (only || !spotPage || rig.status !== "online" || rig.ptt) return;
  if (spotPage === "digital" && DIGI[s.mode] && ft.mode !== s.mode) ftDo("kind", s.mode);
  command({ dev: "place", cmd: PAGE_OF[spotPage], stay: true });
  tab = spotPage;
  if (inDigi()) store.set("digi", spotDigi);
  draw();
}
const lens = (call) => h("a.lens", { href: "https://www.qrz.com/db/" + encodeURIComponent(call), target: "_blank", rel: "noopener noreferrer", title: "QRZ.com: " + call, "aria-label": "QRZ.com: " + call, onclick: (e) => e.stopPropagation() },
  g("svg", { viewBox: "0 0 24 24", width: 15, height: 15, fill: "none", stroke: "currentColor", "stroke-width": 2.4, "stroke-linecap": "round", "aria-hidden": "true" }, g("circle", { cx: 10, cy: 10, r: 6.5 }), g("path", { d: "M15 15l6 6" })));
/** Buttons of which any number can be on; none means everything. */
const chipRow = (label, list, chosen, changed) => h("div.chips", { role: "group", "aria-label": label }, h("span.quiet", null, label), h("div.row", null, list.map(([value, name]) => {
  const b = h("button.b.small", { type: "button", "aria-pressed": String(chosen.includes(value)), onclick: () => {
    const at = chosen.indexOf(value);
    if (at < 0) chosen.push(value); else chosen.splice(at, 1);
    press(b, at < 0);
    changed();
  } }, name);
  return b;
})));

// -- portable stations -------------------------------------------------------

// Each program shows what it knows about a reference. Only for bunkers there is no page of their own, just the list.
const REF_PAGE = {
  bota: () => "https://wwbota.net/list/", pota: (ref) => "https://pota.app/#/park/" + ref, sota: (ref) => "https://www.sotadata.org.uk/en/summit/" + ref,
  tota: (ref) => "https://wwtota.com/seznam/karta_rozhledny.php?ref=" + ref, wwff: (ref) => "https://wwff.co/directory/?showRef=" + ref,
};
const PROGRAMS = ["bota", "pota", "sota", "tota", "wwff"], OTA_MODES = ["CW", "SSB", "FM", "FT8", "FT4", "DIGI"];
function xotaPage() {
  let list = [], down = [], cluster = true, loaded = false, known = null, fresh = new Set();
  const rows = h("tbody"), info = h("p"), hint = h("p.quiet"), note = h("p.note.good", { role: "status" }), count = h("span.quiet");
  const id = (s) => `${s.program} ${s.call} ${s.refs[0]}`;
  const kind = (s) => (OTA_MODES.includes(s.mode) ? s.mode : s.mode === "AM" ? "SSB" : "DIGI");
  const wanted = (s) => {
    const one = (chosen, value) => !chosen.length || chosen.includes(value);
    return one(ota.programs, s.program) && one(ota.bands, s.band) && one(ota.modes, kind(s)) && one(ota.conts, s.cont) &&
      (!ota.text || `${s.call} ${s.refs.join(" ")} ${s.name} ${s.country} ${s.code ? countryName({ code: s.code }) : ""} ${s.text}`.toLowerCase().includes(ota.text.toLowerCase()));
  };
  const take = (s) => {
    takeSpot(s, otaRefs(s, list), note);
    goSpot(s);
  };
  const row = (s) => h("tr.pick" + (fresh.has(id(s)) ? ".fresh" : "") + (inBook(s) ? ".logged" : ""), { title: (inBook(s) ? t("dxLog") + ". " : "") + t("oTake"), onclick: () => take(s) },
    h("td", null, new Date(s.time * 1000).toISOString().slice(11, 16)), h("td", null, h("span.badge.prog." + s.program, null, s.program.toUpperCase())),
    h("td.place", null, h("strong", null, s.refs.flatMap((ref, i) => [i && ", ", h("a.reflink", { href: REF_PAGE[s.program](ref), target: "_blank", rel: "noopener noreferrer", title: t("oInfo"), onclick: (e) => e.stopPropagation() }, ref)]).filter(Boolean)), s.name && h("div.quiet", null, s.name)),
    h("td", null, h("button.freqtag", { type: "button", onclick: (e) => { e.stopPropagation(); take(s); } }, spotKhz(s))), h("td", null, s.mode),
    h("td", null, h("span.call", null, lens(s.call), h("strong", null, s.call), logTick(s.call, s.band, s.mode))),
    h("td", null, h("span.nation", null, s.flag && h("img.flag", { src: `/static/flags/${s.flag}.svg`, alt: "", loading: "lazy", width: 28, height: 21 }), s.code ? countryName(s) : s.country)), h("td.remark", null, s.text));
  const show = () => {
    reset.hidden = !(ota.programs.length || ota.bands.length || ota.modes.length || ota.conts.length || ota.text);
    const found = list.filter(wanted);
    rows.replaceChildren(...found.slice(0, 300).map(row));
    count.textContent = loaded ? `${found.length} / ${list.length}` : "";
    info.textContent = !loaded ? t("wxLoad") : !list.length ? t("oNone") : !found.length ? t("dxNoMatch") : "";
    info.hidden = !info.textContent;
    hint.textContent = [down.length && `${t("oDown")} ${down.map((p) => p.toUpperCase()).join(", ")}.`, (!ota.programs.length || ota.programs.includes("sota")) && t(cluster ? "oSota" : "oSotaOff")].filter(Boolean).join(" ");
  };
  const load = async () => {
    try {
      const got = await api("GET", "xota"), ids = got.spots.map(id);
      fresh = new Set(known ? ids.filter((x) => !known.has(x)) : []);
      known = new Set(ids);
      ({ spots: list, down, cluster } = got);
      loaded = true;
    } catch { down = PROGRAMS.filter((p) => p !== "sota"); loaded = true; }
    if (rows.isConnected) show();
  };
  setTimeout(load);
  const marks = async () => { await loadWorked(); if (rows.isConnected) show(); };
  bookNews = marks;
  marks();
  const timer = setInterval(() => { if (!rows.isConnected) clearInterval(timer); else if (!document.hidden) load(); }, 60000);
  const search = h("input.i", { type: "search", value: ota.text, placeholder: t("dxSearch"), "aria-label": t("dxSearch"), oninput: () => { ota.text = search.value.trim(); changed(); } });
  const same = (values) => values.map((x) => [x, x]), changed = () => { keepFilter("ota"); show(); };
  const chosen = h("div.filters", null, chipRow(t("oActivity"), PROGRAMS.map((p) => [p, p.toUpperCase()]), ota.programs, changed),
    h("div.beside", null, chipRow(t("band"), same(DX_BANDS), ota.bands, changed), chipRow("Mode", same(OTA_MODES), ota.modes, changed)), chipRow(t("oWhere"), same(CONTINENTS), ota.conts, changed));
  const reset = h("button.b.small", { type: "button", onclick: () => { takeFilter("ota"); keepFilter("ota"); draw(); } }, t("dxReset"));
  show();
  const link = (name, url) => h("a", { href: url, target: "_blank", rel: "noreferrer" }, name);
  return [h("main", null, rigPanel(), h("section.panel.tight.grow", null, h("div.row.apart", null, h("div.row", null, h("h2", null, "xOTA"), count, reset), search), filterBar("ota"), chosen, note, info,
    h("div.scroll", null, h("table.dx.ota", null, h("thead", null, h("tr", null, ["UTC", "", t("ref"), "kHz", "Mode", t("callsign"), t("ctry"), t("comment")].map((x) => h("th", { scope: "col" }, x)))), rows)),
    hint, h("p.quiet.sources", null, t("wxSrc"), " ", link("WWBOTA", "https://wwbota.org/"), ", ", link("POTA", "https://pota.app/"), ", ", link("TOTA", "https://wwtota.com/"), ", ", link("WWFF", "https://wwff.co/")))), side()];
}

// -- map of the spots --------------------------------------------------------

/** What a spot would bring: a new country, a new band or mode of it, or nothing. */
function spotValue(s) {
  const have = worked.places[s.country];
  const missing = have ? [s.band, dxKind(s)].filter((x) => x && !have.includes(x)) : [];
  return { rank: !have ? "new" : missing.length ? "part" : "have", missing, logged: inBook(s) };
}
const RANKS = ["have", "part", "new"], MAP_AGE = 3600;

function spotMap(take) {
  // open: the stations of the point whose card is open. Zooming in divides the points down to single stations.
  let open = [], drawn = "", lands = new Map(), points = [];
  const known = new Map(), slots = new Map();
  const opened = () => { for (const id of open) { const point = points.find((p) => p.ids.includes(id)); if (point) return point; } return null; };
  const pick = (key) => { const point = points.find((p) => p.key === key); open = point && opened() !== point ? point.ids : []; details(); };
  const { box, svg, dots, card, view, arrange, sky, look } = worldMap({ h, g }, t("mMap"), () => coordinates(me.station.locator || ""), (dot) => pick(dot.dataset.key));
  const close = () => { open = []; details(); };
  const line = (s) => {
    const { rank, missing, logged } = spotValue(s), mode = spotMode(s);
    const said = [`DE ${s.de}`, s.text].filter(Boolean).join(": ");
    return h("div.spotline", null, h("div.row.apart", null, h("span.call", null, lens(s.call), h("strong", null, s.call), logTick(s.call, s.band, s.mode)), h("strong", null, `${spotKhz(s)} kHz`)),
      h("div", null, [s.band, s.mode, new Date(s.time * 1000).toISOString().slice(11, 16) + " UTC"].filter(Boolean).join(", ")),
      h("div.quiet.said", { title: said }, said),
      h("div.act", null, h("div.rank." + rank, null, rank === "part" ? `${t("ftNew")}: ${missing.join(", ")}` : t(rank === "new" ? "mNew" : "mHave")),
      h("button.b.small.main", { type: "button", title: t("dxTake"), onclick: () => take(s) }, t("mGo"), h("span.where", null, `: ${spotKhz(s)} kHz${mode ? ", " + modeName(mode) : ""}`))));
  };
  const details = () => {
    const point = opened(), list = point?.list || [], first = list[0], now = point ? list.map((s) => s.id).join() : "";
    if (now === drawn) return;
    drawn = now;
    card.hidden = !first;
    for (const el of dots.children) el.classList.toggle("open", !!point && el.dataset.key === point.key);
    if (!first) { open = []; return; }
    open = point.ids;
    card.setAttribute("aria-label", first.code ? countryName(first) : first.country);
    card.replaceChildren(h("div.row.apart", null, h("strong.nation", null, first.flag && h("img.flag", { src: `/static/flags/${first.flag}.svg`, alt: "", width: 28, height: 21 }), first.code ? countryName(first) : first.country),
      h("button.b.small", { type: "button", "aria-label": t("hide"), title: `${t("hide")} (ESC)`, onclick: close }, "×")), h("div.spotlines", null, list.slice(0, 24).map(line)));
    // Beside the point, on the side with more room.
    // With many spots it gets wider before it gets longer.
    const room = box.clientWidth - 16, many = list.length > 2, high = Math.max(1, Math.floor((box.clientHeight - 80) / (many ? 98 : 146)));
    const columns = Math.max(1, Math.min(Math.floor((room - 24) / 224), Math.ceil(Math.min(list.length, 24) / high))), wide = Math.min(room, columns === 1 ? 290 : columns * 229 + 24);
    card.classList.toggle("compact", many);
    card.style.setProperty("--columns", columns);
    const left = Math.min(100, Math.max(0, (point.x - view.x) / view.w * 100)), top = (point.y - view.y) / view.w / 0.44 * 100;
    const at = left / 100 * box.clientWidth, x = left < 50 ? at + 20 : at - 20 - wide;
    Object.assign(card.style, { width: wide + "px", left: Math.min(room + 8 - wide, Math.max(8, x)) + "px", top: many || top < 50 ? "8px" : "", bottom: many || top < 50 ? "" : "8px" });
  };
  const show = (found) => {
    if (!worked.places) return 0; // before the log is known everything would look new
    const from = Date.now() / 1000 - MAP_AGE;
    lands = new Map();
    for (const s of found) if (s.time >= from && typeof s.lat === "number") lands.set(s.country, [...(lands.get(s.country) || []), s]);
    for (const list of lands.values()) list.sort((a, b) => worth(b) - worth(a) || b.time - a.time);
    paint();
    if (view.w < 999) where();
    return lands.size;
  };
  const worth = (s) => { const { rank, logged } = spotValue(s); return logged ? -1 : RANKS.indexOf(rank); };
  /** The logbook may know where stations are. */
  const where = async () => {
    const calls = [...new Set([...lands.values()].flat().map((s) => s.call))].filter((c) => !known.has(c)).slice(0, 400);
    if (!calls.length) return;
    for (const call of calls) known.set(call, null);
    const got = await api("GET", inLog("worked/grids?calls=" + calls.map(encodeURIComponent).join())).catch(() => null);
    if (!got) { for (const call of calls) known.delete(call); return; }
    for (const [call, at] of Object.entries(got)) known.set(call, at);
    if (Object.keys(got).length && box.isConnected) paint();
  };
  /** Where a station is drawn. Several at the same place stand around it, and each keeps its place while the map is open. */
  const seat = (s) => {
    const own = known.get(s.call), at = s.at?.[2] === "grid" ? s.at : own || s.at || [s.lat, s.lon], base = `${at[0].toFixed(2)},${at[1].toFixed(2)}`;
    if (!slots.has(base)) slots.set(base, []);
    const taken = slots.get(base), i = taken.includes(s.call) ? taken.indexOf(s.call) : taken.push(s.call) - 1, r = 1.5 * Math.sqrt(i);
    return { x: mapX(at[1]) + r * Math.cos(2.39996 * i), y: mapY(at[0]) + r * Math.sin(2.39996 * i), sure: s.at?.[2] === "grid" || !!own };
  };
  /** The points for this zoom: one for each country, or those stations together that would cover each other. */
  const group = () => {
    const all = [];
    for (const [land, list] of lands) {
      if (view.w > 999) { all.push({ key: land, ids: [...new Set(list.map((s) => `${land}|${s.call}`))], list, x: mapX(list[0].lon), y: mapY(list[0].lat), sure: true }); continue; }
      const stations = new Map(), here = [];
      for (const s of list) stations.set(s.call, [...(stations.get(s.call) || []), s]);
      for (const [call, spots] of stations) {
        const at = seat(spots.find((s) => s.at?.[2] === "grid") || spots[0]), id = `${land}|${call}`, near = here.find((p) => Math.hypot(p.x - at.x, p.y - at.y) < 13 * view.w / 1000);
        if (!near) { here.push({ key: id, ids: [id], list: spots, x: at.x, y: at.y, sure: at.sure, call }); continue; }
        near.ids.push(id);
        near.list = near.list.concat(spots);
        near.call = "";
      }
      for (const p of here) p.list.sort((a, b) => worth(b) - worth(a) || b.time - a.time);
      all.push(...here);
    }
    return all.sort((a, b) => worth(a.list[0]) - worth(b.list[0]));
  };
  const paint = () => {
    points = group();
    const focus = document.activeElement?.closest?.(".dot")?.dataset.key, now = opened();
    dots.replaceChildren(...points.map((point) => {
      const { key, ids, list, x, y, call, sure } = point, s = list[0], done = list.every(inBook), rank = done ? "logged" : spotValue(s).rank, single = view.w > 999 ? list.length === 1 : ids.length === 1;
      const name = `${s.code ? countryName(s) : s.country}: ${s.call}, ${spotKhz(s)} kHz, ${s.mode}${list.length > 1 ? ` (+${list.length - 1})` : ""}${done ? `\n${t("dxLog")}` : ""}${call && !sure ? `\n${t("mAbout")}` : ""}`;
      const dot = g("g", { class: `dot ${rank}${point === now ? " open" : ""}${call && !sure ? " about" : ""}`, "data-key": key, tabindex: 0, role: "button", "aria-label": name }, g("title", {}, name),
        g("circle", { r: single && !done ? 5.5 : 7.5, class: "spot" }));
      dot.at = [x, y];
      if (done) dot.append(g("path", { d: "M-3.200.300L-1 2.600L3.300-2.300", class: "check" }));
      else if (!single) dot.append(g("text", { y: 3.2, class: "many" }, String(Math.min(view.w > 999 ? list.length : ids.length, 99))));
      if (rank === "new" || call) dot.append(g("text", { x: x > 900 ? -10 : 10, y: 4, class: "who", "text-anchor": x > 900 ? "end" : "start" }, s.call));
      dot.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(key); } });
      return dot;
    }));
    arrange();
    if (focus) [...dots.children].find((el) => el.dataset.key === focus)?.focus({ preventScroll: true });
    about.hidden = view.w > 999;
    details();
  };
  const about = h("span.quiet", { hidden: true }, h("i.about"), t("mAbout"));
  view.resized = () => { if (lands.size) { paint(); if (view.w < 999) where(); } };
  const escape = (e) => {
    if (!svg.isConnected) document.removeEventListener("keydown", escape);
    else if (e.key === "Escape" && open.length && !e.defaultPrevented) { e.preventDefault(); const key = opened()?.key; close(); [...dots.children].find((el) => el.dataset.key === key)?.focus({ preventScroll: true }); }
  };
  setTimeout(() => document.addEventListener("keydown", escape));
  sky();
  look();
  const legend = h("div.row.maplegend", null, [["new", "mNew"], ["part", "mPart"], ["have", "mHave"], ["logged", "dxLog"]].map(([rank, key]) => h("span", null, h("i." + rank, null, rank === "logged" ? "✓" : ""), t(key))), about, h("span.quiet", null, t("mAge")), h("span.quiet", null, `${wheelKey(lang)} + ${t("mWheel")}`));
  return { box: h("div", null, box, legend), show, sky };
}

function clusterPage() {
  let map = null;
  const rows = h("tbody"), info = h("p"), note = h("p.note.good", { role: "status" }), status = h("span.quiet"), count = h("span.badge");
  const take = (s) => takeSpot(s, {}, note);
  const row = (s, fresh) => h("tr" + (fresh ? ".fresh" : "") + (inBook(s) ? ".logged" : ""), { title: inBook(s) ? t("dxLog") : null },
    h("td", null, h("span.call", null, lens(s.de), s.de)),
    h("td", null, h("button.freqtag", { type: "button", title: t("dxTake"), onclick: () => take(s) }, spotKhz(s))),
    h("td", null, h("span.call", null, lens(s.call), h("strong", null, s.call), logTick(s.call, s.band, s.mode))),
    h("td", null, s.flag && h("img.flag", { src: `/static/flags/${s.flag}.svg`, alt: "", loading: "lazy", width: 28, height: 21 })),
    h("td", null, s.code ? countryName(s) : s.country), h("td", null, s.mode), h("td.remark", null, s.text), h("td", null, new Date(s.time * 1000).toISOString().slice(11, 16)));
  const show = () => {
    const oldest = Date.now() / 1000 - cluster.age * 60, young = spots.filter((s) => s.time >= oldest), found = young.filter(wantedSpot), top = found.slice(0, 200);
    const shown = map ? map.show(found) : found.length;
    if (!map) rows.replaceChildren(...top.map((s) => row(s, newest && s.id > newest)));
    if (spots.length) newest = Math.max(...spots.map((s) => s.id));
    info.textContent = !young.length ? t("dxNone") : map && !worked.places ? t("wxLoad") : !shown ? t("dxNoMatch") : "";
    info.hidden = !info.textContent;
    const active = [dx.bands, dx.modes, dx.without, dx.by, dx.to].filter((x) => x.length).length;
    count.textContent = active || "";
    count.hidden = !active;
    reset.hidden = !active && !dx.text;
  };
  const chips = (label, list, chosen) => chipRow(label, list, chosen, () => { keepDx(); show(); });
  const same = (list) => list.map((x) => [x, x]);
  const lands = CONTINENTS.map((c) => [c, c]);
  const search = h("input.i", { type: "search", value: dx.text, placeholder: t("dxSearch"), "aria-label": t("dxSearch"), oninput: () => { dx.text = search.value.trim(); keepDx(); show(); } });
  const chosen = h("div.filters", { hidden: store.get("dxopen") !== "1" }, h("div.beside", null, chips(t("band"), same(DX_BANDS), dx.bands), chips("Mode", same(["CW", "PHONE", "DIGI"]), dx.modes), chips(t("dxWithout"), same(["FT8", "FT4"]), dx.without)),
    h("div.beside.even", null, chips(t("dxBy"), lands, dx.by), chips(t("dxTo"), lands, dx.to)));
  const reset = h("button.b.small", { type: "button", onclick: () => { takeFilter("dx"); keepDx(); draw(); } }, t("dxReset"));
  const funnel = h("button.b.funnel", { type: "button", title: t("dxFilter"), "aria-label": t("dxFilter"), "aria-expanded": String(!chosen.hidden), onclick: () => {
    chosen.hidden = !chosen.hidden;
    funnel.setAttribute("aria-expanded", String(!chosen.hidden));
    store.set("dxopen", chosen.hidden ? "" : "1");
  } }, g("svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: "currentColor", "aria-hidden": "true" }, g("path", { d: "M3 4h18l-7 8.500V20l-4-2v-5.500z" })), count);
  const table = h("div.scroll", null, h("table.dx", null, h("thead", null, h("tr", null, ["DE", "kHz", "DX", "", t("ctry"), "Mode", t("comment"), "UTC"].map((x) => h("th", { scope: "col" }, x)))), rows));
  const place = h("div"), list = h("button.b.small", { type: "button", onclick: () => choose("") }, t("mList")), chart = h("button.b.small", { type: "button", onclick: () => choose("map") }, t("mMap"));
  const refresh = async () => { await loadWorked(); if (place.isConnected) { map?.sky(); show(); } };
  const choose = (kind) => {
    store.set("dxview", kind);
    map = kind === "map" ? spotMap(take) : null;
    press(list, !map);
    press(chart, !!map);
    place.replaceChildren(map ? map.box : table);
    show();
    refresh();
  };
  bookNews = refresh;
  live.push(() => { status.textContent = `${cluster.name || ""} ${t("st_" + (cluster.status || "connecting"))}${cluster.error ? ". " + t("e_" + cluster.error) : ""}`; });
  newSpots = show;
  newest = 0;
  worked.places = null; // another log may have been chosen
  setTimeout(() => choose(store.get("dxview") === "map" ? "map" : ""));
  const timer = setInterval(() => { if (!place.isConnected) clearInterval(timer); else if (!document.hidden) { if (map) refresh(); else show(); } }, 60000);
  if (cluster.enabled) api("GET", "spots").then((all) => { spots = all; show(); }).catch(() => {});
  const body = !cluster.enabled ? h("section.panel.grow", null, h("h1", null, "DX-CLUSTER"), h("p", null, t("dxOff")), me.admin && h("div", null, h("button.b.main", { type: "button", onclick: () => { tab = "settings"; setting = "dx"; draw(); } }, t("settings"))))
    : h("section.panel.tight.grow", null, h("div.row.apart", null, h("div.row", null, funnel, reset, h("h2", null, "DX-Cluster"), h("div.row.two", { role: "group" }, list, chart), spotButton(() => ({ call: draft.call || "", khz: rig.status === "online" ? sending().freq / 1000 : 0, text: rig.status === "online" ? logMode() : "" }), true), status), search), filterBar("dx"), chosen, note, info, place);
  return [h("main", null, rigPanel(), body), side()];
}

// -- FT8, FT4, FT2 -----------------------------------------------------------

const slotNow = () => ft.slot || 15; // seconds of a period
let sstvRows = null, rttyText = null, pskText = null, pskNews = null, js8News = null;
let ftLines = [], ftNew = null, ftFrom = 0, worked = { countries: new Set(), calls: new Set(), places: null, days: {} };
/** Has exactly this been worked: the same callsign on the same day (UTC) and band, for a portable station also at the same reference? */
const inBook = (s) => { const refs = worked.days[`${s.call} ${new Date(s.time * 1000).toISOString().slice(0, 10)} ${s.band}`]; return !!refs && (!s.program || s.refs.every((ref) => refs.includes(`${s.program} ${ref.toUpperCase()}`))); };
const ftDo = (cmd, value) => command({ dev: "ft", cmd, value, log: logNow().id });
const digits = (ms) => new Date(ms).toISOString().slice(11, 19).replaceAll(":", "");
const loadWorked = async () => {
  try { const got = await api("GET", inLog("worked")); worked = { countries: new Set(got.countries), calls: new Set(got.calls), places: got.places, days: got.days || {} }; } catch { /* only the marks are missing */ }
};

// A tick beside every callsign that is in the log: full for this band and mode, pale for only one of them. In the digital modes
// only the mode counts (strict): who was worked by voice or in CW is new there, and pale means another band.
const inLogBefore = new Map();
let askNext = new Set(), askTimer = 0;
const family = (mode) => (["SSB", "USB", "LSB", "AM", "FM", "PHONE"].includes(mode) ? "PHONE" : mode);
function fillTicks() {
  for (const el of document.querySelectorAll(".wtick")) {
    const have = inLogBefore.get(el.dataset.call) || [], mode = family(el.dataset.mode), like = (kind) => mode === family(kind) || mode === "DIGI" && !["CW", "PHONE"].includes(family(kind));
    const both = have.some(([band, kind]) => band === el.dataset.band && like(kind)), one = have.some(([band, kind]) => band === el.dataset.band && !el.dataset.strict || like(kind));
    el.textContent = one ? "✓" : "";
    el.classList.toggle("pale", !both);
    el.title = one ? `${t("wkd")}: ${have.map((x) => x.join(" ")).join(", ")}` : "";
  }
}
const askTicks = async () => {
  askTimer = 0;
  const calls = [...askNext].slice(0, 300);
  for (const call of calls) askNext.delete(call);
  if (calls.length) {
    const got = await api("GET", inLog("worked/calls?calls=" + calls.map(encodeURIComponent).join())).catch(() => null);
    if (got) for (const call of calls) inLogBefore.set(call, got[call] || []);
  }
  if (askNext.size) askTimer = setTimeout(askTicks); else fillTicks();
};
const tickSoon = () => { askTimer ||= setTimeout(askTicks, 30); };
function logTick(call, band, mode, strict = false) {
  if (!call) return null;
  if (!inLogBefore.has(call)) askNext.add(call);
  tickSoon();
  return h("span.wtick", { "data-call": call, "data-band": band || "", "data-mode": mode || "", "data-strict": strict && "1" });
}
/** Something has changed in the log, or it is another one. */
function ticksAgain() {
  inLogBefore.clear();
  for (const el of document.querySelectorAll(".wtick")) askNext.add(el.dataset.call);
  tickSoon();
}

/** Auto-Level finds the level for sending for FT8 and PSK, not for RTTY. */
const autoPossible = (kind) => !!kind && !!rig.caps?.meters?.includes("ALC");
const txLevel = (kind) => (autoPossible(kind) && ft.level_auto ? ft.levels?.[`${rig.band} ${kind}`] ?? 0.03 : ft.gain);

const DEEP = -40, WINDOW = 12; // dB: the lowest level for sending, and how much of it the slider shows at once
let tooStrong = false; // the ALC of the radio moves although hardly anything is sent
/** How strongly the radio itself amplifies the sound from USB. Too much of it cannot be made good here. */
function rearKnob() {
  const data = () => !!rig.rear && !!rig.mode?.startsWith("PKT"), rearHold = hold("rear"), rearText = h("strong");
  const rear = h("input", { type: "range", min: 0, max: 100, step: 1, "aria-label": "RPORT GAIN", oninput: () => { tooStrong = false; rearText.textContent = rear.value; rearHold.send(() => ({ cmd: "rear", value: Number(rear.value) })); } });
  const row = h("div.knob", null, h("div", null, h("span", null, "RPORT GAIN ", h("span.quiet", null, "(Transceiver)")), rearText), rear);
  live.push(() => { row.hidden = !data(); if (data() && !rearHold.active()) { rear.value = rig.rear.gain; rearText.textContent = rig.rear.gain; } });
  return row;
}
/** Both levels, below the UltraBeam: for FT8 and RTTY. */
function levelPanel(listening, sending, kind) {
  const soft = ["psk", "sstv", "freedv", "js8", "wspr"].includes(kind);
  const heard = h("div"), alc = h("div"), alcText = h("strong"), rxText = h("strong");
  // The level for sending goes in decibels: every step then moves the ALC by the same amount, also far down where it matters.
  const decibel = (gain) => Math.max(DEEP, 20 * Math.log10(gain || 1e-9)), dbText = h("span.quiet"), figure = () => { dbText.textContent = `${Number(volume.value).toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} dB`; };
  const slide = (key, min, max, step) => { const wanted = hold("ft" + key), s = h("input", { type: "range", min, max, step, "aria-label": t(key === "gain" ? "ftTxL" : "ftSlotRx"), oninput: () => {
    if (key === "gain" && ft.level_auto && autoPossible(kind)) { // whoever takes it himself wants to do it himself, from the level where it is now
      ft.gain = 10 ** (s.value / 20);
      ftDo("gain", ft.gain);
      ft.level_auto = false;
      ftDo("level_auto", false);
      update();
    }
    wanted.send(() => ({ dev: "ft", cmd: key, value: key === "gain" ? 10 ** (s.value / 20) : Number(s.value), log: logNow().id }));
    if (key === "gain") figure();
  } }); live.push(() => {
    if (!wanted.active() && ft[key] !== null) { const now = key === "gain" ? decibel(txLevel(kind)) : ft[key]; if (key === "gain") around(s, now); s.value = now; }
    if (key === "gain") figure();
  }); return s; };
  // The ALC of some radios goes from nothing to a quarter within one decibel. So the slider only shows the part around
  // the present level, and moves on when it is let go near one of its ends.
  let held = false;
  const ends = h("div.scale", { "aria-hidden": true }, h("span"), h("span"));
  const around = (s, now) => {
    const low = Number(s.min), high = Number(s.max), near = 1.5;
    if (held || s.dataset.from && (now >= low + near || low <= DEEP) && (now <= high - near || high >= 0)) return;
    const from = Math.round(Math.max(DEEP, Math.min(-WINDOW, now - WINDOW / 2)));
    s.dataset.from = from;
    s.min = from;
    s.max = from + WINDOW;
    [from, from + WINDOW].forEach((v, i) => { ends.children[i].textContent = `${v} dB`.replace("-", "−"); });
  };
  const capture = slide("capture", 0, 100, 1), volume = slide("gain", DEEP, 0, 0.1);
  volume.addEventListener("pointerdown", () => { held = true; });
  for (const done of ["pointerup", "pointercancel", "blur"]) volume.addEventListener(done, () => { held = false; });
  const nudge = (by) => { const now = Number(volume.value) + by; around(volume, now); volume.value = now; volume.dispatchEvent(new Event("input", { bubbles: true })); };
  volume.dataset.fine = "1";
  const less = h("button.b.small", { type: "button", title: "−0.1 dB", "aria-label": "−0.1 dB", onclick: () => nudge(-0.1) }, "−"), louder = h("button.b.small", { type: "button", title: "+0.1 dB", "aria-label": "+0.1 dB", onclick: () => nudge(0.1) }, "+");
  const note = h("p.hint", { role: "status" });
  const auto = h("input", { type: "checkbox", onchange: () => { if (!auto.checked) ftDo("gain", txLevel(kind)); ftDo("level_auto", auto.checked); } }), autoRow = h("label.row.autolevel", null, auto, "Auto-Level");
  live.push(() => { autoRow.hidden = !autoPossible(kind); auto.checked = !!ft.level_auto; });
  const data = () => !!rig.rear && !!rig.mode?.startsWith("PKT"), rearRow = rearKnob();
  live.push(() => {
    const loud = soft && sending() && rig.meters?.ALC > 0.1;
    if (sending() && rig.meters?.ALC !== undefined) {
      if (rig.meters.ALC <= 0.05) tooStrong = false;
      else if (Number(volume.value) <= -28) tooStrong = true;
    }
    const wrong = data() && !rig.rear.usb;
    if (wrong || tooStrong) { note.textContent = t(wrong ? "lvMic" : "lvRear"); note.className = "hint warn"; } else {
    note.textContent = t(loud ? "tkAlc" : ft.level_auto && autoPossible(kind) ? "ftAutoN" : "ftLvlN");
    note.className = loud ? "hint warn" : "hint"; }
    capture.hidden = ft.capture === null;
    const db = listening() ? receiver.peak : -100, a = (rig.meters?.ALC || 0) * 100;
    heard.style.width = Math.max(0, Math.min(100, (db + 60) / 0.6)) + "%";
    heard.style.background = db > -3 ? "var(--bad)" : "var(--good)";
    rxText.textContent = listening() ? Math.round(db) + " dB" : "";
    alc.style.width = Math.min(100, a) + "%";
    alc.style.background = a > 10 ? "var(--bad)" : "var(--good)";
    alcText.textContent = sending() ? `ALC ${Math.round(a)} %` : "";
  });
  return h("section.panel.tight", null, h("h2", null, t("ftLevels")), h("div.knob", null, h("div", null, h("span", null, t("ftSlotRx")), rxText), capture, h("div.track", null, heard)),
    h("div.knob", null, h("div", null, h("span", null, t("ftTxL"), " ", dbText), alcText), h("div.finely", null, less, h("div.fineslide", null, volume, ends), louder), h("div.track", null, alc)), autoRow, rearRow, note);
}

function digitalPage() {
  if (ft.possible === false) return [h("main", null, rigPanel(), h("section.panel.grow", null, h("div", null, digiPick()), h("h1", null, "FT8/4/2"), h("p", null, t("e_ft_none")))), side()];
  const note = h("p.error.note", { role: "status" });
  live.push(() => { note.textContent = messageOf === "ft" && message ? message : ft.note ? fail(ft.note) : Math.abs(ft.late ?? 0) >= 1 ? t("ftClock") : ""; });

  // Working a DXpedition. Only in FT8.
  const roles = h("div.row.roles", { role: "group", "aria-label": "Fox / Hound" }, [["normal", t("fhNormal")], ["hound", "Hound"], ["super", "SuperHound"], ["fox", "Fox"]].map(([value, name]) => {
    const b = h("button.b", { type: "button", title: value === "super" && !ft.super ? t("e_ft_super") : null, onclick: () => ftDo("role", value) }, name);
    live.push(() => { press(b, ft.role === value); b.disabled = value === "super" && !ft.super; });
    return b;
  }));
  live.push(() => { roles.hidden = ft.mode !== "FT8"; });
  // FST4 and Q65 come with periods of different length, Q65 also with its tones more or less far apart.
  const lengths = h("select.i.digilen", { "aria-label": t("ftPeriod"), title: t("ftPeriod"), onchange: () => { lengths.blur(); choose(); } }), spread = h("select.i.digilen", { "aria-label": t("ftSpread"), title: t("ftSpread"), onchange: () => { spread.blur(); choose(); } });
  const parts = (kind) => [parseInt(kind, 10), kind.replace(/^\d+/, "")];
  const choose = () => { // not every length has all the others
    const fits = (ft.kinds || []).map(parts).filter(([n]) => n === Number(lengths.value)).map(([, sub]) => sub), sub = fits.includes(spread.value) ? spread.value : fits.at(-1) || "";
    ftDo("length", lengths.value + sub);
  };
  let kindsOf = "";
  live.push(() => {
    const all = (ft.kinds || []).map(parts), now = parts(ft.kind || ""), key = `${ft.mode} ${ft.kind}`;
    lengths.hidden = !all.length;
    spread.hidden = !now[1];
    lengths.disabled = spread.disabled = !!(rig.ptt || tx.on);
    if (!all.length || key === kindsOf) return;
    kindsOf = key;
    lengths.replaceChildren(...options([...new Set(all.map(([n]) => n))].map((n) => [n, n + " s"]), now[0]));
    spread.replaceChildren(...options(all.filter(([n]) => n === now[0]).map(([, sub]) => [sub, sub]), now[1]));
  });
  const hunting = () => ft.mode === "FT8" && ["hound", "super"].includes(ft.role), isFox = () => ft.mode === "FT8" && ft.role === "fox";
  const zone = (name, low, high) => { const z = h("div.foxzone." + name.toLowerCase(), null, h("b", null, name)); live.push(() => { const [a, b] = ft.role === "super" ? (name === "FOX" ? [750, 2262] : [0, 0]) : [low, high]; z.hidden = !hunting() && !isFox() || a === b; z.style.left = (a - LOW) / (HIGH - LOW) * 100 + "%"; z.style.width = (b - a) / (HIGH - LOW) * 100 + "%"; }); return z; };
  const steps = h("div.steps"), signed = h("p.signed"), stepNow = () => (ft.ask && !ft.enabled ? 4 : ft.sending && ft.next === 3 ? 3 : ft.next === 3 ? 2 : ft.enabled ? 1 : 0);
  live.push(() => {
    steps.hidden = !hunting();
    signed.hidden = !hunting() || !ft.sign;
    if (ft.sign) { signed.textContent = `${ft.sign.call}: ${t("fhSign_" + ft.sign.word)}`; signed.className = "signed " + ({ good: "good", bad: "error" }[ft.sign.word] || "quiet"); }
    if (steps.hidden) return;
    const at = stepNow(), names = [t("fhCall"), t("fhAnswer"), t(ft.role === "super" ? "fhReport" : "fhReportF"), t("fhDone")];
    steps.replaceChildren(...names.map((name, i) => h("span" + (i + 1 < at || at === 4 ? ".done" : i + 1 === at ? ".now" : ""), null, `${i + 1 < at || at === 4 ? "✓" : i + 1 === at ? "●" : "○"} ${name}`)));
  });
  const what = h("span.quiet"), past = h("div"), seconds = h("strong.seconds");
  const canvas = h("canvas", { width: 1120, height: 120, role: "img", "aria-label": t("wf") }), hint = h("p"), marks = [["Rx", "rx_hz"], ["Tx", "tx_hz"]].map(([name, key]) => {
    const m = h("div.mark.of" + name, null, name);
    live.push(() => {
      const fox = isFox();
      m.hidden = fox && name === "Rx";
      m.style.left = ((fox ? 300 : ft[key]) - LOW) / (HIGH - LOW) * 100 + "%";
      m.style.width = (fox ? 60 * (ft.fox_set.slots - 1) + 50 : ft.wide || 50) / (HIGH - LOW) * 100 + "%";
    });
    return m;
  });
  live.push(() => { hint.hidden = !!ft.on; hint.textContent = t("ftOff"); });
  const fall = new Fall(canvas, slotNow);
  receiver.tap = (block) => { if (ft.on) fall.feed(block); };
  const box = h("div.ftfall", { title: t("ftHz"), onclick: (e) => {
    if (isFox()) return; // his place is fixed
    const r = box.getBoundingClientRect(), hz = Math.round(LOW + (e.clientX - r.left) / r.width * (HIGH - LOW));
    if (!e.shiftKey) ftDo("rx_hz", hz);
    if (e.shiftKey || !ft.hold) ftDo("tx_hz", hz);
  } }, canvas, zone("FOX", 200, 1000), zone("HOUNDS", 1000, 3000), marks, hint);
  const timer = setInterval(() => {
    if (!past.isConnected) { clearInterval(timer); return; }
    const slot = slotNow(), now = Date.now() / 1000 % slot;
    past.style.width = now / slot * 100 + "%";
    past.style.background = ft.sending || ft.tune ? "var(--bad)" : ft.on ? "var(--good)" : "var(--quiet)";
    seconds.textContent = `${Math.floor(now)} / ${slot.toLocaleString(lang)} s`;
    what.textContent = ft.sending ? `${t("txOn")}: ${ft.sending}` : ft.tune ? t("ftTune") : t("ftSlotRx");
  }, 100);

  // Both windows.
  const onlyCq = h("input", { type: "checkbox", checked: store.get("ftcq") === "1", onchange: () => { store.set("ftcq", onlyCq.checked ? "1" : ""); fill(); } });
  const table = (land) => { const body = h("tbody"); return { body, view: h("div.lines", null, h("table.ft", null, h("thead", null, h("tr", null, h("th", null, "UTC"), h("th.n", null, "dB"), h("th.n", null, "DT"), h("th.n", null, "Hz"), h("th", null, t("ftMsg")), land && h("th", null, t("ctry")))), body)) }; };
  const all = table(true), mine = table(false);
  const row = (l, land) => {
    const known = l.de && worked.calls.has(`${l.de} ${l.band} ${l.mode}`), fresh = l.country && !worked.countries.has(l.country);
    const pick = () => ftDo("pick", l.id);
    return h("tr" + (l.tx ? ".sent" : l.me ? ".me" : l.kind === "cq" ? ".cq" : "") + (known ? ".known" : ""), { tabindex: l.tx || !l.de ? null : 0, ondblclick: pick, onkeydown: (e) => { if (e.key === "Enter") pick(); } },
      h("td", null, digits(l.time)), h("td.n", null, l.tx ? "TX" : (l.db > 0 ? "+" : "") + l.db), h("td.n", null, l.dt === null ? "" : l.dt.toFixed(1)), h("td.n", null, l.hz), h("td", null, withTick(l)),
      land && h("td.land", null, fresh && [h("span.badge", null, t("ftNew")), " "], l.code ? countryName(l) : l.country));
  };
  const withTick = (l) => { const i = l.tx || !l.de ? -1 : l.text.indexOf(l.de); return i < 0 ? l.text : [l.text.slice(0, i + l.de.length), logTick(l.de, l.band, l.mode, true), l.text.slice(i + l.de.length)]; };
  const ours = (l) => l.tx || l.me || Math.abs(l.hz - ft.rx_hz) <= 10 || (ft.his && (l.de === ft.his || l.to === ft.his));
  const add = (lines) => {
    for (const [win, wanted, land] of [[all, (l) => !l.tx && (!onlyCq.checked || l.kind === "cq" || l.me), true], [mine, ours, false]]) {
      const down = win.view.scrollHeight - win.view.scrollTop - win.view.clientHeight < 40;
      for (const l of lines.filter((l) => l.id > ftFrom && wanted(l))) {
        if (win.time !== l.time && land && win.time) win.body.append(h("tr.line", null, h("td", { colspan: 6 }, [digits(l.time), l.band].filter(Boolean).join(", "))));
        win.time = l.time;
        win.body.append(row(l, land));
      }
      while (win.body.childElementCount > 300) win.body.firstChild.remove();
      if (down) win.view.scrollTop = win.view.scrollHeight;
    }
  };
  const fill = () => { for (const win of [all, mine]) { win.body.replaceChildren(); win.time = 0; } add(ftLines); for (const win of [all, mine]) win.view.scrollTop = win.view.scrollHeight; };
  ftNew = add;
  Promise.all([api("GET", "lines"), loadWorked()]).then(([lines]) => { ftLines = lines; if (all.body.isConnected) fill(); }).catch(() => {});
  const title = h("h2"), wait = h("p.waiting", { role: "status" });
  live.push(() => {
    title.textContent = hunting() && ft.his ? `Fox: ${ft.his}, ${ft.rx_hz} Hz` : `${t("ftRx")} ${ft.rx_hz} Hz`;
    wait.textContent = ft.enabled && ft.his && !ft.sending && ft.next < 6 ? `${t("ftWait")} ${ft.his} …` : ft.robot === "answer" && !ft.enabled ? t("ftRobWait") : "";
  });

  // The buttons in between.
  const button = (label, act, look = "") => h("button.b" + look, { type: "button", onclick: act }, label);
  const armed = () => !!ft.enabled || !!ft.robot && ft.robot !== "off"; // the automatic operation may be waiting for somebody
  const go = button(t("ftTx"), () => ftDo("enable", !armed())), halt = button(t("txHalt"), () => ftDo("halt"), ".halt"), tune = button(t("ftTune"), () => ftDo("tune", !ft.tune));
  const clear = button(t("ftClear"), () => { ftFrom = ftLines.at(-1)?.id || 0; fill(); }), logIt = button(t("log"), () => ftDo("log", true)), cqKey = button(t("ftCall"), () => ftDo("cq"));
  cqKey.classList.add("cqkey");
  live.push(() => { press(go, armed()); press(tune, !!ft.tune); press(cqKey, !!ft.enabled && ft.next === 6 && ft.robot !== "answer"); });
  const alarm = h("div.alarm", { role: "alert" }), reason = h("p");
  alarm.append(reason, button(t("txAck"), () => command({ dev: "tx", cmd: "ack" }), ".main"));
  live.push(() => { alarm.hidden = !tx.stop; if (tx.stop) reason.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr.toLocaleString(lang, { maximumFractionDigits: 1 })}` : ""); });

  const hound = h("p.quiet");
  live.push(() => { hound.hidden = !hunting() && !isFox(); hound.textContent = t(isFox() ? "fxHint" : "fhHint"); });

  // Being the Fox: who calls, and who is being worked.
  const foxSet = (what) => ftDo("fox", what);
  const callers = h("tbody"), working = h("tbody"), callTitle = h("h2"), rate = h("strong");
  const orderPick = h("select.i", { onchange: () => foxSet({ order: orderPick.value }) }, options([["random", t("fxRandom")], ["db", t("fxDb")], ["distance", t("fxDist")], ["call", t("callsign")]], ""));
  const maxDb = h("input.i", { type: "number", min: -30, max: 30, step: 1, onchange: () => foxSet({ max_db: Number(maxDb.value) }) });
  const slots = h("select.i", { onchange: () => foxSet({ slots: Number(slots.value) }) }, options([1, 2, 3, 4, 5].map((n) => [String(n), String(n)]), ""));
  const foxAuto = h("input", { type: "checkbox", onchange: () => foxSet({ auto: foxAuto.checked }) });
  let foxSeen = "";
  live.push(() => {
    if (!isFox() || !ft.fox) return;
    const set = ft.fox_set, now = JSON.stringify([ft.fox, set.slots, worked.countries.size, lang]);
    for (const [box, value] of [[orderPick, set.order], [maxDb, set.max_db], [slots, set.slots]]) if (document.activeElement !== box) box.value = value;
    foxAuto.checked = set.auto;
    if (now === foxSeen) return;
    foxSeen = now;
    callTitle.textContent = `${t("fxCallers")} (${ft.fox.calling})`;
    rate.textContent = `QSOs: ${ft.fox.count}, QSOs/h: ${ft.fox.rate}`;
    const miles = me.station.units === "mi", had = callers.contains(document.activeElement) ? document.activeElement.dataset.call : "";
    callers.replaceChildren(...ft.fox.callers.map((c) => {
      const pick = () => ftDo("fox_want", c.call), fresh = c.country && !worked.countries.has(c.country);
      return h("tr" + (c.wanted ? ".me" : c.done ? ".known" : ".cq"), { tabindex: 0, "data-call": c.call, ondblclick: pick, onkeydown: (e) => { if (e.key === "Enter") pick(); } },
        h("td", null, h("strong", null, c.call)), h("td.n", null, (c.db > 0 ? "+" : "") + c.db), h("td.n", null, c.hz), h("td", null, c.grid), h("td.land", null, fresh && [h("span.badge", null, t("ftNew")), " "], c.code ? countryName(c) : c.country),
        h("td.n", null, c.km === null ? "" : Math.round(miles ? c.km / 1.609344 : c.km).toLocaleString(lang)));
    }));
    if (had) [...callers.children].find((r) => r.dataset.call === had)?.focus();
    working.replaceChildren(...Array.from({ length: Math.max(set.slots, ft.fox.work.length) }, (_, i) => {
      const w = ft.fox.work[i];
      return h("tr" + (w?.stage === "rr73" ? ".me" : ""), null, h("td", null, i + 1), h("td", null, h("strong", null, w?.call || "")), h("td", null, w?.sent || ""), h("td", null, w ? (w.got ? "R" + w.got : "…") : ""),
        h("td", null, !w ? t("fxFree") : w.stage === "rr73" ? "RR73" : `${t("ftReport")}${w.tries > 1 ? `, ${w.tries} ×` : ""}`),
        h("td", null, w && w.stage !== "rr73" ? h("button.x", { type: "button", title: t("fxDrop"), "aria-label": `${t("fxDrop")}: ${w.call}`, onclick: () => ftDo("fox_drop", w.call) }, "×") : ""));
    }));
  });
  const heads = (...names) => h("thead", null, h("tr", null, names.map((n) => h(n?.right ? "th.n" : "th", null, n?.right || n || ""))));
  const foxPair = h("div.pair", null,
    h("section.panel.tight.foxside", null, callTitle, h("div.lines", null, h("table.ft", null, heads(t("callsign"), { right: "dB" }, { right: "Hz" }, "Locator", t("ctry"), { right: me.station.units === "mi" ? "mi" : "km" }), callers)),
      h("div.row.foxset", null, field(t("fxOrder"), orderPick), field(t("fxMax"), maxDb), h("label.row", null, foxAuto, t("fxAuto")))),
    h("section.panel.tight.foxside", null, h("div.row.apart", null, h("h2", null, t("fxWork")), rate), h("div.lines", null, h("table.ft", null, heads(t("fxSlot"), t("callsign"), t("sent"), t("rcvd"), t("fxState"), ""), working)),
      h("div.row.foxset", null, field(t("fxSlots"), slots))));
  let moved = 0;
  const awake = () => { if (isFox() && ft.enabled && Date.now() - moved > 20000) { moved = Date.now(); ftDo("awake"); } }; // somebody is here

  // The station we work.
  const input = (key, attrs = {}) => {
    const i = h("input.i", { autocomplete: "off", spellcheck: "false", ...attrs, onchange: () => ftDo(key, i.value.trim()), onkeydown: (e) => { if (e.key === "Enter") i.blur(); } });
    live.push(() => { if (document.activeElement !== i) i.value = ft[key] ?? ""; });
    return i;
  };
  const number = (key, min, max) => input(key, { type: "number", min, max, step: 1 });
  const slotPick = h("select.i", { onchange: () => ftDo("even", slotPick.value === "1") });
  live.push(() => {
    const s = slotNow(), by = s >= 60 ? 60 : 1, name = (n) => [n * s, n * s + 2 * s].map((x) => (x / by).toLocaleString(lang)).join(" / ") + (by > 1 ? " min" : " s");
    if (slotPick.dataset.mode !== ft.mode + s) { slotPick.dataset.mode = ft.mode + s; slotPick.replaceChildren(...options([["1", `1. (${name(0)})`], ["2", `2. (${name(1)})`]], "")); }
    if (document.activeElement !== slotPick) slotPick.value = ft.even ? "1" : "2";
  });
  const tick = (key) => { const c = h("input", { type: "checkbox", onchange: () => ftDo(key, c.checked) }); live.push(() => { c.checked = !!ft[key]; }); return h("label.row", null, c, t("ft_" + key)); };
  // Fully automatic: to the left it answers those who call CQ, to the right it calls CQ.
  const robotAt = [["answer", t("ftRobA")], ["off", t("ntOff")], ["cq", t("ftCall")]];
  const robotKeys = robotAt.map(([value, name]) => h("button", { type: "button", onclick: () => { robotSeen = Date.now(); if (ft.robot !== value) ftDo("robot", value); } }, name));
  const robotTrack = h("div.three", { role: "group", "aria-label": t("ftRob") }, h("i"), robotKeys), robotNote = h("span.warn", { role: "status" }), robot = h("div.knob.robot", null, h("span", null, t("ftRob")), robotTrack, robotNote);
  live.push(() => {
    robot.hidden = ft.role !== "normal";
    robot.title = t("ftRobN").replace("6", Math.round((ft.watch || 360) / 60));
    const at = Math.max(0, robotAt.findIndex(([value]) => value === (ft.robot || "off"))), on = robotAt[at][0] !== "off";
    robotTrack.style.setProperty("--at", at);
    robotTrack.classList.toggle("on", on);
    robotKeys.forEach((b, i) => press(b, i === at));
    const left = Math.max(0, Math.ceil((ft.watch || 360) - (Date.now() - robotSeen) / 1000)), soon = on && left <= 60;
    robotNote.textContent = soon ? t("ftRobLeft").replace("{s}", left) : "";
    robotNote.hidden = !soon;
  });
  const about = h("span.quiet");
  live.push(() => {
    const line = ft.his && ftLines.findLast((l) => l.de === ft.his && l.country), home = coordinates(me.station.locator || ""), there = coordinates(ft.his_grid || "");
    const way = home && there && path(home, there), miles = me.station.units === "mi";
    about.textContent = !ft.his ? "" : [line && (line.code ? countryName(line) : line.country), way && `${way.heading}°`, way && `${Math.round(miles ? way.km / 1.609344 : way.km).toLocaleString(lang)} ${miles ? "mi" : "km"}`].filter(Boolean).join(", ");
  });
  const std = [1, 2, 3, 4, 5, 6].flatMap((n) => {
    const own = n > 4, text = h("input.i", { readonly: !own, "aria-label": "Tx " + n, spellcheck: "false", maxlength: 37, onchange: own ? () => command({ dev: "ft", cmd: "text", value: { number: n, text: text.value }, log: logNow().id }) : null });
    const next = h("input", { type: "radio", name: "ftnext", "aria-label": `${t("ftNext")}: Tx ${n}`, onchange: () => ftDo("next", n) }), now = button("Tx " + n, () => ftDo("now", n));
    live.push(() => { if (document.activeElement !== text) text.value = ft.texts?.[n - 1] || ""; next.checked = ft.next === n; now.classList.toggle("up", ft.next === n); });
    return [text, next, now];
  });
  const legend = [["cq", "CQ"], ["me", t("ftMe")], ["sent", t("ftSent")], ["new", t("ftLand")]].map(([kind, name]) => h("span", null, h("i." + kind), name));

  const aside = side();
  aside.append(levelPanel(() => ft.on, () => ft.sending || ft.tune, "ft"));
  const page = h("main" + (rig.status === "online" && store.get("ftfold") === "1" ? ".compact" : ""), null, rigPanel((name) => ftDo("band", name), "ftfold"),
    h("section.panel.tight", null, h("div.row.apart", null, h("div.row", null, digiPick(), lengths, spread, roles), h("div.row.period", null, what, h("div.track", null, past), seconds)), box, h("div.scale", { "aria-hidden": true }, [200, 760, 1320, 1880, 2440, 3000].map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))),
    foxPair, h("div.pair.notfox", null, h("section.panel.tight", null, h("div.row.apart", null, h("h2", null, t("ftBand")), h("label.row", null, onlyCq, t("ftCq"))), all.view), h("section.panel.tight", null, title, mine.view, wait, steps, signed)),
    h("section.panel.tight", null, h("div.keys", null, go, halt, cqKey, tune, clear, logIt),
      h("div.legend.notfox", null, legend, h("span", null, t("ftDbl"))), hound, note, alarm),
    h("div.pair.notfox", null, h("section.panel.tight", null, h("div.row.apart", null, h("h2", null, t("ftWith")), about),
      h("div.two.ftwith", null, field(t("callsign"), input("his", { maxlength: 12, class: "i strong", autocapitalize: "characters" })), field(t("name"), input("his_name", { maxlength: 60 })), field("Locator", input("his_grid", { maxlength: 6 })), field(t("ftReport"), input("report", { maxlength: 3 })), field(t("ftSlot"), slotPick),
        field("Tx Hz", number("tx_hz", 200, 2900)), field("Rx Hz", number("rx_hz", 200, 2900))), h("div.row", null, tick("auto"), tick("hold"), tick("first"), tick("autolog")), robot),
    h("section.panel.tight", null, h("div.std", null, h("h2", null, t("ftStd")), h("span.quiet", null, t("ftNext")), h("span.quiet", null, t("ftNow")), std))));
  page.addEventListener("pointermove", awake);
  page.addEventListener("keydown", awake);
  live.push(() => {
    const fox = isFox();
    for (const part of page.querySelectorAll(".notfox")) part.hidden = fox;
    foxPair.hidden = !fox;
    clear.hidden = logIt.hidden = cqKey.hidden = fox;
  });
  if (page.classList.contains("compact")) live.push(() => { // both windows take what is left of the height
    if (isFox()) return;
    if (!page.isConnected || innerWidth < 1000) { for (const win of [all, mine]) win.view.style.height = ""; return; }
    const left = innerHeight - 12 - page.lastChild.getBoundingClientRect().bottom - scrollY, now = all.view.clientHeight, height = Math.max(120, Math.round(now + left));
    if (Math.abs(height - now) < 2) return;
    for (const win of [all, mine]) {
      const down = win.view.scrollHeight - win.view.scrollTop - now < 40;
      win.view.style.height = height + "px";
      if (down) win.view.scrollTop = win.view.scrollHeight;
    }
  });
  return [page, aside];
}

// The automatic operation ends when nobody is there any more. Any window counts, but only a real person moves the mouse.
let robotSeen = Date.now(), robotTold = 0;
for (const kind of ["pointermove", "pointerdown", "keydown", "wheel"]) {
  document.addEventListener(kind, (e) => {
    if (!e.isTrusted || !me.login || !ft.robot || ft.robot === "off" || ft.user !== me.user) return;
    robotSeen = Date.now();
    if (robotSeen - robotTold > 15000) { robotTold = robotSeen; ftDo("awake"); }
  }, { passive: true, capture: true });
}
const SAVES = 5; // seconds until a QSO is stored by itself
/** After a complete QSO, as in WSJT-X: log it? With the switch for it, it is stored by itself after a moment. */
let asked = 0, asking = null;
function askLog() {
  const q = ft.ask;
  if (only) return; // the main window asks
  if (asking && (!q || asking.id !== q.id && asking.alone())) asking.shut(); // answered in another window, or the server has stored it because the next QSO is complete already
  if (asking && asking.id === q?.id) asking.fill(q);
  if (!q || q.user !== me.user || q.id === asked) return;
  asked = q.id;
  const input = (value, attrs) => h("input.i", { value: value ?? "", autocomplete: "off", ...attrs });
  const call = input(q.call, { required: true, maxlength: 20 }), grid = input(q.locator, { maxlength: 8 }), sent = input(q.rst_sent, { maxlength: 6 }), rcvd = input(q.rst_rcvd, { maxlength: 6 }), name = input(q.name, { maxlength: 60 }), comment = input("", { maxlength: 200 });
  const error = h("p.error.note", { role: "alert" }), shut = () => { clearTimeout(timer); box.close(); box.remove(); if (asking?.id === q.id) asking = null; };
  const done = (alone) => { shut(); command({ dev: "ft", cmd: "asked", value: q.id, log: logNow().id, ...(alone === true && { by: "clock" }) }); };
  let timer = 0, alone = false;
  const bar = h("i"), clock = h("div.saving", { hidden: true }, h("p", null, t("ftSaveIn").replace("{s}", SAVES)), h("div.track", null, bar)), hold = () => { clearTimeout(timer); timer = 0; clock.hidden = true; };
  const form = h("form.stack.close.log", { oninput: hold, onpointerdown: (e) => { if (e.target.closest("input, select")) hold(); }, onsubmit: async (e) => {
    e.preventDefault();
    clearTimeout(timer);
    try {
      await api("POST", inLog("log"), { call: call.value, mode: q.mode, freq: q.freq, locator: grid.value, rst_sent: sent.value, rst_rcvd: rcvd.value, name: name.value, comment: comment.value, began: q.began });
      done(alone);
      loadWorked();
    } catch (err) {
      if (alone && err.message === "known") { done(true); return; } // another window was faster
      hold();
      alone = false;
      error.textContent = fail(err.message);
    }
  } }, h("div.row.apart", null, h("h2", null, t("ftAsk")), logPicker()), h("p", null, `${new Date(q.began * 1000).toISOString().slice(0, 16).replace("T", " ")} UTC, ${q.mode}, ${q.band}, ${(q.freq / 1000).toFixed(2)} kHz`),
  h("div.two", null, field(t("callsign"), call), field("Locator", grid), field("RST " + t("sentL"), sent), field("RST " + t("rcvdL"), rcvd), field(t("name"), name), field(t("comment"), comment)), error, clock,
  h("div.row", null, h("button.b.main", { type: "submit" }, t("save")), h("button.b", { type: "button", onclick: () => done() }, t("ftNoLog"))));
  const box = h("dialog.panel", { "aria-label": t("ftAsk"), oncancel: (e) => { e.preventDefault(); done(); } }, form);
  asking = { id: q.id, shut, alone: () => !!timer, fill: (now) => { for (const [i, value] of [[name, now.name], [grid, now.locator]]) if (value && !i.value) i.value = value; } }; // QRZ.com may answer a little later
  document.body.append(box);
  box.showModal();
  if (ft.autolog || ft.robot && ft.robot !== "off") {
    clock.hidden = false;
    bar.style.animationDuration = SAVES + "s";
    timer = setTimeout(() => { alone = true; form.requestSubmit(); }, SAVES * 1000);
  }
}

// -- RTTY --------------------------------------------------------------------

/** RTTY and PSK are built alike. */
function talkTab(id, state, build, more) {
  const page = build({ digi: digiPick, h, t, api, fail, store, rig, tx, [id]: state, me, press, command, powerKnob, powerText, txLeft, options, receiver, update, lang, draft: () => draft, mine: () => logNow().call || me.station.call || "", live: (f) => live.push(f),
    here: () => tab === id && me.login, note: () => (messageOf === id ? message : ""), ...more });
  const aside = side();
  aside.append(levelPanel(() => state.on, () => state.sending, id === "rtty" ? "" : id));
  return [h("main", null, rigPanel(placeBand(id), null, page.knobs), page.top, page.under, logPanels()), aside];
}
const rttyTab = () => talkTab("rtty", rtty, rttyPage, { onText: (f) => { rttyText = f; } });
const trashIcon = () => g("svg", { viewBox: "0 0 24 24", width: 15, height: 15, fill: "none", stroke: "currentColor", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, g("path", { d: "M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13M10 11v5.5M14 11v5.5" }));
const sstvTab = () => talkTab("sstv", sstv, sstvPage, { onRows: (f) => { sstvRows = f; }, cams: () => webcam.cams, bin: () => trashIcon(), log: () => logNow().id });
const pskTab = () => talkTab("psk", psk, pskPage, { onText: (f) => { pskText = f; }, onNews: (f) => { pskNews = f; } });

/** A beacon with WSPR or FST4W, and whoever has been heard. */
function wsprTab() {
  if (wspr.possible === false) return [h("main", null, rigPanel(placeBand("wspr")), h("section.panel", null, h("div", null, digiPick()), h("h1", null, "WSPR"), h("p", null, t("e_ws_none")))), side()];
  const home = coordinates(me.station.locator || ""), miles = me.station.units === "mi", aside = side(), say = (km) => `${Math.round(miles ? km / 1.609344 : km).toLocaleString(lang)} ${miles ? "mi" : "km"}`;
  if (tx.enabled) aside.append(levelPanel(() => wspr.on, () => wspr.sending, "wspr"));
  const way = (grid) => {
    const there = grid && home && coordinates(grid), found = there && path(home, there);
    return found && { heading: found.heading, km: found.km, far: say(found.km) };
  };
  way.say = say;
  return [h("main", null, rigPanel(placeBand("wspr")), wsprPage({ digi: digiPick, h, t, api, fail, rig, tx, wspr, me, command, receiver, options, field, way, lang: () => lang, logId: () => logNow().id, live: (f) => live.push(f), here: () => tab === "wspr" && me.login, note: () => (messageOf === "wspr" ? message : "") })), aside];
}

/** Messages with JS8. */
function js8Tab() {
  if (js8.possible === false) return [h("main", null, rigPanel(placeBand("js8")), h("section.panel", null, h("div", null, digiPick()), h("h1", null, "JS8call"), h("p", null, t("e_js8_none"))), logPanels()), side()];
  const home = coordinates(me.station.locator || ""), miles = me.station.units === "mi", aside = side();
  if (tx.enabled) aside.append(levelPanel(() => js8.on, () => js8.sending, "js8"));
  const way = (grid) => {
    const there = grid && home && coordinates(grid), found = there && path(home, there);
    return found && { heading: found.heading, far: `${Math.round(miles ? found.km / 1.609344 : found.km).toLocaleString(lang)} ${miles ? "mi" : "km"}` };
  };
  const enter = ({ call, ...more }) => {
    takeCall(call);
    for (const [key, value] of Object.entries(more)) {
      const box = value && document.querySelector(`form.log [data-key=${key}]`);
      if (box) { draft[key] = box.value = value; box.dispatchEvent(new Event("input", { bubbles: true })); }
    }
    document.querySelector("form.log")?.scrollIntoView({ block: "center" });
  };
  const panel = js8Page({ tick: (call) => logTick(call, rig.band, "JS8", true), digi: digiPick, h, t, api, fail, rig, tx, js8, rotor, me, press, command, receiver, update, way, enter, lang: () => lang, logId: () => logNow().id, mine: () => logNow().call || me.station.call || "", live: (f) => live.push(f), onNews: (f) => { js8News = f; },
    here: () => tab === "js8" && me.login, note: () => (messageOf === "js8" ? message : "") });
  return [h("main", null, rigPanel(placeBand("js8")), panel, logPanels()), aside];
}

// -- logbook ---------------------------------------------------------------

const filter = { call: "", band: "", mode: "", start: "", end: "" };
let logSkip = 0;
/** Import and export in a window of their own. done: the log has new QSOs. */
function logFiles(done) {
  const may = logNow().id !== "club" || me.admin || me.keeper, call = logNow().call || me.station.call || "";
  const says = h("p.note", { role: "status" }), bar = progressBar(), many = (n) => n.toLocaleString(lang);
  const pick = h("button.b.main", { type: "button", onclick: () => file.click() }, t("lgPick"));
  const run = (from) => new Promise((yes, no) => {
    const x = new XMLHttpRequest(); // fetch does not tell how much of a file has gone out
    let read = 0, last = {};
    const lines = () => {
      for (let end; (end = x.responseText.indexOf("\n", read)) >= 0; read = end + 1) {
        last = JSON.parse(x.responseText.slice(read, end));
        if (last.total) { bar.show(Array(2).fill(40 + last.done / last.total * 60)); says.textContent = `${t("lgRun")} ${many(last.done)} / ${many(last.total)}`; }
      }
    };
    x.open("POST", "/api/" + inLog("log/import"));
    x.upload.onprogress = (e) => { if (e.lengthComputable) { bar.show(Array(2).fill(e.loaded / e.total * 40)); says.textContent = `${t("lgUp")} ${Math.floor(e.loaded / e.total * 100)} %`; } };
    x.onprogress = () => { if (x.status === 200) lines(); };
    x.onerror = () => no(new Error("other"));
    x.onload = () => {
      if (x.status === 200) lines(); else { try { last = JSON.parse(x.responseText); } catch { last = { error: "other" }; } }
      if (x.status === 401 && me.login) goodbye(last);
      if ("added" in last) yes(last); else no(new Error(last.error || "other"));
    };
    x.send(from);
  });
  const file = h("input", { type: "file", accept: ".adi,.adif,.cbr,.log,.txt", hidden: true, onchange: async () => {
    const from = file.files[0];
    file.value = "";
    if (!from) return;
    pick.disabled = true;
    says.className = "note";
    says.textContent = t("lgUp");
    bar.show([0, 0]);
    try {
      const r = await run(from);
      says.className = "note good";
      says.textContent = `${from.name}: ${many(r.added)} ${t("lgNew")}, ${many(r.known)} ${t("lgKnown")}${r.filled ? ` (${many(r.filled)} ${t("lgFill")})` : ""}, ${many(r.bad)} ${t("lgBad")}`;
    } catch (err) {
      says.className = "note error";
      says.textContent = fail(err.message);
    }
    bar.show(null);
    pick.disabled = false;
    await done();
    count();
  } });
  // The period begins with what the logbook shows and can be changed here; the other filters stay.
  const shows = h("strong", { role: "status" }), day = (value) => h("input.i", { type: "date", value, onchange: () => count() }), since = day(filter.start), until = day(filter.end), year = new Date().getUTCFullYear();
  const query = () => new URLSearchParams(Object.entries({ ...filter, start: since.value, end: until.value }).filter(([, v]) => v)).toString();
  const others = [filter.call, filter.band, filter.mode].filter(Boolean).join(", ");
  const quick = [[t("all"), "", ""], ...[year, year - 1].map((y) => [String(y), `${y}-01-01`, `${y}-12-31`])].map(([name, a, b]) => h("button.b.small", { type: "button", onclick: () => { since.value = a; until.value = b; count(); } }, name));
  let asked = 0;
  const count = async () => {
    const mine = ++asked;
    aim();
    try {
      const { total } = await api("GET", `log?${query()}&log=${encodeURIComponent(logNow().id)}&limit=1`);
      if (mine === asked) shows.textContent = `${many(total)} ${t("count")}`;
    } catch (err) { if (mine === asked) shows.textContent = fail(err.message); }
  };
  const get = (kind, name) => h("a.b", { download: "", "data-kind": kind }, name), files = [get("adi", "ADIF"), get("csv", "CSV")];
  // The same as ADIF by mail, to the user himself or to anybody.
  const to = h("input.i", { type: "email", required: true, maxlength: 254, autocomplete: "email", spellcheck: "false" }), told = h("p.note", { role: "status" }), post = h("button.b", { type: "submit" }, t("lgMail"));
  const byMail = h("form.lgmail", { hidden: true, onsubmit: async (e) => {
    e.preventDefault();
    post.disabled = true;
    told.className = "note";
    told.textContent = t("lgMailing");
    try {
      const r = await api("POST", `log/mail?${query()}&log=${encodeURIComponent(logNow().id)}`, { to: to.value, lang });
      told.className = "note good";
      told.textContent = `${many(r.count)} ${t("count")}: ${t("lgMailed")} ${r.to}`;
    } catch (err) {
      told.className = "note error";
      told.textContent = [fail(err.message), err.detail && `(${err.detail})`].filter(Boolean).join(" ");
    }
    post.disabled = false;
  } }, field(t("tpMail"), to), post), noMail = h("p.quiet", { hidden: true }, t("e_lg_nomail"));
  api("GET", "log/mail").then((r) => { to.value = r.to; byMail.hidden = !r.ready; noMail.hidden = r.ready; }).catch(() => {});
  const contest = h("input.i", { maxlength: 40, placeholder: "CQ-WW-SSB", autocapitalize: "characters", spellcheck: "false", value: store.get("contest", "") }), sent = h("input.i", { maxlength: 40, placeholder: "#", spellcheck: "false", value: store.get("exchange", "") });
  const power = h("select.i", null, options([["", "–"], ["HIGH", "High"], ["LOW", "Low"], ["QRP", "QRP"]], ""));
  const cabrillo = get("cbr", "Cabrillo");
  const aim = () => {
    store.set("contest", contest.value);
    store.set("exchange", sent.value);
    for (const a of files) a.href = `/api/log/export.${a.dataset.kind}?${query()}&log=${encodeURIComponent(logNow().id)}`;
    cabrillo.href = `/api/log/export.cbr?${query()}&log=${encodeURIComponent(logNow().id)}&${new URLSearchParams({ contest: contest.value, sent: sent.value, power: power.value })}`;
  };
  for (const el of [contest, sent, power]) el.addEventListener("input", aim);
  count();
  const box = h("dialog.panel.lgfiles", { "aria-label": t("lgFiles"), onclose: () => box.remove() }, h("div.stack", null,
    h("div.row.apart", null, h("h2", null, `${t("logbook")}: ${t("lgFiles")}`), h("button.icon", { type: "button", title: t("wlClose"), "aria-label": t("wlClose"), onclick: () => box.close() }, "✕")),
    may && h("section.stack.close", null, h("h3", null, t("lgIn")), h("p", null, t("lgInN")), h("div.row", null, pick, file), bar.box, says),
    h("section.stack.close", null, h("h3", null, t("lgOut")), h("p", null, t("lgOutN"), others && h("strong", null, ` ${others}`)),
      h("div.row.lgtime", null, field(`${t("from")} (UTC)`, since), field(`${t("to")} (UTC)`, until), quick), h("p", null, shows), h("div.row", null, files), byMail, noMail, told),
    h("section.stack.close", null, h("h3", null, t("lgCon")), h("div.fields", null, field("Contest", contest), field(t("lgSent"), sent), field(t("power"), power)), h("p", null, t("lgConN")),
      h("div.row", null, call ? cabrillo : h("p.warn", null, t("e_lg_own"))))));
  document.body.append(box);
  box.showModal();
}

function logPage() {
  const body = h("tbody"), info = h("p"), note = h("p.note", { role: "status" });
  const query = () => new URLSearchParams(Object.entries(filter).filter(([, v]) => v)).toString();
  let total = 0;
  const size = () => ({ 50: 50, 100: 100 })[store.get("logsize")] || 25;
  // The same row above and below the list.
  const pagers = [0, 1].map(() => {
    const to = (label, name, where) => { const b = h("button.b.small", { type: "button", title: name, "aria-label": name, onclick: () => { logSkip = where(); load(); } }, label); return b; };
    const end = () => Math.floor(Math.max(0, total - 1) / size()) * size();
    const back = [to("«", t("lgFirst"), () => 0), to("‹ " + t("gBack"), t("gBack"), () => Math.max(0, logSkip - size()))], on = [to(t("gNext") + " ›", t("gNext"), () => logSkip + size()), to("»", t("lgLast"), end)];
    const where = h("span"), many = h("select.i.slim", { "aria-label": t("lgPer"), onchange: () => { store.set("logsize", many.value); logSkip = Math.floor(logSkip / size()) * size(); load(); } }, options([25, 50, 100].map((n) => [String(n), String(n)]), String(size())));
    const paint = () => {
      const n = (x) => x.toLocaleString(lang);
      where.textContent = total ? `${n(logSkip + 1)} – ${n(Math.min(total, logSkip + size()))} / ${n(total)}` : "0";
      for (const b of back) b.disabled = !logSkip;
      for (const b of on) b.disabled = logSkip + size() >= total;
      many.value = String(size());
    };
    return { row: h("div.row.apart.pager", null, h("div.row", null, h("label.row", null, many, t("lgPer")), h("div.row", null, back, where, on))), paint };
  });
  let turn = 0;
  let again = 0, open = {}, shown = [];
  // All that a service does not have yet. In the logbook of a club only administrators may do that, the others send what this page of the list shows.
  const mayAll = () => logNow().id !== "club" || me.admin || me.keeper, fresh = () => { if (body.isConnected) load(); };
  const toAll = h("button.b.small", { type: "button", hidden: true, onclick: async () => {
    if (mayAll()) { syncAll(orderKit({ title: t("upAll"), after: fresh })); return; }
    if (!confirm(`${t("upAllQ")}\n\n${Object.entries(open).map(([key, n]) => `${SENDS[key]}: ${n} ${t("count")}`).join("\n")}`)) return;
    try { await api("POST", inLog("log/send"), { ids: shown }); note.textContent = ""; } catch (err) { note.textContent = fail(err.message); }
    load();
  } }, t("upAll"));
  const fromLotw = h("button.b.small", { type: "button", hidden: true, onclick: () => getConfirmations(orderKit({ after: fresh }), t("upLotw")) }, t("upLotw"));
  pagers[0].row.append(h("div.row", null, fromLotw, toAll));
  const common = logNow().id === "club"; // the logbook of the club station, everybody deletes only his own QSOs there
  const stop = h("p.error", { role: "alert", hidden: true });
  const load = async () => {
    const mine = ++turn;
    if (atlas) {
      try {
        const got = await api("GET", `log/atlas?${query()}&log=${encodeURIComponent(logNow().id)}`);
        if (mine !== turn) return;
        info.textContent = got.total ? `${got.total.toLocaleString(lang)} ${t("count")}` : t("empty");
        stop.hidden = true;
        atlas.show(got);
      } catch (err) { note.textContent = fail(err.message); }
      return;
    }
    const data = await api("GET", `log?${query()}&log=${encodeURIComponent(logNow().id)}&limit=${size()}&skip=${logSkip}`);
    if (mine !== turn) return; // a newer search is on its way
    if (!data.rows.length && logSkip) { logSkip = Math.floor(Math.max(0, data.total - 1) / size()) * size(); load(); return; } // the last page has become empty
    total = data.total;
    for (const p of pagers) { p.paint(); p.row.hidden = !total; }
    const can = Object.keys(SENDS).filter((key) => (data.services || []).includes(key) && !(me.sim && key !== "wavelog"));
    shown = data.rows.filter((q) => !q.test).map((q) => q.id);
    open = Object.fromEntries(can.filter((key) => !data.stopped[key]).map((key) => [key, data.rows.filter((q) => ["", "rejected"].includes((q.uploads[key] || [""])[0])).length]).filter(([, n]) => n));
    toAll.hidden = !(mayAll() ? data.services || [] : can).length;
    toAll.disabled = !mayAll() && !Object.keys(open).length;
    fromLotw.hidden = !data.confirm || !mayAll();
    stop.textContent = stoppedText(data.stopped);
    stop.hidden = !stop.textContent;
    clearTimeout(again);
    if (data.rows.some((q) => Object.values(q.uploads).some(([state]) => state === "wait"))) again = setTimeout(() => { if (body.isConnected) load(); }, 3000);
    info.textContent = data.total ? `${data.total.toLocaleString(lang)} ${t("count")}` : t("empty");
    body.replaceChildren(...data.rows.map((q) => h("tr", null, h("td", null, q.time.slice(0, 16)), h("th", { scope: "row" }, q.call), h("td", null, q.name),
      h("td", null, q.freq ? (q.freq / 1000).toFixed(1) : q.band), h("td", null, q.submode || q.mode), h("td", null, q.rst_sent), h("td", null, q.rst_rcvd), h("td", null, q.country), common && h("td", null, q.operator || q.owner), h("td", null, q.locator), h("td", null, REFS.concat("ref").map((k) => q[k]).filter(Boolean).join(", ")),
      h("td", null, q.test ? h("span.tag.boss", null, "TEST") : h("div.row.sends", null, uploads(q, data.services, load, (words) => { note.textContent = words; }), tools(q, load))))));
  };
  let timer = 0;
  const later = (key) => (e) => { filter[key] = e.target.value; logSkip = 0; clearTimeout(timer); timer = setTimeout(load, 250); };
  const bands = BANDS.map(([name]) => name);
  const all = [["", t("all")]];
  const place = h("div.stack"), list = h("button.b.small", { type: "button", onclick: () => choose("") }, t("mList")), chart = h("button.b.small", { type: "button", onclick: () => choose("map") }, t("mMap"));
  const table = [pagers[0].row, h("div.scroll", null, h("table", null, h("thead", null, h("tr", null, [t("time"), t("callsign"), t("name"), "kHz", "Mode", t("sent"), t("rcvd"), t("ctry"), ...(common ? [t("sMe")] : []), "Locator", t("refs"), ""].map((x) => h("th", { scope: "col" }, x)))), body)), pagers[1].row];
  let atlas = null;
  const choose = (kind) => {
    store.set("logview", kind);
    clearTimeout(again);
    atlas = kind === "map" ? logAtlas({ h, g, t, store, press, lang, home: () => coordinates(me.station.locator || ""), miles: () => me.station.units === "mi", nation: (q) => (q.code ? countryName(q) : q.country), proofs,
      fetch: (at) => api("GET", `log/atlas?${query()}&log=${encodeURIComponent(logNow().id)}&at=${encodeURIComponent(at)}`), note: (err) => { note.textContent = fail(err.message); } }) : null;
    press(list, !atlas);
    press(chart, !!atlas);
    place.replaceChildren(...(atlas ? [atlas.box] : table));
    load();
  };
  choose(store.get("logview") === "map" ? "map" : "");
  if (only) bookNews = () => { if (body.isConnected) load(); }; // logged in the main window
  return [h("main", null, rigPanel(),
    h("div.row.apart", null, h("div.row", null, h("h1", null, t("logbook")), h("div.row.two", { role: "group" }, list, chart), logPicker()), h("button.b", { type: "button", onclick: () => logFiles(async () => { if (body.isConnected) await load(); }) }, t("lgFiles"))),
    h("section.panel", null, h("div.fields", null, field(t("search"), h("input.i", { type: "search", value: filter.call, oninput: later("call") })),
      field(t("band"), h("select.i", { onchange: later("band") }, options([...all, ...bands.map((b) => [b, b])], filter.band))),
      field("Mode", h("select.i", { onchange: later("mode") }, options([...all, ...["SSB", "CW", "FT8", "FT4", "FT2", "JT9", "JT65", "FST4", "Q65", "RTTY", "AM", "FM"].map((m) => [m, m])], filter.mode))),
      field(t("from"), h("input.i", { type: "date", value: filter.start, onchange: later("start") })), field(t("to"), h("input.i", { type: "date", value: filter.end, onchange: later("end") }))), info, stop, note),
    h("section.panel.grow.stack", null, place)),
  side()];
}

// -- awards ----------------------------------------------------------------

const proofs = (q) => [["L", "LoTW"], ["C", t("awCard")], ["E", "eQSL"], ["Q", "QRZ.com"]].filter(([c]) => (q.confirmed || "").includes(c)).map(([, name]) => name).join(", ");
const awardsTab = () => [h("main", null, rigPanel(), awardsPage({ h, t, api, fail, store, lang, options, field, inLog, countryName, logPicker,
  flag: (code) => h("img.flag", { src: `/static/flags/${code}.svg`, alt: "", loading: "lazy", width: 24, height: 18 }), toLog: () => { tab = "log"; draw(); },
  qsoLine: (q, after) => h("tr", null, h("td", null, q.time.slice(0, 16)), h("th", { scope: "row" }, q.call), h("td", null, q.freq ? (q.freq / 1000).toFixed(1) : q.band), h("td", null, q.submode || q.mode), h("td", null, q.country), h("td", null, q.locator),
    h("td", null, [q.state, q.cnty, q.dok && "DOK " + q.dok, q.sat, ...REFS.concat("ref").map((k) => q[k])].filter(Boolean).join(", ")), h("td", null, proofs(q)), h("td", null, tools(q, after))) })), side()];

// -- settings --------------------------------------------------------------

let setting = "me";
function settingsPage() {
  const side = h("nav.panel.side", { "aria-label": t("settings") }), body = h("div.body");
  Promise.all([api("GET", "settings"), me.admin ? api("GET", "models") : null]).then(([s, models]) => {
    const kit = { lang: () => lang, h, t, api, card, field, visible, live, me, options, fail, portPicker };
    const accounts = () => Object.keys(SERVICES).filter((k) => [s.services, s.club?.own?.club && s.club_services].some((x) => x && (k in { qrz: 1, hamqth: 1 } ? x[k].stored : x[k].ready))).map((k) => SERVICES[k]).join(", ") || t("st_unset");
    // Three groups for an administrator: himself, the station and the computer. Everybody else only has what is his own.
    const secret = (...more) => ["pw", t("pw"), () => called(me, me.user), h("div.stack", null, passwordCard(), secondCard(), ...more)];
    const groups = !me.admin ? [
      [["me", t("sMe"), () => s.operator.call, h("div.stack", null, operatorCard(s), wheelCard(), againCard())], [
        ["third", "Third Party Integration", accounts, h("div.stack", null, thirdPartyCards(s, me.logs.some((l) => l.id === "own") ? "own" : "ask"), me.logs.some((l) => l.id === "own") && lotwCard(kit, s, "own"))],
        ["wl", "Winlink", () => s.winlink.call || t("st_unset"), winlinkCard(kit, s)],
        secret(certificateCard())]],
    ] : [
      [["me", t("myAccount"), () => called(me, me.user), h("div.stack", null, s.operator && operatorCard(s), wheelCard(), againCard())], [
        ["third", "Third Party Integration", accounts, thirdPages(kit, s)],
        ["wl", "Winlink", () => s.winlink.call || t("st_unset"), winlinkCard(kit, s)],
        secret()]],
      [["stn", t("station"), () => [s.station.call, s.station.locator].filter(Boolean).join(", "), stationCard(s)], [
        ["rig", "Transceiver", () => rig.name || t("st_unset"), h("div.stack", null, rigCard(s, models), connectorCard())],
        ["tx", t("tTx"), () => (tx.enabled ? `SWR ${tx.swr.toLocaleString(lang, { minimumFractionDigits: 1 })}, ${tx.seconds ? (tx.seconds / 60).toLocaleString(lang, { maximumFractionDigits: 1 }) : "∞"} min` : t("txIsOff")), h("div.stack", null, txCard(s), keyerCard(s))],
        ["rotor", "Rotor", () => (rotor.enabled ? rotor.name || t("st_unset") : t("none")), h("div.stack", null, rotorCard(s), targetsCard())],
        ["ant", t("antenna"), () => (antenna.enabled ? antenna.name : t("none")), antennaCard(s)],
        ["snd", t("tSnd"), () => [me.sim ? t("sim") : (s.sounds.find((d) => d.id === s.audio.device) || {}).name || t("st_unset"), sdr.enabled && (sdr.source === "dx" ? "DX-Cluster" : sdr.name)].filter(Boolean).join(", "), h("div.stack", null, soundCard(s), sdrCard(s))],
        ["modems", "Modems", () => [s.modems.telnet.enabled && "Telnet", s.modems.pactor.enabled && "PACTOR", s.modems.varahf.enabled && "VARA HF", s.modems.varafm.enabled && "VARA FM", s.modems.ardop.enabled && "ARDOP", s.modems.packet.enabled && "Packet"].filter(Boolean).join(", ") || t("none"), h("div.stack", null, modemCards(kit, s), formsCard(kit))],
        ["dx", "DX-Cluster", () => (s.cluster.enabled ? s.cluster.host : cluster.enabled ? t("sim") : t("none")), clusterCard(s)],
        ["club", t("users"), () => (s.club.on ? String(s.club.users.length + 1 + loneClub(s.club).length) : t("none")), clubCards(s)]]],
      [["sys", "SYSTEM", () => s.system.name, systemCards(s)], [
        ["sys_mail", t("mailT"), () => s.mail.host || t("st_unset"), mailCard(s)],
        ["sys_backup", "Backup", () => t("bkT"), h("div.stack", null, backupCard(), setsCard(), h("div.cols", null, exportCard(), importCard()))],
        ["sys_net", t("nwRem"), () => [s.system.address, t(s.remote.enabled ? "remYes" : "remNo")].filter(Boolean).join(", "), h("div.stack", null, networkCard(s), remoteCard(s), secondRule(s))],
        ["cam", "Webcam", () => webcam.cams.map((c) => c.name).join(", ") || t("none"), webcamCard({ h, t, api, fail, options, field, card, club: me.club })],
        ["sys_log", t("vsT"), () => "", loginsCard()],
        ["acc", t("access"), () => location.hostname, accessCard(s)]]],
    ];
    // Below its heading everything goes by the alphabet of the language in use.
    const below = new Set(groups.flatMap(([, more]) => more.map(([id]) => id)));
    const pages = groups.flatMap(([head, more]) => [head, ...more.sort((a, b) => a[1].localeCompare(b[1], lang, { sensitivity: "base" }))]);
    // All pages stay in place and only one is visible, so nothing typed is lost when changing tabs.
    const show = (id) => {
      setting = id;
      pages.forEach(([key, , , page], i) => {
        page.hidden = key !== id;
        if (key === "snd" && me.admin) { if (key === id) setTimeout(() => page.lastChild.shown()); else spectrum.close(); }
        if (key === id) { side.children[i].setAttribute("aria-current", "page"); side.scrollLeft = side.children[i].offsetLeft - side.offsetLeft - 16; }
        else side.children[i].removeAttribute("aria-current");
      });
    };
    side.replaceChildren(...pages.map(([id, name, value]) => {
      const now = h("span.quiet");
      live.push(() => { now.textContent = value(); });
      return h("button" + (below.has(id) ? ".under" : ""), { type: "button", onclick: () => { show(id); if (scrollY > 0) scrollTo(0, 0); } }, h("span", null, name), now);
    }));
    body.replaceChildren(...pages.map(([, , , page]) => page));
    show(pages.some(([id]) => id === setting) ? setting : "me");
    update();
  }).catch((err) => body.replaceChildren(h("p.error", null, fail(err.message))));
  return [h("div.setup", null, side, body)];
}

/** Only for this browser: the direction of the wheel. */
function wheelCard() {
  const on = h("input", { type: "checkbox", checked: store.get("wheel", mac ? "1" : "") === "1", onchange: () => store.set("wheel", on.checked ? "1" : "0") });
  return h("section.panel", null, h("h2", null, t("whT")), h("label.row", null, on, t("whOn")), h("p", null, t("whN")));
}

/** Starts the assistant once more. */
const againCard = () => h("section.panel", null, h("h2", null, t("gT")), h("p", null, t("gAgainN")), h("div", null, h("button.b", { type: "button", onclick: () => { guide = { step: 0 }; tab = "guide"; draw(); } }, t("gAgain"))));

let guide = { step: 0 };
function assistant() {
  const place = h("main");
  const finish = async (where) => {
    try { await api("POST", "guided", { done: true }); } catch { /* it comes again next time */ }
    spectrum.close();
    me.guide = false;
    tab = where ? "settings" : "station";
    setting = where || "me";
    draw();
  };
  Promise.all([api("GET", "settings"), me.admin ? api("GET", "models") : null]).then(([s, models]) => {
    const kit = { lang: () => lang, h, t, api, card, field, visible, live, me, options, fail, portPicker }, own = !me.admin || !!s.operator; // the built-in administrator sets up the station, everybody else only his own things
    const third = { name: "Third Party Integration", text: t("gThird"), cards: thirdPartyCards(s, me.logs.some((l) => l.id === "own") ? "own" : "ask").filter((c) => c.save), keep: true, titles: true };
    const line = (name, value) => { const now = h("span"); live.push(() => { const v = value(); now.textContent = v || t("st_unset"); now.className = v && v !== t("none") ? "good" : "quiet"; }); return h("div.row.apart", null, h("strong", null, name), now); };
    const link = (where, name) => h("div", null, h("button.b", { type: "button", onclick: () => finish(where) }, name));
    const steps = own ? [
      { name: t("sMe"), title: `${t("gHi")}, ${me.user}`, text: t("gHiU"), cards: [operatorCard(s)] },
      third,
      { name: "Winlink", text: t("gThird"), cards: [winlinkCard(kit, s)] },
      { name: t("rtDone"), text: t("gDoneN"), cards: [h("div.stack.close", null, line(t("callsign"), () => me.station.call), line("Third Party Integration", () => Object.keys(SERVICES).filter((k) => (k in { qrz: 1, hamqth: 1 } ? s.services[k].stored : s.services[k].ready)).map((k) => SERVICES[k]).join(", ")), line("Winlink", () => s.winlink.password && s.winlink.call))] },
    ] : [
      { name: t("station"), title: t("gHiE"), text: t("gHiN"), cards: [stationCard(s)] },
      { name: "Transceiver", text: t("gRig"), cards: [rigCard(s, models)], keep: true },
      { name: "Rotor", text: t("gOnly"), cards: [rotorCard(s)], keep: true },
      { name: t("antenna"), text: t("gOnly"), cards: [antennaCard(s)], keep: true },
      { name: t("tSnd"), text: t("gSnd"), cards: [soundCard(s), sdrCard(s)],
        shown() { setting = "snd"; this.cards[1].shown(); }, gone: () => spectrum.close() },
      { name: t("rtDone"), text: t("gDoneN"), cards: [h("div.stack.close", null, line(t("callsign"), () => me.station.call), line("Transceiver", () => rig.status === "online" && rig.name), line("Rotor", () => (rotor.enabled ? rotor.name : t("none"))),
        line(t("antenna"), () => (antenna.enabled ? antenna.name : t("none"))), line(t("sound"), () => (me.sim ? t("sim") : (s.sounds.find((d) => d.id === s.audio.device) || {}).name))),
      h("div.stack.close", null, h("p.warn", null, t("gTx")), link("tx", t("tTx")))] },
    ];
    place.replaceChildren(guidePage(kit, steps, guide, finish));
    update();
  }).catch((err) => { place.replaceChildren(h("section.panel", null, h("p.error", null, fail(err.message)), h("div", null, h("button.b", { type: "button", onclick: () => finish() }, t("gLater"))))); });
  return [place];
}

/** A card whose button saves and says how it went. */
function card(title, label, action, ...content) {
  const note = h("p.note", { role: "status" });
  const save = async () => {
    try { const said = await action(); note.textContent = said?.wrong || said || t("saved"); note.className = said?.wrong ? "note error" : "note good"; form.dirty = false; return true; } // wrong: the service has refused it
    catch (err) { note.textContent = [fail(err.message), err.detail && `(${err.detail})`].filter(Boolean).join(" "); note.className = "note error"; return false; }
  };
  const touched = () => { form.dirty = true; };
  const form = h("form.panel", { onsubmit: (e) => { e.preventDefault(); save(); }, oninput: touched, onchange: touched }, typeof title === "string" ? h("h1", null, title) : title, content, h("div.row", null, h("button.b.main", { type: "submit" }, label)), note);
  form.save = save; // for the assistant, which also asks whether something was changed
  return form;
}

const COUNTRIES = "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW".split(" ");

/** Middle of a locator square in degrees, null when the locator is not valid. */
function coordinates(locator) {
  if (!/^[A-R]{2}\d{2}([A-X]{2}(\d{2})?)?$/i.test(locator)) return null;
  const at = (i) => { const c = locator.toUpperCase()[i]; return /\d/.test(c) ? Number(c) : c.charCodeAt(0) - 65; };
  let lon = at(0) * 20 - 180 + at(2) * 2, lat = at(1) * 10 - 90 + at(3), size = 1;
  if (locator.length > 4) { size = 1 / 24; lon += at(4) * 2 * size; lat += at(5) * size; }
  if (locator.length > 6) { size = 1 / 240; lon += at(6) * 2 * size; lat += at(7) * size; }
  return { lat: lat + size / 2, lon: lon + size, digits: Math.min(3, locator.length / 2 - 1) };
}

function stationCard(s) {
  const v = s.station, text = (value, attrs) => h("input.i", { value: value ?? "", maxlength: 60, autocomplete: "off", ...attrs });
  const whole = (value, min, max) => text(value, { type: "number", min, max, step: 1 });
  const names = new Intl.DisplayNames([lang], { type: "region" });
  const countries = COUNTRIES.map((c) => [c, names.of(c)]).sort((a, b) => a[1].localeCompare(b[1], lang));
  const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : ["Europe/Vienna", "Europe/Berlin", "Europe/Zurich", "Europe/London", "Pacific/Honolulu"];
  const extra = ["UTC", v.timezone].filter((z) => z && !zones.includes(z));
  const f = {
    call: text(v.call, { autocapitalize: "characters", maxlength: 20 }), name: text(v.name), qth: text(v.qth),
    country: h("select.i", null, options([["", t("choose")], ...countries], v.country)), locator: text(v.locator, { maxlength: 8 }), altitude: whole(v.altitude, -500, 9000),
    iaru: h("select.i", null, options([["", t("choose")], ...[1, 2, 3].map((n) => [n, `Region ${n} (${t("ir" + n)})`])], v.iaru)), itu: whole(v.itu, 1, 90), cq: whole(v.cq, 1, 40),
    timezone: h("select.i", null, options([["", t("tzAuto")], ...[...new Set(extra)].map((z) => [z, z]), ...zones.map((z) => [z, z])], v.timezone)),
    units: h("select.i", null, options([["km", t("km")], ["mi", t("mi")]], v.units)),
  };
  f.call.addEventListener("change", async () => { // the callsign tells most of the rest
    if (f.country.value || f.itu.value || f.cq.value || !f.call.value.trim()) return;
    try {
      const { country: c } = await api("GET", "call?call=" + encodeURIComponent(f.call.value.trim().toUpperCase()));
      if (!c || f.country.value) return;
      if (COUNTRIES.includes(c.code)) f.country.value = c.code;
      f.itu.value = c.itu || "";
      f.cq.value = c.cq || "";
      const region = { EU: 1, AF: 1, NA: 2, SA: 2 }[c.cont]; // elsewhere the borders run through the continents
      if (region && !f.iaru.value) f.iaru.value = region;
    } catch { /* he can choose himself */ }
  });
  const where = h("p");
  const place = () => {
    const c = coordinates(f.locator.value.trim()), show = (n, plus, minus) => `${Math.abs(n).toLocaleString(lang, { minimumFractionDigits: c.digits, maximumFractionDigits: c.digits })}° ${n < 0 ? minus : plus}`;
    where.textContent = c ? `${t("llOk")} ${show(c.lat, t("cN"), t("cS"))}, ${show(c.lon, t("cE"), t("cW"))}` : f.locator.value.trim() ? t("llBad") : t("locN");
  };
  f.locator.addEventListener("input", place);
  place();
  return card(t("station"), t("save"), async () => {
    s.station = await api("PUT", "station", Object.fromEntries(Object.entries(f).map(([key, input]) => [key, input.value])));
    for (const key of Object.keys(f)) f[key].value = s.station[key];
    me.station = s.operator ? { ...s.station, call: me.station.call, name: me.station.name } : s.station;
    place();
    update();
  }, h("h2", null, t("sMe")), h("div.fields", null, field(t("callsign"), f.call), field(t("name"), f.name)),
  h("h2", null, t("sLoc")), h("div.fields", null, field(t("qth"), f.qth), field(t("ctry"), f.country), field("Locator", f.locator), field(t("asl"), f.altitude)), where,
  h("h2", null, t("sReg")), h("div.fields", null, field(t("iaru"), f.iaru), field(t("itu"), f.itu), field(t("zCq"), f.cq)), h("p", null, t("iaruN")),
  h("h2", null, t("sTime")), h("div.fields", null, field(t("tz"), f.timezone), field(t("unit"), f.units)), h("p", null, t("tzN")));
}

/** The same for a user of a club station: the place belongs to the station, call and name are his own. */
function operatorCard(s) {
  const text = (value, attrs) => h("input.i", { value: value ?? "", maxlength: 60, autocomplete: "off", ...attrs });
  const f = { call: text(s.operator.call, { autocapitalize: "characters", maxlength: 20 }), name: text(s.operator.name), email: text(s.operator.email, { type: "email" }), units: h("select.i", null, options([["km", t("km")], ["mi", t("mi")]], s.operator.units)) };
  return card(t("sMe"), t("save"), async () => {
    me.station = s.operator = await api("PUT", "operator", { call: f.call.value, name: f.name.value, email: f.email.value, units: f.units.value });
    f.call.value = s.operator.call;
    f.name.value = s.operator.name;
    f.email.value = s.operator.email;
    update();
  }, h("div.fields", null, field(t("callsign"), f.call), field(t("name"), f.name), field(t("tpMail"), f.email), field(t("unit"), f.units)), h("p", null, t("gMail")));
}

const ALL_BANDS = BANDS.map(([name]) => name);
/** Somebody with a key: the owner of the station. */
const ownerSign = () => g("svg", { viewBox: "0 0 24 24", width: 34, height: 34, fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" },
  g("circle", { cx: 9, cy: 7, r: 4 }), g("path", { d: "M2.500 20.500v-1a5.500 5.500 0 0 1 5.500-5.500h1" }), g("circle", { cx: 14, cy: 17.500, r: 2.700 }), g("path", { d: "M16.700 17.500H22.500M19.500 17.500v2.700M22.500 17.500v2.200" }));
/** Older installations only have the callsign of the club. It becomes a user as soon as somebody saves it in the list. */
const loneClub = (club) => (club.call && !club.own?.club && !club.users.some((user) => user.club || user.name === club.call) ? [{ name: club.call, club: true, word: false, log: "club", access: "both", bands: null, last: 0, made: true }] : []);
function clubCards(s) {
  const c = s.club, on = h("input", { type: "checkbox", checked: c.on, onchange: () => { rest.hidden = !on.checked; } });
  const both = h("input", { type: "checkbox", checked: c.two !== false });
  const number = (value) => h("input.i", { type: "number", value, min: 0, max: 1440, step: 1, required: true }), limit = number(c.minutes), pause = number(c.pause);
  const idle = h("input", { type: "checkbox", checked: !!c.idle }), after = h("input.i.slim", { type: "number", value: c.idle_minutes || 30, min: 1, max: 1440, step: 1, required: true, "aria-label": t("idOn").replace("{n}", "…") }), around = t("idOn").split("{n}");
  const quiet = h("div.stack.close", null, h("div.row.idle", null, h("label.row", null, idle, around[0].trim()), after, around[1].trim()), h("p.quiet", null, t("idN")));
  const text = (value, attrs) => h("input.i", { value: value || "", maxlength: 200, autocomplete: "off", autocapitalize: "none", spellcheck: "false", ...attrs });
  const rest = h("div.stack.close", { hidden: !c.on }, h("p", null, t("clubN").replace("admin", c.own?.name || "admin")), h("label.row", null, both, t("clTwo")), h("p.quiet", null, t("clTwoN")), h("div.fields", null, field(t("maxT"), limit), field(t("pause"), pause)),
    h("p", null, t("maxN")));

  // The list, and one form for new users and for changes. It is only there while somebody is being added or changed.
  const places = { local: "acLocal", remote: "acRemote", both: "acBoth" }, can = rig.caps?.bands || [], names = ALL_BANDS;
  const list = h("tbody"), name = text("", { required: true, maxlength: 20 }), person = text("", { maxlength: 60, autocapitalize: "words" }), email = text("", { type: "email" });
  const tick = (more) => h("input", { type: "checkbox", ...more }), line = (input, label, more) => h("label.row", null, input, h("span", null, label, more && h("small", null, more)));
  /** At least one of the two stays on. */
  const pair = () => { const two = [0, 1].map((n) => tick({ onchange: () => { if (!two[n].checked && !two[1 - n].checked) two[1 - n].checked = true; } })); return two; };
  const [ownLog, clubLog] = pair(), [local, remote] = pair(), clubbed = tick({ onchange: () => { ownLog.checked = !clubbed.checked; if (!clubbed.checked) clubLog.checked = false; limits(); } }), boss = tick({ onchange: () => limits() }), keeper = tick({ onchange: () => limits() }), sends = names.map((band) => tick({ "aria-label": band, onchange: () => limits() }));
  const word = () => h("input.i", { type: "password", autocomplete: "new-password" }), one = word(), two = word();
  const grid = h("div.bandgrid", null, names.map((band, i) => h("label" + (can.length && !can.includes(band) ? ".gone" : ""), null, h("b", null, band), sends[i]))), desk = h("p.warn", { hidden: true }, t("usDesk"));
  const all = (which) => h("button.b.small", { type: "button", onclick: () => { sends.forEach((s, i) => { s.checked = which(names[i]); }); people.dirty = true; limits(); } }, t(which("2 m") ? "all" : which("20 m") ? "txHf" : "txNone"));
  const quick = h("div.row", null, all(() => true), all(() => false), all((band) => !["6 m", "4 m", "2 m", "70 cm", "23 cm"].includes(band)));
  const limits = () => { // administrators may transmit everywhere
    for (const s of sends) s.disabled = boss.checked;
    for (const b of quick.children) b.disabled = boss.checked;
    grid.classList.toggle("off", boss.checked);
    desk.hidden = boss.checked || !keeper.checked || sends.some((s) => s.checked);
    allLogs.hidden = !keeper.checked;
    clubNote.hidden = !clubbed.checked;
    for (const box of [ownLog, clubLog]) box.disabled = clubbed.checked; // it has the common one
    if (clubbed.checked) { clubLog.checked = true; ownLog.checked = !!shown?.club && shown.log === "both"; }
    name.readOnly = !!shown && !shown.club;
    for (const input of [one, two]) input.required = !shown && !clubbed.checked;
  };
  let shown = null; // the user in the form
  const clubNote = h("p.quiet", { hidden: true }, `${t("clubCallN")} ${t("usClubN")}`);
  const allLogs = h("p.quiet", { hidden: true }, t("qslMN"));
  // The built-in account: only its name can be changed here, and only by himself.
  const myCall = text("", { required: true, maxlength: 20, autocapitalize: "characters" }), myName = text("", { maxlength: 60, autocapitalize: "words" }), myHead = h("h2");
  const myClub = tick({ onchange: () => { myNote.hidden = !myClub.checked; } }), myNote = h("p.quiet", { hidden: true }, t("clubCallN"));
  const self = card(myHead, t("save"), async () => {
    await api("PUT", "owner", { name: myCall.value, person: myName.value, club: myClub.checked });
    self.dirty = false;
    me = await api("GET", "me");
    draw();
  }, h("div.fields", null, field(t("callsign"), myCall), field(t("name"), myName)), h("p.quiet", null, t("usOwnN")), line(myClub, `${t("usClub")}: ${t("usClub1")}`), myNote);
  self.querySelector("[type=submit]").after(h("button.b", { type: "button", onclick: () => rename(false) }, t("cancel")));
  const mine2 = h("div", { hidden: true }); // the second step of the owner, with the QR code for his phone
  const rename = (open) => {
    self.hidden = mine2.hidden = !open;
    if (!open) return;
    edit(null, false);
    mine2.replaceChildren(secondCard({ changed: async () => show((await api("GET", "settings")).club) }));
    const own = s.club.own;
    myHead.textContent = `${t("edit")}: ${own.name}`;
    myCall.value = own.name === "admin" ? "" : own.name;
    myName.value = own.person || "";
    myClub.checked = !!own.club;
    myNote.hidden = !own.club;
    self.dirty = false;
    self.scrollIntoView({ block: "nearest" });
    myCall.focus();
  };
  self.hidden = true;
  const edit = (user, open = true) => {
    if (open) self.hidden = mine2.hidden = true;
    people.hidden = !open || !s.club.on;
    name.value = user?.name || "";
    shown = user || null;
    clubbed.checked = !!user?.club;
    person.value = user?.person || "";
    head.textContent = user ? `${t("edit")}: ${user.name}` : t("usNew");
    email.value = user?.email || "";
    ownLog.checked = (user?.log || "own") !== "club";
    clubLog.checked = (user?.log || "own") !== "own";
    boss.checked = !!user?.admin;
    keeper.checked = !!user?.qsl;
    local.checked = (user?.access || "both") !== "remote";
    remote.checked = (user?.access || "both") !== "local";
    sends.forEach((box, i) => { box.checked = !user?.bands || user.bands.includes(names[i]); });
    for (const input of [one, two]) { input.value = ""; input.placeholder = user && user.word ? t("tpKept") : ""; }
    limits();
    helpNote.textContent = "";
    help.hidden = !user || !user.word;
    lost.hidden = !user?.mfa;
    begin.hidden = post.hidden = !!user?.mfa;
    both2.hidden = true;
    people.dirty = false;
    for (const row of list.children) row.classList.toggle("now", open && !!user && row.dataset.user === user.name);
    if (open) { people.scrollIntoView({ block: "nearest" }); (user ? person : name).focus(); }
  };
  const bandsOf = (user) => (user.admin || !user.bands ? h("span.mini", null, h("i", null, t("txAny"))) : !user.bands.length ? h("span.quiet", null, t("txNot")) : h("span.mini", null, user.bands.map((band) => h("i", null, band.replace(/ m$/, "")))));
  const wasHere = (last) => (last === null ? t("vsNow") : last ? new Date(last * 1000).toLocaleString(lang, { dateStyle: "short", timeStyle: "short" }) : "–");
  const row = (user, ...buttons) => h("tr", { "data-user": user.name }, h("th", { scope: "row" }, h("div.owner", { title: user.first ? t("usOwner") : null }, h("div", null, user.name, (user.person || user.first) && h("div.quiet", null, [user.person, user.first && t("usOwner")].filter(Boolean).join(", "))), user.first && ownerSign())),
    h("td", null, h("div.row", null, user.club && h("span.tag.club", null, t("lClub1")), user.admin && h("span.tag.boss", null, "Admin"), user.mfa && h("span.tag.usr", { title: t("mfaT") }, "2FA"), user.qsl && h("span.tag.qsl", null, t("qslM")), !user.admin && !user.club && (!user.qsl || !user.bands || user.bands.length > 0) && h("span.tag.usr", null, t("usOne")))),
    h("td", null, user.qsl ? t("lgAll") : t({ own: "lOwn", both: "lBoth", club: "lClub" }[user.log])), h("td", null, user.word === false ? "–" : user.access === "both" ? `${t("acLocal")}, ${t("acRemote")}` : t(places[user.access])), h("td", null, user.word === false ? "–" : bandsOf(user)), h("td.quiet", null, wasHere(user.last)), h("td", null, h("div.userkeys", null, buttons)));
  const show = (club) => {
    s.club = club;
    known.hidden = now.hidden = !club.on;
    if (!club.on) people.hidden = true;
    const alone = loneClub(club);
    many.textContent = `${t("usList")} (${club.users.length + 1 + alone.length})`;
    list.replaceChildren(row({ ...club.own, first: true, admin: true, qsl: true, log: club.call ? "both" : "own", access: "both", bands: null },
      me.user === "admin" && h("button.b.small", { type: "button", "aria-label": `${t("edit")}: ${club.own.name}`, onclick: () => rename(true) }, t("edit"))), ...[...alone, ...club.users].map((user) => row(user,
      h("button.b.small", { type: "button", "aria-label": `${t("edit")}: ${user.name}`, onclick: () => edit(user) }, t("edit")),
      h("button.b.small", { type: "button", "aria-label": `${t("del")}: ${user.name}`, onclick: async () => {
        if (!confirm(`${user.name}\n${t(user.club ? "usClubQ" : "usrDelQ")}`)) return;
        try { await again(await api("DELETE", "users?name=" + encodeURIComponent(user.name))); edit(null, false); } catch (err) { alert(fail(err.message)); }
      } }, t("del")))));
    update();
  };
  /** Other pages depend on the callsign of the club, so build everything anew if it has changed. */
  const again = async (club) => {
    const before = s.club;
    show(club);
    if (club.on !== before.on || club.call !== before.call) { me = await api("GET", "me"); draw(); }
  };
  const head = h("h2"), many = h("h2"), plus = h("button.b.main", { type: "button", onclick: () => edit() }, "+ " + t("usNew"));
  const known = h("section.panel.known", null, h("div.row.apart", null, many, plus), h("div.scroll", null, h("table.ulist", null, h("thead", null, h("tr", null, [t("usOne"), t("usRole"), t("logbook"), t("acT"), t("txMay"), t("usLast"), ""].map((x) => h("th", { scope: "col" }, x)))), list)));
  const people = card(head, t("usrAdd"), async () => {
    if (one.value !== two.value) throw new Error("same");
    const club = await api("POST", "users", { name: name.value, was: shown && !shown.made ? shown.name : "", club: clubbed.checked, person: person.value, email: email.value, log: ownLog.checked ? (clubLog.checked ? "both" : "own") : "club", access: local.checked ? (remote.checked ? "both" : "local") : "remote",
      admin: boss.checked, qsl: keeper.checked, bands: sends.every((box) => box.checked) ? null : names.filter((_, i) => sends[i].checked), password: one.value });
    const fresh = !shown && one.value ? club.users.find((u) => u.name.toLowerCase() === name.value.trim().toLowerCase())?.name : "";
    people.dirty = false;
    edit(null, false);
    await again(club);
    if (fresh) await offer(fresh);
  }, h("div.fields", null, field(t("tpUser"), name), field(t("name"), person), field(t("tpMail"), email)), h("p.quiet", null, t("usrN")), clubNote,
  h("div.rights", null, h("div", null, h("strong", null, t("logbook")), line(ownLog, t("lOwn")), line(clubLog, `${t("lClub1")}${c.call ? ` (${c.call})` : ""}`), allLogs),
    h("div", null, h("strong", null, t("acT")), line(local, t("acLocal"), t("acLocN")), line(remote, t("acRemote"), t("acRemN"))),
    h("div", null, h("strong", null, t("usRole")), line(clubbed, t("usClub"), t("usClub1")), line(boss, "Admin", t("usBossN")), line(keeper, t("qslM"), t("qslMN")))),
  h("div.row.apart", null, h("strong", null, t("txMay")), quick), h("div.scroll", null, grid), desk, h("p.quiet", null, t("txMayN")),
  h("div.fields.slim", null, field(t("pwNew"), visible(one)), field(t("pwAgain"), visible(two))), h("p.quiet", null, t("usrKeep")), h("p.quiet", null, t("mailW")));
  /** The second step right away, as long as the user sits beside the administrator. */
  const both2 = h("section.panel", { hidden: true });
  const offer = async (name) => {
    const top = h("h2", null, t("mfaFor").replace("{user}", name)), close = (word) => h("button.b", { type: "button", onclick: () => { both2.hidden = true; } }, t(word)), note = h("p.warn", { role: "status" });
    const call = (what, more) => api("POST", "mfa/user", { name, what, ...more });
    try {
      const key = await call("begin");
      edit(null, false);
      both2.replaceChildren(top, h("p", null, t("mfaForN")), qrForm(key, async (code) => {
        const { codes } = await call("confirm", { code });
        show(await api("GET", "settings").then((now) => now.club));
        both2.replaceChildren(top, ...spareCodes(codes), h("div.row", null, close("eqClose")));
      }, h("button.b", { type: "button", onclick: async () => { try { note.textContent = t("mfaTickN").replace("{user}", name).replace("{code}", (await call("ticket")).code); } catch (err) { note.textContent = fail(err.message); } } }, t("mfaTick")), h("button.b", { type: "button", onclick: () => byMail(name, (text) => { note.textContent = text; }) }, t("mfaMail")), close("mfaLater")), note);
      both2.hidden = false;
      both2.scrollIntoView({ block: "nearest" });
      both2.querySelector("form input").focus();
    } catch (err) { alert(fail(err.message)); }
  };
  // The second step of somebody else: a code for the first time, or the phone is lost.
  const helpNote = h("p.warn", { role: "status" }), assist = async (work) => { try { await work(); } catch (err) { helpNote.textContent = fail(err.message); } };
  const lost = h("button.b.small", { type: "button", onclick: () => confirm(`${shown.name}\n${t("mfaResetQ")}`) && assist(async () => { await again(await api("POST", "mfa/user", { name: shown.name, what: "reset" })); edit(null, false); }) }, t("mfaReset"));
  const begin = h("button.b.small", { type: "button", onclick: () => offer(shown.name) }, t("mfaGo"));
  /** The QR code by mail, for somebody who is not here. */
  const byMail = async (name, tell) => { tell(t("up_busy")); try { tell(t("mfaMailed").replace("{mail}", (await api("POST", "mfa/user", { name, what: "mail", lang })).to)); } catch (err) { tell([fail(err.message), err.detail && `(${err.detail})`].filter(Boolean).join(" ")); } };
  const post = h("button.b.small", { type: "button", onclick: () => byMail(shown.name, (text) => { helpNote.textContent = text; }) }, t("mfaMail"));
  const help = h("div.stack.close", null, h("strong", null, "2FA"), h("div.row", null, begin, post, h("button.b.small", { type: "button", onclick: () => assist(async () => { const { code } = await api("POST", "mfa/user", { name: shown.name, what: "ticket" }); helpNote.textContent = t("mfaTickN").replace("{user}", shown.name).replace("{code}", code); }) }, t("mfaTick")), lost), helpNote);
  people.querySelector("[type=submit]").parentElement.before(help);
  people.querySelector("[type=submit]").after(h("button.b", { type: "button", onclick: () => edit(null, false) }, t("cancel")));
  edit(null, false);

  const who = h("p"), stop = h("button.b", { type: "button", onclick: () => api("POST", "club/end").catch(() => {}) }, t("endS"));
  live.push(() => {
    const left = secondsLeft();
    const all = (turn?.admins || []).map((name) => `${name} (Admin)`);
    if (turn?.user) all.push([turn.sign || turn.user, left === null ? "" : `${t("left")} ${minutes(left)}`].filter(Boolean).join(", "));
    who.textContent = all.join("; ") || t("nobody");
    stop.hidden = !turn?.user;
  });
  const now = h("section.panel", null, h("h2", null, t("nowOn")), who, h("div", null, stop));

  const main = card(t("users"), t("save"), async () => {
    await again(await api("PUT", "club", { on: on.checked, two: both.checked, minutes: limit.value, pause: pause.value, idle: idle.checked, idle_minutes: after.value }));
  }, h("label.row", null, on, t("clubOn")), rest, quiet);
  show(c);
  return h("div.stack", null, main, now, known, self, mine2, people, both2);
}

/** What GMX and Gmail want before they accept a login; most who try them fail with this. */
function mailHelp() {
  const steps = (...keys) => h("ol", null, keys.map((key) => h("li", null, t(key))));
  const link = (url, name) => h("p", null, h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, name));
  const box = h("dialog.panel.newsbox.mailhelp", { "aria-label": t("mailI"), onclose: () => box.remove() }, h("h2", null, t("mailI")), h("p", null, t("mailI0")),
    h("h3", null, "GMX"), steps("mailG1", "mailG2", "mailG3"), h("h3", null, "Gmail"), steps("mailO1", "mailO2", "mailO3"), link("https://myaccount.google.com/apppasswords", "myaccount.google.com/apppasswords"),
    h("div.row", null, h("button.b.main", { type: "button", onclick: () => box.close() }, t("eqClose"))));
  document.body.append(box);
  box.showModal();
}

/** The mail server, for forgotten passwords. */
function mailCard(s) {
  const text = (value, attrs) => h("input.i", { value: value || "", maxlength: 200, autocomplete: "off", autocapitalize: "none", spellcheck: "false", ...attrs });
  const m = s.mail, host = text(m.host, { placeholder: "smtp.example.org" }), port = h("input.i", { type: "number", value: m.port, min: 1, max: 65535 });
  const security = h("select.i", { onchange: () => { port.value = security.value === "tls" ? 465 : 587; } }, options([["tls", "SSL/TLS"], ["starttls", "STARTTLS"]], m.security));
  const login = text(m.user), secret = h("input.i", { type: "password", autocomplete: "new-password", placeholder: m.stored ? t("tpKept") : "" }), sender = text(m.sender, { type: "email" });
  const form = card(h("div.row.mailhead", null, h("h2", null, t("mailT")), icon("info", t("mailI"), mailHelp)), t("mailTest"), async () => {
    form.querySelector(".note").textContent = t("mailTry");
    s.mail = await api("PUT", "mail", { host: host.value, port: port.value, security: security.value, user: login.value, password: secret.value, sender: sender.value, lang });
    secret.value = "";
    secret.placeholder = s.mail.stored ? t("tpKept") : "";
    security.value = s.mail.security; // the server may have needed another way
    port.value = s.mail.port;
    return s.mail.host ? `${t("mailOk")} ${s.mail.sender}` : t("saved");
  }, h("p", null, t("mailN")), h("div.fields", null, field(t("mailHost"), host), field(t("mailSec"), security), field("Port", port)),
  h("div.fields", null, field(t("tpUser"), login), field(t("pw"), visible(secret)), field(t("mailFrom"), sender)));
  return form;
}

/** The direction buttons, for every user of his own. */
function targetsCard() {
  const usual = usualTargets(coordinates(me.station.locator || "")), line = h("div.targets");
  const rows = Array.from({ length: 6 }, (_, i) => {
    const text = (value, hint, label) => h("input.i", { value: value || "", placeholder: hint, maxlength: 12, autocomplete: "off", spellcheck: "false", "aria-label": `${label} ${i + 1}` });
    return { name: text("", usual[i]?.name || "", t("name")), to: text("", usual[i] ? usual[i].heading + "°" : "", t("degLoc")) };
  });
  const show = () => rows.forEach(({ name, to }, i) => { const x = (me.targets || [])[i]; name.value = x?.name || ""; to.value = x?.to || ""; });
  line.append(...rows.map(({ name, to }, i) => h("div", null, h("span.quiet", null, String(i + 1)), name, to)));
  show();
  const box = card(h("h2", null, t("tgT")), t("save"), async () => {
    me.targets = await api("PUT", "targets", { targets: rows.map(({ name, to }) => ({ name: name.value, to: to.value })) });
    show();
  }, h("p", null, t("tgN")), line);
  return box;
}

/** Choice of the serial ports found, or any other address. */
function portPicker(ports, current) {
  const free = current && !ports.some((p) => p.id === current);
  const address = h("input.i", { value: free ? current : "", placeholder: "/dev/ttyUSB0, 192.168.1.20:4532", autocomplete: "off" }), other = field(t("addr"), address);
  const pick = h("select.i", { onchange: () => { other.hidden = pick.value !== "?"; } }, options([["", t("choose")], ...ports.map((p) => [p.id, p.name]), ["?", t("other")]], free ? "?" : current));
  other.hidden = !free;
  return { box: [field(t("port"), pick), other], value: () => (pick.value === "?" ? address.value.trim() : pick.value),
    set: (id, name) => { if (![...pick.options].some((o) => o.value === id)) pick.append(h("option", { value: id }, name)); pick.value = id; other.hidden = true; } };
}
const stateLine = (device, name) => {
  const status = h("p");
  live.push(() => { status.hidden = !device.enabled; status.textContent = `${name()} ${t("st_" + (device.status || "connecting"))}${device.error ? ". " + reasonOf(device) : ""}`; status.className = device.status === "online" ? "good" : ""; });
  return status;
};

/** Looks for the port of the rotator or the antenna: they are only asked, nothing moves. */
function searcher(which, values, port, take, save) {
  const found = h("p", { role: "status", hidden: true }), button = h("button.b", { type: "button", onclick: async () => {
    button.disabled = true;
    found.hidden = false;
    found.className = "";
    found.textContent = t("fndRun");
    try {
      const f = await api("POST", which + "/find", values());
      port.set(f.port, f.name);
      const said = take(f);
      if (await save()) { found.className = "good"; found.textContent = `✓ ${t("fndOk")} ${f.name}, ${said}`; }
    } catch (err) { found.className = "error"; found.textContent = fail(err.message); }
    button.disabled = false;
  } }, t("fnd"));
  return [h("div.row", null, button, found), h("p.quiet", null, t("fndDev"))];
}

function rotorCard(s) {
  const c = s.rotor, on = h("input", { type: "checkbox", checked: c.enabled, onchange: () => { rest.hidden = !on.checked; } });
  const number = (value, min, max) => h("input.i", { type: "number", value, min, max, step: 1 });
  const makers = [...new Set(s.rotors.map((r) => r.maker))], now = s.rotors.find((r) => r.id === c.model) || s.rotors.find((r) => r.name === "GS-232B");
  const model = h("select.i"), fill = (id) => model.replaceChildren(...options(s.rotors.filter((r) => r.maker === maker.value).map((r) => [r.id, r.name]), id));
  const maker = h("select.i", { onchange: () => fill() }, options(makers.map((m) => [m, m]), now.maker));
  fill(now.id);
  const port = portPicker(s.ports, c.port), baud = h("select.i", null, options([[0, t("auto")], ...[600, 1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 460800].map((b) => [b, b])], c.baud));
  const stop = number(c.stop, 0, 359), overlap = number(c.overlap, 0, 180), offset = number(c.offset, -180, 180), beam = number(c.beam, 10, 180), park = number(c.park ?? "", 0, 360);
  const search = searcher("rotor", () => ({ model: Number(model.value) }), port, (f) => { baud.value = f.baud; return `${f.baud} Baud, ${f.az}°`; }, () => box.save());
  const rest = h("div.stack.close", { hidden: !c.enabled }, h("p", null, `${s.rotors.length} ${t("models")}`), h("div.fields", null, field(t("maker"), maker), field(t("proto"), model)), search,
    h("div.fields", null, port.box, field(t("baud"), baud)), h("p", null, t("rotNet")), me.sim && h("p", null, `${t("rotSim")} ${t("simP")}`),
    h("div.fields", null, field(t("stopAt") + " (°)", stop), field(t("rotOver") + " (°)", overlap), field(t("offs") + " (°)", offset), field(t("beam") + " (°)", beam), field(t("rotPark") + " (°)", park)), h("p", null, t("rotStopN")), h("p", null, t("rotParkN")));
  const box = card("Rotor", t("saveCon"), async () => {
    s.rotor = await api("PUT", "rotor", { enabled: on.checked, model: Number(model.value), port: port.value(), baud: Number(baud.value), stop: stop.value, overlap: overlap.value, offset: offset.value, beam: beam.value, park: park.value });
  }, h("p.again", null, t("showN")), h("label.row.ask", null, on, t("hasRotor")), rest, stateLine(rotor, () => rotor.name));
  return box;
}

function antennaCard(s) {
  const c = s.antenna, on = h("input", { type: "checkbox", checked: c.enabled, onchange: () => { rest.hidden = !on.checked; } });
  const range = h("select.i", null, options([["20", "6-20 m"], ["40", "6-40 m"], ["80", "6-80 m"]], c.range)), port = portPicker(s.ports, c.port);
  const step = h("select.i", null, options([[0, t("now")], [25, "25 kHz"], [50, "50 kHz"], [100, "100 kHz"]], c.step));
  const maker = h("select.i", { onchange: () => fit() }, options([["ub", "Ultrabeam"], ["sir", "SteppIR SDA 100 / SDA 2000"]], c.ctl)), vertical = h("input", { type: "checkbox", checked: c.vert });
  const upright = h("label.row", null, vertical, t("antVert")), hint = h("p"), fit = () => { const sir = maker.value === "sir"; upright.hidden = !sir; hint.textContent = t(sir ? "antSir" : "antUb"); hint.className = sir ? "warn" : ""; };
  fit();
  const search = searcher("antenna", () => ({ ctl: maker.value, range: range.value, step: Number(step.value) }), port, (f) => [f.model, f.khz && `${f.khz.toLocaleString(lang)} kHz`].filter(Boolean).join(", "), () => box.save());
  const rest = h("div.stack.close", { hidden: !c.enabled }, h("div.fields", null, field(t("antCtl"), maker), field(t("antT"), range), field(t("step"), step)), search, h("div.fields", null, port.box), hint, upright, me.sim && h("p", null, `${t("antSim")} ${t("simP")}`), h("p", null, t("antN")));
  const box = card(t("antenna"), t("saveCon"), async () => {
    s.antenna = await api("PUT", "antenna", { enabled: on.checked, ctl: maker.value, vert: vertical.checked, range: range.value, step: Number(step.value), port: port.value() });
  }, h("p.again", null, t("showN")), h("label.row.ask", null, on, t("hasUb")), rest, stateLine(antenna, () => antenna.model));
  return box;
}

/** Names of the antenna connectors, and the bands on which each may transmit. */
function connectorCard() {
  const box = h("div", { hidden: true });
  let made = "";
  live.push(() => {
    const there = rig.status === "online" && rig.caps?.ants?.length && rig.ant;
    box.hidden = !there;
    if (!there || made === rig.name || box.contains(document.activeElement)) return;
    made = rig.name;
    const rows = rig.ants.map((a) => {
      const name = h("input.i", { value: a.name, maxlength: 12, placeholder: a.label, autocomplete: "off", "aria-label": `${a.label}, ${t("name")}` }), only = h("span.warn", null, t("anRx"));
      const bands = rig.caps.bands.map((b) => { const k = h("button.b.small", { type: "button", "aria-pressed": String(!a.bands || a.bands.includes(b)), onclick: () => { press(k, k.getAttribute("aria-pressed") !== "true"); show(); } }, b.replace(" m", "")); return [b, k]; });
      const chosen = () => bands.filter(([, k]) => k.getAttribute("aria-pressed") === "true").map(([b]) => b), show = () => { only.hidden = chosen().length > 0; };
      show();
      return { n: a.n, name, chosen, cells: [h("strong", null, a.label), name, h("div.row", { role: "group", "aria-label": `${a.label}, ${t("txBands")}` }, bands.map(([, k]) => k), only)] };
    });
    box.replaceChildren(card(h("h2", null, t("anPort")), t("save"), async () => { await api("PUT", "connectors", Object.fromEntries(rows.map((r) => [r.n, { name: r.name.value, bands: r.chosen() }]))); },
      h("p", null, t("anN")), h("div.anports", null, h("span.quiet", null, ""), h("span.quiet", null, t("name")), h("span.quiet", null, t("txBands") + " (m)"), rows.flatMap((r) => r.cells))));
  });
  return box;
}

/** Who was logged in, when and from where. */
function loginsCard() {
  const rows = h("tbody"), none = h("p", null, t("vsNone")), note = h("p.error.note", { role: "alert" }), what = h("p"), frame = h("div.scroll", null, h("table.short", null, h("thead", null, h("tr", null, ["vsUser", "vsFrom", "vsTo", "vsDur", "vsWay", "vsAddr"].map((k) => h("th", { scope: "col" }, t(k))))), rows));
  const who = h("select.i.narrow", { "aria-label": t("vsUser"), onchange: () => load() }, options([["", t("vsAll")]])), bad = h("input", { type: "checkbox", onchange: () => load() });
  const when = (s, day) => new Date(s * 1000).toLocaleString(lang, day ? { dateStyle: "short", timeStyle: "short" } : { timeStyle: "short" }), sameDay = (a, b) => new Date(a * 1000).toDateString() === new Date(b * 1000).toDateString();
  const long = (s) => { const m = Math.max(1, Math.round(s / 60)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`; };
  const load = async () => {
    try {
      const got = await api("GET", `logins?user=${encodeURIComponent(who.value)}&failed=${bad.checked ? 1 : 0}`), now = who.value;
      note.textContent = "";
      what.textContent = t("vsN").replace("{days}", got.days);
      who.replaceChildren(...options([["", t("vsAll")], ...got.users.map((u) => [u, u])], got.users.includes(now) ? now : ""));
      none.hidden = got.rows.length > 0;
      frame.hidden = !got.rows.length;
      rows.replaceChildren(...got.rows.map((r) => h("tr", null, h("th", { scope: "row" }, r.user || t("vsWho")), h("td", null, when(r.begun, true)),
        r.failed ? h("td.error", { colspan: 2 }, t(r.failed === "code" ? "vsCode" : "vsPw")) : h("td" + (r.now ? ".good" : ""), null, r.now ? t("vsNow") : when(r.last, !sameDay(r.begun, r.last))), !r.failed && h("td", null, long(r.last - r.begun)),
        h("td", null, t("rem_" + r.place)), h("td", null, r.address))));
    } catch (err) { note.textContent = fail(err.message); }
  };
  const box = h("section.panel", null, h("h1", null, t("vsT")), what, h("div.row", null, who, h("label.row", null, bad, t("vsBad"))), none, frame, note);
  new IntersectionObserver(([e]) => { if (e.isIntersecting) load(); }).observe(box); // each time it is opened
  return box;
}

function rigCard(s, models) {
  const status = h("p");
  live.push(() => { status.textContent = `${rig.name || "Transceiver"} ${t("st_" + (rig.status || "connecting"))}${rig.error ? ". " + t("r_" + rig.error) : ""}`; status.className = rig.status === "online" ? "good" : ""; });
  const makers = [...new Set(models.map((m) => m.maker))];
  const now = models.find((m) => m.id === s.rig.model) || models.find((m) => m.maker === "Yaesu" && /FT-?DX-?10$/.test(m.name)) || models[0] || {};
  const grade = (m) => (m.status === "Stable" ? "" : ` (${t(m.status === "Beta" ? "beta" : "alpha")})`);
  const maker = h("select.i", { onchange: () => fill() }, options(makers.map((m) => [m, m]), now.maker));
  const model = h("select.i", { onchange: () => speed() });
  const icom = () => ["Icom", "Xiegu"].includes(maker.value);
  const baud = h("select.i"), civ = h("input.i", { value: s.rig.civ.replace("0x", ""), placeholder: t("auto"), maxlength: 4 }), civBox = field(t("civ"), civ);
  const speeds = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400];
  const speed = async (value) => {
    const top = value || (await api("GET", "models/" + model.value)).baud;
    baud.replaceChildren(...options([[0, t("auto")], ...speeds.map((b) => [b, b])], top));
  };
  const fill = (id) => {
    model.replaceChildren(...options(models.filter((m) => m.maker === maker.value).map((m) => [m.id, m.name + grade(m)]), id));
    civBox.hidden = !icom();
    speed(id && s.rig.model === id ? s.rig.baud : 0);
  };
  const port = portPicker(s.ports, s.rig.port);
  if (now.id) fill(now.id);
  // How strongly the radio amplifies the voice that comes over USB. It is set in the radio, at once.
  const wanted = hold("rear_ssb"), figure = h("strong"), volume = h("input", { type: "range", min: 0, max: 100, step: 1, "aria-label": "RPORT GAIN SSB", oninput: () => { figure.textContent = volume.value; wanted.send(() => ({ cmd: "rear", for: "ssb", value: Number(volume.value) })); } });
  const rear = h("div.stack.close", null, h("div.knob", null, h("div", null, h("span", null, "RPORT GAIN SSB"), figure), volume), h("p", null, t("rpSsb")));
  live.push(() => { rear.hidden = rig.status !== "online" || rig.rear_ssb === null || rig.rear_ssb === undefined; if (!rear.hidden && !wanted.active()) { volume.value = rig.rear_ssb; figure.textContent = rig.rear_ssb; } });
  const found = h("p", { role: "status", hidden: true });
  const search = h("button.b", { type: "button", onclick: async () => {
    search.disabled = true;
    found.hidden = false;
    found.className = "";
    found.textContent = t("fndRun");
    try {
      const f = await api("POST", "rig/find", { model: Number(model.value), civ: icom() ? civ.value : "" });
      port.set(f.port, f.name);
      if (![...baud.options].some((o) => o.value === String(f.baud))) baud.append(h("option", { value: f.baud }, f.baud));
      baud.value = f.baud;
      if (await box.save()) { found.className = "good"; found.textContent = `✓ ${t("fndOk")} ${f.name}, ${f.baud} Baud, ${(f.freq / 1000).toLocaleString(lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} kHz`; }
    } catch (err) { found.className = "error"; found.textContent = fail(err.message); }
    search.disabled = false;
  } }, t("fnd"));
  const box = card("Transceiver", t("saveCon"), async () => {
    s.rig = await api("PUT", "rig", { model: Number(model.value), port: port.value(), baud: Number(baud.value) || 0, civ: icom() ? civ.value : "" });
  }, h("p", null, `${models.length} ${t("models")}`), h("div.two", null, field(t("maker"), maker), field(t("model"), model)), h("div.row", null, search, found), h("p.quiet", null, t("fndN")), port.box, h("p", null, t("portN")), h("div.two", null, field(t("baud"), baud), civBox), me.sim && h("p", null, `${t("simN")} ${t("simP")}`), status,
  rear, h("div.again", null, h("button.b", { type: "button", onclick: () => draw() }, t("refresh"))));
  box.ready = () => !!port.value(); // without a port there is nothing to connect
  return box;
}

function soundCard(s) {
  // Listen and see the level, so the volume at the radio can be set right.
  const bar = h("div"), level = h("strong"), note = h("p");
  receiver.tap ||= () => {}; // the level needs the sound, the loudspeaker does not matter
  receiver.watch(true);
  live.push(() => {
    if (receiver.error) note.textContent = t("a_" + receiver.error);
  });
  const timer = setInterval(() => {
    if (!bar.isConnected) { clearInterval(timer); return; }
    const db = receiver.live ? receiver.peak : -100;
    bar.style.width = Math.max(0, Math.min(100, (db + 60) / 60 * 100)) + "%";
    bar.style.background = db > -3 ? "var(--bad)" : "var(--good)";
    level.textContent = receiver.live ? Math.round(db) + " dB" : "";
    if (!receiver.error) note.textContent = receiver.live && db > -3 ? t("lvlHigh") : t("lvlN");
  }, 100);
  const meter = [h("div.row", null, h("span", null, t("lvl")), level), h("div.track", null, bar), note];
  const missing = s.audio.device && !s.sounds.some((d) => d.id === s.audio.device) ? [[s.audio.device, s.audio.device]] : [];
  const guess = s.audio.device || (s.sounds.find((d) => /codec/i.test(d.name)) || {}).id || "";
  const pick = h("select.i", null, options([["", t("choose")], ...missing, ...s.sounds.map((d) => [d.id, d.name])], guess));
  const box = card(t("sound"), t("save"), async () => { await api("PUT", "audio", { device: pick.value }); s.audio.device = pick.value; update(); }, field(t("sound"), pick), me.sim ? h("p", null, `${t("simA")} ${t("simP")}`) : [h("p", null, t("soundN")), h("p", null, t("rigNote"))], meter);
  box.dirty = guess !== s.audio.device;
  return box;
}

function txCard(s) {
  const c = s.tx, tick = (value) => h("input", { type: "checkbox", checked: value }), on = tick(c.enabled), limits = tick(c.limits);
  const number = (value, min, max, step = 1) => h("input.i", { type: "number", value, min, max, step, required: true }), swr = number(c.swr, 1.5, 5, 0.1), time = number(Math.round(c.seconds / 6) / 10, 0, 60, "any"), endless = h("p.warn", null, t("txEndless")), top = rig.status === "online" && rig.watts_top || 0; // stored in percent, so that it also suits another radio
  const share = (part) => number(top ? Number((part * top / 100).toFixed(top < 20 ? 1 : 0)) : part, top ? 0.1 : 1, top || 100, top ? "any" : 1), percent = (input) => (top ? Math.max(1, Math.min(100, Math.round(Number(input.value) * 100 / top))) : input.value);
  const inWatts = (key) => (top ? t(key).replace("%", "W") : t(key)), powers = Object.entries({ ssb: "SSB", am: "AM", fm: "FM", cw: "CW", digi: "DIGI-MODES", sstv: "SSTV", freedv: "FREEDV", winlink: "WINLINK" }).map(([kind, name]) => [kind, name, share(c.powers[kind])]);
  time.addEventListener("input", () => update());
  const bands = BANDS.map(([name]) => [name, tick(c.bands.includes(name))]), region = h("p"), warn = h("p.warn");
  live.push(() => {
    endless.hidden = time.value === "" || Number(time.value) !== 0;
    region.textContent = s.station.iaru ? `${t("iaru")}: ${s.station.iaru} (${t("ir" + s.station.iaru)})` : t("e_tx_region");
    region.className = s.station.iaru ? "" : "warn";
    warn.textContent = rig.status === "online" && rig.caps && !rig.caps.meters.includes("SWR") ? t("txNoSwr") : "";
    warn.hidden = !warn.textContent;
  });
  return card(t("tTx"), t("save"), async () => {
    s.tx = await api("PUT", "tx", { enabled: on.checked, swr: swr.value, seconds: time.value === "" ? "" : Math.round(Number(time.value) * 60), powers: Object.fromEntries(powers.map(([kind, , input]) => [kind, percent(input)])), limits: limits.checked, bands: bands.filter(([, b]) => b.checked).map(([name]) => name) });
  }, h("label.row", null, on, t("txAllow")), h("p", null, t("txN")), warn,
  h("div.fields", null, field(t("txSwr"), swr), field(t("txTime"), time)), endless, h("p", null, t("txSwrN")),
  h("h2", null, inWatts("txPower")), h("div.fields", null, powers.map(([, name, input]) => field(name, input))), h("p", null, t("txMostN")),
  h("h2", null, t("txBands")), h("div.row.ticks", null, bands.map(([name, b]) => h("label.row", null, b, name))), h("p", null, t("txBandsN")),
  h("label.row", null, limits, t("txLimits")), region, h("p", null, t("txLimitsN")), h("h2", null, "Yaesu FTDX10, FTDX101"), h("p", null, t("txFtdx10")));
}

/** Where the key of the radio is. */
function keyerCard(s) {
  const port = portPicker(s.ports, s.keyer.port), line = h("select.i", null, options([["dtr", "DTR"], ["rts", "RTS"]], s.keyer.line)), state = h("p");
  live.push(() => { state.textContent = ["cable", "busy"].includes(cw.status) ? t("r_" + cw.status) : cw.status === "offline" ? t("noRig") : t("cw_" + (cw.status || "unset")); state.className = cw.status === "online" ? "good" : ""; });
  return card(t("cwKey"), t("save"), async () => { s.keyer = await api("PUT", "keyer", { port: port.value(), line: line.value }); }, h("p", null, t("cwKeyN")), h("div.fields", null, port.box, field(t("cwLine"), line)),
    h("p", null, t("cwKeyY")), h("p.warn", null, t("cwKeyW")), state);
}

function clusterCard(s) {
  const c = s.cluster, text = (value, attrs) => h("input.i", { value: value || "", maxlength: 200, autocomplete: "off", autocapitalize: "none", spellcheck: "false", ...attrs });
  const on = h("input", { type: "checkbox", checked: c.enabled }), host = text(c.host, { required: true }), port = h("input.i", { type: "number", value: c.port, min: 1, max: 65535, required: true });
  const call = text(c.call, { maxlength: 15, autocapitalize: "characters", placeholder: s.station.call }), secret = h("input.i", { type: "password", autocomplete: "new-password", placeholder: c.stored ? t("tpKept") : "" });
  const age = h("select.i", null, options([5, 10, 15, 20, 30, 45, 60, 90, 120].map((m) => [m, m + " min"]), c.age));
  const status = h("p");
  live.push(() => {
    status.hidden = !s.cluster.enabled;
    status.textContent = `${cluster.name || ""} ${t("st_" + (cluster.status || "connecting"))}${cluster.error ? ". " + t("e_" + cluster.error) : ""}`;
    status.className = cluster.status === "online" ? "good" : "";
  });
  return card("DX-Cluster", t("saveCon"), async () => {
    s.cluster = await api("PUT", "cluster", { enabled: on.checked, host: host.value, port: port.value, call: call.value, password: secret.value, age: Number(age.value) });
    secret.value = "";
    secret.placeholder = s.cluster.stored ? t("tpKept") : "";
    spots = []; // read again when the page is opened
    update();
  }, h("label.row", null, on, t("dxOn")), h("div.fields", null, field(t("tpUrl"), host), field("Port", port)), h("div.fields", null, field(t("callsign"), call), field(t("pw"), visible(secret))),
  h("p", null, t("dxCallN")), h("div.fields", null, field(t("dxAge"), age)), h("p", null, t("dxAgeN")), me.sim && h("p", null, t("dxSim")), status);
}

function sdrCard(s) {
  const c = s.sdr, tick = (value) => h("input", { type: "checkbox", checked: value }), on = tick(c.scope !== false), preview = h("div");
  // Where the picture comes from. The radio itself is only offered if it can do it.
  const from = [["audio", t("scAudio"), t("scAudioN")], ["sdr", t("sdrT")], ["usb", "FT-710 (USB)", t("gUsb")], ["lan", "SCU-LAN10", t("gScu")], ["rig", t("scRig"), t("scRigN")], ["dx", "DX-Cluster", t("scDxN")]].map(([id, name, text]) => {
    const pick = h("input", { type: "radio", name: "source", value: id, checked: c.source === id, onchange: () => sort() });
    return { id, pick, box: h("label.source", null, pick, h("span", null, h("strong", null, name), text && h("span.quiet", null, text))) };
  });
  const source = () => from.find((x) => x.pick.checked)?.id || "audio", sources = h("fieldset.sources", null, h("legend", null, t("scFrom")), from.map((x) => x.box));
  live.push(() => { from.find((x) => x.id === "rig").box.hidden = !rig.caps?.scope && c.source !== "rig"; from.find((x) => x.id === "usb").box.hidden = s.rig.model !== 1049 && c.source !== "usb"; });
  const remote = c.device.startsWith("rtl_tcp="), number = (value) => h("input.i", { type: "number", value, step: "any" });
  const pick = h("select.i", { onchange: () => sort() }), address = h("input.i", { value: remote ? c.device.slice(8) : "", placeholder: "192.168.1.30:1234", autocomplete: "off" }), addressBox = field(t("addr1"), address);
  const fill = (list) => {
    const chosen = pick.value || (remote ? "rtl_tcp" : c.device), all = list.map((d) => [d.id, d.name]);
    if (c.device && !remote && !list.some((d) => d.id === c.device)) all.unshift([c.device, c.name || c.device]);
    pick.replaceChildren(...options([["", t("choose")], ...all, ["rtl_tcp", t("sdrNet")]], chosen));
    sort();
  };
  const search = h("button.b", { type: "button", onclick: () => look() }, t("refresh")), found = h("p", { role: "status" });
  const look = async () => {
    search.disabled = true;
    found.textContent = t("up_busy");
    try {
      const { devices, error, hint } = await api("GET", "sdr");
      fill(devices);
      found.className = hint ? "warn" : "";
      found.textContent = error || hint ? t("e_" + (error || hint)) : devices.length ? "" : t("sdrNone");
    } catch (err) { found.textContent = fail(err.message); }
    search.disabled = false;
  };
  const tap = h("select.i", { onchange: () => sort() }, options([["antenna", t("sdrAnt")], ["if", t("sdrIf")]], c.tap));
  const offset = number(c.offset), middle = number(c.if_freq), flip = tick(c.flip), direct = tick(c.direct);
  const auto = h("input", { type: "checkbox", checked: c.gain < 0, onchange: () => sort() }), gain = h("input", { type: "range", min: 0, max: 100, step: 1, value: c.gain < 0 ? 50 : c.gain, "aria-label": t("sdrGain") });
  const port = h("select.i"), portBox = field(t("sdrPort"), port), offsetBox = field(t("sdrOff"), offset), middleBox = field(t("sdrMid"), middle);
  const unit = s.sculan, plain = (value, attrs) => h("input.i", { value: value ?? "", maxlength: 200, autocomplete: "off", autocapitalize: "none", spellcheck: "false", ...attrs });
  const lanHost = plain(unit.host, { placeholder: "192.168.1.40" }), lanPort = number(unit.port), lanUser = plain(unit.user, { maxlength: 32 }), lanWord = plain("", { type: "password", autocomplete: "new-password", maxlength: 32, placeholder: unit.stored ? t("tpKept") : "" });
  const lanBox = h("div.stack.close", null, h("p", null, t("lanWire")), h("div.fields", null, field("SCU-LAN10 (IP)", lanHost), field("Port", lanPort), field(t("tpUser"), lanUser), field(t("pw"), visible(lanWord))), h("p", null, t("lanNote")));
  const usbBox = h("p", null, t("usbWire"));
  const flipBox = h("label.row", null, flip, t("sdrFlip")), directBox = h("label.row", null, direct, t("sdrDirect"));
  const gainText = h("strong"), gainBox = h("div.knob", null, h("div", null, h("label", null, auto, t("sdrAuto")), gainText), gain);
  const sort = () => {
    sources.hidden = !on.checked;
    rest.hidden = !on.checked || source() !== "sdr";
    lanBox.hidden = !on.checked || source() !== "lan";
    usbBox.hidden = !on.checked || source() !== "usb";
    addressBox.hidden = pick.value !== "rtl_tcp";
    offsetBox.hidden = tap.value === "if";
    middleBox.hidden = flipBox.hidden = tap.value !== "if";
    directBox.hidden = !(pick.value === "rtl_tcp" || pick.value.startsWith("driver=rtlsdr"));
    gain.disabled = auto.checked;
    gainText.textContent = auto.checked ? "" : gain.value + " %";
  };
  gain.addEventListener("input", sort);
  // The gain works at once, without saving, if the receiver is already in use.
  const gainNow = hold("sdrgain"), hear = () => { if (sdr.enabled && sdr.source === "sdr") gainNow.send(() => ({ dev: "sdr", cmd: "gain", value: c.gain = auto.checked ? -1 : Number(gain.value) })); };
  gain.addEventListener("input", hear);
  auto.addEventListener("change", hear);
  const full = h("p");
  live.push(() => {
    const l = sdr.level, there = sdr.status === "online" && sdr.source === "sdr" && l && l.peak !== null;
    full.hidden = !there;
    if (!there) return;
    full.textContent = `${t("sdrFull")}: ${String(l.peak).replace("-", "−")} dB${l.peak > -2 ? `, ${t("sdrOver")}` : ""}${l.stage === null || l.stage === undefined ? "" : `  (RF ${l.stage}, IF ${l.behind} dB)`}`;
    full.className = l.peak > -2 ? "warn" : "quiet";
  });
  on.addEventListener("change", sort);
  let ports = "";
  live.push(() => {
    const now = JSON.stringify(sdr.antennas);
    if (now === ports) return;
    ports = now;
    portBox.hidden = (sdr.antennas || []).length < 2;
    port.replaceChildren(...options((sdr.antennas || []).map((a) => [a, a]), c.antenna));
  });
  const status = h("p");
  live.push(() => { status.textContent = !sdr.enabled || sdr.source === "dx" ? "" : sdr.error ? t("e_" + sdr.error) : sdr.status === "online" ? (sdr.source === "sdr" ? t("sdrOk") : sdr.source === "lan" ? "SCU-LAN10: OK" : sdr.source === "usb" ? "FT-710 (USB): OK" : "") : t("st_connecting"); status.className = sdr.status === "online" ? "good" : ""; });
  const rest = h("div.stack.close", null, h("div.fields", null, field(t("sdrDev"), pick), addressBox), h("div.row", null, search, found), directBox,
    h("div.fields", null, field(t("sdrTap"), tap), offsetBox, middleBox, portBox), flipBox, h("p", null, t("sdrTapN")), h("p.warn", null, t("sdrWarn")), gainBox, full);
  fill([]);
  const box = card(t("scT"), t("save"), async () => {
    const chosen = pick.selectedOptions[0], net = pick.value === "rtl_tcp";
    const { lan: saved, ...answer } = await api("PUT", "sdr", { lan: { host: lanHost.value, port: lanPort.value, user: lanUser.value, password: lanWord.value }, scope: on.checked, source: source(), device: net ? "rtl_tcp=" + address.value.trim() : pick.value, name: net ? "rtl_tcp " + address.value.trim() : chosen?.textContent || "",
      tap: tap.value, offset: offset.value, if_freq: middle.value, flip: flip.checked, direct: direct.checked, gain: auto.checked ? -1 : Number(gain.value), antenna: port.value || c.antenna });
    s.sdr = Object.assign(c, answer);
    Object.assign(unit, saved);
    lanWord.value = "";
    lanWord.placeholder = unit.stored ? t("tpKept") : "";
    show();
  }, h("label.row", null, on, t("scT")), sources, rest, usbBox, lanBox, status, preview);
  // A small picture right here shows whether everything is right.
  const show = () => {
    preview.replaceChildren();
    Object.assign(sdr, { enabled: c.enabled, source: c.source, scope: c.scope }); // the server says the same in a moment
    if (c.enabled && setting === "snd") preview.append(...bandView()); else spectrum.close();
    update();
  };
  box.shown = () => { show(); look(); };
  return box;
}

/** The own accounts and those of the common logbook, one of them at a time. */
function thirdPages(kit, s) {
  const own = h("div.stack", null, thirdPartyCards(s, "own"), lotwCard(kit, s, "own"));
  if (!s.club_services || !s.club.call) return own;
  const club = h("div.stack", null, h("p.quiet", null, t("tpClub")), thirdPartyCards(s, "club"), lotwCard(kit, s, "club"));
  const mine = s.services;
  if (s.club.own?.club && !me.logs.some((l) => l.id === "own") && !(mine.qrz.stored || mine.hamqth.stored || mine.wavelog.ready || mine.clublog.ready || mine.qrzlog.ready || mine.lotw.stored || mine.lotw.ready)) return club; // the owner is the club, and there is nothing else
  const show = (common) => { own.hidden = common; club.hidden = !common; press(one, !common); press(two, common); };
  const one = h("button.b.small", { type: "button", onclick: () => show(false) }, `${t("lOwn")} (${(s.operator || s.station).call || called(me, me.user)})`);
  const two = h("button.b.small", { type: "button", onclick: () => show(true) }, `${t("lClub1")} (${s.club.call})`);
  const swap = h("div.row.netswap", { role: "group", "aria-label": t("logbook") }, one, two);
  // Of no use while everybody has only an own logbook, unless something is entered there.
  live.push(() => {
    const c = s.club_services;
    swap.hidden = !(s.club.own?.club || s.club.users.some((u) => u.log !== "own") || c.qrz.stored || c.hamqth.stored || c.wavelog.ready || c.clublog.ready || c.qrzlog.ready || c.lotw.stored || c.lotw.ready);
    if (swap.hidden) show(false);
  });
  show(false);
  return h("div.stack", null, swap, own, club);
}

const SERVICES = { qrz: "QRZ.com Callbook", qrzlog: "QRZ.com Logbook", hamqth: "HamQTH", wavelog: "Wavelog / Cloudlog", clublog: "Club Log", lotw: "LoTW" };
/** One panel for each service, with a button of its own. Named as in Wavelog, in every language. */
function thirdPartyCards(s, kind) { // own, club: the common logbook, ask: only for the addresses
  const part = kind === "club" ? "club_services" : "services", call = kind === "club" ? s.club.call : (s.operator || s.station).call, now = s[part];
  const text = (value, attrs) => h("input.i", { value: value || "", maxlength: 200, autocomplete: "off", autocapitalize: "none", spellcheck: "false", ...attrs });
  // Not a login to EasyRIG: the browser must not offer or overwrite its password.
  const secret = () => text("", { type: "password", autocomplete: "new-password" }), tick = (on) => h("input", { type: "checkbox", checked: on });
  const kept = (input, stored) => { input.value = ""; input.placeholder = stored ? t("tpKept") : ""; };
  const send = (input) => h("label.row", null, input, t("tpAuto")), caller = (value) => text(value || call, { maxlength: 20, autocapitalize: "characters" });
  /** inputs: what is sent to the station. show: after that, and at the beginning. */
  const panel = (key, inputs, show, ...content) => {
    show(now[key]);
    return card(SERVICES[key] + (kind === "club" ? `, ${call}` : ""), t("tpSave"), async () => {
      const values = Object.fromEntries(Object.entries(inputs).map(([name, input]) => [name, input.type === "checkbox" ? input.checked : input.value]));
      const answer = await api("PUT", "services?log=" + (kind === "club" ? "club" : "own"), { [key]: values }), word = answer.result[key];
      s[part] = answer.services;
      show(answer.services[key]);
      update();
      return !word ? "" : ["ok", "limited", "stored"].includes(word) ? t("s_" + word) : { wrong: t("s_" + word) };
    }, ...content);
  };
  const account = (key, ...more) => { const user = text(now[key].user, { maxlength: 60 }), password = secret(); return panel(key, { user, password }, (c) => kept(password, c.stored), ...more, h("div.fields", null, field(t("tpUser"), user), field(t("pw"), password))); };
  const addresses = [account("qrz", h("p", null, t("tpN")), h("p", null, t("tpQrz"))), account("hamqth")];
  const about = h("p.quiet.tpabout", null, `${t("tpStore")} ${t("tpDel")}`);
  if (kind === "ask") return [about, ...addresses];

  const book = { call: caller(now.qrzlog.call), key: secret(), auto: tick(now.qrzlog.auto) };
  const qrz = panel("qrzlog", book, (c) => kept(book.key, c.stored), h("div.fields", null, field(t("callsign"), book.call), field(t("tpKey"), book.key)), send(book.auto), h("p", null, t("tpQl")));

  const wave = { url: text(now.wavelog.url, { placeholder: "https://log.example.org", inputmode: "url" }), key: secret(), station: h("select.i"), auto: tick(now.wavelog.auto) }, place = field(t("tpLoc"), wave.station);
  const wavelog = panel("wavelog", wave, (c) => {
    kept(wave.key, c.stored);
    wave.url.value = c.url || wave.url.value;
    wave.station.replaceChildren(...options(c.stations.map((x) => [x.id, [x.name, x.call].filter(Boolean).join(", ")]), c.station));
    place.hidden = !c.stations.length;
  }, h("div.fields", null, field(t("tpUrl"), wave.url), field(t("tpKey"), wave.key), place), send(wave.auto), h("p", null, t("tpWl")), me.sim && h("p", null, t("tpSim")));

  const club = { call: caller(now.clublog.call), token: secret(), auto: tick(now.clublog.auto) }, old = h("p.warn", { hidden: true }, t("s_clnew"));
  const clublog = panel("clublog", club, (c) => { kept(club.token, c.stored); old.hidden = !c.old; }, h("div.fields", null, field(t("callsign"), club.call), field("API-Token", club.token)), old, send(club.auto), h("p", null, t("tpCl")));
  return [about, addresses[0], qrz, addresses[1], wavelog, clublog];
}

/** Where a QSO has been sent: a tick, or a button to send it by hand. */
const SENDS = { lotw: "LoTW", wavelog: "Wavelog", clublog: "Clublog", qrzlog: "QRZ" };
const SIGNS = {
  up: [["M7 18.500a4.500 4.500 0 0 1-.6-8.960A6 6 0 0 1 18 8.600a5 5 0 0 1-.5 9.900"], ["M12 21v-8.500M8.500 15.500L12 12l3.500 3.500"]],
  ok: [["M12 1.500a10.500 10.500 0 1 0 0 21a10.500 10.500 0 1 0 0-21z", "disc"], ["M7 12.500l3.500 3.500L17 9", "tick"]],
  wait: [["M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z"], ["M12 7.500V12l3 2"]],
  bad: [["M12 3.500L2.500 20h19z"], ["M12 10v4.500M12 17.300v.01"]],
};
function uploads(q, ready, after, tell) {
  return Object.entries(SENDS).filter(([key]) => q.uploads[key] || (ready || []).includes(key)).map(([key, name]) => {
    const [state, detail] = q.uploads[key] || [], kind = !state ? "up" : state === "ok" || state === "wait" ? state : "bad";
    const may = !["ok", "wait"].includes(kind) && (ready || []).includes(key) && !(me.sim && key !== "wavelog");
    const says = state ? `${name}: ${t("u_" + state)}${detail ? ` (${detail})` : ""}` : `${t("upSend")} ${name}`;
    return h("button.b.small.send." + kind, { type: "button", title: says, "aria-label": `${says}, ${q.call}`, "aria-disabled": may ? null : "true", onclick: async () => {
      if (!may) return;
      if (kind === "bad" && !confirm(`${q.call}, ${says}\n\n${t("upSend")} ${name}?`)) return;
      let words = "";
      try { await api("POST", inLog(`log/${q.id}/send`), { service: key }); } catch (err) { words = fail(err.message); }
      if (tell) tell(words); else if (words) alert(words);
      after();
    } }, name, g("svg", { viewBox: "0 0 24 24", width: 16, height: 16, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, ...SIGNS[kind].map(([d, part]) => g("path", { d, class: part || "" }))));
  });
}
const stoppedText = (stopped) => Object.entries(stopped).map(([service, detail]) => `${SERVICES[service]}: ${t("upStop")} (${detail})`).join(" ");

/** Address and name of the computer EasyRIG runs on. A new address only stays if an administrator comes back over it, see network.py. */
function networkCard(s) {
  const state = h("p", { role: "status" }), now = h("div.nwnow"), note = h("p.error.note", { role: "alert" }), rows = h("div.stack.close"), rename = h("div.stack.close");
  const url = (host) => `https://${host}${location.port ? ":" + location.port : ""}`, mask = (n) => [0, 1, 2, 3].map((i) => 256 - 2 ** (8 - Math.max(0, Math.min(8, n - 8 * i)))).join(".");
  const box = h("section.panel", null, h("h1", null, t("nwT")), now, state, rows, rename, note);
  let net = null, timer = 0, chosen = "";
  const send = async (body, question) => {
    if (!confirm(question)) return;
    note.textContent = "";
    try { net = await api("PUT", "network", body); if (!net.rows?.some((r) => r.auto)) rows.dataset.now = ""; show(); wait(1500); } catch (err) { note.textContent = fail(err.message); }
  };
  const field4 = (value, name) => h("input.i", { value: value || "", maxlength: 60, inputmode: "decimal", autocomplete: "off", spellcheck: "false", placeholder: name || null });
  const form = (row) => {
    const auto = h("select.i", { onchange: () => fixed() }, options([["auto", t("nwAuto")], ["fix", t("nwFix")]], row.auto ? "auto" : "fix"));
    const ip = field4(row.address || row.now), size = h("select.i", null, options(Array.from({ length: 23 }, (_, i) => 30 - i).map((n) => [String(n), `${mask(n)} (/${n})`]), String(row.auto ? row.prefix : row.fixed))), router = field4(row.gateway), dns = field4(row.dns.join(", "), t("nwDnsN"));
    const pick = net.rows.length > 1 && h("select.i", { onchange: () => { chosen = pick.value; rows.dataset.now = ""; show(); } }, options(net.rows.map((r) => [r.id, title(r)]), row.id));
    const parts = h("div.fields.slim", null, field(t("nwIp"), ip), field(t("nwMask"), size), field(t("nwRouter"), router)), fixed = () => { parts.hidden = auto.value === "auto"; };
    fixed();
    return h("form.stack.close", { onsubmit: (e) => {
      e.preventDefault();
      const own = auto.value === "fix", body = { id: row.id, auto: !own, address: ip.value, prefix: Number(size.value), gateway: router.value, dns: dns.value.split(/[\s,;]+/).filter(Boolean) };
      send(body, t("nwQ").replace("{url}", url(own ? ip.value.trim() : "easyrig.local")));
    } }, h("div.fields.slim", null, pick && field(t("nwWhich"), pick), field(t("nwHow"), auto)), parts, h("div.fields.slim", null, field("DNS", dns)), row.kind === "wlan" && h("p.quiet", null, t("nwWlan")), h("div.row", null, h("button.b.main", { type: "submit" }, t("nwDo"))));
  };
  const title = (r) => `${r.kind === "wlan" ? "WLAN" : "LAN"} (${r.device}${r.kind === "wlan" ? ", " + r.name : ""})`;
  const settle = (what) => h("button.b.small", { type: "button", onclick: () => { api("POST", "network/" + what, {}).catch(() => {}); wait(1000); } }, t(what === "keep" ? "nwKeep" : "nwUndo"));
  const show = () => {
    const list = net.rows || [], st = net.state || {}, trying = st.word === "trying" && st.until > Date.now() / 1000 - 60;
    now.replaceChildren(...(list.length ? list.map((r) => h("div", null, h("span.quiet", null, `${t("nwNow")}, ${title(r)}`), h("strong.nwip", null, r.now || "–"), h("span", null, [r.auto ? "DHCP" : t("nwFix"), `${t("nwMask")} ${mask(r.prefix)}`, r.gateway && `${t("nwRouter")} ${r.gateway}`, r.servers.length && `DNS ${r.servers.join(", ")}`, r.mac && `MAC ${r.mac}`].filter(Boolean).join(" · "))))
      : [h("div", null, h("span.quiet", null, t("nwNow")), h("strong.nwip", null, (net.addresses || []).filter((a) => !a.includes(":")).join(", ") || "–"))]));
    state.className = { kept: "good", named: "good", used: "error", failed: "error", back: "warn", trying: "warn" }[st.word] || "";
    const recent = st.word === "trying" || !st.time || Date.now() / 1000 - st.time < 3600, clockAt = (n) => new Date(n * 1000).toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
    const target = url(st.word === "named" ? st.name + ".local" : st.address || "easyrig.local");
    const words = !recent || !st.word || st.word === "trying" && !trying ? "" : t({ kept: "nwKept", named: "nwNamed", used: "nwUsed", failed: "nwBad", back: "nwWas", trying: "nwTry" }[st.word]).replace("{ip}", st.address || "").replace("{time}", trying ? clockAt(st.until) : "");
    const [before, after] = words.split("{url}");
    state.replaceChildren(before || "", after === undefined ? "" : h("a", { href: target }, target), after || "", ...(trying ? [" ", settle("keep"), " ", settle("back")] : []));
    state.hidden = !words;
    const row = list.find((r) => r.id === chosen) || list[0], look = JSON.stringify([net.can, trying, row]);
    if (rows.dataset.now !== look) {
      rows.dataset.now = look;
      rows.replaceChildren(...(!net.can ? [h("p", null, t("sysMac"))] : trying ? [] : row ? [form(row)] : [h("p.warn", null, t(net.outside ? "nwOut" : "nwNm"))]));
      const name = h("input.i.nwname", { value: net.host, maxlength: 63, autocomplete: "off", autocapitalize: "none", spellcheck: "false" });
      rename.replaceChildren(...(!net.can || trying ? [] : [h("h2", null, t("nwName")), h("p", null, t("nwNameN")), h("form.row", { onsubmit: (e) => { e.preventDefault(); send({ name: name.value }, t("nwNameQ").replace("{url}", url(name.value.trim().toLowerCase() + ".local"))); } }, name, h("button.b", { type: "submit" }, t("nwRename")))]));
    }
    if (trying) wait(3000);
  };
  const wait = (ms) => { clearTimeout(timer); timer = setTimeout(load, ms); };
  const load = async () => {
    if (net && !box.isConnected) return;
    try { net = await api("GET", "network"); show(); } catch (err) { if (net) wait(3000); else note.textContent = fail(err.message); } // while the address changes there is no answer
  };
  load();
  return box;
}

/** Access from outside the local network. */
function remoteCard(s) {
  const on = h("input", { type: "checkbox", checked: s.remote.enabled }), url = h("input.i", { type: "text", inputmode: "url", maxlength: 300, value: s.remote.url || "", placeholder: "https://example.dyndns.org:8443", autocomplete: "off", autocapitalize: "none", spellcheck: "false" }), you = h("p"), people = h("div.users");
  const show = () => {
    you.textContent = `${t("remYou")} ${t("rem_" + s.remote.you)}.`;
    people.replaceChildren(...s.remote.people.map((p) => h("div.row.apart", null, h("strong", null, called(me, p.user)), h("span", null, `${t("rem_" + p.from)}, ${p.address}`))));
  };
  show();
  return card(h("h1", null, t("remT")), t("save"), async () => {
    try { s.remote = await api("PUT", "remote", { enabled: on.checked, url: url.value }); url.value = s.remote.url; } catch (err) { on.checked = s.remote.enabled; throw err; }
    show();
    update();
  }, h("label.row", null, on, t("remOn")), h("p", null, t("remN")), field(t("remUrl"), url), h("p.quiet", null, t("remUrlN")),
  h("div.advice", null, h("h2", null, t("remVpnT")), h("p", null, t("remVpn")), h("p.error", null, h("strong", null, t("remPort")))),
  h("p", null, t("remUsr")), h("h2", null, t("remNow")), you, people, h("p", null, t("remHow")));
}

/** Who wants in from the internet has to do the second step. */
function secondRule(s) {
  const on = h("input", { type: "checkbox", checked: s.remote.mfa.on }), vpn = h("input", { type: "checkbox", checked: s.remote.mfa.vpn }), label = h("input.i", { maxlength: 24, autocomplete: "off", spellcheck: "false" }), without = h("p");
  const show = () => {
    const names = s.remote.mfa.without;
    on.checked = s.remote.mfa.on;
    vpn.checked = s.remote.mfa.vpn;
    label.value = s.remote.mfa.name;
    label.placeholder = s.remote.mfa.usual;
    without.hidden = !names.length;
    without.className = s.remote.mfa.on ? "warn" : "quiet";
    without.textContent = `${t("mfaNone")} ${names.join(", ")}`;
  };
  show();
  return card(h("h1", null, t("mfaT")), t("save"), async () => {
    try { s.remote.mfa = await api("PUT", "mfa", { on: on.checked, vpn: vpn.checked, name: label.value }); } finally { show(); }
    me.mfa = { ...me.mfa, must: s.remote.mfa.on };
  }, h("p", null, t("mfaN")), h("label.row", null, on, t("mfaMust")), h("label.row", null, vpn, t("mfaVpn")), h("p", null, t("mfaMustN")), without, h("div.fields.slim", null, field(t("mfaName"), label)), h("p.quiet", null, t("mfaNameN")));
}

/** For a user: only what he needs so that his browser trusts EasyRIG. */
const certificateCard = () => h("section.panel", null, h("h2", null, t("access")), h("p", null, t("tlsNote")), h("div", null, h("a.b", { href: "/api/easyrig-ca.crt", download: "easyrig-ca.crt" }, t("tlsGet"))));

/** Certificates from Let's Encrypt: switched on once, after that EasyRIG gets and renews them itself. */
function certificateKeeper(s, changed) {
  const a = s.tls.acme, on = h("input", { type: "checkbox", checked: a.on }), ip = h("input", { type: "checkbox", checked: a.ip }), agreed = h("input", { type: "checkbox", checked: a.agreed });
  const outside = (() => { try { return new URL(s.remote.url).hostname; } catch { return ""; } })();
  const names = h("input.i", { type: "text", maxlength: 800, autocomplete: "off", autocapitalize: "none", spellcheck: "false", placeholder: "station.example.org", value: a.names.join(", ") || (/^[a-z0-9.-]+\.[a-z]{2,}$/i.test(outside) ? outside : "") });
  const state = h("div.stack.close"), rest = h("div.stack.close");
  const line = (own, slot) => (own && a.on && (slot === "ip" ? s.tls.acme.ip : s.tls.acme.names.length) ? [h("p.good", null, `${own.names.join(", ")}: ${t("tlsUntil")} ${dayOf(own.until)}. ${t("leNext")}`)] : []);
  const show = () => {
    const now = s.tls.acme;
    a.on = now.on;
    rest.hidden = !on.checked;
    state.replaceChildren(...(now.busy ? [h("p", null, t("leBusy"))] : []), ...line(s.tls.own, "own"), ...line(s.tls.ip, "ip"),
      ...(now.busy ? [] : Object.values(now.trouble).map((x) => h("p.warn", null, fail(x.error), x.detail ? ` (${x.detail})` : ""))));
  };
  const follow = async () => { // the first one takes some seconds
    while (s.tls.acme.busy && state.isConnected) {
      await new Promise((done) => setTimeout(done, 2000));
      try { s.tls = await api("GET", "certificate"); } catch { continue; }
      show();
      changed();
    }
  };
  on.addEventListener("change", show);
  show();
  setTimeout(follow);
  return card(h("h2", null, t("leT")), t("save"), async () => {
    s.tls = await api("PUT", "certificate", { on: on.checked, names: names.value, ip: ip.checked, agreed: agreed.checked });
    show();
    changed();
    follow();
  }, h("p", null, t("leN")), h("label.row", null, on, t("leOn")), (() => {
    rest.append(field(t("leNames"), names), h("label.row", null, ip, t("leIp")), h("p", null, t("lePort").replace("{https}", s.tls.acme.ports[0]).replace("{http}", s.tls.acme.ports[1] || "–")), h("p.quiet", null, t("leLocal")),
      h("label.row", null, agreed, h("span", null, `${t("leAgree")} `, h("a", { href: "https://letsencrypt.org/repository/", target: "_blank", rel: "noopener noreferrer" }, "letsencrypt.org"))));
    return rest;
  })(), state);
}

/** A certificate of his own, for the address from outside. */
function certificateUpload(s, changed) {
  const now = h("div.stack.close"), files = h("input", { type: "file", multiple: true, accept: ".pem,.crt,.cer,.key,.pfx,.p12,.der", hidden: true, onchange: () => { chosen.textContent = [...files.files].map((f) => f.name).join(", "); } });
  const chosen = h("span.quiet"), word = h("input.i", { type: "password", autocomplete: "off", maxlength: 200 });
  const show = () => {
    const own = s.tls.own;
    now.replaceChildren(...(own ? [h("p" + (own.days <= 21 ? ".warn" : ".good"), null, own.days <= 21 ? soonOver(own) : `${t("tlsUntil")} ${dayOf(own.until)}`), h("p", null, `${t("valid")}: ${own.names.join(", ")}`), h("p", null, `${t("tlsBy")}: ${own.by}`), own.alone && h("p.warn", null, t("tlsChain")),
      h("div", null, h("button.b", { type: "button", onclick: async () => { if (!confirm(t("tlsDropQ"))) return; try { s.tls = await api("DELETE", "certificate"); show(); changed(); } catch (err) { alert(fail(err.message)); } } }, t("del")))].filter(Boolean) : []));
  };
  show();
  shown.push(show);
  const read = (file) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] || ""); r.onerror = no; r.readAsDataURL(file); });
  return card(h("h2", null, t("tlsOwnT")), t("tlsUp"), async () => {
    if (!files.files.length) throw new Error("tls_cert");
    s.tls = await api("POST", "certificate", { files: await Promise.all([...files.files].map(read)), password: word.value });
    files.value = word.value = chosen.textContent = "";
    show();
    changed();
  }, h("p", null, t("tlsOwnN")), now, h("p", null, t("tlsPickN")), h("div.row", null, h("button.b", { type: "button", onclick: () => files.click() }, t("tlsPick")), files, chosen), h("div.fields.slim", null, field(t("tlsPass"), visible(word))));
}

let shown = []; // the two cards draw the same certificate
function certificates(s) {
  shown = [];
  const box = h("div.stack"), again = () => shown.forEach((draw) => draw()), keeper = () => certificateKeeper(s, again);
  const upload = certificateUpload(s, () => { const old = box.firstChild, now = keeper(); old.replaceWith(now); });
  box.append(keeper(), upload);
  return box;
}

function accessCard(s) {
  const until = dayOf(s.tls.until);
  return h("div.stack", null, h("section.panel", null, h("h1", null, t("access")), h("p.good", null, t("tlsOn")), h("p", null, `${t("tlsUntil")} ${until}`),
    h("p", null, `${t("valid")}: ${s.tls.names.filter((n) => !["localhost", "127.0.0.1", "::1"].includes(n)).join(", ")}`),
    h("p", null, t("tlsNote")), h("div.row", null, h("a.b.main", { href: "/api/easyrig-ca.crt", download: "easyrig-ca.crt" }, t("tlsGet"))),
    h("div", null, h("div.quiet", null, t("finger")), h("div.finger", null, s.tls.fingerprint))), certificates(s));
}

/** How far an update is. The server knows the steps; within a step the bar creeps towards its end and never goes back. */
function progressBar() {
  const fill = h("div"), text = h("strong"), box = h("div.progress", { role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, hidden: true }, h("div.track", null, fill), text);
  let at = 0, range = null, since = 0, timer = 0;
  const paint = () => {
    fill.style.width = at + "%";
    text.textContent = Math.floor(at) + " %";
    box.setAttribute("aria-valuenow", Math.floor(at));
  };
  const creep = () => {
    if (!box.isConnected) { clearInterval(timer); timer = 0; return; }
    at = Math.min(99, Math.max(at, range[0] + (range[1] - range[0]) * (1 - Math.exp(-(performance.now() - since) / 45000))));
    paint();
  };
  /** now: [reached, end of this step] or null; failed: stands still in red. */
  const show = (now, failed) => {
    box.hidden = !now && !(failed && at);
    box.classList.toggle("bad", !!failed);
    if (now) {
      if (!range) at = 0;
      if (!range || range[0] !== now[0] || range[1] !== now[1]) { range = now; since = performance.now(); }
      if (!timer) timer = setInterval(creep, 250);
      creep();
      return;
    }
    clearInterval(timer);
    timer = 0;
    range = null;
    if (!failed) at = 0;
  };
  return { box, show, restarting: () => { if (range && range[0] >= 88) show([Math.max(range[0], 92), 99]); } };
}

/** Updates of EasyRIG itself. */
function updateCard() {
  const status = h("p", { role: "status" }), note = h("p.error.note", { role: "alert" }), last = h("p"), why = h("p.quiet"), news = h("div.changes"), keep = h("p", null, t("up_note"));
  const search = h("button.b", { type: "button", onclick: () => check() }, t("up_check"));
  const go = h("button.b.main", { type: "button", onclick: () => run("install") }, t("up_go"));
  const bar = progressBar(), channel = h("p.warn", { hidden: true }, t("knOn"));
  let timer = 0;
  const show = (info) => {
    const busy = info.state && info.state !== "failed", newer = info.news.length > 0;
    status.className = newer || busy ? "" : "good";
    status.textContent = busy ? `${t("up_run")} ${t("up_" + info.state)}` : newer ? `${t("up_new")} ${info.latest}${info.untested ? ` (${t("knTag")})` : ""}` : info.back ? `${t("knBack")} ${info.back}` : info.latest ? t("up_ok") : "";
    channel.hidden = !info.testing;
    go.textContent = t(info.back ? "knGo" : "up_go");
    bar.show(busy ? info.progress || [0, 3] : null, info.state === "failed");
    const [german, english, line] = info.reason || [];
    why.textContent = info.state === "failed" && english ? [lang === "de" ? german : english, line].filter(Boolean).join(" ") : "";
    note.textContent = info.state === "failed" ? t(info.git ? "e_git" : "up_failed") : newer && !info.possible ? t("e_manual") : "";
    last.textContent = info.checked ? `${t("up_last")} ${new Date(info.checked * 1000).toLocaleString(lang)}` : "";
    news.replaceChildren(...changeList(info.news));
    keep.hidden = go.hidden = !(newer || info.back) || !info.possible || busy;
    search.hidden = busy;
    clearTimeout(timer);
    if (busy) timer = setTimeout(watch, 2000);
  };
  const watch = async () => {
    if (!status.isConnected) return;
    try { show(await api("GET", "update")); } catch { bar.restarting(); timer = setTimeout(watch, 2000); } // restarting
  };
  const run = async (what) => {
    search.disabled = go.disabled = true;
    try { show(await api("POST", "update/" + what)); }
    catch (err) { status.textContent = ""; note.textContent = fail(err.message); }
    search.disabled = go.disabled = false;
  };
  const check = () => { status.className = ""; status.textContent = t("up_busy"); note.textContent = ""; return run("check"); };
  api("GET", "update").then((info) => {
    show(info);
    // Opening the tab looks for updates, but not more than once an hour.
    if (!info.state && Date.now() / 1000 - info.checked > 3600) check();
  }).catch(() => {});
  return h("section.panel", null, h("h2", null, t("sysUpOwn")), h("p", null, `Version ${me.version}`), channel, status, bar.box, news, keep, h("div.row", null, go, search), last, note, why);
}

const megabytes = (n) => (n >= 1e9 ? (n / 1e9).toLocaleString(lang, { maximumFractionDigits: 1 }) + " GB" : Math.round(n / 1e6) + " MB");

/** Load of the computer; asked only while the tab is open. */
function loadCard(onPackages) {
  const rows = h("div.load"), past = [], chart = h("canvas.past", { width: 600, height: 60, "aria-hidden": "true" }), warn = h("p.error", { role: "alert", hidden: true }), rest = h("p");
  const bar = (label, percent, text, high = 90) => {
    const fill = h("div");
    fill.style.width = Math.min(100, Math.max(0, percent)) + "%";
    fill.style.background = percent >= high ? "var(--bad)" : percent >= high * 0.8 ? "var(--accent)" : "var(--good)";
    return [h("span", null, label), h("div.track", null, fill), h("strong", null, text)];
  };
  const show = ({ load, packages }) => {
    onPackages(packages);
    past.push(load.cpu);
    if (past.length > 100) past.shift(); // five minutes
    const [ram, all] = load.memory, [used, size] = load.disk;
    rows.replaceChildren(...bar(t("ldCpu"), load.cpu, Math.round(load.cpu) + " %"), ...bar(t("ldRam"), 100 * ram / all, `${megabytes(ram)} / ${megabytes(all)}`), ...bar(t("ldDisk"), 100 * used / size, `${megabytes(used)} / ${megabytes(size)}`),
      ...(load.heat === null ? [] : bar(t("ldHeat"), load.heat, load.heat + " °C", 80)), ...bar("EasyRIG", load.own, `${load.own.toLocaleString(lang)} %, ${megabytes(load.own_memory)}`));
    const hours = Math.floor(load.uptime / 3600), rate = (n) => (n * 8 / 1000).toLocaleString(lang, { maximumFractionDigits: 0 }) + " kbit/s";
    rest.textContent = `${t("ldNet")}: ↓ ${rate(load.down)}, ↑ ${rate(load.up)}. ${t("ldUp")}: ${hours > 47 ? `${Math.floor(hours / 24)} d ${hours % 24} h` : `${hours} h ${Math.floor(load.uptime / 60) % 60} min`}`;
    warn.replaceChildren(...load.warn.map((w) => h("span", null, t("ld_" + w) + " ")));
    warn.hidden = !load.warn.length;
    const c = chart.getContext("2d");
    c.clearRect(0, 0, 600, 60);
    c.fillStyle = getComputedStyle(chart).color;
    past.forEach((v, i) => { const y = Math.max(1, v * 0.6); c.fillRect(600 - (past.length - i) * 6, 60 - y, 5, y); });
  };
  const box = h("section.panel", null, h("h2", null, t("ldT")), warn, rows, chart, rest);
  const ask = async () => {
    if (box.isConnected && !box.closest("[hidden]") && !document.hidden) await api("GET", "system").then(show).catch(() => {}); // restarting
    if (box.isConnected) setTimeout(ask, 3000);
  };
  setTimeout(ask);
  return box;
}

/** Updates of the operating system. */
function packageCard() {
  const status = h("p", { role: "status" }), note = h("p.error.note", { role: "alert" }), log = h("pre.log-lines", { hidden: true }), bar = progressBar();
  const run = (action) => async () => {
    if (action === "upgrade" && !confirm(t("sysUpQ"))) return;
    try { await api("POST", "system/" + action); note.textContent = ""; status.textContent = t("sys_refresh"); look.disabled = go.disabled = true; } catch (err) { note.textContent = fail(err.message); }
  };
  const look = h("button.b", { type: "button", onclick: run("refresh") }, t("up_check")), go = h("button.b.main", { type: "button", hidden: true, onclick: run("upgrade") }, t("up_go"));
  const show = (p) => {
    const busy = ["refresh", "upgrade"].includes(p.state);
    look.disabled = go.disabled = busy;
    go.hidden = !p.count && p.state !== "upgrade";
    status.className = p.count === 0 && !busy ? "good" : "";
    status.textContent = busy ? t("sys_" + p.state) : p.count === null ? t("sysUpNone") : p.count ? `${t("sysUpNew")} ${p.count}` : t("sysUpOk");
    note.textContent = p.state === "failed" ? t("sysUpBad") : p.restart && !busy ? t("sysUpBoot") : "";
    bar.show(busy ? p.progress || [0, 3] : null, p.state === "failed");
    log.hidden = !(busy || p.state === "failed") || !p.log.length;
    log.textContent = p.log.join("\n");
  };
  return { box: h("section.panel", null, h("h2", null, t("sysUpSys")), status, bar.box, h("div.row", null, go, look), log, note), show };
}

/** The computer: load, updates, restart, power off, terminal. */
function systemCards(s) {
  const system = s.system;
  const note = h("p.note", { role: "status" });
  const ask = (action, key) => h("button.b", { type: "button", onclick: async () => {
    if (!confirm(t(key + "Q"))) return;
    try { await api("POST", "system/" + action); note.className = "note good"; note.textContent = t(key + "Ok"); }
    catch (err) { note.className = "note error"; note.textContent = fail(err.message); }
  } }, t(key));
  const head = h("section.panel", null, h("h1", null, "SYSTEM"), h("p", null, system.name), !system.installed && h("p", null, t("sysMac")));
  if (!system.installed) return h("div.stack", null, head, updateCard()); // the rest needs what install.sh sets up
  const packages = packageCard();
  return h("div.stack", null, head, loadCard(packages.show), h("div.cols", null, updateCard(), packages.box),
    h("section.panel", null, h("h2", null, t("sysPower")), h("div.row", null, ask("reboot", "sysBoot"), me.leave ? h("button.b", { type: "button", onclick: () => leaveWindow(true) }, t("sysOff")) : ask("poweroff", "sysOff")), h("p", null, t("sysOffN")), note, me.leave && leaveSwitch()),
    diaryCard(),
    h("section.panel", null, h("h2", null, "Terminal"), h("p", null, t("sysTermN")), system.terminal ? null : h("p.warn", null, t("e_sys_no")),
      h("div", null, h("a.b" + (system.terminal ? ".main" : ""), { href: "/terminal#" + lang, target: "_blank", rel: "noopener" }, t("sysTerm")))));
}

/** The log file: to the own computer or by mail to whoever shall look at it. */
function diaryCard() {
  const to = h("input.i", { type: "email", required: true, maxlength: 254, autocomplete: "email", spellcheck: "false" }), told = h("p.note", { role: "status" }), post = h("button.b", { type: "submit" }, t("diaryMail"));
  const byMail = h("form.lgmail", { hidden: true, onsubmit: async (e) => {
    e.preventDefault();
    post.disabled = true;
    told.className = "note";
    told.textContent = t("lgMailing");
    try {
      const r = await api("POST", "diary/mail", { to: to.value, lang });
      told.className = "note good";
      told.textContent = `${t("diary")}: ${t("lgMailed")} ${r.to}`;
    } catch (err) {
      told.className = "note error";
      told.textContent = [fail(err.message), err.detail && `(${err.detail})`].filter(Boolean).join(" ");
    }
    post.disabled = false;
  } }, field(t("tpMail"), to), post), noMail = h("p.quiet", { hidden: true }, t("e_lg_nomail"));
  api("GET", "log/mail").then((r) => { to.value = r.to; byMail.hidden = !r.ready; noMail.hidden = r.ready; }).catch(() => {});
  return h("section.panel", null, h("h2", null, t("diary")), h("p", null, t("diaryN")), h("div", null, h("a.b", { href: "/api/diary", download: "easyrig-log.txt" }, t("diaryGet"))), byMail, noMail, told);
}

function leaveSwitch() {
  const on = h("input", { type: "checkbox", checked: me.leave.ask, onchange: async () => { try { me.leave = await api("PUT", "leave", { ask: on.checked }); } catch (err) { on.checked = me.leave.ask; alert(fail(err.message)); } } });
  return h("div.stack.close", null, h("label.row", null, on, t("lvAsk")), h("p", null, t("lvAskN")));
}

/** All settings as a file, with passwords only on demand. */
function exportCard() {
  const secrets = h("input", { type: "checkbox", onchange: () => { ask.hidden = !secrets.checked; own.required = secrets.checked; own.value = ""; } });
  const own = h("input.i", { type: "password", autocomplete: "current-password" });
  const ask = h("div.stack.close", { hidden: true }, h("p.warn", null, t("exW")), h("div.fields", null, field(t("exOwn"), visible(own))));
  return card(h("h2", null, t("exT")), t("exB"), async () => {
    const data = await api("POST", "export", { passwords: secrets.checked, password: own.value });
    own.value = "";
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" })), day = new Date();
    const link = h("a", { href: url, download: `easyrig-settings-${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}.json` });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    return t("exD");
  }, h("p", null, t("exN")), h("p", null, t("exNot")), h("label.row", null, secrets, t("exP")), ask);
}

/** What restore.py names as not taken over. */
const partNames = (skipped) => {
  const names = { rig: "Transceiver", rotor: "Rotor", ant: t("antenna"), snd: t("tSnd"), cam: "Webcam", tx: t("tTx"), cw: "CW", eq: t("eqT"), ft: "FT8", rtty: "RTTY", psk: "PSK", sstv: "SSTV", me: t("myAccount"), third: "Third Party Integration", wl: "Winlink", modems: "Modems", dx: "DX-Cluster", club: t("users"), mail: t("mailT") };
  return skipped.map((s) => names[s.part] + (s.user ? ` (${s.user === "club" ? t("clubCall") : s.user})` : "")).join(", ");
};
/** Everything may be different after a restart, so load the page again as soon as EasyRIG is back. */
const comeBack = () => setTimeout(async function back() { try { await api("GET", "me"); reload(); } catch { setTimeout(back, 1500); } }, 5000);

/** The daily copies, and the one on a USB stick. */
function backupCard() {
  const status = h("p", { role: "status" }), stick = h("p"), note = h("p.error.note", { role: "alert" }), when = (s) => new Date(s * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
  const on = h("input", { type: "checkbox", onchange: async () => { try { show(await api("PUT", "backup", { stick: on.checked })); } catch (err) { on.checked = !on.checked; note.textContent = fail(err.message); } } });
  const extra = h("div.stack.close", { hidden: true }, h("label.row", null, on, t("bkStick")), h("p", null, t("bkStickN")), stick);
  const now = h("button.b", { type: "button", onclick: async () => {
    now.disabled = true;
    note.textContent = "";
    status.textContent = "…";
    try { show(await api("POST", "backup", {})); } catch (err) { note.textContent = fail(err.message); await api("GET", "backup").then(show).catch(() => {}); }
    now.disabled = false;
  } }, t("bkNow"));
  let timer = 0;
  const show = (b) => {
    status.className = b.days.length ? "good" : "";
    status.textContent = b.days.length ? `${t("bkLast")} ${when(b.when)} (${t("bkDays")} ${b.days.length})` : t("bkNone");
    note.textContent = b.error ? fail(b.error) : "";
    extra.hidden = b.stick === null;
    on.checked = !!b.stick;
    const last = b.last;
    stick.hidden = !b.stick || (!last && !b.busy);
    stick.className = b.busy ? "" : last?.word === "ok" ? "good" : "warn";
    stick.textContent = b.busy ? "…" : !last ? "" : last.word === "ok" ? `${t("bkOk")} ${when(last.when)}${last.name ? ` (${last.name})` : ""}` : t({ none: "bkNoS", full: "bkFull", failed: "bkBad" }[last.word]);
    clearTimeout(timer);
    if (b.busy || (b.stick && last && Date.now() / 1000 - b.when < 60)) timer = setTimeout(() => { if (status.isConnected) api("GET", "backup").then(show).catch(() => {}); }, 2000);
  };
  api("GET", "backup").then(show).catch(() => {});
  return h("section.panel", null, h("h2", null, t("bkT")), h("p", null, t("bkN")), status, h("div", null, now), extra, note);
}

/** Sets of settings on this computer: one for home, one for the station of a friend. */
function setsCard() {
  const rows = h("div.sets"), note = h("p.note", { role: "status" }), name = h("input.i", { maxlength: 40, required: true, placeholder: t("stName") }), add = h("button.b.main", { type: "submit" }, t("stSave"));
  const tell = (text, bad) => { note.textContent = text; note.className = bad ? "note error" : "note good"; };
  let busy = false;
  const act = async (work, done) => {
    if (busy) return;
    busy = true;
    try { const answer = await work(); if (answer.sets) show(answer); tell(done(answer)); } catch (err) { tell(fail(err.message), true); }
    busy = false;
  };
  const show = ({ sets, active }) => rows.replaceChildren(...(sets.length ? sets.map((s) => {
    const last = s.id === "before", title = last ? t("stLast") : s.name;
    return h("div.setrow", null, h("div", null, h("strong", null, title), s.id === active && h("span.tag", null, t("stNow")),
      h("div.quiet", null, [s.call, s.locator, s.rig, new Date(s.saved * 1000).toLocaleString(lang, { dateStyle: "short", timeStyle: "short" })].filter(Boolean).join(", "))),
      h("div.row", null, h("button.b.small.main", { type: "button", onclick: () => confirm(`${title}: ${t("stLoadQ")}`) && act(() => api("POST", `sets/${s.id}/load`), (r) => { comeBack(); return t("stDone") + (r.skipped.length ? ` ${t("imSkip")} ${partNames(r.skipped)}` : ""); }) }, t("stLoad")),
        !last && h("button.b.small", { type: "button", title: t("stOverN"), onclick: () => confirm(`${title}: ${t("stOverQ")}`) && act(() => api("POST", "sets", { id: s.id }), () => t("stSaved")) }, t("stOver")),
        icon("del", `${t("del")}: ${title}`, () => confirm(`${title}: ${t("stDelQ")}`) && act(() => api("DELETE", "sets/" + s.id), () => ""))));
  }) : [h("p.quiet", null, t("stNone"))]));
  const form = h("form.row.newset", { onsubmit: (e) => { e.preventDefault(); act(() => api("POST", "sets", { name: name.value }), () => { name.value = ""; return t("stSaved"); }); } }, name, add);
  name.setAttribute("aria-label", t("stName"));
  api("GET", "sets").then(show).catch((err) => tell(fail(err.message), true));
  return h("section.panel", null, h("h2", null, t("stT")), h("p", null, t("stN")), h("p", null, t("stKeep")), rows, form, note);
}

/** Takes over a file from exportCard(): first shows what is in it, then asks for the password. */
function importCard() {
  const note = h("p.note", { role: "status" }), own = h("input.i", { type: "password", autocomplete: "current-password", required: true }), found = h("div.stack.close"), go = h("button.b.main", { type: "submit" }, t("imB"));
  const ask = h("form.stack.close", { hidden: true }, found, h("div.fields", null, field(t("exOwn"), visible(own))), h("div", null, go));
  let file = null;
  const tell = (text, bad) => { note.textContent = text; note.className = bad ? "note error" : "note good"; };
  const pick = h("input", { type: "file", accept: ".json,application/json", hidden: true, onchange: async () => {
    const chosen = pick.files[0];
    pick.value = own.value = "";
    if (!chosen) return;
    ask.hidden = true;
    tell("");
    try {
      if (chosen.size > 2e7) throw new Error("imp_file");
      try { file = JSON.parse(await chosen.text()); } catch { throw new Error("imp_file"); }
      const r = await api("POST", "import", { file });
      found.replaceChildren(h("p", null, h("strong", null, [r.call, `EasyRIG ${r.version}`, r.created && new Date(r.created).toLocaleString(lang)].filter(Boolean).join(", "))),
        h("p", null, t(r.passwords ? "imWith" : "imNone")), r.users.length ? h("p", null, `${t("users")}: ${r.users.join(", ")}`) : "", r.missing.length ? h("p.warn", null, `${t("imMiss")} ${r.missing.join(", ")}`) : "",
        r.skipped.length ? h("p.warn", null, `${t("imSkip")} ${partNames(r.skipped)}`) : "");
      ask.hidden = false;
      own.focus();
    } catch (err) { tell(fail(err.message), true); }
  } });
  ask.addEventListener("submit", async (e) => {
    e.preventDefault();
    go.disabled = true;
    try {
      await api("POST", "import", { file, apply: true, password: own.value });
      own.value = "";
      ask.hidden = true;
      tell(t("imDone"));
      comeBack();
    } catch (err) { tell(fail(err.message), true); }
    go.disabled = false;
  });
  return h("section.panel", null, h("h2", null, t("imT")), h("p", null, t("imN")), h("p", null, t("imKeep")), h("div", null, h("button.b", { type: "button", onclick: () => pick.click() }, t("imFile")), pick), ask, note);
}

function passwordCard() {
  const make = (kind) => h("input.i", { type: "password", autocomplete: kind, required: true }), old = make("current-password"), one = make("new-password"), two = make("new-password");
  const box = card(h("h2", null, t("pw")), t("pwChange"), async () => {
    if (one.value !== two.value) throw new Error("same");
    await api("POST", "password", { old: old.value, new: one.value });
    old.value = one.value = two.value = "";
    return t("pwDone");
  }, field(t("pwOld"), visible(old)), field(t("pwNew"), visible(one)), field(t("pwAgain"), visible(two)));
  return box;
}

/** What the app on the phone needs, and the field for its first code. */
function qrForm({ secret, qr, name }, confirm, ...buttons) {
  const note = h("p.error.note", { role: "alert" }), code = h("input.i", { type: "text", autocomplete: "one-time-code", autocapitalize: "none", spellcheck: "false", maxlength: 14 }), go = h("button.b.main", { type: "submit" }, t("mfaOk"));
  const size = qr.length + 8, path = qr.flatMap((row, y) => [...row].map((dot, x) => (dot === "1" ? `M${x + 4} ${y + 4}h1v1h-1z` : ""))).join("");
  return h("form.stack.close", { onsubmit: async (e) => {
    e.preventDefault();
    go.disabled = true;
    try { await confirm(code.value); } catch (err) { note.textContent = refusal(err); }
    go.disabled = false;
  } }, h("p", null, t("mfaScan")), h("div.qr", null, g("svg", { viewBox: `0 0 ${size} ${size}`, role: "img", "aria-label": "QR" }, g("rect", { width: size, height: size, fill: "#fff" }), g("path", { d: path, fill: "#000" }))),
  h("code.secret", null, secret.replace(/(.{4})/g, "$1 ").trim()), h("p", null, `${t("mfaShown")} `, h("strong", null, name)), field(t("mfaEnter"), code), note, h("div.row", null, go, buttons));
}
const spareCodes = (codes) => [h("p.warn", null, t("mfaKeep")), h("div.spare", null, codes.map((c) => h("code", null, c)))];

/** The second step of the login. In the app first, then here: nothing is switched on before the first code was right. */
/** changed: what else has to be drawn when it has been switched on or off. shown: the QR code is there. closed: what comes after the spare codes, or if he wants to do it later. known: the password, if it has just been typed. */
function secondCard({ changed = () => {}, shown = () => {}, closed, word: known } = {}) {
  const box = h("section.panel"), note = h("p.error.note", { role: "alert" });
  const word = h("input.i", { type: "password", autocomplete: "current-password" }), code = h("input.i", { type: "text", autocomplete: "one-time-code", autocapitalize: "none", spellcheck: "false", maxlength: 14 });
  const run = async (button, work) => { button.disabled = true; note.textContent = ""; try { await work(); } catch (err) { note.textContent = refusal(err); } button.disabled = false; };
  const key = (name, work, kind = ".b") => { const b = h("button" + kind, { type: "button", onclick: () => run(b, work) }, t(name)); return b; };
  const top = () => [h("h2", null, t("mfaT")), h("p", null, t("mfaN"))];
  const spare = (codes) => box.replaceChildren(...top(), ...spareCodes(codes),
    h("div.row", null, h("button.b.main", { type: "button", onclick: closed || show }, t("eqClose"))), note);
  const began = (key) => {
    box.replaceChildren(...top(), qrForm(key, async (first) => { const { codes } = await api("POST", "mfa/confirm", { code: first }); me.mfa = { ...me.mfa, set: true, spare: codes.length }; spare(codes); changed(); }, h("button.b", { type: "button", onclick: closed || show }, t(closed ? "mfaLater" : "cancel"))));
    box.querySelector("form input").focus();
    shown();
  };
  function show() {
    note.textContent = word.value = code.value = "";
    const mine = me.mfa || {};
    box.replaceChildren(...top(), mine.set ? h("p.good", null, t("mfaSet").replace("{n}", mine.spare)) : h("p", null, t("mfaApp")), h("div.fields", null, field(t("pwOld"), visible(word)), mine.set && mine.ask && field(t("mfaAsk"), code)), note,
      h("div.row", null, mine.set ? [key("mfaNew", async () => { const { codes } = await api("POST", "mfa/spare", { password: word.value, code: code.value }); me.mfa.spare = codes.length; spare(codes); }),
        key("mfaOff", async () => { await api("POST", "mfa/off", { password: word.value, code: code.value }); me.mfa = { ...me.mfa, set: false, spare: 0 }; show(); changed(); })]
        : key("mfaGo", async () => began(await api("POST", "mfa/begin", { password: word.value })), ".b.main")));
  }
  show();
  if (known) api("POST", "mfa/begin", { password: known }).then(began).catch(() => {}); // the QR code right away
  return box;
}

// -- about -----------------------------------------------------------------

/** What is new, for the ABOUT tab and the updates. */
const changeList = (entries) => entries.map((e) => h("div", null, h("h3", null, `${e.version} (${new Date(e.date + "T12:00:00").toLocaleDateString(lang)})`),
  h("ul", null, (e.notes[lang] || e.notes.en || []).map((line) => h("li", null, line)))));

function aboutPage() {
  const history = h("section.panel", null, h("h2", null, t("up_news")));
  api("GET", "update").then((info) => history.append(h("div.changes", null, changeList(info.installed)))).catch(() => {});
  const link = (url, text, cls = "a") => h(cls, { href: url, target: "_blank", rel: "noopener noreferrer" }, text);
  const maker = h("div.maker", null, h("div.plate", null, h("img", { src: "/static/alpineradiowaves.png", width: 640, height: 390, alt: "AlpineRadioWaves, AH6UN / OE4JHW" })),
    h("p", null, t("crBy"), " ", h("strong", null, "AlpineRadioWaves"), ", AH6UN / OE4JHW"), h("div.row", null, link("https://www.youtube.com/@AH6UN_OE4JHW", "YouTube", "a.b.main"), link("https://www.facebook.com/AlpineRadioWaves", "Facebook", "a.b")));
  // Where EasyRIG is to be found, at home and from outside.
  const where = h("section.panel", null, h("h2", null, t("abWhere")));
  api("GET", "about").then((a) => {
    const list = (all) => h("ul.addresses", null, all.map((x) => h("li", null, link(x, x))));
    where.append(h("p", null, `${t("remT")}: `, h("strong" + (a.remote ? ".good" : ""), null, t(a.remote ? "remYes" : "remNo"))),
      h("h3", null, t("abLocal")), a.local.length ? list(a.local) : h("p", null, location.origin));
    if (a.remote) where.append(h("h3", null, t("abOut")), a.url ? list([a.url]) : h("p", null, t("abNoUrl")));
  }).catch(() => where.remove());
  const credits = h("section.panel", null, h("h2", null, "CREDITS"), h("p", null, t("crN")),
    h("h3", null, t("crProg")), h("table.credits", null, h("tbody", null, USED.map(([name, use, by, licence, url]) => h("tr", null, h("td", null, link(url, name)), h("td.quiet", null, use), h("td", null, by), h("td.quiet", null, licence))))),
    h("h3", null, t("crData")), h("table.credits", null, h("tbody", null, DATA.map(([name, use, by, url]) => h("tr", null, h("td", null, link(url, name)), h("td.quiet", null, use), h("td", null, by))))),
    h("p.quiet", null, t("crMark")));
  return [h("main", null, h("h1", null, "ABOUT"), h("section.panel.aboutbox", null, h("div.stack.close", null, h("div.brand", null, "Easy", h("span", null, "RIG")), h("p.big", null, `Version ${me.version}`), h("p", null, t("ab_what")),
    h("p", null, t("ab_lic")),
    h("div", null, h("a.b", { href: "https://github.com/AlpineRadioWaves/EasyRIG", target: "_blank", rel: "noopener" }, t("ab_src")))), maker), where, credits, history)];
}

// -- start -----------------------------------------------------------------

await speak(store.get("lang") || wanted()).catch(() => { /* English is always there */ });
await adopt();
await whoAmI();
draw();
connect();
