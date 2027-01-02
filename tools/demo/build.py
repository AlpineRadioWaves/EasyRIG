"""Builds the demo for the web: the real page of EasyRIG with demo.js in the place of the server.

record.py <recorded>            what the simulation answers (takes about 8 minutes)
build.py <recorded> <folder>    the finished web page; needs ffmpeg
"""

import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from easyrig import __version__, awards, countries  # noqa: E402
from easyrig.logbook import Logbook  # noqa: E402

# the note above the page, the link, what is said about things that need the server
TEXTS = {
    "de": ["Demo: Funkgerät, Rotor, Signale und Rufzeichen sind erfunden, gesendet wird nichts.", "EasyRIG auf GitHub", "Das geht in der Demo nicht. Dafür braucht es ein echtes EasyRIG."],
    "en": ["Demo: radio, rotator, signals and callsigns are invented, nothing is transmitted.", "EasyRIG on GitHub", "Not possible in the demo. This needs a real EasyRIG."],
    "fr": ["Démo : émetteur-récepteur, rotor, signaux et indicatifs sont inventés, rien n’est émis.", "EasyRIG sur GitHub", "Impossible dans la démo. Il faut un vrai EasyRIG."],
    "es": ["Demo: la radio, el rotor, las señales y los indicativos son inventados, no se transmite nada.", "EasyRIG en GitHub", "No es posible en la demo. Hace falta un EasyRIG real."],
    "pt": ["Demo: rádio, rotor, sinais e indicativos são inventados, nada é transmitido.", "EasyRIG no GitHub", "Não é possível na demo. É preciso um EasyRIG real."],
    "it": ["Demo: radio, rotore, segnali e nominativi sono inventati, non si trasmette nulla.", "EasyRIG su GitHub", "Non è possibile nella demo. Serve un vero EasyRIG."],
    "nl": ["Demo: radio, rotor, signalen en roepnamen zijn verzonnen, er wordt niets uitgezonden.", "EasyRIG op GitHub", "Dat kan niet in de demo. Daarvoor is een echte EasyRIG nodig."],
    "da": ["Demo: radio, rotor, signaler og kaldesignaler er opfundet, der sendes intet.", "EasyRIG på GitHub", "Det er ikke muligt i demoen. Det kræver et rigtigt EasyRIG."],
    "sv": ["Demo: radio, rotor, signaler och anropssignaler är påhittade, inget sänds.", "EasyRIG på GitHub", "Det går inte i demon. Det kräver ett riktigt EasyRIG."],
    "nb": ["Demo: radio, rotor, signaler og kallesignaler er oppdiktet, ingenting sendes.", "EasyRIG på GitHub", "Det går ikke i demoen. Det krever et ekte EasyRIG."],
    "ru": ["Демо: трансивер, ротатор, сигналы и позывные вымышлены, ничего не передаётся.", "EasyRIG на GitHub", "В демо это невозможно. Нужен настоящий EasyRIG."],
    "zh": ["演示：电台、旋转器、信号和呼号均为虚构，不会发射任何信号。", "GitHub 上的 EasyRIG", "演示中无法使用，需要真正的 EasyRIG。"],
    "ja": ["デモ：無線機、ローテーター、信号、コールサインは架空のもので、送信はしません。", "GitHub の EasyRIG", "デモではできません。実際の EasyRIG が必要です。"],
    "ko": ["데모: 무전기, 로테이터, 신호, 호출부호는 모두 가상이며 송신하지 않습니다.", "GitHub의 EasyRIG", "데모에서는 할 수 없습니다. 실제 EasyRIG가 필요합니다."],
    "cs": ["Demo: transceiver, rotátor, signály a volací značky jsou smyšlené, nic se nevysílá.", "EasyRIG na GitHubu", "V demu to nejde. Je potřeba skutečný EasyRIG."],
    "pl": ["Demo: radio, rotor, sygnały i znaki są zmyślone, nic nie jest nadawane.", "EasyRIG na GitHubie", "W demo to niemożliwe. Potrzebny jest prawdziwy EasyRIG."],
    "hr": ["Demo: uređaj, rotor, signali i pozivne oznake su izmišljeni, ništa se ne odašilje.", "EasyRIG na GitHubu", "To nije moguće u demu. Potreban je pravi EasyRIG."],
    "hu": ["Demó: a rádió, a forgató, a jelek és a hívójelek kitaláltak, semmi sem kerül adásba.", "EasyRIG a GitHubon", "A demóban ez nem lehetséges. Ehhez valódi EasyRIG kell."],
}
PAGES = ("phone", "cw", "ft", "psk", "rtty", "sstv", "freedv", "js8", "wspr")


def paths(text):
    """GitHub shows the page below /EasyRIG/, so no path may begin with a slash."""
    text = re.sub(r'((?:from |import |import\()["`])/static/', r"\1./", text)
    text = re.sub(r'"/api/sstv/picture/" \+ (\w+\.id)', r'"demo/sstv-" + \1 + ".jpg"', text)
    text = re.sub(r'"/api/album/" \+ (\w+\.id)', r'"demo/album-" + \1 + ".jpg"', text)
    text = text.replace("`/api/local/rain/${i}?${rain.time}`", "`demo/rain-${i % 4}.svg`").replace('"Weather data by Open-Meteo.com"', '"DEMO: invented weather. In EasyRIG by Open-Meteo.com"').replace('"Radar by RainViewer"', '"RainViewer"')
    return re.sub(r'(["`(])/static/', r"\1static/", text)


def clean(value):
    """Nothing of the computer where it was recorded."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"https://[\w.]+:\d{4,5}", "https://easyrig.local", value)
        return re.sub(r"^vm(\.local)?$", "easyrig.local", value)
    return value


def stations(rows, seed):
    """Gateways with invented callsigns and places near the real ones."""
    rnd, names = random.Random(seed), {}
    known = sorted({r["call"] for r in rows}, key=lambda c: next(r["km"] or 0 for r in rows if r["call"] == c))
    chosen = set(known[:25] + rnd.sample(known[25:], min(35, max(0, len(known) - 25))))
    out = []
    for r in rows:
        if r["call"] not in chosen:
            continue
        if r["call"] not in names:
            prefix = re.match(r"[A-Z]{1,2}\d|\d[A-Z]{1,2}\d", r["call"])
            names[r["call"]] = (prefix[0] if prefix else "OE1") + "Q" + "".join(rnd.choices("ABCDEFGHJKLMNPRSTVWXYZ", k=2)) + ("-10" if "-" in r["call"] else "")
        out.append({**r, "call": names[r["call"]], "grid": r["grid"][:4] + "%c%c" % (rnd.randint(65, 88), rnd.randint(65, 88))})
    return out


def main(recorded, folder):
    recorded, folder = Path(recorded), Path(folder)
    shutil.rmtree(folder, ignore_errors=True)
    demo = folder / "demo"
    demo.mkdir(parents=True)
    static = folder / "static"
    shutil.copytree(ROOT / "easyrig" / "static", static, ignore=shutil.ignore_patterns("index.html", "terminal*", "xterm"))
    for path in [*static.glob("*.js"), *(static / "lang").glob("*.js")]:
        text = paths(path.read_text("utf-8"))
        if path.parent.name == "lang":
            at = text.index("  e_mail_network:")
            text = text[:at] + "  e_demo: %s,\n" % json.dumps(TEXTS[path.stem][2], ensure_ascii=False) + text[at:]
        path.write_text(text, "utf-8")
    css = static / "app.css"
    css.write_text(css.read_text("utf-8").replace("url(/static/", "url("), "utf-8")
    page = paths((ROOT / "easyrig" / "static" / "index.html").read_text("utf-8"))
    page = page.replace("<title>EasyRIG</title>", '<title>EasyRIG Demo</title>\n<meta name="description" content="EasyRIG: control an amateur radio station from the browser. Demo with an invented radio.">')
    page = page.replace('<script src="static/theme.js">', '<link rel="stylesheet" href="demo.css">\n<script src="demo.js"></script>\n<script src="static/theme.js">')
    (folder / "index.html").write_text(page, "utf-8")
    shutil.copy(HERE / "demo.css", folder)
    script = (HERE / "demo.js").read_text("utf-8").replace("/*TEXTS*/{}", json.dumps(TEXTS, ensure_ascii=False))
    (folder / "demo.js").write_text(script, "utf-8")
    (folder / ".nojekyll").write_text("")
    shutil.copy(ROOT / "LICENSE", folder)

    a = clean(json.loads((recorded / "answers.json").read_text("utf-8")))
    a["settings"]["tls"]["names"], a["settings"]["tls"]["fingerprint"] = ["easyrig.local"], ":".join(["DE", "40"] * 16)
    a["settings"]["system"]["name"] = "easyrig"
    a["me"]["version"] = a["update"]["version"] = __version__
    a["about"]["local"] = ["https://easyrig.local"]
    a["album"] = {"pictures": [{"id": "1", "time": 1798500000}, {"id": "2", "time": 1798400000}]}
    for kind in ("pactor", "packet", "varahf", "varafm", "ardop"):
        a["gateways/" + kind]["rows"] = stations(a["gateways/" + kind]["rows"], kind)
    with tempfile.TemporaryDirectory() as place:
        book = Logbook(place)
        columns = [r[1] for r in book.db.execute("PRAGMA table_info(qso)")]
        book.db.close()
    lands, prefixes = [], {}
    countries.country("OE1A")
    for prefix, land in countries._prefixes.items():
        if land not in lands:
            lands.append(land)
        prefixes[prefix] = lands.index(land)
    take = a.pop
    overview = take("awards?mode=&by=both&band=")
    out = {"state": take("state_phone"), "log": take("log"), "columns": columns, "bands": take("bands"), "places": take("places"), "awards": take("awards"), "kinds": take("kinds"), "sums": overview.pop("awards"),
           "overview": overview, "proof": awards.PROOF, "fixed": [w[0] for w in awards.AWARDS if w[4]], "lands": lands, "prefixes": prefixes}
    for page in PAGES[1:]:
        a.pop("state_" + page, None)
    out["state"].pop("spots", None)
    out["answers"] = a
    write = lambda name, data: (demo / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    write("answers.json", out)
    for page in PAGES:
        write(page + ".json", clean(json.loads((recorded / (page + ".json")).read_text("utf-8"))))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", recorded / (page + ".pcm"), "-b:a", "48k", demo / (page + ".mp3")], check=True)
    for picture in recorded.glob("sstv-*.jpg"):
        shutil.copy(picture, demo)
    rnd = random.Random(5)
    for number in range(4):
        spots = "".join('<ellipse cx="%d" cy="%d" rx="%d" ry="%d" fill="%s" opacity="%.2f"/>' % (rnd.randint(90, 420), rnd.randint(90, 420), rnd.randint(18, 75), rnd.randint(12, 38), colour, much)
                        for colour, much, count in (("#5fb4ff", .55, 9), ("#2f6bf0", .7, 5), ("#8a3fd8", .75, 2)) for _ in range(count))
        (demo / ("rain-%d.svg" % number)).write_text('<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512"><filter id="f"><feGaussianBlur stdDeviation="9"/></filter><g filter="url(#f)">%s</g></svg>' % spots, "utf-8")
    with zipfile.ZipFile(ROOT / "easyrig" / "simcam.zip") as z:
        z.extractall(demo)
    for number in (1, 2):
        shutil.copy(demo / ("sim%d-0.jpg" % number), demo / ("album-%d.jpg" % number))
    print("%.1f MB" % (sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6))


if __name__ == "__main__":
    main(*sys.argv[1:3])
