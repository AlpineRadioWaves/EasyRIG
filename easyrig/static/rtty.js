// The page RTTY: received text, typing, texts on F1 to F8, waterfall and tuning cross. The tones for the air are made by rtty.py.

import { Fall, LOW, HIGH } from "/static/digital.js";
import { fill, edit } from "/static/texts.js";

const RATE = 16000, LETTERS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\x0eMXV\x0f", FIGURES = "\x003\n- \x0787\r$4',!:(5\")2#6019?&\x0e./;\x0f";
const CALL = /\b(?:[A-Z0-9]{1,4}\/)?(?:[A-Z]{1,2}|\d[A-Z]|[A-Z]\d)\d{1,4}[A-Z]{1,4}(?:\/[A-Z0-9]{1,4})?\b/g;
/** What F1 to F8 send as long as a user has not written his own texts. A new line first, so that it stands clear of the noise. */
const USUAL = ["RYRYRY CQ CQ CQ DE {MYCALL} {MYCALL} {MYCALL} PSE K", "{CALL} DE {MYCALL} TNX FER CALL - UR RST {RST} {RST}", "NAME {MYNAME} {MYNAME} - QTH {MYQTH} {MYQTH} - LOC {MYLOC} - HW? {CALL} DE {MYCALL} KN", "{CALL}",
  "{MYCALL}", "AGN AGN?", "TNX FER QSO - 73 ES GL {CALL} DE {MYCALL} SK", "RYRYRYRYRYRYRYRYRYRY DE {MYCALL}"];
const NAMES = ["CQ", null, null, null, null, "AGN?", "73", "RYRY"]; // null: from the language file

/** Two tones in the loudspeaker, only to practise. */
class Tones {
  play(text, { mark, space, baud }) {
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

// Kept while the page is drawn anew.
const keep = { typed: "", lines: [[]], seen: 0, from: 0, own: null, mine: false, wrong: "", live: false, train: null, fed: 0 };
let shown = null, loading = false;

/** Adds text at the end; kind: "" received, "sent" by us, "train" only practised. */
function append(kind, text) {
  for (const [i, part] of text.split("\n").entries()) {
    if (i && keep.lines.at(-1).length) keep.lines.push([]);
    const last = keep.lines.at(-1);
    if (!part || (!last.length && !part.trim())) continue;
    if (last.at(-1)?.kind === kind) last.at(-1).text += part; else last.push({ kind, text: part });
  }
  const gone = Math.max(0, keep.lines.length - 300);
  keep.lines.splice(0, gone);
  shown?.(gone);
}

/** Pieces from the station: [how many characters there were with it, sent by us, text]. */
export function received(pieces, again) {
  for (const [count, sent, text] of pieces) {
    if (count - text.length > keep.seen && !loading) { again?.(); return; } // something is missing
    const fresh = count > keep.seen ? text.slice(-(count - keep.seen)) : "";
    if (!fresh) continue;
    keep.seen = count;
    if (keep.train) keep.train.later += fresh; else append(sent ? "sent" : "", fresh); // not in the middle of what is practised
  }
}

export function rttyPage(ctx) {
  const { h, t, api, fail, store, rig, tx, rtty, me, press, command, draft, live, update, options, receiver } = ctx;
  const set = keep.own?.user === me.user ? keep.own : (keep.own = { user: me.user, texts: [] });
  const send = (cmd, value, more) => command({ dev: "rtty", cmd, value, ...more });
  const mine = () => rtty.sending && rtty.user === me.user && keep.mine;
  const nameOf = (n) => NAMES[n] || t("cwF" + (n + 1)), textOf = (n) => set.texts[n]?.text || USUAL[n];
  const tell = (word, more = "") => { keep.wrong = word ? fail(word) + more : ""; keep.word = word; update(); };

  // -- text
  const talk = h("div.cwtalk.rtext", { role: "log", "aria-label": "RTTY", tabindex: 0, lang: "en" });
  const line = (parts) => h("div", null, parts.map(({ kind, text }) => {
    const out = [];
    let at = 0;
    for (const m of text.matchAll(CALL)) { out.push(text.slice(at, m.index), h("button.call", { type: "button", onclick: () => take(m[0]) }, m[0])); at = m.index + m[0].length; }
    return h("span" + (kind ? "." + kind : ""), null, out, text.slice(at));
  }));
  let drawn = 0;
  shown = (gone) => {
    if (!talk.isConnected && drawn) return;
    const low = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 30;
    for (let i = 0; i < gone; i++) { talk.firstChild?.remove(); drawn--; }
    drawn = Math.max(0, drawn);
    talk.lastChild?.remove();
    for (let i = Math.max(0, drawn - 1); i < keep.lines.length; i++) talk.append(line(keep.lines[i]));
    drawn = keep.lines.length;
    if (low) talk.scrollTop = talk.scrollHeight;
  };
  const take = (call) => {
    draft().call = call;
    const field = document.querySelector("form.log [data-key=call]");
    if (field) { field.value = call; field.dispatchEvent(new Event("input", { bubbles: true })); }
  };
  const load = async () => {
    if (loading) return;
    loading = true;
    try {
      const got = await api("GET", "rtty"), now = got.text.at(-1)?.[0] || 0;
      set.texts = got.texts;
      if (now < keep.seen) keep.seen = keep.from = 0; // the station started anew
      if (got.text.length) keep.seen = Math.max(keep.seen, got.text[0][0] - got.text[0][2].length);
      received(got.text);
      showKeys();
    } catch { /* comes with the next piece */ }
    loading = false;
    update();
  };
  ctx.onText((pieces) => received(pieces, load));

  // -- sending
  const start = (text, more) => {
    stopTraining();
    if (!rtty.sending) { keep.mine = true; keep.began = Date.now(); }
    send("send", text, more);
    if (!beat) beat = setInterval(tick, 100);
  };
  let beat = 0, count = 0;
  const tick = () => {
    const young = Date.now() - keep.began < 2500; // the answer of the station may still be on its way
    if (!ctx.here() && rtty.sending) halt(); // whoever leaves the page does not see any more what is sent
    if (!ctx.here() || !talk.isConnected || (!rtty.sending && !young)) { clearInterval(beat); beat = 0; if (!rtty.sending) keep.mine = false; return; }
    if (++count % 5 === 0) send("beat");
    // Typed directly: always only the next few characters, everything else can still be corrected.
    if (mine() && rtty.live && rtty.waiting < 2 && input.value && Date.now() - keep.fed > 200) {
      const next = input.value.slice(0, 3);
      keep.fed = Date.now();
      send("send", next, { live: true });
      input.setRangeText("", 0, next.length, "preserve");
      keep.typed = input.value;
    } else if (mine() && rtty.live && keep.over && !input.value) { keep.over = false; send("over"); }
  };
  const good = (raw) => {
    tell("");
    const text = fill(ctx, raw, (what) => tell("cw_blank", what));
    if (text === null) return null;
    if (!/^[\x20-\x7e\n\u00a0-\u024f–—’„“”]*$/.test(text) || /[*[\]\\^_`{|}~]/.test(text)) { tell("rtty_char"); return null; }
    return text;
  };
  const go = (raw) => {
    const text = good(raw);
    if (!text?.trim()) return false;
    if (keep.live) { input.value += (input.value && !/\s$/.test(input.value) ? " " : "") + text + " "; typed(); return true; }
    if (!["PKTLSB", "PKTUSB", "LSB", "USB"].includes(rig.mode)) { tell("rtty_mode"); return false; }
    start((mine() ? " " : "") + text);
    return true;
  };
  const typed = () => {
    keep.typed = input.value;
    if (!keep.live || !input.value || rtty.sending) return;
    if (Date.now() - (keep.began || 0) < 800) return;
    if (good(input.value) === null) return;
    keep.over = false;
    start("", { live: true });
  };
  const stopTraining = () => {
    const p = keep.train;
    keep.train = null;
    tones.halt();
    if (p) { clearInterval(p.timer); append("", "\n" + p.later); }
  };
  const halt = () => {
    stopTraining();
    keep.over = false;
    if (keep.live) { input.value = keep.typed = ""; }
    command({ dev: "tx", cmd: "stop" });
    tell("");
  };
  const practise = () => {
    const raw = good(input.value);
    if (!raw?.trim() || rtty.sending) return;
    const text = raw.toUpperCase().normalize("NFKD").replace(/\p{M}/gu, "").replace(/=/g, "-").replace(/\+/g, "&").replace(/[^\n A-Z0-9$',!:()"#?&./;-]/g, "");
    stopTraining();
    append("", "\n");
    const { ends, now } = tones.play(text, rtty), p = keep.train = { at: 0, later: "" };
    p.timer = setInterval(() => {
      if (!ctx.here()) { stopTraining(); return; }
      let next = "";
      while (p.at < ends.length && ends[p.at] <= now()) next += text[p.at++];
      if (next) append("train", next);
      if (p.at >= ends.length) { stopTraining(); update(); }
    }, 60);
  };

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

  // -- what the page shows
  const input = h("textarea.i.rtype", { maxlength: 900, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", "aria-label": t("cwType"), placeholder: t("cwType"), oninput: typed, onkeydown: (e) => {
    if (e.key === "Enter" && !e.shiftKey && !keep.live) { e.preventDefault(); submit(); }
  } });
  input.value = keep.typed;
  const submit = () => {
    if (keep.live && mine()) { keep.over = true; input.focus(); return; } // to the end of what is typed, then receive
    if (go(input.value) && !keep.live) input.value = keep.typed = "";
    input.focus();
  };
  const goes = h("button.b.main", { type: "button", onclick: submit }), trains = h("button.b", { type: "button", title: t("cwTrainN"), onclick: () => { if (keep.train) stopTraining(); else practise(); update(); } }, t("cwTrain"));
  const keys = h("div.cwkeys", null, USUAL.map((_, n) => h("button.b", { type: "button", onclick: () => go(textOf(n)) }, h("small", null, "F" + (n + 1)), h("span"))));
  const showKeys = () => [...keys.children].forEach((b, n) => { b.lastChild.textContent = set.texts[n]?.name || nameOf(n); b.title = textOf(n); });
  const direct = h("input", { type: "checkbox", checked: keep.live, onchange: () => { if (mine()) halt(); keep.live = direct.checked; update(); } });
  const error = h("p.error.note", { role: "alert" }), locked = h("div.alarm", { role: "alert" }), why = h("p"), state = h("span.quiet"), mode = h("div.row"), modeText = h("p.warn");
  locked.append(why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  const change = h("button.b.small", { type: "button", onclick: () => send("mode") }, t("rtMode"));
  mode.append(modeText, change);
  live(() => {
    if (keep.word === "rtty_mode" && ["PKTLSB", "PKTUSB", "LSB", "USB"].includes(rig.mode)) keep.word = keep.wrong = "";
    error.textContent = keep.wrong || ctx.note() || (rtty.note ? fail(rtty.note) : "");
    error.hidden = !error.textContent;
    locked.hidden = !tx.stop;
    if (tx.stop) why.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr}` : "");
    const online = rig.status === "online", fits = ["PKTLSB", "PKTUSB", "LSB", "USB"].includes(rig.mode), on = !!rtty.sending;
    const data = rig.mode?.startsWith("PKT"); // in SSB most radios would listen to their microphone
    mode.hidden = !online || (data && tx.enabled);
    modeText.textContent = !fits ? t("e_rtty_mode") : tx.enabled ? "" : t("txIsOff");
    modeText.hidden = !modeText.textContent;
    change.hidden = !!data;
    state.textContent = on ? `${t("cwOn")}${rtty.user !== me.user ? " " + rtty.user : ""} ${ctx.txLeft()}` : keep.train ? t("cwTrain") : tx.enabled ? `AFSK, ${t("rtMax")} ${Math.min(tx.rtty ?? 50, tx.power ?? 100)} %` : "";
    state.className = on ? "warn" : "quiet";
    goes.textContent = t(on && keep.live && mine() ? "rtDone" : "cwSend");
    press(trains, !!keep.train);
    trains.disabled = on;
  });

  const pressed = (e) => {
    if (!talk.isConnected) { document.removeEventListener("keydown", pressed); return; }
    if (document.querySelector("dialog[open]") || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "Escape") { halt(); return; }
    const n = /^F([1-8])$/.exec(e.key);
    if (n) { e.preventDefault(); if (!e.repeat) go(textOf(n[1] - 1)); }
  };
  document.addEventListener("keydown", pressed);

  const top = h("section.panel.tight", { "aria-label": t("ftSlotRx") }, h("div.row.apart", null, h("div.row", null, button("Monitor", () => send("monitor", !rtty.on), () => !!rtty.on), button("AFC", () => send("set", { afc: !rtty.afc }), () => !!rtty.afc, t("rtAfc")), button("Reverse", () => send("set", { reverse: !rtty.reverse }), () => !!rtty.reverse, t("rtRev"))),
    h("div.row.rset", null, pick("Baud", "baud", [45.45, 50, 75].map((b) => [String(b), b.toLocaleString(ctx.lang)])), pick("Shift", "shift", [170, 200, 425, 450, 850].map((s) => [String(s), s + " Hz"])), pair)),
  h("div.rwide", null, h("div", null, box, h("div.scale", { "aria-hidden": true }, [200, 760, 1320, 1880, 2440, 3000].map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))), h("div.rcross", null, cross, beside)));
  const under = h("div.cwpair.rtpair", null, h("section.panel.tight", { "aria-label": t("ftSlotRx") }, h("div.row.apart", null, h("h2", null, t("ftSlotRx")), h("div.row", null, h("span.quiet", null, t("rtTake")), h("button.b.small", { type: "button", onclick: () => { keep.lines = [[]]; talk.replaceChildren(); drawn = 0; } }, t("rtClear")))), talk),
    h("section.panel.tight.cw", { "aria-label": t("cwSend") }, h("div.row.apart", null, h("h2", null, t("cwSend")), state), locked, mode, error, input,
      h("div.rgo", null, goes, trains, h("button.b.halt", { type: "button", onclick: halt }, `${t("stop")} (ESC)`)), keys,
      h("div.row.apart", null, h("label.row", { title: t("rtLiveN") }, direct, t("rtLive")), h("button.b.small", { type: "button", onclick: () => edit(ctx, { where: "rtty", set, usual: USUAL, nameOf, done: showKeys }) }, t("cwTexts")))));
  showKeys();
  setTimeout(() => { shown(0); talk.scrollTop = talk.scrollHeight; load(); });
  if (rtty.sending && keep.mine) beat = setInterval(tick, 100);

  /** Microphone and compressor are of no use here. */
  const knobs = (all) => [all.RF?.(), all.width?.(), all.NOTCHF?.(), ctx.powerKnob()].filter(Boolean);
  return { top, under, knobs };
}
