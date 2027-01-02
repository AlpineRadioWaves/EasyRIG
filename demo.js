/* The demo on the web: stands in for the server of EasyRIG. Loaded before app.js.
   Everything here is invented: radio, rotator, antenna, signals, callsigns. Nothing leaves the browser. */
(() => {
  "use strict";
  const real = window.fetch.bind(window), load = async (name) => (await real("demo/" + name)).json();
  const ready = load("answers.json"), later = (ms) => new Promise((done) => setTimeout(done, ms));
  const copy = (x) => JSON.parse(JSON.stringify(x)), pick = (list) => list[Math.floor(Math.random() * list.length)], now = () => Math.floor(Date.now() / 1000);
  const TEXT = {"de": ["Demo: Funkgerät, Rotor, Signale und Rufzeichen sind erfunden, gesendet wird nichts.", "EasyRIG auf GitHub", "Das geht in der Demo nicht. Dafür braucht es ein echtes EasyRIG."], "en": ["Demo: radio, rotator, signals and callsigns are invented, nothing is transmitted.", "EasyRIG on GitHub", "Not possible in the demo. This needs a real EasyRIG."], "fr": ["Démo : émetteur-récepteur, rotor, signaux et indicatifs sont inventés, rien n’est émis.", "EasyRIG sur GitHub", "Impossible dans la démo. Il faut un vrai EasyRIG."], "es": ["Demo: la radio, el rotor, las señales y los indicativos son inventados, no se transmite nada.", "EasyRIG en GitHub", "No es posible en la demo. Hace falta un EasyRIG real."], "pt": ["Demo: rádio, rotor, sinais e indicativos são inventados, nada é transmitido.", "EasyRIG no GitHub", "Não é possível na demo. É preciso um EasyRIG real."], "it": ["Demo: radio, rotore, segnali e nominativi sono inventati, non si trasmette nulla.", "EasyRIG su GitHub", "Non è possibile nella demo. Serve un vero EasyRIG."], "nl": ["Demo: radio, rotor, signalen en roepnamen zijn verzonnen, er wordt niets uitgezonden.", "EasyRIG op GitHub", "Dat kan niet in de demo. Daarvoor is een echte EasyRIG nodig."], "da": ["Demo: radio, rotor, signaler og kaldesignaler er opfundet, der sendes intet.", "EasyRIG på GitHub", "Det er ikke muligt i demoen. Det kræver et rigtigt EasyRIG."], "sv": ["Demo: radio, rotor, signaler och anropssignaler är påhittade, inget sänds.", "EasyRIG på GitHub", "Det går inte i demon. Det kräver ett riktigt EasyRIG."], "nb": ["Demo: radio, rotor, signaler og kallesignaler er oppdiktet, ingenting sendes.", "EasyRIG på GitHub", "Det går ikke i demoen. Det krever et ekte EasyRIG."], "ru": ["Демо: трансивер, ротатор, сигналы и позывные вымышлены, ничего не передаётся.", "EasyRIG на GitHub", "В демо это невозможно. Нужен настоящий EasyRIG."], "zh": ["演示：电台、旋转器、信号和呼号均为虚构，不会发射任何信号。", "GitHub 上的 EasyRIG", "演示中无法使用，需要真正的 EasyRIG。"], "ja": ["デモ：無線機、ローテーター、信号、コールサインは架空のもので、送信はしません。", "GitHub の EasyRIG", "デモではできません。実際の EasyRIG が必要です。"], "ko": ["데모: 무전기, 로테이터, 신호, 호출부호는 모두 가상이며 송신하지 않습니다.", "GitHub의 EasyRIG", "데모에서는 할 수 없습니다. 실제 EasyRIG가 필요합니다."], "cs": ["Demo: transceiver, rotátor, signály a volací značky jsou smyšlené, nic se nevysílá.", "EasyRIG na GitHubu", "V demu to nejde. Je potřeba skutečný EasyRIG."], "pl": ["Demo: radio, rotor, sygnały i znaki są zmyślone, nic nie jest nadawane.", "EasyRIG na GitHubie", "W demo to niemożliwe. Potrzebny jest prawdziwy EasyRIG."], "hr": ["Demo: uređaj, rotor, signali i pozivne oznake su izmišljeni, ništa se ne odašilje.", "EasyRIG na GitHubu", "To nije moguće u demu. Potreban je pravi EasyRIG."], "hu": ["Demó: a rádió, a forgató, a jelek és a hívójelek kitaláltak, semmi sem kerül adásba.", "EasyRIG a GitHubon", "A demóban ez nem lehetséges. Ehhez valódi EasyRIG kell."]};
  const words = () => TEXT[(document.documentElement.lang || "en").slice(0, 2)] || TEXT.en;

  // -- the note above the page, and what cannot be done here ----------------
  const bar = document.createElement("div"), line = document.createElement("span"), link = document.createElement("a"), toast = document.createElement("div");
  bar.className = "demo-bar";
  link.href = "https://github.com/AlpineRadioWaves/EasyRIG";
  toast.className = "demo-toast";
  toast.setAttribute("role", "status");
  bar.append(line, " ", link);
  const paint = () => { line.textContent = words()[0]; link.textContent = words()[1]; };
  let hiding = 0;
  const refuse = () => { toast.textContent = words()[2]; toast.classList.add("on"); clearTimeout(hiding); hiding = setTimeout(() => toast.classList.remove("on"), 4000); };
  document.addEventListener("DOMContentLoaded", () => { document.body.prepend(bar); document.body.append(toast); paint(); });
  new MutationObserver(paint).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
  document.addEventListener("click", (e) => { if (e.target.closest?.('a[href^="/api/"]')) { e.preventDefault(); refuse(); } }, true);
  if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = async () => { refuse(); throw new DOMException("demo", "NotFoundError"); }; // no microphone of a visitor

  // -- the station ------------------------------------------------------------
  let A = null, page = "other", opened = performance.now(), at = -1, film = null, number = 1e6, rows = [], pictureRows = [], azimuth = 0;
  const S = {}, films = {}, sockets = new Set(), extra = {};
  const tell = (data) => { for (const s of sockets) s.say(JSON.stringify(data)); };
  const put = (key, change) => { Object.assign(S[key], change); tell({ [key]: change }); };
  const bandOf = (hz) => (A.bands.find((b) => hz >= b[1] && hz <= b[2]) || [""])[0], band = (name) => A.bands.find((b) => b[0] === name);
  const usualWidth = (mode) => {
    const want = { CW: 500, CWR: 500, RTTY: 500, RTTYR: 500, PKTUSB: 3000, PKTLSB: 3000, AM: 9000, FM: 16000 }[mode] || 2400, steps = S.rig.caps.widths[mode];
    return steps ? steps.reduce((a, b) => (Math.abs(b - want) < Math.abs(a - want) ? b : a)) : want;
  };

  const begun = ready.then((answers) => {
    A = answers;
    Object.assign(S, copy(A.state));
    if (A.answers.settings?.club) A.answers.settings.club.own ||= { name: A.answers.me?.owner || "OE1XYZ", person: "", last: null }; // newer than the recording
    for (const part of [A.answers.settings?.services, A.answers.settings?.club_services]) if (part) part.qrzlog ||= { call: "", stored: false, auto: true, ready: false }; // newer than the recording
    Object.assign(S.sdr, { status: "online", error: "" });
    azimuth = S.rotor.az ?? 0;
    S.rig.other ||= { freq: 14225000, mode: "USB", width: 2400 };
    rows = A.log.map((q) => ({ ...Object.fromEntries(A.columns.map((c) => [c, ""])), uploads: {}, ...q }));
    const shift = Math.floor((Date.now() - Date.parse(rows[0].time.replace(" ", "T") + "Z")) / 86400000) * 86400000; // the latest one was today or yesterday
    for (const q of rows) q.time = new Date(Date.parse(q.time.replace(" ", "T") + "Z") + shift).toISOString().slice(0, 19).replace("T", " ");
    rows.forEach((q, i) => { q.uploads = i < 2 ? {} : i < 4 ? { lotw: ["ok", ""] } : i === 5 ? { lotw: ["ok", ""], wavelog: ["ok", ""], clublog: ["changed", ""] } : { lotw: ["ok", ""], wavelog: ["ok", ""], clublog: ["ok", ""] }; });
    const young = (list) => { const last = Math.max(...list.map((x) => x.time)); for (const x of list) x.time += now() - last - 20; };
    young(A.answers.spots.spots || A.answers.spots);
    if (A.answers.xota.spots.length) young(A.answers.xota.spots);
    if (A.answers.sstv.pictures.length) young(A.answers.sstv.pictures);
    young(A.answers.album.pictures);
    setInterval(tick, 100);
    setInterval(newSpot, 6000);
  });
  const spotList = () => A.answers.spots.spots || A.answers.spots;
  function newSpot() {
    if (document.hidden) return;
    const spot = { ...pick(spotList().slice(0, 60)), id: ++number, time: now() };
    tell({ spots: [spot] });
  }

  // -- radio, rotator, antenna --------------------------------------------------
  function power(on) {
    if (S.rig.power.busy) return "busy_power";
    if (on === (S.rig.status === "online")) return "";
    put("rig", { power: { ...S.rig.power, busy: on ? "on" : "off" }, status: "connecting", error: "" });
    setTimeout(() => put("rig", { power: { ...S.rig.power, busy: "" }, ...(on ? { status: "online", error: "" } : { status: "offline", error: "off" }) }), 2000);
    return "";
  }
  function tune(hz) { put("rig", { freq: hz, band: bandOf(hz), ...(S.rig.split && bandOf(hz) !== S.rig.band ? { split: false, tx: S.rig.vfo } : {}) }); follow(); }
  function mode(name) { if (name !== S.rig.mode) put("rig", { mode: name, width: usualWidth(name) }); }
  function radio(m) {
    const r = S.rig, v = m.value;
    if (m.cmd === "power") return power(!!v);
    if (r.status !== "online") return "offline";
    if (m.cmd === "freq") {
      if (!(v >= 10000 && v <= 1e11)) return "invalid";
      if (m.vfo && m.vfo !== r.vfo) put("rig", { other: { ...r.other, freq: v } }); else tune(v);
    } else if (m.cmd === "band") {
      if (!r.caps.bands.includes(v)) return "invalid";
      const b = band(v);
      if (["USB", "LSB"].includes(r.mode)) mode(b[4]);
      tune(b[3]);
    } else if (m.cmd === "mode") { if (!r.caps.modes.includes(v)) return "invalid"; mode(v); }
    else if (m.cmd === "width") put("rig", { width: Number(v) });
    else if (m.cmd === "level") put("rig", { levels: { ...r.levels, [m.name]: Math.min(r.caps.levels[m.name].max, Math.max(r.caps.levels[m.name].min, Number(v))) } });
    else if (m.cmd === "func") put("rig", { funcs: { ...r.funcs, [m.name]: !!v } });
    else if (m.cmd === "front") {
      if (!r.caps.front?.[m.name]?.some(([value]) => value === v)) return "invalid";
      put("rig", { front: { ...r.front, [m.name]: v } });
    } else if (m.cmd === "rear") put("rig", m.for === "ssb" ? { rear_ssb: v } : { rear: { ...r.rear, gain: v } });
    else if (m.cmd === "notch") put("rig", { funcs: { ...r.funcs, ANF: v === "auto", MN: v === "manual" } });
    else if (m.cmd === "vfo") {
      if (r.split) return "invalid";
      if (v !== r.vfo) { put("rig", { vfo: v, tx: v, freq: r.other.freq, mode: r.other.mode, width: r.other.width, band: bandOf(r.other.freq), other: { freq: r.freq, mode: r.mode, width: r.width } }); follow(); }
    } else if (m.cmd === "copy") put("rig", { other: { freq: r.freq, mode: r.mode, width: r.width } });
    else if (m.cmd === "split") {
      if (v && r.vfo === "B") radio({ cmd: "vfo", value: "A" });
      put("rig", { split: !!v, tx: v ? "B" : r.vfo, ...(v && bandOf(r.other.freq) !== r.band ? { other: { freq: r.freq, mode: r.mode, width: r.width } } : {}) });
    } else return "invalid";
    return "";
  }
  /** The radio goes where a page belongs, like places.py. */
  function place(m) {
    const r = S.rig, there = A.places[m.cmd]?.[m.band || r.band], name = m.band || r.band, low = band(name)?.[4] === "LSB";
    const wanted = { phone: low ? "LSB" : "USB", cw: "CW", rtty: "PKTLSB", sstv: low ? "PKTLSB" : "PKTUSB" }[m.cmd] || "PKTUSB";
    const fits = m.cmd === "phone" ? ["USB", "LSB", "AM", "FM"].includes(r.mode) : m.cmd === "cw" ? ["CW", "CWR"].includes(r.mode) : r.mode === wanted;
    if (!m.band && ["phone", "cw"].includes(m.cmd) && fits && (m.stay || !there || (there[1] <= r.freq && r.freq <= there[2]))) return "";
    if (!there && m.band) return radio({ cmd: "band", value: m.band });
    if (!fits && !(m.cmd === "phone" && !there)) mode(wanted);
    if (there && !m.stay && r.freq !== there[0]) tune(there[0]);
    return "";
  }
  function rotate(m) {
    if (m.cmd === "stop") put("rotor", { target: null });
    else if (m.cmd === "turn") put("rotor", { target: Math.round(m.value) % 360 });
    else if (m.cmd === "speed") put("rotor", { speed: m.value }); else return "invalid";
    return "";
  }
  let element = 0, moveTo = null;
  const wrap = (deg) => ((deg % 360) + 360) % 360;
  let turned = null, goal = null; // degrees from the end stop; with the overlap more than a full turn
  function turning(seconds) {
    const r = S.rotor, stop = r.stop ?? 0;
    turned ??= wrap(azimuth - stop);
    if (r.target === null || r.target === undefined) { goal = null; if (r.moving) put("rotor", { moving: false }); return; }
    if (goal === null || wrap(goal + stop) !== wrap(r.target)) {
      goal = wrap(r.target - stop);
      if (stop === 0 && r.overlap && goal <= r.overlap && Math.abs(goal + 360 - turned) < Math.abs(goal - turned)) goal += 360;
    }
    // It never turns through its stop, like the real one.
    const step = seconds * (r.speeds && r.speed ? 6 + 10 * (r.speed - r.speeds[0]) / Math.max(1, r.speeds[1] - r.speeds[0]) : 12);
    const there = Math.abs(goal - turned) <= step;
    turned = there ? goal : turned + Math.sign(goal - turned) * step;
    azimuth = wrap(turned + stop);
    put("rotor", { az: Math.round(azimuth) % 360, over: stop === 0 && turned >= 360, moving: !there, ...(there ? { target: null } : {}) });
  }
  function follow(now_ = false) {
    const a = S.antenna, khz = Math.round(S.rig.freq / 1000);
    if (!a.enabled || !(a.follow || now_)) return;
    if (khz < a.range[0] || khz > a.range[1]) { if (now_) return "ant_range"; return; }
    if (now_ || Math.abs(khz + (a.offset_on ? a.offset : 0) - a.khz) >= 50) go(khz + (a.offset_on ? a.offset : 0));
    return "";
  }
  function go(khz, dir = S.antenna.dir) { moveTo = { khz, dir, begun: performance.now(), time: 1200 + Math.min(3500, Math.abs(khz - S.antenna.khz) / 3) }; element = 0; put("antenna", { moving: true, progress: 0 }); }
  function moving() {
    if (!moveTo) return;
    const done = Math.min(1, (performance.now() - moveTo.begun) / moveTo.time), percent = Math.round(done * 100);
    if (percent - element >= 5 || done === 1) { element = percent; put("antenna", { progress: percent }); }
    if (done === 1) { put("antenna", { khz: moveTo.khz, dir: moveTo.dir, moving: false, progress: null }); moveTo = null; }
  }
  function aerial(m) {
    const a = S.antenna;
    if (m.cmd === "follow") { put("antenna", { follow: !!m.value }); if (m.value) follow(); }
    else if (m.cmd === "tune") return follow(true) || "";
    else if (m.cmd === "retract") go(0);
    else if (!a.khz) return "ant_retracted";
    else if (m.cmd === "dir") go(a.khz, m.value);
    else if (m.cmd === "nudge") go(a.khz + m.value);
    else if (m.cmd === "offset") put("antenna", { offset_on: !!m.value, offset: m.value ? a.khz - Math.round(S.rig.freq / 1000) : 0 });
    else return "invalid";
    return "";
  }

  // -- what was recorded: text, pictures and sound of each page -------------------
  const NO_FOX = { calling: 0, count: 0, rate: 0, callers: [], queue: [], work: [], done: [], texts: [] };
  const KEYS = { ft: "ft", psk: "psk", rtty: "rtty", sstv: "sstv", cw: "cw", freedv: "freedv", js8: "js8", wspr: "wspr" };
  const reader = (change) => { if (page === "cw" && S.cwread) put("cwread", change); }; // the decoder on the page for telegraphy
  const position = (seconds) => (["ft", "js8", "wspr"].includes(page) ? Date.now() / 1000 : (performance.now() - opened) / 1000) % seconds;
  async function openPage(name) {
    if (name === page) return;
    if (KEYS[page]) put(KEYS[page], { on: false, sending: ["ft", "js8", "wspr"].includes(page) ? "" : false });
    reader({ on: false });
    page = name;
    opened = performance.now();
    film = null;
    at = -1;
    if (!KEYS[name]) return;
    films[name] ||= load(name + ".json");
    const got = await films[name];
    if (page !== name) return;
    film = got;
    opened = performance.now();
    if (heard[name]?.length) show({ [name + "_text"]: [[0, false, "\n"]] });
  }
  function play() {
    if (!film) return;
    const pos = position(film.seconds), key = KEYS[page];
    if (pos < at || at < 0) {
      if (at >= 0) for (const [t, m] of film.said) if (t > at) show(m);
      if (at >= 0 && heard[page]) show({ [page + "_text"]: [[0, false, "\n"]] });
      pictureRows = [];
      put(key, { ...(page === "js8" ? talk({ js8: film.state.js8 }).js8 : film.state[key]), ...(extra[key] || {}) });
      reader(film.state.cwread);
      if (at < 0 && page !== "sstv") { at = pos; return; }
      at = 0;
    }
    for (const [t, m] of film.said) if (t > at && t <= pos) show(m);
    at = pos;
  }
  /** Messages in JS8 are told again each time the recording begins anew, as new ones of the present. */
  const talks = [];
  function talk(m) {
    const round = Math.floor((Date.now() / 1000 + 1) / film.seconds), moved = round * film.seconds - film.begin;
    if (m.js8?.stations) m = { ...m, js8: { ...m.js8, stations: m.js8.stations.map((s) => ({ ...s, time: s.time + moved, band: S.rig.band })) } };
    if (!m.js8_news) return m;
    const news = m.js8_news.map((x) => ({ ...x, id: round % 1e6 * 1000 + x.id, time: x.time + moved, band: S.rig.band }));
    for (const x of news) { const old = talks.findIndex((y) => y.id === x.id); if (old < 0) talks.push(x); else talks[old] = x; }
    talks.splice(0, talks.length - 100);
    return { ...m, js8_news: news };
  }
  function show(m) {
    if (page === "js8" && film) m = talk(m);
    if (m.lines) {
      const minute = Math.floor((Date.now() - 1000) / 60000) * 60000;
      m = { ...m, lines: m.lines.map((l) => ({ ...l, id: ++number, band: S.rig.band, time: l.time - film.begin * 1000 + minute - (l.time - film.begin * 1000 > Date.now() - minute ? 60000 : 0) })) };
      A.answers.lines = [...A.answers.lines, ...m.lines].slice(-200);
    }
    if (m.sstv_rows) { if (m.sstv_rows[0][0] < 3) pictureRows = []; pictureRows.push(...m.sstv_rows); }
    for (const key of ["rtty", "psk"]) if (m[key + "_text"]) { // every piece carries how many characters there were with it
      const got = m[key + "_text"].map(([, sent, text]) => [count[key] += text.length, sent, text]);
      heard[key] = [...heard[key], ...got].slice(-400);
      m = { ...m, [key + "_text"]: got };
    }
    for (const key of Object.values(KEYS)) if (m[key]) { m = { ...m, [key]: { ...m[key], ...(extra[key] || {}) } }; Object.assign(S[key], m[key]); }
    tell(m);
  }
  const count = { rtty: 0, psk: 0 }, heard = { rtty: [], psk: [] };
  const sounds = {};
  const sound = (name) => sounds[name] ||= real(`demo/${name}.mp3`).then((r) => r.arrayBuffer()).then((data) => new OfflineAudioContext(1, 1, 16000).decodeAudioData(data)).then((b) => {
    const from = b.getChannelData(0), to = new Int16Array(from.length);
    for (let i = 0; i < from.length; i++) to[i] = Math.max(-1, Math.min(1, from[i])) * 32767;
    return to;
  });

  let ticks = 0, last = performance.now();
  function tick() {
    const seconds = Math.min(1, (performance.now() - last) / 1000);
    last = performance.now();
    turning(seconds);
    moving();
    play();
    if (++ticks % 3 === 0 && S.rig.status === "online") {
      const s = S.rig.s ?? -15;
      put("rig", { s: Math.round(Math.max(-48, Math.min(18, s + (Math.random() - 0.5) * 12 - (s + 14) * 0.15))) });
    }
  }

  function command(m) {
    if (m.dev === "page") { openPage(m.cmd); return ""; }
    if (m.dev === "place") return place(m);
    if (m.dev === "rotor") return rotate(m);
    if (m.dev === "antenna") return aerial(m);
    if (m.dev === "sdr") { put("sdr", { [m.cmd]: m.value }); return ""; }
    if (m.dev === "tx") return ["stop", "ack"].includes(m.cmd) ? "" : "demo";
    if (m.dev === "cwread" && m.cmd === "clear") { reader({ text: "", tail: "" }); return ""; }
    if (KEYS[m.dev]) {
      if (["beat", "over", "stop", "awake", "halt"].includes(m.cmd)) return "";
      if (m.cmd === "tune" && m.dev === "sstv") return "";
      if (m.cmd === "role" && m.dev === "ft") { // to look at; nobody calls
        extra.ft = { role: m.value, fox: m.value === "fox" ? { ...NO_FOX } : null };
        put("ft", extra.ft);
        return "";
      }
      const allowed = { psk: ["hz", "afc"], rtty: ["low", "afc", "reverse"], sstv: ["mode"], js8: ["speed", "hz", "info"], wspr: ["mode", "kind", "percent", "watts", "hz", "auto"] }[m.dev] || [];
      if (m.cmd === "set" && Object.keys(m.value).every((k) => allowed.includes(k))) {
        const v = { ...m.value };
        if (m.dev === "wspr" && v.mode) Object.assign(v, v.mode === "WSPR" ? { kind: "120", kinds: [], slot: 120 } : { kind: "120", kinds: ["120", "300"], slot: 120 });
        if (m.dev === "wspr" && v.kind) v.slot = Number(v.kind);
        if (m.dev === "rtty" && v.low) Object.assign(v, { space: v.low, mark: v.low + S.rtty.shift });
        extra[m.dev] = { ...(extra[m.dev] || {}), ...v };
        put(m.dev, v);
        return "";
      }
      return "demo";
    }
    return m.dev && m.dev !== "rig" ? "demo" : radio(m);
  }

  // -- WebSocket ----------------------------------------------------------------
  class Socket extends EventTarget {
    constructor(url) {
      super();
      this.url = String(url);
      this.readyState = 0;
      const path = new URL(this.url).pathname;
      begun.then(() => {
        if (this.readyState) return;
        this.readyState = 1;
        this.onopen?.(new Event("open"));
        ({ "/ws": main, "/ws/audio": audio, "/ws/spectrum": spectrum, "/ws/camera": camera }[path] || (() => {}))(this);
      });
    }
    say(data) { if (this.readyState === 1) this.onmessage?.({ data }); }
    send(text) {
      if (typeof text !== "string" || !new URL(this.url).pathname.endsWith("/ws")) return;
      const m = JSON.parse(text), error = command(m);
      if (error) this.say(JSON.stringify({ error, dev: m.dev || "rig" }));
      if (error === "demo") { console.debug("demo:", text); refuse(); }
    }
    close() {
      if (this.readyState === 3) return;
      this.readyState = 3;
      clearInterval(this.timer);
      sockets.delete(this);
      setTimeout(() => this.onclose?.(new Event("close")));
    }
  }
  Object.assign(Socket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
  window.WebSocket = Socket;

  function main(s) {
    sockets.add(s);
    s.say(JSON.stringify({ turn: null, ...S }));
  }
  function audio(s) {
    let due = performance.now(), playing = "", data = null;
    s.timer = setInterval(() => {
      const name = KEYS[page] ? page : "phone";
      if (name !== playing) { playing = name; data = null; sound(name).then((got) => { if (playing === name) { data = got; due = performance.now(); } }).catch(() => {}); }
      if (performance.now() - due > 500) due = performance.now() - 80; // the page was in the background
      while (data && due <= performance.now()) {
        const seconds = film?.seconds || 30, from = Math.floor(position(seconds) * 25) * 640 - (performance.now() - due > 40 ? 640 : 0), piece = new Int16Array(640);
        piece.set(data.subarray(Math.max(0, from), Math.max(0, from) + 640));
        s.say(piece.buffer);
        due += 40;
      }
    }, 20);
  }
  /** Signals that stay where they are, so tuning moves the picture just like the real one. See sdr.py. */
  function spectrum(s) {
    const strength = new Map(), dice = (seed) => { let a = seed * 7919 | 0; return () => { a = a + 0x6d2b79f5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; };
    const gauss = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
    let centre = null;
    s.timer = setInterval(() => {
      const span = S.sdr.span, freq = S.rig.freq, N = 1024;
      if (centre === null || !S.sdr.fixed || Math.abs(freq - centre) > span * 0.45) centre = freq;
      const start = centre - span / 2, width = span / N, row = new Float32Array(N), ground = -112 + 3 * Math.log10(Math.max(width, 10) / 10);
      for (let i = 0; i < N; i++) row[i] = ground + 2.2 * gauss();
      for (let slot = Math.floor((start - 3000) / 4000); slot <= (start + span) / 4000; slot++) {
        const r = dice(slot);
        if (r() > 0.45) continue;
        const from = slot * 4000 + r() * 1000, power = 8 + 40 * r(), voice = slot * 4 % 500 > 70, level = (strength.get(slot) || 0) * 0.7 + 0.3 * pick([0.25, 0.8, 1, 1]);
        strength.set(slot, level);
        for (let c = Math.max(0, Math.floor((from - start) / width)); c < Math.min(N, Math.floor((from + (voice ? 2600 : 40) - start) / width) + 1); c++) {
          const top = power * level - (voice ? Math.abs((start + c * width - from) / 2600 - 0.25) * 16 + Math.random() * 7 : 0);
          row[c] = Math.max(row[c], -112 + top);
        }
      }
      const out = new ArrayBuffer(16 + N), head = new DataView(out), levels = new Uint8Array(out, 16);
      head.setFloat64(0, start, true);
      head.setFloat64(8, span, true);
      for (let i = 0; i < N; i++) levels[i] = Math.max(0, Math.min(255, (row[i] + 150) * 2));
      s.say(out);
    }, 83);
  }
  async function camera(s) {
    const id = new URL(s.url).searchParams.get("id"), pictures = await Promise.all([0, 1, 2, 3, 4, 5, 6, 7].map((n) => real(`demo/${id}-${n}.jpg`).then((r) => r.arrayBuffer())));
    let n = 0;
    s.timer = setInterval(() => s.say(pictures[n++ % 8].slice(0)), 200);
  }

  // -- the answers of the server ---------------------------------------------------
  const country = (call) => {
    call = call.toUpperCase();
    const parts = call.split("/").filter(Boolean);
    if (!parts.length || parts.slice(1).some((p) => p === "MM" || p === "AM")) return null;
    const kept = [parts[0], ...parts.slice(1).filter((p) => !/^([A-Z]|\d|QRP|QRPP|LH|LGT|BCN|POTA|SOTA|IOTA)$/.test(p))];
    const by = (text) => { for (let n = text.length; n; n--) if (text.slice(0, n) in A.prefixes) return A.lands[A.prefixes[text.slice(0, n)]]; return null; };
    return (kept.length > 1 && by(kept.reduce((a, b) => (b.length < a.length ? b : a)))) || by(kept.reduce((a, b) => (b.length > a.length ? b : a)));
  };
  const plain = (name) => ({ USB: "SSB", LSB: "SSB", CWR: "CW", RTTYR: "RTTY", PKTUSB: "FT8", PKTLSB: "RTTY" }[name] || name);
  function log(query) {
    const q = Object.fromEntries(query), wanted = rows.filter((r) => (!q.call || r.call.includes(q.call.toUpperCase())) && (!q.band || r.band === q.band) && (!q.mode || r.mode === q.mode || r.submode === q.mode)
      && (!q.start || r.time >= q.start) && (!q.end || r.time <= q.end + " 23:59:59"));
    const skip = Number(q.skip) || 0;
    return { total: wanted.length, rows: wanted.slice(skip, skip + (Number(q.limit) || 500)), stopped: {} };
  }
  /** The log as a map, like atlas.py. */
  function atlasOf(query) {
    const list = log(new URLSearchParams([...query].filter(([k]) => k !== "limit" && k !== "skip").concat([["limit", "99999"]]))), points = {}, at = query.get("at");
    const where = (q) => { const square = q.locator.slice(0, 4).toUpperCase(), sure = square.length === 4 && middle(square); if (sure) return [square, ...sure, true]; const land = country(q.call); return land && typeof land.lat === "number" ? [`${land.lat.toFixed(1)},${land.lon.toFixed(1)}`, land.lat, land.lon, false] : null; };
    const all = list.rows.map((q) => { const w = where(q); if (w) { const p = points[w[0]] ||= { key: w[0], lat: w[1], lon: w[2], known: w[3], n: 0, last: q.time, call: q.call }; p.n++; } return { ...q, at: w ? w[0] : "", code: country(q.call)?.code || "" }; });
    if (at) return { rows: all.filter((q) => q.at === at).slice(0, 200) };
    const found = Object.values(points), sum = (l) => l.reduce((n, p) => n + p.n, 0), kinds = (k) => new Set(all.map((q) => q[k]).filter(Boolean)).size;
    return { total: list.total, mapped: sum(found), lands: kinds("country"), bands: kinds("band"), about: sum(found.filter((p) => !p.known)), points: found };
  }
  /** The tables of the awards, counted like in awards.py. */
  function award(id, query, qsos) {
    const about = A.awards[id], sum = A.sums.find((a) => a.id === id), proof = A.proof[query.get("by") || "both"], cells = {}, found = [], key = query.get("key");
    let unknown = 0;
    for (const q of rows) {
      const kind = query.get("mode"), only = query.get("band");
      if (kind && A.kinds[q.id] !== kind || only && q.band !== only || !(q.id in about.keys)) continue;
      const keys = about.keys[q.id];
      if (qsos) { if (query.has("key") ? keys?.includes(key) : !keys) found.push(q); continue; }
      if (!keys) { unknown++; continue; }
      for (const k of keys) {
        const cell = (cells[k] ||= {})[q.band] ||= [0, 0];
        cell[0]++;
        cell[1] += Number([...(q.confirmed || "")].some((c) => proof.includes(c)));
      }
    }
    if (qsos) return { total: found.length, rows: found.slice(0, 200) };
    const table = about.rows.map((r) => ({ name: "", ...r, cells: cells[r.key] || {} })), listed = table.filter((r) => !r.gone && Object.keys(r.cells).length);
    const slots = new Set(table.flatMap((r) => Object.keys(r.cells)));
    return { ...sum, worked: listed.length, confirmed: listed.filter((r) => Object.values(r.cells).some((c) => c[1])).length, unknown, bands: A.bands.map((b) => b[0]).filter((b) => slots.has(b)),
      rows: A.fixed.includes(id) ? table : table.filter((r) => Object.keys(r.cells).length) };
  }
  function weather() {
    const day = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10), trend = [];
    for (let n = -13; n <= 27; n++) {
      const flux = Math.round(128 + 24 * Math.sin((n + 20) / 27 * 2 * Math.PI) + 5 * Math.sin(n * 2.3)), kp = Math.round((2.2 + 1.6 * Math.sin(n * 0.9) + 1.1 * Math.sin(n * 2.1)) * 3) / 3;
      trend.push({ day: day(n), flux: n < 0 ? flux : null, kp: n <= 0 ? Math.max(0.33, kp) : null, flux_f: n >= 0 ? Math.round(flux / 5) * 5 : null, kp_f: n >= 0 ? Math.max(2, Math.round(kp)) : null });
    }
    return { at: now() - 240, place: true, today: day(0), bands: [["80m-40m", "fair", "good"], ["30m-20m", "good", "fair"], ["17m-15m", "good", "poor"], ["12m-10m", "fair", "poor"]], ssn: 84, flux: 134, a: 7, kp: 2, storm: "quiet", noise: "S0-S1",
      wind: 412, bz: -1.4, xray: "B8.1", euv: 142, protons: 0.3, electrons: 1240, fof2: 7.4, muf: 24.8, power: 14, oval: 63, trend };
  }
  /** Invented, but it fits the time of the day. */
  function localWeather() {
    const hour = Math.floor(now() / 3600) * 3600, zone = 3600, warm = (t) => 7 + 4 * Math.sin((((t + zone) / 3600 % 24) - 9) / 24 * 2 * Math.PI) + 1.5 * Math.sin(t / 90000), light = (t) => { const h = (t + zone) / 3600 % 24; return h > 7 && h < 18 ? 1 : 0; };
    const codes = [2, 3, 3, 61, 80, 3, 2, 1, 0, 0, 1, 2, 3, 45, 3, 2], code = (t) => codes[Math.floor(t / 3600) % codes.length], wind = (t) => 11 + 6 * Math.sin(t / 21000), wet = (t) => ([61, 80].includes(code(t)) ? 75 : 10);
    const at = (t) => ({ time: t, temp: warm(t), rain: wet(t) > 50 ? 0.8 : 0, code: code(t), wind: wind(t), from: (220 + 50 * Math.sin(t / 40000) + 360) % 360, gusts: wind(t) * 1.9, day: light(t) });
    const midnight = Math.floor((now() + zone) / 86400) * 86400 - zone, kinds = [2, 61, 80, 3, 71, 1, 0, 2, 95, 3];
    return { place: [47.69, 16.29], asked: Math.floor(now()) - 200, offset: zone, now: { ...at(hour), feels: warm(hour) - 2.5, humidity: 74, clouds: 60, pressure: 1018 },
      hours: Array.from({ length: 26 }, (_, i) => ({ ...at(hour + i * 3600), chance: wet(hour + i * 3600), dew: warm(hour) - 4, sight: 21000, uv: light(hour + i * 3600) * 1.4 })),
      days: kinds.map((c, i) => ({ time: midnight + i * 86400, code: c, high: 11 + 3 * Math.sin(i * 1.3), low: 3 + 2.5 * Math.sin(i * 0.9), chance: [61, 80, 71, 95].includes(c) ? 60 + i * 4 : 5, rain: 1, uv: 2, gusts: 30 })), air: { aqi: 27, pm10: 16, pm25: 9, ozone: 52, no2: 12 } };
  }
  const middle = (grid) => { const s = grid.toUpperCase(); return /^[A-R]{2}\d\d/.test(s) ? [(s.charCodeAt(1) - 65) * 10 - 90 + Number(s[3]) + 0.5, (s.charCodeAt(0) - 65) * 20 - 180 + Number(s[2]) * 2 + 1] : null; };
  const SERVICES = ["wavelog", "clublog", "lotw"];
  /** Nothing goes anywhere: it only looks as if. */
  function pretend(list) {
    for (const q of list) if (!["ok", "wait"].includes(q.uploads.wavelog?.[0])) { q.uploads = { ...q.uploads, wavelog: ["wait", ""] }; setTimeout(() => { q.uploads = { ...q.uploads, wavelog: ["ok", ""] }; }, 2000); }
    return {};
  }
  const sun = (wave) => {
    const [a, b] = { 304: ["#ff8a3c", "#7a1d08"], 171: ["#ffd75e", "#6b4a07"], "094": ["#7dff9a", "#0d4a22"], hmi: ["#fff3d6", "#d9a441"] }[wave] || ["#e8b36a", "#5a3412"];
    const spots = [[210, 200, 26], [330, 290, 34], [270, 350, 18], [180, 300, 14], [350, 190, 20]].map(([x, y, r]) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${wave === "hmi" ? "#5b3a10" : "#fff"}" opacity=".${wave === "hmi" ? 6 : 35}" filter="url(#f)"/>`).join("");
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><defs><radialGradient id="g"><stop offset="0" stop-color="${a}"/><stop offset=".8" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></radialGradient><filter id="f"><feGaussianBlur stdDeviation="7"/></filter></defs><rect width="512" height="512" fill="#000"/><circle cx="256" cy="256" r="190" fill="${b}" filter="url(#f)"/><circle cx="256" cy="256" r="180" fill="url(#g)"/>${spots}<text x="256" y="490" fill="#aaa" font-family="sans-serif" font-size="20" text-anchor="middle">DEMO</text></svg>`;
  };
  const kept = {}; // small things that may be changed here until the page is loaded again
  const FREE = /^(draft\/|filters\/|targets$|cw$|rtty$|psk$|eq$|prefs$|guided$)/;

  // -- leading a net, like net.py ------------------------------------------------
  const net = { net: null, names: ["Alpenland-Runde"] };
  const WORDS = { name: 60, qth: 60, locator: 8, sent: 6, rcvd: 6, comment: 160 };
  const tidy = (value, most) => String(value || "").trim().replace(/\s+/g, " ").slice(0, most);
  const waiting = () => net.net.rows.filter((r) => !r.gone && !r.done.includes(net.net.round)).sort((a, b) => a.later - b.later);
  const advance = (keep = true) => { const left = waiting(); if (!(keep && left.some((r) => r.id === net.net.at))) net.net.at = left[0]?.id ?? null; };
  const known = (call) => { const old = rows.find((q) => q.call === call) || {}; return { name: old.name || "", qth: old.qth || "", locator: old.locator || "" }; };
  const showNet = () => structuredClone({ ...net, net: net.net && { ...net.net, then: waiting().find((r) => r.id !== net.net.at)?.id ?? null } });
  function stepNet(action, data) {
    if (action === "start") {
      const name = tidy(data.name, 40);
      if (net.net) return "net_runs";
      if (!name) return "net_name";
      net.names = [name, ...net.names.filter((n) => n !== name)].slice(0, 12);
      net.net = { name, log: "own", began: Math.floor(now()), round: 1, at: null, count: 0, rows: [] };
      return "";
    }
    const n = net.net, r = n?.rows.find((x) => x.id === data.id), call = String(data.call || "").trim().toUpperCase();
    if (!n) return "net_none";
    if ((action === "in" || action === "edit" && "call" in data) && !(/^[A-Z0-9/]{3,20}$/.test(call) && /\d/.test(call))) return "call";
    if (action === "in") {
      const old = n.rows.find((x) => x.call === call), told = known(call);
      if (old && !old.gone) return "net_twice";
      if (old) old.gone = false;
      else n.rows.push({ id: ++n.count, call, time: Math.floor(now()), since: n.round, freq: S.rig.freq, mode: S.rig.mode, done: [], later: 0, gone: false, ...Object.fromEntries(Object.entries(WORDS).map(([k, most]) => [k, tidy(data[k] || told[k], most)])) });
      advance();
    } else if (action === "round") {
      if (n.round >= 99 || n.rows.every((x) => x.gone)) return "invalid";
      n.round++;
      for (const x of n.rows) x.later = 0;
      advance(false);
    } else if (!r) return "invalid";
    else if (action === "done") { if (!r.done.includes(n.round)) r.done.push(n.round); advance(); }
    else if (action === "later") { r.later = Math.max(...n.rows.map((x) => x.later)) + 1; advance(false); }
    else if (action === "pick") { r.done = r.done.filter((x) => x !== n.round); r.gone = false; r.later = 0; n.at = r.id; }
    else if (action === "gone") { r.gone = !r.gone; advance(); }
    else if (action === "move") {
      const i = n.rows.indexOf(r), j = data.up ? i - 1 : i + 1;
      if (n.rows[j]) [n.rows[i], n.rows[j]] = [n.rows[j], n.rows[i]];
    } else if (action === "edit") {
      if ("call" in data) {
        if (n.rows.some((x) => x !== r && x.call === call)) return "net_twice";
        r.call = call;
      }
      for (const [k, most] of Object.entries(WORDS)) if (k in data && !(data.fill && r[k])) r[k] = tidy(data[k], most);
    } else if (action === "drop") { n.rows.splice(n.rows.indexOf(r), 1); advance(); }
    else return "invalid";
    return "";
  }
  /** One is going on already, so that there is something to see. */
  function exampleNet() {
    stepNet("start", { name: net.names[0] });
    for (const [call, locator, name, qth, rcvd, comment] of [["OE3QAB", "JN78", "Hans", "Krems", "59"], ["OE6QPL", "JN77", "Anna", "Graz", "58", "neue Antenne"], ["DL1QMR", "JN67", "Peter", "Rosenheim", "57"], ["HB9QSJ", "JN46", "Paul", "Chur", "55"], ["OE7QDX", "JN57", "Eva", "Imst", "59", "mobil"], ["I2QCF", "JN45", "Marco", "Como", "55"]]) stepNet("in", { call, locator, name, qth, sent: "59", rcvd, comment });
    for (const r of net.net.rows) r.done = r.id < 3 ? [1, 2] : [1];
    net.net.round = 2;
    net.net.began -= 1440;
    net.net.rows.forEach((r, i) => { r.time -= 1400 - 45 * i; });
    advance(false);
  }
  function endNet(keep) {
    if (keep && !net.net) return { error: "net_none" };
    const done = keep ? net.net.rows : [];
    for (const r of done) enter({ call: r.call, freq: r.freq, mode: r.mode, name: r.name, qth: r.qth, locator: r.locator, rst_sent: r.sent, rst_rcvd: r.rcvd, comment: `Net: ${net.net.name}${r.comment ? ", " + r.comment : ""}` }, r.time);
    rows.sort((a, b) => (a.time < b.time ? 1 : a.time > b.time ? -1 : 0));
    net.net = null;
    return { ...showNet(), logged: done.length };
  }
  function enter(body, when = now()) {
    const freq = body.freq || S.rig.freq;
    rows.unshift({ ...Object.fromEntries(A.columns.map((c) => [c, ""])), uploads: {}, ...body, id: ++number, time: new Date(when * 1000).toISOString().slice(0, 19).replace("T", " "), freq, band: bandOf(freq), mode: plain(body.mode || S.rig.mode), country: country(body.call)?.name || "", locator: (body.locator || "").toUpperCase() });
    return number;
  }

  async function answer(method, path, query, body) {
    if (path === "net") { if (!net.seen) { net.seen = true; exampleNet(); } const { seen: _, ...got } = showNet(); return got; }
    if (path === "net/end") return endNet(body.keep === true);
    if (path.startsWith("net/")) { const error = stepNet(path.slice(4), body); if (error) return { error }; const { seen: _, ...got } = showNet(); return got; }
    const id = Number((path.match(/^log\/(\d+)$/) || [])[1]);
    if (method === "GET") {
      if (path === "log") return { ...log(query), services: SERVICES, confirm: true };
      if (path === "log/sync") return { services: Object.fromEntries(SERVICES.map((k) => [k, { missing: rows.filter((q) => !q.uploads[k]).length, stopped: "", many: false, marked: 0 }])), confirm: false };
      if (path === "local") return localWeather();
      if (path === "local/rain") return { time: Math.floor(now() / 600) * 600 - 600, zoom: 5, x: 16, y: 10 };
      if (path === "worked") { // as if some of them had been worked today
        const day = (at) => new Date(at * 1000).toISOString().slice(0, 10), days = Object.fromEntries(A.answers.spots.filter((_, i) => i % 6 === 2).map((s) => [`${s.call} ${day(s.time)} ${s.band}`, []]));
        for (const q of rows) days[`${q.call} ${q.time.slice(0, 10)} ${q.band}`] = ["sota", "wwff", "pota", "bota", "tota"].filter((k) => q[k]).map((k) => `${k} ${q[k]}`);
        return { ...A.answers.worked, days };
      }
      if (path === "logins") {
        const at = Math.floor(Date.now() / 1000), me = { user: "OE4JHW", place: "local", address: "192.168.1.23", failed: "", now: false };
        const all = [{ ...me, begun: at - 720, last: at, now: true }, { ...me, user: "", place: "net", address: "203.0.113.7", failed: "password", begun: at - 9000, last: at - 9000 }, { ...me, place: "net", address: "198.51.100.42", begun: at - 97000, last: at - 91300 }];
        return { rows: all.filter((r) => (!query.get("user") || r.user === query.get("user")) && (query.get("failed") !== "1" || r.failed)), users: ["OE4JHW"], days: 90 };
      }
      if (path === "log/atlas") return atlasOf(query);
      if (path === "worked/calls") { const found = {}; for (const c of query.get("calls").split(",")) for (const q of rows) if (q.call === c) (found[c] ||= []).push([q.band, q.submode || q.mode]); return found; }
      if (path === "worked/grids") { const calls = new Set(query.get("calls").split(",")); return Object.fromEntries(rows.filter((q) => calls.has(q.call) && q.locator && middle(q.locator)).map((q) => [q.call, middle(q.locator)])); }
      if (path === "awards") return { ...A.overview, awards: A.sums.map((a) => { const { rows: _, bands: __, ...sum } = award(a.id, query); return sum; }) };
      const m = path.match(/^awards\/([^/]+)(\/qsos)?$/);
      if (m) return award(m[1], query, !!m[2]);
      if (path === "call") {
        const call = query.get("call").toUpperCase();
        return { country: country(call), known: known(call) };
      }
      if (path === "lookup") return { found: {}, sources: [], errors: {} };
      if (path === "weather") return weather();
      if (path === "sstv") return { ...A.answers.sstv, rows: pictureRows };
      if (path === "js8") return talks;
      if (path === "wspr") { // as if heard in the last period that is complete
        const rows = A.answers.wspr, last = Math.floor((Date.now() / 1000 - 115) / 120) * 120, newest = Math.max(...rows.map((x) => x.time));
        return rows.map((x) => ({ ...x, time: x.time - newest + last, band: S.rig.band, mode: S.wspr.mode || "WSPR", dial: S.rig.freq, freq: x.freq - x.dial + S.rig.freq }));
      }
      if (path === "network") return { can: true, host: "easyrig", port: 443, state: {}, addresses: ["192.168.1.50"], rows: [{ id: "1", device: "eth0", kind: "lan", name: "LAN", mac: "02:00:00:00:00:01", auto: true, now: "192.168.1.50", prefix: 24, gateway: "192.168.1.1", servers: ["192.168.1.1"], dns: [], address: "", fixed: 24 }] };
      if (path.startsWith("js8/box")) {
        const now = Math.floor(Date.now() / 1000);
        return [{ id: 1, kind: "in", de: "DL1QUV", to: S.js8.call || "OE4JHW", text: "PSE CALL ME TOMORROW 0900Z ON 40M", via: "", time: now - 5400, new: true, own: true },
          { id: 2, kind: "held", de: "F5QXA", to: "SM0QQT", text: "MEET ON 20M AT 1800Z", via: "", time: now - 9000, new: true, own: true }];
      }
      if (path === "spots") return A.answers.spots;
      if (path === "leave") return { others: [], local: true };
      if (path === "busy") return { busy: null };
      if (/^models\//.test(path)) return A.answers[path] || Object.values(A.answers).find((x) => x && x.baud) || {};
      if (/^gateways\/\w+$/.test(path)) return { ...A.answers[path], time: now() };
      if (/^winlink(\/\w+)?$/.test(path)) return A.answers[path + "?since=0"] || { error: "demo" };
      const got = A.answers[path];
      if (got === undefined || got === null) return { error: "demo" };
      if (heard[path]) return { ...got, ...kept[path], text: heard[path] };
      return kept[path] && !Array.isArray(got) ? { ...got, ...kept[path] } : got;
    }
    if (path === "js8/length") { const text = String(body.text || "").toUpperCase(), parts = Math.ceil(text.length / 12) + (body.to ? 1 : 0), seconds = { 0: 15, 1: 10, 2: 6, 4: 30, 8: 4 }[S.js8.speed]; return { parts, seconds: parts * seconds, text, long: false }; }
    if (path === "log/send") return pretend(rows.filter((q) => body.ids.includes(q.id)));
    const one = path.match(/^log\/(\d+)\/send$/);
    if (one) return body.service === "wavelog" ? pretend(rows.filter((q) => q.id === Number(one[1]))) : { error: "demo" };
    if (path === "log" && method === "POST") {
      if (!/^[A-Z0-9/]{3,20}$/.test(body.call || "") || !/\d/.test(body.call)) return { error: "call" };
      enter(body);
      return { id: number };
    }
    if (id && method === "PUT") { const q = rows.find((r) => r.id === id); if (q) Object.assign(q, body, { mode: plain(body.mode || q.mode), band: bandOf(body.freq || q.freq) || q.band }); return {}; }
    if (id && method === "DELETE") { rows = rows.filter((r) => r.id !== id); return {}; }
    const picture = path.match(/^sstv\/picture\/(.+)$/);
    if (picture && method === "PUT") { const p = A.answers.sstv.pictures.find((x) => x.id === picture[1]); if (p) p.call = String(body.call || "").toUpperCase(); return {}; }
    if (path === "winlink/mark") return {};
    if (method === "PUT" && FREE.test(path)) { kept[path] = body; return path === "targets" ? body.targets : body; }
    if (path === "update/check") return A.answers.update;
    if (path === "guided") return {};
    return { error: "demo" };
  }

  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    if (!url.pathname.startsWith("/api/")) return real(input, init);
    await begun;
    const path = decodeURIComponent(url.pathname.slice(5));
    if (path.startsWith("sun/")) return new Response(sun(path.slice(4)), { headers: { "Content-Type": "image/svg+xml" } });
    let body = {};
    try { body = JSON.parse(init.body); } catch { /* a file or nothing */ }
    const method = init.method || "GET", got = await answer(method, path, url.searchParams, body || {});
    if (method !== "GET") await later(150);
    if (got.error === "demo" && method !== "GET") { console.debug("demo:", method, path); refuse(); }
    return new Response(JSON.stringify(got), { status: got.error && !("version" in got) && Object.keys(got).length === 1 ? 403 : 200, headers: { "Content-Type": "application/json" } });
  };
  // The import of a log would need the server.
  window.XMLHttpRequest = class {
    upload = {};
    status = 403;
    responseText = '{"error":"demo"}';
    open() { /* nowhere */ }
    send() { refuse(); setTimeout(() => this.onload?.()); }
  };
})();
