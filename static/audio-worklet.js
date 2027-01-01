// Plays the PCM blocks that arrive over the network; a small buffer hides jitter.
// After a hesitation of the line the blocks come all at once. What then waits here needlessly is cut out again,
// or everything would be heard late from then on. How much has to stay follows from how restless the line is.
const START = 0.12, LEAST = 0.08, MOST = 0.25, LOOK = 2, JOIN = 80; // seconds, and samples to fade from one place to the other
class Player extends AudioWorkletProcessor {
  constructor() {
    super();
    this.blocks = [];
    this.length = 0; // samples waiting
    this.offset = 0;
    this.playing = false;
    this.keep = LEAST; // seconds that have to wait at every moment
    this.low = Infinity; // the fewest samples that waited since the last look
    this.seen = 0;
    this.ended = this.steady = false;
    this.port.onmessage = (e) => {
      if (e.data === "now") { // back from transmitting: what waits is old
        while (this.length > sampleRate * START && this.blocks.length > 1) this.drop();
        this.look();
        return;
      }
      if (e.data === "end") { this.ended = true; return; } // the rest is played, and then silence is no hesitation of the line
      if (e.data === "steady") { this.steady = true; return; } // a sidetone: a piece left out would be heard as a jump
      this.ended = false;
      this.blocks.push(e.data); // [left, right], twice the same in mono
      this.length += e.data[0].length;
      while (this.length > sampleRate * 0.5) this.drop(); // never lag more than half a second
    };
  }
  drop() {
    this.length -= this.blocks.shift()[0].length - this.offset;
    this.offset = 0;
  }
  look() {
    this.low = Infinity;
    this.seen = 0;
  }
  /** Block and place of the sample that comes after so many others. */
  find(n) {
    let i = 0, at = this.offset + n;
    while (at >= this.blocks[i][0].length) at -= this.blocks[i++][0].length;
    return [this.blocks[i], at];
  }
  /** Leaves out so many samples without a click. */
  skip(n) {
    if (this.length < n + JOIN) return;
    const old = Array.from({ length: JOIN }, (_, i) => { const [block, at] = this.find(i); return [block[0][at], block[1][at]]; });
    for (let left = n; left;) {
      const here = Math.min(left, this.blocks[0][0].length - this.offset);
      this.offset += here;
      left -= here;
      if (this.offset >= this.blocks[0][0].length) { this.blocks.shift(); this.offset = 0; }
    }
    this.length -= n;
    old.forEach((was, i) => {
      const [block, at] = this.find(i), share = (i + 1) / JOIN, sides = block[0] === block[1] ? 1 : 2;
      for (let s = 0; s < sides; s++) block[s][at] = was[s] * (1 - share) + block[s][at] * share;
    });
  }
  process(_, outputs) {
    const [left, right] = outputs[0];
    if (!this.playing && this.length > sampleRate * START) { this.playing = true; this.look(); }
    if (this.playing) {
      for (let i = 0; i < left.length; i++) {
        if (!this.blocks.length) { // the line hesitates: leave more waiting next time
          this.playing = false;
          if (!this.ended) this.keep = Math.min(MOST, this.keep + 0.06);
          break;
        }
        left[i] = this.blocks[0][0][this.offset];
        right[i] = this.blocks[0][1][this.offset++];
        this.length--;
        if (this.offset >= this.blocks[0][0].length) { this.blocks.shift(); this.offset = 0; }
      }
      this.low = Math.min(this.low, this.length);
      this.seen += left.length;
      if (this.seen >= sampleRate * LOOK && !this.steady) {
        const spare = Math.floor(this.low - this.keep * sampleRate);
        if (spare > sampleRate * 0.02) this.skip(spare); else this.keep = Math.max(LEAST, this.keep - 0.001); // a quiet line needs less and less
        this.look();
      }
    }
    return true;
  }
}
registerProcessor("easyrig-player", Player);
