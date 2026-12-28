// The page CW: typing, texts on F1 to F8, sidetone and practice. The rhythm on the air is made by keyer.py.

import { Hand } from "/static/key.js";

const CODES = { A: ".-", B: "-...", C: "-.-.", D: "-..", E: ".", F: "..-.", G: "--.", H: "....", I: "..", J: ".---", K: "-.-", L: ".-..", M: "--", N: "-.", O: "---", P: ".--.", Q: "--.-", R: ".-.", S: "...", T: "-", U: "..-", V: "...-", W: ".--", X: "-..-", Y: "-.--", Z: "--..",
  0: "-----", 1: ".----", 2: "..---", 3: "...--", 4: "....-", 5: ".....", 6: "-....", 7: "--...", 8: "---..", 9: "----.",
  ".": ".-.-.-", ",": "--..--", "?": "..--..", "/": "-..-.", "=": "-...-", "+": ".-.-.", "-": "-....-", "@": ".--.-.", ":": "---...", "'": ".----.", "(": "-.--.", ")": "-.--.-", '"': ".-..-.", "!": "-.-.--" };
const TOKEN = /<[A-Z]{2,3}>|[\s\S]/g;
/** What F1 to F8 send as long as a user has not written his own texts. */
const USUAL = ["CQ CQ CQ DE {MYCALL} {MYCALL} {MYCALL} K", "{CALL} DE {MYCALL} TNX FER CALL = UR RST {RST} {RST} = ", "NAME {MYNAME} {MYNAME} = QTH {MYQTH} {MYQTH} = HW? {CALL} DE {MYCALL} <KN>", "{CALL}",
  "{MYCALL}", "AGN?", "TNX QSO = 73 {CALL} DE {MYCALL} <SK>", "QRZ? DE {MYCALL} K"];
const NAMES = ["CQ", null, null, null, null, "AGN?", "73", "QRZ?"]; // null: from the language file

/** As the server does it, for practice and to see what is wrong before anything is sent. */
function clean(text) {
  const plain = text.toUpperCase().replace(/Ä/g, "AE").replace(/Ö/g, "OE").replace(/Ü/g, "UE").replace(/[„“”]/g, '"').replace(/’/g, "'").replace(/–/g, "-").normalize("NFKD").replace(/\p{M}/gu, "").replace(/\s+/g, " ").trim();
  const good = (plain.match(TOKEN) || []).every((p) => p === " " || [...(p.length > 1 ? p.slice(1, -1) : p)].every((c) => c in CODES));
  return good ? plain : null;
}

/** Plays morse in the loudspeaker. It is told which characters to play and lines them up without a gap. */
class Sidetone {
  constructor() { this.context = this.gain = null; this.end = 0; this.volume = 0.3; }
  wake(pitch) {
    if (!this.context) {
      this.context = new AudioContext();
      this.tone = this.context.createOscillator();
      this.gain = this.context.createGain();
      this.gain.gain.value = 0;
      this.tone.connect(this.gain).connect(this.context.destination);
      this.tone.start();
    }
    this.context.resume();
    this.tone.frequency.value = pitch;
  }
  /** Returns when the character is over, in seconds from now. */
  play(sign, dit, loud = true) {
    const now = this.context.currentTime, up = (at) => this.gain.gain.setTargetAtTime(0, at, 0.0015);
    let at = Math.max(this.end, now + (this.end < now ? 0.12 : 0)); // a little later, so that changing delays of the network do not matter
    const code = sign.length > 1 ? [...sign.slice(1, -1)].map((c) => CODES[c]).join("") : CODES[sign] || "";
    for (const s of code) {
      const long = (s === "." ? 1 : 3) * dit;
      if (loud) { this.gain.gain.setTargetAtTime(this.volume, at, 0.0015); up(at + long); }
      at += long + dit;
    }
    this.end = at + (code ? 2 : 4) * dit;
    return this.end - now;
  }
  halt() {
    if (!this.context) return;
    const now = this.context.currentTime;
    this.gain.gain.cancelScheduledValues(now);
    this.gain.gain.setTargetAtTime(0, now, 0.002);
    this.end = 0;
  }
  /** Keyed by hand: a tone from one moment to another on the clock of the page; without an end until quiet(). */
  beep(from, to) {
    const shift = this.context.currentTime - performance.now() / 1000, at = Math.max(this.context.currentTime, from + shift);
    this.gain.gain.setTargetAtTime(this.volume, at, 0.0015);
    if (to !== null) this.gain.gain.setTargetAtTime(0, Math.max(at, to + shift), 0.0015);
  }
  quiet() { if (this.context) this.gain.gain.setTargetAtTime(0, this.context.currentTime, 0.0015); }
}
const side = new Sidetone(), hand = new Hand(CODES);
// Kept while the page is drawn anew.
const keep = { typed: "", mine: false, played: 0, turn: 0, lines: [], own: null, practice: null };

window.addEventListener("blur", () => hand.halt());

export function cwPage(ctx) {
  const { h, t, api, fail, store, rig, tx, cw, me, press, knob, command, draft, live, update, options, field } = ctx;
  const practising = () => store.get("cwtrain") === "1" || !tx.enabled || cw.status === "unset";
  const set = keep.own?.user === me.user ? keep.own : (keep.own = { user: me.user, speed: 20, hang: 300, texts: [] });
  const send = (cmd, more) => command({ dev: "cw", cmd, ...more });
  const pitch = () => rig.levels?.CWPITCH || 600;
  let saving = 0;
  const save = (now) => { clearTimeout(saving); saving = setTimeout(() => api("PUT", "cw", set).catch(() => {}), now ? 0 : 800); };
  const textOf = (n) => set.texts[n]?.text || USUAL[n], nameOf = (n) => set.texts[n]?.name || NAMES[n] || t("cwF" + (n + 1));

  const error = h("p.error.note", { role: "alert" });
  let wrong = "";
  const tell = (word, more = "") => { wrong = word ? fail(word) + more : ""; update(); };

  /** The blanks come from the form for the log; what is missing there cannot be sent. */
  const fill = (text) => {
    const form = document.querySelector("form.log"), read = (key) => (draft()[key] || form?.querySelector(`[data-key=${key}]`)?.value || "").trim();
    const known = { MYCALL: ctx.mine(), MYNAME: me.station.name, MYQTH: me.station.qth, MYLOC: me.station.locator, CALL: read("call"), NAME: read("name"), RST: read("rst_sent") || "599" };
    let missing = "";
    const done = text.replace(/\{([A-Z]+)\}/g, (all, key) => { if (!(key in known)) return all; if (!known[key]) missing ||= key; return known[key] || ""; });
    if (missing) { tell("cw_blank", ` ${{ CALL: t("callsign"), NAME: t("name"), MYCALL: t("callsign"), MYNAME: t("name"), MYQTH: t("place"), MYLOC: "Locator" }[missing]} (${t(missing.startsWith("MY") ? "myStation" : "log")})`); return null; }
    return done;
  };

  // -- sending, or only practising
  const practice = (text) => {
    if (keep.practice?.byHand) { if (keep.practice.text.trim()) keep.lines = [...keep.lines, { at: Date.now() / 1000, text: keep.practice.text.trim(), train: true }].slice(-20); keep.practice = null; }
    hand.halt();
    const p = keep.practice ||= { text: "", sent: 0, queue: [] };
    p.queue.push(...((p.text ? " " : "") + text).match(TOKEN));
    p.text += (p.text ? " " : "") + text;
    if (p.timer) return;
    const next = () => {
      if (keep.practice !== p) return;
      if (!ctx.here()) { keep.practice = null; side.halt(); return; }
      const sign = p.queue.shift();
      if (sign === undefined) { keep.lines = [...keep.lines, { at: Date.now() / 1000, text: p.text, train: true }].slice(-20); keep.practice = null; update(); return; }
      p.sent += sign.length;
      const wait = side.play(sign, 1.2 / set.speed);
      update();
      p.timer = setTimeout(next, Math.max(0, wait * 1000 - 120));
    };
    next();
  };
  const go = (raw) => {
    tell("");
    const filled = fill(raw);
    if (filled === null) return false;
    const text = clean(filled);
    if (text === null) { tell("cw_char"); return false; }
    if (!text) return false;
    side.wake(pitch());
    if (practising()) { practice(text); return true; }
    if (!["CW", "CWR"].includes(rig.mode)) { tell("cw_mode"); return false; }
    if (!cw.on) { keep.mine = true; keep.played = 0; side.halt(); }
    send("send", { text, speed: set.speed, hang: set.hang });
    return true;
  };
  const halt = () => {
    hand.halt();
    side.halt();
    if (keep.practice) { const p = keep.practice; clearTimeout(p.timer); keep.practice = null; if (p.sent) keep.lines = [...keep.lines, { at: Date.now() / 1000, text: p.text.slice(0, p.sent), train: true }].slice(-20); }
    command({ dev: "tx", cmd: "stop" });
    tell("");
  };

  // -- by hand, with the arrow keys
  let training = 0, swallow = "";
  const round = (at) => Math.round(at * 1e4) / 1e4;
  const trained = (text) => {
    const p = keep.practice ||= { text: "", sent: 0, queue: [], byHand: true };
    p.text += text;
    p.sent = p.text.length;
    clearTimeout(training);
    training = setTimeout(() => {
      if (keep.practice !== p || p.timer) return;
      if (p.text.trim()) keep.lines = [...keep.lines, { at: Date.now() / 1000, text: p.text.trim(), train: true }].slice(-20);
      keep.practice = null;
      update();
    }, 3000);
    update();
  };
  const key = (more) => send("key", { marks: [], now: round(performance.now() / 1000), speed: set.speed, hang: set.hang, ...more });
  hand.out = {
    dit: () => 1.2 / set.speed,
    here: () => ctx.here(),
    marks: (list) => { if (!practising()) { keep.mine = true; key({ marks: list.map(([at, down]) => [round(at), down]) }); } },
    tone: (from, to) => { if (tone.checked || practising()) side.beep(from, to); },
    quiet: () => side.quiet(),
    text: (sign) => { if (practising()) trained(sign); else if (cw.on || sign !== " ") key({ text: sign }); },
  };

  // -- what the page shows
  const talk = h("div.cwtalk", { role: "log", "aria-label": "CW", tabindex: 0 }), locked = h("div.alarm", { role: "alert" }), why = h("p");
  locked.append(why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  const input = h("input.i", { value: keep.typed, maxlength: 300, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", "aria-label": t("cwType"), placeholder: t("cwType"), oninput: () => { keep.typed = input.value; } });
  const goes = h("button.b.main", { type: "submit" }, t("cwSend"));
  const form = h("form.cwsend", { onsubmit: (e) => { e.preventDefault(); if (go(input.value)) { input.value = keep.typed = ""; } input.focus(); } }, input, goes, h("button.b.halt", { type: "button", onclick: halt }, `${t("stop")} (ESC)`));
  const keys = h("div.cwkeys", null, USUAL.map((_, n) => h("button.b", { type: "button", onclick: () => go(textOf(n)) }, h("small", null, "F" + (n + 1)), h("span"))));
  const showKeys = () => [...keys.children].forEach((b, n) => { b.lastChild.textContent = nameOf(n); b.title = textOf(n); });
  const how = h("select.i", { "aria-label": t("cwPad"), title: t("cwPadN"), onchange: () => { halt(); store.set("cwpad", how.value); hand.set(how.value); how.blur(); update(); } },
    options([["off", t("cwPadOff")], ["b", t("cwPadP") + ", Iambic B"], ["a", t("cwPadP") + ", Iambic A"], ["s", t("cwPadS")]], store.get("cwpad", "off")));
  if (hand.kind !== how.value) hand.set(how.value);
  const padHint = h("p.quiet");
  const train = h("input", { type: "checkbox", onchange: () => { store.set("cwtrain", train.checked ? "1" : ""); halt(); update(); } });
  const tone = h("input", { type: "checkbox", checked: store.get("cwtone", "1") === "1", onchange: () => { store.set("cwtone", tone.checked ? "1" : ""); if (!tone.checked) side.halt(); } });
  const loud = h("input", { type: "range", min: 0, max: 0.6, step: 0.01, value: side.volume = Number(store.get("cwloud", 0.3)), "aria-label": t("cwTone"), oninput: () => { side.volume = Number(loud.value); store.set("cwloud", loud.value); } });
  const state = h("span.quiet"), hint = h("div.row"), hintText = h("p.warn"), connect = h("button.b.small", { type: "button", onclick: () => { connect.disabled = true; setTimeout(() => { connect.disabled = false; }, 3000); send("connect"); } }, t("cwConnect"));
  const setup = h("button.b.small", { type: "button", onclick: ctx.goSettings }, t("settings"));
  hint.append(hintText, connect, setup);

  const word = (status) => (["cable", "busy"].includes(status) ? t("r_" + status) : status === "offline" ? t("noRig") : t("cw_" + status));
  let drawn = "", beat = 0;
  live(() => {
    if (!talk.isConnected && drawn) return;
    const p = keep.practice, now = p || (cw.on ? cw : null);
    const key = JSON.stringify([cw.lines?.length, cw.lines?.at(-1)?.at, keep.lines.length, now && [now.text, now.sent]]);
    if (key !== drawn) {
      drawn = key;
      const low = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 30;
      talk.replaceChildren(...[...(cw.lines || []), ...keep.lines].sort((a, b) => a.at - b.at).map((l) => h("div" + (l.train ? ".train" : ""), null, l.text)), now ? h("div" + (p ? ".train" : ""), null, now.text.slice(0, now.sent), h("span", null, now.text.slice(now.sent))) : "");
      if (low || now) talk.scrollTop = talk.scrollHeight;
    }
    // The sidetone follows what the station says has begun.
    if (cw.on && keep.mine && cw.user === me.user) {
      const signs = (!cw.hand && cw.text.match(TOKEN)) || []; // by hand it was heard already
      let at = 0;
      for (const sign of signs) {
        if (at >= cw.sent) break;
        if (at >= keep.played) { if (tone.checked && side.context) side.play(sign, 1.2 / cw.speed); keep.played = at + sign.length; }
        at += sign.length;
      }
      if (!beat) beat = setInterval(() => { if (cw.on && !ctx.here()) halt(); // somebody who leaves the page does not hear any more what is sent
        if (!cw.on || !talk.isConnected) { clearInterval(beat); beat = 0; } else send("beat"); }, 500);
    } else if (!cw.on && keep.played) { keep.played = 0; keep.mine = false; side.halt(); }
    error.textContent = wrong || ctx.note();
    error.hidden = !error.textContent;
    locked.hidden = !tx.stop;
    if (tx.stop) why.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr}` : "");
    const only = practising(), forced = only && store.get("cwtrain") !== "1", other = !["CW", "CWR"].includes(rig.mode);
    train.checked = only;
    train.disabled = forced;
    state.textContent = p ? t("cwTrain") : cw.on ? `${t("cwOn")}${cw.user !== me.user ? " " + cw.user : ""} ${Math.floor(tx.left / 60)}:${String(tx.left % 60).padStart(2, "0")}` : "";
    state.className = cw.on ? "warn" : "quiet";
    hint.hidden = !(forced || (!only && (cw.status !== "online" || other)));
    hintText.textContent = forced ? t(tx.enabled ? "cwNoKey" : "txIsOff") : !only && cw.status !== "online" ? word(cw.status) : t("e_cw_mode");
    connect.hidden = forced || cw.status !== "wait";
    setup.hidden = !me.admin || !(forced || ["cable", "busy"].includes(cw.status));
    goes.textContent = t(only ? "cwTrain" : "cwSend");
    padHint.hidden = hand.kind === "off";
    padHint.textContent = t(hand.kind === "s" ? "cwPadSN" : "cwPadN");
  });

  // Function keys and ESC work on the whole page, but not in a window on top of it.
  const pressed = (e) => {
    if (!talk.isConnected) { document.removeEventListener("keydown", pressed); return; }
    if (document.querySelector("dialog[open]") || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "Escape") { halt(); return; }
    const n = /^F([1-8])$/.exec(e.key);
    if (n) { e.preventDefault(); if (!e.repeat) go(textOf(n[1] - 1)); }
  };
  document.addEventListener("keydown", pressed);

  // The arrows key, unless they are needed inside of a text. A touch while a text is sent only ends that text.
  const typing = (el) => el.matches?.("textarea, input:not([type=checkbox], [type=radio], [type=range], [type=button], [type=file])") && el.value !== "";
  const arrow = (e) => {
    if (!talk.isConnected) { document.removeEventListener("keydown", arrow, true); document.removeEventListener("keyup", arrow, true); return; }
    const which = { ArrowLeft: "l", ArrowRight: "r" }[e.key], at = e.timeStamp / 1000;
    if (!which || hand.kind === "off") return;
    if (e.type === "keyup") { if (swallow === which) swallow = ""; hand.lift(which, at); return; }
    if (e.ctrlKey || e.altKey || e.metaKey || typing(e.target) || document.querySelector("dialog[open], .langs [aria-expanded=true]")) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat || swallow) return;
    if ((cw.on && !cw.hand) || (keep.practice && !keep.practice.byHand)) { swallow = which; halt(); return; }
    if (!practising() && !["CW", "CWR"].includes(rig.mode)) { tell("cw_mode"); return; }
    if (wrong) tell("");
    side.wake(pitch());
    hand.press(which, at);
  };
  document.addEventListener("keydown", arrow, true);
  document.addEventListener("keyup", arrow, true);

  function edit() {
    const rows = USUAL.map((usual, n) => [h("input.i", { maxlength: 14, value: set.texts[n]?.name || "", placeholder: NAMES[n] || t("cwF" + (n + 1)), "aria-label": `F${n + 1} ${t("name")}` }), h("input.i", { maxlength: 200, value: set.texts[n]?.text || "", placeholder: usual, spellcheck: "false", autocapitalize: "characters", "aria-label": `F${n + 1} Text` })]);
    const bad = h("p.error.note", { role: "alert" });
    const box = h("dialog.panel.cwedit", { "aria-label": t("cwTexts"), onclose: () => box.remove() }, h("form.stack.close", { onsubmit: async (e) => {
      e.preventDefault();
      const next = { ...set, texts: rows.map(([name, text]) => ({ name: name.value.trim(), text: text.value.trim().replace(/\{\w+\}/g, (x) => x.toUpperCase()) })) };
      try { Object.assign(set, await api("PUT", "cw", next)); showKeys(); box.close(); } catch (err) { bad.textContent = fail(err.message); }
    } }, h("h2", null, t("cwTexts")), h("div.cwrows", null, rows.map(([name, text], n) => [h("strong", null, "F" + (n + 1)), name, text])),
    h("p", null, t("cwTextN")), h("p.quiet", null, "{MYCALL} {MYNAME} {MYQTH} {MYLOC} {CALL} {NAME} {RST}"), h("p", null, t("cwSignN")), bad,
    h("div.row", null, h("button.b.main", { type: "submit" }, t("save")), h("button.b", { type: "button", onclick: () => box.close() }, t("cancel")))));
    document.body.append(box);
    box.showModal();
  }

  const panel = h("section.panel.tight.cw", { "aria-label": "CW" }, h("div.row.apart", null, h("h2", null, "CW"), state), talk, locked, hint, error, form, keys,
    h("div.row.cwpad", null, h("label.row", { title: t("cwPadN") }, t("cwPad"), how), padHint),
    h("div.row.apart", null, h("div.row", null, h("label.row", null, tone, t("cwTone")), loud), h("label.row", { title: t("cwTrainN") }, train, t("cwTrain")), h("button.b.small", { type: "button", onclick: edit }, t("cwTexts"))));
  showKeys();
  api("GET", "cw").then((found) => { Object.assign(set, found); showKeys(); update(); }).catch(() => {});

  /** Instead of microphone and compressor: speed and the time until the radio receives again. */
  const knobs = (all) => {
    const own = (name, label, limits, unit, key, more) => {
      const k = knob({ name, label, min: limits[0], max: limits[1], step: limits[2], usable: () => true, text: (v) => `${Math.round(v)} ${unit}`, read: () => set[key], write: (value) => { set[key] = value; save(); return { dev: "cw", cmd: more, value }; } });
      return k;
    };
    return [own("cwspeed", t("cwSpeed"), [5, 50, 1], t("cwWpm"), "speed", "speed"), all.CWPITCH?.(), own("cwhang", t("cwHang"), [50, 2000, 50], "ms", "hang", "hang"), all.RF?.(), all.width?.(), all.NOTCHF?.(), ctx.powerKnob()].filter(Boolean);
  };
  return { panel, knobs };
}
