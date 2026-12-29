// The picture of a camera. It is only connected while it can really be seen: not on another tab of EasyRIG, not on a hidden page of
// the settings and not while the window lies in the background. Without a connection the server switches the camera off.

/** cam: {id, turn}. Returns {box, photo}; photo() gives the picture as it is at this moment. */
export function cameraView({ h, t }, cam) {
  const canvas = h("canvas", { width: 640, height: 480 }), note = h("p", { role: "status" }, t("wcWait")), box = h("div.cam", null, canvas, note);
  let ws = null, drawing = false, again = 0, shown = false;
  const paint = async (data) => {
    if (drawing) return; // a slow computer shows fewer pictures
    drawing = true;
    try {
      const picture = await createImageBitmap(new Blob([data], { type: "image/jpeg" })), c = canvas.getContext("2d");
      if (canvas.width !== picture.width || canvas.height !== picture.height) { canvas.width = picture.width; canvas.height = picture.height; }
      c.setTransform(...(cam.turn ? [-1, 0, 0, -1, canvas.width, canvas.height] : [1, 0, 0, 1, 0, 0]));
      c.drawImage(picture, 0, 0);
      picture.close();
      shown = true;
      note.hidden = true;
    } catch { /* one damaged picture */ }
    drawing = false;
  };
  const hangUp = () => { const old = ws; ws = null; old?.close(); };
  const connect = () => {
    const mine = ws = new WebSocket(`wss://${location.host}/ws/camera?id=${encodeURIComponent(cam.id)}`);
    mine.binaryType = "arraybuffer";
    mine.onmessage = (e) => {
      if (ws !== mine) return;
      if (typeof e.data !== "string") { paint(e.data); return; }
      note.textContent = t("e_" + JSON.parse(e.data).error);
      note.hidden = false;
      shown = false;
    };
    mine.onclose = () => { if (ws === mine) { ws = null; again = Date.now() + 2000; } };
  };
  const look = () => {
    if (!box.isConnected) { hangUp(); clearInterval(timer); document.removeEventListener("visibilitychange", look); return; }
    if (document.hidden || !box.offsetParent) hangUp(); else if (!ws && Date.now() > again) connect();
  };
  const timer = setInterval(look, 300);
  document.addEventListener("visibilitychange", look);
  setTimeout(look);
  return { box, photo: () => new Promise((done) => (shown ? canvas.toBlob(done, "image/jpeg", 0.92) : done(null))) };
}

let big = ""; // the camera that is shown large
export function webcamPage(ctx, cams) {
  const { h, t } = ctx;
  const place = h("div.cams"), all = cams.map((cam) => {
    const view = cameraView(ctx, cam), save = h("button.b.small", { type: "button", onclick: async () => {
      const blob = await view.photo();
      if (!blob) return;
      const url = URL.createObjectURL(blob), now = new Date(), two = (n) => String(n).padStart(2, "0");
      const link = h("a", { href: url, download: `${cam.name.replace(/[^\p{L}\p{N}]+/gu, "_").replace(/^_|_$/g, "") || "webcam"}-${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}-${two(now.getHours())}${two(now.getMinutes())}${two(now.getSeconds())}.jpg` });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } }, t("wcPhoto"));
    const panel = h("section.panel.tight", { "data-cam": cam.id }, h("div.row.apart", null, h("h2", null, cam.name), save), view.box);
    if (cams.length > 1) {
      const flip = () => { big = big === cam.id ? "" : cam.id; show(); };
      Object.assign(view.box, { tabIndex: 0, title: t("wcBig"), onclick: flip, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); } } });
      view.box.setAttribute("role", "button");
      view.box.setAttribute("aria-label", `${cam.name}: ${t("wcBig")}`);
      view.box.classList.add("more");
    }
    return panel;
  });
  const show = () => { if (!cams.some((c) => c.id === big)) big = ""; for (const p of all) p.classList.toggle("large", p.dataset.cam === big); };
  place.append(...all);
  place.classList.toggle("two", cams.length > 1);
  show();
  return place;
}

/** Settings of the cameras, for administrators. */
export function webcamCard(ctx) {
  const { h, t, api, fail, options, field, card } = ctx;
  const list = h("div.stack"), users = h("input", { type: "checkbox" }), look = h("button.b", { type: "button", onclick: () => load() }, t("refresh"));
  let rows = [];
  const show = (got) => {
    users.checked = got.users;
    rows = got.cams.map((c) => {
      const on = h("input", { type: "checkbox", checked: c.on }), name = h("input.i", { value: c.name, maxlength: 30, placeholder: c.model, autocomplete: "off" });
      const wanted = c.sizes.reduce((a, b) => (Math.abs(b[0] - c.size[0]) + Math.abs(b[1] - c.size[1]) < Math.abs(a[0] - c.size[0]) + Math.abs(a[1] - c.size[1]) ? b : a));
      const size = h("select.i", null, options(c.sizes.map((s) => [s.join("x"), s.join(" × ")]), wanted.join("x"))), fps = h("select.i", null, options([1, 2, 5, 10, 15].map((n) => [n, n]), c.fps)), turn = h("input", { type: "checkbox", checked: c.turn });
      const more = h("div.stack.close", null, h("div.fields", null, field(t("name"), name), field(t("wcSize"), size), field(t("wcFps"), fps)), h("label.row", null, turn, t("wcTurn")), c.on && h("div.preview", null, cameraView(ctx, c).box));
      const sort = () => { more.hidden = !on.checked; };
      on.addEventListener("change", sort);
      sort();
      return { id: c.id, box: h("div.stack.close.camset", null, h("label.row", null, on, h("strong", null, c.model)), more), data: () => ({ on: on.checked, name: name.value, size: size.value.split("x").map(Number), fps: Number(fps.value), turn: turn.checked }) };
    });
    list.replaceChildren(...(rows.length ? rows.map((r) => r.box) : [h("p", null, t("wcNone"))]));
  };
  const load = async () => {
    look.disabled = true;
    try { show(await api("GET", "webcam")); } catch (err) { list.replaceChildren(h("p.error", null, fail(err.message))); }
    look.disabled = false;
  };
  load();
  return card("Webcam", t("save"), async () => show(await api("PUT", "webcam", { users: users.checked, cams: Object.fromEntries(rows.map((r) => [r.id, r.data()])) })),
    h("p", null, t("wcN")), h("div", null, look), list, ctx.club && h("label.row", null, users, t("wcUsers")));
}
