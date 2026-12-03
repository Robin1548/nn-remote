import ctypes
from ctypes import wintypes
import threading
import time
from typing import Iterable, Optional

from keymap import (
    ANDROID_KEYCODE_TO_VK,
    EXTENDED_VKS,
    SHORTCUTS,
    VK_MAP,
    resolve_vk,
)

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
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL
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


def _send_inputs(items: list[INPUT]) -> int:
    if not items:
        return 0
    arr = (INPUT * len(items))(*items)
    return int(user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))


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
                        kernel32.GlobalFree(hmem)
                        return False
                    try:
                        ctypes.memmove(ptr, data, len(data))
                    finally:
                        kernel32.GlobalUnlock(hmem)
                    if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
                        kernel32.GlobalFree(hmem)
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
