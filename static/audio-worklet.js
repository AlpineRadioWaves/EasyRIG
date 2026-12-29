// Plays the PCM blocks that arrive over the network; a small buffer hides jitter.
class Player extends AudioWorkletProcessor {
  constructor() {
    super();
    this.blocks = [];
    this.length = 0; // samples waiting
    this.offset = 0;
    this.playing = false;
    this.port.onmessage = (e) => {
      this.blocks.push(e.data); // [left, right], twice the same in mono
      this.length += e.data[0].length;
      while (this.length > sampleRate * 0.5) this.drop(); // never lag more than half a second
    };
  }
  drop() {
    this.length -= this.blocks.shift()[0].length - this.offset;
    this.offset = 0;
  }
  process(_, outputs) {
    const [left, right] = outputs[0];
    if (!this.playing && this.length > sampleRate * 0.12) this.playing = true;
    if (this.playing) {
      for (let i = 0; i < left.length; i++) {
        if (!this.blocks.length) { this.playing = false; break; }
        left[i] = this.blocks[0][0][this.offset];
        right[i] = this.blocks[0][1][this.offset++];
        this.length--;
        if (this.offset >= this.blocks[0][0].length) { this.blocks.shift(); this.offset = 0; }
      }
    }
    return true;
  }
}
registerProcessor("easyrig-player", Player);
