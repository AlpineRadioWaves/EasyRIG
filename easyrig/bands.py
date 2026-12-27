"""Amateur bands: limits, a sensible first frequency and the usual sideband."""

# name, low Hz, high Hz, default Hz, default voice mode
BANDS = [
    ("160 m", 1_800_000, 2_000_000, 1_845_000, "LSB"),
    ("80 m", 3_500_000, 4_000_000, 3_760_000, "LSB"),
    ("60 m", 5_250_000, 5_450_000, 5_357_000, "USB"),
    ("40 m", 7_000_000, 7_300_000, 7_130_000, "LSB"),
    ("30 m", 10_100_000, 10_150_000, 10_120_000, "CW"),
    ("20 m", 14_000_000, 14_350_000, 14_205_000, "USB"),
    ("17 m", 18_068_000, 18_168_000, 18_130_000, "USB"),
    ("15 m", 21_000_000, 21_450_000, 21_285_000, "USB"),
    ("12 m", 24_890_000, 24_990_000, 24_950_000, "USB"),
    ("10 m", 28_000_000, 29_700_000, 28_495_000, "USB"),
    ("6 m", 50_000_000, 54_000_000, 50_150_000, "USB"),
    ("4 m", 70_000_000, 70_500_000, 70_200_000, "USB"),
    ("2 m", 144_000_000, 148_000_000, 144_300_000, "USB"),
    ("70 cm", 420_000_000, 450_000_000, 432_200_000, "USB"),
    ("23 cm", 1_240_000_000, 1_300_000_000, 1_296_200_000, "USB"),
]
BY_NAME = {b[0]: b for b in BANDS}


def band_of(freq):
    """Return the band name for a frequency in Hz, or an empty string."""
    for name, low, high, _, _ in BANDS:
        if low <= freq <= high:
            return name
    return ""


# Where amateurs may transmit in the three IARU regions, in Hz. National limits can be narrower.
_EVERYWHERE = {"60 m": (5_351_500, 5_366_500), "30 m": (10_100_000, 10_150_000), "20 m": (14_000_000, 14_350_000), "17 m": (18_068_000, 18_168_000),
               "15 m": (21_000_000, 21_450_000), "12 m": (24_890_000, 24_990_000), "10 m": (28_000_000, 29_700_000), "23 cm": (1_240_000_000, 1_300_000_000)}
TX_LIMITS = {
    1: {**_EVERYWHERE, "160 m": (1_810_000, 2_000_000), "80 m": (3_500_000, 3_800_000), "40 m": (7_000_000, 7_200_000), "6 m": (50_000_000, 52_000_000),
        "4 m": (70_000_000, 70_500_000), "2 m": (144_000_000, 146_000_000), "70 cm": (430_000_000, 440_000_000)},
    2: {**_EVERYWHERE, "160 m": (1_800_000, 2_000_000), "80 m": (3_500_000, 4_000_000), "40 m": (7_000_000, 7_300_000), "6 m": (50_000_000, 54_000_000),
        "2 m": (144_000_000, 148_000_000), "70 cm": (420_000_000, 450_000_000)},
    3: {**_EVERYWHERE, "160 m": (1_800_000, 2_000_000), "80 m": (3_500_000, 3_900_000), "40 m": (7_000_000, 7_200_000), "6 m": (50_000_000, 54_000_000),
        "2 m": (144_000_000, 148_000_000), "70 cm": (430_000_000, 440_000_000)},
}


def occupied(freq, mode, width):
    """The part of the band that a signal needs, lowest and highest frequency."""
    if mode in ("USB", "PKTUSB"):
        return freq, freq + width
    if mode in ("LSB", "PKTLSB"):
        return freq - width, freq
    return freq - width // 2, freq + width // 2


def tx_width(mode, width):
    """How wide the signal is on the air. The filter only narrows what is heard."""
    if mode in ("CW", "CWR"):
        return 150
    if mode in ("RTTY", "RTTYR"):
        return 300
    usual = {"USB": 2700, "LSB": 2700, "AM": 6000, "AMN": 6000, "FM": 16000, "FMN": 9000}.get(mode)
    return max(usual, width or 0) if usual else width or 2700


NEAR, NEAR_NARROW, BESIDE = 500, 100, 5000  # Hz
NARROW = ("CW", "CWR", "RTTY", "RTTYR", "PKTUSB", "PKTLSB")


def edge(freq, mode, width, region, tone=None):
    """'near' if the signal is close to a limit of the band, 'over' if it reaches beyond, 'out' if it is somewhere else, else ''.

    tone: (Hz, width) of the signal inside the sideband, for FT8 and the like.
    """
    if tone and mode in ("USB", "PKTUSB"):
        low, high = freq + tone[0], freq + tone[0] + tone[1]
    elif tone and mode in ("LSB", "PKTLSB"):
        low, high = freq - tone[0] - tone[1], freq - tone[0]
    else:
        low, high = occupied(freq, mode, tx_width(mode, width))
    margin = NEAR_NARROW if tone or mode in NARROW else NEAR
    for a, b in TX_LIMITS[region].values():
        if a <= low and high <= b:
            return "near" if min(low - a, b - high) < margin else ""
    return "over" if any(low < b + BESIDE and high > a - BESIDE for a, b in TX_LIMITS[region].values()) else "out"


def tx_band(freq, mode, width, region):
    """The band in which the whole signal lies, or an empty string."""
    low, high = occupied(freq, mode, width)
    return next((name for name, (a, b) in TX_LIMITS[region].items() if a <= low and high <= b), "")
