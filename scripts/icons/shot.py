"""Chrome headless 截图并切块：python shot.py <html> <输出前缀> [宽] [高] [块高]
生成 <前缀>.png 以及 <前缀>_part0.png ... （去掉底部空白）。"""
import os
import subprocess
import sys

from PIL import Image

CHROME = r'C:/Program Files/Google/Chrome/Application/chrome.exe'


def shot(html_path, prefix, w=1240, h=3000, block=760):
    png = prefix + '.png'
    url = 'file:///' + os.path.abspath(html_path).replace('\\', '/')
    subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--allow-file-access-from-files',
                    '--hide-scrollbars', f'--window-size={w},{h}', f'--screenshot={png}', url],
                   check=True, capture_output=True)
    im = Image.open(png).convert('RGB')
    # 裁掉底部纯背景
    bg = im.getpixel((w - 2, h - 2))
    y = h - 1
    while y > 0 and all(im.getpixel((x, y)) == bg for x in range(0, w, 7)):
        y -= 1
    im = im.crop((0, 0, w, min(h, y + 10)))
    im.save(png)
    n = 0
    for i in range(0, im.size[1], block):
        im.crop((0, i, w, min(im.size[1], i + block))).save(f'{prefix}_part{n}.png')
        n += 1
    print(png, im.size, n, 'parts')


if __name__ == '__main__':
    a = sys.argv[1:]
    shot(a[0], a[1], *(int(x) for x in a[2:]))
