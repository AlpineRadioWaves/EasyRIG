// Microphone and the button that transmits. The server only transmits while audio arrives from here.
export class Microphone {
  constructor(onChange, onError) {
    this.onChange = onChange;
    this.onError = onError;
    this.on = false; // the microphone is ready
    this.wanted = false; // the button is held
    this.level = -100;
    this.gain = 1;
  }

  async start() {
    if (this.on || this.starting) return;
    this.starting = true;
    try {
      // No tricks from the browser: they distort the voice on the air.
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      this.context = new AudioContext({ latencyHint: "interactive" });
      await this.context.audioWorklet.addModule("/static/mic-worklet.js");
      const source = this.context.createMediaStreamSource(this.stream), node = new AudioWorkletNode(this.context, "easyrig-mic", { numberOfOutputs: 0 });
      this.amp = this.context.createGain();
      this.setGain(this.gain);
      const low = [0.54, 1.31].map((Q) => Object.assign(this.context.createBiquadFilter(), { type: "lowpass" })).map((f, i) => { f.frequency.value = 4500; f.Q.value = [0.54, 1.31][i]; return f; });
      source.connect(this.amp).connect(low[0]).connect(low[1]).connect(node);
      node.port.onmessage = ({ data }) => {
        this.level = Math.max(this.level - 1.5, 20 * Math.log10(data.peak + 1e-5));
        if (this.wanted && this.ws?.readyState === WebSocket.OPEN) this.ws.send(data.data);
      };
      await this.context.resume();
      this.on = true;
      this.connect();
    } catch (err) {
      this.stop();
      this.onError(err.name === "NotAllowedError" ? "mic_denied" : "mic_none");
    } finally {
      this.starting = false;
      this.onChange();
    }
  }

  stop() {
    this.on = this.wanted = false;
    const ws = this.ws;
    this.ws = null;
    ws?.close();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.context?.close();
    this.stream = this.context = this.amp = null;
    this.level = -100;
    this.onChange();
  }

  connect() {
    if (!this.on) return;
    const ws = this.ws = new WebSocket(`wss://${location.host}/ws/mic`);
    ws.onmessage = (e) => { // refused, or ended by the server
      const { error } = JSON.parse(e.data);
      this.wanted = false;
      if (error) this.onError(error);
      this.onChange();
    };
    ws.onclose = () => { if (this.ws === ws) { this.wanted = false; this.onChange(); setTimeout(() => { if (this.ws === ws) this.connect(); }, 2000); } };
  }

  setGain(value) {
    this.gain = value;
    if (this.amp) this.amp.gain.value = value * value * 4;
  }

  press(on) {
    if (on === this.wanted) return;
    if (on && (!this.on || this.ws?.readyState !== WebSocket.OPEN)) return;
    this.wanted = on;
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ ptt: on }));
    this.onChange();
  }
}
