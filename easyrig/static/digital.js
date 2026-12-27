// The waterfall for FT8, FT4 and FT2: finer than the one for voice, with the marks for Rx and Tx.
import { makeFFT, COLORS } from "/static/receiver.js";
export const LOW = 200, HIGH = 3000;
const RATE = 16000, SIZE = 4096, EVERY = 5; // one line every 0.2 seconds

export class Fall {
  constructor(canvas, slot) {
    this.canvas = canvas;
    this.slot = slot; // length of a period in seconds, for the lines between them
    this.fft = makeFFT(SIZE);
    this.last = new Float32Array(SIZE);
    this.bins = new Float32Array(Math.ceil(HIGH / RATE * SIZE) + 2);
    this.floor = -70;
    this.count = 0;
    this.period = 0;
  }

  feed(block) {
    this.last.copyWithin(0, block.length);
    this.last.set(block, SIZE - block.length);
    if (++this.count % EVERY || document.hidden) return;
    this.fft(this.last, this.bins);
    const g = this.canvas.getContext("2d"), w = this.canvas.width, h = this.canvas.height, first = LOW / RATE * SIZE, span = (HIGH - LOW) / RATE * SIZE;
    const sorted = this.bins.slice(first).sort();
    this.floor += (sorted[sorted.length >> 1] - this.floor) * 0.1;
    g.drawImage(this.canvas, 0, 0, w, h - 1, 0, 1, w, h - 1);
    const line = g.createImageData(w, 1), period = Math.floor(Date.now() / 1000 / this.slot());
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
  }
}
