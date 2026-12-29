// Takes the microphone, brings it to 16 kHz and hands it over in blocks of 40 ms.
const RATE = 16000, SIZE = 640;
class Taker extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Int16Array(SIZE);
    this.fill = 0;
    this.next = 0; // place of the next output sample, counted in input samples from the start of this block
    this.last = 0; // last sample of the block before
    this.peak = 0;
  }
  process(inputs) {
    const input = inputs[0][0];
    if (!input) return true;
    const step = sampleRate / RATE;
    for (; this.next < input.length; this.next += step) {
      const i = Math.floor(this.next), f = this.next - i, before = i ? input[i - 1] : this.last;
      const v = Math.max(-1, Math.min(1, before + (input[i] - before) * f));
      this.peak = Math.max(this.peak, Math.abs(v));
      this.block[this.fill++] = v * 32767;
      if (this.fill === SIZE) {
        this.port.postMessage({ data: this.block.buffer, peak: this.peak }, [this.block.buffer]);
        this.block = new Int16Array(SIZE);
        this.fill = this.peak = 0;
      }
    }
    this.next -= input.length;
    this.last = input[input.length - 1];
    return true;
  }
}
registerProcessor("easyrig-mic", Taker);
