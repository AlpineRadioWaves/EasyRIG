// Spectrum and waterfall of the external SDR. Every line says which part of the band it shows, so the
// picture moves along when the transceiver changes its frequency.
import { COLORS } from "/static/receiver.js";

const WIDTH = 1024, TRACE = 90, FALL = 130;

export class Spectrum {
  constructor() {
    this.ws = null;
    this.start = this.span = 0;
    this.floor = -110;
    this.marks = () => ({}); // {freq, low, high, other} in Hz
    this.trace = this.make(TRACE);
    this.fall = this.make(FALL);
    this.spare = this.make(FALL);
    document.addEventListener("visibilitychange", () => { if (this.wanted) document.hidden ? this.hangUp() : this.connect(); });
  }
  make(height) {
    const c = document.createElement("canvas");
    c.width = WIDTH;
    c.height = height;
    return c;
  }

  open() {
    this.wanted = true;
    if (!this.ws) this.connect();
  }
  close() {
    this.wanted = false;
    this.hangUp();
  }
  hangUp() {
    const ws = this.ws;
    this.ws = null;
    ws?.close();
  }
  connect() {
    if (!this.wanted || document.hidden || this.ws) return;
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
    this.start = start;
    this.span = span;
    // The noise sets the dark end of the scale, slowly, so that signals do not pump.
    const seen = levels.filter((v) => v > 0).sort(), noise = (seen[seen.length >> 1] || 0) / 2 - 150;
    this.floor += (noise - this.floor) * (Math.abs(noise - this.floor) > 15 ? 0.5 : 0.05);

    fall.drawImage(this.fall, 0, 0, WIDTH, FALL - 1, 0, 1, WIDTH, FALL - 1);
    const line = fall.createImageData(WIDTH, 1);
    for (let x = 0; x < WIDTH; x++) {
      const c = Math.max(0, Math.min(255, (levels[x] / 2 - 150 - this.floor + 3) * 5 | 0)) * 3;
      line.data[x * 4] = COLORS[c]; line.data[x * 4 + 1] = COLORS[c + 1]; line.data[x * 4 + 2] = COLORS[c + 2]; line.data[x * 4 + 3] = 255;
    }
    fall.putImageData(line, 0, 0);
    this.paint(levels);
  }

  paint(levels) {
    const g = this.trace.getContext("2d"), x = (hz) => (hz - this.start) / this.span * WIDTH;
    const y = (value) => TRACE - 4 - (value / 2 - 150 - this.floor) * (TRACE - 8) / 60; // 60 dB from bottom to top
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
}
