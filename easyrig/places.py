"""Where each page of EasyRIG belongs on each band: the middle of the part for voice or CW, the usual frequencies of PSK and RTTY.

After the band plans of IARU. They are recommendations, national rules can be narrower. FT8, FT4 and FT2 are in ftx.py.
"""

from . import beacon, ftx, js8
from .bands import BY_NAME

# band: (from, to, middle) in kHz, for region 1; what is different elsewhere follows. The middle keeps clear of known
# centres of activity: pictures at 14230, FT8 at 5357.
PHONE = {"160 m": (1843, 2000, 1920), "80 m": (3600, 3800, 3700), "60 m": (5354, 5366, 5361), "40 m": (7050, 7200, 7130), "20 m": (14112, 14350, 14240), "17 m": (18111, 18168, 18140),
         "15 m": (21151, 21450, 21300), "12 m": (24940, 24990, 24965), "10 m": (28300, 29000, 28650), "6 m": (50100, 50300, 50200), "4 m": (70100, 70250, 70200),
         "2 m": (144150, 144400, 144300), "70 cm": (432100, 432400, 432200), "23 cm": (1296150, 1296400, 1296200)}
CW = {"160 m": (1810, 1838, 1824), "80 m": (3500, 3570, 3535), "60 m": (5351.5, 5354, 5353), "40 m": (7000, 7040, 7020), "30 m": (10100, 10130, 10115), "20 m": (14000, 14070, 14035),
      "17 m": (18068, 18095, 18082), "15 m": (21000, 21070, 21035), "12 m": (24890, 24915, 24902), "10 m": (28000, 28070, 28035), "6 m": (50000, 50100, 50080), "4 m": (70000, 70100, 70080),
      "2 m": (144025, 144150, 144075), "70 cm": (432025, 432100, 432050), "23 cm": (1296000, 1296150, 1296050)}
PHONE_IN = {2: {"160 m": (1840, 2000, 1920), "80 m": (3600, 4000, 3800), "40 m": (7100, 7300, 7210), "20 m": (14150, 14350, 14250), "15 m": (21200, 21450, 21325)},
            3: {"80 m": (3600, 3900, 3750)}}
CW_IN = {2: {"160 m": (1800, 1840, 1820), "40 m": (7000, 7070, 7035)}, 3: {"160 m": (1800, 1840, 1820)}}
# PSK: shown on the radio in the upper sideband. The first two kilohertz belong to the slow ones, the faster ones are above.
PSK = {"160 m": 1838, "80 m": 3580, "40 m": 7040, "30 m": 10142, "20 m": 14070, "17 m": 18100, "15 m": 21070, "12 m": 24920, "10 m": 28120, "6 m": 50305, "2 m": 144138, "70 cm": 432088}
# RTTY: shown in the lower sideband, the signals are about 2 kHz below, clear of FT4 and FT2.
RTTY = {"160 m": 1843, "80 m": 3592, "40 m": 7047, "30 m": 10147, "20 m": 14090, "17 m": 18108, "15 m": 21085, "12 m": 24928, "10 m": 28085}
PSK_IN, RTTY_IN = {2: {"40 m": 7070}}, {2: {"40 m": 7087}}
# Pictures: the centres of activity in the band plans.
SSTV = {"80 m": 3735, "40 m": 7165, "20 m": 14230, "15 m": 21340, "10 m": 28680, "6 m": 50510}
# Digital voice with FreeDV: where its users meet.
FREEDV = {"80 m": 3643, "40 m": 7177, "20 m": 14236, "17 m": 18118, "15 m": 21313, "12 m": 24933, "10 m": 28330}
SSTV_IN = {2: {"80 m": 3845}}
VOICE = ("LSB", "USB", "AM", "AMN", "FM", "FMN")


def place(page, band, region=1, mode=""):
    """(Hz, low Hz, high Hz) or None if this has no place on this band. mode: FT8, FT4, FT2 or the kind of PSK."""
    if page in ("phone", "cw"):
        usual, own = (PHONE, PHONE_IN) if page == "phone" else (CW, CW_IN)
        entry = own.get(region, {}).get(band) or usual.get(band)
        return entry and tuple(round(khz * 1000) for khz in (entry[2], entry[0], entry[1]))
    if page == "ft":
        khz = ftx.DIAL[mode].get(band)
    elif page == "psk":
        khz = PSK_IN.get(region, {}).get(band) or PSK.get(band)
        khz = khz and khz + (0 if mode.endswith("31") else 2)
    elif page == "sstv":
        khz = SSTV_IN.get(region, {}).get(band) or SSTV.get(band)
    elif page == "freedv":
        khz = FREEDV.get(band)
    elif page == "js8":
        khz = js8.DIAL.get(band)
    elif page == "wspr":
        khz = beacon.dial(mode, band)
    else:
        khz = RTTY_IN.get(region, {}).get(band) or RTTY.get(band)
    return khz and (round(khz * 1000),) * 3


async def suit(rig, page, region=1, mode="", band="", stay=False):
    """Brings the radio where the page belongs. Returns an error word or ''.

    band: go there first. stay: the frequency was just chosen from a spot, only the mode has to suit.
    Whoever comes back to voice or CW and is there already stays where he is.
    """
    now, modes = rig.state, rig.caps["modes"] if rig.caps else []
    there = place(page, band or now["band"], region, mode)
    if stay and there and page in ("ft", "psk", "js8", "wspr") and 0 <= now["freq"] - there[0] < 3500:
        stay = False  # the spot tells the frequency of the signal, not that of the radio
    if page == "sstv" and not band and now["mode"] in ("FM", "FMN", "PKTFM"):
        return ""  # pictures from the space station or a repeater: everything is right as it is
    lower = band in BY_NAME and BY_NAME[band][4] == "LSB" or not band and now["band"] in BY_NAME and BY_NAME[now["band"]][4] == "LSB"
    wanted = {"phone": ("LSB", "USB") if lower else ("USB", "LSB"), "cw": ("CW", "CWR"), "rtty": ("PKTLSB", "PKTUSB", "LSB", "USB"),
              **dict.fromkeys(("sstv", "freedv"), ("PKTLSB", "LSB") if lower else ("PKTUSB", "USB"))}.get(page, ("PKTUSB", "USB"))
    fits = now["mode"] in (VOICE if page == "phone" else ("CW", "CWR") if page == "cw" else wanted[:1])
    if not band and page in ("phone", "cw") and fits and (stay or not there or there[1] <= now["freq"] <= there[2]):
        return ""
    if not there and band:
        word = await rig.command({"cmd": "band", "value": band})
        if word:
            return word
    usual = next((m for m in wanted if m in modes), None)
    # Voice where there is no voice, for example on 30 m: better leave everything as it is.
    if usual and not fits and not (page == "phone" and not there):
        word = await rig.command({"cmd": "mode", "value": usual})
        if word:
            return word
    if there and not stay and now["freq"] != there[0]:  # last, because some radios move a little when the mode changes
        return await rig.command({"cmd": "freq", "value": there[0]})
    return ""
