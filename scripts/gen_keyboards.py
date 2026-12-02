"""生成手机端「电脑键盘」布局和游戏虚拟按键默认方案（nn 远程自有布局）。

输出：
  android/app/src/main/assets/keyboard/remote_keyboard_{main_win,symbol_win,fn}.json
  android/app/src/main/assets/default_vk_plan.json
  web/assets/ 下同名文件（网页端复用）

keyCode 使用 Android KeyEvent 常量；displayName 为 "符" / "ABC" / "Fn" 的键用于切换面板。
"""
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ANDROID_ASSETS = REPO / "android/app/src/main/assets"
WEB_ASSETS = REPO / "web/assets"

# ---- Android KeyEvent 键码 ----
KC = {
    "0": 7, "1": 8, "2": 9, "3": 10, "4": 11, "5": 12, "6": 13, "7": 14, "8": 15, "9": 16,
    **{chr(ord("a") + i): 29 + i for i in range(26)},
    "UP": 19, "DOWN": 20, "LEFT": 21, "RIGHT": 22,
    ",": 55, ".": 56, "ALT": 57, "SHIFT": 59, "TAB": 61, "SPACE": 62, "ENTER": 66, "DEL": 67,
    "`": 68, "-": 69, "=": 70, "[": 71, "]": 72, "\\": 73, ";": 74, "'": 75, "/": 76,
    "PGUP": 92, "PGDN": 93, "ESC": 111, "FDEL": 112, "CTRL": 113, "CAPS": 115, "SCRL": 116,
    "WIN": 117, "PRTSC": 120, "PAUSE": 121, "HOME": 122, "END": 123, "INS": 124,
    **{f"F{i}": 130 + i for i in range(1, 13)},
    "NUMLOCK": 143, **{f"N{i}": 144 + i for i in range(10)},
    "N/": 154, "N*": 155, "N-": 156, "N+": 157, "N.": 158, "NENTER": 160,
}

SHIFTED = {"1": "!", "2": "@", "3": "#", "4": "$", "5": "%", "6": "^", "7": "&", "8": "*", "9": "(",
           "0": ")", "`": "~", "-": "_", "=": "+", "[": "{", "]": "}", "\\": "|", ";": ":", "'": '"',
           ",": "<", ".": ">", "/": "?"}


def key(name, code=None, width=1.0, style="", shift=None, force_shift=False):
    k = {"displayName": name, "keyCode": KC[code] if isinstance(code, str) else (code if code is not None else KC[name]),
         "width": width}
    if style:
        k["style"] = style
    if force_shift:
        # 符号面板直接显示 shifted 字符，点击时必须让主机按下 Shift。
        k["forceShift"] = True
    s = shift if shift is not None else SHIFTED.get(name)
    if s:
        k["shiftDisplayName"] = s
    return k


def fn_key(name, code, width=1.0):
    return key(name, code, width, "functional")


def row(*keys):
    return {"height": 1.0, "keyItemList": list(keys)}


def board(rows):
    return {"version": 1, "keyRowList": rows}


main_board = board([
    row(fn_key("Esc", "ESC"), *[key(c) for c in "1234567890"], fn_key("⌫", "DEL", 1.4)),
    row(fn_key("Tab", "TAB", 1.3), *[key(c) for c in "qwertyuiop"], key("\\", width=1.1)),
    row(fn_key("Caps", "CAPS", 1.6), *[key(c) for c in "asdfghjkl"], fn_key("⏎", "ENTER", 1.8)),
    row(fn_key("Shift", "SHIFT", 2.0), *[key(c) for c in "zxcvbnm"], key(","), key("."), fn_key("↑", "UP")),
    row(fn_key("Ctrl", "CTRL", 1.2), fn_key("Win", "WIN", 1.2), fn_key("Alt", "ALT", 1.2),
        fn_key("符", 0), key("Space", "SPACE", 4.0), fn_key("Fn", 0), fn_key("←", "LEFT"),
        fn_key("↓", "DOWN"), fn_key("→", "RIGHT")),
])

symbol = board([
    row(*[key(SHIFTED[c], c, shift="", force_shift=True) for c in "1234567890"], fn_key("⌫", "DEL", 1.4)),
    row(*[key(c) for c in "`-=[]\\;',./"]),
    row(*[key(SHIFTED[c], c, shift="", force_shift=True) for c in "`-=[]\\;',./"]),
    row(fn_key("Shift", "SHIFT", 1.6), fn_key("Tab", "TAB", 1.3), key("Space", "SPACE", 4.0),
        fn_key("⏎", "ENTER", 1.8)),
    row(fn_key("Ctrl", "CTRL", 1.2), fn_key("Alt", "ALT", 1.2), fn_key("ABC", 0, 1.4),
        fn_key("Fn", 0, 1.2), fn_key("←", "LEFT"), fn_key("↑", "UP"), fn_key("↓", "DOWN"), fn_key("→", "RIGHT")),
])

fn = board([
    row(*[key(f"F{i}", f"F{i}") for i in range(1, 7)], fn_key("Esc", "ESC")),
    row(*[key(f"F{i}", f"F{i}") for i in range(7, 13)], fn_key("PrtSc", "PRTSC")),
    row(key("Ins", "INS", 1.4), key("Home", "HOME", 1.4), key("PgUp", "PGUP", 1.4),
        key("7", "N7"), key("8", "N8"), key("9", "N9"), key("−", "N-")),
    row(key("Del", "FDEL", 1.4), key("End", "END", 1.4), key("PgDn", "PGDN", 1.4),
        key("4", "N4"), key("5", "N5"), key("6", "N6"), key("+", "N+")),
    row(fn_key("ABC", 0, 1.4), fn_key("↑", "UP", 1.4), key("Pause", "PAUSE", 1.4),
        key("1", "N1"), key("2", "N2"), key("3", "N3"), key("⏎", "NENTER")),
    row(fn_key("←", "LEFT", 1.4), fn_key("↓", "DOWN", 1.4), fn_key("→", "RIGHT", 1.4),
        key("0", "N0", 2.0), key(".", "N."), key("Num", "NUMLOCK")),
])


def vk(label, disp, x, y, r=20, drag=False, vtype="single_key"):
    k = {"type": vtype, "label": label, "display_name": disp, "description": "",
         "icon": {"position": {"layout": "global", "rel_x": x, "rel_y": y}, "visibility": True, "radius": r}}
    if vtype == "single_key":
        k["extra"] = {"press_can_be_dragged": drag, "press_and_lock": False}
    return k


# 游戏按键默认方案：左手方向 + 右手鼠标/常用键（坐标为屏幕百分比）
vk_plan = [{
    "config_info": {"name": "默认方案", "source": "nn-remote"},
    "virtual_keys": [
        vk("W+A+S+D", "wasd", 18, 70, 68, vtype="direction_swipehold"),
        vk("", "", 10, 40, 20, vtype="directional_mouse_scroll") | {"extra": {"sensitivity": 50}},
        vk("ESCAPE", "Esc", 8, 8, 20),
        vk("TAB", "Tab", 16, 8, 20),
        vk("SHIFT_LEFT", "Shift", 30, 88, 20),
        vk("CTRL_LEFT", "Ctrl", 37, 88, 20),
        vk("MOUSE_PRIMARY", "左键", 76, 72, 22, drag=True),
        vk("MOUSE_SECONDARY", "右键", 84, 60, 20, drag=True),
        vk("SPACE", "Space", 84, 86, 22),
        vk("E", "E", 90, 40, 18),
        vk("R", "R", 90, 28, 18),
        vk("Q", "Q", 82, 28, 18),
        vk("ENTER", "Enter", 92, 86, 20),
    ],
}]


def dump(obj, rel):
    for base in (ANDROID_ASSETS, WEB_ASSETS):
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    for d in (ANDROID_ASSETS / "keyboard", WEB_ASSETS / "keyboard"):
        if d.exists():
            shutil.rmtree(d)
    for f in ("key_codes.json",):
        for base in (ANDROID_ASSETS, WEB_ASSETS):
            (base / f).unlink(missing_ok=True)
    dump(main_board, "keyboard/remote_keyboard_main_win.json")
    dump(symbol, "keyboard/remote_keyboard_symbol_win.json")
    dump(fn, "keyboard/remote_keyboard_fn.json")
    dump(vk_plan, "default_vk_plan.json")
    print("keyboards + vk plan written")


if __name__ == "__main__":
    main()
