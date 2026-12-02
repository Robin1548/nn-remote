"""Lucide 图标 → Android VectorDrawable 转换库。

Lucide (https://lucide.dev, ISC License) 的 iconNode 来自 node_modules/lucide/dist/esm/icons/<name>.js，
24×24 视口、stroke 2、round cap/join、无填充。这里把 path/circle/rect/line/polyline/polygon/ellipse
统一转成 pathData（并规范化 SVG path：展开隐式重复命令、拆开压缩的弧标志），输出 <vector>。
"""
import math
import os
import re

LUCIDE_DIR = os.environ.get('LUCIDE_DIR', r'E:/Codex/qiyun-courtyard-html/node_modules/lucide')
ICON_DIR = os.path.join(LUCIDE_DIR, 'dist', 'esm', 'icons')

_EL_RE = re.compile(r'\[\s*"(\w+)"\s*,\s*\{(.*?)\}\s*\]', re.S)
_ATTR_RE = re.compile(r'"?([\w-]+)"?\s*:\s*"([^"]*)"')


def load_icon(name):
    """返回 [(tag, {attr: value}), ...]。"""
    src = open(os.path.join(ICON_DIR, name + '.js'), encoding='utf-8').read()
    body = src[src.index('defaultAttributes'):]
    els = []
    for tag, attrs in _EL_RE.findall(body):
        els.append((tag, dict(_ATTR_RE.findall(attrs))))
    if not els:
        raise ValueError('no elements in lucide icon ' + name)
    return els


# ---------------------------------------------------------------- SVG path 规范化

_ARGN = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'S': 4, 'Q': 4, 'T': 2, 'A': 7, 'Z': 0}
_NUM_RE = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def parse_path(d):
    """解析 SVG path → [(cmd, [args...]), ...]，命令保持原大小写，隐式重复展开为显式命令。"""
    i, n = 0, len(d)
    out = []
    cmd = None

    def skip():
        nonlocal i
        while i < n and (d[i].isspace() or d[i] == ','):
            i += 1

    def num():
        nonlocal i
        skip()
        m = _NUM_RE.match(d, i)
        if not m:
            raise ValueError(f'bad number at {i}: {d[i:i + 20]!r}')
        i = m.end()
        return float(m.group())

    def flag():
        nonlocal i
        skip()
        c = d[i]
        if c not in '01':
            raise ValueError(f'bad arc flag at {i}: {d[i:i + 20]!r}')
        i += 1
        return float(c)

    while True:
        skip()
        if i >= n:
            break
        if d[i].isalpha():
            cmd = d[i]
            i += 1
            if cmd in 'Zz':
                out.append((cmd, []))
                continue
        elif cmd is None:
            raise ValueError('path must start with a command')
        elif cmd in 'Zz':
            raise ValueError('numbers after Z')
        up = cmd.upper()
        if up == 'A':
            args = [num(), num(), num(), flag(), flag(), num(), num()]
        else:
            args = [num() for _ in range(_ARGN[up])]
        out.append((cmd, args))
        # moveto 之后的隐式坐标对是 lineto
        if cmd == 'M':
            cmd = 'L'
        elif cmd == 'm':
            cmd = 'l'
    return out


def fmt(v):
    s = f'{v:.4f}'.rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def emit_path(cmds):
    parts = []
    for c, a in cmds:
        parts.append(c + ','.join(fmt(x) for x in a))
    return ''.join(parts)


def norm_path(d):
    return emit_path(parse_path(d))


# ---------------------------------------------------------------- 基本形状 → path

def circle_d(cx, cy, r):
    return (f'M{fmt(cx - r)},{fmt(cy)}a{fmt(r)},{fmt(r)},0,1,0,{fmt(2 * r)},0'
            f'a{fmt(r)},{fmt(r)},0,1,0,{fmt(-2 * r)},0Z')


def ellipse_d(cx, cy, rx, ry):
    return (f'M{fmt(cx - rx)},{fmt(cy)}a{fmt(rx)},{fmt(ry)},0,1,0,{fmt(2 * rx)},0'
            f'a{fmt(rx)},{fmt(ry)},0,1,0,{fmt(-2 * rx)},0Z')


def rect_d(x, y, w, h, rx=0.0, ry=None):
    if ry is None:
        ry = rx
    rx = min(rx, w / 2)
    ry = min(ry, h / 2)
    if rx <= 0 or ry <= 0:
        return f'M{fmt(x)},{fmt(y)}h{fmt(w)}v{fmt(h)}h{fmt(-w)}Z'
    return (f'M{fmt(x + rx)},{fmt(y)}H{fmt(x + w - rx)}A{fmt(rx)},{fmt(ry)},0,0,1,{fmt(x + w)},{fmt(y + ry)}'
            f'V{fmt(y + h - ry)}A{fmt(rx)},{fmt(ry)},0,0,1,{fmt(x + w - rx)},{fmt(y + h)}'
            f'H{fmt(x + rx)}A{fmt(rx)},{fmt(ry)},0,0,1,{fmt(x)},{fmt(y + h - ry)}'
            f'V{fmt(y + ry)}A{fmt(rx)},{fmt(ry)},0,0,1,{fmt(x + rx)},{fmt(y)}Z')


def points_d(pts, close):
    nums = [float(v) for v in re.split(r'[\s,]+', pts.strip()) if v]
    xy = list(zip(nums[0::2], nums[1::2]))
    d = f'M{fmt(xy[0][0])},{fmt(xy[0][1])}' + ''.join(f'L{fmt(x)},{fmt(y)}' for x, y in xy[1:])
    return d + ('Z' if close else '')


def element_d(tag, a):
    f = lambda k, dflt=0.0: float(a.get(k, dflt))
    if tag == 'path':
        cmds = parse_path(a['d'])
        # 每个 <path> 元素首个 m 视为绝对坐标；合并进同一 pathData 时必须显式改成 M
        if cmds and cmds[0][0] == 'm':
            cmds[0] = ('M', cmds[0][1])
        return emit_path(cmds)
    if tag == 'circle':
        return circle_d(f('cx'), f('cy'), f('r'))
    if tag == 'ellipse':
        return ellipse_d(f('cx'), f('cy'), f('rx'), f('ry'))
    if tag == 'rect':
        rx = a.get('rx')
        ry = a.get('ry')
        rxv = float(rx) if rx is not None else (float(ry) if ry is not None else 0.0)
        ryv = float(ry) if ry is not None else rxv
        return rect_d(f('x'), f('y'), f('width'), f('height'), rxv, ryv)
    if tag == 'line':
        return f'M{fmt(f("x1"))},{fmt(f("y1"))}L{fmt(f("x2"))},{fmt(f("y2"))}'
    if tag == 'polyline':
        return points_d(a['points'], False)
    if tag == 'polygon':
        return points_d(a['points'], True)
    raise ValueError('unsupported element ' + tag)


def is_closed(tag, a):
    if tag in ('circle', 'ellipse', 'rect', 'polygon'):
        return True
    if tag == 'path':
        return a['d'].strip()[-1] in 'Zz'
    return False


# ---------------------------------------------------------------- VectorDrawable 输出

def argb(c):
    """'#RRGGBB' / '#AARRGGBB' → '#AARRGGBB'（大写）。"""
    c = c.lstrip('#')
    if len(c) == 6:
        c = 'FF' + c
    return '#' + c.upper()


def path_xml(d, fill=None, stroke=None, sw=None, fill_alpha=None, stroke_alpha=None,
             cap='round', join='round', even_odd=False, indent='    '):
    at = [f'android:pathData="{d}"']
    at.append(f'android:fillColor="{argb(fill) if fill else "#00000000"}"')
    if fill_alpha is not None:
        at.append(f'android:fillAlpha="{fmt(fill_alpha)}"')
    if even_odd:
        at.append('android:fillType="evenOdd"')
    if stroke:
        at.append(f'android:strokeColor="{argb(stroke)}"')
        at.append(f'android:strokeWidth="{fmt(sw)}"')
        if stroke_alpha is not None:
            at.append(f'android:strokeAlpha="{fmt(stroke_alpha)}"')
        at.append(f'android:strokeLineCap="{cap}"')
        at.append(f'android:strokeLineJoin="{join}"')
    sep = '\n' + indent + '    '
    return f'{indent}<path{sep}' + sep.join(at) + ' />\n'


def lucide_paths(name, color, sw=2.0, stroke_alpha=None, fill_closed=False, fill_color=None,
                 fill_alpha=None, indent='    '):
    """把 Lucide 图标转为若干 <path>（同样式的连续元素合并成一条 pathData）。"""
    els = load_icon(name)
    out = []
    stroke_buf = []

    def flush():
        if stroke_buf:
            out.append(path_xml(''.join(stroke_buf), stroke=color, sw=sw, stroke_alpha=stroke_alpha, indent=indent))
            stroke_buf.clear()

    for tag, a in els:
        d = element_d(tag, a)
        filled = a.get('fill') not in (None, 'none') or (fill_closed and is_closed(tag, a))
        if filled:
            flush()
            out.append(path_xml(d, fill=fill_color or color, fill_alpha=fill_alpha, stroke=color, sw=sw,
                                stroke_alpha=stroke_alpha, indent=indent))
        else:
            stroke_buf.append(d)
    flush()
    return ''.join(out)


def group_xml(inner, tx=0.0, ty=0.0, s=1.0, sy=None, indent='    '):
    at = []
    if tx:
        at.append(f'android:translateX="{fmt(tx)}"')
    if ty:
        at.append(f'android:translateY="{fmt(ty)}"')
    if s != 1.0:
        at.append(f'android:scaleX="{fmt(s)}"')
    if (sy if sy is not None else s) != 1.0:
        at.append(f'android:scaleY="{fmt(sy if sy is not None else s)}"')
    head = f'{indent}<group' + (('\n' + indent + '    ' + ('\n' + indent + '    ').join(at)) if at else '') + '>\n'
    return head + inner + f'{indent}</group>\n'


def vector_xml(w, h, vw, vh, body, comment=None, alpha=None):
    head = '<?xml version="1.0" encoding="utf-8"?>\n'
    if comment:
        head += f'<!-- {comment} -->\n'
    al = f'\n    android:alpha="{fmt(alpha)}"' if alpha is not None else ''
    return (head + '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
            f'    android:width="{fmt(w)}dp"\n    android:height="{fmt(h)}dp"\n'
            f'    android:viewportWidth="{fmt(vw)}"\n    android:viewportHeight="{fmt(vh)}"{al}>\n'
            + body + '</vector>\n')


def lucide_vector(name, color, size=24.0, sw=2.0, **kw):
    """标准方形 Lucide 图标：size dp，viewport 24。"""
    body = lucide_paths(name, color, sw=sw, **kw)
    return vector_xml(size, size, 24, 24, body, comment=f'Lucide "{name}" (ISC License) - converted by scripts/icons/lucide2vd.py')


def lucide_cropped(name, color, w, h, crop, sw=2.0, **kw):
    """非方形：crop=(x, y, cw, ch) 为 Lucide 24 坐标里的裁剪框，输出 viewport = cw×ch。"""
    x, y, cw, ch = crop
    inner = lucide_paths(name, color, sw=sw, indent='        ', **kw)
    body = group_xml(inner, tx=-x, ty=-y)
    return vector_xml(w, h, cw, ch, body, comment=f'Lucide "{name}" (ISC License), cropped - converted by scripts/icons/lucide2vd.py')


def lucide_in_group(name, color, cx, cy, scale, sw=2.0, **kw):
    """把 24×24 的 Lucide 图标缩放 scale 后中心放在 (cx, cy)，返回 <group> 片段。"""
    inner = lucide_paths(name, color, sw=sw, indent='        ', **kw)
    return group_xml(inner, tx=cx - 12 * scale, ty=cy - 12 * scale, s=scale)


if __name__ == '__main__':
    import sys
    print(lucide_vector(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else '#FFFFFF'))
