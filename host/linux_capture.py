"""Linux screen capture helpers, session detection, H.264 encoder selection, and font discovery."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Optional

import numpy as np

_WAYLAND_WARNED = False
_FONT_CACHE: dict[str, Optional[str]] = {}


def detect_session_info(env: Optional[dict] = None) -> dict:
    """Detect current Linux display server type (x11 / wayland / headless) with actionable hint."""
    e = os.environ if env is None else env
    wayland_disp = (e.get("WAYLAND_DISPLAY") or "").strip()
    x_disp = (e.get("DISPLAY") or "").strip()
    xdg_type = (e.get("XDG_SESSION_TYPE") or "").strip().lower()

    if wayland_disp or xdg_type == "wayland":
        if x_disp:
            hint = (
                "检测到 Wayland 会话（存在 XWayland DISPLAY），mss/X11 采集可能仅能看到黑屏或 XWayland 窗口；"
                "建议在登录界面切换至 Xorg / X11 会话以获得完整低延迟采集与键鼠控制。"
            )
        else:
            hint = (
                "检测到纯 Wayland 会话且未设置 DISPLAY，X11 屏幕采集不可用；"
                "建议在登录界面切换至 Xorg / X11 会话，或配置 Xvfb 虚拟桌面。"
            )
        return {
            "session_type": "wayland",
            "display": x_disp,
            "wayland_display": wayland_disp,
            "hint": hint,
        }

    if x_disp or xdg_type == "x11":
        return {
            "session_type": "x11",
            "display": x_disp,
            "wayland_display": "",
            "hint": "",
        }

    return {
        "session_type": "headless",
        "display": "",
        "wayland_display": "",
        "hint": "未检测到 DISPLAY 环境变量（无头环境），屏幕采集将输出占位画面；可设置 DISPLAY=:0 或启动 Xvfb。",
    }


def log_session_hint_once(env: Optional[dict] = None) -> None:
    global _WAYLAND_WARNED
    if _WAYLAND_WARNED:
        return
    info = detect_session_info(env)
    if info["hint"]:
        _WAYLAND_WARNED = True
        print(f"[nn][linux-capture] {info['hint']}", flush=True)


def get_h264_encoder_plan(plat: Optional[str] = None, direct_bgr0: bool = False) -> list[dict]:
    """Return ordered H.264 encoder candidates for the given platform.

    - Linux:   h264_nvenc -> h264_vaapi -> libx264
    - Windows: h264_nvenc -> libx264 (zero regression)
    - macOS:   h264_videotoolbox -> libx264
    - Other:   libx264
    """
    p = (plat or sys.platform).lower()
    nvenc_fmts = ("bgr0", "nv12") if direct_bgr0 else ("nv12",)

    if p.startswith("linux"):
        return [
            {"codec": "h264_nvenc", "pix_fmts": nvenc_fmts},
            {"codec": "h264_vaapi", "pix_fmts": ("nv12",)},
            {"codec": "libx264", "pix_fmts": ("yuv420p",)},
        ]
    if p == "win32":
        return [
            {"codec": "h264_nvenc", "pix_fmts": nvenc_fmts},
            {"codec": "libx264", "pix_fmts": ("yuv420p",)},
        ]
    if p == "darwin":
        return [
            {"codec": "h264_videotoolbox", "pix_fmts": ("nv12", "yuv420p")},
            {"codec": "libx264", "pix_fmts": ("yuv420p",)},
        ]
    return [{"codec": "libx264", "pix_fmts": ("yuv420p",)}]


_CANDIDATE_FONTS: dict[str, tuple[str, ...]] = {
    "win32": (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ),
    "linux": (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansSC-Regular.otf",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/wenquanyi/wqy-zenhei/wqy-zenhei.ttc",
        "/usr/share/fonts/wenquanyi/wqy-microhei/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ),
    "darwin": (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
    ),
}


def find_ui_font_path(plat: Optional[str] = None, *, use_cache: bool = True) -> Optional[str]:
    """Locate an existing TrueType/OpenType UI font for the target platform (CJK-first)."""
    p = (plat or sys.platform).lower()
    bucket = "linux" if p.startswith("linux") else ("win32" if p == "win32" else ("darwin" if p == "darwin" else "linux"))
    if use_cache and bucket in _FONT_CACHE:
        return _FONT_CACHE[bucket]

    found: Optional[str] = None
    for candidate in _CANDIDATE_FONTS.get(bucket, ()):
        if Path(candidate).is_file():
            found = candidate
            break

    if found is None and bucket == "linux" and plat is None and shutil.which("fc-match"):
        for query in ("Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans", "sans-serif"):
            try:
                proc = subprocess.run(
                    ["fc-match", "-f", "%{file}\n", query],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                    check=False,
                )
                if proc.returncode == 0:
                    fp = (proc.stdout or "").strip().splitlines()[0] if (proc.stdout or "").strip() else ""
                    if fp and Path(fp).is_file():
                        found = fp
                        break
            except Exception:
                continue

    if use_cache:
        _FONT_CACHE[bucket] = found
    return found


def get_cursor_shape() -> str:
    """Return canonical cursor shape name on Linux without Win32 dependencies."""
    return "arrow"


class LinuxScreenCapturer:
    """Lightweight mss/X11 screen capturer wrapper for Linux hosts."""

    def __init__(self):
        self.last_error: str = ""
        self._sct = None

    def _ensure_sct(self):
        if self._sct is None:
            log_session_hint_once()
            import mss
            self._sct = mss.mss()
        return self._sct

    def grab(
        self,
        display_index: int = 0,
        timeout_ms: int = 0,
        want_half: bool = False,
    ) -> tuple[Optional[np.ndarray], int, int, bool]:
        try:
            sct = self._ensure_sct()
            mons = sct.monitors[1:] if len(sct.monitors) > 1 else sct.monitors
            if not mons:
                self.last_error = "no_monitors"
                return None, 0, 0, False
            idx = max(0, min(len(mons) - 1, int(display_index)))
            mon = mons[idx]
            shot = sct.grab(mon)
            ow, oh = shot.size
            arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(oh, ow, 4)
            self.last_error = "ok"
            return arr, ow, oh, True
        except Exception as e:
            self.last_error = f"x11_mss_err:{e}"
            return None, 0, 0, False

    def close(self) -> None:
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                pass
            self._sct = None
