// What the pages RTTY and PSK have in common: received text, typing, texts on F1 to F8. What differs comes as spec.

import { called } from "/static/called.js";
import { fill, edit } from "/static/texts.js";

const CALL = /\b(?:[A-Z0-9]{1,4}\/)?(?:[A-Z]{1,2}|\d[A-Z]|[A-Z]\d)\d{1,4}[A-Z]{1,4}(?:\/[A-Z0-9]{1,4})?\b/gi;
const MODES = ["PKTLSB", "PKTUSB", "LSB", "USB"]; // in which it can be sent

/** The station that sends: the call behind the last "de", or else the last one. */
export const lastCall = (text) => {
  const calls = [...text.matchAll(CALL)], own = calls.filter((m) => /\bde\s+$/i.test(text.slice(0, m.index)));
  return (own.at(-1) || calls.at(-1))?.[0].toUpperCase() || "";
};

/** Kept while the page is drawn anew; each page has its own. */
export const memory = () => ({ typed: "", lines: [[]], seen: 0, from: 0, own: null, mine: false, wrong: "", live: false, train: null, fed: 0, shown: null, loading: false });

/** Adds text at the end; kind: "" received, "sent" by us, "train" only practised. */
function append(keep, kind, text) {
  for (const [i, part] of text.split("\n").entries()) {
    if (i && keep.lines.at(-1).length) keep.lines.push([]);
    const last = keep.lines.at(-1);
    if (!part || (!last.length && !part.trim())) continue;
    if (last.at(-1)?.kind === kind) last.at(-1).text += part; else last.push({ kind, text: part });
  }
  const gone = Math.max(0, keep.lines.length - 300);
  keep.lines.splice(0, gone);
  keep.shown?.(gone);
}

/** Pieces from the station: [how many characters there were with it, sent by us, text]. */
function received(keep, pieces, again) {
  for (const [count, sent, text] of pieces) {
    if (count - text.length > keep.seen && !keep.loading) { again?.(); return; } // something is missing
    const fresh = count > keep.seen ? text.slice(-(count - keep.seen)) : "";
    if (!fresh) continue;
    keep.seen = count;
    if (keep.train) keep.train.later += fresh; else append(keep, sent ? "sent" : "", fresh); // not in the middle of what is practised
  }
}

/**
 * spec: { dev: name of the mode at the station, keep: from memory(), usual and names: the texts on the keys, legal(text): can it be sent?,
 *   plain(text): as it is sent, tones: play(text) and halt() to practise, title, change: label of the button for the mode, upper: capitals only,
 *   quick(): characters sent ahead, loaded(answer) }
 */
export function talkPage(ctx, spec) {
  const { h, t, api, fail, rig, tx, me, press, command, draft, live, update } = ctx, { dev, keep, usual, names, tones } = spec, state = ctx[dev];
  const set = keep.own?.user === me.user ? keep.own : (keep.own = { user: me.user, texts: [] });
  const send = (cmd, value, more) => command({ dev, cmd, value, ...more });
  const mine = () => state.sending && state.user === me.user && keep.mine;
  const nameOf = (n) => names[n] || t("cwF" + (n + 1)), textOf = (n) => set.texts[n]?.text || usual[n];
  const tell = (word, more = "") => { keep.wrong = word ? fail(word) + more : ""; keep.word = word; update(); };

  // -- text
  const talk = h("div.cwtalk.rtext", { role: "log", "aria-label": spec.title, tabindex: 0, lang: "en" });
  const line = (parts) => h("div", null, parts.map(({ kind, text }) => {
    const out = [];
    let at = 0;
    for (const m of text.matchAll(CALL)) { out.push(text.slice(at, m.index), h("button.call", { type: "button", onclick: () => take(m[0].toUpperCase()) }, m[0])); at = m.index + m[0].length; }
    return h("span" + (kind ? "." + kind : ""), null, out, text.slice(at));
  }));
  let drawn = 0;
  keep.shown = (gone) => {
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
    if (keep.loading) return;
    keep.loading = true;
    try {
      const got = await api("GET", dev), now = got.text.at(-1)?.[0] || 0;
      set.texts = got.texts;
      if (now < keep.seen) keep.seen = keep.from = 0; // the station started anew
      if (got.text.length) keep.seen = Math.max(keep.seen, got.text[0][0] - got.text[0][2].length);
      received(keep, got.text);
      spec.loaded?.(got);
      showKeys();
    } catch { /* comes with the next piece */ }
    keep.loading = false;
    update();
  };
  ctx.onText((pieces) => received(keep, pieces, load));

  // -- sending
  const start = (text, more) => {
    stopTraining();
    if (!state.sending) { keep.mine = true; keep.began = Date.now(); }
    send("send", text, more);
    if (!beat) beat = setInterval(tick, 100);
  };
  let beat = 0, count = 0;
  const tick = () => {
    const young = Date.now() - keep.began < 2500; // the answer of the station may still be on its way
    if (!ctx.here() && state.sending) halt(); // whoever leaves the page does not see any more what is sent
    if (!ctx.here() || !talk.isConnected || (!state.sending && !young)) { clearInterval(beat); beat = 0; if (!state.sending) keep.mine = false; return; }
    if (++count % 5 === 0) send("beat");
    // Typed directly: always only the next few characters, everything else can still be corrected.
    if (mine() && state.live && state.waiting < 2 && input.value && Date.now() - keep.fed > 200) {
      const next = input.value.slice(0, spec.quick?.() || 3);
      keep.fed = Date.now();
      send("send", next, { live: true });
      input.setRangeText("", 0, next.length, "preserve");
      keep.typed = input.value;
    } else if (mine() && state.live && keep.over && !input.value) { keep.over = false; send("over"); }
  };
  const good = (raw) => {
    tell("");
    const text = fill(ctx, raw, (what) => tell("cw_blank", what));
    if (text === null) return null;
    if (!spec.legal(text)) { tell(dev + "_char"); return null; }
    return text;
  };
  const go = (raw) => {
    const text = good(raw);
    if (!text?.trim()) return false;
    if (keep.live) { input.value += (input.value && !/\s$/.test(input.value) ? " " : "") + text + " "; typed(); return true; }
    if (!MODES.includes(rig.mode)) { tell(dev + "_mode"); return false; }
    start((mine() ? " " : "") + text);
    return true;
  };
  const typed = () => {
    keep.typed = input.value;
    if (!keep.live || !input.value || state.sending) return;
    if (Date.now() - (keep.began || 0) < 800) return;
    if (good(input.value) === null) return;
    keep.over = false;
    start("", { live: true });
  };
  const stopTraining = () => {
    const p = keep.train;
    keep.train = null;
    tones.halt();
    if (p) { clearInterval(p.timer); append(keep, "", "\n" + p.later); }
  };
  const halt = () => {
    stopTraining();
    keep.over = false;
    if (keep.live) { input.value = keep.typed = ""; }
    command({ dev: "tx", cmd: "stop" });
    tell("");
  };
  const practise = async () => {
    const raw = good(input.value);
    if (!raw?.trim() || state.sending) return;
    stopTraining();
    append(keep, "", "\n");
    const plain = spec.plain(raw), p = keep.train = { at: 0, later: "" };
    let sound;
    try { sound = await tones.play(plain); } catch (err) { if (keep.train === p) { keep.train = null; tell(err.message); } return; }
    if (keep.train !== p) { tones.halt(); return; }
    const { ends, now, text = plain } = sound;
    p.timer = setInterval(() => {
      if (!ctx.here()) { stopTraining(); return; }
      let next = "";
      while (p.at < ends.length && ends[p.at] <= now()) next += text[p.at++];
      if (next) append(keep, "train", next);
      if (p.at >= ends.length) { stopTraining(); update(); }
    }, 60);
  };

  // -- what the page shows
  const input = h("textarea.i.rtype" + (spec.upper ? ".upper" : ""), { maxlength: 900, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", "aria-label": t("cwType"), placeholder: t("cwType"), oninput: typed, onkeydown: (e) => {
    if (e.key === "Enter" && !e.shiftKey && !keep.live) { e.preventDefault(); submit(); }
  } });
  input.value = keep.typed;
  const submit = () => {
    if (keep.live && mine()) { keep.over = true; input.focus(); return; } // to the end of what is typed, then receive
    if (go(input.value) && !keep.live) input.value = keep.typed = "";
    input.focus();
  };
  const goes = h("button.b.main", { type: "button", onclick: submit }), trains = h("button.b", { type: "button", title: t("cwTrainN"), onclick: () => { if (keep.train) stopTraining(); else practise(); update(); } }, t("cwTrain"));
  const keys = h("div.cwkeys", null, usual.map((_, n) => h("button.b", { type: "button", onclick: () => go(textOf(n)) }, h("small", null, "F" + (n + 1)), h("span"))));
  const showKeys = () => [...keys.children].forEach((b, n) => { b.lastChild.textContent = set.texts[n]?.name || nameOf(n); b.title = textOf(n); });
  const direct = h("input", { type: "checkbox", checked: keep.live, onchange: () => { if (mine()) halt(); keep.live = direct.checked; update(); } });
  const error = h("p.error.note", { role: "alert" }), locked = h("div.alarm", { role: "alert" }), why = h("p"), doing = h("span.quiet"), mode = h("div.row"), modeText = h("p.warn");
  locked.append(why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  const change = h("button.b.small", { type: "button", onclick: () => send("mode") }, t(spec.change));
  mode.append(modeText, change);
  live(() => {
    if (keep.word === dev + "_mode" && MODES.includes(rig.mode)) keep.word = keep.wrong = "";
    error.textContent = keep.wrong || ctx.note() || (state.note ? fail(state.note) : "");
    error.hidden = !error.textContent;
    locked.hidden = !tx.stop;
    if (tx.stop) why.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr}` : "");
    const online = rig.status === "online", fits = MODES.includes(rig.mode), on = !!state.sending;
    const data = rig.mode?.startsWith("PKT"); // in SSB most radios would listen to their microphone
    mode.hidden = !online || (data && tx.enabled);
    modeText.textContent = !fits ? t(`e_${dev}_mode`) : tx.enabled ? "" : t("txIsOff");
    modeText.hidden = !modeText.textContent;
    change.hidden = !!data;
    doing.textContent = on ? `${t("cwOn")}${state.user !== me.user ? " " + called(me, state.user) : ""} ${ctx.txLeft()}${rig.meters?.ALC > 0.1 ? `, ALC ${Math.round(rig.meters.ALC * 100)} %!` : ""}` : keep.train ? t("cwTrain") : tx.enabled ? `AFSK, ${t("rtMax")} ${ctx.powerText(Math.min(tx[dev] ?? 50, tx.power ?? 100) / 100, rig.watts_top)}` : "";
    doing.className = on ? "warn" : "quiet";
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

  const under = h("div.cwpair.rtpair", null, h("section.panel.tight", { "aria-label": t("ftSlotRx") }, h("div.row.apart", null, h("h2", null, t("ftSlotRx")), h("div.row", null, h("span.quiet", null, t("rtTake")), h("button.b.small", { type: "button", onclick: () => { keep.lines = [[]]; talk.replaceChildren(); drawn = 0; } }, t("rtClear")))), talk),
    h("section.panel.tight.cw", { "aria-label": t("cwSend") }, h("div.row.apart", null, h("h2", null, t("cwSend")), doing), locked, mode, error, input,
      h("div.rgo", null, goes, trains, h("button.b.halt", { type: "button", onclick: halt }, `${t("stop")} (ESC)`)), keys,
      h("div.row.apart", null, h("label.row", { title: t("rtLiveN") }, direct, t("rtLive")), h("button.b.small", { type: "button", onclick: () => edit(ctx, { where: dev, set, usual, nameOf, done: showKeys }) }, t("cwTexts")))));
  showKeys();
  setTimeout(() => { keep.shown(0); talk.scrollTop = talk.scrollHeight; load(); });
  if (state.sending && keep.mine) beat = setInterval(tick, 100);

  /** Microphone and compressor are of no use here. */
  const knobs = () => [ctx.powerKnob()].filter(Boolean); // what transmits here is made by the page, not by the microphone
  return { under, knobs, take };
}
