// The page AWARDS: what the logbook is worth. Everything is counted by awards.py.

const CONTINENT = { EU: "150", NA: "003", SA: "005", AF: "002", AS: "142", OC: "009" };
const STEP = 60;

export function awardsPage(ctx) {
  const { h, t, api, fail, store, lang, options, field, inLog, countryName, flag, qsoLine, logPicker, toLog } = ctx;
  const many = (n) => n.toLocaleString(lang), regions = new Intl.DisplayNames([lang], { type: "region" });
  const list = h("section.panel.awlist", { "aria-label": "Awards" }), head = h("section.panel.stack"), table = h("table.awtable"), keys = h("div.row.awkeys"), more = h("button.b.small", { type: "button", hidden: true, onclick: () => { shown += STEP * 4; rows(); } }, t("piMore"));
  const none = h("p"), lacks = h("p"), error = h("p.error.note", { role: "alert" }), hint = h("div.alarm.awhint", { hidden: true });
  let all = null, now = null, shown = STEP, turn = 0, id = store.get("award", "dxcc");
  const pick = (key, name, pairs) => { const s = h("select.i", { onchange: () => { store.set("aw." + key, s.value); shown = STEP; if (key === "show") rows(); else load(); } }, options(pairs, store.get("aw." + key, pairs[0][0]))); return [s, field(name, s)]; };
  const [band, bandField] = pick("band", t("band"), [["", t("all")]]), [mode, modeField] = pick("mode", "Mode", [["", t("all")], ["CW", "CW"], ["PH", t("phone")], ["DG", t("awDigi")]]);
  const [show, showField] = pick("show", t("awShow"), [["", t("all")], ["work", t("awWork")], ["open", t("awOpen")], ["miss", t("awMiss")]]);
  const [by, byField] = pick("by", t("awBy"), [["both", t("awBoth")], ["lotw", "LoTW"], ["card", t("awCard")], ["eqsl", "eQSL"], ["qrz", "QRZ.com"], ["any", t("awAny")]]);
  const query = (extra) => inLog("awards" + extra) + "&" + new URLSearchParams({ mode: mode.value, by: by.value, band: band.value });

  const nameOf = (row) => {
    if (id === "wac") return regions.of(CONTINENT[row.key]);
    if (row.code) return countryName(row);
    const [number, slot] = row.key.split(" ");
    if (id === "rover") return `${number} ${slot}`;
    return ["dxcc", "wae"].includes(id) ? row.name || row.key : [row.key, row.name !== row.key && row.name].filter(Boolean).join("  ");
  };
  const best = (row) => { const c = Object.values(row.cells); return !c.length ? "" : c.some(([, ok]) => ok) ? "c" : "w"; };

  const group = (key) => (key === "int" ? "International" : key === "sat" ? t("awSat") : key === "ota" ? "xOTA" : countryName({ code: key }));
  const drawList = () => {
    const groups = [...new Set(all.awards.map((a) => a.group))];
    list.replaceChildren(...groups.map((key) => {
      const mine = all.awards.filter((a) => a.group === key), wanted = store.get("awfold." + key, ["int", "ota"].includes(key) ? "1" : "") === "1" || mine.some((a) => a.id === id);
      const box = h("details", { open: wanted }, h("summary", { onclick: () => store.set("awfold." + key, box.open ? "" : "1") }, key.length === 2 && flag(key.toLowerCase()), group(key)),
        ...mine.map((a) => h("button", { type: "button", "aria-current": a.id === id ? "true" : null, onclick: () => { id = a.id; shown = STEP; store.set("award", id); load(); } }, h("span", null, a.name), h("span.quiet", null, a.total && a.total < 200 ? `${many(a.worked)} / ${many(a.total)}` : many(a.worked)))));
      return box;
    }));
  };
  const drawHead = () => {
    const share = (n) => (now.total ? Math.min(100, n / now.total * 100) + "%" : "0"), good = h("i.good"), rest = h("i.rest"), big = (name, n, extra) => h("div", null, h("span.quiet", null, name), h("strong", null, many(n), extra));
    good.style.width = share(now.confirmed);
    rest.style.width = share(Math.max(0, Math.min(now.total, now.worked) - now.confirmed));
    head.replaceChildren(h("div.row.apart", null, h("h1", null, now.name), logPicker()), h("div.awsums", null,
      big(id === "rover" ? `${t("awWork")} (${t("awPts")})` : t("awWork"), now.worked, now.total > 0 && h("small", null, ` ${t("awOf")} ${many(now.total)}`)), big(t("awConf"), now.confirmed), big(t("awOpen"), Math.max(0, now.worked - now.confirmed))),
      now.total > 0 && h("div.awbar", { role: "img", "aria-label": `${now.confirmed} / ${now.worked} / ${now.total}` }, good, rest));
  };
  const rows = () => {
    const wanted = now.rows.filter((r) => { const b = best(r); return !show.value || (show.value === "work" ? b : show.value === "open" ? b === "w" : !b); });
    // What was worked comes first; what is still missing after it.
    const sorted = wanted.map((r) => [r, nameOf(r)]).sort(([a, x], [b, y]) => !best(a) - !best(b) || (["waz", "itu"].includes(id) ? a.key - b.key : x.localeCompare(y, lang, { numeric: true })));
    const bands = now.bands;
    table.replaceChildren(h("thead", null, h("tr", null, h("th", { scope: "col" }, sorted.length ? `${t("band")} (m)` : ""), bands.map((b) => h("th", { scope: "col", title: b }, b.replace(/ m$/, ""))))),
      h("tbody", null, sorted.slice(0, shown).map(([r, name]) => h("tr" + (best(r) ? "" : ".miss"), null, h("th", { scope: "row" }, r.flag && flag(r.flag), name, r.gone && h("span.quiet", null, ` (${t("awGone")})`), r.points && h("span.quiet", null, ` ${r.points} ${t("awPts")}`)),
        !best(r) ? h("td", { colspan: Math.max(1, bands.length) }, t("awMiss")) : bands.map((b) => {
          const cell = r.cells[b];
          return h("td", null, cell ? h("button.awcell" + (cell[1] ? ".c" : ".w"), { type: "button", title: `${name}, ${b}: ${cell[0]} QSO, ${t("awConf")} ${cell[1]}`, onclick: () => details(name, r.key, b) }, cell[1] ? "✓" : "●") : h("span.quiet", null, "–"));
        })))));
    more.hidden = sorted.length <= shown;
    none.hidden = !!sorted.length;
    none.textContent = t("awNone");
    keys.hidden = !bands.length;
  };
  keys.append(h("span", null, h("i.awcell.c", null, "✓"), t("awConf")), h("span", null, h("i.awcell.w", null, "●"), t("awOpen")), h("span", null, t("awClick")));

  /** The QSOs behind a field, to look at and to correct. */
  const details = async (name, key, slot) => {
    const body = h("tbody"), note = h("p", { role: "status" });
    const fill = async () => {
      try {
        const got = await api("GET", inLog(`awards/${id}/qsos`) + "&" + new URLSearchParams({ mode: mode.value, band: slot || band.value, ...(key !== null && { key }) }));
        note.textContent = `${many(got.total)} ${t("count")}`;
        body.replaceChildren(...got.rows.map((q) => qsoLine(q, () => { fill(); load(); })));
      } catch (err) { note.textContent = fail(err.message); }
    };
    const box = h("dialog.panel", { "aria-label": name, onclose: () => box.remove() }, h("div.stack.close", null, h("div.row.apart", null, h("h2", null, [now.name, name, slot].filter(Boolean).join(", ")), h("button.icon", { type: "button", title: t("wlClose"), "aria-label": t("wlClose"), onclick: () => box.close() }, "✕")), note,
      h("div.scroll", null, h("table.short", null, h("thead", null, h("tr", null, [t("time"), t("callsign"), "kHz", "Mode", t("ctry"), "Locator", t("awFor"), t("awConf"), ""].map((x) => h("th", { scope: "col" }, x)))), body))));
    document.body.append(box);
    box.showModal();
    fill();
  };

  const load = async () => {
    const mine = ++turn;
    try {
      const [a, b] = await Promise.all([api("GET", query("")), api("GET", query("/" + id))]);
      if (mine !== turn) return; // a newer choice is on its way
      [all, now] = [a, b];
      error.textContent = "";
      const old = store.get("aw.band", "");
      band.replaceChildren(...options([["", t("all")], ...[...new Set([...(band.value ? [band.value] : []), ...(band.value ? [...band.options].map((o) => o.value).filter(Boolean) : []), ...all.bands])].map((x) => [x, x])], old));
      drawList();
      drawHead();
      rows();
      lacks.replaceChildren(...(now.unknown ? [`${t("awLack")} ${many(now.unknown)} `, h("button.link", { type: "button", onclick: () => details(t("awLack"), null, "") }, t("show"))] : []));
      hint.hidden = !all.qsos || all.proven > 0 || store.get("aw.hint", "") === "off";
    } catch (err) { if (mine === turn) error.textContent = fail(err.message); }
  };
  hint.append(h("p", null, t("awHint")), h("button.b", { type: "button", onclick: toLog }, t("lgFiles")),
    h("button.icon", { type: "button", title: t("awHide"), "aria-label": t("awHide"), onclick: () => { store.set("aw.hint", "off"); hint.hidden = true; } }, "✕")); // whoever looks after confirmations elsewhere does not need it
  load();
  return h("div.aw", null, list, h("div.stack", null, head, hint, h("section.panel.stack", null, h("div.fields", null, bandField, modeField, showField, byField), error, h("div.scroll", null, table), none, more, keys, lacks, h("p.quiet", null, t("awRule")))));
}
