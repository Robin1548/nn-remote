"""Linux native input, mouse, keyboard, and clipboard engine.

Priority order for input injection:
  1. X11 direct ctypes (libX11.so.6 + libXtst.so.6) — lowest latency
  2. xdotool CLI fallback (when X11 DISPLAY exists without libXtst)
  3. ydotool CLI fallback (Wayland / uinput environments)
  4. Safe no-op fallback (headless CI / missing tools)

Clipboard backend:
  - Wayland: wl-paste / wl-copy
  - X11 / fallback: xclip / xsel

Public API mirrors host/win_input.py 1:1 so platform_backend can swap seamlessly.
"""
from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import os
import shutil
import subprocess
import threading
import time
from typing import Iterable, Optional

from keymap import (
    ANDROID_KEYCODE_TO_VK,
    EXTENDED_VKS,
    SHORTCUTS,
    VK_MAP,
    resolve_vk,
    vk_to_evdev,
    vk_to_x11_keysym,
    vk_to_xdotool,
)

__all__ = [
    "VK_MAP",
    "EXTENDED_VKS",
    "ANDROID_KEYCODE_TO_VK",
    "SHORTCUTS",
    "resolve_vk",
    "vk_to_x11_keysym",
    "vk_to_xdotool",
    "vk_to_evdev",
    "detect_input_backend",
    "send_unicode_text",
    "send_key_event",
    "send_combo",
    "run_system_action",
    "send_mouse",
    "get_cursor_pos",
    "get_last_mouse_event",
    "get_clipboard_text",
    "set_clipboard_text",
    "wake_display",
]

_last_mouse_lock = threading.Lock()
_last_mouse_event: dict = {}

_SHIFTED_ASCII: dict[str, int] = {
    "!": 0x0021, "@": 0x0040, "#": 0x0023, "$": 0x0024, "%": 0x0025,
    "^": 0x005E, "&": 0x0026, "*": 0x002A, "(": 0x0028, ")": 0x0029,
    "_": 0x005F, "+": 0x002B, "{": 0x007B, "}": 0x007D, "|": 0x007C,
    ":": 0x003A, '"': 0x0022, "<": 0x003C, ">": 0x003E, "?": 0x003F,
    "~": 0x007E,
}

_X11_SHIFT_KEYSYM = 0xFFE1
_X11_BUTTON_MAP = {"left": 1, "middle": 2, "right": 3}
# ydotool click codes: 0x40=down, 0x80=up, 0xC0=click; low nibble 0=left, 1=right, 2=middle
_YDOTOOL_BTN = {"left": 0, "right": 1, "middle": 2}


def _load_shared_lib(preferred_names: tuple[str, ...], find_name: str):
    for name in preferred_names:
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    found = ctypes.util.find_library(find_name)
    if found:
        try:
            return ctypes.CDLL(found)
        except OSError:
            pass
    return None


class _X11Backend:
    """Thread-safe ctypes wrapper around libX11 + libXtst."""

    def __init__(self, libx11=None, libxtst=None, display_name: Optional[bytes] = None):
        self._lock = threading.Lock()
        self._x11 = libx11
        self._xtst = libxtst
        self._display_name = display_name
        self._dpy = None
        self._initialized = False
        self._available = False
        if libx11 is not None and libxtst is not None:
            self._configure_signatures(libx11, libxtst)

    @staticmethod
    def _configure_signatures(x11, xtst) -> None:
        try:
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XCloseDisplay.restype = ctypes.c_int
            x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
            x11.XDefaultScreen.restype = ctypes.c_int
            x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
            x11.XRootWindow.restype = ctypes.c_ulong
            x11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
            x11.XDisplayWidth.restype = ctypes.c_int
            x11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
            x11.XDisplayHeight.restype = ctypes.c_int
            x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            x11.XKeysymToKeycode.restype = ctypes.c_ubyte
            x11.XFlush.argtypes = [ctypes.c_void_p]
            x11.XFlush.restype = ctypes.c_int
            x11.XQueryPointer.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_uint),
            ]
            x11.XQueryPointer.restype = ctypes.c_int

            xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeMotionEvent.restype = ctypes.c_int
            xtst.XTestFakeRelativeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeRelativeMotionEvent.restype = ctypes.c_int
            xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeButtonEvent.restype = ctypes.c_int
            xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeKeyEvent.restype = ctypes.c_int
        except Exception:
            # Allow lightweight mock objects in unit tests without ctypes argtypes support
            pass

    def _ensure_open_locked(self) -> bool:
        if self._dpy:
            return True
        if self._initialized:
            return False
        self._initialized = True
        if self._x11 is None:
            if not os.environ.get("DISPLAY"):
                return False
            self._x11 = _load_shared_lib(("libX11.so.6", "libX11.so"), "X11")
            self._xtst = _load_shared_lib(("libXtst.so.6", "libXtst.so"), "Xtst")
            if self._x11 is None or self._xtst is None:
                return False
            self._configure_signatures(self._x11, self._xtst)
        try:
            dpy = self._x11.XOpenDisplay(self._display_name)
            if not dpy:
                return False
            self._dpy = dpy
            self._available = True
            return True
        except Exception:
            return False

    def is_available(self) -> bool:
        with self._lock:
            return self._ensure_open_locked()

    def close(self) -> None:
        with self._lock:
            if self._dpy and self._x11 is not None:
                try:
                    self._x11.XCloseDisplay(self._dpy)
                except Exception:
                    pass
            self._dpy = None
            self._available = False

    def screen_size(self) -> tuple[int, int]:
        with self._lock:
            if not self._ensure_open_locked():
                return 1920, 1080
            try:
                scr = int(self._x11.XDefaultScreen(self._dpy))
                w = max(1, int(self._x11.XDisplayWidth(self._dpy, scr)))
                h = max(1, int(self._x11.XDisplayHeight(self._dpy, scr)))
                return w, h
            except Exception:
                return 1920, 1080

    def query_pointer(self) -> Optional[tuple[int, int]]:
        with self._lock:
            if not self._ensure_open_locked():
                return None
            try:
                scr = int(self._x11.XDefaultScreen(self._dpy))
                root = self._x11.XRootWindow(self._dpy, scr)
                root_ret = ctypes.c_ulong()
                child_ret = ctypes.c_ulong()
                rx = ctypes.c_int()
                ry = ctypes.c_int()
                wx = ctypes.c_int()
                wy = ctypes.c_int()
                mask = ctypes.c_uint()
                ok = self._x11.XQueryPointer(
                    self._dpy, root,
                    ctypes.byref(root_ret), ctypes.byref(child_ret),
                    ctypes.byref(rx), ctypes.byref(ry),
                    ctypes.byref(wx), ctypes.byref(wy),
                    ctypes.byref(mask),
                )
                if ok:
                    return int(rx.value), int(ry.value)
            except Exception:
                pass
            return None

    def move_abs(self, x: int, y: int) -> int:
        with self._lock:
            if not self._ensure_open_locked():
                return 0
            self._xtst.XTestFakeMotionEvent(self._dpy, -1, int(x), int(y), 0)
            self._x11.XFlush(self._dpy)
            return 1

    def move_rel(self, dx: int, dy: int) -> int:
        with self._lock:
            if not self._ensure_open_locked():
                return 0
            self._xtst.XTestFakeRelativeMotionEvent(self._dpy, int(dx), int(dy), 0)
            self._x11.XFlush(self._dpy)
            return 1

    def button(self, btn_num: int, is_press: bool) -> int:
        with self._lock:
            if not self._ensure_open_locked():
                return 0
            self._xtst.XTestFakeButtonEvent(self._dpy, int(btn_num), 1 if is_press else 0, 0)
            self._x11.XFlush(self._dpy)
            return 1

    def key_sequence(self, ops: list[tuple[int, bool]]) -> int:
        """Send [(keysym, is_press), ...] atomically under the X11 lock."""
        if not ops:
            return 0
        with self._lock:
            if not self._ensure_open_locked():
                return 0
            sent = 0
            for keysym, is_press in ops:
                kc = int(self._x11.XKeysymToKeycode(self._dpy, int(keysym)))
                if kc <= 0:
                    continue
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1 if is_press else 0, 0)
                sent += 1
            if sent > 0:
                self._x11.XFlush(self._dpy)
            return sent


_x11_backend = _X11Backend()
atexit.register(_x11_backend.close)


def detect_input_backend(env: Optional[dict] = None) -> str:
    """Return active Linux input backend name: 'x11' | 'xdotool' | 'ydotool' | 'none'."""
    e = os.environ if env is None else env
    sess_type = (e.get("XDG_SESSION_TYPE") or "").strip().lower()
    is_wayland = bool(e.get("WAYLAND_DISPLAY")) or sess_type == "wayland"
    has_display = bool(e.get("DISPLAY"))

    if not is_wayland and has_display:
        if env is None and _x11_backend.is_available():
            return "x11"
        if env is not None and _x11_backend._available:
            return "x11"
        if shutil.which("xdotool"):
            return "xdotool"
        if shutil.which("ydotool"):
            return "ydotool"
        return "none"

    if is_wayland:
        if shutil.which("ydotool"):
            return "ydotool"
        # XWayland fallback if DISPLAY is exported alongside Wayland
        if has_display:
            if env is None and _x11_backend.is_available():
                return "x11"
            if shutil.which("xdotool"):
                return "xdotool"
        return "none"

    # Neither DISPLAY nor WAYLAND_DISPLAY set
    if shutil.which("ydotool"):
        return "ydotool"
    return "none"


def _run_tool(cmd: list[str], *, input_text: Optional[str] = None, timeout: float = 3.0) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception:
        return None


def _norm_to_pixel(nx: float, ny: float, rect: Optional[tuple[int, int, int, int]] = None) -> tuple[int, int]:
    nx_c = max(0.0, min(1.0, float(nx)))
    ny_c = max(0.0, min(1.0, float(ny)))
    if rect and rect[2] > 0 and rect[3] > 0:
        rx, ry, rw, rh = rect
        px = rx + nx_c * max(1, rw - 1)
        py = ry + ny_c * max(1, rh - 1)
        return int(round(px)), int(round(py))
    sw, sh = _x11_backend.screen_size()
    return int(round(nx_c * max(1, sw - 1))), int(round(ny_c * max(1, sh - 1)))


def get_cursor_pos() -> dict:
    pos = _x11_backend.query_pointer()
    if pos is not None:
        return {"ok": True, "x": pos[0], "y": pos[1]}
    if shutil.which("xdotool") and os.environ.get("DISPLAY"):
        res = _run_tool(["xdotool", "getmouselocation", "--shell"], timeout=1.5)
        if res and res.returncode == 0 and res.stdout:
            vals: dict[str, int] = {}
            for line in res.stdout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    try:
                        vals[k.strip()] = int(v.strip())
                    except ValueError:
                        pass
            if "X" in vals and "Y" in vals:
                return {"ok": True, "x": vals["X"], "y": vals["Y"]}
    return {"ok": False, "x": 0, "y": 0}


def get_last_mouse_event() -> dict:
    with _last_mouse_lock:
        return dict(_last_mouse_event)


def _wheel_notches(delta: int) -> int:
    if delta == 0:
        return 0
    return max(1, min(20, int(round(abs(delta) / 120.0)) or 1))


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
    et = (event_type or "").lower()
    btn = (button or "left").lower()
    if et == "rightclick_abs":
        btn = "right"
    x11_btn = _X11_BUTTON_MAP.get(btn, 1)
    ydo_btn = _YDOTOOL_BTN.get(btn, 0)
    target_px: Optional[tuple[int, int]] = None
    sent = 0
    backend = detect_input_backend()

    if et in ("move_abs", "abs", "down_abs", "up_abs", "click_abs", "dblclick_abs", "rightclick_abs"):
        if nx is not None and ny is not None:
            target_px = _norm_to_pixel(nx, ny, display_rect)

    if backend == "x11":
        if et in ("move_rel", "rel"):
            ix, iy = int(round(dx)), int(round(dy))
            if ix != 0 or iy != 0:
                sent += _x11_backend.move_rel(ix, iy)
        elif target_px is not None:
            sent += _x11_backend.move_abs(target_px[0], target_px[1])

        if et in ("down", "mouse_down", "down_abs"):
            sent += _x11_backend.button(x11_btn, True)
        elif et in ("up", "mouse_up", "up_abs"):
            sent += _x11_backend.button(x11_btn, False)
        elif et in ("click", "click_abs", "rightclick_abs"):
            sent += _x11_backend.button(x11_btn, True)
            sent += _x11_backend.button(x11_btn, False)
        elif et in ("dblclick", "dblclick_abs"):
            for _ in range(2):
                sent += _x11_backend.button(x11_btn, True)
                sent += _x11_backend.button(x11_btn, False)

        if wheel != 0:
            wbtn = 4 if wheel > 0 else 5
            for _ in range(_wheel_notches(wheel)):
                sent += _x11_backend.button(wbtn, True)
                sent += _x11_backend.button(wbtn, False)
        if hwheel != 0:
            hbtn = 7 if hwheel > 0 else 6
            for _ in range(_wheel_notches(hwheel)):
                sent += _x11_backend.button(hbtn, True)
                sent += _x11_backend.button(hbtn, False)

    elif backend == "xdotool":
        if et in ("move_rel", "rel"):
            ix, iy = int(round(dx)), int(round(dy))
            if ix != 0 or iy != 0:
                res = _run_tool(["xdotool", "mousemove_relative", "--", str(ix), str(iy)])
                sent += 1 if res and res.returncode == 0 else 0
        elif target_px is not None:
            res = _run_tool(["xdotool", "mousemove", "--sync", str(target_px[0]), str(target_px[1])])
            sent += 1 if res and res.returncode == 0 else 0

        if et in ("down", "mouse_down", "down_abs"):
            res = _run_tool(["xdotool", "mousedown", str(x11_btn)])
            sent += 1 if res and res.returncode == 0 else 0
        elif et in ("up", "mouse_up", "up_abs"):
            res = _run_tool(["xdotool", "mouseup", str(x11_btn)])
            sent += 1 if res and res.returncode == 0 else 0
        elif et in ("click", "click_abs", "rightclick_abs"):
            res = _run_tool(["xdotool", "click", str(x11_btn)])
            sent += 2 if res and res.returncode == 0 else 0
        elif et in ("dblclick", "dblclick_abs"):
            res = _run_tool(["xdotool", "click", "--repeat", "2", str(x11_btn)])
            sent += 4 if res and res.returncode == 0 else 0

        if wheel != 0:
            wbtn = 4 if wheel > 0 else 5
            n = _wheel_notches(wheel)
            res = _run_tool(["xdotool", "click", "--repeat", str(n), str(wbtn)])
            sent += n if res and res.returncode == 0 else 0
        if hwheel != 0:
            hbtn = 7 if hwheel > 0 else 6
            n = _wheel_notches(hwheel)
            res = _run_tool(["xdotool", "click", "--repeat", str(n), str(hbtn)])
            sent += n if res and res.returncode == 0 else 0

    elif backend == "ydotool":
        if et in ("move_rel", "rel"):
            ix, iy = int(round(dx)), int(round(dy))
            if ix != 0 or iy != 0:
                res = _run_tool(["ydotool", "mousemove", "-x", str(ix), "-y", str(iy)])
                sent += 1 if res and res.returncode == 0 else 0
        elif target_px is not None:
            res = _run_tool(["ydotool", "mousemove", "--absolute", "-x", str(target_px[0]), "-y", str(target_px[1])])
            sent += 1 if res and res.returncode == 0 else 0

        if et in ("down", "mouse_down", "down_abs"):
            res = _run_tool(["ydotool", "click", f"0x{0x40 | ydo_btn:02X}"])
            sent += 1 if res and res.returncode == 0 else 0
        elif et in ("up", "mouse_up", "up_abs"):
            res = _run_tool(["ydotool", "click", f"0x{0x80 | ydo_btn:02X}"])
            sent += 1 if res and res.returncode == 0 else 0
        elif et in ("click", "click_abs", "rightclick_abs"):
            res = _run_tool(["ydotool", "click", f"0x{0xC0 | ydo_btn:02X}"])
            sent += 2 if res and res.returncode == 0 else 0
        elif et in ("dblclick", "dblclick_abs"):
            res = _run_tool(["ydotool", "click", "--repeat", "2", f"0x{0xC0 | ydo_btn:02X}"])
            sent += 4 if res and res.returncode == 0 else 0

        if wheel != 0:
            n = _wheel_notches(wheel)
            signed = n if wheel > 0 else -n
            res = _run_tool(["ydotool", "mousemove", "-w", "-x", "0", "-y", str(signed)])
            sent += n if res and res.returncode == 0 else 0
        if hwheel != 0:
            n = _wheel_notches(hwheel)
            signed = n if hwheel > 0 else -n
            res = _run_tool(["ydotool", "mousemove", "-w", "-x", str(signed), "-y", "0"])
            sent += n if res and res.returncode == 0 else 0

    with _last_mouse_lock:
        _last_mouse_event.clear()
        _last_mouse_event.update({
            "event": et,
            "nx": nx,
            "ny": ny,
            "button": btn,
            "ipx": target_px[0] if target_px else None,
            "ipy": target_px[1] if target_px else None,
            "sent": sent,
            "backend": backend,
            "ts": round(time.time(), 3),
        })
    return sent


def send_key_event(vk: int, action: str = "tap", modifiers: Optional[Iterable[str]] = None) -> int:
    mod_vks: list[int] = []
    if modifiers:
        for m in modifiers:
            mv = resolve_vk(m)
            if mv is not None:
                mod_vks.append(mv)

    act = (action or "tap").lower()
    backend = detect_input_backend()

    if backend == "x11":
        ks = vk_to_x11_keysym(vk)
        if ks is None:
            return 0
        mod_ks = [k for k in (vk_to_x11_keysym(mv) for mv in mod_vks) if k is not None]
        ops: list[tuple[int, bool]] = []
        if act == "down":
            for mks in mod_ks:
                ops.append((mks, True))
            ops.append((ks, True))
        elif act == "up":
            ops.append((ks, False))
            for mks in reversed(mod_ks):
                ops.append((mks, False))
        else:
            for mks in mod_ks:
                ops.append((mks, True))
            ops.append((ks, True))
            ops.append((ks, False))
            for mks in reversed(mod_ks):
                ops.append((mks, False))
        return _x11_backend.key_sequence(ops)

    if backend == "xdotool":
        kname = vk_to_xdotool(vk)
        if not kname:
            return 0
        mnames = [n for n in (vk_to_xdotool(mv) for mv in mod_vks) if n]
        if act == "down":
            cmd = ["xdotool"]
            for mn in mnames:
                cmd.extend(["keydown", mn])
            cmd.extend(["keydown", kname])
            res = _run_tool(cmd)
            return (len(mnames) + 1) if res and res.returncode == 0 else 0
        if act == "up":
            cmd = ["xdotool", "keyup", kname]
            for mn in reversed(mnames):
                cmd.extend(["keyup", mn])
            res = _run_tool(cmd)
            return (len(mnames) + 1) if res and res.returncode == 0 else 0
        combo = "+".join([*mnames, kname])
        cmd = ["xdotool", "key", "--clearmodifiers", combo] if not mnames else ["xdotool", "key", combo]
        res = _run_tool(cmd)
        return (len(mnames) + 1) * 2 if res and res.returncode == 0 else 0

    if backend == "ydotool":
        ev = vk_to_evdev(vk)
        if ev is None:
            return 0
        mod_evs = [e for e in (vk_to_evdev(mv) for mv in mod_vks) if e is not None]
        seq: list[str] = []
        if act == "down":
            for me in mod_evs:
                seq.append(f"{me}:1")
            seq.append(f"{ev}:1")
        elif act == "up":
            seq.append(f"{ev}:0")
            for me in reversed(mod_evs):
                seq.append(f"{me}:0")
        else:
            for me in mod_evs:
                seq.append(f"{me}:1")
            seq.append(f"{ev}:1")
            seq.append(f"{ev}:0")
            for me in reversed(mod_evs):
                seq.append(f"{me}:0")
        res = _run_tool(["ydotool", "key", *seq])
        return len(seq) if res and res.returncode == 0 else 0

    return 0


def send_combo(keys: list[str]) -> int:
    vks = [v for v in (resolve_vk(k) for k in keys) if v is not None]
    if not vks:
        return 0
    backend = detect_input_backend()
    if backend == "x11":
        ksyms = [k for k in (vk_to_x11_keysym(v) for v in vks) if k is not None]
        if not ksyms:
            return 0
        ops = [(k, True) for k in ksyms] + [(k, False) for k in reversed(ksyms)]
        return _x11_backend.key_sequence(ops)
    if backend == "xdotool":
        names = [n for n in (vk_to_xdotool(v) for v in vks) if n]
        if not names:
            return 0
        res = _run_tool(["xdotool", "key", "+".join(names)])
        return len(names) * 2 if res and res.returncode == 0 else 0
    if backend == "ydotool":
        evs = [e for e in (vk_to_evdev(v) for v in vks) if e is not None]
        if not evs:
            return 0
        seq = [f"{e}:1" for e in evs] + [f"{e}:0" for e in reversed(evs)]
        res = _run_tool(["ydotool", "key", *seq])
        return len(seq) if res and res.returncode == 0 else 0
    return 0


def _send_ascii_via_x11(text: str) -> int:
    ops: list[tuple[int, bool]] = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            ops.append((0xFF0D, True))
            ops.append((0xFF0D, False))
            continue
        if ch == "\t":
            ops.append((0xFF09, True))
            ops.append((0xFF09, False))
            continue
        need_shift = ch.isupper() or ch in _SHIFTED_ASCII
        ks = _SHIFTED_ASCII.get(ch, ord(ch))
        if need_shift:
            ops.append((_X11_SHIFT_KEYSYM, True))
        ops.append((ks, True))
        ops.append((ks, False))
        if need_shift:
            ops.append((_X11_SHIFT_KEYSYM, False))
    return _x11_backend.key_sequence(ops)


def send_unicode_text(text: str) -> int:
    if not text:
        return 0
    clean = text.replace("\r\n", "\n").replace("\r", "")
    is_ascii_simple = all((ch in "\n\t") or (0x20 <= ord(ch) <= 0x7E) for ch in clean)
    backend = detect_input_backend()

    if is_ascii_simple and backend == "x11":
        sent = _send_ascii_via_x11(clean)
        if sent > 0:
            return sent

    # Prefer wtype on Wayland for full Unicode support
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wtype"):
        res = _run_tool(["wtype", "--", clean], timeout=5.0)
        if res and res.returncode == 0:
            return len(clean)

    # xdotool handles full Unicode typing on X11
    if os.environ.get("DISPLAY") and shutil.which("xdotool"):
        res = _run_tool(["xdotool", "type", "--clearmodifiers", "--delay", "1", "--", clean], timeout=5.0)
        if res and res.returncode == 0:
            return len(clean)

    if is_ascii_simple and shutil.which("ydotool"):
        res = _run_tool(["ydotool", "type", "--", clean], timeout=5.0)
        if res and res.returncode == 0:
            return len(clean)

    # Final fallback for CJK/Unicode when xdotool/wtype missing: clipboard + Ctrl+V
    prev_clip = get_clipboard_text()
    if set_clipboard_text(clean):
        sent = send_combo(["CTRL", "V"])
        if sent > 0:
            if prev_clip and prev_clip != clean:
                def _restore():
                    time.sleep(0.18)
                    set_clipboard_text(prev_clip)
                threading.Thread(target=_restore, daemon=True).start()
            return len(clean)
    return 0


def get_clipboard_text() -> str:
    cmds: list[list[str]] = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        cmds.append(["wl-paste", "--no-newline"])
    if shutil.which("xclip"):
        cmds.append(["xclip", "-selection", "clipboard", "-o"])
    if shutil.which("xsel"):
        cmds.append(["xsel", "--clipboard", "--output"])
    if not os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        cmds.append(["wl-paste", "--no-newline"])

    for cmd in cmds:
        res = _run_tool(cmd, timeout=1.5)
        if res is not None and res.returncode == 0:
            return res.stdout or ""
    return ""


def set_clipboard_text(text: str) -> bool:
    payload = (text or "").encode("utf-8")
    cmds: list[list[str]] = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        cmds.append(["wl-copy"])
    if shutil.which("xclip"):
        cmds.append(["xclip", "-selection", "clipboard", "-i"])
    if shutil.which("xsel"):
        cmds.append(["xsel", "--clipboard", "--input"])
    if not os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        cmds.append(["wl-copy"])

    for cmd in cmds:
        try:
            # Must NOT capture stdout/stderr for xclip/wl-copy because they fork a
            # background selection owner that inherits open pipes and would hang wait().
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            assert proc.stdin is not None
            proc.stdin.write(payload)
            proc.stdin.close()
            rc = proc.wait(timeout=1.5)
            if rc == 0:
                return True
        except Exception:
            continue
    return False


def _try_spawn(candidates: list[list[str]]) -> bool:
    for cmd in candidates:
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
                return True
            except Exception:
                continue
    return False


def run_system_action(action: str) -> dict:
    act = (action or "").lower().strip()
    if act == "lock_screen":
        ok = _try_spawn([
            ["loginctl", "lock-session"],
            ["xdg-screensaver", "lock"],
            ["gnome-screensaver-command", "-l"],
            ["dm-tool", "lock"],
        ])
        return {"ok": ok, "action": act}
    if act == "reboot":
        ok = _try_spawn([["systemctl", "reboot"], ["shutdown", "-r", "+0"]])
        return {"ok": ok, "action": act}
    if act == "shutdown":
        ok = _try_spawn([["systemctl", "poweroff"], ["shutdown", "-h", "now"]])
        return {"ok": ok, "action": act}
    if act == "abort_shutdown":
        ok = _try_spawn([["shutdown", "-c"]])
        return {"ok": ok, "action": act}
    if act in SHORTCUTS:
        sent = send_combo(SHORTCUTS[act])
        return {"ok": sent > 0, "action": act, "sent": sent}
    return {"ok": False, "error": f"Unknown action: {action}"}


def wake_display() -> None:
    """Wake X11 DPMS / screensaver or nudge cursor slightly."""
    try:
        if os.environ.get("DISPLAY") and shutil.which("xset"):
            _run_tool(["xset", "dpms", "force", "on"], timeout=1.0)
            _run_tool(["xset", "s", "reset"], timeout=1.0)
        if detect_input_backend() != "none":
            send_mouse("move_rel", dx=1, dy=0)
            send_mouse("move_rel", dx=-1, dy=0)
    except Exception:
        pass
