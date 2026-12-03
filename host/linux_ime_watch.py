"""Lightweight Linux text-input focus watcher (click-triggered, graceful fallback).

Matches the public interface of host/win_ime_watch.ime_watcher so server.py and
webrtc_stream.py work identically on Linux without Win32/UIA dependencies.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from typing import Callable, Optional

_EDIT_LIKELY_CLASSES = (
    "terminal", "konsole", "kitty", "alacritty", "wezterm", "xterm", "urxvt", "tilix", "terminator",
    "code", "codium", "cursor", "jetbrains", "gedit", "kate", "mousepad", "pluma", "sublime",
    "firefox", "chromium", "chrome", "brave", "vivaldi", "edge", "electron",
    "libreoffice", "wps", "wechat", "telegram", "slack", "discord",
)


def _probe_active_window_class() -> str:
    """Best-effort X11 active window WM_CLASS lookup; returns '' on Wayland/headless."""
    if not os.environ.get("DISPLAY"):
        return ""
    if shutil.which("xdotool"):
        try:
            p = subprocess.run(
                ["xdotool", "getactivewindow", "getwindowclassname"],
                capture_output=True,
                text=True,
                timeout=0.8,
                check=False,
            )
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip().lower()
        except Exception:
            pass
    if shutil.which("xprop"):
        try:
            p1 = subprocess.run(
                ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
                capture_output=True,
                text=True,
                timeout=0.8,
                check=False,
            )
            if p1.returncode == 0 and "0x" in p1.stdout:
                win_id = p1.stdout.strip().split()[-1]
                if win_id and win_id != "0x0":
                    p2 = subprocess.run(
                        ["xprop", "-id", win_id, "WM_CLASS"],
                        capture_output=True,
                        text=True,
                        timeout=0.8,
                        check=False,
                    )
                    if p2.returncode == 0 and p2.stdout.strip():
                        return p2.stdout.strip().lower()
        except Exception:
            pass
    return ""


def detect_text_input_focus(
    display_rect: Optional[tuple[int, int, int, int]] = None,
    recent_click_ibeam: bool = False,
    recent_click_ny: float = 0.5,
) -> dict:
    """Lightweight heuristic focus probe for Linux X11/Wayland."""
    cls_name = _probe_active_window_class()
    if recent_click_ibeam:
        return {
            "active": True,
            "ny": round(max(0.0, min(0.98, float(recent_click_ny))), 4),
            "nh": 0.06,
            "reason": "ibeam_click",
            "fg": cls_name,
        }
    if cls_name and any(tok in cls_name for tok in _EDIT_LIKELY_CLASSES):
        # Do not auto-pop IME on mere background polling unless cursor indicated I-beam;
        # report detected window class while keeping active=False to avoid false popups.
        return {"active": False, "ny": 0.5, "nh": 0.05, "reason": f"x11_class:{cls_name}", "fg": cls_name}
    return {"active": False, "ny": 0.5, "nh": 0.05, "reason": "linux_idle", "fg": cls_name}


class LinuxImeFocusWatcher:
    """Click-triggered Linux IME focus watcher compatible with win_ime_watch.ImeFocusWatcher."""

    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._wake = threading.Event()
        self._listeners: list[Callable[[dict], None]] = []
        self._rect_provider: Optional[Callable[[], Optional[tuple[int, int, int, int]]]] = None
        self._cursor_provider: Optional[Callable[[], str]] = None

        self._active = False
        self._ny = 0.5
        self._nh = 0.06
        self._seq = 0
        self._reason = "linux_init"

        self._pending_check = False
        self._last_click_ibeam = False
        self._last_click_ny = 0.5

    def configure(
        self,
        rect_provider: Callable[[], Optional[tuple[int, int, int, int]]],
        cursor_provider: Callable[[], str],
    ) -> None:
        self._rect_provider = rect_provider
        self._cursor_provider = cursor_provider

    def add_listener(self, fn: Callable[[dict], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
        threading.Thread(target=self._loop, daemon=True, name="NN-LinuxImeWatcher").start()

    def stop(self) -> None:
        with self._lock:
            self._running = False
        self._wake.set()

    def notify_click(self, nx: Optional[float], ny: Optional[float], cursor_shape: Optional[str] = None) -> None:
        cur = cursor_shape
        if not cur and self._cursor_provider:
            try:
                cur = self._cursor_provider()
            except Exception:
                cur = "arrow"
        with self._lock:
            self._last_click_ibeam = (cur == "ibeam")
            if ny is not None:
                try:
                    self._last_click_ny = max(0.0, min(1.0, float(ny)))
                except Exception:
                    pass
            self._pending_check = True
        self._wake.set()

    def get_state(self) -> dict:
        with self._lock:
            return {
                "t": "ime",
                "open": self._active,
                "ny": self._ny,
                "nh": self._nh,
                "seq": self._seq,
                "reason": self._reason,
            }

    def _emit(self, payload: dict) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(payload)
            except Exception:
                pass

    def _loop(self) -> None:
        while True:
            self._wake.wait(timeout=2.0)
            self._wake.clear()
            with self._lock:
                if not self._running:
                    return
                if not self._pending_check:
                    continue
                self._pending_check = False
                ibeam = self._last_click_ibeam
                ny = self._last_click_ny

            rect = None
            if self._rect_provider:
                try:
                    rect = self._rect_provider()
                except Exception:
                    rect = None

            res = detect_text_input_focus(display_rect=rect, recent_click_ibeam=ibeam, recent_click_ny=ny)
            new_active = bool(res.get("active"))
            new_ny = round(float(res.get("ny", ny)), 4)
            new_nh = round(float(res.get("nh", 0.06)), 4)
            new_reason = str(res.get("reason", "linux_idle"))

            payload = None
            with self._lock:
                if new_active != self._active or (new_active and abs(new_ny - self._ny) > 0.08):
                    self._active = new_active
                    self._ny = new_ny
                    self._nh = new_nh
                    self._reason = new_reason
                    self._seq += 1
                    payload = {
                        "t": "ime",
                        "open": self._active,
                        "ny": self._ny,
                        "nh": self._nh,
                        "seq": self._seq,
                        "reason": self._reason,
                    }
            if payload is not None:
                self._emit(payload)


ime_watcher = LinuxImeFocusWatcher()
