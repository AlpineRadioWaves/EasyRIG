"""Takes the pictures for the user manual from the demo: python3 tools/guide/shots.py <folder that contains EasyRIG/, the built demo> <target folder>

Needs playwright with Chromium. See tools/demo/build.py for the demo. Signals, callsigns and users in it are invented.
"""
import functools
import http.server
import json
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

site, target = sys.argv[1], Path(sys.argv[2])
target.mkdir(parents=True, exist_ok=True)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
threading.Thread(target=server.serve_forever, daemon=True).start()
HOME = f"http://127.0.0.1:{server.server_port}/EasyRIG/"
user = lambda name, person, **more: {"name": name, "person": person, "email": "", "log": "own", "access": "both", "admin": False, "qsl": False, "bands": None, "club": False, "word": True, "last": 0, **more}
USERS = {"on": True, "minutes": 60, "pause": 15, "two": True, "idle": True, "idle_minutes": 30, "call": "OE1XXX", "own": {"name": "OE1XYZ", "person": "", "last": 0, "club": False},
         "users": [user("OE1ABC", "Eva", log="both"), user("OE1QSL", "Karl", qsl=True, bands=[], log="both"), user("OE1XXX", "", club=True, word=False, log="club")]}
HIDE = ".demo-bar,.demo-toast{display:none!important}.badge-n{position:absolute;z-index:999;width:25px;height:25px;margin:-13px 0 0 -21px;border-radius:50%;background:#e5352b;color:#fff;font:700 14px/25px sans-serif;text-align:center;box-shadow:0 0 0 2px #fff}"


def shoot(browser, lang, locale):
    context = browser.new_context(locale=locale, viewport={"width": 1484, "height": 1000}, device_scale_factor=1.3, color_scheme="dark")
    page = context.new_page()
    page.set_default_timeout(15000)
    page.on("pageerror", lambda e: print("error:", e))

    def answers(route):
        found = json.loads((Path(site) / "EasyRIG/demo/answers.json").read_text())
        found["answers"]["settings"]["club"] = USERS
        route.fulfill(json=found)
    page.route("**/demo/answers.json*", answers)
    page.goto(HOME)
    page.wait_for_selector("header nav button")
    page.wait_for_timeout(5000)
    page.add_style_tag(content=HIDE)

    def save(name, **how):
        page.screenshot(path=str(target / f"{lang}-{name}.jpg"), type="jpeg", quality=88, **how)

    def tab(number, wait):
        page.evaluate("scrollTo(0, 0)")
        page.locator("header nav button").nth(number).click()
        page.wait_for_timeout(wait)

    def fold():
        flip = page.locator(".flip[aria-expanded=true]")
        if flip.count():
            flip.first.click()
            page.wait_for_timeout(500)

    def part(name, height, selector="main"):
        """The page below the tabs, from the top."""
        page.evaluate("scrollTo(0, 0)")
        page.set_viewport_size({"width": 1484, "height": max(1000, height + 200)})
        page.wait_for_timeout(700)
        box = page.locator(selector).first.bounding_box()
        save(name, clip={"x": box["x"] - 6, "y": box["y"] - 6, "width": box["width"] + 12, "height": min(height, box["height"] + 12)})
        page.set_viewport_size({"width": 1484, "height": 1000})

    page.set_viewport_size({"width": 1484, "height": 1290})
    page.wait_for_timeout(9000)
    save("plain")
    page.evaluate("""() => {
      const $ = (s) => document.querySelector(s), text = (w) => [...document.querySelectorAll('main h2, main strong, aside h2, aside strong, aside b')].find((e) => e.textContent.trim().startsWith(w));
      const at = [[$('header nav'), 0, .5], [$('.status'), -.01, .5], [$('.gear'), .5, 1], [$('.freq'), -.02, .3], [$('.bandrow > .row'), 0, .5], [$('.bandrow > .row:nth-child(2)'), 0, .5]];
      const near = (word, tags = 'strong, h2, b, span') => [...document.querySelectorAll(tags)].find((e) => e.offsetWidth && e.textContent.trim().startsWith(word));
      for (const word of ['Computer', 'Transceiver']) at.push([[...document.querySelectorAll('main strong, main h2, main h3, main b')].find((e) => e.offsetWidth && e.textContent.trim().startsWith(word)), -.12, .5]);
      at.push([$('.curve') || [...document.querySelectorAll('main canvas, main svg')].find((e) => e.offsetWidth > 120 && e.offsetWidth < 320), 0, .5]);
      at.push([[...document.querySelectorAll('main canvas')].find((e) => e.offsetWidth > 700), 0, .5], [$('form.log'), 0, .06]);
      at.push([[...document.querySelectorAll('aside section')][0], 0, .5], [[...document.querySelectorAll('aside section')].find((e) => /Rotor/.test(e.textContent)), 0, .08], [$('.pttbar') || $('.send'), 0, .5]);
      at.forEach(([e, x, y], i) => { if (!e) { console.error('missing ' + (i + 1)); document.title = 'missing ' + (i + 1); return; } const r = e.getBoundingClientRect(), d = document.createElement('div'); d.className = 'badge-n'; d.textContent = i + 1;
        d.style.left = Math.max(22, r.left + scrollX + r.width * x) + 'px'; d.style.top = r.top + scrollY + r.height * y + 'px'; document.body.append(d); });
    }""")
    print(lang, page.title())
    save("overview")
    page.evaluate("document.querySelectorAll('.badge-n').forEach((e) => e.remove())")
    page.set_viewport_size({"width": 1484, "height": 1000})
    rig = page.locator("main section").first.bounding_box()
    save("rig", clip={"x": rig["x"] - 4, "y": rig["y"] - 4, "width": rig["width"] + 8, "height": rig["height"] + 8})
    form = page.locator("form.log")
    form.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    form.screenshot(path=str(target / f"{lang}-log.jpg"), type="jpeg", quality=88)
    for number, name, wait, height in ((2, "cw", 14000, 900), (3, "ft8", 32000, 1000), (4, "sstv", 30000, 1000), (1, "freedv", 16000, 480), (5, "winlink", 3000, 760), (6, "dx", 3000, 620), (7, "xota", 2500, 620), (8, "weather", 4000, 900), (9, "logbook", 3000, 620), (10, "awards", 3000, 640)):
        tab(number, 1200)
        fold()
        page.wait_for_timeout(wait)
        part(name, height)
        if name == "ft8":
            for mode, pause, high in (("JS8", 20000, 620), ("PSK", 16000, 760), ("RTTY", 16000, 620), ("WSPR", 45000, 1000)):
                page.locator(".digimode").select_option(mode)
                page.wait_for_timeout(pause)
                part(mode.lower(), high)
            page.locator(".digimode").select_option("FT8")
        if name == "winlink":
            page.locator("main").get_by_text("Exercise: situation").first.click()
            page.wait_for_timeout(1000)
            part("winlink", height)
        if name in ("dx", "logbook"):
            page.locator("main button", has_text={"de": "Karte", "en": "Map"}[lang]).first.click()
            page.wait_for_timeout(3000)
            part(name + "map", 760)
    tab(11, 4000)  # lies over the page
    page.locator(".camwin").screenshot(path=str(target / f"{lang}-webcam.jpg"), type="jpeg", quality=88)
    tab(11, 500)
    aside = page.locator("aside").first.bounding_box()
    save("side", clip={"x": aside["x"] - 4, "y": aside["y"] - 4, "width": aside["width"] + 8, "height": min(860, aside["height"] + 8)})
    page.locator(".gear").click()
    page.wait_for_timeout(1200)
    for name, words, height in (("users", ("Benutzer", "Users"), 900), ("safety", ("Senden und Schutz", "Transmit and safety"), 760)):
        page.locator("nav.side button", has_text=words[lang == "en"]).first.click()
        page.wait_for_timeout(900)
        part(name, height, ".setup")
    context.close()


with sync_playwright() as p:
    chromium = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    for lang, locale in (("de", "de-AT"), ("en", "en-GB")):
        shoot(chromium, lang, locale)
    chromium.close()
