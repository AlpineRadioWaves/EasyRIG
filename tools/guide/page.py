"""What both guides have in common: the look and the way to the PDF. Used by build.py (installation) and manual.py (operation)."""
import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from easyrig import __version__  # noqa: E402


def data(path, kind):
    return f"data:{kind};base64," + base64.b64encode(Path(path).read_bytes()).decode()


FONTS = ROOT / "easyrig/static/fonts"
STYLE = """
@font-face{font-family:B;src:url(%s);font-weight:400}@font-face{font-family:B;src:url(%s);font-weight:700}@font-face{font-family:M;src:url(%s)}
@page{size:A4;margin:17mm 17mm 18mm}
*{box-sizing:border-box}body{margin:0;font:10.6pt/1.5 B,'DejaVu Sans',sans-serif;color:#1c2126;-webkit-print-color-adjust:exact}
h1{font-size:21pt;line-height:1.2;margin:0 0 4mm;break-before:page;break-after:avoid;border-bottom:1.2mm solid #ffa62b;padding-bottom:2.5mm}
h1 b{color:#b56500;font-weight:700;margin-right:3mm}h2{font-size:13pt;margin:6mm 0 2mm;break-after:avoid}p{margin:0 0 3mm}ul,ol{margin:0 0 3mm;padding-left:6mm}li{margin:0 0 1.4mm}
a{color:#0b5aa8;text-decoration:none}code{font:9.6pt M;background:#eef1f4;padding:.2mm 1.2mm;border-radius:1mm;white-space:nowrap}
.cover{height:258mm;margin:-1mm;padding:18mm 14mm;background:#14181c;color:#e9edf0;border-radius:4mm;display:flex;flex-direction:column}
.cover .n{font-size:58pt;font-weight:700;line-height:1;letter-spacing:-.5mm}.cover .n i{font-style:normal;color:#ffb454}.cover .t{font-size:23pt;margin:7mm 0 2mm}.cover .s{color:#b9c2ca;font-size:12.5pt}
.cover img{width:100%%;border-radius:2.5mm;border:.4mm solid #4a525a;margin:12mm 0 0}.cover .v{margin-top:auto;color:#b9c2ca;font-size:10pt}
.sh{background:#14181c;color:#e6ebef;font:9pt/1.55 M;border-radius:2.2mm;padding:3.5mm 4.5mm;margin:0 0 3.5mm;white-space:pre-wrap;overflow-wrap:anywhere;break-inside:avoid}.sh.one{font-size:7.7pt;white-space:nowrap;padding-left:3.5mm}.sh i{font-style:normal;color:#ffb454}.sh u{text-decoration:none;color:#7fd69a}
.box{border-left:1.4mm solid #ffa62b;background:#fff5e6;padding:3mm 4mm;margin:0 0 4mm;border-radius:0 2mm 2mm 0;break-inside:avoid}.box.g{border-color:#2f9e58;background:#eaf7ef}.box.r{border-color:#d3342c;background:#fdeceb}.box p:last-child,.box ul:last-child{margin:0}
.two{display:grid;grid-template-columns:1fr 1fr;gap:4mm;margin:0 0 4mm}.two>div{border:.3mm solid #cfd6dc;border-radius:2mm;padding:3.5mm 4mm;break-inside:avoid}.two h2{margin:0 0 2mm;font-size:12pt}
.st{display:grid;grid-template-columns:9mm 1fr 82mm;gap:4mm;align-items:start;margin:0 0 2.6mm;break-inside:avoid}.st .k{width:9mm;height:9mm;border-radius:50%%;background:#ffa62b;font-weight:700;display:grid;place-items:center;font-size:12pt}.st.w{grid-template-columns:9mm 1fr}
.win{border:.3mm solid #aab3bb;border-radius:2mm;overflow:hidden;font-size:7.6pt;line-height:1.28;background:#fff}.win .h{background:#e4e8ec;padding:1.2mm 2.5mm;font-weight:700;display:flex;gap:1mm;align-items:center}.win .h s{width:2mm;height:2mm;border-radius:50%%;background:#aab3bb}
.win .b{display:grid;grid-template-columns:21mm 1fr}.win .l{background:#f2f4f6;padding:2mm;color:#5a646d}.win .l b{color:#1c2126;display:block;background:#ffd9a0;margin:0 -1mm;padding:.2mm 1mm;border-radius:1mm}.win .l span{display:block}.win .r{padding:2.2mm 2.5mm}
.o{border:.25mm solid #cfd6dc;border-radius:1mm;padding:.65mm 1.8mm;margin:0 0 .8mm;display:flex;justify-content:space-between;gap:2mm}.o.y{border:.5mm solid #e08600;background:#fff3df;font-weight:700}.o em{font-style:normal;color:#5a646d;font-weight:400}.go{display:inline-block;background:#1c2126;color:#fff;border-radius:1mm;padding:.6mm 3mm;float:right}
.fig{margin:0 0 4mm;break-inside:avoid}.fig img{width:100%%;border-radius:2mm;display:block}.cap{font-size:8.6pt;color:#56606a;margin:1.2mm 0 0}
table{border-collapse:collapse;width:100%%;margin:0 0 4mm;font-size:9.8pt}td,th{border-bottom:.25mm solid #cfd6dc;padding:1.9mm 2mm;text-align:left;vertical-align:top}th{background:#eef1f4}tr{break-inside:avoid}td code{white-space:normal;overflow-wrap:anywhere}
.tight td,.tight th{padding:1.25mm 2mm}.tight h2{margin-top:4mm}
.toc{list-style:none;padding:0}.toc li{border-bottom:.25mm solid #dfe4e8;padding:1.6mm 0;margin:0}.toc b{color:#b56500;display:inline-block;width:8mm}
"""


def step(n, text, drawing=""):
    return f'<div class="st{"" if drawing else " w"}"><div class="k">{n}</div><div>{text}</div>{f"<div>{drawing}</div>" if drawing else ""}</div>'


def build(browser, target, L, body, picture):
    cover = (f'<div class="cover"><div class="n">Easy<i>RIG</i></div><div class="t">{L["title"]}</div><div class="s">{L["sub"]}<br>Raspberry Pi, Debian, Ubuntu, Linux Mint</div><img src="{picture}" alt="EasyRIG">'
             f'<div class="v">AlpineRadioWaves, OE4JHW<br>{L["state"]} {__version__}<br>github.com/AlpineRadioWaves/EasyRIG</div></div>')
    style = STYLE % tuple(data(FONTS / f, "font/woff2") for f in ("b612-latin-400-normal.woff2", "b612-latin-700-normal.woff2", "b612-mono-latin-400-normal.woff2"))
    page = browser.new_page()
    page.set_content(f'<!DOCTYPE html><html lang="{L["lang"]}"><head><meta charset="utf-8"><title>EasyRIG {L["title"]}</title><style>{style}</style></head><body>{cover}{body}</body></html>', wait_until="load")
    page.evaluate("document.fonts.ready")
    page.pdf(path=str(target / L["file"]), prefer_css_page_size=True, print_background=True, tagged=True, outline=True, display_header_footer=True, header_template="<span></span>",
             footer_template=f'<div style="font:7pt sans-serif;color:#6b757e;width:100%;padding:0 17mm;display:flex;justify-content:space-between"><span>EasyRIG {__version__}, {L["title"]}</span><span>{L["page"]} <span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    page.close()
