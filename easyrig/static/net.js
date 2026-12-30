// A net led by this station: the stations check in and are called one after the other, round by round. The server keeps it, see net.py.

/** need: what the page brings along. swap: the buttons QSO and NET. */
export function netPanel(need) {
  const { h, t, api, fail, field, icon, inLog, logId, picker, swap, live } = need;
  const box = h("section.panel.tight.net"), note = h("p.note", { role: "status" });
  let net = null, names = [], asked = 0;
  const say = (text, bad) => { note.className = "note " + (bad ? "error" : "good"); note.textContent = text; };
  const take = (got) => { net = got.net; names = got.names; show(); };
  const step = async (action, data = {}) => {
    try { take(await api("POST", "net/" + action, data)); note.textContent = ""; return true; } catch (err) { say(fail(err.message), true); return false; }
  };
  const button = (text, onclick, look = "") => h("button.b" + look, { type: "button", onclick }, text);
  const row = (id) => net.rows.find((r) => r.id === id);

  // -- before it begins
  const name = h("input.i", { maxlength: 40, required: true, autocomplete: "off", list: "netnames" }), list = h("datalist", { id: "netnames" });
  const begin = h("div.stack.close", null, h("p", null, t("netN")), h("form.netstart", { onsubmit: async (e) => { e.preventDefault(); if (await step("start", { name: name.value, log: logId() })) call.focus(); } },
    field(t("netName"), name), list, h("button.b.main", { type: "submit" }, t("netStart"))));

  // -- checking in
  const input = (attrs) => h("input.i", { autocomplete: "off", spellcheck: "false", maxlength: 60, ...attrs });
  const call = input({ required: true, maxlength: 20, autocapitalize: "characters" }), f = { name: input(), qth: input(), sent: input({ maxlength: 6, value: "59" }), rcvd: input({ maxlength: 6, value: "59" }), comment: input({ maxlength: 160 }) };
  const typed = () => call.value.trim().toUpperCase(), own = new Set();
  for (const key of ["name", "qth"]) f[key].addEventListener("input", () => own.add(key));
  /** What the log and the callbooks know about a station. */
  const ask = async (who) => {
    const got = (await api("GET", inLog("call?call=" + encodeURIComponent(who))).catch(() => ({}))).known || {};
    if ((got.name && got.qth) || !/\d[A-Z]{1,5}(\/|$)/.test(who)) return got;
    const more = (await api("GET", "lookup?call=" + encodeURIComponent(who)).catch(() => ({}))).found || {};
    return Object.fromEntries(["name", "qth", "locator"].map((k) => [k, got[k] || more[k] || ""]));
  };
  let timer = 0;
  call.addEventListener("input", () => {
    const mine = ++asked, who = typed();
    clearTimeout(timer);
    for (const key of ["name", "qth"]) if (!own.has(key)) f[key].value = "";
    if (who.length > 2) timer = setTimeout(async () => {
      const got = await ask(who);
      if (mine === asked) for (const key of ["name", "qth"]) if (!own.has(key) && got[key]) f[key].value = got[key];
    }, 300);
  });
  const checkIn = h("form.netin.log", { onsubmit: async (e) => {
    e.preventDefault();
    const who = typed();
    asked++;
    clearTimeout(timer);
    if (!await step("in", { call: who, ...Object.fromEntries(Object.entries(f).map(([k, i]) => [k, i.value])) })) { call.select(); return; }
    call.value = f.name.value = f.qth.value = f.comment.value = "";
    f.sent.value = f.rcvd.value = "59";
    own.clear();
    call.focus();
    const now = net.rows.find((r) => r.call === who);
    if (now && !(now.name && now.qth && now.locator)) { // quicker than the callbook
      const got = await ask(who);
      if (net && row(now.id) && Object.values(got).some(Boolean)) step("edit", { ...got, id: now.id, fill: true });
    }
  } }, field(t("netIn"), call), field(t("name"), f.name), field(t("place"), f.qth), field("RST " + t("sentL"), f.sent), field("RST " + t("rcvdL"), f.rcvd), field(t("comment"), f.comment), h("button.b.main", { type: "submit" }, t("netGo")));

  // -- who is on
  const title = h("div.netwho"), then = h("p"), later = button(t("netLater"), () => step("later", { id: net.at })), done = button(t("netDone"), () => step("done", { id: net.at }), ".main.netdone");
  const now = h("div.netnow", null, h("div", null, h("p", null, t("netNow")), title, then), h("div.row", null, later, done));

  // -- the list
  const head = h("tr"), rows = h("tbody"), none = h("p", null, t("netWait")), table = h("div.scroll", null, h("table.short", null, h("thead", null, head), rows));
  const arrow = (up, r, off) => h("button.icon", { type: "button", disabled: off, title: t(up ? "netUp" : "netDown"), "aria-label": `${t(up ? "netUp" : "netDown")}: ${r.call}`, onclick: () => step("move", { id: r.id, up }) }, up ? "▲" : "▼");
  const state = (r, n) => {
    if (r.done.includes(n)) return h("td.yes", null, "✓");
    if (n < net.round) return h("td", null, n < r.since ? "" : "–");
    if (r.gone) return h("td", null, t("netGone"));
    if (r.id === net.at) return h("td.turn", null, t("netTurn"));
    return h("td.put", null, r.later ? t("netLater").toLowerCase() : "");
  };

  // -- the end
  const finish = () => {
    const close = async (keep) => {
      try {
        const got = await api("POST", "net/end", { keep });
        dialog.close();
        take(got);
        if (keep) say(`${t("netSaved")} ${got.logged}`);
      } catch (err) { bad.textContent = fail(err.message); }
    };
    const bad = h("p.error.note", { role: "alert" });
    const dialog = h("dialog.panel", { "aria-label": t("netEnd"), onclose: () => dialog.remove() }, h("div.stack.close", null, h("h2", null, `${t("netEnd")}: ${net.name}`), h("p", null, `${t("netSt")}: ${net.rows.length}. ${t("netEndN")}`), bad,
      h("div.row", null, net.rows.length > 0 && button(t("netSave"), () => close(true), ".main"), button(t("netDrop"), () => (!net.rows.length || confirm(t("netDropN"))) && close(false), ".halt"), button(t("cancel"), () => dialog.close()))));
    document.body.append(dialog);
    dialog.showModal();
  };
  const edit = (r) => {
    const text = (key, most = 60) => input({ value: r[key], maxlength: most });
    const e_ = { call: text("call", 20), name: text("name"), qth: text("qth"), locator: text("locator", 8), sent: text("sent", 6), rcvd: text("rcvd", 6), comment: text("comment", 160) }, bad = h("p.error.note", { role: "alert" });
    const dialog = h("dialog.panel", { "aria-label": t("edit"), onclose: () => dialog.remove() }, h("form.stack.close.log", { onsubmit: async (e) => {
      e.preventDefault();
      try { take(await api("POST", "net/edit", { id: r.id, ...Object.fromEntries(Object.entries(e_).map(([k, i]) => [k, i.value])) })); dialog.close(); } catch (err) { bad.textContent = fail(err.message); }
    } }, h("h2", null, `${t("edit")}: ${r.call}`), h("div.entry.first", null, field(t("callsign"), e_.call), field(t("name"), e_.name), field(t("place"), e_.qth), field("Locator", e_.locator), field("RST " + t("sentL"), e_.sent), field("RST " + t("rcvdL"), e_.rcvd)),
    field(t("comment"), e_.comment), bad, h("div.row", null, h("button.b.main", { type: "submit" }, t("save")), button(t("cancel"), () => dialog.close()),
      button(t("del"), async () => { if (confirm(`${r.call}\n${t("netDelN")}`) && await step("drop", { id: r.id })) dialog.close(); }, ".halt"))));
    document.body.append(dialog);
    dialog.showModal();
  };

  const info = h("div.row.netinfo"), time = h("strong");
  const again = button(t("netNext"), () => step("round")), ends = h("div.row", null, again, button(t("netEnd"), finish, ".halt"));
  const fact = (label, value) => h("span", null, label + " ", typeof value === "object" ? value : h("strong", null, String(value)));
  function show() {
    const on = !!net;
    begin.hidden = on;
    ends.hidden = now.hidden = checkIn.hidden = !on;
    list.replaceChildren(...names.map((value) => h("option", { value })));
    if (!on && !name.value) name.value = names[0] || "";
    info.replaceChildren(...(on ? [fact("Net", net.name), fact(t("netRound"), net.round), fact(t("netSt"), net.rows.length), fact(t("netTime"), time)] : [picker()].filter(Boolean)));
    table.hidden = !on || !net.rows.length;
    none.hidden = !on || net.rows.length > 0;
    if (!on) return;
    const r = row(net.at), next = row(net.then), left = net.rows.some((x) => !x.gone);
    title.replaceChildren(...(r ? [h("strong", null, r.call), h("span", null, r.name), h("span.quiet", null, [r.qth, r.locator].filter(Boolean).join(", "))] : [h("span", null, left ? t("netAll") : t("netWait"))]));
    then.textContent = r ? (next ? `${t("netThen")}: ${next.call} ${next.name}` : t("netLast")) : "\u00a0";
    done.hidden = !r;
    later.hidden = !r || !next;
    again.disabled = !left;
    again.classList.toggle("main", !r && left);
    const from = Math.max(1, net.round - 3), rounds = Array.from({ length: net.round - from + 1 }, (_, i) => from + i);
    head.replaceChildren(...["", t("callsign"), t("name"), t("place"), t("sent"), t("rcvd"), ...rounds.map((n) => `${t("netRound")} ${n}`), t("comment"), ""].map((x) => h("th", { scope: "col" }, x)));
    rows.replaceChildren(...net.rows.map((x, i) => h("tr" + (x.id === net.at ? ".on" : x.gone ? ".gone" : ""), null, h("td", null, i + 1), h("th", { scope: "row" }, h("button.netcall", { type: "button", title: t("netPick"), onclick: () => step("pick", { id: x.id }) }, x.call)),
      h("td", null, x.name), h("td", null, x.qth), h("td", null, x.sent), h("td", null, x.rcvd), rounds.map((n) => state(x, n)), h("td", null, x.comment),
      h("td", null, h("div.tools", null, arrow(true, x, i === 0), arrow(false, x, i === net.rows.length - 1), icon("edit", `${t("edit")}: ${x.call}`, () => edit(x)), !x.gone && icon("leave", `${t("netOut")}: ${x.call}`, () => step("gone", { id: x.id })))))));
  }
  live(() => { if (net) { const m = Math.max(0, Math.floor((Date.now() / 1000 - net.began) / 60)); time.textContent = `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`; } });
  box.append(h("div.row.apart", null, swap, info, ends), begin, now, checkIn, note, none, table);
  show();
  api("GET", "net").then(take).catch(() => {});
  return box;
}
