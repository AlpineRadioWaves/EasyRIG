// The terminal in its own browser tab, so that it stays open while somebody works in EasyRIG.
import { Terminal } from "/static/xterm/xterm.js";
import { FitAddon } from "/static/xterm/fit.js";
import "/static/drop.js";

// #de: the terminal of the computer. #de?port=...&baud=...: the one of the PACTOR modem.
const [lang, query] = location.hash.slice(1).split("?"), modem = query ? new URLSearchParams(query) : null;
const english = (await import("/static/lang/en.js")).default;
const texts = /^[a-z]{2}$/.test(lang) ? (await import(`/static/lang/${lang}.js`).catch(() => ({ default: english }))).default : english;
const t = (key) => texts[key] ?? english[key];

const USB = "2000000", bar = document.getElementById("bar"), baud = document.getElementById("baud"), echo = document.getElementById("echo");
const kept = (() => { try { return localStorage.getItem("easyrig.echo"); } catch { return null; } })();
if (modem) {
  document.title = "EasyRIG PACTOR";
  bar.hidden = false;
  document.getElementById("hint").textContent = t("ptTermN");
  document.getElementById("echotext").textContent = t("ptEcho");
  echo.checked = kept !== "0";
  echo.onchange = () => { try { localStorage.setItem("easyrig.echo", echo.checked ? "1" : "0"); } catch { /* private window */ } term.focus(); };
  for (const b of new Set([modem.get("baud"), "829440", "115200", "57600", "38400", "19200", "9600"])) baud.add(new Option(b, b));
  baud.value = modem.get("baud");
  baud.parentNode.hidden = baud.value === USB || !modem.get("port").startsWith("/"); // the USB port of a DR-9400, the network or Bluetooth: nothing to choose
  baud.onchange = () => { modem.set("baud", baud.value); const old = ws; ws = null; term.reset(); if (old) { old.onclose = () => connect(); old.close(); } else connect(); term.focus(); };
}
const term = new Terminal({ cursorBlink: true, fontSize: 15, fontFamily: "ui-monospace, Menlo, Consolas, 'DejaVu Sans Mono', monospace", scrollback: 5000,
  theme: { background: "#0b0d10", foreground: "#e8eaec", cursor: "#ffb454" } });
const fit = new FitAddon();
term.loadAddon(fit);
term.open(document.getElementById("terminal"));
fit.fit();

let ws = null;
const send = (data) => { if (ws?.readyState === WebSocket.OPEN) ws.send(data); };
const resize = () => send(JSON.stringify({ size: [term.cols, term.rows] }));
const word = (error) => t(["e_" + error, error, error.replace(/^md_/, "r_")].find((key) => /^(e|r)_/.test(key) && english[key]) || "e_other");
function connect() {
  const now = ws = new WebSocket(`wss://${location.host}/ws/${modem ? "modem?" + modem : "terminal"}`);
  let error = "";
  ws.binaryType = "arraybuffer";
  ws.onopen = () => { if (!modem) resize(); term.focus(); };
  ws.onmessage = (e) => {
    if (typeof e.data === "string") {
      const got = JSON.parse(e.data);
      error = got.error || error;
      if (got.port) term.write(`\x1b[90m${got.port}${!got.baud ? "" : String(got.baud) === USB ? ", " + t("ptUsb") : `, ${got.baud} Bd`}${Object.entries(got.signals).map(([name, on]) => `, ${name} ${on ? "1" : "0"}`).join("")}\x1b[0m\r\n`);
    }
    else term.write(new Uint8Array(e.data));
  };
  ws.onclose = () => {
    if (ws !== now) return;
    ws = null;
    term.write(`\r\n\x1b[33m${error ? word(error) : t("sysEnd")}\x1b[0m\r\n`);
  };
}
const encode = new TextEncoder();
/** What was typed, as it would look if the modem sent it back; keys without a character stay invisible. */
const typed = (data) => (data.startsWith("\x1b") ? "" : data.replace(/\r\n?|\n/g, "\r\n").replace(/[\b\x7f]/g, "\b \b").replace(/[^\r\n\b\x20-\x7e\xa0-\uffff]/g, ""));
term.onData((data) => {
  if (modem && ws) {
    data = data.replace(/\x7f/g, "\b"); // the modem wants BS for the key that deletes
    if (echo.checked) term.write(typed(data));
  }
  if (ws) send(encode.encode(data)); else if (data === "\r") { term.reset(); connect(); }
});
term.onBinary((data) => send(Uint8Array.from(data, (c) => c.charCodeAt(0))));
if (!modem) term.onResize(resize);
new ResizeObserver(() => fit.fit()).observe(document.getElementById("terminal"));
// Closing the tab ends what is running in it.
window.addEventListener("beforeunload", (e) => { if (ws) e.preventDefault(); });
connect();
