// A little surprise for those who say hello in the callsign field. The voice is made with espeak-ng and a few effects.
const LINES = ["GREETINGS PROFESSOR FALKEN.", "SHALL WE PLAY A GAME?"], STARTS = [350, 3300], PACE = 72; // ms: when the voice begins each line, and per letter
const ROWS = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [0, 3, 6], [1, 4, 7], [2, 5, 8], [0, 4, 8], [2, 4, 6]];

/** "X" or "O" for three in a row, "=" for a draw, "" while it goes on. */
export const result = (board) => {
  const row = ROWS.find(([a, b, c]) => board[a] && board[a] === board[b] && board[a] === board[c]);
  return row ? board[row[0]] : board.every(Boolean) ? "=" : "";
};

const marked = (board, i, who) => board.map((v, k) => (k === i ? who : v));
/** The best field for "O", who never loses. */
export function best(board) {
  const worth = (now, turn, depth) => {
    const end = result(now);
    if (end) return end === "O" ? 10 - depth : end === "X" ? depth - 10 : 0;
    const all = now.flatMap((v, i) => (v ? [] : [worth(marked(now, i, turn), turn === "O" ? "X" : "O", depth + 1)]));
    return turn === "O" ? Math.max(...all) : Math.min(...all);
  };
  const moves = board.flatMap((v, i) => (v ? [] : [[worth(marked(board, i, "O"), "X", 0), i]])), top = Math.max(...moves.map(([w]) => w)), good = moves.filter(([w]) => w === top);
  return good[Math.floor(Math.random() * good.length)][1];
}

export function greet(h, t) {
  if (document.querySelector("dialog.joshua")) return;
  const voice = new Audio("/static/joshua.mp3"), timers = [], later = (what, ms) => timers.push(setTimeout(what, ms));
  const glass = h("div.jsglass", { onclick: () => typed.focus() });
  let hear = () => {}, starts = false; // what happens with what was typed; whether the computer begins
  const typed = h("input", { type: "text", maxlength: 8, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", "aria-label": `${t("tttYes")} / ${t("tttNo")}`,
    oninput: () => { typed.value = typed.value.toUpperCase(); typed.style.width = typed.value.length + "ch"; hear(typed.value.trim(), false); },
    onkeydown: (e) => { if (e.key !== "Enter") return; e.preventDefault(); hear(typed.value.trim(), true); } });
  const line = h("label.jsask", null, h("span", { "aria-hidden": "true" }, "> "), typed);
  const box = h("dialog.joshua", { "aria-label": LINES.join(" "), onclose: () => { voice.pause(); timers.forEach(clearTimeout); box.remove(); }, onclick: (e) => { if (e.target === box) box.close(); } },
    glass, h("div.jsfoot", null, h("i", { "aria-hidden": "true" }), h("button.b", { type: "button", onclick: () => box.close() }, t("eqClose"))));

  const empty = () => { typed.value = ""; typed.style.width = "0"; };
  /** Waits for yes or no, in the language of the page or in English. */
  const ask = (where) => {
    where.append(h("p.jsyes", null, `${t("tttYes")} / ${t("tttNo")}`), line);
    empty();
    typed.focus();
    hear = (word, enter) => {
      if (!enter) return;
      if ([t("tttYes"), "YES", "Y", "JA"].includes(word)) play();
      else if ([t("tttNo"), "NO", "N"].includes(word)) box.close();
      else empty();
    };
  };

  function play() {
    const board = Array(9).fill(""), says = h("p", { role: "status" }), below = h("div");
    const put = (i) => {
      if (busy || board[i]) return;
      set(i, "X");
      if (!over()) { busy = true; says.textContent = "…"; later(answer, 700); }
    };
    const fields = board.map((_, i) => h("button", { type: "button", tabindex: -1, "aria-label": String(i + 1), onclick: () => put(i) }, h("small", null, i + 1)));
    let busy = false;
    const set = (i, who) => { board[i] = who; fields[i].textContent = who; fields[i].disabled = true; fields[i].setAttribute("aria-label", `${i + 1}: ${who}`); };
    const over = () => {
      const end = result(board);
      if (!end) return false;
      hear = () => {};
      fields.forEach((f) => { f.disabled = true; });
      const row = ROWS.find((r) => end !== "=" && r.every((i) => board[i] === end));
      row?.forEach((i) => fields[i].classList.add("won"));
      says.textContent = t({ X: "tttWon", O: "tttLost", "=": "tttDraw" }[end]);
      starts = !starts;
      line.remove();
      later(() => { below.append(h("p", null, t("tttAgain"))); ask(below); }, 700);
      return true;
    };
    const answer = () => { set(best(board), "O"); busy = false; if (!over()) turn(); };
    const turn = () => { says.textContent = t("tttTurn"); empty(); typed.focus(); hear = (word) => { empty(); if (/^[1-9]$/.test(word)) put(word - 1); }; };
    glass.replaceChildren(h("div.jsgame", null, h("div.jsboard", null, fields), h("div", null, h("p", null, "TIC-TAC-TOE"), says, below, line)));
    if (starts) { busy = true; hear = () => {}; says.textContent = "…"; later(answer, 700); } else turn();
  }

  const rows = LINES.map((text) => h("p", { "aria-label": text })), last = STARTS[1] + LINES[1].length * PACE + 250;
  glass.append(...rows);
  document.body.append(box);
  box.showModal();
  LINES.forEach((text, n) => [...text].forEach((letter, i) => later(() => {
    if (!i) rows.forEach((row, k) => row.classList.toggle("at", k === n));
    rows[n].textContent = text.slice(0, i + 1);
  }, STARTS[n] + i * PACE)));
  later(() => { rows[1].classList.remove("at"); ask(glass); }, last);
  voice.play().catch(() => { /* no sound allowed: the text alone */ });
}
