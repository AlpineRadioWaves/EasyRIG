"""The language of JS8Call: how a text becomes frames of 12 characters, and what the frames of the others say.

After Varicode.cpp, JSC.cpp and DecodedText.cpp of JS8Call (GPLv3, (C) 2018 Jordan Sherer KN4CRD and the JS8Call team). The list of
words in js8words.txt.gz comes from there, too. The tests compare it with what the original makes of the same texts.
"""

import functools
import gzip
import re
import unicodedata
from pathlib import Path

NORMAL, FAST, TURBO, SLOW, ULTRA = 0, 1, 2, 4, 8  # the speeds, numbered as in JS8Call
FIRST, LAST, DATA = 1, 2, 4  # the bits that go with a frame
HEARTBEAT, COMPOUND, COMPOUND_DIRECTED, DIRECTED, TEXT, UNKNOWN = 0, 1, 2, 3, 4, 255
LETTERS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ+-./?"
PACKED = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-+/?."
IN_CALLS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ /@"
COMMANDS = {" SNR?": 0, "?": 0, " DIT DIT": 1, " NACK": 2, " HEARING?": 3, " GRID?": 4, ">": 5, " STATUS?": 6, " STATUS": 7, " HEARING": 8, " MSG": 9, " MSG TO:": 10, " QUERY": 11,
            " QUERY MSGS": 12, " QUERY MSGS?": 12, " QUERY CALL": 13, " ACK": 14, " GRID": 15, " INFO?": 16, " INFO": 17, " FB": 18, " HW CPY?": 19, " SK": 20, " RR": 21, " QSL?": 22,
            " QSL": 23, " CMD": 24, " SNR": 25, " NO": 26, " YES": 27, " 73": 28, " HEARTBEAT SNR": 29, " AGN?": 30, " ": 31, "  ": 31}
NAMES = {}
for _name, _number in sorted(COMMANDS.items()):  # of two names for the same number the first one is shown
    NAMES.setdefault(_number, _name)
CHECKED = {5, 9, 10, 11, 12, 13, 24}  # what follows these ends with a checksum
COLLECTED = CHECKED | {15}
CQS = ["CQ CQ CQ", "CQ DX", "CQ QRP", "CQ CONTEST", "CQ FIELD", "CQ FD", "CQ CQ", "CQ"]
BASE, GRIDS = 37 * 36 * 10 * 27 ** 3, 180 * 180
USER_GRIDS, NO_GRID = GRIDS + 10, (1 << 15) - 1
GROUPS = ("<....> @ALLCALL @JS8NET @DX/NA @DX/SA @DX/EU @DX/AS @DX/AF @DX/OC @DX/AN @REGION/1 @REGION/2 @REGION/3 @GROUP/0 @GROUP/1 @GROUP/2 @GROUP/3 @GROUP/4 @GROUP/5 @GROUP/6 @GROUP/7 "
          "@GROUP/8 @GROUP/9 @COMMAND @CONTROL @NET @NTS @RESERVE/0 @RESERVE/1 @RESERVE/2 @RESERVE/3 @RESERVE/4 @APRSIS @RAGCHEW @JS8 @EMCOMM @ARES @MARS @AMRRON @RACES @RAYNET @RADAR @SKYWARN "
          "@CQ @HB @QSO @QSOPARTY @CONTEST @FIELDDAY @SOTA @IOTA @POTA @QRP @QRO").split()
KNOWN = {name: BASE + 1 + i for i, name in enumerate(GROUPS)}
KNOWN_BACK = {number: name for name, number in KNOWN.items()}
HUFFMAN = {" ": "01", "E": "100", "T": "1101", "A": "0011", "O": "11111", "I": "11100", "N": "10111", "S": "10100", "H": "00011", "R": "00000", "D": "111011", "L": "110011", "C": "110001",
           "U": "101101", "M": "101011", "W": "001011", "F": "001001", "G": "000101", "Y": "000011", "P": "1111011", "B": "1111001", ".": "1110100", "V": "1100101", "K": "1100100",
           "-": "1100001", "+": "1100000", "?": "1011001", "!": "1011000", '"': "1010101", "X": "1010100", "0": "0010101", "J": "0010100", "1": "0010001", "Q": "0010000", "2": "0001001",
           "Z": "0001000", "3": "0000101", "5": "0000100", "4": "11110101", "9": "11110100", "8": "11110001", "6": "11110000", "7": "11101011", "/": "11101010"}

_COMMAND = (r"(?P<cmd>\s?(?:AGN[?]|QSL[?]|HW CPY[?]|MSG TO[:]|SNR[?]|INFO[?]|GRID[?]|STATUS[?]|QUERY MSGS[?]|HEARING[?]|(?:(?:STATUS|HEARING|QUERY CALL|QUERY MSGS|QUERY|CMD|MSG|NACK|ACK|73|YES|NO|"
            r"HEARTBEAT SNR|SNR|QSL|RR|SK|FB|INFO|GRID|DIT DIT)(?=[ ]|$))|[?> ]))?")
_NUMBER = r"(?P<num>(?<=SNR)\s?[-+]?(?:3[01]|[0-2]?[0-9]))?"
_CALL = r"(?P<call>[@]?[A-Z0-9/]+)"
RE_DIRECTED = re.compile("^" + _CALL + _COMMAND + _NUMBER)
RE_HEARTBEAT = re.compile(r"^\s*(?:[@](?:ALLCALL|HB)\s+)?(?P<type>CQ CQ CQ|CQ DX|CQ QRP|CQ CONTEST|CQ FIELD|CQ FD|CQ CQ|CQ|HB|HEARTBEAT(?!\s+SNR))(?:\s(?P<grid>[A-R]{2}[0-9]{2}))?\b")
RE_COMPOUND = re.compile(r"^\s*[`]" + _CALL + r"(?P<grid>\s?[A-R]{2}[0-9]{2})?" + _COMMAND + _NUMBER)
RE_BASE = re.compile(r"\b(?:[0-9A-Z])?(?:[0-9A-Z])(?:[0-9])(?:[A-Z])?(?:[A-Z])?(?:[A-Z])?(?:/P)?\b")
RE_LONG = re.compile(r"(?:[@]?|\b)[A-Z0-9/@][A-Z0-9/]{0,2}[/]?[A-Z0-9/]{0,3}[/]?[A-Z0-9/]{0,3}\b")
RE_PACK = re.compile(r"[0-9A-Z ][0-9A-Z][0-9][A-Z ][A-Z ][A-Z ]")
RE_MIXED = re.compile(r"[0-9][A-Z]|[A-Z][0-9]")
RE_GRID = re.compile(r"[A-X]{2}[0-9]{2}")


def clean(text):
    """As the text will be sent: capitals, no umlauts. None if there is something in it that cannot be sent."""
    for old, new in (("ß", "ss"), ("ẞ", "SS"), ("Ä", "AE"), ("Ö", "OE"), ("Ü", "UE"), ("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("æ", "ae"), ("Æ", "AE"), ("ø", "oe"), ("Ø", "OE"), ("å", "aa"), ("Å", "AA"),
                     ("ł", "l"), ("Ł", "L"), ("đ", "d"), ("Đ", "D"), ("–", "-"), ("—", "-"), ("−", "-"), ("„", '"'), ("“", '"'), ("”", '"'), ("‚", "'"), ("‘", "'"), ("’", "'"), ("…", "...")):
        text = text.replace(old, new)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).upper()
    text = re.sub(r"\s+", " ", text).strip()
    return text if all(" " <= c <= "~" and c not in "`\\" for c in text) else None


# -- the list of words ----------------------------------------------------------

@functools.lru_cache(maxsize=1)
def words():
    """(all words, their numbers, the length of the longest one)"""
    every = gzip.decompress((Path(__file__).parent / "js8words.txt.gz").read_bytes()).decode("latin-1").split("\0")
    numbers = {}
    for i, word in enumerate(every):
        numbers.setdefault(word, i)
    return every, numbers, max(map(len, every))


def _code(number, space):
    """Four bits for a step, one more behind the last one that tells whether a space follows."""
    out, rest = format((number % 7 << 1) + space, "05b"), number // 7
    while rest > 0:
        rest -= 1
        out = format(rest % 9 + 7, "04b") + out
        rest //= 9
    return out


def compress(text):
    """A list of (bits, how many characters they stand for)."""
    _, numbers, longest = words()
    out, parts = [], text.split(" ")
    for i, word in enumerate(parts):
        last, blank = i == len(parts) - 1, False
        if not word and not last:
            word, blank = " ", True
        while word:
            size = next((n for n in range(min(longest, len(word)), 0, -1) if word[:n] in numbers), 0)
            if not size:
                break
            number, word = numbers[word[:size]], word[size:]
            space = not word and not blank and not last
            out.append((_code(number, space), size + space))
    return out


_STARTS = [0]
for _i in range(7):
    _STARTS.append(_STARTS[-1] + 7 * 9 ** _i)


def expand(bits):
    every, out, at, value, steps = words()[0], [], 0, 0, 0
    while at + 4 <= len(bits):
        step = int(bits[at:at + 4], 2)
        at += 4
        if step >= 7:
            value, steps = value * 9 + step - 7, steps + 1
            if steps > 7:
                break
            continue
        number = value * 7 + step + _STARTS[steps]
        if number >= len(every):
            break
        out.append(every[number])
        if bits[at:at + 1] == "1":
            out.append(" ")
        at, value, steps = at + 1, 0, 0
    return "".join(out)


# -- packing ----------------------------------------------------------------------

def pack72(bits):
    return "".join(PACKED[int(bits[i:i + 6], 2)] for i in range(0, 72, 6))


def unpack72(frame):
    return "".join(format(PACKED.index(c), "06b") for c in frame)


def _filled(bits):
    return bits + "0" + "1" * (71 - len(bits)) if len(bits) < 72 else bits


def checksum(text):
    """CRC-16 KERMIT as three characters."""
    crc = 0
    for byte in text.encode("latin-1", "replace"):
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ 0x8408 if crc & 1 else crc >> 1
    return LETTERS[crc // 1681] + LETTERS[crc % 1681 // 41] + LETTERS[crc % 41]


def pack_call(call):
    """(number, with /P). The number is 0 if the call does not fit."""
    call = call.upper().strip()
    if call in KNOWN:
        return KNOWN[call], False
    portable = call.endswith("/P")
    call = call[:-2] if portable else call
    if call.startswith("3DA0"):
        call = "3D0" + call[4:]
    if re.match("3X[A-Z]", call):
        call = "Q" + call[2:]
    if not 2 <= len(call) <= 6:
        return 0, portable
    forms = [call] + {2: [" %s   "], 3: [" %s  ", "%s   "], 4: [" %s ", "%s  "], 5: [" %s", "%s "]}.get(len(call), [])
    fits = [m[0] for m in (RE_PACK.search(f % call if "%" in f else f) for f in forms) if m]
    if not fits:
        return 0, portable
    a, b, c, d, e, f = (IN_CALLS.index(ch) for ch in fits[-1])
    return ((((a * 36 + b) * 10 + c) * 27 + d - 10) * 27 + e - 10) * 27 + f - 10, portable


def unpack_call(number, portable):
    if number in KNOWN_BACK:
        return KNOWN_BACK[number]
    tail = ""
    for _ in range(3):
        number, one = divmod(number, 27)
        tail = IN_CALLS[one + 10] + tail
    number, digit = divmod(number, 10)
    number, second = divmod(number, 36)
    if number >= len(IN_CALLS):
        return ""
    call = IN_CALLS[number] + IN_CALLS[second] + IN_CALLS[digit] + tail
    if call.startswith("3D0"):
        call = "3DA0" + call[3:]
    if re.match("Q[A-Z]", call):
        call = "3X" + call[1:]
    return call.strip() + ("/P" if portable else "")


_PLACES = (38, 38, 38, 2, 38, 38, 38, 2, 38, 38, 38)


def pack_long(call):
    word = re.sub("[^A-Z0-9 /@]", "", call)
    for at in (3, 7):
        if len(word) > at and word[at] != "/":
            word = word[:at] + " " + word[at:]
    value = 0
    for place, ch in zip(_PLACES, word[:11].ljust(11)):
        value = value * place + (ch == "/" if place == 2 else IN_CALLS.index(ch))
    return value


def unpack_long(value):
    out = ""
    for place in reversed(_PLACES[1:]):
        value, one = divmod(value, place)
        out = ("/" if one else " ") + out if place == 2 else IN_CALLS[one] + out
    return (IN_CALLS[value % 39] + out).replace(" ", "")


def is_plain(call):
    return bool(RE_BASE.fullmatch(call))


def is_long(call):
    """A call that needs a frame of its own: with a prefix or suffix, or the name of a group."""
    if call in KNOWN or is_plain(call) or not RE_LONG.fullmatch(call) or len(call) - call.count("/") > 9:
        return False
    if "/" in call:
        return call.split("/")[0] not in KNOWN
    return call.startswith("@") or len(call) > 2 and bool(RE_MIXED.search(call))


def is_call(call):
    return call in KNOWN or is_plain(call) and len(call) > 2 and bool(RE_MIXED.search(call)) or is_long(call)


def pack_grid(grid):
    east, north = ord(grid[0]) - 65, ord(grid[1]) - 65
    # The original counts from the other side and rounds towards zero.
    west = 180 - 20 * east - 2 * int(grid[2]) - 5 * 12.5 / 60
    return (int(west) + 180) // 2 * 180 + int(-90 + 10 * north + int(grid[3]) + 2.5 * 12.5 / 60 + 90)


def unpack_grid(number):
    if number > GRIDS:
        return ""
    north, west = number % 180, number // 180 * 2 - 178
    a = int(60 * (180 - (west - 360 if west > 180 else west)) / 5)
    b = int(60 * north / 2.5)
    return chr(65 + a // 240) + chr(65 + b // 240) + str(a % 240 // 24) + str(b % 240 // 24)


def _signed(value):
    return "%+03d" % value


def _pack_command(cmd, number):
    code = COMMANDS[cmd]
    return (1 << 7) + ((code == 29) << 6) + number if code in (25, 29) else code


def _pack_number(text):
    return max(-30, min(31, int(text))) + 31 if text and text.strip() else 0


def _pack_compound(call, kind, extra, three):
    value = pack_long(call)
    return pack72(format(kind, "03b") + format(value, "050b") + format(extra >> 5, "011b") + format(extra & 31, "05b") + format(three, "03b")) if value else ""


def _heartbeat(text, me):
    m = RE_HEARTBEAT.match(text)
    if not m or not me:
        return "", 0
    extra, cq = pack_grid(m["grid"]) if m["grid"] else NO_GRID, m["type"].startswith("CQ")
    return _pack_compound(me, HEARTBEAT, extra | (cq << 15), CQS.index(m["type"]) if cq else 0), m.end()


def _compound(text):
    m = RE_COMPOUND.match(text)
    if not m:
        return "", 0
    kind, extra = COMPOUND, NO_GRID
    if m["cmd"] in COMMANDS:
        kind, extra = COMPOUND_DIRECTED, USER_GRIDS + _pack_command(m["cmd"], _pack_number(m["num"]))
    elif m["grid"]:
        extra = pack_grid(m["grid"].strip())
    return _pack_compound(m["call"], kind, extra, 0), m.end()


def _directed(text, me):
    """(frame, to, command, number, how many characters)"""
    m = RE_DIRECTED.match(text)
    if not m or not m["cmd"] or m["call"] == me or not is_call(m["call"]) or m["cmd"] not in COMMANDS and m["cmd"].strip() not in COMMANDS:
        return "", "", "", "", 0
    source, from_p = pack_call("<....>" if is_long(me) else me)
    to, to_p = pack_call("<....>" if is_long(m["call"]) else m["call"])
    if not source or not to:
        return "", "", "", "", 0
    cmd = m["cmd"] if m["cmd"] in COMMANDS and m["cmd"].strip() not in COMMANDS else m["cmd"].strip()
    bits = "011" + format(source, "028b") + format(to, "028b") + format(COMMANDS[cmd] % 32, "05b") + str(int(from_p)) + str(int(to_p)) + format(_pack_number(m["num"]), "06b")
    return pack72(bits), m["call"], cmd, m["num"] or "", m.end()


def _text(text, plain):
    """(frame, how many characters). plain: only for the normal speed, there the first two bits tell what it is."""
    def fill(bits, pieces):
        count = 0
        for piece, size in pieces:
            if len(bits) + len(piece) >= 72:
                break
            bits, count = bits + piece, count + size
        return pack72(_filled(bits)), count

    if not plain:
        return fill("", compress(text[:80]))
    short = fill("11", compress(text[:80]))
    if all(c in HUFFMAN for c in text):
        other = fill("10", [(HUFFMAN[c], 1) for c in text[:60]])
        if other[1] > short[1]:
            return other
    return short


def frames(text, me, grid="", to="", speed=NORMAL):
    """What is sent for this text: a list of (12 characters, bits). to: who it is for, if the text does not say so itself."""
    line, out, directed, data = text, [], False, False
    if line.startswith((me + ":", me + " ")):
        line = line[len(me) + 1:].lstrip()
    if to and not line.startswith(to) and not line.startswith(("@ALLCALL", "CQ", "HB")):
        first = line.split(" ")[0].rstrip("?>:")
        if not (len(first) > 3 and is_call(first) and not RE_GRID.search(first)):
            line = "%s %s" % (to, line)
    while line:
        beat, beat_size = _heartbeat(line, me)
        pair, whom, cmd, number, pair_size = _directed(line, me)
        if not out and not to and not whom and not beat_size and me not in line:
            line = "%s: %s" % (me, line)  # everybody has to say who he is
        if not directed and not data and beat_size:
            out.append([beat, 0])
            line = line[beat_size:]
            directed = data = True  # nothing but text can follow
            line = line.lstrip() and line
            continue
        if not directed and not data and pair_size:
            directed = True
            if is_long(me) or is_long(whom):
                out.append([_compound("`%s %s" % (me, grid))[0], 0])
                out.append([_compound("`%s%s%s" % (whom, cmd, number))[0], 0])
            else:
                out.append([pair, 0])
            line = line[pair_size:]
            if line and (" " in cmd or COMMANDS[cmd] in COLLECTED):
                line = line.lstrip()
                if line and COMMANDS[cmd] in CHECKED and not (whom == "@APRSIS" and cmd in (" MSG", " MSG TO:")):
                    line += " " + checksum(line)
            continue
        frame, size = _text(line, speed == NORMAL)
        if not size:
            break
        data = True
        out.append([frame, 0 if speed == NORMAL else DATA])
        line = line[size:]
    if out:
        out[0][1] |= FIRST
        out[-1][1] |= LAST
    return [tuple(f) for f in out]


# -- what the others send --------------------------------------------------------------

def read(frame, bits):
    """One frame: kind, text as JS8Call shows it, and where known de, to, cmd, value, grid."""
    nothing = {"kind": UNKNOWN, "text": "", "de": "", "to": "", "cmd": "", "value": "", "grid": ""}
    if len(frame) != 12 or any(c not in PACKED[:64] for c in frame):
        return nothing
    b = unpack72(frame)
    if bits & DATA:
        return {**nothing, "kind": TEXT, "text": expand(b[:b.rfind("0")])}
    if b[0] == "1":
        body = b[2:b.rfind("0")]
        if b[1] == "1":
            return {**nothing, "kind": TEXT, "text": expand(body)}
        out, back = "", {v: k for k, v in HUFFMAN.items()}
        while body:
            size = next((n for n in range(2, 9) if body[:n] in back), 0)
            if not size or size > len(body):
                break
            out, body = out + back[body[:size]], body[size:]
        return {**nothing, "kind": TEXT, "text": out}
    kind = int(b[:3], 2)
    if kind == DIRECTED:
        de, to, cmd = unpack_call(int(b[3:31], 2), b[64] == "1"), unpack_call(int(b[31:59], 2), b[65] == "1"), NAMES[int(b[59:64], 2)]
        number = int(b[66:], 2)
        value = "" if not number else _signed(number - 31) if COMMANDS[cmd] in (25, 29) else str(number - 31)
        return {**nothing, "kind": kind, "de": de, "to": to, "cmd": cmd, "value": value, "text": "%s: %s%s%s " % (de, to, cmd, " " + value if value else "")}
    call, extra, three = unpack_long(int(b[3:53], 2)), int(b[53:69], 2), int(b[69:], 2)
    if kind == HEARTBEAT:
        cq, grid = extra >> 15, unpack_grid(extra & NO_GRID)
        what = CQS[three] if cq else "HEARTBEAT"
        return {**nothing, "kind": kind, "de": call, "to": "@ALLCALL" if cq else "@HB", "cmd": " " + what, "grid": grid, "text": "%s: %s %s %s " % (call, "@ALLCALL" if cq else "@HB", what, grid)}
    if extra <= GRIDS:
        return {**nothing, "kind": kind, "de": call, "grid": unpack_grid(extra), "text": call + ": " if kind == COMPOUND else "%s %s " % (call, unpack_grid(extra))}
    if kind == COMPOUND or not USER_GRIDS <= extra < NO_GRID:
        return {**nothing, "kind": kind, "de": call, "text": call + (": " if kind == COMPOUND else " ")}
    code = extra - USER_GRIDS & 255
    cmd = NAMES[29 if code >> 6 & 1 else 25] if code >> 7 else NAMES.get(code, "")
    value = _signed((code & 63) - 31) if code >> 7 else ""  # -31: no number
    return {**nothing, "kind": kind, "to": call, "cmd": cmd, "value": value, "text": "%s%s%s " % (call, cmd, " " + value if value else "")}
