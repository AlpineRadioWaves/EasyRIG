// The page FREEDV: digital voice with RADE V2. Waterfall with the place of the signal, what the decoder says, and who has been heard.
import { Fall, LOW, HIGH } from "/static/digital.js";

const FROM = 1050, WIDE = 900; // Hz, where the signal is in the sound

export function freedvPanel({ h, t, freedv, rig, tx, receiver, press, live, lang, take }) {
  const canvas = h("canvas", { width: 1500, height: 160, role: "img", "aria-label": t("wf") }), hint = h("p"), mark = h("div.pskmark.fdmark", null, h("b", null, "RADE V2"));
  mark.style.left = (FROM - LOW) / (HIGH - LOW) * 100 + "%";
  mark.style.width = WIDE / (HIGH - LOW) * 100 + "%";
  const fall = new Fall(canvas, null);
  receiver.tap = (block) => { if (freedv.on && !tx.on) fall.feed(block); };
  const pick = [["RADE V2", true], ["SSB", false]].map(([name, speech]) => {
    const b = h("button.b.small", { type: "button", onclick: () => { receiver.speech = speech; show(); } }, name);
    return [b, speech];
  });
  const sync = h("div.fdsync", { role: "status" }), call = h("button.fdcall", { type: "button", title: t("fdTake"), onclick: () => freedv.call && take(freedv.call) });
  const snr = h("strong"), bar = h("b"), scale = h("div.fdsnr", { "aria-hidden": "true" }, bar), tune = h("strong"), list = h("div.fdlist");
  let given = "";
  const show = () => {
    for (const [b, speech] of pick) press(b, receiver.speech === speech);
    receiver.want(freedv.on ? "freedv" : "");
    hint.hidden = freedv.on || !freedv.possible;
    hint.textContent = t("ftOff");
    const beside = freedv.beside || 0, up = /LSB/.test(rig.mode || "") ? -beside : beside; // in the lower sideband a higher tone is a lower frequency
    sync.className = "fdsync" + (freedv.sync ? " good" : beside ? " warn" : "");
    sync.textContent = !freedv.possible ? t("fdMissing") : freedv.sync ? t("fdSync") : beside ? t(up > 0 ? "fdUp" : "fdDown") : t("fdSearch");
    call.textContent = freedv.call || "–";
    call.disabled = !freedv.call;
    const n = freedv.snr;
    snr.textContent = n === null || n === undefined ? "–" : `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n)} dB`;
    bar.hidden = n === null || n === undefined;
    bar.style.left = Math.max(0, Math.min(98, ((n || 0) + 8) / 28 * 100)) + "%";
    const off = freedv.off;
    tune.textContent = off === null || off === undefined ? "–" : Math.abs(off) < 5 ? t("rtFits") : `${off > 0 ? "+" : "−"}${Math.abs(off)} Hz`;
    tune.className = off !== null && off !== undefined && Math.abs(off) < 20 ? "good" : "";
    if (freedv.sync && freedv.call && freedv.call !== given) { given = freedv.call; take(given, true); }
    const rows = (freedv.heard || []).map(([who, time, db]) => [who, `${new Date(time * 1000).toISOString().slice(11, 16)} UTC${db === null ? "" : `, ${db > 0 ? "+" : ""}${db} dB`}`]);
    const now = JSON.stringify(rows);
    if (list.dataset.now !== now) {
      list.dataset.now = now;
      list.replaceChildren(...(rows.length ? rows.map(([who, more]) => h("span", null, h("button.call", { type: "button", onclick: () => take(who) }, who), " ", h("span.quiet", null, more))) : [h("span.quiet", null, t("fdNobody"))]));
    }
  };
  live(show);
  return h("section.panel.tight", { "aria-label": "FreeDV" }, h("div.row.apart", null, h("div.row", null, h("h2", null, "FreeDV"), pick.map(([b]) => b)), h("span.quiet", null, t("fdHear"))),
    h("div.fdpair", null, h("div", null, h("div.ftfall.rtfall.fdfall", null, canvas, mark, hint), h("div.scale", { "aria-hidden": true }, [200, 760, 1320, 1880, 2440, 3000].map((f) => h("span", null, f === HIGH ? f + " Hz" : f)))),
      h("div.fdside", null, sync, h("div", null, h("div.quiet", null, t("callsign")), call), h("div", null, h("div.row.apart", null, h("span.quiet", null, "SNR"), snr), scale), h("div.row.apart", null, h("span.quiet", null, t("fdTune")), tune))),
    h("div.row", null, h("h2", null, t("fdHeard")), list));
}
