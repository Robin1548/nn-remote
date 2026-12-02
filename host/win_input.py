import ctypes
from ctypes import wintypes
import threading
import time
from typing import Iterable, Optional

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetPhysicalCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetPhysicalCursorPos.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.GetPhysicalCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetPhysicalCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

_last_mouse_lock = threading.Lock()
_last_mouse_event: dict = {}

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSCREEN = 0
SM_CYSCREEN = 1

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

_clipboard_lock = threading.Lock()

VK_MAP = {
    "BACKSPACE": 0x08, "BACK": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D, "RETURN": 0x0D,
    "SHIFT": 0x10, "LSHIFT": 0xA0, "RSHIFT": 0xA1,
    "CTRL": 0x11, "CONTROL": 0x11, "LCTRL": 0xA2, "RCTRL": 0xA3,
    "ALT": 0x12, "MENU": 0x12, "LALT": 0xA4, "RALT": 0xA5,
    "PAUSE": 0x13, "CAPSLOCK": 0x14, "CAPS": 0x14,
    "ESC": 0x1B, "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "PAGEUP": 0x21, "PGUP": 0x21, "PAGEDOWN": 0x22, "PGDN": 0x22,
    "END": 0x23, "HOME": 0x24,
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "PRINTSCREEN": 0x2C, "PRTSC": 0x2C,
    "INSERT": 0x2D, "INS": 0x2D, "DELETE": 0x2E, "DEL": 0x2E,
    "WIN": 0x5B, "LWIN": 0x5B, "META": 0x5B, "RWIN": 0x5C, "APPS": 0x5D,
    "VOL_MUTE": 0xAD, "MUTE": 0xAD,
    "VOL_DOWN": 0xAE, "VOLUME_DOWN": 0xAE,
    "VOL_UP": 0xAF, "VOLUME_UP": 0xAF,
    "NUMLOCK": 0x90, "NUM_LOCK": 0x90,
    "SCROLLLOCK": 0x91, "SCROLL_LOCK": 0x91,
    "SNAPSHOT": 0x2C, "SYSRQ": 0x2C, "BREAK": 0x13,
    "MEDIA_NEXT": 0xB0, "MEDIA_PREV": 0xB1, "MEDIA_PLAY": 0xB3,
    "SEMICOLON": 0xBA, "EQUALS": 0xBB, "COMMA": 0xBC, "MINUS": 0xBD,
    "PERIOD": 0xBE, "SLASH": 0xBF, "GRAVE": 0xC0,
    "LBRACKET": 0xDB, "BACKSLASH": 0xDC, "RBRACKET": 0xDD, "QUOTE": 0xDE,
}
for _i in range(1, 13):
    VK_MAP[f"F{_i}"] = 0x6F + _i
for _c in "0123456789":
    VK_MAP[_c] = ord(_c)
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK_MAP[_c] = ord(_c)

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5,
}

ANDROID_KEYCODE_TO_VK = {
    4: 0x1B,    # BACK -> ESC
    7: 0x30, 8: 0x31, 9: 0x32, 10: 0x33, 11: 0x34,
    12: 0x35, 13: 0x36, 14: 0x37, 15: 0x38, 16: 0x39,
    19: 0x26, 20: 0x28, 21: 0x25, 22: 0x27,  # DPAD
    24: 0xAF, 25: 0xAE,
    61: 0x09, 62: 0x20, 66: 0x0D, 67: 0x08,
    68: 0xC0, 69: 0xBD, 70: 0xBB, 71: 0xDB, 72: 0xDD,
    73: 0xDC, 74: 0xBA, 75: 0xDE, 76: 0xBF, 55: 0xBC, 56: 0xBE,
    111: 0x1B, 112: 0x2E,
    113: 0x11, 114: 0xA3,
    115: 0x14, 117: 0x5B, 118: 0x5C,
    122: 0x24, 123: 0x23, 92: 0x21, 93: 0x22, 124: 0x2D,
}
for _idx in range(29, 55):  # KEYCODE_A(29)..KEYCODE_Z(54)
    ANDROID_KEYCODE_TO_VK[_idx] = ord("A") + (_idx - 29)
for _idx in range(131, 143):  # KEYCODE_F1(131)..KEYCODE_F12(142)
    ANDROID_KEYCODE_TO_VK[_idx] = 0x70 + (_idx - 131)

# 完整电脑键盘（符号/Fn/小键盘）用到的 Android KeyEvent 常量。
ANDROID_KEYCODE_TO_VK.update({
    57: 0x12,   # KEYCODE_ALT_LEFT -> VK_MENU
    58: 0x12,   # KEYCODE_ALT_RIGHT
    59: 0x10,   # KEYCODE_SHIFT_LEFT -> VK_SHIFT
    60: 0x10,   # KEYCODE_SHIFT_RIGHT
    82: 0x5D,   # KEYCODE_MENU -> VK_APPS
    116: 0x91,  # KEYCODE_SCROLL_LOCK
    120: 0x2C,  # KEYCODE_SYSRQ -> VK_SNAPSHOT
    121: 0x13,  # KEYCODE_BREAK -> VK_PAUSE
    143: 0x90,  # KEYCODE_NUM_LOCK
    144: 0x60, 145: 0x61, 146: 0x62, 147: 0x63, 148: 0x64,
    149: 0x65, 150: 0x66, 151: 0x67, 152: 0x68, 153: 0x69,
    154: 0x6F,  # NUMPAD_DIVIDE
    155: 0x6A,  # NUMPAD_MULTIPLY
    156: 0x6D,  # NUMPAD_SUBTRACT
    157: 0x6B,  # NUMPAD_ADD
    158: 0x6E,  # NUMPAD_DOT
    159: 0x6C,  # NUMPAD_COMMA -> VK_SEPARATOR
    160: 0x0D,  # NUMPAD_ENTER
    161: 0x92,  # NUMPAD_EQUALS -> VK_OEM_NEC_EQUAL
})


def _send_inputs(items: list[INPUT]) -> int:
    if not items:
        return 0
    arr = (INPUT * len(items))(*items)
    return int(user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))


def resolve_vk(key: object) -> Optional[int]:
    if isinstance(key, int):
        return ANDROID_KEYCODE_TO_VK.get(key, key)
    if isinstance(key, str):
        s = key.strip().upper()
        if s.startswith("VK_"):
            s = s[3:]
        if s in VK_MAP:
            return VK_MAP[s]
        if s.startswith("0X"):
            return int(s, 16)
        if s.isdigit():
            return resolve_vk(int(s))
        if len(s) == 1:
            return ord(s)
    return None


def send_unicode_text(text: str) -> int:
    if not text:
        return 0
    events: list[INPUT] = []
    for ch in text:
        if ch == "\n":
            events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0x0D, wScan=0, dwFlags=0))))
            events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0x0D, wScan=0, dwFlags=KEYEVENTF_KEYUP))))
            continue
        if ch == "\r":
            continue
        if ch == "\t":
            events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0x09, wScan=0, dwFlags=0))))
            events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0x09, wScan=0, dwFlags=KEYEVENTF_KEYUP))))
            continue
        utf16 = ch.encode("utf-16-le")
        for i in range(0, len(utf16), 2):
            code_unit = int.from_bytes(utf16[i : i + 2], "little")
            events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE))))
            events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))))
    return _send_inputs(events)


def send_key_event(vk: int, action: str = "tap", modifiers: Optional[Iterable[str]] = None) -> int:
    mod_vks = []
    if modifiers:
        for m in modifiers:
            mv = resolve_vk(m)
            if mv:
                mod_vks.append(mv)

    events: list[INPUT] = []
    ext_flag = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0

    def add_key(code: int, up: bool):
        fl = (KEYEVENTF_EXTENDEDKEY if code in EXTENDED_VKS else 0) | (KEYEVENTF_KEYUP if up else 0)
        events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=code, wScan=0, dwFlags=fl))))

    if action == "down":
        for mv in mod_vks:
            add_key(mv, False)
        add_key(vk, False)
    elif action == "up":
        add_key(vk, True)
        for mv in reversed(mod_vks):
            add_key(mv, True)
    else:
        for mv in mod_vks:
            add_key(mv, False)
        events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=ext_flag))))
        events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=ext_flag | KEYEVENTF_KEYUP))))
        for mv in reversed(mod_vks):
            add_key(mv, True)

    return _send_inputs(events)


def send_combo(keys: list[str]) -> int:
    vks = [resolve_vk(k) for k in keys]
    vks = [v for v in vks if v is not None]
    if not vks:
        return 0
    events: list[INPUT] = []
    for v in vks:
        fl = KEYEVENTF_EXTENDEDKEY if v in EXTENDED_VKS else 0
        events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=v, wScan=0, dwFlags=fl))))
    for v in reversed(vks):
        fl = (KEYEVENTF_EXTENDEDKEY if v in EXTENDED_VKS else 0) | KEYEVENTF_KEYUP
        events.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(wVk=v, wScan=0, dwFlags=fl))))
    return _send_inputs(events)


SHORTCUTS = {
    "copy": ["CTRL", "C"],
    "paste": ["CTRL", "V"],
    "cut": ["CTRL", "X"],
    "undo": ["CTRL", "Z"],
    "redo": ["CTRL", "Y"],
    "select_all": ["CTRL", "A"],
    "save": ["CTRL", "S"],
    "find": ["CTRL", "F"],
    "alt_tab": ["ALT", "TAB"],
    "win_d": ["WIN", "D"],
    "show_desktop": ["WIN", "D"],
    "show_windows": ["WIN", "TAB"],
    "screenshot": ["WIN", "SHIFT", "S"],
    "task_manager": ["CTRL", "SHIFT", "ESC"],
    "close_window": ["ALT", "F4"],
    "switch_ime": ["CTRL", "SPACE"],
    "win_space": ["WIN", "SPACE"],
    "vol_up": ["VOL_UP"],
    "vol_down": ["VOL_DOWN"],
    "vol_mute": ["VOL_MUTE"],
}


def run_system_action(action: str) -> dict:
    act = action.lower().strip()
    if act == "lock_screen":
        ok = bool(user32.LockWorkStation())
        return {"ok": ok, "action": act}
    if act == "reboot":
        import subprocess
        subprocess.Popen(["shutdown", "/r", "/t", "3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "action": act}
    if act == "shutdown":
        import subprocess
        subprocess.Popen(["shutdown", "/s", "/t", "3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "action": act}
    if act == "abort_shutdown":
        import subprocess
        subprocess.Popen(["shutdown", "/a"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "action": act}
    if act in SHORTCUTS:
        sent = send_combo(SHORTCUTS[act])
        return {"ok": sent > 0, "action": act, "sent": sent}
    return {"ok": False, "error": f"Unknown action: {action}"}


def _norm_to_pixel(nx: float, ny: float, rect: Optional[tuple[int, int, int, int]] = None) -> tuple[int, int, int, int]:
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    vh = max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    nx = max(0.0, min(1.0, float(nx)))
    ny = max(0.0, min(1.0, float(ny)))
    if rect:
        rx, ry, rw, rh = rect
        px = rx + nx * max(1, rw - 1)
        py = ry + ny * max(1, rh - 1)
    else:
        px = vx + nx * max(1, vw - 1)
        py = vy + ny * max(1, vh - 1)
    ipx = int(round(px))
    ipy = int(round(py))
    abs_x = int(round((px - vx) * 65535.0 / max(1, vw - 1)))
    abs_y = int(round((py - vy) * 65535.0 / max(1, vh - 1)))
    return ipx, ipy, max(0, min(65535, abs_x)), max(0, min(65535, abs_y))


def _move_physical_cursor(ipx: int, ipy: int) -> None:
    try:
        if not user32.SetPhysicalCursorPos(ipx, ipy):
            user32.SetCursorPos(ipx, ipy)
    except Exception:
        try:
            user32.SetCursorPos(ipx, ipy)
        except Exception:
            pass


def get_cursor_pos() -> dict:
    pt = wintypes.POINT()
    try:
        if user32.GetPhysicalCursorPos(ctypes.byref(pt)):
            return {"ok": True, "x": int(pt.x), "y": int(pt.y)}
    except Exception:
        pass
    try:
        if user32.GetCursorPos(ctypes.byref(pt)):
            return {"ok": True, "x": int(pt.x), "y": int(pt.y)}
    except Exception:
        pass
    return {"ok": False, "x": 0, "y": 0}


def get_last_mouse_event() -> dict:
    with _last_mouse_lock:
        return dict(_last_mouse_event)


def send_mouse(
    event_type: str,
    dx: float = 0.0,
    dy: float = 0.0,
    nx: Optional[float] = None,
    ny: Optional[float] = None,
    button: str = "left",
    wheel: int = 0,
    hwheel: int = 0,
    display_rect: Optional[tuple[int, int, int, int]] = None,
) -> int:
    events: list[INPUT] = []
    et = event_type.lower()
    target_px: Optional[tuple[int, int]] = None

    if et in ("move_rel", "rel"):
        ix = int(round(dx))
        iy = int(round(dy))
        if ix != 0 or iy != 0:
            events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dx=ix, dy=iy, dwFlags=MOUSEEVENTF_MOVE))))

    elif et in ("move_abs", "abs", "down_abs", "up_abs", "click_abs", "dblclick_abs", "rightclick_abs"):
        if nx is not None and ny is not None:
            ipx, ipy, ax, ay = _norm_to_pixel(nx, ny, display_rect)
            target_px = (ipx, ipy)
            _move_physical_cursor(ipx, ipy)
            events.append(INPUT(
                type=INPUT_MOUSE,
                union=_INPUT_UNION(mi=MOUSEINPUT(dx=ax, dy=ay, dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)),
            ))

    btn_map = {
        "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
        "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    }
    down_f, up_f = btn_map.get(button.lower(), btn_map["left"])

    if et in ("down", "mouse_down", "down_abs"):
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=down_f))))
    elif et in ("up", "mouse_up", "up_abs"):
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=up_f))))
    elif et in ("click", "click_abs"):
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=down_f))))
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=up_f))))
    elif et in ("rightclick_abs",):
        rd, ru = btn_map["right"]
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=rd))))
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=ru))))
    elif et in ("dblclick", "dblclick_abs"):
        for _ in range(2):
            events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=down_f))))
            events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(dwFlags=up_f))))

    if wheel != 0:
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(mouseData=ctypes.c_uint32(int(wheel)).value, dwFlags=MOUSEEVENTF_WHEEL))))
    if hwheel != 0:
        events.append(INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(mouseData=ctypes.c_uint32(int(hwheel)).value, dwFlags=MOUSEEVENTF_HWHEEL))))

    sent = _send_inputs(events)
    with _last_mouse_lock:
        _last_mouse_event.clear()
        _last_mouse_event.update({
            "event": et,
            "nx": nx,
            "ny": ny,
            "button": button,
            "ipx": target_px[0] if target_px else None,
            "ipy": target_px[1] if target_px else None,
            "sent": sent,
            "ts": round(time.time(), 3),
        })
    return sent


def get_clipboard_text() -> str:
    with _clipboard_lock:
        for _ in range(5):
            if user32.OpenClipboard(None):
                try:
                    handle = user32.GetClipboardData(CF_UNICODETEXT)
                    if not handle:
                        return ""
                    ptr = kernel32.GlobalLock(handle)
                    if not ptr:
                        return ""
                    try:
                        return ctypes.wstring_at(ptr)
                    finally:
                        kernel32.GlobalUnlock(handle)
                finally:
                    user32.CloseClipboard()
            time.sleep(0.01)
    return ""


def set_clipboard_text(text: str) -> bool:
    data = (text or "").encode("utf-16-le") + b"\x00\x00"
    with _clipboard_lock:
        for _ in range(5):
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                    if not hmem:
                        return False
                    ptr = kernel32.GlobalLock(hmem)
                    if not ptr:
                        return False
                    try:
                        ctypes.memmove(ptr, data, len(data))
                    finally:
                        kernel32.GlobalUnlock(hmem)
                    if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
                        return False
                    return True
                finally:
                    user32.CloseClipboard()
            time.sleep(0.01)
    return False


kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
kernel32.SetThreadExecutionState.restype = wintypes.DWORD
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_ssize_t]
user32.PostMessageW.restype = wintypes.BOOL

_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002
_HWND_BROADCAST = 0xFFFF
_WM_SYSCOMMAND = 0x0112
_SC_MONITORPOWER = 0xF170


def wake_display() -> None:
    """Wake display from sleep/idle and keep screen active during remote session."""
    try:
        kernel32.SetThreadExecutionState(_ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED)
        user32.PostMessageW(_HWND_BROADCAST, _WM_SYSCOMMAND, _SC_MONITORPOWER, -1)
        send_mouse("move_rel", dx=1, dy=0)
        send_mouse("move_rel", dx=-1, dy=0)
    except Exception:
        pass
