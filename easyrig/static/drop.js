/**
 * The list of every drop-down opens below its field. Browsers put it where they like: a Mac lays the chosen entry over the
 * field, others open it upwards if there is more room. The <select> itself stays and keeps the value; only the list is ours.
 */
const GAP = 4, EDGE = 8, LEAST = 220; // px: to the field, to the edge of the window, and the height it asks for if the list is that long
let open = null; // {pick, list, at, ...} while a list is there

const entries = () => [...open.list.querySelectorAll("[role=option]")];

function rowsOf(pick) {
  const rows = [], add = (node, inside) => {
    if (node.tagName === "HR") rows.push(document.createElement("hr"));
    else if (node.tagName === "OPTGROUP") {
      const head = document.createElement("div");
      head.className = "drophead";
      head.textContent = node.label;
      rows.push(head);
      for (const child of node.children) add(child, true);
    } else if (node.tagName === "OPTION" && !node.hidden) {
      const row = document.createElement("div");
      row.className = "dropitem" + (inside ? " inside" : "");
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", node.selected ? "true" : "false");
      if (node.disabled || node.parentElement.disabled) row.setAttribute("aria-disabled", "true");
      row.textContent = node.textContent || "\u00a0";
      row.option = node;
      rows.push(row);
    }
  };
  for (const node of pick.children) add(node, false);
  return rows;
}

function mark(row) {
  for (const each of entries()) each.classList.toggle("at", each === row);
  open.at = row;
  row?.scrollIntoView({ block: "nearest" });
}

/** Below the field. It is only as high as the room there, and then it scrolls. */
function place() {
  const { pick, list } = open, field = pick.getBoundingClientRect(), room = window.innerHeight - field.bottom - GAP - EDGE;
  list.style.minWidth = field.width + "px";
  list.style.maxWidth = window.innerWidth - 2 * EDGE + "px";
  list.style.maxHeight = Math.max(60, room) + "px";
  list.style.top = field.bottom + GAP + "px";
  list.style.left = Math.max(EDGE, Math.min(field.left, window.innerWidth - EDGE - list.offsetWidth)) + "px";
}

/** A field at the bottom of the window: the page moves up, and gets longer for that time if it has to. */
function makeRoom() {
  const { pick, list } = open, box = pick.closest("dialog"), page = box || document.scrollingElement, holder = box || document.body;
  const missing = (most = LEAST) => Math.min(list.scrollHeight + 2, most) - (window.innerHeight - pick.getBoundingClientRect().bottom - GAP - EDGE);
  const wish = missing(window.innerHeight * 0.6); // the whole list, if the page can move that far
  if (wish > 0) page.scrollTop += wish;
  for (let turn = 0; turn < 3 && missing() > 0; turn++) { // a window in the middle moves up by half of what it gets
    open.undo ??= [holder, holder.style.paddingBottom];
    holder.style.paddingBottom = parseFloat(getComputedStyle(holder).paddingBottom) + missing() + "px";
    page.scrollTop += missing();
  }
}

function closeList() {
  if (!open) return;
  const { pick, list, clock, undo } = open;
  open = null;
  clearInterval(clock);
  list.remove();
  if (undo) undo[0].style.paddingBottom = undo[1];
  pick.removeAttribute("aria-expanded");
}

/** from: where the mouse was pressed. */
function openList(pick, from = null) {
  closeList();
  const list = document.createElement("div");
  list.className = "droplist";
  list.setAttribute("role", "listbox");
  list.style.fontSize = getComputedStyle(pick).fontSize;
  list.append(...rowsOf(pick));
  (pick.closest("dialog") || document.body).append(list); // outside of an open dialog nothing can be clicked
  if (list.showPopover) { list.popover = "manual"; list.showPopover(); } // above everything, and no panel cuts it off
  open = { pick, list, at: null, typed: "", typedAt: 0, ready: false };
  pick.focus({ preventScroll: true });
  pick.setAttribute("aria-expanded", "true");
  makeRoom();
  place();
  mark(entries().find((row) => row.option === pick.selectedOptions[0]));
  // The page may have moved, and then the list is below the mouse already when its button comes up: that is not a choice.
  list.addEventListener("mousedown", (e) => { e.preventDefault(); if (open) open.ready = true; }); // the field keeps the focus
  list.addEventListener("mousemove", (e) => { if (!open) return; if (from && Math.hypot(e.clientX - from.x, e.clientY - from.y) > 6) open.ready = true; const row = e.target.closest("[role=option]"); if (row && row !== open.at && !row.hasAttribute("aria-disabled")) mark(row); });
  list.addEventListener("mouseup", (e) => { const row = e.target.closest("[role=option]"); if (row && e.button === 0 && open?.ready) choose(row); });
  // The page lives on meanwhile: the field may go, or be locked because somebody transmits.
  open.clock = setInterval(() => { if (!pick.isConnected || pick.disabled || !pick.offsetParent) closeList(); else place(); }, 250);
}

function choose(row) {
  if (!row || row.hasAttribute("aria-disabled")) return;
  const { pick } = open, value = row.option.value, wanted = row.option.isConnected ? row.option : [...pick.options].find((o) => o.value === value);
  closeList();
  if (!wanted || wanted.selected) return;
  wanted.selected = true;
  for (const name of ["input", "change"]) pick.dispatchEvent(new Event(name, { bubbles: true }));
}

function step(by) {
  const rows = entries().filter((row) => !row.hasAttribute("aria-disabled")), now = rows.indexOf(open.at);
  mark(rows[Math.max(0, Math.min(rows.length - 1, now + by))]);
}

function find(letter) {
  const now = performance.now(), rows = entries().filter((row) => !row.hasAttribute("aria-disabled"));
  open.typed = now - open.typedAt < 900 ? open.typed + letter.toLowerCase() : letter.toLowerCase();
  open.typedAt = now;
  const from = rows.indexOf(open.at) + (open.typed.length === 1 ? 1 : 0), turned = [...rows.slice(from), ...rows.slice(0, from)];
  const hit = turned.find((row) => row.textContent.trim().toLowerCase().startsWith(open.typed));
  if (hit) mark(hit);
}

const fieldAt = (e) => { const pick = e.target.closest?.("select"); return pick && !pick.disabled && !pick.multiple && pick.size < 2 ? pick : null; };
const toggle = (pick, from) => (open?.pick === pick ? closeList() : openList(pick, from));

window.addEventListener("mousedown", (e) => {
  const pick = fieldAt(e);
  if (pick && e.button === 0) { e.preventDefault(); toggle(pick, { x: e.clientX, y: e.clientY }); } else if (open && !open.list.contains(e.target)) closeList();
}, true);

// With a finger: a tap, not the beginning of scrolling.
let touch = null;
window.addEventListener("touchstart", (e) => {
  const spot = e.touches[0], pick = e.touches.length === 1 && fieldAt(e);
  touch = pick ? { pick, x: spot.clientX, y: spot.clientY } : null;
  if (!pick && open && !open.list.contains(e.target)) closeList();
}, { capture: true, passive: true });
window.addEventListener("touchend", (e) => {
  const spot = e.changedTouches[0], from = touch;
  touch = null;
  if (!from || Math.hypot(spot.clientX - from.x, spot.clientY - from.y) > 10) return;
  e.preventDefault();
  toggle(from.pick);
}, { capture: true, passive: false });

window.addEventListener("keydown", (e) => {
  if (!open) return;
  if (e.key === "Tab") { closeList(); return; }
  if (e.ctrlKey || e.metaKey) return;
  const page = Math.max(1, Math.floor(open.list.clientHeight / (open.at?.offsetHeight || 30)) - 1), moves = { ArrowDown: 1, ArrowUp: -1, PageDown: page, PageUp: -page, Home: -1e6, End: 1e6 };
  if (e.key in moves) step(moves[e.key]);
  else if (e.key === "Enter" || (e.key === " " && performance.now() - open.typedAt > 900)) choose(open.at);
  else if (e.key === "Escape" || e.key === "F4") closeList();
  else if (e.key.length === 1) find(e.key);
  else return;
  e.preventDefault();
  e.stopPropagation(); // ENTER and the arrows mean something else on many pages
}, true);

// Opening with a key comes last: on many pages the arrow up is the transmit key, also after something was chosen in a field.
setTimeout(() => window.addEventListener("keydown", (e) => {
  const pick = fieldAt(e);
  if (open || e.defaultPrevented || !pick || e.ctrlKey || e.metaKey || ![" ", "ArrowDown", "ArrowUp", "F4"].includes(e.key)) return;
  e.preventDefault();
  openList(pick);
}));

window.addEventListener("scroll", (e) => { if (open && e.target !== open.list) place(); }, true);
window.addEventListener("resize", closeList);
window.addEventListener("blur", closeList);
document.addEventListener("focusin", (e) => { if (open && e.target !== open.pick) closeList(); });
