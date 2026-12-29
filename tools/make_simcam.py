"""Draws the pictures of the two simulated cameras: python3 tools/make_simcam.py (needs Pillow)."""

import io
import math
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def shack(i):
    im = Image.new("RGB", (640, 480), "#3b3a36")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 330, 640, 480), fill="#6b4a2f")
    d.rectangle((0, 326, 640, 334), fill="#8a6440")
    d.rectangle((430, 40, 600, 170), fill="#1d2b45", outline="#cfc7b5", width=8)
    for x, y in ((460, 70), (520, 60), (560, 110), (480, 130)):
        d.ellipse((x, y, x + 3, y + 3), fill="#ffffff")
    d.rounded_rectangle((60, 210, 360, 326), 10, fill="#1b1d20", outline="#565b61", width=3)
    d.rectangle((84, 226, 250, 292), fill="#08121f")
    for x in range(84, 250, 3):
        up = 6 + 34 * abs(math.sin(x * 0.31 + i * 1.3)) * abs(math.sin(x * 0.043))
        d.line((x, 290, x, 290 - up), fill="#46b6ff", width=2)
    d.text((92, 228), "14.205.00", font=font(16), fill="#ffb454")
    d.ellipse((270, 236, 340, 306), fill="#33373c", outline="#7b828a", width=3)
    a = i * 0.5
    d.ellipse((301 + 22 * math.cos(a), 267 + 22 * math.sin(a), 309 + 22 * math.cos(a), 275 + 22 * math.sin(a)), fill="#aab2b9")
    d.rounded_rectangle((400, 236, 560, 326), 8, fill="#25282c", outline="#565b61", width=3)
    d.pieslice((420, 246, 540, 366), 180, 360, fill="#f2e8c9")
    b = math.radians(215 + 50 * abs(math.sin(i * 0.8)))
    d.line((480, 306, 480 + 54 * math.cos(b), 306 + 54 * math.sin(b)), fill="#c8402f", width=3)
    d.rectangle((402, 306, 558, 324), fill="#25282c")
    d.line((250, 420, 300, 350), fill="#aab2b9", width=6)
    d.ellipse((286, 322, 326, 362), fill="#8d969e")
    d.text((14, 12), "SIMULATION", font=font(18), fill="#ffffff")
    return im


def mast(i):
    im = Image.new("RGB", (640, 480), "#8fb7dd")
    d = ImageDraw.Draw(im)
    for x, y in ((90 + 6 * i, 80), (430 + 6 * i, 130)):
        for dx, dy, r in ((0, 0, 30), (32, -10, 36), (68, 0, 28)):
            d.ellipse((x + dx - r, y + dy - r * 0.6, x + dx + r, y + dy + r * 0.6), fill="#f4f8fb")
    d.polygon([(0, 400), (140, 270), (250, 370), (400, 240), (520, 350), (640, 290), (640, 480), (0, 480)], fill="#5d7690")
    d.rectangle((0, 410, 640, 480), fill="#4d7a45")
    d.polygon([(306, 440), (334, 440), (324, 150), (316, 150)], outline="#4b5157", fill=None, width=3)
    for y in range(160, 440, 28):
        d.line((312, y, 330, y + 20), fill="#4b5157", width=2)
    turn = 0.35 + 0.06 * math.sin(i * 0.8)
    d.line((320 - 190 * math.cos(turn), 150 + 60 * math.sin(turn), 320 + 190 * math.cos(turn), 150 - 60 * math.sin(turn)), fill="#33383d", width=6)
    for k, size in ((-0.95, 64), (0, 58), (0.9, 50)):
        x, y = 320 + 190 * k * math.cos(turn), 150 - 60 * k * math.sin(turn)
        d.line((x - size, y - 22, x + size, y + 22), fill="#c9ced3", width=4)
    d.text((14, 12), "SIMULATION", font=font(18), fill="#20303f")
    return im


with zipfile.ZipFile(Path(__file__).parent.parent / "easyrig" / "simcam.zip", "w") as z:
    for name, draw in (("sim1", shack), ("sim2", mast)):
        for i in range(8):
            out = io.BytesIO()
            draw(i).save(out, "JPEG", quality=62, optimize=True)
            z.writestr(zipfile.ZipInfo("%s-%d.jpg" % (name, i), (2026, 12, 29, 0, 0, 0)), out.getvalue())
