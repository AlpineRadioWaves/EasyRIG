// The page RTTY: waterfall and tuning cross. The text below is in talk.js, the tones for the air are made by rtty.py.

import { Fall, LOW, HIGH } from "/static/digital.js";
import { talkPage, memory } from "/static/talk.js";

const RATE = 16000, LETTERS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\x0eMXV\x0f", FIGURES = "\x003\n- \x0787\r$4',!:(5\")2#6019?&\x0e./;\x0f";
/** What F1 to F8 send as long as a user has not written his own texts. A new line first, so that it stands clear of the noise. */
const USUAL = ["RYRYRY CQ CQ CQ DE {MYCALL} {MYCALL} {MYCALL} PSE K", "{CALL} DE {MYCALL} TNX FER CALL - UR RST {RST} {RST}", "NAME {MYNAME} {MYNAME} - QTH {MYQTH} {MYQTH} - LOC {MYLOC} - HW? {CALL} DE {MYCALL} KN", "{CALL}",
  "{MYCALL}", "AGN AGN?", "TNX FER QSO - 73 ES GL {CALL} DE {MYCALL} SK", "RYRYRYRYRYRYRYRYRYRY DE {MYCALL}"];
const NAMES = ["CQ", null, null, null, null, "AGN?", "73", "RYRY"]; // null: from the language file

/** Two tones in the loudspeaker, only to practise. */
class Tones {
  play(text) {
    const { mark, space, baud } = this.now;
    this.halt();
    const c = this.context = new AudioContext(), tone = c.createOscillator(), gain = c.createGain(), bit = 1 / baud;
    gain.gain.value = 0.2;
    tone.connect(gain).connect(c.destination);
    let at = c.currentTime + 0.1, figures = null;
    tone.frequency.setValueAtTime(mark, 0);
    const ends = [];
    const code = (n) => { [0, n & 1, n >> 1 & 1, n >> 2 & 1, n >> 3 & 1, n >> 4 & 1].forEach((v) => { tone.frequency.setValueAtTime(v ? mark : space, at); at += bit; }); tone.frequency.setValueAtTime(mark, at); at += 1.5 * bit; };
    for (const sign of text) {
      if (sign === "\n") { code(8); code(2); } else if (sign === " ") code(4);
      else {
        const other = !LETTERS.includes(sign);
        if (figures !== other) code(other ? 27 : 31);
        figures = other;
        code((other ? FIGURES : LETTERS).indexOf(sign));
      }
      ends.push(at);
    }
    tone.start();
    tone.stop(at);
    return { ends, now: () => c.currentTime };
  }
  halt() { this.context?.close(); this.context = null; }
}
const tones = new Tones();

/** A filter that lets only one tone pass; two of them in a row keep the other tone out. */
class Band {
  constructor(hz) {
    const w = 2 * Math.PI * hz / RATE, a = Math.sin(w) / 2 / (hz / 70), n = 1 + a;
    Object.assign(this, { b: a / n, c: -2 * Math.cos(w) / n, d: (1 - a) / n, x1: 0, x2: 0, y1: 0, y2: 0 });
  }
  next(x) {
    const y = this.b * (x - this.x2) - this.c * this.y1 - this.d * this.y2;
    this.x2 = this.x1; this.x1 = x; this.y2 = this.y1; this.y1 = y;
    return y;
  }
}

/** The tuning cross: mark across, space upright. */
class Cross {
  constructor(canvas) { this.canvas = canvas; this.top = 0.01; }
  feed(block, mark, space) {
    if (this.mark !== mark || this.space !== space) Object.assign(this, { mark, space, across: [new Band(mark), new Band(mark)], upright: [new Band(space), new Band(space)] });
    const g = this.canvas.getContext("2d"), size = this.canvas.width, half = size / 2, points = [];
    let top = 0;
    for (const v of block) { const p = [this.across, this.upright].map(([one, two]) => two.next(one.next(v))); points.push(p); top = Math.max(top, Math.abs(p[0]), Math.abs(p[1])); }
    if (document.hidden) return;
    this.top = Math.max(top, this.top * 0.96, 0.0005);
    g.fillStyle = "rgba(11,13,16,.28)";
    g.fillRect(0, 0, size, size);
    g.strokeStyle = "#2c343a";
    g.lineWidth = 1;
    g.beginPath(); g.moveTo(half, 0); g.lineTo(half, size); g.moveTo(0, half); g.lineTo(size, half); g.stroke();
    g.strokeStyle = "#6fd08c";
    g.beginPath();
    points.forEach(([x, y], i) => g[i ? "lineTo" : "moveTo"](half + x / this.top * half * 0.88, half - y / this.top * half * 0.88));
    g.stroke();
  }
}

const keep = memory();
/** Only what the code has. */
const legal = (text) => /^[\x20-\x7e\n\u00a0-\u024f–—’„“”]*$/.test(text) && !/[*[\]\\^_`{|}~]/.test(text);
const plain = (text) => text.toUpperCase().normalize("NFKD").replace(/\p{M}/gu, "").replace(/=/g, "-").replace(/\+/g, "&").replace(/[^\n A-Z0-9$',!:()"#?&./;-]/g, "");

export function rttyPage(ctx) {
  const { h, t, rtty, press, command, live, options, receiver, tx } = ctx;
  const send = (cmd, value, more) => command({ dev: "rtty", cmd, value, ...more });
  tones.now = rtty;
  const page = talkPage(ctx, { dev: "rtty", keep, usual: USUAL, names: NAMES, legal, plain, tones, title: "RTTY", change: "rtMode", upper: true });

  // -- receiving
  const button = (label, act, on, title) => { const b = h("button.b", { type: "button", onclick: act, title: title || null }, label); live(() => press(b, on())); return b; };
  const pick = (label, key, list) => {
    const s = h("select.i", { "aria-label": label, onchange: () => { send("set", { [key]: Number(s.value) }); s.blur(); } }, options(list, ""));
    live(() => { if (document.activeElement !== s) s.value = String(rtty[key]); s.disabled = !!rtty.sending; });
    return h("label.row", null, label, s);
  };
  const pair = h("span.quiet");
  live(() => { pair.textContent = `Mark ${rtty.mark} Hz, Space ${rtty.space} Hz`; });
  const canvas = h("canvas", { width: 1500, height: 160, role: "img", "aria-label": t("wf") }), hint = h("p"), cross = h("canvas.cross", { width: 160, height: 160, role: "img", "aria-label": t("rtTune") }), beside = h("div.beside", { role: "status" });
  const marks = [["Mark", "mark"], ["Space", "space"]].map(([name, key]) => {
    const m = h("div.tone.of" + name, null, h("b", null, name));
    live(() => { m.style.left = (rtty[key] - LOW) / (HIGH - LOW) * 100 + "%"; m.classList.toggle("lower", rtty[key] === rtty.low); });
    return m;
  });
  const fall = new Fall(canvas, null), figure = new Cross(cross);
  receiver.tap = (block) => { if (rtty.on && !tx.on) { fall.feed(block); figure.feed(block, rtty.mark, rtty.space); } };
  live(() => {
    hint.hidden = !!rtty.on;
    hint.textContent = t("ftOff");
    const off = rtty.on && rtty.signal ? rtty.off : null;
    beside.textContent = off === null || off === undefined ? "\u00a0" : Math.abs(off) < 4 ? t("rtFits") : `${off > 0 ? "+" : "−"}${Math.abs(off)} Hz`;
    beside.className = "beside " + (off === null || Math.abs(off) < 4 ? "good" : "warn");
  });
  // A click between, on or just beside a pair of tones: the strongest pair with this shift nearby is meant.
  const box = h("div.ftfall.rtfall", { title: t("rtClick"), onclick: (e) => {
    const r = box.getBoundingClientRect(), hz = LOW + (e.clientX - r.left) / r.width * (HIGH - LOW);
    const low = fall.pair(hz, rtty.shift);
    send("set", { low: Math.round(low ?? hz - rtty.shift / 2) }, { fine: low !== null });
  } }, canvas, marks, hint);

  const top = h("section.panel.tight", { "aria-label": t("ftSlotRx") }, h("div.row.apart", null, h("div.row", null, button("Monitor", () => send("monitor", !rtty.on), () => !!rtty.on), button("AFC", () => send("set", { afc: !rtty.afc }), () => !!rtty.afc, t("rtAfc")), button("Reverse", () => send("set", { reverse: !rtty.reverse }), () => !!rtty.reverse, t("rtRev"))),
    h("div.row.rset", null, pick("Baud", "baud", [45.45, 50, 75].map((b) => [String(b), b.toLocaleString(ctx.lang)])), pick("Shift", "shift", [170, 200, 425, 450, 850].map((s) => [String(s), s + " Hz"])), pair)),
  h("div.rwide", null, h("div", null, box, h("div.scale", { "aria-hidden": true }, [200, 760, 1320, 1880, 2440, 3000].map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))), h("div.rcross", null, cross, beside)));
  return { ...page, top };
}
