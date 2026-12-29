// The page SSTV: pictures by radio. The picture to be sent is made here and handed over as raw points; the tones are made by sstvcode.py.

import { Fall, LOW, HIGH } from "/static/digital.js";
import { cameraView } from "/static/webcam.js";

/** Kept while the page is drawn anew. */
const keep = { shown: null, cleared: 0, began: 0, last: "", list: [], modes: [], remove: false, back: null, inset: null, top: null, bottom: "", color: "#ffffff", mine: false, sent: 0 };
const gone = new Map(); // pictures that are about to be deleted, with their timers

const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
const load = (src) => new Promise((done, bad) => { const im = new Image(); im.onload = () => done(im); im.onerror = () => bad(new Error("picture")); im.src = src; });

/** Without a picture of one's own: a calm background with colour bars. */
function plainBack() {
  const c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = 640; c.height = 512;
  const sky = g.createLinearGradient(0, 0, 0, 512);
  sky.addColorStop(0, "#1f4f8f"); sky.addColorStop(1, "#0c1a33");
  g.fillStyle = sky;
  g.fillRect(0, 0, 640, 512);
  ["#ffffff", "#ffe600", "#00d0e6", "#22c03c", "#d23ccf", "#e23131", "#2b46e0", "#000000"].forEach((color, i) => { g.fillStyle = color; g.fillRect(i * 80, 200, 80, 110); });
  return c;
}

export function sstvPage(ctx) {
  const { h, t, api, fail, rig, tx, sstv, me, press, command, options, live, receiver, update, draft, mine } = ctx;
  if (sstv.error) return { knobs: () => [], top: h("section.panel.grow", null, h("h1", null, "SSTV"), h("p", null, t("e_" + sstv.error))), under: [] };
  const send = (cmd, value) => command({ dev: "sstv", cmd, value, log: ctx.log() });
  const modeOf = (name) => keep.modes.find((m) => m.id === name) || { id: name, width: 320, height: 256, seconds: 0 };
  let wrong = "";
  const tell = (text) => { wrong = text; update(); };

  // -- what is heard
  const canvas = h("canvas", { width: 1500, height: 100, role: "img", "aria-label": t("wf") }), hint = h("p"), fall = new Fall(canvas, null);
  const mark = (hz, name) => { const m = h("div.tone.of" + (hz === 1200 ? "Space" : "Mark"), null, h("b", null, name)); m.style.left = (hz - LOW) / (HIGH - LOW) * 100 + "%"; return m; };
  receiver.tap = (block) => { if (sstv.on && !tx.on) fall.feed(block); };
  live(() => { hint.hidden = !!sstv.on; hint.textContent = t("ftOff"); });
  const box = h("div.ftfall.stfall", { title: t("piClick"), onclick: (e) => {
    const r = box.getBoundingClientRect(), hz = LOW + (e.clientX - r.left) / r.width * (HIGH - LOW) - 1200;
    if (Math.abs(hz) >= 10 && Math.abs(hz) <= 1500) send("tune", hz);
  } }, canvas, mark(1200, "Sync"), mark(1500, t("piBlack")), mark(2300, t("piWhite")), hint);
  // Beside the frequency: the needle shows where the line marks are, the middle is right.
  const needle = h("i"), scale = h("div.sttune", { role: "img", "aria-label": t("piTune") }, h("b"), needle, h("small", null, "−300"), h("small", null, "0"), h("small", null, "+300 Hz")), says = h("strong", { role: "status" });
  const goto = h("button.b.small.main", { type: "button", onclick: () => { if (sstv.tune) send("tune", sstv.tune.off); } }, t("piSet"));
  live(() => {
    const now = sstv.on && !sstv.sending ? sstv.tune : null, off = now?.off || 0, fits = Math.abs(off) <= 25, fm = /FM/.test(rig.mode || ""), up = off > 0 !== ["PKTLSB", "LSB", "RTTY"].includes(rig.mode);
    needle.hidden = !now;
    needle.style.left = 50 + Math.max(-49, Math.min(49, off / 6)) + "%"; // the scale goes to 300 Hz on both sides
    needle.className = fits ? "good" : "warn";
    says.className = now ? (fits ? "good" : "warn") : "quiet";
    says.textContent = !now ? t("piNoSig") : `${now.mode}: ${fits ? t("rtFits") : fm ? `${off > 0 ? "+" : "−"}${Math.abs(off)} Hz` : `${t(up ? "piUp" : "piDown")} ${Math.round(Math.abs(off) / 10) * 10} Hz`}`;
    goto.hidden = !now || fits || fm;
  });
  const top = h("section.panel.tight", null, box, h("div.row.sttuner", null, h("span", null, t("piTune")), scale, says, goto));

  // -- receiving
  const view = h("canvas", { width: 320, height: 256, role: "img", "aria-label": t("ftSlotRx") }), line = h("div.stline", { hidden: true }), empty = h("p", null, t("piWait")), what = h("span", { role: "status" });
  const paint = (rows) => {
    const g = view.getContext("2d");
    for (const [first, data] of rows) {
      const raw = bytes(data), w = view.width, high = raw.length / 3 / w, im = g.createImageData(w, high);
      for (let i = 0, k = 0; i < raw.length; i += 3, k += 4) { im.data[k] = raw[i]; im.data[k + 1] = raw[i + 1]; im.data[k + 2] = raw[i + 2]; im.data[k + 3] = 255; }
      g.putImageData(im, 0, first);
    }
  };
  const begin = () => {
    const rx = sstv.rx;
    if (!rx || keep.began === rx.began && view.width === rx.width && view.dataset.began === String(rx.began)) return;
    keep.began = rx.began;
    view.dataset.began = rx.began;
    view.width = rx.width;
    view.height = rx.height; // this also clears it
    keep.last = "";
  };
  ctx.onRows((rows) => { begin(); if (sstv.rx) paint(rows); });
  const showSaved = async (entry) => {
    if (sstv.rx) return;
    if (!entry) { keep.last = ""; view.getContext("2d").clearRect(0, 0, view.width, view.height); return; }
    try {
      const im = await load("/api/sstv/picture/" + entry.id);
      if (sstv.rx) return;
      view.width = im.naturalWidth;
      view.height = im.naturalHeight;
      view.getContext("2d").drawImage(im, 0, 0);
      keep.last = entry.id;
    } catch { /* it is gone */ }
  };
  const force = h("select.i.slim", { "aria-label": "Mode", onchange: () => { update(); force.blur(); } });
  const starts = h("button.b.small", { type: "button", title: t("piStartN"), onclick: () => send("start", force.value) }, t("piStart")), leaves = h("button.b.small", { type: "button", onclick: () => send("leave") }, t("cancel"));
  const always = h("input", { type: "checkbox", onchange: () => send("set", { always: always.checked }) });
  live(() => {
    const rx = sstv.rx;
    begin();
    empty.hidden = !!(rx || keep.last);
    line.hidden = !rx;
    if (rx) line.style.top = rx.row / rx.height * 100 + "%";
    what.className = rx ? "good" : "quiet";
    what.textContent = rx ? `${rx.mode}, ${Math.round(rx.row / rx.height * 100)} %, ${t("piLeft")} ${rx.left} s` : sstv.on ? t("piWait") : t("ftOff");
    starts.disabled = !force.value || !!sstv.sending;
    leaves.hidden = !rx;
    if (document.activeElement !== always) always.checked = !!sstv.always;
  });
  // The picture in the large view, as soon as it is complete.
  const shownNow = () => (sstv.rx ? null : keep.list.find((e) => e.id === keep.last));
  const answers = h("button.b.small.main", { type: "button", onclick: () => {
    const e = shownNow();
    if (!e) return;
    if (!e.call && !his()) { open(e); return; } // there somebody can write down the callsign he reads in the picture
    answer(e);
  } }, t("piAns")), logs = h("button.b.small", { type: "button", onclick: () => { const e = shownNow(); if (e) toLog(e); } }, t("piLog"));
  const drops = h("button.b.small", { type: "button", onclick: () => { keep.cleared = shownNow()?.time || 0; showSaved(); update(); } }, t("clear")); // the picture itself stays below
  const shows = h("div.stview", { onclick: () => { const e = shownNow(); if (e) open(e); } }, view, line, empty);
  live(() => { const e = shownNow(); answers.hidden = logs.hidden = drops.hidden = !e; answers.disabled = !!sstv.sending; shows.classList.toggle("more", !!e); });
  const left = h("section.panel.tight", { "aria-label": t("ftSlotRx") }, h("div.row.apart", null, h("h2", null, t("ftSlotRx")), what), h("div.stbeside", null, shows, h("div.stcol", null, force, starts, leaves, answers, logs, drops)),
    me.admin && h("label.row", { title: t("piNightN") }, always, t("piNight")));

  // -- the picture to be sent
  const out = h("canvas", { width: 320, height: 256, role: "img", "aria-label": t("cwSend") }), sent = h("div.stline", { hidden: true });
  const compose = () => {
    const m = modeOf(sstv.mode), g = out.getContext("2d"), w = out.width = m.width, high = out.height = m.height;
    const cover = (im, x, y, a, b) => {
      const iw = im.naturalWidth || im.width, ih = im.naturalHeight || im.height, s = Math.max(a / iw, b / ih);
      g.drawImage(im, (iw - a / s) / 2, (ih - b / s) / 2, a / s, b / s, x, y, a, b);
    };
    g.imageSmoothingQuality = "high";
    cover(keep.back ||= plainBack(), 0, 0, w, high);
    const small = keep.inset && { w: Math.round(w * 0.36), h: Math.round(high * 0.36) }, gap = Math.round(w * 0.025);
    if (small) {
      g.fillStyle = "#ffffff";
      g.fillRect(w - small.w - gap - 2, high - small.h - gap - 2, small.w + 4, small.h + 4);
      cover(keep.inset, w - small.w - gap, high - small.h - gap, small.w, small.h);
    }
    const write = (text, y, room, base) => {
      if (!text) return;
      let size = high * 0.15;
      const font = () => { g.font = `800 ${size}px "DejaVu Sans", Verdana, Arial, sans-serif`; };
      font();
      while (size > high * 0.05 && g.measureText(text).width > room) { size *= 0.95; font(); }
      g.textBaseline = base;
      g.lineJoin = "round";
      g.lineWidth = size * 0.22;
      g.strokeStyle = keep.color === "#000000" ? "#ffffff" : "#000000";
      g.strokeText(text, gap, y);
      g.fillStyle = keep.color;
      g.fillText(text, gap, y);
    };
    write(keep.top, gap, w - 2 * gap, "top");
    write(keep.bottom, high - gap, w - 2 * gap - (small ? small.w + gap : 0), "alphabetic");
  };
  const text = (key, name) => { const e = h("input.i", { value: keep[key] || "", maxlength: 60, "aria-label": name, placeholder: name, autocomplete: "off", spellcheck: "false", oninput: () => { keep[key] = e.value; compose(); } }); return e; };
  const above = text("top", t("piTop")), below = text("bottom", t("piBottom"));
  const color = h("input.stcolor", { type: "color", value: keep.color, "aria-label": t("piColor"), title: t("piColor"), oninput: () => { keep.color = color.value; compose(); } });
  const words = (one, two) => { above.value = keep.top = one; below.value = keep.bottom = two; };
  const his = () => (draft().call || document.querySelector("form.log [data-key=call]")?.value || "").trim().toUpperCase();
  const take = (call) => {
    if (!call) return;
    draft().call = call;
    const box = document.querySelector("form.log [data-key=call]");
    if (box) { box.value = call; box.dispatchEvent(new Event("input", { bubbles: true })); }
  };
  const inset = h("input", { type: "checkbox", onchange: async () => { await putInset(inset.checked ? keep.list[0] : null); compose(); } });
  const putInset = async (entry) => {
    try { keep.inset = entry ? await load("/api/sstv/picture/" + entry.id) : null; } catch { keep.inset = null; }
    inset.checked = !!keep.inset;
  };
  const templates = {
    cq: async () => { await putInset(null); words("CQ SSTV", ["de", mine(), me.station.locator].filter(Boolean).join(" ")); },
    answer: async (entry = shownNow() || there()[0]) => {
      // The other station gets its answer in the mode that it has used.
      if (entry && !sstv.sending && entry.mode !== sstv.mode && keep.modes.some((m) => m.id === entry.mode)) send("set", { mode: entry.mode });
      await putInset(entry); words(`${his() || entry?.call || "?"} de ${mine()}`, "UR 595");
    },
    bye: async () => { await putInset(null); words(`${his() || "?"} de ${mine()}`, "TNX QSO, 73!"); },
  };
  const answer = async (e) => { if (e.call) take(e.call); await templates.answer(e); compose(); out.scrollIntoView({ block: "center" }); };
  const toLog = (e) => {
    if (e.call) take(e.call);
    document.querySelector("form.log")?.scrollIntoView({ block: "center" });
    document.querySelector("form.log [data-key=call]")?.focus({ preventScroll: true });
  };
  const template = (name, id) => h("button.b.small", { type: "button", onclick: async () => { await templates[id](); compose(); } }, name);
  if (keep.top === null) { keep.top = "CQ SSTV"; keep.bottom = ["de", mine(), me.station.locator].filter(Boolean).join(" "); above.value = keep.top; below.value = keep.bottom; }

  const use = async (blob) => {
    tell("");
    const url = await new Promise((done) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = () => done(""); r.readAsDataURL(blob); });
    try {
      const im = await load(url), c = document.createElement("canvas"), s = Math.min(1, 1280 / Math.max(im.naturalWidth, im.naturalHeight)); // the full size of a photo is not needed
      c.width = Math.max(1, Math.round(im.naturalWidth * s));
      c.height = Math.max(1, Math.round(im.naturalHeight * s));
      const g = c.getContext("2d");
      g.imageSmoothingQuality = "high";
      g.drawImage(im, 0, 0, c.width, c.height);
      keep.back = c;
      compose();
    } catch { tell(t("piBad")); }
  };
  const file = h("input", { type: "file", accept: "image/*", hidden: true, onchange: () => { if (file.files[0]) use(file.files[0]); file.value = ""; } });
  const fromCamera = () => {
    const all = ctx.cams(), views = all.map((cam) => { const v = cameraView({ h, t }, cam); return h("div.stcam", null, all.length > 1 && h("strong", null, cam.name), v.box, h("button.b.main", { type: "button", onclick: async () => { const blob = await v.photo(); if (blob) { await use(blob); box.close(); } } }, t("piShot"))); });
    const box = h("dialog.panel.stcams", { "aria-label": "Webcam", onclose: () => box.remove() }, h("div.row.apart", null, h("h2", null, "Webcam"), h("button.b.small", { type: "button", onclick: () => box.close() }, t("cancel"))), h("div.stcamrow", null, views));
    document.body.append(box);
    box.showModal();
  };
  const camera = h("button.b.small", { type: "button", onclick: fromCamera }, t("piCam"));

  // -- sending
  const pick = h("select.i.slim", { "aria-label": "Mode", onchange: () => { send("set", { mode: pick.value }); pick.blur(); } });
  const goes = h("button.b.main", { type: "button", onclick: async () => {
    tell("");
    if (sstv.sending) return;
    if (!mine()) { tell(fail("call")); return; }
    compose();
    const m = modeOf(sstv.mode), raw = out.getContext("2d").getImageData(0, 0, out.width, out.height).data, rgb = new Uint8Array(raw.length / 4 * 3);
    for (let i = 0, k = 0; i < raw.length; i += 4) { rgb[k++] = raw[i]; rgb[k++] = raw[i + 1]; rgb[k++] = raw[i + 2]; }
    goes.disabled = true;
    try {
      await api("POST", "sstv/picture?mode=" + encodeURIComponent(m.id), new Blob([rgb]));
      keep.mine = true;
      keep.sent = Date.now();
      send("send");
      watch();
    } catch (err) { tell(fail(err.message)); }
    goes.disabled = false;
  } }, t("cwSend"));
  const halt = () => { command({ dev: "tx", cmd: "stop" }); };
  let beat = 0;
  const watch = () => { beat ||= setInterval(() => {
    const young = Date.now() - keep.sent < 4000;
    if (!ctx.here() && sstv.sending) halt(); // whoever leaves the page does not see any more what is sent
    if (!ctx.here() || !out.isConnected || !sstv.sending && !young) { clearInterval(beat); beat = 0; if (!sstv.sending) keep.mine = false; return; }
    send("beat");
  }, 500); };
  if (sstv.sending && keep.mine) watch();
  const error = h("p.error.note", { role: "alert" }), doing = h("span"), locked = h("div.alarm", { role: "alert" }), why = h("p"), warn = h("p.warn");
  locked.append(why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  let drawn = "";
  live(() => {
    const m = modeOf(sstv.mode), limit = tx.seconds, on = !!sstv.sending;
    if (document.activeElement !== pick) pick.value = sstv.mode;
    pick.disabled = on;
    if (drawn !== m.id + m.width) { drawn = m.id + m.width; compose(); }
    error.textContent = wrong || ctx.note() || (sstv.note ? fail(sstv.note) : "");
    error.hidden = !error.textContent;
    locked.hidden = !tx.stop;
    if (tx.stop) why.textContent = t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr}` : "");
    warn.textContent = !tx.enabled ? t("txIsOff") : limit && m.seconds > limit ? t("e_sstv_long") : "";
    warn.hidden = !warn.textContent;
    goes.disabled = on || !tx.enabled || rig.status !== "online";
    doing.textContent = on ? `${sstv.user !== me.user ? sstv.user + ", " : ""}${sstv.done} %, ${t("piLeft")} ${Math.max(0, Math.round(m.seconds * (1 - sstv.done / 100)))} s${rig.meters?.ALC > 0.1 ? `, ALC ${Math.round(rig.meters.ALC * 100)} %!` : ""}` : tx.enabled ? `${t("rtMax")} ${Math.min(tx.sstv ?? 50, tx.power ?? 100)} %` : "";
    doing.className = on ? "warn" : "quiet";
    sent.hidden = !on;
    sent.style.top = sstv.done + "%";
    camera.hidden = !ctx.cams().length;
  });
  const drop = h("div.stview", { ondragover: (e) => e.preventDefault(), ondrop: (e) => { e.preventDefault(); const one = [...e.dataTransfer.files].find((f) => f.type.startsWith("image/")); if (one) use(one); } }, out, sent);
  const pasted = (e) => {
    if (!out.isConnected) { document.removeEventListener("paste", pasted); return; }
    const one = [...e.clipboardData?.files || []].find((f) => f.type.startsWith("image/"));
    if (one) { e.preventDefault(); use(one); }
  };
  document.addEventListener("paste", pasted);
  const pressed = (e) => {
    if (!out.isConnected) { document.removeEventListener("keydown", pressed); return; }
    if (e.key === "Escape" && !document.querySelector("dialog[open]")) halt();
  };
  document.addEventListener("keydown", pressed);
  const right = h("section.panel.tight", { "aria-label": t("cwSend") }, h("div.row.apart", null, h("h2", null, t("cwSend")), doing), locked, h("div.stbeside", null, drop, h("div.stcol", null, h("button.b.small", { type: "button", title: t("piFileN"), onclick: () => file.click() }, t("piFile")), camera, template("CQ", "cq"), template(t("piAns"), "answer"), template("73", "bye"))), file,
    h("div.sttext", null, above, below, color), h("label.row", null, inset, t("piInset")), warn, error,
    h("div.row", null, pick, goes, h("button.b.halt", { type: "button", onclick: halt }, `${t("stop")} (ESC)`)));

  // -- the pictures that were received
  const gallery = h("div.stlist"), count = h("span.quiet"), more = h("button.b.small", { type: "button", onclick: () => { many += 24; show(); } }, t("piMore"));
  let many = 12;
  const when = (e) => new Date(e.time * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
  const about = (e) => [when(e), e.mode, e.freq ? (e.freq / 1000).toFixed(1) + " kHz" : ""].filter(Boolean).join(", ");
  // One click is enough. For some seconds it can be taken back, only then the picture is really deleted.
  const there = () => keep.list.filter((e) => !gone.has(e.id)), latest = () => there().find((e) => e.time > keep.cleared); // a cleared view waits for the next picture
  const undo = h("div.row.stundo", { role: "status", hidden: true }, h("span", null, t("piGone")), h("button.b.small", { type: "button", onclick: () => { const id = [...gone.keys()].at(-1); clearTimeout(gone.get(id)); gone.delete(id); show(); if (!keep.last) showSaved(latest()); } }, t("piUndo")));
  const remove = (e) => {
    if (gone.has(e.id)) return;
    gone.set(e.id, setTimeout(async () => {
      try { await api("DELETE", "sstv/picture/" + e.id); keep.list = keep.list.filter((x) => x.id !== e.id); } catch (err) { tell(fail(err.message)); }
      gone.delete(e.id);
      show();
    }, 7000));
    show();
    if (keep.last === e.id) showSaved(latest());
    update();
  };
  const open = (e) => {
    const src = "/api/sstv/picture/" + e.id, call = h("input.i", { value: e.call, maxlength: 12, autocapitalize: "characters", autocomplete: "off", "aria-label": t("callsign"), placeholder: t("callsign") }), bad = h("p.error.note", { role: "alert" });
    const named = async () => {
      const now = call.value.trim().toUpperCase();
      if (now === e.call) return true;
      try { await api("PUT", "sstv/picture/" + e.id, { call: now }); e.call = now; show(); return true; } catch (err) { bad.textContent = fail(err.message); return false; }
    };
    const act = (f) => async () => { if (await named()) { box.close(); await f(); } };
    const box = h("dialog.panel.stbig", { "aria-label": about(e), onclose: () => box.remove() }, h("div.row.apart", null, h("strong", null, about(e)), h("button.b.small", { type: "button", "aria-label": t("hide"), onclick: () => { named(); box.close(); } }, "✕")),
      h("img", { src, alt: about(e) }), h("div.row", null, call, h("button.b.main", { type: "button", onclick: act(() => answer(e)) }, t("piAns")),
        h("button.b", { type: "button", onclick: act(() => toLog(e)) }, t("piLog")),
        h("a.b", { href: src, download: `SSTV-${when(e).slice(0, 16).replace(/[ :]/g, "-")}${e.call ? "-" + e.call.replace(/\//g, "_") : ""}.jpg` }, t("piGet")),
        keep.remove && h("button.b.danger", { type: "button", onclick: () => { remove(e); box.close(); } }, t("del"))), bad);
    document.body.append(box);
    box.showModal();
  };
  const show = () => {
    const list = there();
    undo.hidden = !gone.size;
    gallery.replaceChildren(...list.slice(0, many).map((e) => h("div.stcell", null, h("button.stone", { type: "button", title: about(e), onclick: () => open(e) }, h("img", { src: "/api/sstv/picture/" + e.id, alt: "", loading: "lazy" }), h("span", null, `${when(e).slice(11, 16)} ${e.call || e.mode}`)), keep.remove && h("button.sttrash", { type: "button", title: t("del"), "aria-label": `${t("del")}: ${about(e)}`, onclick: () => remove(e) }, ctx.bin()))));
    count.textContent = list.length ? t("piKeep") : t("piNone");
    more.hidden = list.length <= many;
  };
  let seen = sstv.pictures;
  const look = async (fresh) => {
    try {
      const got = await api("GET", "sstv");
      Object.assign(keep, { list: got.pictures, modes: got.modes, remove: got.remove });
      const old = force.value;
      force.replaceChildren(...options([["", t("piAuto")], ...got.modes.map((m) => [m.id, m.id])], old));
      pick.replaceChildren(...options(got.modes.map((m) => [m.id, `${m.id}, ${m.seconds} s`]), sstv.mode));
      drawn = "";
      show();
      if (sstv.rx && !fresh) { begin(); paint(got.rows); } else if (!sstv.rx) showSaved(latest());
    } catch { /* again with the next picture */ }
    update();
  };
  live(() => { if (sstv.pictures !== seen) { seen = sstv.pictures; look(true); } });
  setTimeout(look);
  const under = h("section.panel.tight", { "aria-label": t("piGot") }, h("div.row.apart", null, h("h2", null, t("piGot")), undo, count), gallery, more);
  return { knobs: () => [ctx.powerKnob()].filter(Boolean), top, under: [h("div.pair.stpair", null, left, right), under] };
}
