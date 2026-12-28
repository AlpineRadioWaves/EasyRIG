"""Characters of PSK: letters beyond ASCII arrive in two ways, from fldigi as UTF-8 and from others as in Western Europe."""

import unicodedata

SAME = {"„": '"', "“": '"', "”": '"', "‚": "'", "‘": "'", "’": "'", "–": "-", "—": "-", "…": "...", "€": "EUR", "\t": " ", "\r": ""}


def clean(text):
    """As it can be sent; None if there is something in it that has no code."""
    out = ""
    for char in unicodedata.normalize("NFC", str(text)):
        char = SAME.get(char, char)
        if any(ord(c) > 255 for c in char):  # č becomes c
            char = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))
        if any(ord(c) > 255 or (ord(c) < 32 and c != "\n") or 126 < ord(c) < 160 for c in char):
            return None
        out += char
    return out


class Reader:
    def __init__(self):
        self.lead = 0

    def feed(self, byte):
        lead, self.lead = self.lead, 0
        if lead:
            if 0x80 <= byte < 0xC0:
                return bytes((lead, byte)).decode("utf-8")
            return chr(lead) + self.feed(byte)
        if byte in (0xC2, 0xC3):
            self.lead = byte
            return ""
        if byte in (10, 13):
            return "\n"
        return chr(byte) if 32 <= byte < 127 or byte >= 160 else ""
