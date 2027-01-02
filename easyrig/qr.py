"""A QR code as rows of 0 and 1, for the key of an authenticator app. Only what is needed for it: bytes, error correction M,
versions 1 to 10 (up to 213 characters). After ISO/IEC 18004."""

import struct
import zlib

# Of each version: the error correction words of a block, and the blocks as (number, data words in each).
BLOCKS = {1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]), 6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]), 10: (26, [(4, 43), (1, 44)])}
MARKS = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46), 10: (6, 28, 50)}
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = EXP[_i + 255] = _x
    LOG[_x] = _i
    _x = _x << 1 ^ (0x11D if _x & 128 else 0)
MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3, lambda r, c: (r // 2 + c // 3) % 2,
         lambda r, c: r * c % 2 + r * c % 3, lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2)


def _check(data, count):
    """Reed-Solomon"""
    poly = [1]
    for i in range(count):
        poly = [a ^ (EXP[LOG[b] + i] if b else 0) for a, b in zip(poly + [0], [0] + poly)]
    rest = list(data) + [0] * count
    for i in range(len(data)):
        if rest[i]:
            factor = LOG[rest[i]]
            for k, p in enumerate(poly):
                rest[i + k] ^= EXP[LOG[p] + factor]
    return rest[-count:]


def _words(raw, version):
    count, groups = BLOCKS[version]
    room = sum(n * size for n, size in groups)
    bits = "0100" + format(len(raw), "016b" if version > 9 else "08b") + "".join(format(b, "08b") for b in raw)
    bits += "0" * min(4, room * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(room - len(data))]
    blocks, at = [], 0
    for n, size in groups:
        for _ in range(n):
            blocks.append(data[at:at + size])
            at += size
    checks = [_check(b, count) for b in blocks]
    out = [b[i] for i in range(max(map(len, blocks))) for b in blocks if i < len(b)]
    return out + [c[i] for i in range(count) for c in checks]


def _remainder(value, poly, length):
    value <<= length
    for i in range(value.bit_length() - 1, length - 1, -1):
        if value >> i & 1:
            value ^= poly << i - length
    return value


def _penalty(grid):
    size, cost = len(grid), 0
    for lines in (grid, [list(x) for x in zip(*grid)]):
        for line in lines:
            text = "".join(map(str, line))
            for run in text.replace("01", "0 1").replace("10", "1 0").split():
                cost += len(run) - 2 if len(run) > 4 else 0
            cost += 40 * sum(text.startswith(x, i) for x in ("10111010000", "00001011101") for i in range(size - 10))
    cost += 3 * sum(grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1] for r in range(size - 1) for c in range(size - 1))
    return cost + 10 * int(abs(sum(map(sum, grid)) * 20 / size ** 2 - 10))


def encode(text):
    raw = text.encode()
    version = next((v for v, (_, groups) in BLOCKS.items() if len(raw) + (3 if v > 9 else 2) <= sum(n * size for n, size in groups)), None)
    if not version:
        raise ValueError("too long")
    size = 17 + 4 * version
    grid = [[None] * size for _ in range(size)]

    def put(row, column, high, wide, dark):
        for r in range(high):
            for c in range(wide):
                if 0 <= row + r < size and 0 <= column + c < size:
                    grid[row + r][column + c] = int(dark(r, c))

    for row, column in ((0, 0), (0, size - 7), (size - 7, 0)):  # the three corners with their white frame
        put(row - 1, column - 1, 9, 9, lambda r, c: max(abs(r - 4), abs(c - 4)) in (0, 1, 3))
    for row in MARKS[version]:
        for column in MARKS[version]:
            if grid[row][column] is None:
                put(row - 2, column - 2, 5, 5, lambda r, c: max(abs(r - 2), abs(c - 2)) != 1)
    for i in range(8, size - 8):
        grid[6][i] = grid[i][6] = 1 - i % 2
    if version > 6:
        bits = version << 12 | _remainder(version, 0x1F25, 12)
        for i in range(18):
            grid[i // 3][size - 11 + i % 3] = grid[size - 11 + i % 3][i // 3] = bits >> i & 1

    def form(target, mask):
        bits = (mask << 10 | _remainder(mask, 0x537, 10)) ^ 0x5412  # 00: error correction M
        for i in range(15):
            bit = bits >> i & 1
            target[i if i < 6 else i + 1 if i < 8 else size - 15 + i][8] = bit
            target[8][size - 1 - i if i < 8 else 7 if i == 8 else 14 - i] = bit
        target[size - 8][8] = 1

    form(grid, 0)
    free = [(r, c) for k, right in enumerate(c if c > 6 else c - 1 for c in range(size - 1, 0, -2)) for r in (range(size) if k % 2 else range(size - 1, -1, -1)) for c in (right, right - 1) if grid[r][c] is None]
    bits = [word >> i & 1 for word in _words(raw, version) for i in range(7, -1, -1)]
    best = None
    for number, mask in enumerate(MASKS):
        now = [row[:] for row in grid]
        for i, (r, c) in enumerate(free):
            now[r][c] = (bits[i] if i < len(bits) else 0) ^ (not mask(r, c))
        form(now, number)
        cost = _penalty(now)
        if best is None or cost < best[0]:
            best = cost, now
    return ["".join(map(str, row)) for row in best[1]]


def png(rows, scale=8):
    """The same as a picture, with the white edge that it needs."""
    wide = (len(rows) + 8) * scale
    line = lambda dots: b"\0" + bytes(0 if d == "1" else 255 for d in "0000" + dots + "0000" for _ in range(scale))
    body = b"".join(line(r) * scale for r in ["0" * len(rows)] * 4 + rows + ["0" * len(rows)] * 4)
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", wide, wide, 8, 0, 0, 0, 0)) + part(b"IDAT", zlib.compress(body, 9)) + part(b"IEND", b"")
