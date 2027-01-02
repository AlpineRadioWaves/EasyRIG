// The page Winlink: folders, list, message, connection, and the windows for writing, address book and position.
// app.js hands over its helpers, so that this file has no state of its own except for what is open.

import { worldMap, wheelKey, mapX, mapY } from "/static/map.js";

const FIXED = ["in", "out", "sent", "drafts", "archive", "trash"], FILTERS = ["today", "files", "urgent"];
const DRAW = {
  in: "M3 13l3-8h12l3 8v6H3zM3 13h5l1.500 3h5l1.500-3h5", out: "M6 9l-3 5v5h18v-5l-3-5M3 14h5l1.500 2.500h5L16 14h5M12 12V3M8.500 6.500L12 3l3.500 3.500", sent: "M3 11l18-8-7 18-3-7z",
  drafts: "M6 3h9l4 4v14H6zM9 12h7M9 16h7", archive: "M3 5h18v4H3zM5 9v11h14V9M10 13h4", trash: "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14", folder: "M3 6h6l2 2h10v11H3z",
  files: "M20 11l-8 8a5 5 0 0 1-7-7l8-8a3.500 3.500 0 0 1 5 5l-8 8a2 2 0 0 1-3-3l7-7", urgent: "M12 3l10 18H2zM12 10v5M12 18v.5", today: "M4 6h16v15H4zM4 10h16M8 3v4M16 3v4",
  write: "M4 20h16M14 4l4 4L9 17l-5 1 1-5z", re: "M10 6L4 12l6 6M4 12h10a6 6 0 0 1 6 6", all: "M11 6l-6 6 6 6M7 6l-6 6 6 6M5 12h10a6 6 0 0 1 6 6", fw: "M14 6l6 6-6 6M20 12H10a6 6 0 0 0-6 6",
  form: "M5 3h14v18H5zM8 7h8M8 11h3v3H8zM14 12h2M8 17h8", pos: "M12 21s7-6 7-11a7 7 0 1 0-14 0c0 5 7 11 7 11zM12 8v4", book: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-5 4-7 8-7s8 2 8 7", mail: "M3 6h18v13H3zM3 7l9 7 9-7", plus: "M12 5v14M5 12h14", del: "M5 5l14 14M19 5L5 19",
};
const BIG = 60000, WIDE = 800; // pictures above that many bytes are made smaller, to at most so many pixels
const LIMIT = 120000;

/** A file as base64. */
const coded = (file) => new Promise((done, bad) => { const r = new FileReader(); r.onload = () => done(r.result.slice(r.result.indexOf(",") + 1)); r.onerror = () => bad(new Error("other")); r.readAsDataURL(file); });
const RADIO = ["varahf", "varafm", "ardop", "pactor", "packet"]; // these transmit
const CENTRE = "Center Freq. kHz", DIAL = "Dial Freq. kHz", dialOf = (modem, khz) => (["varahf", "ardop", "pactor"].includes(modem) ? Math.round(khz * 1000 - 1500) / 1000 : 0); // the middle of the tones, see pactor.py and vara.py

export function winlinkPage(ctx) {
  const { h, g, t, api, fail, field, options, press, store, winlink, live, slim, side, rearKnob, openSettings, tx, rig, rotor, command } = ctx, lang = ctx.lang();
  const open = winlinkPage.open ||= { box: "in", mid: "", search: "" };
  const draw = (kind, size = 18) => g("svg", { viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, g("path", { d: DRAW[kind] }));
  const tool = (kind, label, onclick) => h("button.b.small.tool", { type: "button", title: label, "aria-label": label, onclick }, draw(kind));
  const midnight = () => Math.floor(new Date().setHours(0, 0, 0, 0) / 1000);
  const bytes = (n) => (n < 1000 ? `${n} B` : `${(n / 1000).toLocaleString(lang, { maximumFractionDigits: n < 100000 ? 1 : 0 })} kB`);
  const day = (time) => {
    const d = new Date(time * 1000), ago = (midnight() - time) / 86400;
    if (ago <= 0) return d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
    return ago <= 1 ? t("wlYest") : d.toLocaleDateString(lang, { day: "2-digit", month: "2-digit", ...(ago > 300 ? { year: "2-digit" } : {}) });
  };
  const send = (action, data = {}) => api("POST", "winlink/" + action, { profile: info.profile, ...data }); // the server refuses if another page has changed the profile

  let info = { profiles: [], folders: [], contacts: [], modems: [], counts: {}, call: "", locator: "" }, rows = [], message = null, seen = -1, busy = false;
  const note = h("p.error.note", { role: "status" });
  const tell = (err) => { note.textContent = err ? fail(err.message) : ""; };
  const act = async (work) => { try { tell(); await work(); } catch (err) { tell(err); } };
  const nameOf = (box) => info.folders.find((f) => f.id === box)?.name || t("bx_" + box);

  // -- folders and list
  const boxes = h("nav.wlboxes", { "aria-label": t("wlBox") }), list = h("div.wllist", { role: "listbox", "aria-label": t("wlMsgs") }), read = h("article.wlread", { tabindex: -1 });
  const search = h("input.i", { type: "search", placeholder: t("wlSearch"), "aria-label": t("wlSearch"), value: open.search });
  let timer = 0;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { open.search = search.value; load(); }, 250); });

  // -- profiles: each one has its own mailbox
  const profiles = h("div.wlprofiles", { role: "group", "aria-label": t("wlProfs") });
  const showProfiles = () => profiles.replaceChildren(...info.profiles.map((p) => h("button.b.small", { type: "button", "aria-pressed": String(p.active), disabled: running() && !p.active, onclick: () => p.active || act(async () => { await send("profile", { id: p.id }); await load(); }) },
    h("strong", null, p.call || "–"), p.name && h("span", null, p.name), p.unread ? h("b", { title: t("bx_in") }, String(p.unread)) : null)), tool("plus", t("wlProfNew"), openSettings));

  const showBoxes = () => {
    const button = (box, kind, name, badge) => h("button", { type: "button", "aria-current": box === open.box ? "page" : null, onclick: () => { open.box = box; open.mid = ""; message = null; showBoxes(); showMessage(); load(); } },
      draw(kind), h("span", null, name), badge ? h("b", null, String(badge)) : null);
    const count = (box) => info.counts[box] || [0, 0];
    boxes.replaceChildren(h("div.cap", null, t("wlBox")),
      ...FIXED.map((b) => button(b, b, t("bx_" + b), b === "out" || b === "drafts" ? count(b)[0] : b === "trash" ? 0 : count(b)[1])),
      h("div.cap", null, t("wlFolders"), h("button.icon", { type: "button", title: t("wlAdd"), "aria-label": t("wlAdd"), onclick: addFolder }, draw("plus", 15))),
      ...info.folders.map((f) => button(f.id, "folder", f.name, count(f.id)[1])),
      h("div.cap", null, t("wlQuick")), ...FILTERS.map((f) => button(f, f, t("bx_" + f), count(f)[0])));
  };
  const showList = () => {
    const focused = list.contains(document.activeElement) && document.activeElement.dataset.mid;
    const outward = ["out", "sent", "drafts"];
    list.replaceChildren(...rows.map((r) => h("button.wlrow" + (r.unread ? ".unread" : ""), { type: "button", role: "option", "aria-selected": String(r.mid === open.mid), "data-mid": r.mid, onclick: () => pick(r) },
      h("span", null, h("strong", null, outward.includes(r.box) ? `${t("wlTo")}: ${r.to.join(", ") || "–"}` : r.from), h("time", null, day(r.time))),
      h("span.subject", null, r.level !== "R" ? h("em", { title: t("lv_" + r.level) }, draw("urgent", 14)) : null, r.files ? draw("files", 14) : null, h("span", null, r.subject || t("wlNoSubj"))),
      h("span.preview", null, r.preview))));
    if (focused) list.querySelector(`[data-mid="${focused}"]`)?.focus();
    if (!rows.length) list.append(h("p.empty", null, t("wlNone")));
    if (open.box === "trash" && rows.length) list.append(h("div.empty", null, h("button.b.small", { type: "button", onclick: () => confirm(t("wlEmptyQ")) && act(() => send("move", { items: rows.map(({ box, mid }) => ({ box, mid })), to: null })) }, t("wlEmpty"))));
    const own = info.folders.find((f) => f.id === open.box);
    if (own) list.append(h("div.empty", null, h("button.b.small", { type: "button", onclick: () => confirm(t("wlDropQ")) && act(async () => { open.box = "in"; await send("drop", { id: own.id }); }) }, t("wlDrop"))));
  };
  list.addEventListener("keydown", (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key], at = rows.findIndex((r) => r.mid === (e.target.dataset?.mid || open.mid));
    if (e.key === "Delete" && message) { e.preventDefault(); remove(); }
    if (!step || !rows[at + step]) return;
    e.preventDefault();
    pick(rows[at + step]).then(() => list.querySelector(`[data-mid="${rows[at + step].mid}"]`)?.focus());
  });

  const load = async () => {
    const box = open.box;
    try {
      const [all, found] = await Promise.all([api("GET", `winlink?since=${midnight()}`), api("GET", `winlink/${box}?since=${midnight()}&q=${encodeURIComponent(open.search)}`)]);
      if (box !== open.box || !list.isConnected) return;
      const other = info.profile && info.profile !== all.profile;
      info = all;
      if (other) { // changed here or on another page: nothing of the other one may stay on the screen
        Object.assign(open, { box: "in", mid: "", search: "" });
        search.value = "";
        message = null;
        rows = [];
        showProfiles();
        showBoxes();
        showList();
        showMessage();
        return load();
      }
      rows = found.rows;
      showProfiles();
      if (message && !rows.some((r) => r.mid === message.mid)) { message = null; open.mid = ""; }
      showBoxes();
      showList();
      if (!message) showMessage();
      showModems();
      ctx.update();
      const back = ctx.unfinished();
      if (back) compose({ ...back, profile: info.profiles.some((p) => p.id === back.profile) ? back.profile : info.profile, back: true });
    } catch (err) {
      if (err.message === "invalid" && !FIXED.includes(box)) { open.box = "in"; load(); } else tell(err);
    }
  };
  const pick = async (r) => {
    await act(async () => {
      message = await api("GET", `winlink/${r.box}/${r.mid}`);
      open.mid = r.mid;
      showList();
      showMessage();
      if (read.offsetTop > list.offsetTop + 10) read.scrollIntoView({ block: "nearest", behavior: "smooth" }); // one below the other on a phone
      if (r.unread) await send("mark", { box: r.box, mid: r.mid, unread: false });
    });
  };

  // -- one message
  const move = (to) => act(async () => {
    const at = rows.findIndex((r) => r.mid === message.mid), next = rows[at + 1] || rows[at - 1], { box, mid } = message;
    await send("move", { items: [{ box, mid }], to });
    message = null;
    open.mid = "";
    rows = rows.filter((r) => r.mid !== mid);
    if (next && innerWidth > 900) await pick(next); else showMessage();
  });
  const remove = () => { if (!message) return; if (message.box !== "trash") move("trash"); else if (confirm(t("wlDelQ"))) move(null); };
  /** Addresses in the text become links; everything stays text. */
  const linked = (text) => text.split(/(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)])/).map((part, i) => (i % 2 ? h("a", { href: part, target: "_blank", rel: "noopener noreferrer" }, part) : part));
  const showMessage = () => {
    const m = message, tools = [[reply, false], [replyAll, false], [forward, false], [archive, false], [trash, false], [unread, false], [target, false]];
    for (const [b] of tools) b.disabled = !m;
    if (m && ["drafts", "out"].includes(m.box)) for (const b of [reply, replyAll, archive, unread]) b.disabled = true;
    target.replaceChildren(...options([["", t("wlMove")], ...["in", "archive", ...info.folders.map((f) => f.id)].filter((b) => b !== m?.box).map((b) => [b, nameOf(b)])], ""));
    if (!m) { read.replaceChildren(h("p.empty", null, rows.length ? t("wlPick") : "")); return; }
    const known = info.contacts.some((c) => c.address.toLowerCase() === m.from.toLowerCase());
    read.replaceChildren(h("header", null, h("h2", null, m.level !== "R" && h("em", null, draw("urgent"), t("lv_" + m.level)), m.subject || t("wlNoSubj")),
      h("div.quiet", null, `${t("wlFrom")} `, h("strong", null, m.from), ` ${t("wlToL")} ${m.to.join(", ") || "–"}${m.cc.length ? `, Cc ${m.cc.join(", ")}` : ""}`),
      h("div.quiet", null, `${new Date(m.time * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" })}, ${bytes(m.size)}`,
        !known && !["out", "sent", "drafts"].includes(m.box) && h("button.link", { type: "button", onclick: () => book({ name: "", address: m.from }) }, t("wlKeep")))),
      ["drafts", "out"].includes(m.box) && h("div", null, h("button.b.small", { type: "button", onclick: () => act(() => edit(m)) }, draw("write", 15), t("edit"))) || "",
      m.form ? h("div.row", null, m.form.page && h("button.b.small", { type: "button", onclick: () => showForm(m) }, draw("form", 15), t("foShow")), m.form.reply && h("button.b.small", { type: "button", onclick: () => fillForm({ box: m.box, mid: m.mid, reply: "" }, { to: m.from, subject: again("Re", m.subject) }) }, draw("re", 15), t("foReply"))) : "",
      h("div.text", null, linked(m.text)),
      m.form?.values.length ? h("div.stack.close", null, h("p", null, t("foMiss")), h("div.scroll", null, h("table.short", null, h("tbody", null, m.form.values.map(([k, v]) => h("tr", null, h("th", { scope: "row" }, k), h("td", null, v))))))) : "",
      m.files.length ? h("div.files", null, h("strong", null, t("wlFiles")), m.files.map((f, i) => h("a.b.small", { href: `/api/winlink/${m.box}/${m.mid}/${i}`, download: f.name }, draw("files", 15), `${f.name} (${bytes(f.size)})`))) : "");
    read.scrollTop = 0;
  };

  // -- writing
  const quote = (m) => `\n\n${m.from}, ${new Date(m.time * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" })}:\n${m.text.trimEnd().split("\n").map((l) => (">" + (l.startsWith(">") ? "" : " ") + l).trimEnd()).join("\n")}\n`;
  const again = (prefix, subject) => (new RegExp(`^${prefix}:`, "i").test(subject) ? subject : `${prefix}: ${subject}`);
  const kept = (m) => m.files.map((f, index) => ({ ...f, from: { box: m.box, mid: m.mid, index } }));
  const answer = (everybody) => {
    const m = message, me = info.call.toLowerCase(), rest = everybody ? [...m.to, ...m.cc].filter((a) => a.toLowerCase() !== me && a.toLowerCase() !== m.from.toLowerCase()) : [];
    compose({ to: (m.box === "sent" ? m.to : [m.from]).join(", "), cc: rest.join(", "), subject: again("Re", m.subject), text: quote(m) });
  };
  const edit = async (m) => {
    if (m.box === "out") { await send("move", { items: [{ box: "out", mid: m.mid }], to: "drafts" }); m = { ...m, box: "drafts" }; }
    compose({ to: m.to.join(", "), cc: m.cc.join(", "), subject: m.subject, text: m.text, level: m.level, files: kept(m), replaces: m.mid });
  };
  const small = async (file) => {
    if (!/^image\/(jpeg|png|webp|bmp)$/.test(file.type) || file.size < BIG) return file;
    try {
      const picture = await createImageBitmap(file), scale = Math.min(1, WIDE / Math.max(picture.width, picture.height)), canvas = h("canvas", { width: Math.round(picture.width * scale), height: Math.round(picture.height * scale) });
      canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.55));
      return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg") : file;
    } catch { return file; }
  };
  const contacts = (input) => {
    const pickOne = h("select.i", { "aria-label": t("wlBook"), onchange: () => {
      if (pickOne.value) input.value = [...input.value.split(/[\s,;]+/).filter(Boolean), pickOne.value].join(", ");
      pickOne.value = "";
    }, disabled: !info.contacts.length }, options([["", t("wlBook")], ...info.contacts.map((c) => [c.address, c.name ? `${c.name} (${c.address})` : c.address])], ""));
    return pickOne;
  };
  function compose(start = {}) {
    const whose = start.profile || info.profile, from = info.profiles.find((p) => p.id === whose)?.call || info.call; // stays, even if another page changes the profile
    const line = (value, attrs) => h("input.i", { value: value || "", autocomplete: "off", ...attrs });
    const to = line(start.to, { maxlength: 1000, autocapitalize: "none", spellcheck: "false" }), cc = line(start.cc, { maxlength: 1000, autocapitalize: "none", spellcheck: "false" }), subject = line(start.subject, { maxlength: 100 });
    const level = h("select.i", null, options(["R", "P", "O", "Z"].map((l) => [l, t("lv_" + l)]), start.level || "R")), text = h("textarea.i", { rows: 12, value: start.text || "", readonly: !!start.readonly });
    const shrink = h("input", { type: "checkbox", checked: true }), error = h("p.error.note", { role: "alert" }), size = h("span.quiet"), shown = h("div.files");
    let files = [...(start.files || [])], dirty = !!start.back, kept_ = "", told = 0;
    // Until it is stored or thrown away, a copy stays on the server in case the power fails. A form is more than its text, so not that one.
    const keep = () => {
      if (!dirty || start.readonly) return;
      const now = JSON.stringify({ to: to.value, cc: cc.value, subject: subject.value, text: text.value, level: level.value, profile: whose });
      if (now === kept_ && Date.now() - told < 15000) return; // now and then as a sign that this page is still there
      kept_ = now;
      told = Date.now();
      api("PUT", "draft/mail", { page: ctx.pageId, data: JSON.parse(now) }).catch(() => { kept_ = ""; });
    };
    const keeper = setInterval(keep, 1500);
    const show = () => {
      shown.replaceChildren(...files.map((f, i) => h("span.b.small", null, draw("files", 15), `${f.name} (${bytes(f.size)})`, h("button.icon.del", { type: "button", title: t("del"), "aria-label": `${t("del")}: ${f.name}`, onclick: () => { files.splice(i, 1); dirty = true; show(); } }, draw("del", 13)))));
      const all = files.reduce((sum, f) => sum + f.size, new Blob([text.value]).size);
      size.textContent = `${bytes(all)} / ${bytes(LIMIT)}`;
      size.className = all > LIMIT ? "error" : "quiet";
    };
    const file = h("input", { type: "file", multiple: true, hidden: true, onchange: async () => {
      for (const f of [...file.files]) files.push(shrink.checked ? await small(f) : f);
      file.value = "";
      dirty = true;
      show();
    } });
    const store_ = async (draft) => {
      try {
        const fresh = files.filter((f) => !f.from);
        const { mid } = await send("message", { profile: whose, draft, to: to.value, cc: cc.value, subject: subject.value, text: text.value, level: level.value, replaces: start.replaces || "", keep: files.filter((f) => f.from).map((f) => f.from),
          files: await Promise.all(fresh.map(async (f) => ({ name: f.name, data: await coded(f) }))) });
        if (draft && mid) open.mid = "";
        box.close();
        start.done?.();
      } catch (err) { error.textContent = fail(err.message); }
    };
    // ESC must not throw away what somebody has written.
    const leave = () => (dirty ? store_(true) : box.close());
    const box = h("dialog.panel.wlwrite", { "aria-label": t("wlNew"), oncancel: (e) => { e.preventDefault(); leave(); }, onclose: () => { clearInterval(keeper); if (told) api("PUT", "draft/mail", { data: {} }).catch(() => {}); box.remove(); } }, h("form.stack.close", { oninput: () => { dirty = true; show(); }, onsubmit: (e) => { e.preventDefault(); store_(false); } },
      h("div.row.apart", null, h("h2", null, t("wlNew")), h("span.quiet", null, `${t("wlFrom")} `, h("strong", null, from))), start.back && h("p.good", null, t("drBack")), h("div.wladdr", null, field(t("wlTo"), to), contacts(to)), h("p.quiet", null, t("wlToN")), h("div.wladdr", null, field("Cc", cc), contacts(cc)),
      h("div.wladdr", null, field(t("wlSubj"), subject), field(t("wlLevel"), level)), field(t("wlText"), text), start.readonly && h("p.quiet", null, t("foFixed")),
      h("div.row.apart", null, h("div.row", null, h("button.b.small", { type: "button", onclick: () => file.click() }, draw("files", 15), t("wlAttach")), file, h("label.row", null, shrink, t("wlShrink"))), size), shown, error,
      h("div.row", null, h("button.b.main", { type: "submit" }, t("wlQueue")), h("button.b", { type: "button", onclick: () => store_(true) }, t("wlDraft")), h("button.b", { type: "button", onclick: () => { if (!dirty || confirm(t("wlTossQ"))) box.close(); } }, t("cancel"))),
      h("p.quiet", null, t("wlQueueN"))));
    document.body.append(box);
    show();
    box.showModal();
    keep();
    (start.to ? text : to).focus();
    text.setSelectionRange(0, 0);
  }

  // -- forms: the pages come from Winlink and have scripts, so they get a frame without any rights
  const RIGHTS = "allow-scripts allow-forms allow-modals allow-downloads allow-popups allow-popups-to-escape-sandbox";
  const last = () => store.get("wlforms", "").split("\n").filter(Boolean);
  const zone = () => -new Date().getTimezoneOffset();
  const formDialog = (title, ...content) => {
    const box = h("dialog.panel.wlform", { "aria-label": title, onclose: () => box.remove() }, h("div.row.apart", null, h("h2", null, title), h("button.b.small", { type: "button", onclick: () => box.close() }, t("wlClose"))), content);
    document.body.append(box);
    box.showModal();
    return box;
  };
  const formPage = (which) => `/api/forms/page?${new URLSearchParams({ ...which, zone: zone() })}`;
  function showForm(m) {
    const url = formPage({ box: m.box, mid: m.mid });
    formDialog(m.subject || t("foT"), h("iframe", { sandbox: RIGHTS, src: url, title: t("foShow") }), h("p", null, h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, t("foTab"))));
  }
  /** Puts the finished form into the window for writing. What was entered stays until the message is stored. */
  const finish = async (which, data, start, done) => {
    const made = await send("form", { profile: start.profile, ...which, ...data, zone: zone() });
    const files = made.files.map((f) => new File([Uint8Array.from(atob(f.data), (c) => c.charCodeAt(0))], f.name));
    compose({ profile: start.profile, to: made.to || start.to, cc: made.cc, subject: made.subject || start.subject, text: made.text, files, readonly: made.readonly, done });
  };
  async function fillForm(which, start = {}, name = "") {
    const error = h("p.error.note", { role: "alert" });
    const profile = info.profile;
    let work = false;
    const ready = async (data) => {
      if (work) return;
      work = true;
      try { error.textContent = ""; await finish(which, data, { ...start, profile }, () => box.close()); } catch (err) { error.textContent = fail(err.message); }
      work = false;
    };
    let box;
    if (which.id) {
      const { page, questions } = await api("GET", `forms/ask?${new URLSearchParams(which)}`);
      store.set("wlforms", [which.id, ...last().filter((id) => id !== which.id)].slice(0, 6).join("\n"));
      if (!page) {
        const inputs = questions.map((q) => (q.kind === "choice" ? h("select.i", null, options(q.choices)) : q.kind === "text" ? h("textarea.i", { rows: 5 }) : h("input.i", { maxlength: 500 })));
        const answers = () => ready({ answers: Object.fromEntries(questions.map((q, i) => [q.key, inputs[i].value])) });
        box = formDialog(name, h("form.stack.close", { onsubmit: (e) => { e.preventDefault(); answers(); } }, questions.map((q, i) => field(q.label, inputs[i])), error, h("div.row", null, h("button.b.main", { type: "submit" }, t("foNext")))));
        if (!questions.length) answers();
        return;
      }
    }
    const frame = h("iframe", { sandbox: RIGHTS, src: formPage(which), title: name || t("foT") });
    const got = (e) => { if (e.source === frame.contentWindow && e.data?.easyrig === "form" && Array.isArray(e.data.fields)) ready({ fields: e.data.fields }); };
    addEventListener("message", got);
    box = formDialog(name || t("foReply"), h("p", null, t("foUse")), frame, error);
    box.addEventListener("close", () => removeEventListener("message", got));
  }
  async function pickForm() {
    const find = h("input.i", { type: "search", placeholder: t("foSeek"), "aria-label": t("foSeek"), oninput: () => show() }), body = h("div.wlforms"), error = h("p.error.note", { role: "alert" });
    let all = await api("GET", "forms");
    const show = () => {
      const word = find.value.trim().toLowerCase(), every = all.folders.flatMap((f) => f.forms), recent = last().map((id) => every.find((f) => f.id === id)).filter(Boolean);
      const line = (f) => h("button.link", { type: "button", onclick: async () => { try { await fillForm({ id: f.id }, {}, f.name); box.close(); } catch (err) { error.textContent = fail(err.message); } } }, f.name);
      if (!every.length) { body.replaceChildren(h("p", null, t("foNone")), ctx.admin ? loader(ctx, (fresh) => { all = fresh; show(); }) : h("p", null, t("foAdm"))); return; }
      const groups = all.folders.map((f) => ({ ...f, forms: f.forms.filter((x) => !word || `${f.name} ${x.name}`.toLowerCase().includes(word)) })).filter((f) => f.forms.length);
      body.replaceChildren(!word && recent.length ? h("section", null, h("h3", null, t("foLast")), recent.map(line)) : "", ...groups.map((f) => h("details", { open: !!word }, h("summary", null, f.name, h("span.quiet", null, ` ${f.forms.length}`)), f.forms.map(line))));
      if (!groups.length) body.append(h("p", null, t("wlNone")));
    };
    const box = formDialog(t("foT"), find, body, error);
    box.classList.add("small");
    show();
    find.focus();
  }

  // -- address book, position, folder
  function book(start) {
    let all = info.contacts.map((c) => ({ ...c }));
    const name = h("input.i", { maxlength: 60, value: start?.name || "" }), where = h("input.i", { maxlength: 100, value: start?.address || "", autocapitalize: "none", spellcheck: "false", required: true }), error = h("p.error.note", { role: "alert" }), body = h("tbody");
    const keep = async (next) => { try { await send("contacts", { contacts: next }); info = await api("GET", `winlink?since=${midnight()}`); all = info.contacts.map((c) => ({ ...c })); error.textContent = ""; show(); showMessage(); return true; } catch (err) { error.textContent = fail(err.message); return false; } };
    const show = () => body.replaceChildren(...all.map((c, i) => h("tr", null, h("td", null, c.name), h("td", null, c.address), h("td", null, h("div.tools", null,
      h("button.icon", { type: "button", title: t("wlNew"), "aria-label": `${t("wlNew")}: ${c.address}`, onclick: () => { box.close(); compose({ to: c.address }); } }, draw("write")),
      h("button.icon.del", { type: "button", title: t("del"), "aria-label": `${t("del")}: ${c.address}`, onclick: () => keep(all.filter((_, n) => n !== i)) }, draw("del")))))));
    const box = h("dialog.panel.wlbook", { "aria-label": t("wlBook"), onclose: () => box.remove() }, h("form.stack.close", { onsubmit: async (e) => { e.preventDefault(); if (await keep([...all.filter((c) => c.address.toLowerCase() !== where.value.trim().toLowerCase()), { name: name.value, address: where.value }])) { name.value = where.value = ""; name.focus(); } } },
      h("h2", null, t("wlBook")), h("div.scroll", null, h("table.short", null, body)), h("div.wladdr", null, field(t("name"), name), field(t("wlAddr"), where)), error,
      h("div.row", null, h("button.b.main", { type: "submit" }, t("wlKeep")), h("button.b", { type: "button", onclick: () => box.close() }, t("wlClose")))));
    document.body.append(box);
    show();
    box.showModal();
    name.focus();
  }
  function position() {
    const at = ctx.coordinates(info.locator || ""), number = (value, most) => h("input.i", { type: "number", step: "any", min: -most, max: most, required: true, value: value === undefined ? "" : value.toFixed(4) });
    const lat = number(at?.lat, 90), lon = number(at?.lon, 180), comment = h("input.i", { maxlength: 80 }), error = h("p.error.note", { role: "alert" });
    const box = h("dialog.panel.wlbook", { "aria-label": t("wlPos"), onclose: () => box.remove() }, h("form.stack.close", { onsubmit: async (e) => { e.preventDefault(); try { await send("report", { lat: Number(lat.value), lon: Number(lon.value), comment: comment.value }); box.close(); } catch (err) { error.textContent = fail(err.message); } } },
      h("h2", null, t("wlPos")), h("p", null, t("wlPosN")), h("div.two", null, field(t("wlLat"), lat), field(t("wlLon"), lon)), field(t("comment"), comment), error,
      h("div.row", null, h("button.b.main", { type: "submit" }, t("wlQueue")), h("button.b", { type: "button", onclick: () => box.close() }, t("cancel")))));
    document.body.append(box);
    box.showModal();
  }
  function addFolder() {
    const name = prompt(t("wlAdd"));
    if (name?.trim()) act(async () => { open.box = (await send("folder", { name })).id; open.mid = ""; await load(); });
  }

  // -- tools and connection
  const reply = tool("re", t("wlRe"), () => answer(false)), replyAll = tool("all", t("wlReA"), () => answer(true)), forward = tool("fw", t("wlFw"), () => compose({ subject: again("Fw", message.subject), text: quote(message), files: kept(message) }));
  const archive = tool("archive", t("wlArch"), () => move("archive")), trash = tool("trash", t("del"), remove), unread = tool("mail", t("wlUnread"), () => act(() => send("mark", { box: message.box, mid: message.mid, unread: true })));
  const target = h("select.i", { "aria-label": t("wlMove"), onchange: () => target.value && move(target.value) });
  const modem = h("select.i", { "aria-label": "Modem", onchange: () => { store.set("modem", modem.value); ctx.update(); } });
  const showModems = () => { if (document.activeElement !== modem) modem.replaceChildren(...options(info.modems.map((m) => [m, t("mo_" + m)]), info.modems.includes(store.get("modem")) ? store.get("modem") : info.modems[0])); };
  const running = () => ["start", "load", "dial", "online", "ending"].includes(winlink.phase);
  const byRadio = () => RADIO.includes(modem.value), chosen = () => info.stations?.[modem.value];
  const station = h("button.b.small", { type: "button", title: t("wlStation"), onclick: () => stations() });
  const go = h("button.b.small.main", { type: "button", onclick: () => (byRadio() && !chosen() ? stations() : act(() => send("connect", { modem: modem.value, lang, station: chosen() }))) }, t("wlGo"));
  const shell = h("button.b.small", { type: "button", onclick: () => window.open(`/terminal#${lang.slice(0, 2)}?${new URLSearchParams({ port: info.pactor.port, baud: info.pactor.baud })}`, "_blank", "noopener") }, "Terminal");
  const loudness = h("button.b.small", { type: "button", onclick: () => levels() }, t("ptLevels"));
  const halt = h("button.b.small.halt", { type: "button", onclick: () => act(() => send("disconnect")) }, t("wlHalt"));
  live(() => {
    for (const b of profiles.children) if (b.getAttribute("aria-pressed") === "false") b.disabled = running();
    go.disabled = running() || !info.modems.length;
    station.disabled = modem.disabled = running();
    halt.hidden = !running();
    station.hidden = !byRadio();
    shell.hidden = loudness.hidden = !info.pactor || modem.value !== "pactor";
    shell.disabled = loudness.disabled = running();
    station.textContent = chosen() ? `${chosen().call}, ${chosen().khz.toLocaleString(lang)} kHz${dialOf(modem.value, chosen().khz) ? ` (Dial ${dialOf(modem.value, chosen().khz).toLocaleString(lang)})` : ""}` : t("wlNoStation");
  });

  /** The level for the sound of VARA and ARDOP, and what the radio makes of it. The same place as for FT8. */
  function drivePanel() {
    const kind = () => (running() ? winlink.modem : modem.value), now = () => winlink.drives?.[kind()];
    const text = h("span.quiet"), alcText = h("strong"), alc = h("div"), note = h("p.hint", { role: "status" });
    let until = 0, timer = 0, peaks = [];
    const show = () => { text.textContent = `${slider.value} dB`.replace("-", "−"); };
    const set = () => {
      until = Date.now() + 1500; // the server tells the same a little later
      show();
      clearTimeout(timer);
      timer = setTimeout(() => api("POST", "winlink/drive", { modem: kind(), value: Number(slider.value) }).catch((err) => { until = 0; note.className = "hint warn"; note.textContent = fail(err.message); }), 150);
    };
    const slider = h("input", { type: "range", min: -30, max: 0, step: 1, "aria-label": t("ftTxL"), oninput: set });
    const nudge = (by) => h("button.b.small", { type: "button", title: `${by > 0 ? "+" : "−"}1 dB`, "aria-label": `${by > 0 ? "+" : "−"}1 dB`, onclick: () => { slider.value = Number(slider.value) + by; set(); } }, by > 0 ? "+" : "−");
    const box = h("section.panel.tight", null, h("h2", null, `${t("ftLevels")} `, h("span.quiet")), h("div.knob", null, h("div", null, h("span", null, t("ftTxL"), " ", text), alcText),
      h("div.finely", null, nudge(-1), h("div.fineslide", null, slider, h("div.scale", { "aria-hidden": true }, h("span", null, "−30 dB"), h("span", null, "0 dB"))), nudge(1)), h("div.track", null, alc)), rearKnob(), note);
    live(() => {
      box.hidden = now() === undefined || !tx.enabled;
      if (box.hidden) return;
      box.querySelector("h2 span").textContent = t("mo_" + kind());
      if (Date.now() > until) { slider.value = now(); show(); note.className = "hint"; note.textContent = t("ftLvlN"); }
      // A modem sends in short pieces: the highest value of the last seconds, so that it can be read.
      const at = Date.now(), value = rig.ptt ? rig.meters?.ALC : undefined;
      peaks = peaks.filter(([time]) => at - time < 6000 && running());
      if (value !== undefined && running()) peaks.push([at, value * 100]);
      const most = Math.max(0, ...peaks.map(([, v]) => v));
      alc.style.width = Math.min(100, most) + "%";
      alc.style.background = most > 10 ? "var(--bad)" : "var(--good)";
      alcText.textContent = peaks.length ? `ALC ${Math.round(most)} %` : "";
      if (peaks.length && most > 10) { note.className = "hint warn"; note.textContent = t("tkAlc"); }
    });
    return box;
  }

  const stopped = () => t("stop_" + tx.stop.why) + (tx.stop.swr ? ` SWR ${tx.stop.swr.toLocaleString(lang, { maximumFractionDigits: 1 })}` : "");
  /** The levels of the PACTOR modem, with a test signal and what the radio makes of it. */
  function levels() {
    const names = { fsk: ["FSK", "FSKAmpl"], psk: ["PSK", "PSKAmpl"] }, ws = new WebSocket(`wss://${location.host}/ws/modem/level`), say = (data) => ws.readyState === 1 && ws.send(JSON.stringify(data));
    const note = h("p.quiet", { role: "status" }, t("ptReading")), error = h("p.error.note", { role: "alert" }), where = h("p.quiet"), parts = {};
    const why = h("p"), alarm = h("div.alarm", { role: "alert" }, why, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
    let state = null, timer = 0, ended = false;
    const row = (kind) => {
      const box = h("input.i", { type: "number", step: 10, "aria-label": `${names[kind][1]} mV`, onchange: () => give(Number(box.value)), oninput: () => { touched = Date.now(); } });
      let touched = 0, waiting = 0;
      const give = (value) => {
        if (!state || !Number.isFinite(value) || !value) return;
        touched = Date.now();
        box.value = Math.max(state.low, Math.min(state.high, Math.round(value)));
        clearTimeout(waiting); // several clicks in a row are one change
        waiting = setTimeout(() => say({ kind, value: Number(box.value) }), 250);
      };
      const step = (by) => h("button.b.small", { type: "button", "aria-label": `${names[kind][0]} ${by > 0 ? "+" : "−"}10 mV`, onclick: () => give(Number(box.value) + by) }, by > 0 ? "+" : "−");
      const tune = h("button.b.small", { type: "button", onclick: () => { error.textContent = ""; say({ tune: state?.tune === kind ? "" : kind }); } }, `${names[kind][0]}-Tune`);
      parts[kind] = { tune, box, show: () => { if (Date.now() - touched > 1500) box.value = state[kind]; box.min = state.low; box.max = state.high; press(tune, state.tune === kind); tune.classList.toggle("halt", state.tune === kind); } };
      return h("div.ptrow", null, h("strong", null, names[kind][0]), h("span.quiet", null, `${names[kind][1]}, mV`), step(-10), box, step(10), tune);
    };
    const meter = (name, key, width, text, bad) => {
      const bar = h("div"), value = h("strong");
      const show = () => { const x = rig.ptt ? rig.meters?.[key] : undefined; bar.style.width = (x === undefined ? 0 : Math.max(0, Math.min(100, width(x)))) + "%"; bar.style.background = x !== undefined && bad(x) ? "var(--bad)" : "var(--good)"; value.textContent = x === undefined ? "" : text(x); };
      return { row: h("div.ptmeter", null, h("span", null, name), h("div.track", null, bar), value), show };
    };
    const has = (key) => rig.caps?.meters?.includes(key), most = rig.watts_top || 100;
    const meters = [has("RFPOWER_METER_WATTS") ? meter(t("power"), "RFPOWER_METER_WATTS", (v) => v / most * 100, (v) => `${Math.round(v)} W`, () => false) : has("RFPOWER_METER") && meter(t("power"), "RFPOWER_METER", (v) => v * 100, (v) => `${Math.round(v * 100)} %`, () => false),
      has("ALC") && meter("ALC", "ALC", (v) => v * 100, (v) => `${Math.round(v * 100)} %`, (v) => v > 0.05), has("SWR") && meter("SWR", "SWR", (v) => (v - 1) * 25, (v) => v.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 }), (v) => v >= (tx.swr || 3))].filter(Boolean);
    const save = h("button.b.main", { type: "button", onclick: () => setTimeout(() => say({ save: true }), 300) }, t("save"));
    const stop = h("button.b.halt", { type: "button", onclick: () => say({ tune: "" }) }, t("stop"));
    const show = () => {
      for (const part of Object.values(parts)) { if (state) part.show(); part.tune.disabled = !state || ended; part.box.disabled = !state || ended; }
      save.disabled = !state || ended;
      stop.disabled = !state?.tune;
      where.textContent = `${t("ptTuneN")} ${((rig.freq || 0) / 1e6).toLocaleString(lang, { minimumFractionDigits: 4 })} MHz`;
      for (const m of meters) m.show();
      alarm.hidden = !tx.stop;
      if (tx.stop && why.textContent !== stopped()) why.textContent = stopped();
    };
    const box = h("dialog.panel.wlbook.ptbox", { "aria-label": t("ptLevels"), onclose: () => { clearInterval(timer); ws.close(); box.remove(); } },
      h("div.row.apart", null, h("h2", null, t("ptLevels")), h("button.icon", { type: "button", title: t("wlClose"), "aria-label": t("wlClose"), onclick: () => box.close() }, "✕")),
      row("fsk"), row("psk"), h("div.stack.close", null, meters.map((m) => m.row)), h("p", null, t("ptLvlN")), where, note, error, alarm, h("div.row", null, save, stop));
    ws.onmessage = (e) => {
      const got = JSON.parse(e.data);
      if (got.closed) { ended = true; error.textContent = fail(got.closed); note.textContent = ""; }
      else if (got.saved) note.textContent = t("saved");
      else { state = got; note.textContent = state.tune ? `${names[state.tune][0]}-Tune: ${state.left} s` : ""; error.textContent = state.error && !/^(stop_|stopped|tx_locked)/.test(state.error) ? fail(state.error) : ""; }
      show();
    };
    ws.onclose = () => { ended = true; if (state) state.tune = ""; if (!error.textContent) error.textContent = fail("offline"); note.textContent = ""; show(); };
    timer = setInterval(show, 100); // the meters
    document.body.append(box);
    show();
    box.showModal();
  }

  /** Whom to call: an own frequency, one of the stations of Winlink as a list or a map, or typed in. */
  function stations() {
    const kind = modem.value, packet = kind === "packet", ardop = kind === "ardop", broad = ardop || kind.startsWith("vara"), fm = kind === "varafm", now = chosen() || { call: "", khz: "" }, point = lang === "en" ? "." : ",";
    const call = h("input.i", { value: now.call, maxlength: 12, autocapitalize: "characters", spellcheck: "false", required: true }), khz = h("input.i", { type: "text", inputmode: "decimal", value: String(now.khz).replace(".", point), required: true });
    const title = h("input.i", { maxlength: 40 }), grid = h("input.i", { maxlength: 8, spellcheck: "false", placeholder: "JN87" });
    const note = h("p", { role: "status" }, t("wlLoading")), hint = h("p.quiet"), body = h("tbody"), mine = h("div"), error = h("p.error.note", { role: "alert" }), find = h("input.i", { type: "search", placeholder: t("wlStation"), "aria-label": t("wlStation"), oninput: () => show() });
    const band = h("select.i", { "aria-label": t("band"), onchange: () => { store.set("wlband", band.value); show(); } });
    const order = h("select.i", { "aria-label": t("wlRel"), hidden: true, onchange: () => sortBy(order.value ? "km" : "rel", !order.value) }, options([["", t("wlSortRel")], ["far", t("wlSortFar")]], ""));
    const via = h("input.i", { value: now.via || "", maxlength: 80, autocapitalize: "characters", spellcheck: "false" }), shift = h("input.i", { type: "text", inputmode: "decimal", value: now.shift ? String(now.shift) : "", placeholder: "0" }), number = (text) => Number(text.replace(",", ".").replace("\u2212", "-"));
    const widths = fm ? [["narrow", "Narrow"], ["wide", "Wide"]] : ardop ? [200, 500, 1000, 2000].map((w) => [w, `${w} Hz`]) : [[500, "500 Hz"], [2300, "2300 Hz"], [2750, "2750 Hz"]], width = h("select.i", null, options(widths, now.width || (fm ? "narrow" : ardop ? 500 : 2300)));
    const widthOf = (modes) => (fm ? (modes.includes("WIDE") ? "wide" : "narrow") : Number(modes.match(/\d+/)?.[0] || (ardop ? 500 : 2300)));
    let rows = [], own = [], hidden = 0, rated = false, map = null, open = "";
    const bandOf = (k) => [["160 m", 1800, 2000], ["80 m", 3500, 4000], ["60 m", 5250, 5450], ["40 m", 7000, 7300], ["30 m", 10100, 10150], ["20 m", 14000, 14350], ["17 m", 18068, 18168], ["15 m", 21000, 21450], ["12 m", 24890, 24990], ["10 m", 28000, 29700],
      ["6 m", 50000, 54000], ["4 m", 70000, 70500], ["2 m", 144000, 148000], ["1.25 m", 220000, 225000], ["70 cm", 420000, 450000], ["23 cm", 1240000, 1300000]].find(([, a, b]) => k >= a && k <= b)?.[0];
    const take = async (to) => {
      try { const { tune } = await send("station", { modem: kind, station: to }); if (tune) tell({ message: tune }); info.stations = { ...info.stations, [kind]: to }; box.close(); ctx.update(); } catch (err) { error.textContent = fail(err.message); }
    };
    const typed = () => ({ call: call.value.trim().toUpperCase(), khz: number(khz.value) || 0, ...(broad && { width: fm ? width.value : Number(width.value) }), ...(packet && { via: via.value }), ...((packet || fm) && { shift: number(shift.value || "0") }) });
    const of = (r) => r.station || { call: r.call, khz: r.khz, ...(broad && { width: widthOf(r.modes) }), ...(packet && now.call === r.call && { via: now.via }), ...((packet || fm) && now.call === r.call && now.khz === r.khz && { shift: now.shift }) };
    // -- own frequencies
    const same = (r) => own.find((o) => o.call === r.call && o.khz === r.khz && (!broad || o.station.width === of(r).width));
    const keep = async (action, data) => {
      try { error.textContent = ""; await send(action, { modem: kind, ...data }); own = (await api("GET", `gateways/${kind}/own`)).rows; show(); return true; } catch (err) { error.textContent = fail(err.message); return false; }
    };
    const star = (r) => {
      const kept = r.station ? r : same(r), label = t(kept ? "wlOwnDel" : "wlOwnKeep");
      return h("button.icon.star", { type: "button", title: label, "aria-label": `${label}: ${r.call}`, "aria-pressed": String(!!kept), onclick: () => (kept ? (!kept.name || confirm(`${t("wlOwnDel")}: ${kept.name}?`)) && keep("unkeep", { id: kept.id }) : keep("keep", { grid: r.grid, station: of(r) })) },
        g("svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: kept ? "currentColor" : "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linejoin": "round", "aria-hidden": "true" }, g("path", { d: "M12 3l2.800 5.900 6.400.8-4.700 4.400 1.200 6.400L12 17.400 6.300 20.500l1.200-6.400L2.800 9.700l6.400-.8z" })));
    };
    // -- probability
    const grade = (r) => (typeof r.rel !== "number" ? "none" : r.rel >= 70 ? "good" : r.rel >= 30 ? "fair" : "poor");
    const chance = (r) => (typeof r.rel === "number" ? h("strong.rel." + grade(r), { title: `S/N ${r.snr} dB` }, `${r.rel} %`) : "–");
    const best = (a, b) => (b.rel ?? -1) - (a.rel ?? -1) || (b.snr ?? -999) - (a.snr ?? -999) || (a.km ?? 1e9) - (b.km ?? 1e9);
    // A click on a heading sorts, another one turns the order round. What is not known stays at the end.
    let sorted = { key: "", down: false };
    try { sorted = { ...sorted, ...JSON.parse(store.get("wlsort", "") || "{}") }; } catch { /* the usual order */ }
    const sortNow = () => (sorted.key && (rated || sorted.key !== "rel") ? sorted : rated ? { key: "rel", down: true } : { key: "km", down: false });
    const sortBy = (key, down) => { sorted = { key, down }; store.set("wlsort", JSON.stringify(sorted)); show(); gate.scrollTop = 0; };
    const compare = (a, b) => {
      const { key, down } = sortNow(), turned = down ? -1 : 1;
      if (key === "rel") return typeof a.rel !== "number" || typeof b.rel !== "number" ? best(a, b) : best(a, b) * -turned;
      if (key === "call") return a.call.localeCompare(b.call, "en", { numeric: true }) * turned || a.khz - b.khz;
      return ((a[key] ?? null) === null) - ((b[key] ?? null) === null) || (a[key] - b[key]) * turned || best(a, b);
    };
    const far = (r) => (r.km === null ? "" : ctx.km(r.km)), kHz = (r) => r.khz.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 3 });
    const turn = (r) => (r.deg === null ? "" : rotor.enabled ? h("button.link", { type: "button", title: t("turn"), onclick: () => command({ dev: "rotor", cmd: "turn", value: r.deg }) }, r.deg + "°") : r.deg + "°");
    const kindOf = (r) => (broad ? widths.find(([w]) => w === of(r).width)?.[1] || "" : (r.modes || "").replace(/pactor |packet /i, ""));
    const line = (r) => h("tr", null, h("td", null, star(r)), h("td", null, h("button.link", { type: "button", title: t("wlTake"), onclick: () => take(of(r)) }, r.call), r.name ? h("div.quiet", null, r.name) : ""), h("td", null, kHz(r)), dialOf(kind, r.khz) ? h("td", null, kHz({ khz: dialOf(kind, r.khz) })) : null, rated && h("td", null, chance(r)), h("td", null, r.grid), h("td", null, far(r)), h("td", null, turn(r)), h("td", null, kindOf(r)));
    const head = () => h("thead", null, h("tr", null, h("th"), [[t("callsign"), "call"], [dialOf(kind, 9999) ? CENTRE : "kHz", "khz"], ...(dialOf(kind, 9999) ? [[DIAL]] : []), ...(rated ? [[t("wlRel"), "rel"]] : []), ["Locator"], [t("wlFar"), "km"], [t("wlDeg")], [packet ? "Bd" : broad ? t("wlWidth") : "PACTOR"]].map(([x, key]) => {
      const { key: by, down } = sortNow(), here = key && by === key;
      return h("th", { scope: "col", "aria-sort": here ? (down ? "descending" : "ascending") : null }, key ? h("button.sorts", { type: "button", "data-sort": key, onclick: () => { sortBy(key, here ? !down : key === "rel"); table.querySelector(`[data-sort=${key}]`)?.focus({ preventScroll: true }); } }, x, h("i", { "aria-hidden": "true" }, here ? (down ? "▼" : "▲") : "")) : x);
    })));
    const table = h("table.short"), place = h("div");
    // -- the map: one point for each station, in the colour of its best frequency
    const spots = () => {
      const found = new Map();
      for (const r of [...own.filter((o) => !band.value || bandOf(o.khz) === band.value), ...wanted()]) {
        if (!ctx.coordinates(r.grid) || (!r.station && same(r))) continue;
        const key = `${r.call} ${r.grid.slice(0, 6).toUpperCase()}`;
        found.set(key, [...(found.get(key) || []), r]);
      }
      return found;
    };
    const details = (all) => {
      const list = [...(all.get(open) || [])].sort(best);
      for (const el of map.dots.children) el.classList.toggle("open", el.dataset.key === open);
      map.card.hidden = !list.length;
      if (!list.length) return;
      const r = list[0], { lat, lon } = ctx.coordinates(r.grid);
      map.card.setAttribute("aria-label", r.call);
      map.card.replaceChildren(h("div.row.apart", null, h("strong", null, r.call), h("button.b.small", { type: "button", "aria-label": t("hide"), title: `${t("hide")} (ESC)`, onclick: () => { open = ""; details(all); } }, "×")),
        h("div.row", null, r.grid, h("span", null, far(r)), h("span", null, turn(r))),
        ...list.map((x) => h("div.gateline", null, star(x), h("span", null, `${kHz(x)} kHz`, h("div.quiet", null, [dialOf(kind, x.khz) && `Dial ${kHz({ khz: dialOf(kind, x.khz) })}`, x.name, kindOf(x)].filter(Boolean).join(", "))), rated ? chance(x) : h("span"), h("button.b.small.main", { type: "button", onclick: () => take(of(x)) }, t("wlTake")))));
      const x = (mapX(lon) - map.view.x) / map.view.w * map.box.clientWidth, room = map.box.clientWidth - 306;
      Object.assign(map.card.style, { left: Math.max(8, Math.min(room, x < map.box.clientWidth / 2 ? x + 20 : x - 310)) + "px", top: "8px" });
    };
    const paint = () => {
      const all = spots();
      map.dots.replaceChildren(...[...all].map(([key, list]) => [key, [...list].sort(best)]).sort(([, a], [, b]) => best(b[0], a[0])).map(([key, list]) => {
        const r = list[0], { lat, lon } = ctx.coordinates(r.grid), x = mapX(lon), name = `${r.call}, ${kHz(r)} kHz${typeof r.rel === "number" ? `, ${r.rel} %` : ""}`;
        const dot = g("g", { class: `dot gate-${grade(r)}`, "data-key": key, tabindex: 0, role: "button", "aria-label": name }, g("title", {}, name), g("circle", { r: 6, class: "spot" }), g("text", { x: x > 900 ? -10 : 10, y: 4, class: "who", "text-anchor": x > 900 ? "end" : "start" }, r.call));
        dot.at = [x, mapY(lat)];
        dot.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(key); } });
        return dot;
      }));
      map.arrange();
      details(all);
    };
    const toggle = (key) => { open = open === key ? "" : key; details(spots()); };
    const makeMap = () => {
      const home = () => ctx.coordinates(info.locator || ""), at = home();
      map = worldMap({ h, g }, t("mMap"), home, (dot) => toggle(dot.dataset.key));
      if (at) Object.assign(map.view, { w: 260, x: mapX(at.lon) - 130, y: mapY(at.lat) - 57 }); // the stations around are the important ones
      map.sky();
      map.look();
      const legend = h("div.row.maplegend", null, rated ? [["good", "≥ 70 %"], ["fair", "30 – 69 %"], ["poor", "< 30 %"], ["none", "?"]].map(([k, text]) => h("span", null, h("i.gate-" + k), text)) : "", h("span.quiet", null, `${wheelKey(lang)} + ${t("mWheel")}`));
      place.replaceChildren(map.box, legend);
    };
    const views = [["", t("mList")], ["map", t("mMap")]].map(([key, label]) => h("button.b.small", { type: "button", "data-view": key, onclick: () => { store.set("wlview", key); show(); } }, label));
    const wanted = () => {
      const word = find.value.trim().toUpperCase();
      return rows.filter((r) => (!band.value || bandOf(r.khz) === band.value) && (!word || r.call.includes(word) || r.grid.toUpperCase().startsWith(word)));
    };
    const show = () => {
      if (!box.isConnected) return;
      const chart = store.get("wlview", "") === "map", scroll = gate.scrollTop;
      for (const b of views) b.setAttribute("aria-pressed", String(b.dataset.view === (chart ? "map" : "")));
      order.hidden = !rated || chart;
      const { key, down } = sortNow();
      const usual = key === "rel" && down ? 0 : key === "km" && !down ? 1 : 2;
      while (order.options.length > 2) order.lastChild.remove();
      if (usual === 2) order.append(h("option", { value: "-", hidden: true }, `${{ call: t("callsign"), khz: dialOf(kind, 9999) ? CENTRE : "kHz", rel: t("wlRel"), km: t("wlFar") }[key]} ${down ? "▼" : "▲"}`));
      order.selectedIndex = usual;
      mine.replaceChildren(...(own.length ? [h("h3", null, t("wlOwn")), h("div.scroll.wlgate.few", null, h("table.short", null, head(), h("tbody", null, [...own].sort(compare).map(line))))] : []));
      gate.hidden = chart;
      place.hidden = !chart;
      if (chart) { if (!map) makeMap(); paint(); return; }
      const list = wanted().sort(compare);
      body.replaceChildren(...list.slice(0, 200).map(line));
      table.replaceChildren(head(), body);
      gate.scrollTop = scroll;
    };
    const rating = (answer) => {
      rated ||= answer.rated === "yes";
      if (answer.rated === "yes") hint.textContent = `${t("wlRelN")} (${String(answer.hour).padStart(2, "0")} UTC, ${answer.watts} W)`;
      if (answer.rated === "missing") hint.textContent = t("wlRelNo");
    };
    const get = async (fresh) => {
      note.textContent = t("wlLoading");
      // The own ones are there without the internet, too.
      try { const answer = await api("GET", `gateways/${kind}/own`); own = answer.rows; rating(answer); show(); } catch (err) { error.textContent = fail(err.message); }
      try {
        const answer = await api("GET", `gateways/${kind}${fresh ? "?fresh" : ""}`);
        const has = rig.caps?.bands; // a station on a band that this radio does not have is of no use
        rows = has?.length ? answer.rows.filter((r) => has.includes(bandOf(r.khz))) : answer.rows;
        hidden = answer.rows.length - rows.length;
        rating(answer);
        const bands = [...new Set([...rows].sort((a, b) => a.khz - b.khz).map((r) => bandOf(r.khz)).filter(Boolean))];
        band.replaceChildren(...options([["", `${t("band")}: ${t("all")}`], ...bands.map((b) => [b, b])], store.get("wlband", "")));
        note.textContent = `${rows.length}, ${t("wxAt")} ${new Date(answer.time * 1000).toLocaleString(lang, { dateStyle: "short", timeStyle: "short" })}${hidden ? `. ${t("wlHidden")} ${hidden}` : ""}`;
        show();
      } catch (err) { note.textContent = fail(err.message); }
    };
    const store_ = async () => {
      if (await keep("keep", { name: title.value, grid: grid.value, station: typed() })) title.value = "";
    };
    const gate = h("div.scroll.wlgate", null, table);
    const box = h("dialog.panel.wlwrite.wlwide", { "aria-label": t("wlStation"), oncancel: (e) => { if (open && !place.hidden) { e.preventDefault(); toggle(open); } }, onclose: () => box.remove() }, h("form.stack.close", { onsubmit: (e) => { e.preventDefault(); take(typed()); } },
      h("div.row.apart", null, h("h2", null, t("wlStation")), h("button.icon", { type: "button", title: t("wlClose"), "aria-label": t("wlClose"), onclick: () => box.close() }, "✕")), h("p", null, t("wlStationN")), h("div.row.wlto", null, field(t("callsign"), call), field(t(packet || fm ? "wlKhz" : "wlFreq"), khz), broad && field(t("wlWidth"), width), (packet || fm) && field(t("wlShift"), shift), packet && field(t("wlVia"), via), h("button.b.main.low", { type: "submit" }, t("wlTake")), h("button.b.low", { type: "button", onclick: () => box.close() }, t("cancel"))), (packet || fm) && h("p", null, t("wlShiftN")),
      h("div.row.wlto", null, field(t("wlName"), title), field("Locator", grid), h("button.b.low", { type: "button", onclick: store_ }, t("wlOwnKeep"))), error, mine,
      h("div.row.apart", null, h("div.row.wlseek", null, h("div.row.two", null, views), find, band, order), h("button.b.small", { type: "button", onclick: () => get(true) }, t("wlFresh"))), note,
      gate, place, hint));
    document.body.append(box);
    box.showModal();
    find.focus();
    get(false);
  }

  const state = h("strong.wlstate"), since = h("span.quiet"), direction = h("div"), bar = h("i"), track = h("div.wlbar", null, bar), sums = h("div.wlsums"), rate = h("strong.wlrate"), log = h("div.wllog", { role: "log" }), ask = h("div.alarm", { role: "alert" }), setup = h("div.row");
  const lockedWhy = h("p"), locked = h("div.alarm", { role: "alert" }, lockedWhy, h("button.b.main", { type: "button", onclick: () => command({ dev: "tx", cmd: "ack" }) }, t("txAck")));
  let lines = 0, asked = "";
  live(() => {
    const p = winlink.phase || "idle", now = winlink.now, link = winlink.link || {}, name = winlink.modem ? t("mo_" + winlink.modem) + (winlink.station ? " " + winlink.station : "") + ": " : "";
    locked.hidden = !tx.stop || !info.modems.some((m) => RADIO.includes(m));
    if (tx.stop) lockedWhy.textContent = stopped();
    state.textContent = name + t("ph_" + p) + (p === "failed" ? `. ${winlink.error === "stopped" ? "" : fail(winlink.error)}` : "");
    state.className = "wlstate " + (p === "online" || p === "done" ? "good" : p === "failed" ? "error" : running() ? "warn" : "quiet");
    state.title = winlink.detail || "";
    const seconds = Math.max(0, Math.floor(Date.now() / 1000 - winlink.since));
    since.textContent = running() ? `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")} min` : "";
    direction.replaceChildren(now ? h("span", null, t(now.kind === "sent" ? "wlOut" : "wlIn") + " ") : "", now ? h("strong", null, `${now.subject} ${now.percent} %`) : "");
    direction.hidden = track.hidden = !now;
    bar.style.width = (now?.percent || 0) + "%";
    sums.textContent = p === "idle" ? "" : [`${t("wlSentN")} ${winlink.sent}, ${t("wlRcvdN")} ${winlink.received}`, link.bps && !link.pactor && `${link.bps.toLocaleString(lang)} bit/s`, link.sn !== undefined && `S/N ${link.sn.toLocaleString(lang)} dB`].filter(Boolean).join(", ");
    rate.hidden = !link.pactor || !running();
    rate.textContent = link.pactor ? `PACTOR-${link.pactor}, ${t("ptSpeed").replace("{n}", link.speed).replace("{m}", link.steps)}, ${link.bps.toLocaleString(lang)} bit/s` : "";
    setup.hidden = !["wl_login", "wl_call", "wl_loc"].includes(winlink.error);
    const notes = winlink.log || [];
    if (notes.length !== lines || !log.childElementCount) {
      lines = notes.length;
      log.replaceChildren(...notes.map((l) => h("div", null, h("time", null, new Date(l.at * 1000).toLocaleTimeString("en-GB", { hourCycle: "h23" })), ` ${t("lg_" + l.key.replace("l_", ""))}${l.text ? " " + l.text : ""}`)));
      if (!notes.length) log.append(h("p", null, t("wlIdleN")));
      if (winlink.detail) log.append(h("div.quiet", null, winlink.detail));
      log.scrollTop = log.scrollHeight;
    }
    const question = winlink.ask;
    if ((question?.id || "") !== asked) {
      asked = question?.id || "";
      const say = (value, label, main) => h("button.b" + (main ? ".main" : ""), { type: "button", onclick: () => act(() => send("answer", { id: question.id, value })) }, label);
      ask.replaceChildren(...(!question ? [] : question.kind === "new" ? [h("p", null, t("wlNewQ")), h("div.row", null, say("abort", t("cancel"), true), say("confirmed", t("wlNewY")))]
        : question.kind === "busy" ? [h("p", null, t("wlBusyQ")), h("div.row", null, say("continue", t("wlBusyY")))]
        : [h("p", null, t("wlPwQ")), h("div.row", null, say("accept", t("wlPwY"), true), say("defer", t("wlPwN")))]));
    }
    ask.hidden = !question;
    if (winlink.seq !== undefined && winlink.seq !== seen && !busy) {
      seen = winlink.seq;
      busy = true;
      setTimeout(async () => { await load(); busy = false; if (winlink.seq !== seen) ctx.update(); }, 60);
    }
  });
  setup.append(h("button.b.small", { type: "button", onclick: openSettings }, t("wlSetup")));
  showBoxes();
  showMessage();
  if (open.mid) setTimeout(() => load().then(() => { const r = rows.find((x) => x.mid === open.mid); if (r) pick(r); else open.mid = ""; }));
  const beside = side();
  beside.append(drivePanel());
  return [h("main", null, slim,
    h("section.panel.tight.wl", { "aria-label": "Winlink" }, profiles,
      h("div.wltools", null, h("button.b.small.main", { type: "button", onclick: () => compose() }, draw("write", 15), t("wlNew")), h("div", null, reply, replyAll, forward), h("div", null, archive, trash, unread), target,
        h("div", null, h("button.b.small", { type: "button", onclick: () => act(pickForm) }, draw("form"), t("foT")), tool("pos", t("wlPos"), position), tool("book", t("wlBook"), () => book())), h("div.wlgo", null, modem, station, shell, loudness, go)), note,
      h("div.wlgrid", null, boxes, h("div.wlmid", null, h("div.wlfind", null, search), list), read)),
    h("section.panel.tight", { "aria-label": "Modem" }, h("div.row.apart.wlhead", null, h("div.row.slimrow", null, h("h2", null, "Modem"), state), h("div.row.slimrow", null, since, halt)), locked, ask,
      h("div.wlses", null, h("div.stack.close", null, rate, direction, track, sums, setup), log))), beside];
}

/** The profiles of a user, in the settings: a callsign with its password and its own mailbox. */
export function winlinkCard({ h, t, api, fail, card, field, options, visible }, s) {
  const call = h("input.i", { maxlength: 12, autocomplete: "off", autocapitalize: "characters", spellcheck: "false" }), name = h("input.i", { maxlength: 40 });
  const codes = h("input.i", { maxlength: 200, autocomplete: "off", autocapitalize: "characters", spellcheck: "false", placeholder: "PUBLIC" });
  const secret = h("input.i", { type: "password", autocomplete: "new-password", maxlength: 40 }), forget = h("input", { type: "checkbox" }), drop = h("label.row", null, forget, t("wlForget"));
  const error = h("p.error.note", { role: "alert" }), choice = h("select.i", { onchange: () => show(choice.value) });
  const away = h("button.b.small", { type: "button", onclick: async () => {
    const p = s.winlink.profiles.find((x) => x.id === choice.value);
    if (!p || !confirm(`${t("wlProfDel")}: ${p.name || p.call}? ${t("wlProfDelN")}`)) return;
    try { error.textContent = ""; await api("POST", "winlink/forget", { id: p.id }); await fresh(); show(s.winlink.profile); } catch (err) { error.textContent = fail(err.message); }
  } }, t("wlProfDel"));
  const fresh = async () => Object.assign(s.winlink, (await api("GET", "settings")).winlink);
  const show = (id) => {
    const all = s.winlink.profiles, p = all.find((x) => x.id === id);
    choice.replaceChildren(...options([...all.map((x) => [x.id, [x.call || "–", x.name].filter(Boolean).join(", ")]), ["", `+ ${t("wlProfNew")}`]], p ? id : ""));
    call.value = p?.own || "";
    call.placeholder = p?.call || "";
    call.required = !p;
    name.value = p?.name || "";
    codes.value = p?.codes || "PUBLIC";
    secret.value = "";
    secret.placeholder = p?.password ? t("tpKept") : "";
    forget.checked = false;
    drop.hidden = !p?.password;
    away.hidden = !p || all.length < 2;
  };
  show(s.winlink.profile);
  return card("Winlink", t("save"), async () => {
    const { id } = await api("POST", "winlink/account", { id: choice.value, name: name.value, call: call.value, password: secret.value, codes: codes.value, forget: forget.checked });
    await fresh();
    show(id);
  }, h("p", null, t("wlAccN")), h("p", null, t("wlProfN")), h("div.fields", null, field(t("wlProf"), choice), field(t("wlName"), name), field(t("callsign"), call), field(t("wlPw"), visible(secret)), field("Service Codes", codes)), h("p", null, t("wlCodesN")), drop, h("div.row", null, away), error, h("p", null, t("wlPwN2")), h("p", null, t("wlPwN3")),
  h("p", null, h("a", { href: "https://www.winlink.org/user", target: "_blank", rel: "noopener noreferrer" }, "winlink.org")));
}

/** Button that gets the forms from Winlink. */
function loader({ h, t, api, fail }, after) {
  const note = h("p", { role: "status" }, t("foN")), button = h("button.b", { type: "button", onclick: async () => {
    button.disabled = true;
    note.className = "";
    note.textContent = t("foLoading");
    try { const all = await api("POST", "forms/load", {}); note.textContent = t("foN"); after(all); } catch (err) { note.className = "error"; note.textContent = fail(err.message); }
    button.disabled = false;
  } }, t("foLoad"));
  return h("div.stack.close", null, note, h("div", null, button));
}

/** The forms of the station, only for administrators. */
export function formsCard(kit) {
  const { h, t, api, fail } = kit, state = h("p"), packs = h("div.stack.close"), error = h("p.error.note", { role: "alert" });
  const act = async (work) => { try { error.textContent = ""; show(await work()); } catch (err) { error.textContent = fail(err.message); } };
  const show = (all) => {
    const count = all.folders.reduce((sum, f) => sum + f.forms.length, 0);
    state.textContent = count ? `${t("foT")}: ${count}${all.version ? `, Version ${all.version}` : ""}` : t("foNone");
    packs.replaceChildren(...all.packs.map((name) => h("div.row.apart", null, h("strong", null, name), h("button.b.small", { type: "button", "aria-label": `${t("del")}: ${name}`, onclick: () => confirm(`${t("del")}: ${name}?`) && act(() => api("POST", "forms/drop", { pack: name })) }, t("del")))));
  };
  const file = h("input", { type: "file", accept: ".zip", hidden: true, onchange: () => { const f = file.files[0]; file.value = ""; if (f) act(async () => api("POST", "forms/add", { data: await coded(f) })); } });
  act(() => api("GET", "forms"));
  return h("section.panel", null, h("h1", null, t("foT")), state, loader(kit, show), packs, h("p", null, t("foOwnN")), h("div.row", null, h("button.b", { type: "button", onclick: () => file.click() }, t("foOwn")), file), error);
}

/** A modem that is reached over the network or Bluetooth: address and port, or looking for devices and pairing one. */
function airLink({ h, t, api, fail, field }, now, chosen) {
  const [, was = "", number = "3000"] = /^([^/].*):(\d+)$/.exec(now.startsWith("bt:") ? "" : now) || [];
  const host = h("input.i", { value: was, placeholder: "192.168.1.60", autocomplete: "off", spellcheck: "false", maxlength: 100 }), tcp = h("input.i", { type: "number", min: 1, max: 65535, value: number });
  let taken = now.startsWith("bt:") ? now.slice(3) : "", timer = 0, wanted = "";
  const which = h("p"), list = h("div.stack.close"), note = h("p", { role: "status" }), ask = h("div.stack.close", { role: "alert" });
  const say = async (what, more = {}) => { try { show(await api("POST", "bluetooth", { do: what, ...more })); } catch (err) { note.className = "error"; note.textContent = fail(err.message); } };
  const seek = h("button.b", { type: "button", onclick: () => say("seek") }, t("btSeek"));
  const box = h("div.stack.close", null, which, h("div.row", null, seek), note, ask, list, h("p", null, t("btN")));
  let drawn = "", asked = "";
  const take = (d) => { taken = d.id; wanted = ""; chosen(d); };
  const show = (s) => {
    const mine = s.devices.find((d) => d.id === taken);
    if (wanted && s.paired === wanted) take(s.devices.find((d) => d.id === wanted) || { id: wanted, name: "" });
    which.textContent = taken ? `${t("btMine")} ${mine?.name || taken}` : t("btNone");
    which.className = taken ? "good" : "";
    seek.disabled = s.seeking || !!s.busy || !!s.problem;
    const wrong = s.problem || s.error;
    note.className = wrong ? "error" : "";
    note.textContent = wrong ? [fail("md_" + wrong), s.detail && `(${s.detail})`].filter(Boolean).join(" ") : s.busy ? t("btPairing") : s.seeking ? t("btSeeking") : "";
    const key = JSON.stringify([s.devices.map((d) => [d.id, d.name, d.paired, Math.round((d.rssi ?? 0) / 5)]), taken, !!s.busy]);
    if (key !== drawn) {
      drawn = key;
      list.replaceChildren(...s.devices.map((d) => h("div.row.apart.btdev", null, h("span", null, h("strong", null, d.name || d.id), h("span.quiet", null, ` ${[d.name && d.id, d.rssi !== null && `${d.rssi} dBm`, d.paired && t("btPaired")].filter(Boolean).join(", ")}`)), h("span.row", null,
        d.id !== taken && h("button.b.small", { type: "button", disabled: !!s.busy, onclick: () => { if (d.paired) { take(d); say("open"); } else { wanted = d.id; say("pair", { id: d.id }); } } }, t(d.paired ? "wlTake" : "btPair")),
        d.paired && h("button.b.small", { type: "button", disabled: !!s.busy, onclick: () => { if (confirm(`${t("btDrop")}: ${d.name || d.id}?`)) { if (d.id === taken) taken = ""; say("forget", { id: d.id }); } } }, t("btDrop"))))));
    }
    const question = JSON.stringify(s.ask);
    if (question !== asked) {
      asked = question;
      const code = h("input.i", { maxlength: 16, autocomplete: "off", value: s.ask?.kind === "pin" ? s.ask.code : "" }), answer = (value) => say("answer", { value }), button = (label, act, main) => h("button.b" + (main ? ".main" : ""), { type: "button", onclick: act }, label);
      ask.replaceChildren(...(!s.ask ? [] : s.ask.kind === "pin" ? [h("div.row.low", null, field(t("btPin"), code), button("OK", () => answer(code.value), true), button(t("cancel"), () => answer("")))]
        : s.ask.kind === "same" ? [h("p", null, t("btSame"), " ", h("strong", null, s.ask.code)), h("div.row", null, button(t("yes"), () => answer(true), true), button(t("no"), () => answer(false)))]
        : [h("p", null, t("btShow"), " ", h("strong", null, s.ask.code))]));
      if (s.ask?.kind === "pin") { code.focus(); code.select(); }
    }
  };
  const poll = async () => {
    clearTimeout(timer);
    if (!box.isConnected || box.hidden) return; // nobody looks any more
    try { show(await api("GET", "bluetooth")); } catch { /* the next time */ }
    timer = setTimeout(poll, 1000);
  };
  return { netBox: h("div.stack.close", null, h("div.fields", null, field(t("ptHost"), host), field(t("ptTcp"), tcp)), h("p", null, t("ptNetN"))), btBox: box, set: (ip) => { host.value = ip; tcp.value = 3000; },
    net: () => (host.value.trim() ? `${host.value.trim()}:${tcp.value || 3000}` : ""), bt: () => (taken ? "bt:" + taken : ""), look: () => { setTimeout(() => say("open").then(poll)); } };
}

/** The modems, only for administrators. */
export function modemCards({ h, t, api, card, me, field, options, fail, portPicker }, s) {
  const p = s.modems.pactor, models = s.pactor_models, tick = (on) => h("input", { type: "checkbox", checked: on });
  const telnet = tick(s.modems.telnet.enabled), pactor = tick(p.enabled), number = (value) => h("input.i", { type: "number", min: 10, max: 6000, step: 10, value }), jack = tick(p.jack !== false);
  const model = h("select.i", { onchange: () => fit(true) }, options([["", t("choose")], ...models.map((m) => [m.id, m.name])], p.model));
  const port = portPicker(s.ports, /^\//.test(p.port) ? p.port : ""), link = airLink({ h, t, api, fail, field, options }, p.port, (d) => { if (/9400/.test(d.name)) { model.value = "dr9400"; fit(true); } }), baud = h("select.i"), level = h("select.i"), psk = number(p.psk), fsk = number(p.fsk);
  // At its USB port the DR-9400 only answers at one speed. That number says nothing to anybody, and there is nothing to choose.
  const USB = 2000000, speedName = (b) => (b === USB ? t("ptUsb") : `${b} Bd`);
  const setBaud = (value) => {
    const fixed = model.value === "dr9400" && value === USB, all = [829440, 115200, 57600, 38400, 19200, 9600];
    baud.replaceChildren(...options((fixed ? [USB] : [...new Set(all.includes(value) ? all : [value, ...all])]).map((b) => [b, b === USB ? t("ptUsb") : String(b)]), value));
    baud.disabled = fixed;
  };
  const fit = (fresh) => { // only what this modem can do
    const m = models.find((x) => x.id === model.value) || { level: 4, baud: p.baud };
    level.replaceChildren(...options([1, 2, 3, 4].slice(0, m.level).map((l) => [l, "PACTOR " + l]), fresh ? m.level : Math.min(p.level, m.level)));
    setBaud(fresh ? m.baud : p.baud);
  };
  fit(false);
  const values = () => ({ enabled: pactor.checked, model: model.value, port: where(), baud: Number(baud.value) || p.baud, level: Number(level.value), psk: Number(psk.value), fsk: Number(fsk.value), jack: jack.checked });
  const usb = h("div.fields", null, port.box, field(t("baud"), baud)), kinds = [["usb", t("ptLnUsb")], ["net", t("ptLnNet")], ["bt", "Bluetooth"]];
  const kind = h("select.i", { onchange: () => { swap(); found.replaceChildren(); if (kind.value === "bt") link.look(); } }, options(kinds, !p.port || p.port[0] === "/" ? "usb" : p.port.startsWith("bt:") ? "bt" : "net"));
  const where = () => (kind.value === "usb" ? port.value() : kind.value === "net" ? link.net() : link.bt());
  const far = h("p", null, t("ptFarN")), swap = () => { usb.hidden = kind.value !== "usb"; link.netBox.hidden = kind.value !== "net"; link.btBox.hidden = kind.value !== "bt"; far.hidden = kind.value === "usb"; };
  swap();
  if (kind.value === "bt") link.look();
  const found = h("div", { role: "status" });
  const check = h("button.b", { type: "button", onclick: async () => {
    check.disabled = true;
    found.replaceChildren(h("p", null, t("ptChecking")));
    try {
      const r = await api("POST", "modems/probe", values());
      const same = (text) => text.toLowerCase().replace(/[^a-z0-9]/g, ""), known = [...models].sort((a, b) => b.name.length - a.name.length).find((m) => same(r.name + r.text.join("")).includes(same(m.name.split(" ").pop())));
      if (known && !model.value) { model.value = known.id; fit(true); }
      if (kind.value === "usb") setBaud(r.baud);
      found.replaceChildren(h("p.good", null, [`${t("ptFound")} ${r.name || "?"}`, kind.value === "usb" && speedName(r.baud)].filter(Boolean).join(", ")), ...r.text.map((line) => h("p.finger", null, line)),
        ...Object.entries(r.net || {}).map(([way, ip]) => h("p", null, `${way.toUpperCase()}: ${ip} `, kind.value !== "net" && h("button.b.small", { type: "button", onclick: () => { link.set(ip); kind.value = "net"; swap(); found.replaceChildren(); } }, t("ptUseNet")))));
    } catch (err) { found.replaceChildren(h("p.error", null, fail(err.message))); }
    check.disabled = false;
  } }, t("ptCheck"));
  const terminal = h("button.b", { type: "button", onclick: () => {
    if (!where()) { found.replaceChildren(h("p.error", null, fail("port"))); return; }
    window.open(`/terminal#${document.documentElement.lang.slice(0, 2)}?${new URLSearchParams({ port: where(), baud: baud.value || p.baud })}`, "_blank", "noopener");
  } }, t("ptTerm"));
  const k = s.modems.packet, packet = tick(k.enabled), speed = h("select.i", null, options([[1200, t("pk1200")], [300, t("pk300")]], k.speed)), loud = h("input.i", { type: "number", min: 1, max: 100, value: k.level, required: true }), delay = h("input.i", { type: "number", min: 100, max: 1000, step: 10, value: k.delay, required: true });
  const a = s.modems.varahf, b = s.modems.varafm, hf = tick(a.enabled), fm = tick(b.enabled), licence = tick(a.licence || b.licence), decibel = (value) => h("input.i", { type: "number", min: -30, max: 0, value, required: true }), loudHf = decibel(a.drive), loudFm = decibel(b.drive), c = s.modems.ardop, ardop = tick(c.enabled), loudArdop = decibel(c.drive);
  const part = (name, on, ...rest) => h("fieldset.modem", null, h("div.row.apart", null, h("label.row", null, on || h("input", { type: "checkbox", disabled: true }), h("strong", null, name)), h("span.quiet", null, on ? "" : t("soon"))), rest);
  return card("Modems", t("save"), async () => { s.modems = await api("PUT", "modems", { telnet: { enabled: telnet.checked }, pactor: values(), varahf: { enabled: hf.checked, drive: Number(loudHf.value), licence: licence.checked }, varafm: { enabled: fm.checked, drive: Number(loudFm.value), licence: licence.checked }, ardop: { enabled: ardop.checked, drive: Number(loudArdop.value) }, packet: { enabled: packet.checked, speed: Number(speed.value), level: Number(loud.value), delay: Number(delay.value) } }); },
    h("p", null, t("moN")), part(t("mo_telnet"), telnet, h("p", null, t("moTel")), me.sim && h("p", null, t("moSim"))),
    part("VARA HF", hf, h("div.fields", null, field(t("vaDrive"), loudHf)), h("p", null, t("vaN")), h("p", null, t("ptLvlN")), h("label.row", null, licence, t("vaLic")), h("p", null, t("vaLicN")), me.sim && h("p", null, t("vaSim"))),
    part("VARA FM", fm, h("div.fields", null, field(t("vaDrive"), loudFm))),
    part("ARDOP", ardop, h("div.fields", null, field(t("vaDrive"), loudArdop)), !me.sim && !s.ardop && h("p.warn", null, fail("md_noardop")), h("p", null, t("adN")), h("p", null, t("ptLvlN")), me.sim && h("p", null, t("adSim"))),
    part("PACTOR", pactor, h("div.fields", null, field(t("model"), model), field(t("port"), kind)), usb, link.netBox, link.btBox, far, h("div.fields", null, field(t("ptLevel"), level), field(t("ptPsk"), psk), field(t("ptFsk"), fsk)), h("div.row", null, check, terminal), found,
      h("p", null, t("ptN")), h("p", null, t("ptLvlN")), h("label.row", null, jack, t("ptJack")), h("p", null, t("ptRear")), me.sim && h("p", null, t("ptSim"))),
    part(t("mo_packet"), packet, h("div.fields", null, field(t("pkSpeed"), speed), field(t("pkLevel"), loud), field(t("pkDelay"), delay)), !me.sim && !s.direwolf && h("p.warn", null, t("pkMissing")),
      h("p", null, t("pkN")), h("p", null, t("pkLvlN")), h("p", null, t("pkRear")), me.sim && h("p", null, t("pkSim"))));
}
