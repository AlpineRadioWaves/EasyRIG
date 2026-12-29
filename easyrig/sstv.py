"""Operating SSTV: pictures that are received and kept, sending a picture that the page has made, and an invented band for the simulation.

The signal itself is in sstvcode.py, read by a process of its own (sstv_worker.py). Sending works like in the text modes: tx.py
with all its protections decides about it, and it ends when the page that sent the picture does not answer any more.
"""

import array
import asyncio
import base64
import collections
import json
import logging
import random
import re
import struct
import sys
import time
from pathlib import Path

from . import files, places
from .tasks import end
from .textmode import LOWER, MODES, TextMode

log = logging.getLogger("easyrig.sstv")
KEEP = 300  # pictures; the oldest ones go
FM = ("FM", "FMN", "PKTFM")
ISS = 145800  # kHz, pictures from the space station
CALL = re.compile(r"[A-Z0-9/]{0,12}")


def available():
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def names():
    """All modes with the size of the picture."""
    from .sstvcode import MODES as ALL, seconds
    return [{"id": m.name, "width": m.width, "height": m.height, "seconds": round(seconds(m.name, "OE1AAA"))} for m in ALL.values()]


def check_settings(raw):
    mode = str(raw["mode"])
    if not re.fullmatch(r"(Martin M[12]|Scottie (S1|S2|DX)|Robot (36|72)|PD(50|90|120|160|180))", mode):
        raise ValueError("invalid")
    return {"mode": mode, "always": raw.get("always") is True}


class Album:
    """Pictures, the received ones or those of a user to be sent: a folder with the pictures and a list of what is known about them."""

    def __init__(self, folder, keep=None):
        self.folder, self.list, self.keep = Path(folder), [], keep or KEEP
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.list = [e for e in json.loads((self.folder / "list.json").read_text("utf-8")) if self.path(e["id"])]
        except (OSError, ValueError, TypeError, KeyError):
            pass
        known = {e["id"] for e in self.list}
        for path in sorted(self.folder.glob("*.jpg")):  # the picture was saved, but the power failed before the list was
            if path.stem not in known and re.fullmatch(r"\d{10,14}", path.stem):
                self.list.append({"id": path.stem, "time": int(path.stem) // 1000, "freq": 0, "mode": "", "call": "", "rows": 0})
        self.list.sort(key=lambda e: e["id"])

    def path(self, name):
        path = self.folder / (str(name) + ".jpg")
        return path if re.fullmatch(r"\d{10,14}", str(name)) and path.is_file() else None

    def _save(self):
        files.write(self.folder / "list.json", json.dumps(self.list, ensure_ascii=False))

    def add(self, picture, **about):
        name = str(max(int(time.time() * 1000), int(self.list[-1]["id"]) + 1 if self.list else 0))
        files.write(self.folder / (name + ".jpg"), picture)
        self.list.append({"id": name, "time": int(time.time()), **about})
        for old in self.list[:-self.keep]:
            (self.folder / (old["id"] + ".jpg")).unlink(missing_ok=True)
        self.list = self.list[-self.keep:]
        self._save()

    def name(self, name, call):
        entry = next(e for e in self.list if e["id"] == name)
        entry["call"] = call
        self._save()

    def remove(self, name):
        entry = next(e for e in self.list if e["id"] == name)
        self.list.remove(entry)
        self._save()
        (self.folder / (name + ".jpg")).unlink(missing_ok=True)


class Sstv(TextMode):
    key, fields, wanted = "sstv", ("mode", "always"), ("PKTUSB", "PKTLSB", "USB", "LSB")

    def __init__(self, *args):
        super().__init__(*args)
        somebody = self.present
        self.present = lambda: somebody() or self.waiting()
        self.world = World(self._beside) if self.sim and available() else None
        self.album = Album(Path(self.config.dir) / "sstv")
        self.state.update(rx=None, tune=None, done=0, pictures=0, error="" if available() else "sstv_support")
        self.fresh, self.seen, self.ready = [], [], {}  # rows for the page; all rows of this picture; what the users want to send
        self._proc = self._helper = self._picture = None
        self._calm, self._dial = False, None

    # -- where pictures are sent ---------------------------------------------

    def waiting(self):
        """Shall it receive although nobody looks? Only where pictures are to be expected."""
        r = self.rig.state
        if not self.state["always"] or r["status"] != "online" or not r["freq"]:
            return False
        return any(abs(r["freq"] - khz * 1000) < 3000 for khz in (*places.SSTV.values(), *places.SSTV_IN[2].values(), ISS))

    # -- commands ------------------------------------------------------------

    async def _do_set(self, who, user, value, msg):
        self._put(**check_settings({**{k: self.state[k] for k in self.fields}, **value}))
        self._keep()

    async def _do_start(self, who, user, value, msg):
        """The header was missed: begin with this mode."""
        check_settings({"mode": value})
        if self.state["on"] and not self.state["sending"]:
            self._order(b"S", value.encode())

    async def _do_tune(self, who, user, value, msg):
        """Turns the radio so that everything sounds value Hz lower."""
        hz, r = round(float(value) / 10) * 10, self.rig.state
        if not 0 < abs(hz) <= 1500 or r["mode"] in FM:
            return "invalid"
        if self.state["sending"] or self.sender.state["on"] or r["ptt"]:
            return "transmitting"
        return await self.rig.command({"cmd": "freq", "value": r["freq"] + (-hz if r["mode"] in LOWER else hz)})

    def _beside(self):
        """For the simulation: how much higher the invented stations sound. They are a little beside the usual frequency."""
        r = self.rig.state
        usual = places.place("sstv", r["band"], self.config["station"].get("iaru") or 1)
        beside = (usual[0] + self.world.dial - r["freq"]) * (-1 if r["mode"] in LOWER else 1) if usual else 0
        return beside if abs(beside) < 1000 else 0

    async def _do_leave(self, who, user, value, msg):
        self._order(b"X")

    async def _do_send(self, who, user, value, msg):
        """The picture that the page has handed over before. msg["call"] comes from the server."""
        if self.state["sending"] or self._sending and not self._sending.done():
            return "transmitting"
        if self.state["error"]:
            return self.state["error"]
        if self.rig.state["mode"] in FM:
            return "sstv_mode"
        mode, rgb = self.ready[user]
        from .sstvcode import seconds
        longest = self.config["tx"]["seconds"]
        if longest and seconds(mode, msg["call"]) > longest:
            return "sstv_long"
        before = self.rig.state["levels"].get("RFPOWER")
        self._put(note="")
        word = await self.sender.press(self, user, data=MODES, power=self.config["tx"].get(self.key, 50))
        if word:
            return "sstv_mode" if word == "ft_mode" else word
        self._picture, self._cut, self._who, self._beat = (mode, rgb, msg["call"]), False, who, time.monotonic()
        self._put(sending=True, user=user, done=0)
        self._sending = asyncio.ensure_future(self._transmit(before))

    def prepare(self, user, mode, raw):
        """The picture of a user as rows of red, green and blue."""
        import numpy as np
        from .sstvcode import MODES as ALL
        m = ALL.get(mode)
        if not m or len(raw) != m.width * m.height * 3:
            raise ValueError("invalid")
        self.ready[user] = (mode, np.frombuffer(raw, np.uint8).reshape(m.height, m.width, 3))

    def _pieces(self):
        import numpy as np
        from .sstvcode import MODES as ALL, pieces
        mode, rgb, call = self._picture
        for n, wave in enumerate(pieces(mode, rgb, call)):
            self._put(done=min(100, round(100 * n / ALL[mode].units)))
            yield array.array("h", (wave * 32000).astype(np.int16).tobytes())

    def _write(self, sent, text):
        """There is no text here."""

    def _told(self, text):
        self.world.told(self._picture)

    # -- receiving ------------------------------------------------------------

    async def receive(self, on):
        if on and not self.state["on"]:
            if self.state["error"]:
                return
            self._helper = asyncio.ensure_future(self._work())
        elif not on:
            helper, self._helper = self._helper, None
            await end(helper)
        await super().receive(on)

    def _order(self, kind, data=b""):
        proc = self._proc
        if proc and proc.returncode is None and (kind != b"A" or proc.stdin.transport.get_write_buffer_size() < 2_000_000):
            proc.stdin.write(struct.pack("<cI", kind, len(data)) + data)

    def _hear(self, samples, now):
        self._calm = False
        r = self.rig.state
        dial, before = (r["freq"], r["mode"]), self._dial
        self._dial = dial
        if before and before != dial:  # somebody tunes: the picture shall go on with the right colours
            moved = dial[0] - before[0]
            if before[1] == dial[1] and abs(moved) <= 1500 and dial[1] not in FM:
                self._order(b"T", str(moved if dial[1] in LOWER else -moved).encode())
            else:
                self._order(b"X")
        if sys.byteorder == "big":
            samples.byteswap()
        self._order(b"A", samples.tobytes())

    def _pause(self):
        if not self._calm:  # we transmit ourselves, that picture will not go on
            self._calm = True
            self._order(b"X")

    async def _work(self):
        """The process that reads the pictures. If it should end, another one takes its place."""
        while True:
            proc = None
            try:
                self._proc = proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "easyrig.sstv_worker", cwd=str(Path(__file__).parent.parent), limit=16 * 1024 * 1024,
                                                                         stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    self._event(json.loads(line))
            except (OSError, RuntimeError, ValueError) as err:
                log.warning("pictures: %s", err)
            finally:
                self._proc, self.seen = None, []
                self._put(rx=None, tune=None)
                if proc and proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            await asyncio.sleep(5)

    def _event(self, e):
        if "tune" in e:
            self._put(tune={"mode": e["tune"], "off": e["off"]} if e["tune"] else None)
        elif "begin" in e:
            from .sstvcode import MODES as ALL
            m = ALL[e["begin"]]
            self.seen, self.fresh = [], []
            self._put(rx={"mode": m.name, "width": m.width, "height": m.height, "row": 0, "left": round(m.seconds), "began": int(time.time())})
        elif "row" in e and self.state["rx"]:
            from .sstvcode import MODES as ALL
            m = ALL[self.state["rx"]["mode"]]
            row = e["row"] + m.rows
            self.seen.append([e["row"], e["rows"]])
            self.fresh.append([e["row"], e["rows"]])
            self._put(rx={**self.state["rx"], "row": row, "left": round(m.seconds * (1 - row / m.height))})
        elif "end" in e:
            if e.get("jpeg"):
                self.album.add(base64.b64decode(e["jpeg"]), freq=self.rig.state["freq"], mode=e["end"], call=e["call"], rows=e["rows"])
            self.seen = []
            self._put(rx=None, pictures=self.state["pictures"] + 1)  # the page looks for the new one
        elif "error" in e:
            self._put(error=e["error"])


# -- an invented band for the simulation -------------------------------------------

class World:
    """Stations that do not exist. They send pictures, and answer one of ours."""

    def __init__(self, beside):
        self.beside, self.dial = beside, 0
        self.rnd, self.wave, self.left, self.rest, self.turn = random.Random(), iter(()), collections.deque(), 3.0, 0
        self.answer = None

    def scene(self, begin, count):
        import numpy as np
        out = np.random.default_rng().normal(0, 260, count)
        if self.rest > 0:
            self.rest -= count / 16000
            if self.rest <= 0:
                self.wave = self._next()
        else:
            while len(self.left) < count:
                piece = next(self.wave, None)
                if piece is None:
                    self.rest = 12.0
                    break
                self.left.extend((piece * 5000).tolist())
            n = min(count, len(self.left))
            out[:n] += [self.left.popleft() for _ in range(n)]
        return array.array("h", out.clip(-32000, 32000).astype(np.int16).tobytes())

    def _next(self):
        from .sstvcode import MODES as ALL, pieces
        if self.answer:
            (call, small), self.answer = self.answer, None
            return pieces("Robot 36", draw(ALL["Robot 36"], 3, "%s UR 595" % call, "de DL1QUV", small), "DL1QUV", self.beside)
        self.turn += 1
        mode, call = (("Robot 36", "DL1QUV"), ("Martin M2", "SP9QLN"), ("Robot 36", "EA3QLL"), ("PD50", "G4QXU"))[self.turn % 4]
        self.dial = (0, 170, -120, 0)[self.turn % 4]
        return pieces(mode, draw(ALL[mode], self.turn, "CQ SSTV", call), call, self.beside)

    def told(self, picture):
        mode, rgb, call = picture
        self.answer, self.rest, self.wave = (call, rgb), 3.0, iter(())
        self.left.clear()


def draw(m, kind, top, bottom, small=None):
    """A simple picture with two lines of text."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    w, h = m.width, m.height
    y = np.linspace(0, 1, h)[:, None, None]
    high, low = (((90, 150, 230), (210, 230, 245)), ((250, 150, 70), (70, 45, 120)), ((25, 35, 80), (90, 60, 120)))[kind % 3]
    im = Image.fromarray(((1 - y) * np.array(high) + y * np.array(low)).repeat(w, 1).astype(np.uint8))
    d = ImageDraw.Draw(im)
    if kind % 3 == 1:
        d.ellipse((w * 0.38, h * 0.36, w * 0.62, h * 0.36 + w * 0.24), fill="#ffe08a")
        d.rectangle((0, h * 0.62, w, h), fill="#1d3263")
    else:
        d.polygon([(0, h * 0.75), (w * 0.27, h * 0.32), (w * 0.47, h * 0.65), (w * 0.67, h * 0.4), (w, h * 0.77), (w, h), (0, h)], fill="#4a6a86")
        d.rectangle((0, h * 0.82, w, h), fill="#4d8a45")
        d.line((w * 0.8, h * 0.82, w * 0.8, h * 0.35), fill="#dddddd", width=max(2, w // 160))
        d.line((w * 0.68, h * 0.37, w * 0.92, h * 0.33), fill="#dddddd", width=max(2, w // 160))

    def text(y, words, color):
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", h // 8)
        except OSError:
            font = ImageFont.load_default()
        d.text((w * 0.03, y), words, font=font, fill=color, stroke_width=max(1, h // 120), stroke_fill="#000000")
    if small is not None:
        im.paste(Image.fromarray(small).resize((w // 3, h // 3)), (w - w // 3 - w // 40, h - h // 3 - h // 30))
    text(h * 0.02, top, "#ffe08a")
    text(h * 0.84, bottom, "#ffffff")
    return np.asarray(im)
