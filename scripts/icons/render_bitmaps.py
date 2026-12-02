"""生成必须保持位图格式的原创素材：
  - assets/cursors/ic_cursor_*.webp：远程光标（StreamActivity 用 BitmapFactory 解码，文件名/格式不能变）。
    60×60 透明背景，图片中心即热点（StreamActivity 把 20dp 光标视图的中心对准光标坐标）。
  - res/drawable-xxhdpi/wallpaper_windows.webp：首页设备卡片封面，1440×810 抽象渐变。

光标先写成 SVG，用 Chrome headless（透明背景、1x 缩放）截图后裁切；壁纸用 numpy + PIL 程序生成。
用法: python render_bitmaps.py
"""
import os
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
MAIN = os.path.join(ROOT, 'android', 'app', 'src', 'main')
CURSORS = os.path.join(MAIN, 'assets', 'cursors')
WALL = os.path.join(MAIN, 'res', 'drawable-xxhdpi', 'wallpaper_windows.webp')
CHROME = r'C:/Program Files/Google/Chrome/Application/chrome.exe'

INK = '#141414'
BLUE = '#3A7BFC'
OUT_W = 3.0   # 外描边宽（视觉 1.5px）


def solid(els):
    """先用深色描边+填充画一遍得到外轮廓，再用白色填充覆盖，得到“白芯深边”的并集外形。"""
    return (f'<g fill="{INK}" stroke="{INK}" stroke-width="{OUT_W}" stroke-linejoin="round" stroke-linecap="round">{els}</g>'
            f'<g fill="#fff">{els}</g>')


def stroked(d, w, extra=''):
    """线条类：深色粗线打底 + 白色细线。"""
    return (f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="{w + OUT_W}" stroke-linecap="round" stroke-linejoin="round" {extra}/>'
            f'<path d="{d}" fill="none" stroke="#fff" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" {extra}/>')


ARROW = '<polygon points="30,30 30,52.5 35.2,47.6 39.1,56.4 43.1,54.6 39.3,46 46.4,45.8"/>'

HAND = ('<rect x="27.2" y="29" width="5.6" height="20" rx="2.8"/>'
        '<rect x="32.8" y="37" width="5.4" height="12" rx="2.7"/>'
        '<rect x="38.2" y="38.5" width="5.2" height="11" rx="2.6"/>'
        '<rect x="43.4" y="40.5" width="4.8" height="10" rx="2.4"/>'
        '<path d="M25.5,44H48.2V51.5A6,6,0,0,1,42.2,57.5H31.5A6,6,0,0,1,25.5,51.5Z"/>'
        '<rect x="21.4" y="41.5" width="5.2" height="13" rx="2.6" transform="rotate(-38 24 53)"/>')
HAND_LINES = (f'<path d="M32.8,41V46.5M38.2,42.2V46.5M43.4,43.8V46.8" stroke="{INK}" stroke-width="1" stroke-linecap="round" fill="none"/>')


def spinner(cx, cy, r, w):
    a0, a1 = -90, 30
    import math
    x0, y0 = cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0))
    x1, y1 = cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))
    return (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{INK}" stroke-width="{w + OUT_W}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#fff" stroke-width="{w}"/>'
            f'<path d="M{x0:.2f},{y0:.2f}A{r},{r},0,0,1,{x1:.2f},{y1:.2f}" fill="none" stroke="{BLUE}" stroke-width="{w}" stroke-linecap="round"/>')


def double_arrow(L, rot=0, head=6.0, hl=7.0, sw=1.3):
    c = 30
    pts = [(c, c - L), (c + head, c - L + hl), (c + sw, c - L + hl), (c + sw, c + L - hl), (c + head, c + L - hl),
           (c, c + L), (c - head, c + L - hl), (c - sw, c + L - hl), (c - sw, c - L + hl), (c - head, c - L + hl)]
    p = ' '.join(f'{x:.2f},{y:.2f}' for x, y in pts)
    return f'<polygon points="{p}" transform="rotate({rot} 30 30)"/>'


CURSOR_SVG = {
    'arrow': solid(ARROW),
    'app_starting': solid(ARROW) + spinner(52, 52, 5, 2.4),
    'wait': spinner(30, 30, 11, 4.5),
    'help': solid(ARROW) + stroked('M48,45.8A3.6,3.6,0,1,1,53.6,48.8C52.3,49.5,51.6,50.2,51.6,51.8', 2.2)
            + f'<circle cx="51.6" cy="56" r="2.6" fill="{INK}"/><circle cx="51.6" cy="56" r="1.25" fill="#fff"/>',
    'cross': solid('<rect x="29" y="14.5" width="2" height="31"/><rect x="14.5" y="29" width="31" height="2"/>'),
    'ibeam': solid('<path d="M25,17H35V19.4H31.2V40.6H35V43H25V40.6H28.8V19.4H25Z"/>'),
    'hand': solid(HAND) + HAND_LINES,
    'person': solid(HAND) + HAND_LINES + solid('<circle cx="54.3" cy="49.6" r="2.6"/><path d="M49.6,58.6A4.7,4.5,0,0,1,59,58.6Z"/>'),
    'pin': solid(HAND) + HAND_LINES + solid('<path d="M54.6,59C52.1,55.6,50,52.8,50,50.2A4.6,4.6,0,0,1,59.2,50.2C59.2,52.8,57.1,55.6,54.6,59Z"/>')
           + f'<circle cx="54.6" cy="50.2" r="1.6" fill="{INK}"/>',
    'no': stroked('M30,18A12,12,0,1,1,29.99,18ZM21.5,21.5L38.5,38.5', 3.4),
    'size_all': solid(double_arrow(20, 0, 5.5, 6.5) + double_arrow(20, 90, 5.5, 6.5)),
    'size_ns': solid(double_arrow(17, 0)),
    'size_we': solid(double_arrow(17, 90)),
    'size_nesw': solid(double_arrow(16, 45)),
    'size_nwse': solid(double_arrow(16, -45)),
    'up_arrow': solid('<polygon points="30,30 36.5,37.5 31.4,37.5 31.4,55.5 28.6,55.5 28.6,37.5 23.5,37.5"/>'),
}


def render_cursors(out_dir=CURSORS):
    names = sorted(CURSOR_SVG)
    cols = 6
    cells = []
    for i, n in enumerate(names):
        x, y = (i % cols) * 80, (i // cols) * 80
        cells.append(f'<svg style="position:absolute;left:{x}px;top:{y}px" width="60" height="60" viewBox="0 0 60 60" '
                     f'xmlns="http://www.w3.org/2000/svg">{CURSOR_SVG[n]}</svg>')
    html = ('<html><body style="margin:0;background:transparent">' + ''.join(cells) + '</body></html>')
    tmp = tempfile.mkdtemp()
    hp = os.path.join(tmp, 'cursors.html')
    png = os.path.join(tmp, 'cursors.png')
    open(hp, 'w', encoding='utf-8').write(html)
    subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=1',
                    '--default-background-color=00000000', '--window-size=480,320', f'--screenshot={png}',
                    'file:///' + hp.replace('\\', '/')], check=True, capture_output=True)
    sheet = Image.open(png).convert('RGBA')
    os.makedirs(out_dir, exist_ok=True)
    for i, n in enumerate(names):
        x, y = (i % cols) * 80, (i // cols) * 80
        im = sheet.crop((x, y, x + 60, y + 60))
        im.save(os.path.join(out_dir, f'ic_cursor_{n}.webp'), 'WEBP', lossless=True)
    print(len(names), 'cursors ->', out_dir)


def render_wallpaper(path=WALL, w=1440, h=810):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = xx / w, yy / h
    t = np.clip(0.55 * u + 0.45 * v, 0, 1)[..., None]
    c0 = np.array([14, 26, 58], np.float32)      # 深靛蓝
    c1 = np.array([24, 70, 140], np.float32)     # 钴蓝
    c2 = np.array([18, 128, 160], np.float32)    # 青
    base = np.where(t < 0.5, c0 + (c1 - c0) * (t / 0.5), c1 + (c2 - c1) * ((t - 0.5) / 0.5))
    img = Image.fromarray(base.astype(np.uint8), 'RGB').convert('RGBA')

    def blob(cx, cy, rx, ry, color, alpha, blur):
        layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        m = (((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1).astype(np.uint8) * alpha
        a = Image.fromarray(m, 'L').filter(ImageFilter.GaussianBlur(blur))
        layer.paste(Image.new('RGBA', (w, h), color + (255,)), (0, 0), a)
        return layer

    for args in ((1150, 170, 430, 270, (70, 135, 255), 220, 110),
                 (240, 720, 540, 250, (34, 193, 195), 190, 120),
                 (720, 430, 400, 150, (123, 92, 255), 150, 100),
                 (1320, 770, 320, 170, (20, 200, 170), 130, 90)):
        img = Image.alpha_composite(img, blob(*args))
    # 一道斜向柔光带
    band = np.exp(-((0.62 * xx + yy - 900) / 120.0) ** 2) * 20
    hl = Image.fromarray(band.astype(np.uint8), 'L')
    img = Image.alpha_composite(img, Image.merge('RGBA', (Image.new('L', (w, h), 255),) * 3 + (hl,)))
    # 轻微噪点抖动，避免色带
    noise = (np.random.default_rng(7).normal(0, 1.6, (h, w, 1))).astype(np.float32)
    arr = np.clip(np.asarray(img.convert('RGB'), np.float32) + noise, 0, 255).astype(np.uint8)
    Image.fromarray(arr, 'RGB').save(path, 'WEBP', quality=88, method=6)
    print('wallpaper ->', path, os.path.getsize(path), 'bytes')


if __name__ == '__main__':
    render_cursors()
    render_wallpaper()
