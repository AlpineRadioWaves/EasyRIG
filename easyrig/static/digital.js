// The waterfall for FT8 and its relatives, PSK and RTTY: finer than the one for voice.
import { makeFFT, COLORS } from "/static/receiver.js";
export const LOW = 200, HIGH = 3000;
const RATE = 16000, SIZE = 4096, EVERY = 5; // one line every 0.2 seconds

export class Fall {
  constructor(canvas, slot, low = LOW, high = HIGH, size = SIZE) {
    this.size = size;
    this.low = low;
    this.high = high;
    this.canvas = canvas;
    this.slot = slot; // length of a period in seconds, for the lines between them; null: no lines
    this.fft = makeFFT(size);
    this.last = new Float32Array(size);
    this.bins = new Float32Array(Math.ceil(high / RATE * size) + 2);
    this.floor = -70;
    this.count = 0;
    this.period = 0;
  }

  feed(block) {
    this.last.copyWithin(0, block.length);
    this.last.set(block, this.size - block.length);
    if (++this.count % EVERY || document.hidden) return;
    this.fft(this.last, this.bins);
    const calm = Math.min(8, Math.max(1, Math.round((this.slot?.() || 0) / 15))); // long periods: fewer lines, each the mean of several
    if (calm > 1) {
      if (!this.sum || !this.parts) this.sum = new Float32Array(this.bins.length);
      for (let i = 0; i < this.bins.length; i++) this.sum[i] += this.bins[i];
      this.parts = (this.parts || 0) + 1;
      if (this.parts < calm) return;
      for (let i = 0; i < this.bins.length; i++) this.bins[i] = this.sum[i] / this.parts;
    }
    this.parts = 0;
    const g = this.canvas.getContext("2d"), w = this.canvas.width, h = this.canvas.height, first = this.low / RATE * this.size, span = (this.high - this.low) / RATE * this.size;
    const sorted = this.bins.slice(first).sort();
    this.floor += (sorted[sorted.length >> 1] - this.floor) * 0.1;
    g.drawImage(this.canvas, 0, 0, w, h - 1, 0, 1, w, h - 1);
    const line = g.createImageData(w, 1), period = this.slot ? Math.floor(Date.now() / 1000 / this.slot()) : 0;
    const edge = period !== this.period;
    this.period = period;
    for (let x = 0; x < w; x++) {
      const i = Math.round(first + x / w * span), c = Math.max(0, Math.min(255, (this.bins[i] - this.floor + 2) * 7 | 0)) * 3;
      line.data[x * 4] = edge ? 110 : COLORS[c];
      line.data[x * 4 + 1] = edge ? 200 : COLORS[c + 1];
      line.data[x * 4 + 2] = edge ? 130 : COLORS[c + 2];
      line.data[x * 4 + 3] = 255;
    }
    g.putImageData(line, 0, 0);
    if (!this.mean) this.mean = Float32Array.from(this.bins);
    for (let i = 0; i < this.bins.length; i++) this.mean[i] += (this.bins[i] - this.mean[i]) * 0.04; // of some seconds
  }

  /** The middle of a signal as wide as baud, as near to hz as somebody can click; null if there is nothing. */
  peak(hz, baud) {
    if (!this.mean) return null;
    const step = RATE / SIZE, half = Math.max(2, Math.round(baud * 0.6 / step)), power = (i) => 10 ** ((this.mean[i] ?? -120) / 10);
    const wide = (i) => { let sum = 0; for (let k = i - half; k <= i + half; k++) sum += power(k); return sum; };
    const noise = 10 ** (this.floor / 10) * (2 * half + 1), reach = Math.round((baud + 25) / step), middle = Math.round(hz / step);
    let best = 0, most = noise * 4;
    for (let i = Math.max(half + 1, middle - reach); i <= middle + reach; i++) { const v = wide(i); if (v > most) { most = v; best = i; } }
    if (!best) return null;
    let sum = 0, all = 0;
    for (let k = best - half; k <= best + half; k++) { const p = Math.max(0, power(k) - noise / (2 * half + 1)); sum += p * k; all += p; }
    return all ? sum / all * step : null;
  }

  /** The lower one of two tones that are shift apart, as near to hz as somebody can click; null if there is nothing. */
  pair(hz, shift) {
    if (!this.mean) return null;
    const step = RATE / SIZE, at = (f) => { const i = f / step, k = Math.floor(i), wide = (n) => (this.mean[n - 1] + 2 * this.mean[n] + this.mean[n + 1]) / 4; return wide(k) + (wide(k + 1) - wide(k)) * (i - k); };
    let best = null, most = this.floor + 8;
    for (let low = Math.max(LOW, hz - shift - 40); low <= Math.min(HIGH - shift, hz + 40); low += 1) {
      const both = Math.min(at(low), at(low + shift)); // both have to be there
      if (both > most && both > at(low + shift / 2) + 1) { most = both; best = low; }
    }
    return best;
  }
}
