"""Zero-dependency pure-Python QR Code Model 2 generator emitting clean inline SVG.

Used by host/server.py's /pair page so the browser never makes any external CDN
request (preventing token/pairing leaks). Implements ISO/IEC 18004 Byte mode for
Versions 1..20 at Error Correction Level M (15% recovery, falling back to Level L
if payload exceeds V20-M capacity), with Reed-Solomon ECC, block interleaving,
all 8 mask patterns scored by standard penalty rules, and 4-module quiet zone.
"""
from __future__ import annotations

from typing import Optional

# Galois Field GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator_poly(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data):]


# ISO/IEC 18004 Table 9: (ec_codewords_per_block, [(num_blocks, data_cw_per_block), ...])
# Error Correction Level M (format bits 00) and Level L (format bits 01) for Versions 1..20.
_EC_TABLE: dict[str, dict[int, tuple[int, list[tuple[int, int]]]]] = {
    "M": {
        1: (10, [(1, 16)]),
        2: (16, [(1, 28)]),
        3: (26, [(1, 44)]),
        4: (18, [(2, 32)]),
        5: (24, [(2, 43)]),
        6: (16, [(4, 27)]),
        7: (18, [(4, 31)]),
        8: (22, [(2, 38), (2, 39)]),
        9: (22, [(3, 36), (2, 37)]),
        10: (26, [(4, 43), (1, 44)]),
        11: (30, [(1, 50), (4, 51)]),
        12: (22, [(6, 36), (2, 37)]),
        13: (22, [(8, 37), (1, 38)]),
        14: (24, [(4, 40), (5, 41)]),
        15: (24, [(5, 41), (5, 42)]),
        16: (28, [(7, 45), (3, 46)]),
        17: (28, [(10, 46), (1, 47)]),
        18: (26, [(9, 43), (4, 44)]),
        19: (26, [(3, 44), (11, 45)]),
        20: (26, [(3, 41), (13, 42)]),
    },
    "L": {
        1: (7, [(1, 19)]),
        2: (10, [(1, 34)]),
        3: (15, [(1, 55)]),
        4: (20, [(1, 80)]),
        5: (26, [(1, 108)]),
        6: (18, [(2, 68)]),
        7: (20, [(2, 78)]),
        8: (24, [(2, 97)]),
        9: (30, [(2, 116)]),
        10: (18, [(2, 68), (2, 69)]),
        11: (20, [(4, 81)]),
        12: (24, [(2, 92), (2, 93)]),
        13: (26, [(4, 107)]),
        14: (30, [(3, 115), (1, 116)]),
        15: (22, [(5, 87), (1, 88)]),
        16: (24, [(5, 98), (1, 99)]),
        17: (28, [(1, 107), (5, 108)]),
        18: (30, [(5, 120), (1, 121)]),
        19: (28, [(3, 113), (4, 114)]),
        20: (28, [(3, 107), (5, 108)]),
    },
}

_EC_FORMAT_BITS = {"L": 0b01, "M": 0b00}

# ISO/IEC 18004 Annex E: Alignment pattern center coordinates for Versions 1..20.
_ALIGNMENT_COORDS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
    11: [6, 30, 54],
    12: [6, 32, 58],
    13: [6, 34, 62],
    14: [6, 26, 46, 66],
    15: [6, 26, 48, 70],
    16: [6, 26, 50, 74],
    17: [6, 30, 54, 78],
    18: [6, 30, 56, 82],
    19: [6, 30, 58, 86],
    20: [6, 34, 62, 90],
}

_REMAINDER_BITS: dict[int, int] = {
    1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7,
    7: 0, 8: 0, 9: 0, 10: 0, 11: 0, 12: 0, 13: 0,
    14: 3, 15: 3, 16: 3, 17: 3, 18: 3, 19: 3, 20: 3,
}


def _select_version(byte_len: int, prefer_level: str = "M") -> tuple[int, str]:
    levels = [prefer_level] + [lv for lv in ("M", "L") if lv != prefer_level]
    for level in levels:
        for ver in range(1, 21):
            _, groups = _EC_TABLE[level][ver]
            total_data_cw = sum(cnt * cw for cnt, cw in groups)
            count_bits = 8 if ver <= 9 else 16
            header_bits = 4 + count_bits
            max_bytes = (total_data_cw * 8 - header_bits) // 8
            if byte_len <= max_bytes:
                return ver, level
    raise ValueError(f"QR payload too large ({byte_len} bytes; max supported is V20-L)")


def _encode_data_codewords(payload: bytes, ver: int, total_data_cw: int) -> list[int]:
    bits: list[int] = []

    def append_bits(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Byte mode indicator = 0100
    append_bits(0b0100, 4)
    count_bits = 8 if ver <= 9 else 16
    append_bits(len(payload), count_bits)
    for b in payload:
        append_bits(b, 8)

    cap_bits = total_data_cw * 8
    term_len = min(4, cap_bits - len(bits))
    append_bits(0, term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw: list[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for j in range(8):
            byte_val = (byte_val << 1) | bits[i + j]
        cw.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(cw) < total_data_cw:
        cw.append(pad_bytes[pad_idx & 1])
        pad_idx += 1
    return cw


def _interleave_blocks(data_cw: list[int], ver: int, level: str) -> list[int]:
    ec_per_block, groups = _EC_TABLE[level][ver]
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    pos = 0
    for count, block_len in groups:
        for _ in range(count):
            blk = data_cw[pos : pos + block_len]
            pos += block_len
            data_blocks.append(blk)
            ec_blocks.append(_rs_remainder(blk, ec_per_block))

    out: list[int] = []
    max_data_len = max(len(b) for b in data_blocks)
    for i in range(max_data_len):
        for blk in data_blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_per_block):
        for ec in ec_blocks:
            out.append(ec[i])
    return out


def _format_bits(level: str, mask: int) -> int:
    data = (_EC_FORMAT_BITS[level] << 3) | (mask & 0x7)
    rem = data << 10
    gen = 0b10100110111
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _version_bits(ver: int) -> int:
    rem = ver << 12
    gen = 0b1111100100101
    for bit in range(17, 11, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 12)
    return (ver << 12) | rem


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty_score(mat: list[list[bool]]) -> int:
    n = len(mat)
    score = 0

    # Rule 1: 5+ consecutive same-color modules in row/col
    for is_col in (False, True):
        for i in range(n):
            run_color = None
            run_len = 0
            for j in range(n):
                val = mat[j][i] if is_col else mat[i][j]
                if val == run_color:
                    run_len += 1
                else:
                    if run_len >= 5:
                        score += 3 + (run_len - 5)
                    run_color = val
                    run_len = 1
            if run_len >= 5:
                score += 3 + (run_len - 5)

    # Rule 2: 2x2 blocks of same color
    for r in range(n - 1):
        row0 = mat[r]
        row1 = mat[r + 1]
        for c in range(n - 1):
            v = row0[c]
            if v == row0[c + 1] == row1[c] == row1[c + 1]:
                score += 3

    # Rule 3: finder-like patterns 1:1:3:1:1 preceded/followed by 4 light modules
    pat_a = (True, False, True, True, True, False, True, False, False, False, False)
    pat_b = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(n):
        row = mat[r]
        for c in range(n - 10):
            seg = tuple(row[c : c + 11])
            if seg == pat_a or seg == pat_b:
                score += 40
    for c in range(n):
        for r in range(n - 10):
            seg = tuple(mat[r + k][c] for k in range(11))
            if seg == pat_a or seg == pat_b:
                score += 40

    # Rule 4: dark module balance
    dark = sum(1 for row in mat for v in row if v)
    total = n * n
    k = abs((dark * 20 - total * 10)) // total
    score += k * 10
    return score


def _build_base_matrix(ver: int) -> tuple[list[list[bool]], list[list[bool]]]:
    n = 17 + 4 * ver
    mat = [[False] * n for _ in range(n)]
    func = [[False] * n for _ in range(n)]

    def set_func(r: int, c: int, val: bool) -> None:
        if 0 <= r < n and 0 <= c < n:
            mat[r][c] = val
            func[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if 0 <= r < n and 0 <= c < n:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, in_outer and (on_border or in_center))

    # Timing patterns
    for i in range(8, n - 8):
        bit = (i % 2) == 0
        set_func(6, i, bit)
        set_func(i, 6, bit)

    # Alignment patterns (skip only the 3 corners overlapping the finder patterns)
    coords = _ALIGNMENT_COORDS[ver]
    for i_r, ar in enumerate(coords):
        for i_c, ac in enumerate(coords):
            if (i_r == 0 and i_c == 0) or (i_r == 0 and i_c == len(coords) - 1) or (i_r == len(coords) - 1 and i_c == 0):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dist = max(abs(dr), abs(dc))
                    set_func(ar + dr, ac + dc, dist != 1)

    # Dark module
    set_func(n - 8, 8, True)

    # Reserve format info strips
    for i in range(9):
        if i != 6:
            func[8][i] = True
            func[i][8] = True
    for i in range(8):
        func[8][n - 1 - i] = True
        func[n - 1 - i][8] = True

    # Version info blocks (Version >= 7)
    if ver >= 7:
        vbits = _version_bits(ver)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r = i // 3
            c = n - 11 + (i % 3)
            set_func(r, c, bit)
            set_func(c, r, bit)

    return mat, func


def _apply_format_bits(mat: list[list[bool]], level: str, mask: int) -> None:
    n = len(mat)
    fb = _format_bits(level, mask)
    # Bit 14 -> MSB, Bit 0 -> LSB
    coords_a = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    coords_b = [
        (n - 1, 8), (n - 2, 8), (n - 3, 8), (n - 4, 8), (n - 5, 8), (n - 6, 8), (n - 7, 8),
        (8, n - 8), (8, n - 7), (8, n - 6), (8, n - 5), (8, n - 4), (8, n - 3), (8, n - 2), (8, n - 1),
    ]
    for i in range(15):
        bit = bool((fb >> (14 - i)) & 1)
        r1, c1 = coords_a[i]
        r2, c2 = coords_b[i]
        mat[r1][c1] = bit
        mat[r2][c2] = bit


def generate_qr_matrix(text: str, ec_level: str = "M") -> list[list[bool]]:
    """Encode UTF-8 text into a standard QR Code Model 2 boolean matrix."""
    payload = text.encode("utf-8")
    ver, level = _select_version(len(payload), prefer_level=ec_level)
    _, groups = _EC_TABLE[level][ver]
    total_data_cw = sum(cnt * cw for cnt, cw in groups)

    data_cw = _encode_data_codewords(payload, ver, total_data_cw)
    codewords = _interleave_blocks(data_cw, ver, level)

    bitstream: list[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bitstream.append(bool((cw >> shift) & 1))
    bitstream.extend([False] * _REMAINDER_BITS[ver])

    base_mat, func = _build_base_matrix(ver)
    n = len(base_mat)

    # Zigzag placement from bottom-right
    bit_idx = 0
    upward = True
    col = n - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if upward else range(n)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    base_mat[r][c] = bitstream[bit_idx] if bit_idx < len(bitstream) else False
                    bit_idx += 1
        upward = not upward
        col -= 2

    best_mat: Optional[list[list[bool]]] = None
    best_score = 1 << 30
    for mask in range(8):
        cand = [row[:] for row in base_mat]
        for r in range(n):
            for c in range(n):
                if not func[r][c] and _mask_condition(mask, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format_bits(cand, level, mask)
        sc = _penalty_score(cand)
        if sc < best_score:
            best_score = sc
            best_mat = cand

    assert best_mat is not None
    return best_mat


def render_qr_svg(
    text: str,
    *,
    quiet_zone: int = 4,
    dark_color: str = "#111113",
    light_color: str = "#ffffff",
    size_px: int = 240,
    ec_level: str = "M",
) -> str:
    """Render a crisp, zero-external-dependency inline <svg> QR code."""
    mat = generate_qr_matrix(text, ec_level=ec_level)
    n = len(mat)
    qz = max(2, int(quiet_zone))
    total = n + 2 * qz

    # Combine horizontal runs of dark modules per row to keep SVG compact and crisp
    path_parts: list[str] = []
    for r, row in enumerate(mat):
        c = 0
        while c < n:
            if not row[c]:
                c += 1
                continue
            start = c
            while c < n and row[c]:
                c += 1
            run = c - start
            path_parts.append(f"M{start + qz} {r + qz}h{run}v1h-{run}z")

    d_attr = "".join(path_parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{int(size_px)}" height="{int(size_px)}" role="img" '
        f'aria-label="nn-remote pairing QR code" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="{light_color}"/>'
        f'<path d="{d_attr}" fill="{dark_color}"/>'
        f"</svg>"
    )
