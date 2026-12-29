// Two keys of the keyboard as paddles or as a straight key. Only the timing is made here: when the signal begins and
// ends, on the clock of this browser. keyer.py plays the same times at the station, a little later.

/** Code -> letter; what is no letter shows as #. */
const EXTRA = { "...-.-": "<SK>", ".-...": "<AS>", "-...-.-": "<BK>" };
const OTHER = { l: "r", r: "l" };

export class Hand {
  /** codes: letter -> code; clock in seconds. */
  constructor(codes, clock = () => performance.now() / 1000) {
    this.letters = Object.assign(Object.fromEntries(Object.entries(codes).map(([sign, code]) => [code, sign])), EXTRA);
    this.clock = clock;
    this.kind = "off"; // off, b, a, s
    this.out = null; // { dit(), here(), marks(list), tone(from, to), quiet(at), text(sign) }
    this.clear();
  }

  clear() {
    clearTimeout(this.timer);
    clearTimeout(this.gap);
    clearInterval(this.beat);
    this.timer = this.gap = this.beat = 0;
    this.down = { l: false, r: false };
    this.memory = { l: false, r: false };
    this.last = "r";
    this.free = 0;
    this.keyed = false;
    this.code = "";
    this.unit = 0;
  }

  set(kind) { this.halt(); this.kind = kind; }

  /** Everything up at once; elements that already began come to their end. */
  halt() {
    if (this.keyed) this.end(this.clock());
    this.clear();
  }

  press(side, at = this.clock()) {
    if (this.down[side] || this.kind === "off") return;
    this.down[side] = true;
    if (this.kind === "s") { if (!this.keyed) this.begin(at); return; }
    this.memory[side] = true;
    if (!this.timer) this.next(Math.max(at, this.free));
  }

  lift(side, at = this.clock()) {
    if (!this.down[side]) return;
    this.down[side] = false;
    if (this.keyed && !this.down[OTHER[side]]) this.end(at);
  }

  // -- paddles: left dits, right dahs, both together alternate
  next(at) {
    if (!this.out.here()) { this.halt(); return; }
    const wanted = (side) => this.memory[side] || this.down[side], other = OTHER[this.last];
    const side = wanted(other) ? other : wanted(this.last) ? this.last : "";
    if (!side) return;
    const dit = this.out.dit(), end = at + (side === "l" ? dit : 3 * dit);
    this.memory[side] = false;
    this.last = side;
    // Iambic B: a squeeze during this element brings one more, even if both are let go meanwhile.
    if (this.kind === "b" && this.down[OTHER[side]]) this.memory[OTHER[side]] = true;
    this.free = end + dit;
    this.out.marks([[at, 1], [end, 0]]);
    this.out.tone(at, end);
    this.heard(side === "l" ? "." : "-", end, dit);
    // Decided at the last moment, so that a paddle still counts that is touched in the pause.
    this.timer = setTimeout(() => { this.timer = 0; this.next(Math.max(this.free, this.clock() - 0.03)); }, (this.free - 0.01 - this.clock()) * 1000);
  }

  // -- straight key: either of the two
  begin(at) {
    this.keyed = true;
    this.since = at;
    clearTimeout(this.gap);
    this.out.marks([[at, 1]]);
    this.out.tone(at, null);
    // The station lets go when it hears nothing any more.
    this.beat = setInterval(() => { if (this.out.here()) this.out.marks([]); else this.halt(); }, 100);
  }

  end(at) {
    clearInterval(this.beat);
    this.keyed = false;
    const end = Math.max(at, this.since + 0.005), length = end - this.since;
    this.out.marks([[end, 0]]);
    this.out.quiet(end);
    // The hand has its own speed, so the length of a dit is learned.
    this.unit ||= this.out.dit();
    const long = length > 2 * this.unit;
    this.unit = Math.min(0.3, Math.max(0.02, this.unit * 0.75 + (long ? length / 3 : length) * 0.25));
    this.heard(long ? "-" : ".", end, this.unit);
  }

  /** What was keyed as text: after two dits of silence a letter, after more than five a space. */
  heard(sign, end, dit) {
    this.code += sign;
    clearTimeout(this.gap);
    const later = (units, what) => setTimeout(what, Math.max(0, (end + units * dit - this.clock()) * 1000));
    this.gap = later(2.3, () => {
      this.out.text(this.letters[this.code] || "#");
      this.code = "";
      this.gap = later(5.5, () => this.out.text(" "));
    });
  }
}
