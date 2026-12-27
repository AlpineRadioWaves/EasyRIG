// The terminal in its own browser tab, so that it stays open while somebody works in EasyRIG.
import { Terminal } from "/static/xterm/xterm.js";
import { FitAddon } from "/static/xterm/fit.js";

const lang = location.hash.slice(1); // of the page that opened this one
const english = (await import("/static/lang/en.js")).default;
const texts = /^[a-z]{2}$/.test(lang) ? (await import(`/static/lang/${lang}.js`).catch(() => ({ default: english }))).default : english;
const t = (key) => texts[key] ?? english[key];

const term = new Terminal({ cursorBlink: true, fontSize: 15, fontFamily: "ui-monospace, Menlo, Consolas, 'DejaVu Sans Mono', monospace", scrollback: 5000,
  theme: { background: "#0b0d10", foreground: "#e8eaec", cursor: "#ffb454" } });
const fit = new FitAddon();
term.loadAddon(fit);
term.open(document.getElementById("terminal"));
fit.fit();

let ws = null;
const send = (data) => { if (ws?.readyState === WebSocket.OPEN) ws.send(data); };
const resize = () => send(JSON.stringify({ size: [term.cols, term.rows] }));
function connect() {
  const now = ws = new WebSocket(`wss://${location.host}/ws/terminal`);
  let error = "";
  ws.binaryType = "arraybuffer";
  ws.onopen = () => { resize(); term.focus(); };
  ws.onmessage = (e) => {
    if (typeof e.data === "string") error = JSON.parse(e.data).error;
    else term.write(new Uint8Array(e.data));
  };
  ws.onclose = () => {
    if (ws !== now) return;
    ws = null;
    term.write(`\r\n\x1b[33m${error ? t("e_" + error) : t("sysEnd")}\x1b[0m\r\n`);
  };
}
const encode = new TextEncoder();
term.onData((data) => { if (ws) send(encode.encode(data)); else if (data === "\r") { term.reset(); connect(); } });
term.onBinary((data) => send(Uint8Array.from(data, (c) => c.charCodeAt(0))));
term.onResize(resize);
new ResizeObserver(() => fit.fit()).observe(document.getElementById("terminal"));
// Closing the tab ends what is running in it.
window.addEventListener("beforeunload", (e) => { if (ws) e.preventDefault(); });
connect();
