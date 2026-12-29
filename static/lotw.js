// The card for the Logbook of the World, under Third Party Integration.

export function lotwCard(kit, s, kind) {
  const { h, t, api, fail, card, field, me, lang } = kit, part = kind === "club" ? "club_services" : "services", at = "?log=" + (kind === "club" ? "club" : "own"), many = (n) => n.toLocaleString(lang());
  const text = (value, attrs) => h("input.i", { value: value || "", maxlength: 200, autocomplete: "off", autocapitalize: "none", spellcheck: "false", ...attrs });
  let now = s[part].lotw, timer = 0;
  const user = text(now.user, { maxlength: 60 }), password = text("", { type: "password", autocomplete: "new-password" }), auto = h("input", { type: "checkbox", checked: now.auto }), state = text(now.state, { maxlength: 4, autocapitalize: "characters" });
  const certs = h("div"), code = text("", { type: "password", autocomplete: "new-password" }), certSays = h("p.note", { role: "status" }), says = h("p.note", { role: "status" }), last = h("p.quiet"), stateField = field(t("awState"), state);
  const told = (note, words, bad) => { note.className = "note " + (bad ? "error" : "good"); note.textContent = words; };
  const why = (err) => [fail(err.message), err.detail].filter(Boolean).join(" ");
  const pick = h("button.b", { type: "button", onclick: () => file.click() }, t("lwPick"));
  const sync = h("button.b", { type: "button", onclick: () => fetchNow("sync") }, t("lwSync")), all = h("button.b.small", { type: "button", onclick: () => fetchNow("all") }, t("lwAll"));
  const send = h("button.b", { type: "button", onclick: async () => {
    if (!confirm(`${many(now.missing)} ${t("lwSendQ")}`)) return;
    try { const got = await api("POST", "lotw/send" + at, {}); take(got); told(says, `${many(got.result.queued)} ${t("lwQueued")}`); } catch (err) { told(says, why(err), true); }
  } });
  const show = () => {
    password.value = "";
    password.placeholder = now.stored ? t("tpKept") : "";
    certs.replaceChildren(...now.certs.map((c) => h("p" + (c.expired || c.replaced || c.waiting ? ".error" : ".good"), null, `${c.call}, ${c.expired || c.replaced || c.waiting ? t("lwOld") : `${t("lwUntil")} ${c.until}`}`)),
      !now.library ? h("p.error", null, t("e_tqsl_missing")) : now.certs.length && !now.ready ? h("p.error", null, t("e_tqsl_nocert")) : "");
    pick.disabled = !now.library;
    stateField.hidden = !now.state_wanted;
    send.hidden = !now.ready || !now.missing;
    send.textContent = `${t("lwSend")} (${many(now.missing)})`;
    sync.disabled = all.disabled = !now.stored;
    const [word, detail] = now.last || [];
    last.textContent = [now.synced && `${t("lwLast")}: ${new Date(now.synced * 1000).toLocaleString(lang(), { dateStyle: "short", timeStyle: "short" })}.`, word === "sent" ? t("lwSent") : word && word !== "synced" ? why({ message: word.startsWith("tqsl") ? word : "lotw_" + word, detail }) : ""].filter(Boolean).join(" ");
  };
  const take = (got) => { now = s[part].lotw = { ...got, result: undefined }; show(); };
  const fetchNow = async (what) => {
    sync.disabled = all.disabled = true;
    told(says, t("lwWait"));
    try {
      const got = await api("POST", "lotw/" + what + at, {}), r = got.result;
      take(got);
      told(says, `${many(r.filled)} ${t("lwGot")}, ${many(r.known - r.filled)} ${t("lgKnown")}, ${many(r.unknown)} ${t("lwMiss")}`);
    } catch (err) { told(says, why(err), true); show(); }
  };
  const file = h("input", { type: "file", accept: ".p12,.pfx", hidden: true, onchange: async () => {
    const from = file.files[0];
    file.value = "";
    if (!from) return;
    try {
      const raw = new Uint8Array(await from.arrayBuffer());
      if (raw.length > 100000) throw new Error("tqsl_file");
      take(await api("POST", "lotw/cert" + at, { p12: btoa(String.fromCharCode(...raw)), password: code.value }));
      told(certSays, t("saved"));
    } catch (err) { told(certSays, why(err), true); }
    code.value = "";
  } });
  show();
  // The number of the QSOs that wait changes while the page is open.
  timer = setInterval(async () => { if (!form.isConnected) { clearInterval(timer); return; } if (form.offsetParent && !sync.disabled) try { take(await api("GET", "lotw" + at)); } catch { /* the next time */ } }, 20000);
  const form = card(kind === "club" ? `LoTW, ${s.club.call}` : "LoTW, Logbook of the World", t("save"), async () => { take(await api("PUT", "lotw" + at, { user: user.value, password: password.value, auto: auto.checked, state: state.value })); },
    h("p", null, t("lwN")), h("h2", null, t("lwCert")), certs, h("p", null, t("lwCertN")), h("div.fields", null, field(t("lwP12"), code)), h("div.row", null, pick, file), certSays,
    h("h2", null, t("cwSend")), h("label.row", null, auto, t("lwAuto")), h("p", null, t("lwAutoN")), stateField, h("div.row", null, send),
    h("h2", null, t("awConf")), h("p", null, t("lwUserN")), h("div.fields", null, field(t("lwUser"), user), field(t("pw"), password)), h("div.row", null, sync, all), says, last, me.sim && h("p", null, t("e_lotw_sim")));
  return form;
}
