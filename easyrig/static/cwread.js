// What is received in telegraphy: a narrow waterfall, how far the signal is from the pitch of the radio, and the text.
import { Fall } from "/static/digital.js";

const LOW = 250, HIGH = 1300, WIDE = 200; // Hz shown; Hz from the middle of the tuning scale to its end
const CALL = /^(?:[A-Z0-9]{1,3}\/)?(?:[A-Z]{1,2}|[0-9][A-Z]|[A-Z][0-9])[0-9][0-9A-Z]{0,3}[A-Z](?:\/[A-Z0-9]{1,4})?$/;
const place = (hz) => Math.max(0, Math.min(100, (hz - LOW) / (HIGH - LOW) * 100)) + "%";

export function cwreadPanel({ h, t, cwread, rig, tx, receiver, press, live, lang, take, command }) {
  const canvas = h("canvas", { width: 1050, height: 110, role: "img", "aria-label": t("wf") }), hint = h("p"), pitch = h("div.crpitch"), mark = h("div.crtone");
  const fall = new Fall(canvas, null, LOW, HIGH);
  receiver.tap = (block) => { if (cwread.on && !tx.on && !rig.ptt) fall.feed(block); };
  const send = (cmd, value) => command({ dev: "cwread", cmd, value });
  const picture = h("div.ftfall.crfall", { title: t("crPick"), onclick: (e) => { const box = canvas.getBoundingClientRect(), hz = LOW + (e.clientX - box.left) / box.width * (HIGH - LOW); send("tone", fall.peak(hz, 20) || hz); } }, canvas, pitch, mark, hint);
  const sync = h("div.fdsync", { role: "status" }), needle = h("b"), figure = h("strong"), speed = h("strong");
  const zero = h("button.b", { type: "button", title: t("crZeroN"), onclick: () => send("zero") }, t("crZero"));
  const best = h("button.b", { type: "button", onclick: () => send("tone", null) }, t("crBest"));
  const auto = h("input", { type: "checkbox", onchange: () => send("auto", auto.checked) });
  const sure = h("span"), tail = h("i"), empty = h("span.quiet", null, t("crNone")), text = h("div.cwtalk.crtext", { role: "log", "aria-label": t("ftSlotRx"), tabindex: 0 }, empty, sure, tail);
  let shown = null;
  const show = () => {
    hint.hidden = cwread.on;
    hint.textContent = t("ftOff");
    const off = cwread.off, there = off !== null && off !== undefined, fits = there && Math.abs(off) <= 15;
    const up = (off > 0) !== !!cwread.turned;
    pitch.style.left = place(cwread.pitch || 600);
    mark.style.left = place(cwread.tone || 600);
    mark.hidden = !there && !cwread.fixed;
    sync.className = "fdsync" + (fits ? " good" : there ? " warn" : "");
    sync.textContent = !there ? t("fdSearch") : fits ? t("crFits") : t(up ? "fdUp" : "fdDown");
    needle.hidden = !there;
    // Right is higher on the dial, so turn away from the needle: it moves to the middle.
    needle.style.left = 50 + Math.max(-1, Math.min(1, (up ? 1 : -1) * Math.abs(off || 0) / WIDE)) * 48 + "%";
    needle.className = fits ? "good" : "";
    figure.textContent = there ? `${up ? "+" : "−"}${Math.abs(off)} Hz`.replace(/^.0 /, "0 ") : "–";
    speed.textContent = cwread.wpm ? `${cwread.wpm} ${t("cwWpm")}` : "–";
    zero.disabled = !there || tx.on;
    press(best, !cwread.fixed);
    auto.checked = !!cwread.auto;
    if (cwread.text !== shown || tail.textContent !== (cwread.tail || "")) {
      const low = text.scrollHeight - text.scrollTop - text.clientHeight < 30;
      if (cwread.text !== shown) {
        shown = cwread.text;
        sure.replaceChildren(...(shown || "").split(/(\s+)/).map((w) => (CALL.test(w) ? h("button.call", { type: "button", title: t("fdTake"), onclick: () => take(w) }, w) : w)));
      }
      tail.textContent = cwread.tail || "";
      empty.hidden = !!(shown || cwread.tail);
      if (low) text.scrollTop = text.scrollHeight;
    }
  };
  live(show);
  const steps = [250, 460, 670, 880, 1090, 1300];
  return h("section.panel.tight.cr", { "aria-label": t("ftSlotRx") }, h("h2", null, t("ftSlotRx")),
    h("div.fdpair", null, h("div.crleft", null, h("div", null, picture, h("div.scale", { "aria-hidden": true }, steps.map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))), h("div.crbox", null, text, h("button.b.small", { type: "button", onclick: () => send("clear") }, t("clear")))),
      h("div.fdside", null, sync, h("div", null, h("div.row.apart", null, h("span.quiet", null, t("fdTune")), figure), h("div.crscale", { "aria-hidden": "true" }, h("i"), needle)),
        h("div.row.apart", null, h("span.quiet", null, t("cwSpeed")), speed), h("label.row", { title: t("crAutoN") }, auto, t("crAuto")), h("div.crbuttons", null, zero, best))));
}
