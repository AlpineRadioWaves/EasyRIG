// The page PSK: waterfall, picture of the phase and the list of all signals. The text below is in talk.js, the signal is made by psk.py.

import { Fall, LOW, HIGH } from "/static/digital.js";
import { talkPage, memory, lastCall } from "/static/talk.js";

const MODES = ["BPSK31", "BPSK63", "BPSK125", "QPSK31", "QPSK63"], BAUD = { 31: 31.25, 63: 62.5, 125: 125 };
const baud = (mode) => BAUD[String(mode).slice(4)] || 31.25;
/** What F1 to F8 send as long as a user has not written his own texts. */
const USUAL = ["CQ CQ CQ de {MYCALL} {MYCALL} {MYCALL} pse k", "{CALL} de {MYCALL} tnx fer call, ur rst {RST} {RST}", "Name {MYNAME} {MYNAME}, qth {MYQTH} {MYQTH}, loc {MYLOC}. hw? {CALL} de {MYCALL} kn", "{CALL}",
  "{MYCALL}", "agn agn?", "tnx fer QSO, 73 es gl {CALL} de {MYCALL} sk", "QRZ? de {MYCALL} k"];
const NAMES = ["CQ", null, null, null, null, "AGN?", "73", "QRZ?"]; // null: from the language file

/** How a text sounds, only to practise: the station makes the sound, the loudspeaker plays it. */
class Speaker {
  async play(text) {
    this.halt();
    const c = this.context = new AudioContext(), made = await this.api("POST", "psk/sound", { text });
    const bytes = Uint8Array.from(atob(made.wav), (x) => x.charCodeAt(0)), sound = await c.decodeAudioData(bytes.buffer);
    if (this.context !== c) return { ends: [], now: () => 0 };
    const source = c.createBufferSource(), begun = c.currentTime + 0.05;
    source.buffer = sound;
    source.connect(c.destination);
    source.start(begun);
    return { text: made.text, ends: made.ends, now: () => c.currentTime - begun };
  }
  halt() { this.context?.close(); this.context = null; }
}
const tones = new Speaker(), keep = memory();
const legal = (text) => /^[\x20-\x7e\n\u00a0-\u024f–—’‘‚„“”…€]*$/.test(text);

/** The last changes of phase as hands of a clock: with BPSK they point left and right, with QPSK also up and down. */
function draw(canvas, phases, four) {
  const g = canvas.getContext("2d"), half = canvas.width / 2, radius = half * 0.86;
  g.fillStyle = "#0b0d10";
  g.fillRect(0, 0, canvas.width, canvas.height);
  g.strokeStyle = "#3a434a";
  g.lineWidth = 1;
  g.beginPath(); g.arc(half, half, radius, 0, 7); g.moveTo(half - radius, half); g.lineTo(half + radius, half);
  if (four) { g.moveTo(half, half - radius); g.lineTo(half, half + radius); }
  g.stroke();
  g.lineWidth = 2;
  phases.forEach(([x, y], i) => {
    g.strokeStyle = `rgba(111,208,140,${0.2 + 0.8 * (i + 1) / phases.length})`;
    g.beginPath(); g.moveTo(half, half); g.lineTo(half + x * radius, half - y * radius); g.stroke();
  });
}

export function pskPage(ctx) {
  const { h, t, api, psk, press, command, live, options, receiver, tx } = ctx;
  const send = (cmd, value, more) => command({ dev: "psk", cmd, value, ...more });
  tones.api = api;
  const page = talkPage(ctx, { dev: "psk", keep, usual: USUAL, names: NAMES, legal, plain: (text) => text, tones, title: "PSK", change: "pkMode", quick: () => Math.ceil(baud(psk.mode) / 12),
    loaded: (got) => show(got.signals) });

  // -- receiving
  const button = (label, act, on, title) => { const b = h("button.b", { type: "button", onclick: act, title: title || null }, label); live(() => press(b, on())); return b; };
  const mode = h("select.i", { "aria-label": "Mode", onchange: () => { send("set", { mode: mode.value }); mode.blur(); } }, options(MODES.map((m) => [m, m]), ""));
  live(() => { if (document.activeElement !== mode) mode.value = psk.mode; mode.disabled = !!psk.sending; });
  const where = h("span.quiet");
  live(() => { where.textContent = `${psk.hz} Hz`; });
  const canvas = h("canvas", { width: 1500, height: 160, role: "img", "aria-label": t("wf") }), hint = h("p"), clock = h("canvas", { width: 160, height: 160, role: "img", "aria-label": t("pkPhase") }), beside = h("div.beside", { role: "status" });
  const mark = h("div.pskmark", null, h("b", null, "PSK"));
  live(() => { const wide = 2 * baud(psk.mode); mark.style.left = (psk.hz - wide / 2 - LOW) / (HIGH - LOW) * 100 + "%"; mark.style.width = wide / (HIGH - LOW) * 100 + "%"; });
  const fall = new Fall(canvas, null);
  receiver.tap = (block) => { if (psk.on && !tx.on) fall.feed(block); };
  draw(clock, []);
  live(() => {
    hint.hidden = !!psk.on;
    hint.textContent = t("ftOff");
    const off = psk.on && psk.signal ? psk.off : null;
    beside.textContent = off === null || off === undefined ? "\u00a0" : Math.abs(off) < 2 ? t("rtFits") : `${off > 0 ? "+" : "−"}${Math.abs(off)} Hz`;
    beside.className = "beside " + (off === null || Math.abs(off) < 2 ? "good" : "warn");
  });
  const box = h("div.ftfall.rtfall", { title: t("pkClick"), onclick: (e) => {
    const r = box.getBoundingClientRect(), hz = LOW + (e.clientX - r.left) / r.width * (HIGH - LOW);
    send("set", { hz: Math.round(fall.peak(hz, baud(psk.mode)) ?? hz) });
  } }, canvas, mark, hint);

  // -- all signals
  const list = h("tbody"), none = h("p.quiet"), scroll = h("div.psklist", null, h("table", null, h("thead.quiet", null, h("tr", null, h("th", null, "Hz"), h("th", null, t("callsign")), h("th", null, "Text"))), list), none);
  let rows = [];
  const tune = (hz) => send("set", { hz });
  const show = (signals) => {
    rows = signals || [];
    const at = document.activeElement?.closest?.(".psklist tr")?.dataset.id;
    list.replaceChildren(...rows.map(([id, hz, now, text]) => {
      const call = lastCall(text), cq = /\bCQ\b/i.test(text.slice(-60));
      return h("tr" + (cq ? ".cq" : "") + (now ? "" : ".gone"), { "data-id": id, tabindex: 0, onclick: () => tune(hz), onkeydown: (e) => { if (e.key === "Enter") tune(hz); } },
        h("td", null, hz), h("td", null, call && h("button.call", { type: "button", onclick: (e) => { e.stopPropagation(); tune(hz); page.take(call); } }, call)), h("td.text", null, h("span", null, text)));
    }));
    if (at) list.querySelector(`[data-id="${at}"]`)?.focus({ preventScroll: true });
    chosen();
  };
  const chosen = () => rows.forEach(([, hz], i) => list.children[i]?.classList.toggle("here", Math.abs(hz - psk.hz) < baud(psk.mode) * 0.7));
  live(() => { chosen(); none.hidden = rows.length > 0; none.textContent = t(psk.on ? "pkNone" : "ftOff"); });
  ctx.onNews((news) => { if (news.psk_signals) show(news.psk_signals); if (news.psk_phase) draw(clock, news.psk_phase, psk.mode[0] === "Q"); });

  const top = h("section.panel.tight", { "aria-label": t("ftSlotRx") }, h("div.row.apart", null, h("div.row", null, button("Monitor", () => send("monitor", !psk.on), () => !!psk.on), button("AFC", () => send("set", { afc: !psk.afc }), () => !!psk.afc, t("rtAfc"))),
    h("div.row.rset", null, h("label.row", null, "Mode", mode), where)),
  h("div.rwide", null, h("div", null, box, h("div.scale", { "aria-hidden": true }, [200, 760, 1320, 1880, 2440, 3000].map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))), h("div.rcross", null, clock, beside)),
  h("div.row.apart", null, h("h2", null, t("pkSig")), h("span.quiet", null, t("pkSigN"))), scroll);
  return { ...page, top };
}
