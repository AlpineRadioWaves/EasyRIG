// The texts on F1 to F8, the same way for CW and RTTY: blanks from the form for the log, and the window to change them.

/** Fills the blanks. What is missing there cannot be sent: miss(what) is told and null returned. */
export function fill(ctx, text, miss) {
  const { t, me, draft } = ctx;
  const form = document.querySelector("form.log"), read = (key) => (draft()[key] || form?.querySelector(`[data-key=${key}]`)?.value || "").trim();
  const known = { MYCALL: ctx.mine(), MYNAME: me.station.name, MYQTH: me.station.qth, MYLOC: me.station.locator, CALL: read("call"), NAME: read("name"), RST: read("rst_sent") || "599" };
  let missing = "";
  const done = text.replace(/\{([A-Z]+)\}/g, (all, key) => { if (!(key in known)) return all; if (!known[key]) missing ||= key; return known[key] || ""; });
  if (missing) { miss(` ${{ CALL: t("callsign"), NAME: t("name"), MYCALL: t("callsign"), MYNAME: t("name"), MYQTH: t("place"), MYLOC: "Locator" }[missing]} (${t(missing.startsWith("MY") ? "myStation" : "log")})`); return null; }
  return done;
}

/** where: path of the interface, set: what the user has (is changed), usual and nameOf(n): what counts without an own text. */
export function edit(ctx, { where, set, usual, nameOf, hint, done }) {
  const { h, t, api, fail } = ctx;
  const rows = usual.map((text, n) => [h("input.i", { maxlength: 14, value: set.texts[n]?.name || "", placeholder: nameOf(n), "aria-label": `F${n + 1} ${t("name")}` }), h("input.i", { maxlength: 200, value: set.texts[n]?.text || "", placeholder: text, spellcheck: "false", autocapitalize: "characters", "aria-label": `F${n + 1} Text` })]);
  const bad = h("p.error.note", { role: "alert" });
  const box = h("dialog.panel.cwedit", { "aria-label": t("cwTexts"), onclose: () => box.remove() }, h("form.stack.close", { onsubmit: async (e) => {
    e.preventDefault();
    const texts = rows.map(([name, text]) => ({ name: name.value.trim(), text: text.value.trim().replace(/\{\w+\}/g, (x) => x.toUpperCase()) }));
    try { const { texts: kept } = await api("PUT", where, { ...set, texts }); set.texts = kept; done(); box.close(); } catch (err) { bad.textContent = fail(err.message); }
  } }, h("h2", null, t("cwTexts")), h("div.cwrows", null, rows.map(([name, text], n) => [h("strong", null, "F" + (n + 1)), name, text])),
  h("p", null, t("cwTextN")), h("p.quiet", null, "{MYCALL} {MYNAME} {MYQTH} {MYLOC} {CALL} {NAME} {RST}"), hint && h("p", null, hint), bad,
  h("div.row", null, h("button.b.main", { type: "submit" }, t("save")), h("button.b", { type: "button", onclick: () => box.close() }, t("cancel")))));
  document.body.append(box);
  box.showModal();
}
