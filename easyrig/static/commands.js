// What can be typed into the callsign field instead of a callsign. It counts after Enter, so nobody changes the band by accident.

const METRES = { 160: "160 m", 80: "80 m", 60: "60 m", 40: "40 m", 30: "30 m", 20: "20 m", 17: "17 m", 15: "15 m", 12: "12 m", 10: "10 m", 6: "6 m", 4: "4 m", 2: "2 m", 70: "70 cm", 23: "23 cm",
  50: "6 m", 144: "2 m", 145: "2 m", 430: "70 cm", 432: "70 cm", 1296: "23 cm" };
const MODES = ["CW", "SSB", "USB", "LSB", "AM", "FM"], WORDS = ["MIC", "NOMIC", "SYNCALL", "GETLOTW", "TEXT", "ABOUT", "SET", "EASYRIG", "KONAMI", "HELLO JOSHUA"];

/** The usual sideband. */
export const sideband = (hz) => (hz < 10e6 && !(hz >= 5e6 && hz <= 5.5e6) ? "LSB" : "USB");

/** What a text means: {band}, {hz}, {mode} or {word}; null if it is none of these. bands: those of the radio, bandOf(kHz): the name of an amateur band. */
export function read(text, bands, bandOf) {
  const word = String(text).trim().toUpperCase().replace(/\s+/g, " ");
  if (MODES.includes(word)) return { mode: word };
  if (WORDS.includes(word)) return { word };
  if (!/^\d{1,7}([.,]\d{1,3})?$|^\d{1,3}[.,]\d{4,6}$/.test(word)) return null;
  const value = Number(word.replace(",", ".")), band = METRES[word];
  if (band && (bands.includes(band) || value < 1000)) return { band, there: bands.includes(band) };
  // Somebody who writes 14.234 means MHz; as kHz no amateur band would be there.
  if (/[.,]/.test(word) && value < 1300 && bandOf(value * 1000)) return { hz: Math.round(value * 1e6) };
  return value >= 100 ? { hz: Math.round(value * 1000) } : null;
}

/** For the list of all commands: what to type and what it does. */
export const LIST = (t) => [["160, 80, 40 … 144, 432", t("cmdBand")], ["14234.4, 1843, 144300", t("cmdFreq")], ["CW, SSB, USB, LSB, AM, FM", t("cmdMode")], ["MIC", t("cmdMic")], ["NOMIC", t("cmdNomic")], ["SYNCALL", t("cmdSync")],
  ["GETLOTW", t("cmdConf")], ["TEXT", t("cmdText")], ["ABOUT", t("cmdAbout")], ["SET", t("settings")], ["EASYRIG", t("cmdTest")]];

const NAMES = { lotw: "LoTW", clublog: "Club Log", wavelog: "Wavelog", qrzlog: "QRZ.com" };

function windowOf({ h, t }, title) {
  const body = h("div.stack.close"), close = h("button.b", { type: "button", onclick: () => box.close() }, t("eqClose")), row = h("div.row", null, close);
  const box = h("dialog.panel.newsbox", { "aria-label": title, onclose: () => box.remove() }, h("h2", null, title), body, row);
  document.body.append(box);
  box.showModal();
  return { body, row, close };
}

export function showList(kit) {
  const { body } = windowOf(kit, kit.t("cmdT"));
  body.append(kit.h("p", null, kit.t("cmdN")), kit.h("table.cmds", null, kit.h("tbody", null, LIST(kit.t).map(([what, does]) => kit.h("tr", null, kit.h("th", { scope: "row" }, what), kit.h("td", null, does))))));
}

/** Untested versions on or off, for the whole station. Installing is another click. */
export async function konami(kit, install) {
  const { h, t, api, fail } = kit, { body, row } = windowOf(kit, t("knT")), busy = h("p", { role: "status" }, t("up_busy"));
  let info;
  try {
    info = await api("GET", "update");
    info = await api("POST", "update/channel", { testing: !info.testing });
  } catch (err) { body.append(h("p.error", null, fail(err.message))); return; }
  body.append(h("p" + (info.testing ? ".warn" : ".good"), null, h("strong", null, t(info.testing ? "knOn" : "knOff"))), h("p", null, t(info.testing ? "knOnN" : "knOffN")), busy);
  try { info = await api("POST", "update/check"); } catch (err) { busy.className = "error"; busy.textContent = fail(err.message); return; }
  const newer = info.news.length > 0, other = newer ? info.latest : info.back;
  busy.textContent = newer ? `${t("up_new")} ${info.latest}${info.untested ? ` (${t("knTag")})` : ""}` : info.back ? `${t("knBack")} ${info.back}` : t("up_ok");
  if (other && info.possible) row.prepend(h("button.b.main", { type: "button", onclick: async (e) => {
    e.target.disabled = true;
    try { await api("POST", "update/install"); } catch (err) { body.append(h("p.error", null, fail(err.message))); e.target.disabled = false; return; }
    body.closest("dialog").close();
    install();
  } }, `${info.back ? t("knGo") : t("up_go")}`));
}

/** Fetches what has been confirmed. More services than LoTW can come here later. */
async function confirmations({ h, t, api, fail, inLog, many }, body) {
  const says = h("p", { role: "status" }, `LoTW: ${t("lwWait")}`);
  body.append(says);
  try {
    const { result: r } = await api("POST", inLog("lotw/sync"), {});
    says.className = "good";
    says.textContent = `LoTW: ${many(r.filled)} ${t("lwGot")}, ${many(r.known - r.filled)} ${t("lgKnown")}, ${many(r.unknown)} ${t("lwMiss")}`;
  } catch (err) { says.className = "error"; says.textContent = `LoTW: ${[fail(err.message), err.detail].filter(Boolean).join(" ")}`; }
}

export async function getConfirmations(kit, title = "GETLOTW") {
  await confirmations(kit, windowOf(kit, title).body);
  kit.after?.();
}

/** Everything that has not been sent yet to all services, after a question, and then what has been confirmed.
 *  kit.title: from the button in the logbook, which has another one for the confirmations. kit.after: the list may look different now. */
export async function syncAll(kit) {
  const { h, t, api, fail, inLog, many } = kit, { body, row, close } = windowOf(kit, kit.title || "SYNCALL"), only = !!kit.title;
  let state;
  try { state = await api("GET", inLog("log/sync")); } catch (err) { body.append(h("p.error", null, fail(err.message))); return; }
  const services = Object.entries(state.services), open = services.filter(([, s]) => s.missing && !s.stopped && !s.many);
  if (!services.length && (only || !state.confirm)) { body.append(h("p", null, t("cmdNone"))); return; }
  /** What was brought there as a file: nothing is sent, it only counts as done. */
  const mark = (key, how, name) => h("button.b.small", { type: "button", onclick: async () => {
    if (how === "mark" && !confirm(t("cmdHaveQ").replace("{n}", many(state.services[key].missing)).replace("{name}", NAMES[key]))) return;
    try { await api("POST", inLog("log/sync"), { [how]: key }); } catch (err) { body.append(h("p.error", null, fail(err.message))); return; }
    body.closest("dialog").close();
    kit.after?.();
    syncAll(kit);
  } }, name);
  const line = (key, s, text) => h("div.syncline", null, text, s.missing > 0 && key !== "lotw" && mark(key, "mark", t("cmdHave")), s.marked > 0 && h("span.quiet", null, `${many(s.marked)} ${t("cmdMarked")}`), s.marked > 0 && mark(key, "unmark", t("cmdUndo")));
  body.append(...services.map(([key, s]) => line(key, s, h("p" + (s.stopped || s.many ? ".error" : ""), null, `${NAMES[key]}: ${s.stopped ? t("upStop") : s.many ? `${many(s.missing)} QSOs. ${t("cmdMany")}` : s.missing ? `${many(s.missing)} QSOs` : t("cmdDone")}`))));
  const after = async () => { if (state.confirm && !only) await confirmations(kit, body); kit.after?.(); };
  if (!open.length) { await after(); return; }
  const ask = h("p", null, h("strong", null, t("cmdAsk"))), go = h("button.b.main", { type: "button", onclick: async () => {
    go.remove();
    ask.remove();
    close.textContent = t("eqClose");
    try {
      const { queued } = await api("POST", inLog("log/sync"), { services: open.map(([key]) => key) });
      body.append(h("p.good", null, `${many(Object.values(queued).reduce((a, b) => a + b, 0))} ${t("lwQueued")}`));
    } catch (err) { body.append(h("p.error", null, fail(err.message))); }
    await after();
  } }, t("cmdGo"));
  close.textContent = t("cancel");
  body.append(ask);
  row.prepend(go);
  go.focus();
}
