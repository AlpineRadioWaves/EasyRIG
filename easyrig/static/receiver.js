// Receive audio: network -> loudspeaker and waterfall.
const RATE = 16000, SIZE = 1024, TOP = 3200; // Hz shown in the waterfall

function makeFFT(n) {
  const cos = new Float32Array(n / 2), sin = new Float32Array(n / 2), window = new Float32Array(n), order = new Uint16Array(n);
  const bits = Math.log2(n);
  for (let i = 0; i < n / 2; i++) { cos[i] = Math.cos(2 * Math.PI * i / n); sin[i] = Math.sin(2 * Math.PI * i / n); }
  for (let i = 0; i < n; i++) {
    window[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (n - 1));
    let r = 0;
    for (let b = 0; b < bits; b++) if (i & (1 << b)) r |= 1 << (bits - 1 - b);
    order[i] = r;
  }
  const re = new Float32Array(n), im = new Float32Array(n);
  return (samples, out) => { // out: level in dB
    for (let i = 0; i < n; i++) { re[order[i]] = samples[i] * window[i]; im[i] = 0; }
    for (let size = 2; size <= n; size *= 2) {
      const half = size / 2, step = n / size;
      for (let start = 0; start < n; start += size) {
        for (let k = 0; k < half; k++) {
          const c = cos[k * step], s = sin[k * step], a = start + k, b = a + half;
          const x = re[b] * c + im[b] * s, y = im[b] * c - re[b] * s;
          re[b] = re[a] - x; im[b] = im[a] - y; re[a] += x; im[a] += y;
        }
      }
    }
    for (let i = 0; i < out.length; i++) out[i] = 10 * Math.log10((re[i] * re[i] + im[i] * im[i]) / (n * n / 16) + 1e-12);
  };
}

export const COLORS = new Uint8Array(256 * 3);
for (let i = 0; i < 256; i++) {
  const v = i / 255;
  COLORS[i * 3] = 255 * Math.min(1, v * v * 1.7);
  COLORS[i * 3 + 1] = 230 * Math.pow(v, 1.5);
  COLORS[i * 3 + 2] = 60 + 90 * Math.sin(v * 3);
}

export class Receiver {
  constructor(onChange) {
    this.onChange = onChange;
    this.on = false;
    this.error = "";
    this.volume = 0.6;
    this.canvas = null;
    this.fft = makeFFT(SIZE);
    this.last = new Float32Array(SIZE);
    this.bins = new Float32Array(Math.ceil(TOP / RATE * SIZE));
    this.floor = -70;
    this.peak = -100; // dB below full scale, falls slowly
  }

  async start() {
    if (this.on) return;
    this.on = true;
    this.error = "";
    this.onChange();
    this.context = new AudioContext({ sampleRate: RATE, latencyHint: "interactive" });
    await this.context.audioWorklet.addModule("/static/audio-worklet.js");
    if (!this.on) return;
    this.node = new AudioWorkletNode(this.context, "easyrig-player", { numberOfInputs: 0, outputChannelCount: [1] });
    this.gain = this.context.createGain();
    this.setVolume(this.volume);
    this.node.connect(this.gain).connect(this.context.destination);
    this.context.resume();
    this.connect();
  }

  connect() {
    if (!this.on) return;
    const ws = this.ws = new WebSocket(`wss://${location.host}/ws/audio`);
    ws.binaryType = "arraybuffer";
    ws.onmessage = (e) => {
      if (typeof e.data === "string") { this.error = JSON.parse(e.data).error; this.onChange(); return; }
      const raw = new DataView(e.data), block = new Float32Array(e.data.byteLength / 2);
      for (let i = 0; i < block.length; i++) block[i] = raw.getInt16(i * 2, true) / 32768;
      this.draw(block);
      this.node.port.postMessage(block, [block.buffer]);
    };
    ws.onclose = () => { if (this.on && this.ws === ws) setTimeout(() => this.connect(), 2000); };
  }

  stop() {
    this.on = false;
    this.ws?.close();
    this.context?.close();
    this.ws = this.context = null;
    this.error = "";
    this.onChange();
  }

  setVolume(value) {
    this.volume = value;
    if (this.gain) this.gain.gain.value = this.muted ? 0 : value * value * 2;
  }
  /** Silent while transmitting, so that nothing gets back into the microphone. */
  mute(on) {
    if (this.muted === on) return;
    this.muted = on;
    this.setVolume(this.volume);
  }

  draw(block) {
    let top = 0;
    for (const v of block) top = Math.max(top, Math.abs(v));
    this.peak = Math.max(this.peak - 0.6, 20 * Math.log10(top + 1e-5));
    this.last.copyWithin(0, block.length);
    this.last.set(block, SIZE - block.length);
    if (!this.canvas || document.hidden) return;
    this.fft(this.last, this.bins);
    // The noise floor sets the dark end of the scale, slowly, so that signals do not pump.
    const sorted = Float32Array.from(this.bins).sort();
    this.floor += (sorted[sorted.length >> 2] - this.floor) * 0.03;
    const g = this.canvas.getContext("2d"), w = this.canvas.width, h = this.canvas.height;
    g.drawImage(this.canvas, 0, 0, w, h - 1, 0, 1, w, h - 1);
    const line = g.createImageData(w, 1);
    for (let x = 0; x < w; x++) {
      const pos = x / w * (this.bins.length - 1), i = pos | 0, f = pos - i;
      const db = this.bins[i] * (1 - f) + this.bins[i + 1] * f;
      const c = Math.max(0, Math.min(255, (db - this.floor + 4) * 5 | 0)) * 3;
      line.data[x * 4] = COLORS[c]; line.data[x * 4 + 1] = COLORS[c + 1]; line.data[x * 4 + 2] = COLORS[c + 2]; line.data[x * 4 + 3] = 255;
    }
    g.putImageData(line, 0, 0);
  }
}
export { TOP };
