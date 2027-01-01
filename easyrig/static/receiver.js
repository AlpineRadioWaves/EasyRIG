// Receive audio: network -> loudspeaker and waterfall.
const RATE = 16000, SIZE = 1024, TOP = 3200; // Hz shown in the waterfall

export function makeFFT(n) {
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
    this.on = false; // the loudspeaker; the picture of the sound does not need it
    this.live = false; // sound arrives from the station
    this.silent = false;
    this.error = "";
    this.volume = 0.6;
    this.watched = false; // somebody wants to see the sound without hearing it
    this.tap = null; // gets every piece of the left side
    this.canvas = null;
    this.voice = false; // FreeDV: on the right comes the speech read from the signal on the left
    this.speech = true; // which of both is heard then
    this.wanted = ""; // "freedv" while its page is open
    this.fft = makeFFT(SIZE);
    this.last = [new Float32Array(SIZE), new Float32Array(SIZE)];
    this.echo = { on: false, volume: 0.3 }; // the sidetone of the digital modes, worked out by EasyRIG
    this.channels = 1; // 2: VFO A left, VFO B right
    this.bins = new Float32Array(Math.ceil(TOP / RATE * SIZE));
    this.floor = [-70, -70];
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
    this.node = new AudioWorkletNode(this.context, "easyrig-player", { numberOfInputs: 0, outputChannelCount: [2] });
    this.gain = this.context.createGain();
    this.setVolume(this.volume);
    this.node.connect(this.gain).connect(this.context.destination);
    this.echoNode = new AudioWorkletNode(this.context, "easyrig-player", { numberOfInputs: 0, outputChannelCount: [2] });
    this.echoNode.port.postMessage("steady");
    this.echoGain = this.context.createGain();
    this.setEcho({});
    this.echoNode.connect(this.echoGain).connect(this.context.destination);
    this.context.resume();
    this.connect();
  }

  connect() {
    if (!(this.on || this.watched) || this.ws) return;
    const ws = this.ws = new WebSocket(`wss://${location.host}/ws/audio`);
    ws.binaryType = "arraybuffer";
    this.channels = 1;
    this.voice = false;
    ws.onopen = () => { if (this.wanted) ws.send(this.wanted); if (this.echo.on) ws.send("echo"); };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        if (JSON.parse(e.data).echo) { this.echoNode?.port.postMessage("end"); return; }
        const { error = this.error, channels = this.channels, freedv = this.voice } = JSON.parse(e.data);
        if (channels !== this.channels) this.canvas?.getContext("2d").clearRect(0, 0, this.canvas.width, this.canvas.height);
        Object.assign(this, { error, channels, voice: freedv });
        this.onChange();
        return;
      }
      if (e.data.byteLength % 2) { // not from the radio
        const tone = Float32Array.from(new Int8Array(e.data, 1), (v) => v / 128);
        this.echoNode?.port.postMessage([tone, tone]);
        return;
      }
      if (!this.live) { this.live = true; this.onChange(); }
      const raw = new DataView(e.data), n = this.channels, size = e.data.byteLength / 2 / n;
      const sides = Array.from({ length: n }, (_, side) => Float32Array.from({ length: size }, (_, i) => raw.getInt16((i * n + side) * 2, true) / 32768));
      const both = this.voice && n > 1;
      this.draw(both ? [sides[0]] : sides);
      this.tap?.(sides[0]);
      this.node?.port.postMessage(both ? Array(2).fill(sides[this.speech ? 1 : 0]) : [sides[0], sides[n - 1]]);
    };
    ws.onclose = () => { if (this.ws === ws) { this.ws = null; this.live = false; this.onChange(); setTimeout(() => this.connect(), 2000); } };
  }

  /** "freedv": also the speech of the digital voice, "": only the sound of the radio. */
  want(what) {
    if (what === this.wanted) return;
    this.wanted = what;
    if (this.ws?.readyState === 1) this.ws.send(what || "plain");
  }

  stop() {
    this.on = false;
    this.context?.close();
    this.context = this.node = this.gain = this.echoNode = this.echoGain = null;
    if (!this.watched) this.hangUp();
    this.error = "";
    this.onChange();
  }

  hangUp() {
    const ws = this.ws;
    this.ws = null;
    this.live = false;
    ws?.close();
  }

  watch(on) {
    this.watched = on;
    if (on) this.connect(); else if (!this.on) this.hangUp();
  }

  setVolume(value) {
    this.volume = value;
    if (this.gain) this.gain.gain.value = this.muted || this.silent ? 0 : value * value * 2;
  }
  /** The sidetone. It does not care about mute(), which is for the sound of the radio. */
  setEcho({ on = this.echo.on, volume = this.echo.volume }) {
    if (on !== this.echo.on && this.ws?.readyState === 1) this.ws.send(on ? "echo" : "no echo");
    this.echo = { on, volume };
    if (this.echoGain) this.echoGain.gain.value = on && !this.silent ? volume * volume * 0.8 : 0;
  }
  /** Switched off at the loudspeaker; the picture of the sound goes on. */
  silence(on) {
    this.silent = on;
    this.setEcho({});
    this.setVolume(this.volume);
  }
  /** Silent while transmitting, so that nothing gets back into the microphone. */
  mute(on) {
    if (this.muted === on) return;
    this.muted = on;
    if (!on) this.node?.port.postMessage("now"); // what the radio hears now, not what has waited meanwhile
    this.setVolume(this.volume);
  }

  /** In stereo the left half shows the left ear and the right half the right one. */
  draw(sides) {
    let top = 0;
    sides.forEach((block, side) => {
      for (const v of block) top = Math.max(top, Math.abs(v));
      this.last[side].copyWithin(0, block.length);
      this.last[side].set(block, SIZE - block.length);
    });
    this.peak = Math.max(this.peak - 0.6, 20 * Math.log10(top + 1e-5));
    if (!this.canvas || document.hidden) return;
    const g = this.canvas.getContext("2d"), h = this.canvas.height;
    g.drawImage(this.canvas, 0, 0, this.canvas.width, h - 1, 0, 1, this.canvas.width, h - 1);
    sides.forEach((_, side) => this.line(g, side, sides.length));
  }

  line(g, side, count) {
    this.fft(this.last[side], this.bins);
    // The noise floor sets the dark end of the scale, slowly, so that signals do not pump.
    const sorted = Float32Array.from(this.bins).sort();
    this.floor[side] += (sorted[sorted.length >> 2] - this.floor[side]) * 0.03;
    const w = this.canvas.width / count - (count > 1 ? 2 : 0);
    const line = g.createImageData(w, 1);
    for (let x = 0; x < w; x++) {
      const pos = x / w * (this.bins.length - 1), i = pos | 0, f = pos - i;
      const db = this.bins[i] * (1 - f) + this.bins[i + 1] * f;
      const c = Math.max(0, Math.min(255, (db - this.floor[side] + 4) * 5 | 0)) * 3;
      line.data[x * 4] = COLORS[c]; line.data[x * 4 + 1] = COLORS[c + 1]; line.data[x * 4 + 2] = COLORS[c + 2]; line.data[x * 4 + 3] = 255;
    }
    g.putImageData(line, side * (w + 4), 0);
  }
}
export { TOP };
