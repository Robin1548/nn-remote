"""Cross-platform backend abstraction for nn-remote host agent.

- On Windows (sys.platform == "win32"): delegates to native win_input, win_display,
  win_ime_watch, and dxgi_capture with zero behavioral regression.
- On Linux (sys.platform.startswith("linux")): delegates to linux_input,
  linux_display, linux_ime_watch, and linux_capture.
- On other platforms or headless/minimal environments: falls back cleanly to
  side-effect-free stub implementations so importing never fails.
"""
from __future__ import annotations

import importlib
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from typing import Any, Callable, Iterable, Optional

import keymap


def platform_name(plat: Optional[str] = None) -> str:
    p = (plat or sys.platform).lower()
    if p == "win32":
        return "Windows"
    if p.startswith("linux"):
        return "Linux"
    if p == "darwin":
        return "macOS"
    return platform.system() or p


class StubPrivacyOverlay:
    def status(self) -> dict:
        return {"enabled": False, "capture_excluded": False, "supported": False}

    def set_enabled(self, enabled: bool) -> dict:
        return self.status()


class StubInputBackend:
    VK_MAP = keymap.VK_MAP
    EXTENDED_VKS = keymap.EXTENDED_VKS
    ANDROID_KEYCODE_TO_VK = keymap.ANDROID_KEYCODE_TO_VK
    SHORTCUTS = keymap.SHORTCUTS

    @staticmethod
    def resolve_vk(key: object) -> Optional[int]:
        return keymap.resolve_vk(key)

    @staticmethod
    def send_unicode_text(text: str) -> int:
        return 0

    @staticmethod
    def send_key_event(vk: int, action: str = "tap", modifiers: Optional[Iterable[str]] = None) -> int:
        return 0

    @staticmethod
    def send_combo(keys: list[str]) -> int:
        return 0

    @staticmethod
    def run_system_action(action: str) -> dict:
        return {"ok": False, "error": f"Unsupported action on stub platform: {action}"}

    @staticmethod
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
        return 0

    @staticmethod
    def get_cursor_pos() -> dict:
        return {"ok": False, "x": 0, "y": 0}

    @staticmethod
    def get_last_mouse_event() -> dict:
        return {}

    @staticmethod
    def get_clipboard_text() -> str:
        return ""

    @staticmethod
    def set_clipboard_text(text: str) -> bool:
        return False

    @staticmethod
    def wake_display() -> None:
        return None


class StubDisplayBackend:
    BACKUP_FILE = ""
    privacy_overlay = StubPrivacyOverlay()

    @staticmethod
    def list_displays() -> list[dict]:
        return []

    @staticmethod
    def apply_resolution(
        device_name: str,
        width: int,
        height: int,
        fps: Optional[int] = None,
        save_backup: bool = True,
    ) -> dict:
        return {"ok": False, "error": "Display switching not supported on this platform"}

    @staticmethod
    def adapt_for_phone(
        phone_w: int,
        phone_h: int,
        fps: Optional[int] = None,
        device_name: Optional[str] = None,
    ) -> dict:
        return {"ok": False, "error": "Display adaptation not supported on this platform"}

    @staticmethod
    def restore_resolution() -> dict:
        return {"ok": True, "message": "No backup resolution stored"}


class StubImeWatcher:
    def configure(
        self,
        rect_provider: Callable[[], Optional[tuple[int, int, int, int]]],
        cursor_provider: Callable[[], str],
    ) -> None:
        return None

    def add_listener(self, fn: Callable[[dict], None]) -> None:
        return None

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def notify_click(self, nx: Optional[float], ny: Optional[float], cursor_shape: Optional[str] = None) -> None:
        return None

    def get_state(self) -> dict:
        return {"t": "ime", "open": False, "ny": 0.5, "nh": 0.05, "seq": 0, "reason": "stub"}


class StubCaptureBackend:
    @staticmethod
    def get_cursor_shape() -> str:
        return "arrow"

    @staticmethod
    def create_capturer():
        return None


class PlatformBackend:
    def __init__(
        self,
        platform_id: str,
        input_mod: Any,
        display_mod: Any,
        ime_watcher_obj: Any,
        capture_mod: Any,
        dxgi_mod: Any = None,
    ):
        self.platform_id = platform_id
        self.name = platform_name(platform_id)
        self.input = input_mod
        self.display = display_mod
        self.ime_watcher = ime_watcher_obj
        self.capture = capture_mod
        self.dxgi_capture = dxgi_mod

    def keep_awake(self) -> None:
        if self.platform_id == "win32":
            try:
                k32 = getattr(self.input, "kernel32", None)
                if k32 is not None:
                    k32.SetThreadExecutionState(0x00000003)
            except Exception:
                pass
        elif self.platform_id.startswith("linux"):
            # Avoid noisy cursor nudges during active stream; xset s reset if available
            try:
                if shutil.which("xset"):
                    subprocess.run(["xset", "s", "reset"], capture_output=True, timeout=0.8, check=False)
            except Exception:
                pass

    def get_cursor_shape(self) -> str:
        fn = getattr(self.capture, "get_cursor_shape", None)
        if callable(fn):
            try:
                return str(fn())
            except Exception:
                pass
        return "arrow"


def _safe_import(mod_name: str):
    try:
        return importlib.import_module(mod_name)
    except Exception:
        return None


def load_backend(plat: Optional[str] = None) -> PlatformBackend:
    """Load the appropriate backend for `plat` (defaults to sys.platform)."""
    p = (plat or sys.platform).lower()

    if p == "win32" and sys.platform == "win32":
        w_in = _safe_import("win_input") or StubInputBackend()
        w_disp = _safe_import("win_display") or StubDisplayBackend()
        w_ime_mod = _safe_import("win_ime_watch")
        w_ime = getattr(w_ime_mod, "ime_watcher", None) if w_ime_mod else StubImeWatcher()
        w_dxgi = _safe_import("dxgi_capture")
        return PlatformBackend("win32", w_in, w_disp, w_ime, StubCaptureBackend(), dxgi_mod=w_dxgi)

    if p.startswith("linux"):
        l_in = _safe_import("linux_input") or StubInputBackend()
        l_disp = _safe_import("linux_display") or StubDisplayBackend()
        l_ime_mod = _safe_import("linux_ime_watch")
        l_ime = getattr(l_ime_mod, "ime_watcher", None) if l_ime_mod else StubImeWatcher()
        l_cap = _safe_import("linux_capture") or StubCaptureBackend()
        return PlatformBackend(p, l_in, l_disp, l_ime, l_cap, dxgi_mod=None)

    return PlatformBackend(
        p,
        StubInputBackend(),
        StubDisplayBackend(),
        StubImeWatcher(),
        StubCaptureBackend(),
        dxgi_mod=None,
    )


def build_terminal_command(cmd: str, plat: Optional[str] = None) -> list[str]:
    """Return platform-appropriate shell invocation for /api/terminal/exec."""
    p = (plat or sys.platform).lower()
    if p == "win32":
        return ["powershell", "-NoProfile", "-Command", cmd]
    if shutil.which("bash"):
        return ["bash", "-lc", cmd]
    return ["sh", "-c", cmd]


def _pick_first_command(candidates: list[list[str]], which_fn: Callable[[str], Optional[str]] = shutil.which) -> Optional[list[str]]:
    for argv in candidates:
        if which_fn(argv[0]):
            return argv
    return None


def build_app_launch_command(
    app_key: str,
    plat: Optional[str] = None,
    *,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
) -> Optional[list[str]]:
    """Return launch argv for quick-launch app keys across Windows and Linux."""
    key = (app_key or "").strip().lower()
    p = (plat or sys.platform).lower()

    if p == "win32":
        win_map = {
            "explorer": ["explorer.exe"],
            "browser": ["cmd", "/c", "start", "", "https://www.bing.com"],
            "taskmgr": ["taskmgr.exe"],
            "notepad": ["notepad.exe"],
            "calc": ["calc.exe"],
            "cmd": ["cmd", "/c", "start", "powershell.exe"],
            "terminal": ["cmd", "/c", "start", "powershell.exe"],
        }
        return win_map.get(key)

    if p.startswith("linux"):
        home = str(Path.home())
        if key == "explorer":
            return _pick_first_command([
                ["xdg-open", home],
                ["nautilus", home],
                ["dolphin", home],
                ["thunar", home],
                ["nemo", home],
                ["pcmanfm", home],
            ], which_fn=which_fn) or ["xdg-open", home]
        if key == "browser":
            return _pick_first_command([
                ["xdg-open", "https://www.bing.com"],
                ["firefox", "https://www.bing.com"],
                ["google-chrome", "https://www.bing.com"],
                ["chromium", "https://www.bing.com"],
            ], which_fn=which_fn) or ["xdg-open", "https://www.bing.com"]
        if key == "taskmgr":
            return _pick_first_command([
                ["gnome-system-monitor"],
                ["plasma-systemmonitor"],
                ["ksysguard"],
                ["xfce4-taskmanager"],
                ["mate-system-monitor"],
                ["lxtask"],
                ["x-terminal-emulator", "-e", "htop"],
                ["x-terminal-emulator", "-e", "top"],
            ], which_fn=which_fn)
        if key == "notepad":
            return _pick_first_command([
                ["gnome-text-editor"],
                ["gedit"],
                ["kate"],
                ["mousepad"],
                ["xed"],
                ["pluma"],
                ["leafpad"],
                ["code"],
            ], which_fn=which_fn)
        if key == "calc":
            return _pick_first_command([
                ["gnome-calculator"],
                ["kcalc"],
                ["galculator"],
                ["mate-calc"],
                ["qalculate-gtk"],
                ["xcalc"],
            ], which_fn=which_fn)
        if key in ("cmd", "terminal"):
            return _pick_first_command([
                ["x-terminal-emulator"],
                ["gnome-terminal"],
                ["konsole"],
                ["xfce4-terminal"],
                ["kitty"],
                ["alacritty"],
                ["wezterm"],
                ["mate-terminal"],
                ["lxterminal"],
                ["xterm"],
            ], which_fn=which_fn)
        return None

    if p == "darwin":
        mac_map = {
            "explorer": ["open", str(Path.home())],
            "browser": ["open", "https://www.bing.com"],
            "taskmgr": ["open", "-a", "Activity Monitor"],
            "notepad": ["open", "-a", "TextEdit"],
            "calc": ["open", "-a", "Calculator"],
            "cmd": ["open", "-a", "Terminal"],
            "terminal": ["open", "-a", "Terminal"],
        }
        return mac_map.get(key)

    return None


def get_gpu_name(plat: Optional[str] = None) -> str:
    """Detect primary GPU model string across Windows, Linux, and macOS."""
    p = (plat or sys.platform).lower()
    if p == "win32":
        try:
            out = subprocess.run(
                [
                    "powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            return out.stdout.strip() or "unknown"
        except Exception:
            return "unknown"

    if p.startswith("linux"):
        if shutil.which("nvidia-smi"):
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                line = (out.stdout or "").strip().splitlines()[0].strip() if (out.stdout or "").strip() else ""
                if out.returncode == 0 and line:
                    return line
            except Exception:
                pass
        if shutil.which("lspci"):
            try:
                out = subprocess.run(
                    ["lspci"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if out.returncode == 0 and out.stdout:
                    for line in out.stdout.splitlines():
                        low = line.lower()
                        if "vga compatible controller" in low or "3d controller" in low or "display controller" in low:
                            parts = line.split(":", 2)
                            if len(parts) >= 3 and parts[2].strip():
                                return parts[2].strip()
            except Exception:
                pass
        return "unknown"

    return "unknown"


backend: PlatformBackend = load_backend()
input_backend = backend.input
display_backend = backend.display
ime_watcher = backend.ime_watcher
capture_backend = backend.capture
dxgi_capture = backend.dxgi_capture


def get_input_backend():
    return backend.input


def get_display_backend():
    return backend.display


def get_ime_watcher():
    return backend.ime_watcher


def get_capture_backend():
    return backend.capture


def get_cursor_shape() -> str:
    return backend.get_cursor_shape()


def keep_awake() -> None:
    backend.keep_awake()
