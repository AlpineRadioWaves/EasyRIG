// The assistant for the first start. Its steps are the same cards as in the settings, one after the other.

/**
 * steps: [{ name, title, text, cards, keep, shown, gone }], keep: the button of the card stays, because it tests something.
 * at: { step } is kept while the page is drawn anew. finish(where) closes the assistant.
 */
export function guidePage({ h, t }, steps, at, finish) {
  const list = h("ol", { "aria-label": t("gT") }), title = h("h1", { tabindex: -1 }), text = h("p"), place = h("div.stack"), note = h("p.error.note", { role: "alert" });
  const later = h("button.b", { type: "button", onclick: () => finish() }, t("gLater")), back = h("button.b", { type: "button", onclick: () => go(at.step - 1) }, t("gBack"));
  const next = h("button.b.main", { type: "button", onclick: async () => {
    if (at.step === steps.length - 1) { finish(); return; }
    next.disabled = true;
    const good = await store();
    next.disabled = false;
    if (good) go(at.step + 1);
  } });
  /** Saves what was changed in this step. false: something is wrong and is shown at the card. */
  const store = async () => {
    for (const card of steps[at.step].cards) {
      for (const form of card.matches("form") ? [card] : card.querySelectorAll("form")) {
        if (!form.dirty || form.ready?.() === false) continue;
        if (!form.reportValidity() || !(await form.save())) return false;
        // Saved, but for example an account was refused: look at it first, the next click goes on.
        if ([...form.querySelectorAll(".note.error")].some((n) => n.textContent)) return false;
      }
    }
    return true;
  };
  steps.forEach((s, i) => {
    list.append(h("li", null, h("button", { type: "button", onclick: () => go(i) }, h("i", null, String(i + 1)), h("span", null, s.name))));
    for (const card of s.cards) {
      for (const form of card.querySelectorAll ? [card, ...card.querySelectorAll("form")] : []) {
        if (!form.matches("form")) continue;
        if (!s.titles) form.querySelector(":scope > h1")?.remove();
        form.querySelector(":scope > .row > [type=submit]")?.classList.remove("main"); // there is one main button, "Next"
        if (!s.keep) form.querySelector(":scope > .row > [type=submit]")?.setAttribute("hidden", "");
      }
      ask(card, s.choice);
    }
    place.append(s.box = h("div.stack", { hidden: true }, s.cards));
  });
  /** Yes and no instead of the switch. choice: other words for it. */
  function ask(card, choice) {
    const row = card.querySelector("label.ask"), box = row?.querySelector("input");
    if (!box) return;
    const pick = (on) => { if (box.checked !== on) { box.checked = on; box.dispatchEvent(new Event("change", { bubbles: true })); } show(); };
    const yes = h("button.b", { type: "button", onclick: () => pick(true) }, choice?.yes || t("gYes")), no = h("button.b", { type: "button", onclick: () => pick(false) }, choice?.no || t("gNo"));
    const show = () => { yes.setAttribute("aria-pressed", String(box.checked)); no.setAttribute("aria-pressed", String(!box.checked)); };
    show();
    row.hidden = true;
    row.after(h("div.asks", { role: "group" }, h("strong", null, choice?.question || row.textContent.trim() + "?"), h("div.row", null, choice ? [no, yes, choice.more] : [yes, no])));
  }
  function go(n) {
    steps[at.step].gone?.();
    at.step = Math.max(0, Math.min(steps.length - 1, n));
    const s = steps[at.step], last = at.step === steps.length - 1;
    [...list.children].forEach((li, i) => {
      li.className = i < at.step ? "done" : i === at.step ? "now" : "";
      li.firstChild.firstChild.textContent = i < at.step ? "✓" : String(i + 1);
      if (i === at.step) li.firstChild.setAttribute("aria-current", "step"); else li.firstChild.removeAttribute("aria-current");
      steps[i].box.hidden = i !== at.step;
    });
    title.textContent = s.title || s.name;
    text.textContent = s.text || "";
    text.hidden = !s.text;
    back.hidden = !at.step;
    later.hidden = last;
    next.textContent = t(last ? "gGo" : "gNext");
    s.shown?.();
    if (title.isConnected) { title.focus({ preventScroll: true }); scrollTo(0, 0); }
  }
  setTimeout(() => go(at.step));
  return h("section.panel.guide", { "aria-label": t("gT") }, list, h("div.gstep", null, title, text, place, note, h("div.gfoot", null, later, h("span"), back, next)));
}
