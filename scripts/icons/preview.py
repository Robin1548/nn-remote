"""资源预览工具：把 res/ 下的 VectorDrawable / selector / 位图 / assets 光标渲染成 HTML 总览，
并按 NnThumbMouseView 的 dp 坐标拼出虚拟鼠标面板。

用法:
  python preview.py sheet  <res目录> <输出html>
  python preview.py mouse  <res目录> <输出html>
然后用 Chrome headless 截图（见 render.sh / README 注释）。
"""
import glob
import html
import os
import sys
import xml.etree.ElementTree as ET

A = '{http://schemas.android.com/apk/res/android}'
AAPT = '{http://schemas.android.com/aapt}'


def col(c, alpha=1.0):
    if not c:
        return None, 0
    if c.startswith('@'):
        return '#888', alpha
    c = c.lstrip('#')
    if len(c) == 8:
        return '#' + c[2:], int(c[:2], 16) / 255 * alpha
    if len(c) == 6:
        return '#' + c, alpha
    if len(c) == 3:
        return '#' + c, alpha
    if len(c) == 4:
        return '#' + c[1:], int(c[0] * 2, 16) / 255 * alpha
    return '#888', alpha


class Ctx:
    def __init__(self):
        self.n = 0
        self.defs = []

    def uid(self, p):
        self.n += 1
        return f'{p}{self.n}'


def gradient(ctx, el):
    """aapt:attr 内联渐变 → SVG 渐变 id。"""
    g = el.find('gradient')
    if g is None:
        return None
    gid = ctx.uid('g')
    t = g.get(A + 'type', 'linear')
    stops = []
    items = g.findall('item')
    if items:
        for it in items:
            c, a = col(it.get(A + 'color'))
            stops.append(f'<stop offset="{it.get(A + "offset")}" stop-color="{c}" stop-opacity="{a:.3f}"/>')
    else:
        for k, off in (('startColor', 0), ('centerColor', .5), ('endColor', 1)):
            v = g.get(A + k)
            if v:
                c, a = col(v)
                stops.append(f'<stop offset="{off}" stop-color="{c}" stop-opacity="{a:.3f}"/>')
    if t == 'radial':
        ctx.defs.append(f'<radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="{g.get(A + "centerX")}" cy="{g.get(A + "centerY")}" r="{g.get(A + "gradientRadius")}">{"".join(stops)}</radialGradient>')
    else:
        ctx.defs.append(f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{g.get(A + "startX")}" y1="{g.get(A + "startY")}" x2="{g.get(A + "endX")}" y2="{g.get(A + "endY")}">{"".join(stops)}</linearGradient>')
    return gid


def paint(ctx, ch, attr, alpha_attr):
    a = float(ch.get(A + alpha_attr, '1'))
    v = ch.get(A + attr)
    if v is not None:
        c, al = col(v, a)
        return c, al
    for at in ch.findall(AAPT + 'attr'):
        if at.get('name') == 'android:' + attr:
            gid = gradient(ctx, at)
            if gid:
                return f'url(#{gid})', a
    return None, 0


def conv(ctx, el):
    s = ''
    clip = None
    for ch in el:
        tag = ch.tag
        if tag == 'clip-path':
            cid = ctx.uid('c')
            ft = ch.get(A + 'fillType', 'nonZero')
            ctx.defs.append(f'<clipPath id="{cid}"><path d="{html.escape(ch.get(A + "pathData", ""))}" clip-rule="{"evenodd" if ft == "evenOdd" else "nonzero"}"/></clipPath>')
            clip = cid
    for ch in el:
        tag = ch.tag
        if tag == 'group':
            px = float(ch.get(A + 'pivotX', '0'))
            py = float(ch.get(A + 'pivotY', '0'))
            tx = float(ch.get(A + 'translateX', '0'))
            ty = float(ch.get(A + 'translateY', '0'))
            r = float(ch.get(A + 'rotation', '0'))
            sx = float(ch.get(A + 'scaleX', '1'))
            sy = float(ch.get(A + 'scaleY', '1'))
            tr = f'translate({tx + px},{ty + py}) rotate({r}) scale({sx},{sy}) translate({-px},{-py})'
            s += f'<g transform="{tr}">' + conv(ctx, ch) + '</g>'
        elif tag == 'path':
            d = ch.get(A + 'pathData', '')
            f, fa = paint(ctx, ch, 'fillColor', 'fillAlpha')
            st, sa = paint(ctx, ch, 'strokeColor', 'strokeAlpha')
            sw = ch.get(A + 'strokeWidth', '0')
            ft = ch.get(A + 'fillType', 'nonZero')
            cap = ch.get(A + 'strokeLineCap', 'butt')
            join = ch.get(A + 'strokeLineJoin', 'miter')
            s += (f'<path d="{html.escape(d)}" fill="{f or "none"}" fill-opacity="{fa:.3f}" '
                  f'fill-rule="{"evenodd" if ft == "evenOdd" else "nonzero"}" stroke="{st or "none"}" '
                  f'stroke-opacity="{sa:.3f}" stroke-width="{sw}" stroke-linecap="{cap}" stroke-linejoin="{join}"/>')
    if clip:
        s = f'<g clip-path="url(#{clip})">{s}</g>'
    return s


def load(res, name, state=None, depth=0):
    """返回 (kind, payload)。kind: svg(w,h,vw,vh,svgtext) / img(path) / other(desc)。state: 'pressed'/'selected'/'disabled'/None。"""
    f = os.path.join(res, 'drawable', name + '.xml')
    if os.path.exists(f):
        root = ET.parse(f).getroot()
        if root.tag == 'vector':
            ctx = Ctx()
            body = conv(ctx, root)
            vw = root.get(A + 'viewportWidth')
            vh = root.get(A + 'viewportHeight')
            w = float(root.get(A + 'width').replace('dp', ''))
            h = float(root.get(A + 'height').replace('dp', ''))
            al = root.get(A + 'alpha', '1')
            svg = f'<svg viewBox="0 0 {vw} {vh}" preserveAspectRatio="xMidYMid meet" style="opacity:{al}" width="100%" height="100%"><defs>{"".join(ctx.defs)}</defs>{body}</svg>'
            return 'svg', (w, h, svg)
        if root.tag == 'selector' and depth < 4:
            want = {'pressed': 'state_pressed', 'selected': 'state_selected', 'disabled': 'state_enabled'}.get(state)
            for it in root.findall('item'):
                keys = [k for k in it.attrib if 'state_' in k]
                dr = it.get(A + 'drawable')
                if not dr:
                    continue
                ok = False
                if not keys:
                    ok = True
                elif want:
                    if want == 'state_enabled':
                        ok = it.get(A + 'state_enabled') == 'false'
                    else:
                        ok = it.get(A + want) == 'true' and all(
                            (k == A + want) or it.get(k) != 'true' for k in keys)
                else:
                    ok = all(it.get(k) == 'false' for k in keys) and it.get(A + 'state_enabled') is None
                if ok:
                    return load(res, dr.split('/')[-1], state, depth + 1)
        return 'other', root.tag
    for d in ('drawable-xxhdpi', 'drawable-xhdpi', 'drawable-nodpi', 'drawable'):
        for ext in ('png', 'webp', 'jpg'):
            p = os.path.join(res, d, f'{name}.{ext}')
            if os.path.exists(p):
                return 'img', os.path.abspath(p)
    return 'missing', name


def box(res, name, x, y, w, h, scale, state=None):
    k, p = load(res, name, state)
    st = f'position:absolute;left:{x * scale}px;top:{y * scale}px;width:{w * scale}px;height:{h * scale}px'
    if k == 'svg':
        return f'<div style="{st}">{p[2]}</div>'
    if k == 'img':
        return f'<img src="file:///{p}" style="{st};object-fit:contain">'
    return f'<div style="{st};outline:1px dashed red;font-size:9px">{html.escape(str(p))}</div>'


CSS = ('body{background:#7f8c94;font:11px sans-serif;margin:6px;color:#111}'
       '.c{display:inline-block;width:148px;height:150px;margin:3px;background:#c8d0d4;text-align:center;overflow:hidden;vertical-align:top;position:relative}'
       '.c b{display:block;font-size:10px;word-break:break-all}.c i{display:block;font-size:9px;color:#333}'
       '.pair{display:flex;justify-content:center;gap:2px;margin-top:4px}'
       '.pv{width:70px;height:70px;display:flex;align-items:center;justify-content:center}'
       '.pv>div,.pv>img{max-width:66px;max-height:66px}'
       '.dk{background:#242429}.lt{background:#ffffff}'
       '.t{font-size:9px;height:70px;overflow:hidden;color:#333;padding-top:20px}')


def cell(res, name, label=None):
    k, p = load(res, name)
    if k == 'svg':
        w, h, svg = p
        r = min(64 / w, 64 / h, 3)
        inner = f'<div style="width:{w * r}px;height:{h * r}px">{svg}</div>'
        dims = f'{w:g}x{h:g}dp'
    elif k == 'img':
        from PIL import Image
        im = Image.open(p)
        inner = f'<img src="file:///{p}" style="max-width:64px;max-height:64px">'
        dims = f'{im.size[0]}x{im.size[1]}px'
    else:
        return f'<div class=c><div class=t>{html.escape(str(p))}</div><b>{html.escape(label or name)}</b></div>'
    return (f'<div class=c><div class=pair><div class="pv dk">{inner}</div><div class="pv lt">{inner}</div></div>'
            f'<b>{html.escape(label or name)}</b><i>{dims}</i></div>')


def sheet(res, out):
    cells = []
    names = set()
    for f in sorted(glob.glob(os.path.join(res, 'drawable', '*.xml'))):
        n = os.path.basename(f)[:-4]
        root = ET.parse(f).getroot()
        if root.tag == 'vector':
            names.add(n)
    for d in ('drawable-xxhdpi',):
        for f in sorted(glob.glob(os.path.join(res, d, '*'))):
            names.add(os.path.splitext(os.path.basename(f))[0])
    for n in sorted(names):
        cells.append(cell(res, n))
    for f in sorted(glob.glob(os.path.join(res, '..', 'assets', 'cursors', '*'))):
        p = os.path.abspath(f)
        cells.append(f'<div class=c><div class=pair><div class="pv" style="background:#3a6ea5;position:relative"><img src="file:///{p}" style="width:60px;height:60px;image-rendering:pixelated">'
                     f'<div style="position:absolute;left:35px;top:0;width:1px;height:70px;background:rgba(255,0,0,.5)"></div><div style="position:absolute;top:35px;left:0;height:1px;width:70px;background:rgba(255,0,0,.5)"></div></div>'
                     f'<div class="pv lt"><img src="file:///{p}" style="width:60px;height:60px"></div></div><b>{os.path.basename(f)}</b></div>')
    open(out, 'w', encoding='utf-8').write(f'<html><style>{CSS}</style><body>' + ''.join(cells) + '</body></html>')
    print(len(cells), 'cells')


def mouse(res, out):
    S = 3
    parts = []

    def panel(state, title):
        p = {}
        p['bottom'] = 'pressed' if state == 'bottom' else None
        p['left'] = 'pressed' if state == 'left' else None
        p['right'] = 'pressed' if state == 'right' else None
        p['scroll'] = 'pressed' if state == 'scroll' else None
        p['middle'] = 'pressed' if state == 'middle' else None
        cursor = {'left': 'nn_ic_em', 'right': 'nn_ic_d6', 'middle': 'nn_ic_ku'}.get(state, 'nn_ic_co')
        h = [box(res, 'nn_ic_f7', 24, 68, 108, 51, S, p['bottom']),
             box(res, cursor, 0, 0, 24, 24, S),
             box(res, 'nn_ic_oi', 24, 0, 55, 70, S, p['left']),
             box(res, 'nn_ic_pj', 24 + 108 - 55, 0, 55, 70, S, p['right']),
             box(res, 'nn_ic_f4', 24 + 108, 0, 24, 24, S),
             box(res, 'nn_ic_jb', 24 + (108 - 28) / 2, 11, 28, 36, S, p['scroll']),
             box(res, 'nn_ic_am', 24 + (108 - 28) / 2, 11 + 36 + 8, 28, 28, S, p['middle'])]
        # 箭头尖（tipX=2.1, tipY=1.5）标记
        h.append(f'<div style="position:absolute;left:{2.1 * S - 3}px;top:{1.5 * S - 3}px;width:6px;height:6px;border-radius:3px;background:red;opacity:.7"></div>')
        return (f'<div class=wrap><div class=lbl>{title}</div><div class=panel style="width:{156 * S}px;height:{119 * S}px">'
                + ''.join(h) + '</div></div>')

    for st, t in ((None, '常态'), ('left', '左键按下'), ('right', '右键按下'), ('middle', '中键按下'), ('scroll', '滚轮钮按下'), ('bottom', '下半身按下')):
        parts.append(panel(st, t))
    roller = (f'<div class=wrap><div class=lbl>滚动盘 nn_ic_oo + nn_ic_fq / 收起小球 nn_ic_ho</div><div class=panel style="width:{(110 + 48 + 50) * S}px;height:{110 * S}px">'
              + box(res, 'nn_ic_oo', 24, 0, 110, 110, S) + box(res, 'nn_ic_fq', 24 + 40, 40, 30, 30, S)
              + box(res, 'nn_ic_ho', 110 + 48 + 8, 30, 36, 36, S) + '</div></div>')
    parts.append(roller)
    corner = ('<div class=wrap><div class=lbl>指针模式角落键 nn_ic_op/nn_ic_ig/nn_ic_eq（常态 / 按下）+ 滚轮条 NnRollerView</div>'
              f'<div class=panel style="width:{(44 * 6 + 60 + 40) * S}px;height:{110 * S}px">')
    x = 0
    for n in ('nn_ic_op', 'nn_ic_ig', 'nn_ic_eq'):
        corner += box(res, n, x, 0, 44, 44, S) + box(res, n, x, 52, 44, 44, S, 'pressed')
        x += 50
    corner += (f'<div style="position:absolute;left:{(x + 10) * S}px;top:0;width:{24 * S}px;height:{100 * S}px;background:rgba(68,68,68,.4);border-radius:{6 * S}px"></div>'
               + box(res, 'nn_ic_ga', x + 10, 33, 24, 34, S))
    corner += box(res, 'nn_ic_ga', x + 44, 33, 24, 34, S, 'pressed')
    corner += box(res, 'nn_ic_af', x + 80, 0, 40, 40, S) + box(res, 'ic_nn_float_ball', x + 80, 50, 40, 40, S)
    corner += '</div></div>'
    parts.append(corner)
    css = ('body{margin:8px;font:14px sans-serif;background:#20242a;color:#eee}'
           '.wrap{display:inline-block;margin:8px;vertical-align:top}.lbl{margin-bottom:4px}'
           '.panel{position:relative;background:linear-gradient(135deg,#5b7da6,#2f3b4a);outline:1px solid #555}')
    open(out, 'w', encoding='utf-8').write(f'<html><style>{css}</style><body>' + ''.join(parts) + '</body></html>')


if __name__ == '__main__':
    mode, res, out = sys.argv[1:4]
    {'sheet': sheet, 'mouse': mouse}[mode](res, out)
