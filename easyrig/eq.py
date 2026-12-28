"""The equalizer for the voice. The browser does the work, here is only kept what each user has set."""

BANDS = 5
LOW, HIGH = 50, 4000  # Hz
MOST = 12  # dB, up and down
OWN = 20
FLAT = [[120, 0], [300, 0], [800, 0], [1800, 0], [2800, 0]]
DEFAULT = {"on": False, "name": "", "cut": 0, "bands": FLAT, "own": []}


def _shape(raw):
    """cut: below this frequency everything is taken away, 0: nothing. bands: frequency and gain, from low to high."""
    cut, bands = int(raw.get("cut") or 0), raw.get("bands") or FLAT
    if len(bands) != BANDS or not (cut == 0 or LOW <= cut <= 500):
        raise ValueError("invalid")
    clean = [[int(f), round(float(g), 1)] for f, g in bands]
    if any(not LOW <= f <= HIGH or not -MOST <= g <= MOST for f, g in clean) or [f for f, _ in clean] != sorted({f for f, _ in clean}):
        raise ValueError("invalid")
    return {"cut": cut, "bands": clean}


def _name(raw):
    return " ".join(str(raw or "").split())[:24]


def check(raw):
    own = [{"name": _name(p.get("name")), **_shape(p)} for p in (raw.get("own") or [])[:OWN]]
    if any(not p["name"] for p in own) or len({p["name"].casefold() for p in own}) != len(own):
        raise ValueError("invalid")
    return {"on": raw.get("on") is True, "name": _name(raw.get("name")), **_shape(raw), "own": own}
