// Spectrum and waterfall of the external SDR or the radio itself. Every line says which part of the band it shows, so the
// picture moves along when the transceiver changes its frequency.
import { COLORS } from "/static/receiver.js";

const WIDTH = 1024, TRACE = 90, FALL = 130;
// In three dimensions: the newest line in front, older ones behind it, smaller and darker.
const LINES = 90, POINTS = 512, NARROW = 0.34, FULL = 42; // dB from the noise to the highest peak
const HEAT = [[0, [14, 30, 78]], [0.18, [24, 70, 170]], [0.38, [30, 170, 215]], [0.56, [90, 215, 120]], [0.74, [250, 215, 70]], [1, [245, 70, 40]]];

export class Spectrum {
  constructor() {
    this.ws = null;
    this.start = this.span = 0;
    this.floor = -110;
    this.reach = 45; // dB from the noise to the strong signals: the colours and the height fit to what is there
    this.rough = 1; // dB by which the noise itself goes up and down
    this.light = this.sharp = 0; // set by hand: dB by which weak signals are lifted, and percent of contrast
    this.marks = () => ({}); // {freq, low, high, other} in Hz
    this.trace = this.make(TRACE);
    this.fall = this.make(FALL);
    this.spare = this.make(FALL);
    this.space = document.createElement("canvas");
    this.deep = false;
    this.past = [];
    document.addEventListener("visibilitychange", () => { if (this.wanted) document.hidden ? this.hangUp() : this.connect(); });
  }
  make(height) {
    const c = document.createElement("canvas");
    c.width = WIDTH;
    c.height = height;
    return c;
  }

  /** feed: draws lines of its own instead of those of the server, returns [start, span, levels]. */
  open(feed = null) {
    if (!feed !== !this.feed) this.hangUp();
    this.feed = feed;
    this.wanted = true;
    this.connect();
  }
  close() {
    this.wanted = false;
    this.hangUp();
  }
  hangUp() {
    const ws = this.ws;
    this.ws = null;
    ws?.close();
    clearInterval(this.timer);
    this.timer = 0;
  }
  connect() {
    if (!this.wanted || document.hidden || this.ws || this.timer) return;
    if (this.feed) { this.timer = setInterval(() => this.draw(...this.feed()), 100); return; }
    const ws = this.ws = new WebSocket(`wss://${location.host}/ws/spectrum`);
    ws.binaryType = "arraybuffer";
    ws.onmessage = (e) => {
      const head = new DataView(e.data);
      this.draw(head.getFloat64(0, true), head.getFloat64(8, true), new Uint8Array(e.data, 16));
    };
    ws.onclose = () => { if (this.ws === ws) { this.ws = null; setTimeout(() => this.connect(), 2000); } };
  }

  /** The frequency at a place between 0 (left) and 1 (right). */
  at(x) { return this.start + x * this.span; }

  draw(start, span, levels) {
    const fall = this.fall.getContext("2d"), spare = this.spare.getContext("2d");
    if (this.span && (start !== this.start || span !== this.span)) {
      // What has been drawn stays at its frequency.
      const scale = this.span / span;
      spare.fillStyle = "#0b0d0f";
      spare.fillRect(0, 0, WIDTH, FALL);
      if (Math.abs(this.start - start) < span + this.span) spare.drawImage(this.fall, (this.start - start) / span * WIDTH, 0, WIDTH * scale, FALL);
      fall.drawImage(this.spare, 0, 0);
    }
    const first = !this.span; // nothing to be careful with yet
    this.start = start;
    this.span = span;
    // The noise sets the dark end of the scale, slowly, so that signals do not pump.
    const seen = levels.filter((v) => v > 0).sort(), noise = (seen[seen.length >> 1] || 0) / 2 - 150;
    this.floor += (noise - this.floor) * (Math.abs(noise - this.floor) > 15 ? 0.5 : 0.05);
    if (first) this.floor = noise;
    const strong = Math.max(24, Math.min(50, (seen[Math.floor(seen.length * 0.995)] || 0) / 2 - 150 - this.floor + 6));
    this.reach += (strong - this.reach) * (strong > this.reach ? 0.15 : 0.01); // quickly down when something loud appears, slowly up again
    const rough = Math.min(6, ((seen[Math.floor(seen.length * 0.84)] || 0) - (seen[seen.length >> 1] || 0)) / 2);
    this.rough += (rough - this.rough) * (first ? 1 : 0.05);
    const row = new Uint8Array(POINTS);
    for (let i = 0; i < POINTS; i++) row[i] = Math.max(levels[2 * i], levels[2 * i + 1]);
    this.past.unshift({ start, span, row });
    this.past.length = Math.min(this.past.length, LINES);
    if (this.deep) this.render();

    fall.drawImage(this.fall, 0, 0, WIDTH, FALL - 1, 0, 1, WIDTH, FALL - 1);
    const line = fall.createImageData(WIDTH, 1);
    for (let x = 0; x < WIDTH; x++) {
      const c = Math.round(255 * this.shade(levels[x] / 2 - 150 - this.floor - this.rough, Math.min(FULL, this.reach)) ** 0.5) * 3; // what is weak is lifted more than what is strong
      line.data[x * 4] = COLORS[c]; line.data[x * 4 + 1] = COLORS[c + 1]; line.data[x * 4 + 2] = COLORS[c + 2]; line.data[x * 4 + 3] = 255;
    }
    fall.putImageData(line, 0, 0);
    this.paint(levels);
  }

  /** 0 to 1 for so many dB above the noise, with what has been set by hand. */
  shade(above, reach) { return Math.max(0, Math.min(1, (above + this.light) / (reach * (this.sharp > 0 ? 1 - this.sharp / 100 : 1 - this.sharp / 50)))); }

  paint(levels) {
    const g = this.trace.getContext("2d"), x = (hz) => (hz - this.start) / this.span * WIDTH;
    const y = (value) => TRACE - 4 - (value / 2 - 150 - this.floor) * (TRACE - 8) / (this.reach + 10);
    g.fillStyle = "#0b0d0f";
    g.fillRect(0, 0, WIDTH, TRACE);
    g.fillStyle = "#23282d";
    for (let i = 1; i < 4; i++) g.fillRect(i * WIDTH / 4, 0, 1, TRACE);
    const { freq, low, high, other } = this.marks();
    if (freq) {
      g.fillStyle = "rgba(255,180,84,.18)";
      g.fillRect(x(low), 0, Math.max(2, x(high) - x(low)), TRACE);
    }
    g.beginPath();
    g.moveTo(0, TRACE);
    for (let i = 0; i < WIDTH; i++) g.lineTo(i, Math.max(1, Math.min(TRACE, y(levels[i]))));
    g.lineTo(WIDTH, TRACE);
    g.fillStyle = "rgba(124,196,240,.25)";
    g.fill();
    g.strokeStyle = "#7cc4f0";
    g.stroke();
    if (other) { g.fillStyle = "#8d969e"; g.fillRect(x(other), 0, 2, TRACE); }
    if (freq) { g.fillStyle = "#ffb454"; g.fillRect(x(freq) - 1, 0, 2, TRACE); }
  }

  /** Place and size of line i: left edge, width, ground, height of the highest peak. */
  place(i, w, h) {
    const z = i / (LINES - 1), wide = w * (1 - NARROW * z);
    return { left: (w - wide) / 2, wide, ground: h - 8 - h * 0.69 * z ** 0.8, high: h * 0.3 * (1 - 0.3 * z), light: 1 - 0.45 * z };
  }
  /** 0 to 1 for a level. */
  tall(value) { return this.shade(value / 2 - 150 - this.floor - 2, Math.min(FULL, this.reach)); }

  render() {
    const c = this.space, w = c.clientWidth, h = c.clientHeight, fine = Math.min(2, window.devicePixelRatio || 1);
    if (!w || !h) return;
    const g = c.getContext("2d");
    if (c.width !== Math.round(w * fine) || c.height !== Math.round(h * fine)) {
      c.width = Math.round(w * fine);
      c.height = Math.round(h * fine);
      this.paints = Array.from({ length: LINES }, (_, i) => {
        const { ground, high, light } = this.place(i, w, h), paint = g.createLinearGradient(0, ground, 0, ground - high);
        for (const [at, rgb] of HEAT) paint.addColorStop(at, `rgb(${rgb.map((v) => Math.round(v * light)).join()})`);
        return paint;
      });
    }
    g.setTransform(fine, 0, 0, fine, 0, 0);
    g.fillStyle = "#070a10";
    g.fillRect(0, 0, w, h);
    g.lineWidth = 1;
    for (let i = this.past.length - 1; i >= 0; i--) {
      const { start, span, row } = this.past[i], { left, wide, ground, high } = this.place(i, w, h);
      const first = (start - this.start) / this.span, step = span / this.span / (POINTS - 1);
      const from = Math.max(0, Math.ceil(-first / step)), to = Math.min(POINTS - 1, Math.floor((1 - first) / step));
      if (to - from < 2) continue;
      g.beginPath();
      let before = row[from];
      for (let k = from; k <= to; k++) {
        const x = left + (first + k * step) * wide, y = ground - 1.5 - this.tall((before + 2 * row[k] + row[Math.min(k + 1, to)]) / 4) * high;
        before = row[k];
        if (k === from) g.moveTo(x, y); else g.lineTo(x, y);
      }
      g.strokeStyle = i ? "rgba(190,225,255,.16)" : "rgba(255,255,255,.85)";
      if (i % 3 === 0) g.stroke();
      g.lineTo(left + (first + to * step) * wide, ground + 4);
      g.lineTo(left + (first + from * step) * wide, ground + 4);
      g.closePath();
      g.fillStyle = this.paints[i];
      g.fill();
    }
    const { freq, low, high, other } = this.marks(), front = this.place(0, w, h), back = this.place(LINES - 1, w, h);
    const x = (hz, p) => p.left + (hz - this.start) / this.span * p.wide, inside = (hz) => hz >= this.start && hz <= this.start + this.span;
    const line = (hz, colour, wide) => {
      if (!inside(hz)) return;
      g.beginPath();
      g.moveTo(x(hz, front), h);
      g.lineTo(x(hz, front), front.ground);
      g.lineTo(x(hz, back), back.ground);
      g.strokeStyle = colour;
      g.lineWidth = wide;
      g.stroke();
    };
    if (freq && inside(low) && inside(high)) {
      g.beginPath();
      g.moveTo(x(low, front), front.ground);
      g.lineTo(x(high, front), front.ground);
      g.lineTo(x(high, back), back.ground);
      g.lineTo(x(low, back), back.ground);
      g.closePath();
      g.fillStyle = "rgba(255,180,84,.2)";
      g.fill();
    }
    if (other) line(other, "#8d969e", 1.5);
    if (freq) line(freq, "#ffb454", 2);
  }

  /** Which frequency was meant with a click, 0 to 1: that of the peak that is seen there, otherwise that of the ground. */
  pick(x, y) {
    const w = this.space.clientWidth, h = this.space.clientHeight, share = (p) => (x - p.left) / p.wide;
    for (let i = 0; i < this.past.length; i++) {
      const p = this.place(i, w, h), f = share(p), { start, span, row } = this.past[i];
      if (f < 0 || f > 1 || y > p.ground + 2) continue;
      const k = Math.round((this.start + f * this.span - start) / span * (POINTS - 1));
      if (y >= p.ground - 1.5 - this.tall(row[k] ?? 0) * p.high) return f;
    }
    return Math.max(0, Math.min(1, x / w));
  }
}
