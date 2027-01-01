// The equalizer for the voice: what it does to the sound, and the window to set it.
export const FLAT = [[120, 0], [300, 0], [800, 0], [1800, 0], [2800, 0]];
/** To begin with. Their names are translated, except DX. */
const READY = [["eqFlat", 0, FLAT], ["eqRag", 80, [[120, 2], [300, -2], [800, 0], [1800, 2], [2700, 3]]], ["DX", 250, [[120, -9], [300, -5], [900, 1], [2000, 6], [2800, 7]]], ["eqHead", 120, [[120, 4], [350, -3], [900, -1], [2200, 4], [3000, 2]]]];
const LOW = 50, HIGH = 4000, MOST = 12;

/** The filters for these settings, not yet connected. The outer bands lift everything beyond them, those between only their surroundings. */
export function filters(context, { cut, bands }) {
  const make = (type, frequency, more) => { const f = context.createBiquadFilter(); f.type = type; f.frequency.value = frequency; for (const [k, v] of Object.entries(more)) f[k].value = v; return f; };
  return [...(cut ? [0.54, 1.31].map((Q) => make("highpass", cut, { Q: 20 * Math.log10(Q) })) : []),
    ...bands.map(([f, gain], i) => (i === 0 ? make("lowshelf", f, { gain }) : i === bands.length - 1 ? make("highshelf", f, { gain }) : make("peaking", f, { gain, Q: 1 })))];
}

/** Rounds off what is too loud instead of cutting it: straight up to 0.7, then ever flatter towards 1. */
export function softener(context) {
  const before = context.createGain(), shaper = context.createWaveShaper(), curve = new Float32Array(4097);
  for (let i = 0; i < curve.length; i++) {
    const x = (i / 2048 - 1) * 8, a = Math.abs(x);
    curve[i] = Math.sign(x) * (a <= 0.7 ? a : 0.7 + 0.28 * Math.tanh((a - 0.7) / 0.28));
  }
  before.gain.value = 1 / 8;
  shaper.curve = curve;
  shaper.oversample = "2x";
  before.connect(shaper);
  return { input: before, output: shaper };
}

/** From hardly noticeable to dense. amount: 0 to 1. lift: the browser makes up for 60 % of what it takes away from the loudest sound, here comes the rest. */
export function press(amount) {
  const threshold = -8 - 20 * amount, ratio = 2 + 4 * amount;
  return { threshold, knee: 8, ratio, lift: 10 ** ((-threshold * (1 - 1 / ratio) * 0.4 - 2) / 20) };
}
/** Makes a voice denser: what is loud is turned down, and everything together louder again. Two parts in a row. */
export function compressor(context, amount) {
  const c = context.createDynamicsCompressor(), after = context.createGain(), { lift, ...curve } = press(amount);
  for (const [k, v] of Object.entries({ ...curve, attack: 0.004, release: 0.16 })) c[k].value = v;
  after.gain.value = lift;
  return [c, after];
}

/** Records the own voice for a few seconds and plays it back again and again through the equalizer. Nothing is transmitted. */
class Trial {
  constructor(onChange) { this.onChange = onChange; this.state = "empty"; }
  get busy() { return this.state === "record" || this.state === "play"; }
  set(state) { this.state = state; this.onChange(); }

  async record(most = 10) {
    this.halt();
    let stream;
    try {
      this.set("record");
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      if (this.state !== "record") return;
      const recorder = this.recorder = new MediaRecorder(stream), parts = [];
      recorder.ondataavailable = (e) => parts.push(e.data);
      const done = new Promise((ok) => { recorder.onstop = ok; });
      recorder.start();
      const timer = setTimeout(() => this.halt(), most * 1000);
      await done;
      clearTimeout(timer);
      const context = new AudioContext();
      try { this.sound = await context.decodeAudioData(await new Blob(parts, { type: recorder.mimeType }).arrayBuffer()); } finally { context.close(); }
      this.set("ready");
    } catch (err) {
      this.set(this.sound ? "ready" : "empty");
      throw new Error(err.name === "NotAllowedError" ? "mic_denied" : "mic_none");
    } finally {
      stream?.getTracks().forEach((t) => t.stop());
      this.recorder = null;
    }
  }

  play(eq, gain) {
    if (!this.sound) return;
    this.halt();
    this.context = new AudioContext();
    this.source = this.context.createBufferSource();
    this.source.buffer = this.sound;
    this.source.loop = true;
    this.gain = gain;
    this.eq = eq;
    this.route(eq);
    this.source.start();
    this.set("play");
  }

  /** The same way as to the radio. */
  route(eq) {
    if (!this.source) return;
    this.source.disconnect();
    this.eq = eq;
    const amp = this.context.createGain(), soft = softener(this.context), comp = this.comp?.();
    amp.gain.value = Math.min(this.gain, 4);
    [...(eq.on ? filters(this.context, eq) : []), amp, ...(comp?.on ? compressor(this.context, comp.amount) : [])].reduce((from, to) => from.connect(to), this.source).connect(soft.input);
    const low = this.context.createBiquadFilter();
    low.type = "lowpass";
    low.frequency.value = 3000;
    soft.output.connect(low).connect(this.context.destination);
  }

  halt() {
    if (this.recorder?.state === "recording") { this.recorder.stop(); return; }
    this.context?.close();
    this.context = this.source = null;
    if (this.busy) this.set(this.sound ? "ready" : "empty");
  }
}

/** ctx: h, g, t, api, fail, mic, tx, icon. One for the whole visit; it keeps what the user has set. */
export function equalizer(ctx) {
  const { h, g, t, api, fail, mic, tx } = ctx;
  let set = { on: false, name: "", cut: 0, bands: FLAT, own: [] }, owner = null, timer = 0, box = null, refresh = () => {};
  const trial = new Trial(() => { refresh(); ctx.update(); });
  trial.comp = () => mic.comp;
  const hear = () => { mic.setEq(set); trial.route(set); };
  const save = () => { clearTimeout(timer); timer = setTimeout(() => api("PUT", "eq", set).catch((err) => { if (box) box.tell(fail(err.message)); }), 500); };
  const change = (more) => { set = { ...set, ...more }; hear(); save(); refresh(); ctx.update(); };

  const load = async (user) => {
    if (owner === user) return;
    owner = user;
    close();
    try { const found = await api("GET", "eq"); if (owner === user) { set = found; hear(); ctx.update(); } } catch { owner = null; }
  };
  const close = () => { trial.halt(); box?.remove(); box = null; refresh = () => {}; };

  const open = () => {
    if (box) { close(); return; }
    const W = 640, H = 220, X = (f) => Math.log(f / LOW) / Math.log(HIGH / LOW) * W, F = (x) => LOW * (HIGH / LOW) ** (x / W), Y = (db) => H / 2 - db * 7;
    const sample = new OfflineAudioContext(1, 1, 48000), places = Float32Array.from({ length: 129 }, (_, i) => F(i * 5));
    /** What these settings do at these frequencies, in dB. */
    const level = (nodes, at) => {
      const sum = new Float32Array(at.length), one = new Float32Array(at.length), phase = new Float32Array(at.length);
      for (const f of nodes) { f.getFrequencyResponse(at, one, phase); one.forEach((v, i) => { sum[i] += 20 * Math.log10(v + 1e-6); }); }
      return sum;
    };
    const inside = (y) => Math.max(8, Math.min(H - 8, y)); // the curve and the dots on it stay in the picture
    const line = g("path", { class: "eqline" }), handles = [], note = h("p.error", { role: "status", hidden: true });
    const chart = g("svg", { viewBox: `0 0 ${W} ${H}`, class: "eqchart", role: "group", "aria-label": t("eqT") });
    for (const db of [-12, -6, 0, 6, 12]) chart.append(g("path", { class: db ? "grid" : "grid zero", d: `M0 ${Y(db)}H${W}` }), g("text", { x: 4, y: Y(db) - 3 }, (db > 0 ? "+" : "") + db + " dB"));
    for (const f of [100, 200, 500, 1000, 2000, 3000]) chart.append(g("path", { class: "grid", d: `M${X(f)} 0V${H}` }), g("text", { x: X(f) + 3, y: H - 4 }, f < 1000 ? f : f / 1000 + "k"));
    chart.append(line);
    const hertz = (f) => (f < 1000 ? Math.round(f / 10) * 10 : Math.round(f / 50) * 50);
    const move = (i, f, db) => {
      const bands = set.bands.map((b) => [...b]), least = i ? bands[i - 1][0] + 20 : LOW, most = i < bands.length - 1 ? bands[i + 1][0] - 20 : HIGH;
      bands[i] = [Math.max(least, Math.min(most, hertz(f))), Math.max(-MOST, Math.min(MOST, Math.round(db)))];
      change({ bands });
    };
    /** The curve follows the pointer: the gain with which everything together comes closest to it. */
    const pull = (i, f, db) => {
      f = hertz(f);
      const at = Float32Array.of(f), all = filters(sample, { cut: set.cut, bands: set.bands.map((b, n) => (n === i ? [f, 0] : b)) }), own = all.at(i - set.bands.length);
      const rest = level(all, at)[0];
      let best = 0, miss = Infinity;
      for (let gain = -MOST; gain <= MOST; gain++) {
        own.gain.value = gain;
        const away = Math.abs(rest + level([own], at)[0] - db);
        if (away < miss) { miss = away; best = gain; }
      }
      move(i, f, best);
    };
    const moveCut = (f) => change({ cut: f < LOW * 1.12 ? 0 : Math.min(500, Math.round(f / 10) * 10) });
    const handle = (label, drag, keys) => {
      const el = g("g", { class: "eqdot", tabindex: 0, role: "slider", "aria-label": label });
      let off = null;
      const at = (e) => { const r = chart.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * W, (e.clientY - r.top) / r.height * H]; };
      el.addEventListener("pointerdown", (e) => { if (e.button) return; e.preventDefault(); el.setPointerCapture(e.pointerId); const [x, y] = at(e); off = [x - el.x, y - el.y]; });
      el.addEventListener("pointermove", (e) => { if (!off) return; const [x, y] = at(e); drag(F(Math.max(0, Math.min(W, x - off[0]))), (H / 2 - (y - off[1])) / 7); });
      for (const what of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(what, () => { off = null; });
      // Not the arrow up: that is the PTT.
      el.addEventListener("keydown", (e) => { const step = { ArrowLeft: [1 / 1.05, 0], ArrowRight: [1.05, 0], PageUp: [1, 1], PageDown: [1, -1] }[e.key]; if (step) { e.preventDefault(); keys(...step); } });
      chart.append(el);
      return el;
    };
    set.bands.forEach((_, i) => {
      const el = handle(`${t("eqBand")} ${i + 1}`, (f, db) => pull(i, f, db), (times, more) => { const [f, db] = set.bands[i]; move(i, times > 1 ? Math.max(f + 10, f * times) : times < 1 ? Math.min(f - 10, f * times) : f, db + more); });
      el.append(g("circle", { r: 11 }), g("text", { y: 4, "text-anchor": "middle" }, i + 1));
      el.addEventListener("wheel", (e) => { e.preventDefault(); if (e.timeStamp - (el.turned || 0) < 60) return; el.turned = e.timeStamp; move(i, set.bands[i][0], set.bands[i][1] + (ctx.upwards(e) ? 1 : -1)); }, { passive: false });
      handles.push(el);
    });
    const cutter = handle(t("eqCut"), (f) => moveCut(f), (times) => moveCut(set.cut ? set.cut * times + Math.sign(times - 1) * 5 : times > 1 ? 60 : LOW));
    cutter.classList.add("eqcut");
    cutter.append(g("path", { class: "eqwall", d: `M0 ${-H + 24}V0` }), g("rect", { x: -9, y: -11, width: 18, height: 22, rx: 4 }), g("path", { class: "grip", d: "M-3 -4V4M3 -4V4" }));

    const here = h("input", { type: "checkbox", onchange: () => change({ on: here.checked }) });
    const pick = h("select.i", { "aria-label": t("eqProf"), onchange: () => {
      const [kind, n] = pick.value.split(":"), found = kind === "r" ? READY[n] : kind === "o" && set.own[n];
      if (found) change(kind === "r" ? { on: true, name: found[0], cut: found[1], bands: found[2].map((b) => [...b]) } : { on: true, name: found.name, cut: found.cut, bands: found.bands.map((b) => [...b]) });
    } });
    const named = (name) => READY.find((r) => r[0] === name) ? t(name) : name, title = h("input.i", { maxlength: 24, placeholder: t("eqName"), "aria-label": t("eqName"), required: true });
    const like = (a, b) => a.cut === b.cut && JSON.stringify(a.bands) === JSON.stringify(b.bands);
    const keep = h("form.row.newset", { onsubmit: (e) => {
      e.preventDefault();
      const name = title.value.trim().replace(/\s+/g, " ");
      if (!name) return;
      const own = [...set.own.filter((p) => p.name.toLowerCase() !== name.toLowerCase()), { name, cut: set.cut, bands: set.bands }];
      if (own.length > 20) { tell(t("eqMany")); return; }
      title.value = "";
      change({ own, name });
    } }, title, h("button.b.small", { type: "submit" }, t("save")));
    const drop = ctx.icon("del", t("del"), () => { if (confirm(`${set.name}: ${t("stDelQ")}`)) change({ own: set.own.filter((p) => p.name !== set.name), name: "" }); });
    const record = h("button.b", { type: "button", onclick: () => { if (trial.state === "record") trial.halt(); else trial.record().catch((err) => tell(fail(err.message))); } });
    const listen = h("button.b", { type: "button", onclick: () => { if (trial.state === "play") trial.halt(); else trial.play(set, mic.gain ** 2 * 4); } });
    const cells = [h("div"), ...set.bands.map(() => h("div"))], figures = h("div.eqcells", null, cells);
    const tell = (text) => { note.textContent = text; note.hidden = !text; };
    const bar = h("div.row.apart.eqhead", null, h("h2", { id: "eqt" }, t("eqT")), h("button.icon", { type: "button", title: t("eqClose"), "aria-label": t("eqClose"), onclick: close }, "✕"));
    box = h("section.panel.eqwin", { role: "dialog", "aria-labelledby": "eqt" }, bar,
      h("div.row.eqswitches", null, h("label.row", null, here, t("eqHere"))), chart, figures,
      h("div.row", null, h("label.row.eqpick", null, t("eqProf"), pick), drop, keep), h("div.row", null, record, listen, h("span.quiet", null, t("eqTry"))), note);
    box.tell = tell;
    box.addEventListener("keydown", (e) => { if (e.key === "Escape") { close(); document.querySelector(".eqring")?.focus(); } });
    // The window can be moved at its title.
    let from = null;
    bar.addEventListener("pointerdown", (e) => { if (e.button || e.target.closest("button")) return; e.preventDefault(); bar.setPointerCapture(e.pointerId); const r = box.getBoundingClientRect(); from = [e.clientX - r.left, e.clientY - r.top]; });
    const to = (x, y) => { box.style.left = Math.max(0, Math.min(innerWidth - box.offsetWidth, x)) + "px"; box.style.top = Math.max(0, Math.min(innerHeight - 60, y)) + "px"; box.style.right = box.style.bottom = "auto"; box.style.transform = "none"; };
    bar.addEventListener("pointermove", (e) => { if (from) to(e.clientX - from[0], e.clientY - from[1]); });
    for (const what of ["pointerup", "pointercancel", "lostpointercapture"]) bar.addEventListener(what, () => { from = null; });

    refresh = () => {
      const nodes = filters(sample, set), dots = level(nodes, Float32Array.from(set.bands, ([f]) => f));
      line.setAttribute("d", [...level(nodes, places)].map((db, i) => `${i ? "L" : "M"}${i * 5} ${inside(Y(db)).toFixed(1)}`).join(""));
      line.classList.toggle("off", !set.on);
      set.bands.forEach(([f, db], i) => {
        const el = handles[i], said = `${f} Hz, ${db > 0 ? "+" : ""}${db} dB`;
        [el.x, el.y] = [X(f), inside(Y(dots[i]))]; // on the curve, which is the sum of all bands
        el.setAttribute("transform", `translate(${el.x.toFixed(1)} ${el.y.toFixed(1)})`);
        el.setAttribute("aria-valuetext", said);
        el.setAttribute("aria-valuenow", db);
        cells[i + 1].replaceChildren(h("span.quiet", null, `${i + 1}: ${f} Hz`), h("strong", null, `${db > 0 ? "+" : ""}${db} dB`));
      });
      [cutter.x, cutter.y] = [X(set.cut || LOW), H - 12];
      cutter.setAttribute("transform", `translate(${Math.max(10, cutter.x).toFixed(1)} ${cutter.y})`);
      cutter.classList.toggle("none", !set.cut);
      cutter.setAttribute("aria-valuetext", set.cut ? set.cut + " Hz" : t("eqOff"));
      cutter.setAttribute("aria-valuenow", set.cut);
      cells[0].replaceChildren(h("span.quiet", null, t("eqCut")), h("strong", null, set.cut ? set.cut + " Hz" : t("eqOff")));
      here.checked = set.on;
      const mine = set.own.findIndex((p) => p.name === set.name && like(p, set)), ready = READY.findIndex((r) => r[0] === set.name && like({ cut: r[1], bands: r[2] }, set)), now = mine >= 0 ? "o:" + mine : ready >= 0 ? "r:" + ready : "";
      const list = [["", t("eqMine")], ...READY.map((r, i) => ["r:" + i, named(r[0])]), ...set.own.map((p, i) => ["o:" + i, p.name])], known = JSON.stringify(list);
      if (pick.known !== known) { pick.known = known; pick.replaceChildren(...list.map(([v, text]) => h("option", { value: v }, text))); }
      if (document.activeElement !== pick || pick.value !== now) pick.value = now;
      drop.hidden = mine < 0;
      record.textContent = trial.state === "record" ? "■ " + t("stop") : "● " + t("eqRec");
      listen.textContent = trial.state === "play" ? "■ " + t("stop") : "▶ " + t("eqPlay");
      record.disabled = !!tx.on || trial.state === "play";
      listen.disabled = !!tx.on || trial.state === "record" || !trial.sound;
    };
    document.body.append(box);
    refresh();
    box.querySelector("input").focus();
  };

  /** As large as a rotary control and made of the same parts, so it stands in line with them. */
  const button = () => {
    const arc = "M19.59 80.41A43 43 0 1 1 80.41 80.41";
    const face = g("svg", { viewBox: "0 0 100 100", class: "dialring eqring", role: "button", tabindex: 0, "aria-label": t("eqT"), "aria-haspopup": "dialog" }, g("path", { class: "rail", d: arc }), g("path", { class: "arc", d: arc }), g("circle", { cx: 50, cy: 50, r: 33 }),
      ...[[38, 56], [50, 42], [62, 51]].flatMap(([x, y]) => [g("path", { class: "stick", d: `M${x} 34V66` }), g("circle", { class: "knobby", cx: x, cy: y, r: 5 })]));
    face.addEventListener("click", open);
    face.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    const el = h("div.knob.ringed", { title: t("eqOpen") }, h("div", null, h("span", null, "EQ")), h("div.ringbox", null, face));
    ctx.live(() => face.classList.toggle("lit", set.on));
    return el;
  };
  return { load, close, button, again: () => trial.route(set), update: () => { if (tx.on) trial.halt(); refresh(); }, get quiet() { return trial.busy; } };
}
