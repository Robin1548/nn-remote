"""纯 Python 零依赖 QR Code Model 2 (ISO/IEC 18004) 编码器。

特性：
- 完整支持 Version 1 ~ 40（模块尺寸 21x21 ~ 177x177），自动按载荷长度选最小版本
- 支持全部 4 个纠错等级：L (~7%) / M (~15%) / Q (~25%) / H (~30%)
- GF(256) (0x11D) Reed-Solomon 纠错编码与标准多块交错
- BCH(15,5) 格式信息（掩码 0x5412）与 BCH(18,6) 版本信息（Version >= 7）
- 全部 8 种数据掩码与 ISO/IEC 18004 四项惩罚规则自动评优
- 内置 SVG、ASCII 与 tkinter Canvas 高清圆角衬垫渲染工具
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

# 纠错等级定义：名称 -> (表索引, 格式信息 2-bit 编码)
EC_LEVELS: dict[str, tuple[int, int]] = {
    "L": (0, 1),  # 01
    "M": (1, 0),  # 00
    "Q": (2, 3),  # 11
    "H": (3, 2),  # 10
}

# ISO/IEC 18004 Table 9：每个纠错块的纠错码字数（索引 1..40）
ECC_CODEWORDS_PER_BLOCK: tuple[tuple[int, ...], ...] = (
    # L
    (0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28,
     28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    # M
    (0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26,
     26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    # Q
    (0, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26,
     30, 28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    # H
    (0, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26,
     28, 30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
)

# ISO/IEC 18004 Table 9：纠错块总数（索引 1..40）
NUM_ERROR_CORRECTION_BLOCKS: tuple[tuple[int, ...], ...] = (
    # L
    (0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7,
     8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25),
    # M
    (0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14,
     16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
    # Q
    (0, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21,
     20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    # H
    (0, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25,
     25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81),
)

_PENALTY_N1 = 3
_PENALTY_N2 = 3
_PENALTY_N3 = 40
_PENALTY_N4 = 10


def _gf_mul(x: int, y: int) -> int:
    """GF(256) 乘法（本原多项式 x^8 + x^4 + x^3 + x^2 + 1 = 0x11D）。"""
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    """计算 degree 阶 Reed-Solomon 生成多项式（省略最高次项 1）。"""
    if not (1 <= degree <= 255):
        raise ValueError(f"RS degree out of range: {degree}")
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def rs_compute_remainder(data: Sequence[int], degree: int) -> list[int]:
    """对数据字节序列做 Reed-Solomon 多项式除法并返回 degree 个纠错码字。"""
    divisor = _rs_divisor(degree)
    result = [0] * degree
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for j, coef in enumerate(divisor):
            result[j] ^= _gf_mul(coef, factor)
    return result


def get_alignment_pattern_positions(version: int) -> list[int]:
    """ISO/IEC 18004 Annex E：返回指定版本的校正图形中心坐标序列。"""
    if version == 1:
        return []
    num_align = version // 7 + 2
    step = 26 if version == 32 else ((version * 4 + num_align * 2 + 1) // (num_align * 2 - 2)) * 2
    size = version * 4 + 17
    result = [6]
    pos = size - 7
    for _ in range(num_align - 1):
        result.insert(1, pos)
        pos -= step
    return result


def get_num_raw_data_modules(version: int) -> int:
    """计算矩阵中可用于数据与纠错码字的总原始比特数。"""
    if not (1 <= version <= 40):
        raise ValueError(f"Version out of range: {version}")
    result = (16 * version + 128) * version + 64
    if version >= 2:
        num_align = version // 7 + 2
        result -= (25 * num_align - 10) * num_align - 55
        if version >= 7:
            result -= 36
    return result


def get_num_data_codewords(version: int, ec_level: str) -> int:
    """返回指定版本与纠错等级下的数据码字容量（字节数）。"""
    ec_idx, _ = EC_LEVELS[ec_level]
    total_cw = get_num_raw_data_modules(version) // 8
    ec_cw = ECC_CODEWORDS_PER_BLOCK[ec_idx][version] * NUM_ERROR_CORRECTION_BLOCKS[ec_idx][version]
    return total_cw - ec_cw


def format_bits_for(ec_level: str, mask: int) -> int:
    """计算 15-bit 格式信息（含 BCH(15,5) 与 0x5412 异或掩码）。"""
    _, format_ec = EC_LEVELS[ec_level]
    data = (format_ec << 3) | (mask & 0x7)
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def version_bits_for(version: int) -> int:
    """计算 Version >= 7 的 18-bit 版本信息（含 BCH(18,6)）。"""
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (version << 12) | rem


def _append_bits(buf: list[int], val: int, bit_len: int) -> None:
    for i in range(bit_len - 1, -1, -1):
        buf.append((val >> i) & 1)


def _byte_count_bits(version: int) -> int:
    return 8 if version <= 9 else 16


def _apply_mask_cond(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    if mask == 7:
        return ((x + y) % 2 + (x * y) % 3) % 2 == 0
    raise ValueError(f"Invalid mask: {mask}")


def _finder_penalty_count_patterns(run_history: Sequence[int]) -> int:
    n = run_history[1]
    core = (
        n > 0
        and run_history[2] == n
        and run_history[3] == n * 3
        and run_history[4] == n
        and run_history[5] == n
    )
    if not core:
        return 0
    return (1 if run_history[0] >= n * 4 and run_history[6] >= n else 0) + (
        1 if run_history[6] >= n * 4 and run_history[0] >= n else 0
    )


def _finder_penalty_terminate_and_count(
    current_run_color: bool, current_run_length: int, run_history: list[int], size: int
) -> int:
    if current_run_color:
        _finder_penalty_add_history(current_run_length, run_history, size)
        current_run_length = 0
    current_run_length += size
    _finder_penalty_add_history(current_run_length, run_history, size)
    return _finder_penalty_count_patterns(run_history)


def _finder_penalty_add_history(current_run_length: int, run_history: list[int], size: int) -> None:
    if run_history[0] == 0:
        current_run_length += size
    run_history.pop()
    run_history.insert(0, current_run_length)


def _compute_penalty_score(modules: list[list[bool]]) -> int:
    """ISO/IEC 18004 Section 7.8.3.1 四项掩码惩罚评分。"""
    size = len(modules)
    result = 0

    # 规则 1 & 3（按行）
    for y in range(size):
        run_color = False
        run_x = 0
        run_history = [0] * 7
        for x in range(size):
            if modules[y][x] == run_color:
                run_x += 1
                if run_x == 5:
                    result += _PENALTY_N1
                elif run_x > 5:
                    result += 1
            else:
                _finder_penalty_add_history(run_x, run_history, size)
                if not run_color:
                    result += _finder_penalty_count_patterns(run_history) * _PENALTY_N3
                run_color = modules[y][x]
                run_x = 1
        result += _finder_penalty_terminate_and_count(run_color, run_x, run_history, size) * _PENALTY_N3

    # 规则 1 & 3（按列）
    for x in range(size):
        run_color = False
        run_y = 0
        run_history = [0] * 7
        for y in range(size):
            if modules[y][x] == run_color:
                run_y += 1
                if run_y == 5:
                    result += _PENALTY_N1
                elif run_y > 5:
                    result += 1
            else:
                _finder_penalty_add_history(run_y, run_history, size)
                if not run_color:
                    result += _finder_penalty_count_patterns(run_history) * _PENALTY_N3
                run_color = modules[y][x]
                run_y = 1
        result += _finder_penalty_terminate_and_count(run_color, run_y, run_history, size) * _PENALTY_N3

    # 规则 2：2x2 同色块
    for y in range(size - 1):
        row0 = modules[y]
        row1 = modules[y + 1]
        for x in range(size - 1):
            c = row0[x]
            if c == row0[x + 1] == row1[x] == row1[x + 1]:
                result += _PENALTY_N2

    # 规则 4：深色模块比例偏离 50%
    dark = sum(row.count(True) for row in modules)
    total = size * size
    k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
    result += max(0, k) * _PENALTY_N4
    return result


@dataclass(frozen=True)
class QrCode:
    version: int
    size: int
    ec_level: str
    mask: int
    modules: tuple[tuple[bool, ...], ...]

    def get_module(self, x: int, y: int) -> bool:
        return 0 <= x < self.size and 0 <= y < self.size and self.modules[y][x]


def _draw_function_patterns(
    version: int, ec_level: str
) -> tuple[list[list[bool]], list[list[bool]]]:
    size = version * 4 + 17
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(x: int, y: int, dark: bool) -> None:
        modules[y][x] = dark
        is_func[y][x] = True

    # Timing patterns
    for i in range(size):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    # 3 Finder patterns + 1-module white separators
    def draw_finder(cx: int, cy: int) -> None:
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                xx, yy = cx + dx, cy + dy
                if 0 <= xx < size and 0 <= yy < size:
                    dist = max(abs(dx), abs(dy))
                    set_func(xx, yy, dist not in (2, 4))

    draw_finder(3, 3)
    draw_finder(size - 4, 3)
    draw_finder(3, size - 4)

    # Alignment patterns
    align_pos = get_alignment_pattern_positions(version)
    num_align = len(align_pos)
    for i, cy in enumerate(align_pos):
        for j, cx in enumerate(align_pos):
            if (i == 0 and j == 0) or (i == 0 and j == num_align - 1) or (i == num_align - 1 and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_func(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    # Format info dummy reservation + Dark module
    _write_format_bits(modules, is_func, ec_level, 0, mark_func=True)

    # Version info (Version >= 7)
    if version >= 7:
        vbits = version_bits_for(version)
        for i in range(18):
            bit = ((vbits >> i) & 1) != 0
            a = size - 11 + (i % 3)
            b = i // 3
            set_func(a, b, bit)
            set_func(b, a, bit)

    return modules, is_func


def _write_format_bits(
    modules: list[list[bool]],
    is_func: list[list[bool]],
    ec_level: str,
    mask: int,
    mark_func: bool = False,
) -> None:
    size = len(modules)
    bits = format_bits_for(ec_level, mask)

    def put(x: int, y: int, dark: bool) -> None:
        modules[y][x] = dark
        if mark_func:
            is_func[y][x] = True

    # Copy 1: top-left around finder
    for i in range(6):
        put(8, i, ((bits >> i) & 1) != 0)
    put(8, 7, ((bits >> 6) & 1) != 0)
    put(8, 8, ((bits >> 7) & 1) != 0)
    put(7, 8, ((bits >> 8) & 1) != 0)
    for i in range(9, 15):
        put(14 - i, 8, ((bits >> i) & 1) != 0)

    # Copy 2: top-right & bottom-left
    for i in range(8):
        put(size - 1 - i, 8, ((bits >> i) & 1) != 0)
    for i in range(8, 15):
        put(8, size - 15 + i, ((bits >> i) & 1) != 0)
    # Fixed dark module
    put(8, size - 8, True)


def _add_ecc_and_interleave(data_codewords: list[int], version: int, ec_level: str) -> bytes:
    ec_idx, _ = EC_LEVELS[ec_level]
    num_blocks = NUM_ERROR_CORRECTION_BLOCKS[ec_idx][version]
    block_ecc_len = ECC_CODEWORDS_PER_BLOCK[ec_idx][version]
    raw_codewords = get_num_raw_data_modules(version) // 8
    num_short_blocks = num_blocks - (raw_codewords % num_blocks)
    short_block_len = raw_codewords // num_blocks

    blocks: list[list[int]] = []
    k = 0
    for i in range(num_blocks):
        dat_len = short_block_len - block_ecc_len + (0 if i < num_short_blocks else 1)
        dat = data_codewords[k : k + dat_len]
        k += dat_len
        ecc = rs_compute_remainder(dat, block_ecc_len)
        if i < num_short_blocks:
            dat = list(dat) + [0]  # 占位对齐以便统一交错
        blocks.append(list(dat) + ecc)

    result = bytearray()
    # 先交错数据码字
    for i in range(len(blocks[0]) - block_ecc_len):
        for j, blk in enumerate(blocks):
            if i == short_block_len - block_ecc_len and j < num_short_blocks:
                continue
            result.append(blk[i])
    # 再交错纠错码字
    data_col_len = len(blocks[0]) - block_ecc_len
    for i in range(block_ecc_len):
        for blk in blocks:
            result.append(blk[data_col_len + i])
    return bytes(result)


def _draw_codewords(
    modules: list[list[bool]], is_func: list[list[bool]], all_codewords: bytes
) -> None:
    size = len(modules)
    bit_idx = 0
    total_bits = len(all_codewords) * 8
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = (size - 1 - vert) if upward else vert
                if not is_func[y][x]:
                    if bit_idx < total_bits:
                        bit = ((all_codewords[bit_idx >> 3] >> (7 - (bit_idx & 7))) & 1) != 0
                        modules[y][x] = bit
                        bit_idx += 1
                    else:
                        modules[y][x] = False
        right -= 2


def encode_qr(
    data: str | bytes,
    ec_level: str = "M",
    min_version: int = 1,
    max_version: int = 40,
    mask: int = -1,
) -> QrCode:
    """将字符串或字节流编码为标准 QR Code Model 2 矩阵。"""
    ec_key = ec_level.upper()
    if ec_key not in EC_LEVELS:
        raise ValueError(f"Unsupported EC level: {ec_level!r}; expected one of L/M/Q/H")
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)

    # 选择能够容纳 Byte Mode 载荷的最小版本
    chosen_version = -1
    for ver in range(max(1, min_version), min(40, max_version) + 1):
        cap_bits = get_num_data_codewords(ver, ec_key) * 8
        needed_bits = 4 + _byte_count_bits(ver) + len(raw) * 8
        if needed_bits <= cap_bits:
            chosen_version = ver
            break
    if chosen_version == -1:
        raise ValueError(f"Data too long ({len(raw)} bytes) for QR EC={ec_key} (max_version={max_version})")

    # 组装数据比特流：Mode(0100) + Count + Bytes + Terminator + Byte-align + Pad(0xEC, 0x11)
    cap_cw = get_num_data_codewords(chosen_version, ec_key)
    cap_bits = cap_cw * 8
    bits: list[int] = []
    _append_bits(bits, 0b0100, 4)
    _append_bits(bits, len(raw), _byte_count_bits(chosen_version))
    for b in raw:
        _append_bits(bits, b, 8)
    _append_bits(bits, 0, min(4, cap_bits - len(bits)))
    _append_bits(bits, 0, (8 - (len(bits) % 8)) % 8)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for b in bits[i : i + 8]:
            byte_val = (byte_val << 1) | b
        data_cw.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_i = 0
    while len(data_cw) < cap_cw:
        data_cw.append(pad_bytes[pad_i])
        pad_i ^= 1

    all_cw = _add_ecc_and_interleave(data_cw, chosen_version, ec_key)
    base_modules, is_func = _draw_function_patterns(chosen_version, ec_key)
    _draw_codewords(base_modules, is_func, all_cw)

    # 选择最优 Mask（或使用指定 Mask）
    size = chosen_version * 4 + 17
    candidates = [mask] if 0 <= mask <= 7 else list(range(8))
    best_mask = candidates[0]
    best_score = 1 << 60
    best_modules: list[list[bool]] | None = None

    for m in candidates:
        trial = [row[:] for row in base_modules]
        for y in range(size):
            for x in range(size):
                if not is_func[y][x] and _apply_mask_cond(m, x, y):
                    trial[y][x] = not trial[y][x]
        _write_format_bits(trial, is_func, ec_key, m, mark_func=False)
        score = _compute_penalty_score(trial)
        if score < best_score:
            best_score = score
            best_mask = m
            best_modules = trial

    assert best_modules is not None
    return QrCode(
        version=chosen_version,
        size=size,
        ec_level=ec_key,
        mask=best_mask,
        modules=tuple(tuple(row) for row in best_modules),
    )


def make_matrix(data: str | bytes, ec_level: str = "M") -> list[list[bool]]:
    """便捷接口：返回二维布尔矩阵（True=深色模块，False=浅色背景）。"""
    qr = encode_qr(data, ec_level=ec_level)
    return [list(row) for row in qr.modules]


def to_svg(
    qr: QrCode,
    border: int = 4,
    dark: str = "#0b0b0c",
    light: str = "#ffffff",
) -> str:
    """将 QR 矩阵导出为紧凑矢量 SVG 字符串。"""
    total = qr.size + border * 2
    parts: list[str] = []
    for y, row in enumerate(qr.modules):
        for x, cell in enumerate(row):
            if cell:
                parts.append(f"M{x + border},{y + border}h1v1h-1z")
    path_d = "".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="{light}"/>'
        f'<path d="{path_d}" fill="{dark}"/>'
        f"</svg>"
    )


def to_ascii(qr: QrCode, border: int = 2) -> str:
    """将 QR 矩阵导出为终端可读的半块 Unicode 文本。"""
    total = qr.size + border * 2

    def dark_at(x: int, y: int) -> bool:
        return qr.get_module(x - border, y - border)

    lines: list[str] = []
    for y in range(0, total, 2):
        row_chars: list[str] = []
        for x in range(total):
            top = dark_at(x, y)
            bot = dark_at(x, y + 1) if y + 1 < total else False
            if top and bot:
                row_chars.append("█")
            elif top:
                row_chars.append("▀")
            elif bot:
                row_chars.append("▄")
            else:
                row_chars.append(" ")
        lines.append("".join(row_chars))
    return "\n".join(lines)


def _draw_round_rect(canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs) -> int:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kwargs)


def render_to_canvas(
    canvas,
    qr: QrCode,
    target_size: int = 220,
    border_modules: int = 3,
    dark: str = "#0b0b0c",
    light: str = "#ffffff",
    pad_radius: int = 16,
    outer_border: str = "#2c2c30",
) -> None:
    """将 QR 码以严格整数像素模块居中绘制到 tkinter Canvas 的纯白圆角衬垫上。"""
    canvas.delete("all")
    canvas.configure(width=target_size, height=target_size)
    # 纯白圆角留白舞台
    _draw_round_rect(
        canvas,
        1,
        1,
        target_size - 1,
        target_size - 1,
        pad_radius,
        fill=light,
        outline=outer_border,
        width=1,
    )
    total_modules = qr.size + border_modules * 2
    scale = max(1, (target_size - 8) // total_modules)
    qr_px = qr.size * scale
    offset = (target_size - qr_px) // 2

    # 按连续横向游程合并矩形，大幅减少 tkinter Canvas item 数量并提升绘制速度
    for y, row in enumerate(qr.modules):
        x = 0
        n = qr.size
        py0 = offset + y * scale
        py1 = py0 + scale
        while x < n:
            if row[x]:
                x0 = x
                while x < n and row[x]:
                    x += 1
                canvas.create_rectangle(
                    offset + x0 * scale,
                    py0,
                    offset + x * scale,
                    py1,
                    fill=dark,
                    outline="",
                    width=0,
                )
            else:
                x += 1
