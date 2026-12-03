"""nn 远程跨平台桌面控制中心（被控端管理 + 多设备远控端）。

设计体系：UI Moments 极简单色静奢体系（深炭四级分层、1px 发丝描边、克制品牌蓝点缀、零 Emoji）。
运行依赖：仅 Python 标准库（tkinter + ctypes + socket + urllib），可选 pystray + Pillow 提供系统托盘。
"""
from __future__ import annotations

import argparse
import ctypes
import html
import json
import math
import os
from pathlib import Path
import platform
import queue
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Optional
import urllib.error
import urllib.request
import webbrowser

if sys.platform == "win32":
    from ctypes import wintypes
else:  # 非 Windows 平台严禁导入 ctypes.wintypes（Linux/macOS 会因 VARIANT_BOOL 抛 ValueError）
    wintypes = None  # type: ignore[assignment]

try:
    import tkinter as tk
    from tkinter import font as tkfont
except Exception:  # 无 tkinter 的极端无头环境仍允许导入纯逻辑类
    tk = None  # type: ignore[assignment]
    tkfont = None  # type: ignore[assignment]

try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None
    Image = None
    ImageDraw = None

# 允许直接 `python desktop/nn_desktop.py` 或作为包 `python -m desktop.nn_desktop` 启动
_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from desktop import APP_ID, APP_NAME, __version__  # noqa: E402
from desktop import peer_store  # noqa: E402
from desktop import qr_minimal  # noqa: E402

# ---------------------------------------------------------------------------
# UI Moments 深炭静奢色彩与排印 Tokens
# ---------------------------------------------------------------------------

TOKENS: dict[str, str] = {
    "bg": "#0b0b0c",
    "bg_2": "#111113",
    "surface": "#161618",
    "surface_2": "#222225",
    "surface_hover": "#2a2a2f",
    "surface_active": "#323238",
    "raised": "#232326",
    "line": "#2c2c30",
    "line_2": "#3f3f46",
    "line_soft": "#202024",
    "fg": "#fafafa",
    "fg_2": "#c8c8cd",
    "fg_3": "#96969d",
    "fg_4": "#62626a",
    "brand": "#3a7bfc",
    "brand_hover": "#528dff",
    "brand_active": "#2865df",
    "brand_soft": "#16243d",
    "brand_line": "#2b4a85",
    "green": "#22c55e",
    "green_soft": "#12291c",
    "green_line": "#1f4d32",
    "amber": "#f59e0b",
    "amber_soft": "#2c2110",
    "amber_line": "#573f18",
    "red": "#ef4444",
    "red_soft": "#2d1518",
    "red_line": "#5c252c",
    "red_hover": "#dc2626",
    "white": "#ffffff",
}


def _choose_fonts() -> tuple[str, str]:
    """按平台挑选清晰的无衬线与等宽字体。"""
    if sys.platform == "win32":
        sans_candidates = ("Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei")
        mono_candidates = ("Cascadia Mono", "Consolas", "Courier New")
    elif sys.platform == "darwin":
        sans_candidates = ("PingFang SC", "Helvetica Neue", "Arial")
        mono_candidates = ("SF Mono", "Menlo", "Monaco")
    else:
        sans_candidates = ("Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", "DejaVu Sans")
        mono_candidates = ("JetBrains Mono", "DejaVu Sans Mono", "Ubuntu Mono", "monospace")

    if tkfont is not None:
        try:
            avail = set(tkfont.families())
            sans = next((f for f in sans_candidates if f in avail), sans_candidates[-1])
            mono = next((f for f in mono_candidates if f in avail), mono_candidates[-1])
            return sans, mono
        except Exception:
            pass
    return sans_candidates[0], mono_candidates[0]


# ---------------------------------------------------------------------------
# 路径与环境解析（严禁向只读安装目录写入运行期数据）
# ---------------------------------------------------------------------------

def resolve_runtime_paths() -> dict[str, Path]:
    frozen = bool(getattr(sys, "frozen", False))
    app_dir = Path(sys.executable).resolve().parent if frozen else _REPO_ROOT
    local_root = peer_store.get_app_data_dir()

    # 配置优先取 NN_CONFIG；开发态兼容已有 host/config.json，打包态永远落用户目录
    if os.environ.get("NN_CONFIG"):
        config_file = Path(os.environ["NN_CONFIG"])
    elif not frozen and (app_dir / "host" / "config.json").exists():
        config_file = app_dir / "host" / "config.json"
    elif not frozen:
        config_file = app_dir / "host" / "config.json"
    else:
        config_file = local_root / "config.json"

    if os.environ.get("NN_DATA_DIR"):
        data_dir = Path(os.environ["NN_DATA_DIR"])
    elif not frozen and (app_dir / "host" / "data").exists():
        data_dir = app_dir / "host" / "data"
    else:
        data_dir = local_root / "data"

    if os.environ.get("NN_WEB_DIR"):
        web_dir = Path(os.environ["NN_WEB_DIR"])
    else:
        web_dir = app_dir / "web"

    log_dir = local_root / "logs"
    log_file = log_dir / "host.log"

    # 查找图标
    icon_candidates_ico = [
        app_dir / "nn-remote.ico",
        app_dir / "assets" / "nn-remote.ico",
        app_dir / "packaging" / "windows" / "assets" / "nn-remote.ico",
    ]
    icon_candidates_png = [
        app_dir / "nn-remote.png",
        app_dir / "assets" / "nn-remote.png",
        app_dir / "packaging" / "windows" / "assets" / "nn-remote.png",
        app_dir / "web" / "assets" / "icons" / "icon-192.png",
    ]
    icon_ico = next((p for p in icon_candidates_ico if p.exists()), icon_candidates_ico[0])
    icon_png = next((p for p in icon_candidates_png if p.exists()), icon_candidates_png[0])

    # 查找被控端入口
    if os.environ.get("NN_SERVER_EXE"):
        server_entry = Path(os.environ["NN_SERVER_EXE"])
    elif frozen:
        server_entry = app_dir / "host" / "nn-host-server.exe"
        if not server_entry.exists():
            alt = app_dir / "nn-host-server" / "nn-host-server.exe"
            if alt.exists():
                server_entry = alt
    else:
        server_entry = app_dir / "host" / "server.py"

    return {
        "app_dir": app_dir,
        "local_root": local_root,
        "data_dir": data_dir,
        "web_dir": web_dir,
        "config_file": config_file,
        "log_dir": log_dir,
        "log_file": log_file,
        "icon_ico": icon_ico,
        "icon_png": icon_png,
        "server_entry": server_entry,
        "wake_file": local_root / "desktop.wake.json",
        "lock_file": local_root / "desktop.lock",
        "peers_file": peer_store.default_peers_file(),
    }


# ---------------------------------------------------------------------------
# Windows Per-Monitor DPI Awareness V2 & 沉浸式暗色标题栏
# ---------------------------------------------------------------------------

def enable_dpi_awareness() -> str:
    """在创建任何窗口前开启 Windows Per-Monitor DPI Awareness V2。"""
    if sys.platform != "win32" or wintypes is None:
        return "non-windows"
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        fn = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if fn is not None:
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = wintypes.BOOL
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
            if fn(ctypes.c_void_p(-4)):
                return "per-monitor-v2"
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        if shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor-v1"
    except Exception:
        pass
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetProcessDPIAware()
        return "system-aware"
    except Exception:
        return "unavailable"


def apply_dark_titlebar(window) -> None:
    """在 Windows 10/11 上把原生标题栏与窗口边框切换为与 #0b0b0c 一致的深炭暗色。"""
    if sys.platform != "win32" or wintypes is None:
        return
    try:
        window.update_idletasks()
        user32 = ctypes.WinDLL("user32", use_last_error=False)
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        win_id = wintypes.HWND(window.winfo_id())
        hwnd = user32.GetParent(win_id) or win_id
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=False)
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        use_dark = ctypes.c_int(1)
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 20H1+/Win11), 19 = 早期 Win10
        res = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark))
        if res != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(use_dark), ctypes.sizeof(use_dark))
        # Win11 精确设置标题栏底色 #0b0b0c (COLORREF = 0x00BBGGRR) 与边框色 #2c2c30
        caption_bgr = ctypes.c_int(0x000C0B0B)
        border_bgr = ctypes.c_int(0x00302C2C)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr))
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_bgr), ctypes.sizeof(border_bgr))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 单实例防重开 + 本机 TCP 回环唤醒已有窗口
# ---------------------------------------------------------------------------

class SingleInstanceGuard:
    """跨平台单实例互斥锁（Windows CreateMutexW + Linux flock）与本机回环唤醒通道。"""

    def __init__(self, lock_file: Path, wake_file: Path, mutex_name: str = "Local\\nn-remote-desktop-v1"):
        self.lock_file = Path(lock_file)
        self.wake_file = Path(wake_file)
        self.mutex_name = mutex_name
        self._win_handle: Optional[int] = None
        self._posix_fd: Optional[int] = None
        self._server_sock: Optional[socket.socket] = None
        self._wake_token: str = ""
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def acquire(self) -> bool:
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            try:
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
                k32.CreateMutexW.restype = ctypes.c_void_p
                handle = k32.CreateMutexW(None, False, self.mutex_name)
                err = ctypes.get_last_error()
                if not handle:
                    return True
                if err == 183:  # ERROR_ALREADY_EXISTS
                    k32.CloseHandle.argtypes = [ctypes.c_void_p]
                    k32.CloseHandle(handle)
                    return False
                self._win_handle = int(handle)
                return True
            except Exception:
                return True
        else:
            try:
                import fcntl

                fd = os.open(str(self.lock_file), os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    os.close(fd)
                    return False
                self._posix_fd = fd
                return True
            except Exception:
                return True

    def start_wake_listener(self, on_wake: Callable[[], None]) -> int:
        """在 127.0.0.1 随机端口监听唤醒信号，收到校验通过的 WAKE 后前置主窗口。"""
        self._wake_token = secrets.token_hex(16)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(4)
        sock.settimeout(0.5)
        port = int(sock.getsockname()[1])
        self._server_sock = sock

        payload = json.dumps({"port": port, "token": self._wake_token, "pid": os.getpid()}).encode("utf-8")
        tmp = self.wake_file.with_suffix(".tmp")
        self.wake_file.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)
        else:
            tmp.write_bytes(payload)
        os.replace(tmp, self.wake_file)

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    conn, _ = sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    conn.settimeout(0.5)
                    msg = conn.recv(256).decode("utf-8", "ignore").strip()
                    expected = f"WAKE {self._wake_token}"
                    if secrets.compare_digest(msg, expected):
                        conn.sendall(b"OK\n")
                        try:
                            on_wake()
                        except Exception:
                            pass
                except Exception:
                    pass
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

        self._thread = threading.Thread(target=_loop, name="nn-wake-listener", daemon=True)
        self._thread.start()
        return port

    def notify_existing(self, timeout: float = 0.8) -> bool:
        """向首实例发送前置唤醒信号。"""
        try:
            info = json.loads(self.wake_file.read_text(encoding="utf-8"))
            port = int(info.get("port") or 0)
            token = str(info.get("token") or "")
            if port <= 0 or not token:
                return False
            with socket.create_connection(("127.0.0.1", port), timeout=timeout) as conn:
                conn.sendall(f"WAKE {token}\n".encode("utf-8"))
                resp = conn.recv(32)
                return resp.startswith(b"OK")
        except Exception:
            return False

    def release(self) -> None:
        self._stop_event.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except Exception:
                pass
            self._server_sock = None
        try:
            if self.wake_file.exists():
                self.wake_file.unlink()
        except OSError:
            pass
        if self._win_handle is not None and sys.platform == "win32":
            try:
                k32 = ctypes.WinDLL("kernel32", use_last_error=False)
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                k32.CloseHandle(ctypes.c_void_p(self._win_handle))
            except Exception:
                pass
            self._win_handle = None
        if self._posix_fd is not None:
            try:
                os.close(self._posix_fd)
            except OSError:
                pass
            self._posix_fd = None


# ---------------------------------------------------------------------------
# Windows Job Object：保证桌面端异常退出时由内核自动销毁子进程树
# ---------------------------------------------------------------------------

class _WindowsJobGuard:
    def __init__(self) -> None:
        self._job: Optional[int] = None
        if sys.platform != "win32":
            return
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = ctypes.c_void_p
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
                )]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
            info.BasicLimitInformation.LimitFlags = 0x2000
            k32.SetInformationJobObject.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            # JobObjectExtendedLimitInformation = 9
            if k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self._job = int(job)
            else:
                k32.CloseHandle(job)
        except Exception:
            self._job = None

    def assign(self, pid: int) -> None:
        if self._job is None or sys.platform != "win32":
            return
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.OpenProcess.restype = ctypes.c_void_p
            # PROCESS_SET_QUOTA | PROCESS_TERMINATE = 0x0101
            hproc = k32.OpenProcess(0x0101, False, pid)
            if not hproc:
                return
            try:
                k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                k32.AssignProcessToJobObject.restype = wintypes.BOOL
                k32.AssignProcessToJobObject(ctypes.c_void_p(self._job), hproc)
            finally:
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                k32.CloseHandle(hproc)
        except Exception:
            pass

    def close(self) -> None:
        if self._job is not None and sys.platform == "win32":
            try:
                k32 = ctypes.WinDLL("kernel32", use_last_error=False)
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                k32.CloseHandle(ctypes.c_void_p(self._job))
            except Exception:
                pass
            self._job = None


# ---------------------------------------------------------------------------
# 配置文件（host/config.json）编辑器与开机自启管理器
# ---------------------------------------------------------------------------

class ConfigStore:
    """安全读写 host/config.json（保留未知字段、原子落盘）。"""

    def __init__(self, config_path: Path):
        self.config_path = Path(config_path)

    def read(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return {}
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def http_port(self) -> int:
        raw = os.environ.get("NN_HTTP_PORT") or self.read().get("http_port") or 48080
        try:
            port = int(raw)
            return port if 1 <= port <= 65535 else 48080
        except Exception:
            return 48080

    def relay_summary(self) -> str:
        relay = self.read().get("relay") or {}
        host = str(relay.get("host") or "").strip()
        port = relay.get("port") or 34433
        return f"{host}:{port}" if host else "未配置（仅局域网直连）"

    def save_updates(self, updates: dict[str, Any]) -> None:
        cfg = self.read()
        for key, val in updates.items():
            if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                merged = dict(cfg[key])
                merged.update(val)
                cfg[key] = merged
            else:
                cfg[key] = val
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        data_bytes = (json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        tmp = self.config_path.with_name(f".{self.config_path.name}.{os.getpid()}.tmp")
        if sys.platform != "win32":
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, data_bytes)
            finally:
                os.close(fd)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        else:
            tmp.write_bytes(data_bytes)
        os.replace(tmp, self.config_path)


class AutostartManager:
    """跨平台当前登录用户开机自启管理（Windows HKCU Run / Linux XDG autostart）。"""

    WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    WIN_VALUE_NAME = "nn-remote"

    def __init__(self, app_dir: Path):
        self.app_dir = Path(app_dir)

    def _linux_desktop_file(self) -> Path:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else (Path.home() / ".config")
        return base / "autostart" / "nn-remote.desktop"

    def build_command(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{Path(sys.executable).resolve()}" --startup'
        script = (Path(__file__).resolve())
        py = Path(sys.executable).resolve()
        if sys.platform == "win32":
            pyw = py.with_name("pythonw.exe")
            if pyw.exists():
                py = pyw
        return f'"{py}" "{script}" --startup'

    def is_enabled(self) -> bool:
        if sys.platform == "win32":
            try:
                import winreg

                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.WIN_RUN_KEY, 0, winreg.KEY_READ) as key:
                    val, _ = winreg.QueryValueEx(key, self.WIN_VALUE_NAME)
                    return bool(str(val).strip())
            except OSError:
                return False
        return self._linux_desktop_file().is_file()

    def apply_installer_autostart_preference_once(self, state_dir: Path) -> None:
        """Windows 首次以当前登录用户态启动时，同步安装器选择的 DefaultAutostart 到当前用户 HKCU。"""
        if sys.platform != "win32":
            return
        marker = Path(state_dir) / ".autostart_init_done"
        if marker.exists():
            return
        try:
            import winreg

            flag = 0
            try:
                access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\nn-remote", 0, access) as key:
                    val, _ = winreg.QueryValueEx(key, "DefaultAutostart")
                    flag = int(val)
            except OSError:
                flag = 0
            if flag == 1 and not self.is_enabled():
                self.set_enabled(True)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("1\n", encoding="utf-8")
        except Exception:
            pass

    def set_enabled(self, enabled: bool) -> tuple[bool, str]:
        if sys.platform == "win32":
            try:
                import winreg

                with winreg.CreateKeyEx(
                    winreg.HKEY_CURRENT_USER, self.WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
                ) as key:
                    if enabled:
                        winreg.SetValueEx(key, self.WIN_VALUE_NAME, 0, winreg.REG_SZ, self.build_command())
                    else:
                        try:
                            winreg.DeleteValue(key, self.WIN_VALUE_NAME)
                        except FileNotFoundError:
                            pass
                return True, "已开启开机自动启动" if enabled else "已关闭开机自动启动"
            except Exception as exc:
                return False, f"写入当前用户启动项失败：{exc}"

        desktop_file = self._linux_desktop_file()
        try:
            if enabled:
                desktop_file.parent.mkdir(parents=True, exist_ok=True)
                content = "\n".join(
                    [
                        "[Desktop Entry]",
                        "Type=Application",
                        f"Name={APP_NAME}",
                        "Comment=nn 远程跨平台桌面控制中心",
                        f"Exec={self.build_command()}",
                        "Terminal=false",
                        "X-GNOME-Autostart-enabled=true",
                        "Categories=Network;RemoteAccess;",
                        "",
                    ]
                )
                desktop_file.write_text(content, encoding="utf-8")
                return True, f"已写入 {desktop_file}"
            if desktop_file.exists():
                desktop_file.unlink()
            return True, "已关闭开机自动启动"
        except Exception as exc:
            return False, f"更新 autostart 失败：{exc}"


# ---------------------------------------------------------------------------
# 本机被控服务管理器（后台异步探测、进程树清理、本地配对码读取）
# ---------------------------------------------------------------------------

def _local_no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HostServiceController:
    """管理本机被控服务进程树、本地健康轮询与 nn1: 配对码读取。"""

    def __init__(self, paths: dict[str, Path], config_store: ConfigStore):
        self.paths = paths
        self.config_store = config_store
        self.proc: Optional[subprocess.Popen] = None
        self._log_fp = None
        self._job = _WindowsJobGuard()
        self._lock = threading.Lock()

    @property
    def http_port(self) -> int:
        return self.config_store.http_port()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.http_port}"

    def _http_get_text(self, path: str, headers: Optional[dict[str, str]] = None, timeout: float = 1.2) -> str:
        req = urllib.request.Request(
            self.base_url + path,
            headers=headers or {},
            method="GET",
        )
        with _local_no_proxy_opener().open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")

    def check_health(self, timeout: float = 1.0) -> Optional[dict[str, Any]]:
        try:
            data = json.loads(self._http_get_text("/api/health", timeout=timeout))
            if isinstance(data, dict) and data.get("service") == "nn-host-agent":
                return data
        except Exception:
            pass
        return None

    def read_local_token(self) -> str:
        candidates = [
            self.paths["data_dir"] / "certs" / "agent_token.txt",
            self.paths["local_root"] / "data" / "certs" / "agent_token.txt",
        ]
        cfg_data = self.config_store.read().get("data_dir")
        if cfg_data:
            p = Path(str(cfg_data))
            if not p.is_absolute():
                p = self.paths["config_file"].parent / p
            candidates.insert(0, p / "certs" / "agent_token.txt")
        for path in candidates:
            try:
                if path.is_file():
                    tok = path.read_text(encoding="utf-8").strip()
                    if tok:
                        return tok
            except OSError:
                continue
        return ""

    def fetch_info(self, timeout: float = 1.5) -> Optional[dict[str, Any]]:
        token = self.read_local_token()
        if not token:
            return None
        try:
            data = json.loads(
                self._http_get_text("/api/info", headers={"X-NN-Token": token}, timeout=timeout)
            )
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def build_local_pair_code(self, info: Optional[dict[str, Any]] = None) -> str:
        """优先结合 /api/info + 本地令牌 + config.json 构造标准 nn1: 配对码，次选读取 /pair。"""
        token = self.read_local_token()
        cfg = self.config_store.read()
        if token:
            relay_cfg = cfg.get("relay") or {}
            r_host = str(relay_cfg.get("host") or "").strip()
            r_port = int(relay_cfg.get("port") or 34433)
            relay_url = f"https://{r_host}:{r_port}/nn" if r_host else ""
            et = cfg.get("easytier") if isinstance(cfg.get("easytier"), dict) else None
            ips: list[str] = []
            if info and isinstance(info.get("ips"), list):
                ips = [str(x) for x in info["ips"] if str(x).strip()]
            else:
                ips = self._local_ipv4s()
            port = int((info or {}).get("agent_http_port") or self.http_port)
            hostname = str((info or {}).get("hostname") or socket.gethostname())
            payload: dict[str, Any] = {
                "v": 1,
                "name": hostname,
                "token": token,
                "lan": ips,
                "port": port,
                "relay": relay_url,
                "easytier": et if (et and et.get("node")) else None,
                "secure": 1,
            }
            if info and info.get("os"):
                payload["os"] = info["os"]
            else:
                payload["os"] = sys.platform
            return peer_store.encode_pair_code(payload)

        # 回退尝试从本地 /pair 提取（兼容仅外部运行服务的场景）
        try:
            page = self._http_get_text("/pair", timeout=1.5)
            m = re.search(r"<textarea[^>]*>([\s\S]*?)</textarea>", page, re.I)
            if m:
                code = html.unescape(m.group(1)).strip()
                if code.startswith("nn1:"):
                    return code
        except Exception:
            pass
        return ""

    @staticmethod
    def _local_ipv4s() -> list[str]:
        ips: list[str] = []
        try:
            for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = str(item[4][0])
                if ip.startswith(("127.", "169.254.", "198.18.", "198.19.")):
                    continue
                if ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
        return ips

    def _rotate_log(self) -> None:
        log_file = self.paths["log_file"]
        try:
            if log_file.exists() and log_file.stat().st_size > 4 * 1024 * 1024:
                backup = log_file.with_suffix(".log.1")
                if backup.exists():
                    backup.unlink()
                log_file.rename(backup)
        except OSError:
            pass

    def _resolve_server_command(self) -> tuple[list[str], Path]:
        entry = self.paths["server_entry"]
        if entry.suffix.lower() == ".exe" or (entry.exists() and os.access(entry, os.X_OK) and entry.suffix != ".py"):
            return [str(entry)], self.paths["app_dir"]
        if not entry.exists():
            raise FileNotFoundError(f"找不到主机端入口：{entry}")
        # 优先仓库 .venv Python，其次当前解释器
        venv_py = (
            self.paths["app_dir"] / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
            / ("python.exe" if sys.platform == "win32" else "python3")
        )
        py_exe = str(venv_py) if venv_py.exists() else sys.executable
        return [py_exe, str(entry)], entry.parent

    def start(self) -> tuple[bool, str]:
        with self._lock:
            if self.proc is not None and self.proc.poll() is None:
                return True, "服务已在启动或运行中"
            if self.check_health(timeout=0.6) is not None:
                return True, "检测到本机服务已在运行"

            try:
                cmd, cwd = self._resolve_server_command()
            except Exception as exc:
                return False, str(exc)

            self.paths["log_dir"].mkdir(parents=True, exist_ok=True)
            self.paths["data_dir"].mkdir(parents=True, exist_ok=True)
            self._rotate_log()

            env = os.environ.copy()
            env["NN_DATA_DIR"] = str(self.paths["data_dir"])
            env["NN_WEB_DIR"] = str(self.paths["web_dir"])
            env["NN_CONFIG"] = str(self.paths["config_file"])
            env["PYTHONUTF8"] = "1"
            env["PYTHONUNBUFFERED"] = "1"

            try:
                self._log_fp = open(self.paths["log_file"], "ab", buffering=0)
                kwargs: dict[str, Any] = {
                    "cwd": str(cwd),
                    "env": env,
                    "stdin": subprocess.DEVNULL,
                    "stdout": self._log_fp,
                    "stderr": subprocess.STDOUT,
                    "close_fds": True,
                }
                if sys.platform == "win32":
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                    )
                    kwargs["creationflags"] = flags
                else:
                    kwargs["start_new_session"] = True

                proc = subprocess.Popen(cmd, **kwargs)
                self.proc = proc
                if sys.platform == "win32":
                    self._job.assign(proc.pid)
                return True, f"已拉起服务进程（PID {proc.pid}）"
            except Exception as exc:
                self._close_log_fp()
                return False, f"启动被控端失败：{exc}"

    def _close_log_fp(self) -> None:
        if self._log_fp is not None:
            try:
                self._log_fp.close()
            except Exception:
                pass
            self._log_fp = None

    def stop(self) -> tuple[bool, str]:
        """先优雅通知退出，再干净清理自身拉起的子进程树。"""
        with self._lock:
            proc = self.proc
            self.proc = None
        if proc is None:
            return True, "当前无本控制中心拉起的服务进程"

        if proc.poll() is None:
            try:
                if sys.platform == "win32":
                    try:
                        proc.send_signal(signal.CTRL_BREAK_EVENT)
                    except Exception:
                        proc.terminate()
                    try:
                        proc.wait(timeout=2.5)
                    except subprocess.TimeoutExpired:
                        subprocess.run(
                            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            timeout=5,
                        )
                        try:
                            proc.wait(timeout=2.0)
                        except Exception:
                            pass
                else:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    except Exception:
                        proc.terminate()
                    try:
                        proc.wait(timeout=2.5)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                        except Exception:
                            proc.kill()
                        try:
                            proc.wait(timeout=2.0)
                        except Exception:
                            pass
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._close_log_fp()
        return True, "已停止本机被控服务"

    def shutdown(self) -> None:
        self.stop()
        self._job.close()

    def log_tail(self, lines: int = 24) -> str:
        try:
            content = self.paths["log_file"].read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(content[-lines:]) if content else "（暂无运行日志）"
        except Exception:
            return "（暂无运行日志）"


# ---------------------------------------------------------------------------
# Edge / Chrome 独立无边框远控窗口启动器（防参数注入）
# ---------------------------------------------------------------------------

def find_chromium_app_browser() -> Optional[str]:
    """查找支持 --app=<url> 独立无边框模式的 Chromium 系浏览器。"""
    if sys.platform == "win32":
        prog_x86 = os.environ.get("PROGRAMFILES(X86)") or r"C:\Program Files (x86)"
        prog_64 = os.environ.get("PROGRAMFILES") or r"C:\Program Files"
        local_app = os.environ.get("LOCALAPPDATA") or ""
        candidates = [
            Path(prog_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(prog_64) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(prog_64) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(prog_x86) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(prog_64) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
        ]
        for p in candidates:
            if p.is_file():
                return str(p)
        for name in ("msedge.exe", "chrome.exe", "brave.exe"):
            found = shutil.which(name)
            if found:
                return found
        return None

    if sys.platform == "darwin":
        mac_apps = [
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
        for p in mac_apps:
            if Path(p).is_file():
                return p
        return None

    for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def launch_remote_window(url: str) -> tuple[bool, str]:
    """用 Edge/Chrome --app= 模式打开无边框远控窗口；找不到时安全回退默认浏览器。"""
    # 二次校验 URL，严防任何参数/协议注入
    base_part = url.split("#", 1)[0]
    peer_store.sanitize_http_url(base_part)
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in ('"', "'", "\\", "`") for ch in url) or url.startswith("-"):
        raise ValueError("远控 URL 校验未通过")

    browser = find_chromium_app_browser()
    if browser:
        try:
            kwargs: dict[str, Any] = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "close_fds": True,
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                )
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen(
                [browser, f"--app={url}", "--new-window", "--window-size=1280,820"],
                **kwargs,
            )
            return True, f"已用独立窗口打开（{Path(browser).name}）"
        except Exception:
            pass

    webbrowser.open(url)
    return True, "已用系统默认浏览器打开"


# ---------------------------------------------------------------------------
# UI Moments 自绘高级深炭组件库（Canvas 圆角卡片、胶囊按钮、滑块 Tab、弹簧开关）
# ---------------------------------------------------------------------------

def _canvas_round_rect(canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs) -> int:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=28, **kwargs)


def _ease_out_expo(t: float) -> float:
    return 1.0 if t >= 1.0 else 1.0 - math.pow(2.0, -10.0 * max(0.0, t))


if tk is not None:

    class RoundedCard(tk.Canvas):
        """深炭分层自绘圆角卡片（1px 发丝描边 + 内嵌容器，支持定宽与纵横自适应填满）。"""

        def __init__(
            self,
            parent,
            *,
            bg_outer: str = TOKENS["bg"],
            fill: str = TOKENS["surface"],
            outline: str = TOKENS["line"],
            hover_outline: Optional[str] = None,
            radius: int = 16,
            pad_x: int = 18,
            pad_y: int = 16,
            fixed_width: Optional[int] = None,
            stretch_height: bool = False,
            **kwargs,
        ):
            # 显式传入 width，避免 tk.Canvas 未指定宽度时默认请求 ~378-566px 导致布局留白/挤压
            if "width" not in kwargs:
                kwargs["width"] = int(fixed_width) if fixed_width is not None else 10
            if "height" not in kwargs:
                kwargs["height"] = 10
            super().__init__(parent, bg=bg_outer, highlightthickness=0, bd=0, **kwargs)
            self._fill = fill
            self._base_outline = outline
            self._outline = outline
            self._hover_outline = hover_outline
            self._radius = radius
            self._pad_x = pad_x
            self._pad_y = pad_y
            self._fixed_width = int(fixed_width) if fixed_width is not None else None
            self._stretch_height = stretch_height
            self.inner = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
            win_kw: dict[str, Any] = {"anchor": "nw", "window": self.inner}
            if self._fixed_width is not None:
                win_kw["width"] = max(40, self._fixed_width - self._pad_x * 2)
            self._win_id = self.create_window(pad_x, pad_y, **win_kw)
            self.bind("<Configure>", self._on_configure)
            self.inner.bind("<Configure>", self._on_inner_configure)
            if hover_outline:
                self.bind("<Enter>", lambda _e: self.set_border_color(hover_outline))
                self.bind("<Leave>", lambda _e: self.set_border_color(self._base_outline))
                self.inner.bind("<Enter>", lambda _e: self.set_border_color(hover_outline))
                self.inner.bind("<Leave>", lambda _e: self.set_border_color(self._base_outline))

        def set_border_color(self, color: str) -> None:
            self._outline = color
            self._redraw(self.winfo_width(), self.winfo_height())

        def sync_size(self) -> None:
            """同步内嵌容器请求高度，避免首帧塌陷或离屏渲染高度未更新。"""
            self.inner.update_idletasks()
            self._on_inner_configure()

        def _on_inner_configure(self, _ev=None) -> None:
            req_h = self.inner.winfo_reqheight() + self._pad_y * 2
            cur_h = int(self.cget("height") or 0)
            if not self._stretch_height:
                if abs(req_h - cur_h) >= 1:
                    self.configure(height=req_h)
                self._redraw(self.winfo_width(), max(req_h, self.winfo_height()))
            else:
                if cur_h < req_h:
                    self.configure(height=req_h)
                self._redraw(self.winfo_width(), max(req_h, self.winfo_height()))

        def _on_configure(self, ev) -> None:
            w = self._fixed_width if self._fixed_width is not None else ev.width
            inner_w = max(40, w - self._pad_x * 2)
            if self._stretch_height:
                inner_h = max(40, ev.height - self._pad_y * 2)
                self.itemconfigure(self._win_id, width=inner_w, height=inner_h)
                self._redraw(ev.width, ev.height)
            else:
                self.itemconfigure(self._win_id, width=inner_w)
                req_h = self.inner.winfo_reqheight() + self._pad_y * 2
                cur_h = int(self.cget("height") or 0)
                if req_h > 20 and abs(req_h - cur_h) >= 1:
                    self.configure(height=req_h)
                self._redraw(ev.width, max(ev.height, req_h))

        def _redraw(self, w: int, h: int) -> None:
            if w < 8 or h < 8:
                return
            self.delete("card_bg")
            item = _canvas_round_rect(
                self, 1, 1, w - 1, h - 1, self._radius,
                fill=self._fill, outline=self._outline, width=1, tags="card_bg",
            )
            self.tag_lower(item)

    class PillButton(tk.Canvas):
        """自绘抗锯齿圆角按钮（支持主色/次级/幽灵/危险、悬停、按压微缩、键盘焦点与瞬态对勾反馈）。"""

        VARIANTS = {
            "primary": (TOKENS["brand"], TOKENS["brand_hover"], TOKENS["brand_active"], TOKENS["white"], TOKENS["brand_hover"]),
            "secondary": (TOKENS["surface_2"], TOKENS["surface_hover"], TOKENS["surface_active"], TOKENS["fg"], TOKENS["line"]),
            "ghost": (TOKENS["surface"], TOKENS["surface_2"], TOKENS["surface_hover"], TOKENS["fg_2"], TOKENS["line_soft"]),
            "danger": (TOKENS["red_soft"], TOKENS["red_hover"], TOKENS["red"], TOKENS["fg"], TOKENS["red_line"]),
            "accent_mono": (TOKENS["fg"], "#e4e4e7", "#d4d4d8", TOKENS["bg"], TOKENS["fg"]),
        }

        def __init__(
            self,
            parent,
            text: str,
            command: Optional[Callable[[], None]] = None,
            *,
            variant: str = "secondary",
            font_spec: tuple = ("Microsoft YaHei UI", 10, "bold"),
            height: int = 36,
            pad_x: int = 16,
            radius: int = 10,
            bg_outer: str = TOKENS["surface"],
            min_width: int = 0,
            disabled: bool = False,
        ):
            self._text = text
            self._base_text = text
            self._command = command
            self._variant = variant
            self._font_spec = font_spec
            self._height = height
            self._pad_x = pad_x
            self._radius = radius
            self._bg_outer = bg_outer
            self._min_width = min_width
            self._disabled = disabled
            self._hover = False
            self._pressed = False
            self._focused = False
            self._check_mode = False
            self._flash_after: Optional[str] = None

            w = self._calc_width(text)
            super().__init__(
                parent,
                width=w,
                height=height,
                bg=bg_outer,
                highlightthickness=0,
                bd=0,
                takefocus=1,
                cursor="hand2" if not disabled else "arrow",
            )
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<ButtonRelease-1>", self._on_release)
            self.bind("<FocusIn>", self._on_focus_in)
            self.bind("<FocusOut>", self._on_focus_out)
            self.bind("<Return>", self._on_key_activate)
            self.bind("<space>", self._on_key_activate)
            self.bind("<Configure>", lambda _e: self._draw())
            self._draw()

        def _calc_width(self, text: str) -> int:
            try:
                f = tkfont.Font(family=self._font_spec[0], size=self._font_spec[1],
                                weight=self._font_spec[2] if len(self._font_spec) > 2 else "normal")
                tw = f.measure(text)
            except Exception:
                tw = len(text) * 11
            extra = 18 if self._check_mode else 0
            return max(self._min_width, tw + self._pad_x * 2 + extra)

        def set_text(self, text: str, keep_base: bool = False) -> None:
            self._text = text
            if not keep_base:
                self._base_text = text
            self.configure(width=self._calc_width(text))
            self._draw()

        def set_disabled(self, disabled: bool) -> None:
            self._disabled = disabled
            self.configure(cursor="arrow" if disabled else "hand2")
            self._draw()

        def flash_success(self, label: str = "已复制", duration_ms: int = 1800) -> None:
            if self._flash_after is not None:
                try:
                    self.after_cancel(self._flash_after)
                except Exception:
                    pass
            base_w = self._calc_width(self._base_text)
            self._check_mode = True
            self._text = label
            # 锁定不小于原按钮宽度，实现原地切换零抖动（杜绝右侧整排按钮左右跳动）
            locked_w = max(base_w, self._calc_width(label))
            self.configure(width=locked_w)
            self._draw()

            def _restore() -> None:
                self._flash_after = None
                self._check_mode = False
                self._text = self._base_text
                try:
                    self.configure(width=self._calc_width(self._base_text))
                    self._draw()
                except Exception:
                    pass

            self._flash_after = self.after(duration_ms, _restore)

        def _on_enter(self, _e=None) -> None:
            if not self._disabled:
                self._hover = True
                self._draw()

        def _on_leave(self, _e=None) -> None:
            self._hover = False
            self._pressed = False
            self._draw()

        def _on_press(self, _e=None) -> None:
            if not self._disabled:
                self._pressed = True
                self._draw()

        def _on_release(self, ev) -> None:
            was_pressed = self._pressed
            self._pressed = False
            self._draw()
            if was_pressed and not self._disabled and self._command is not None:
                if 0 <= ev.x <= self.winfo_width() and 0 <= ev.y <= self.winfo_height():
                    self._command()

        def _on_focus_in(self, _e=None) -> None:
            self._focused = True
            self._draw()

        def _on_focus_out(self, _e=None) -> None:
            self._focused = False
            self._draw()

        def _on_key_activate(self, _e=None) -> None:
            if not self._disabled and self._command is not None:
                self._command()

        def _draw(self) -> None:
            w = max(int(self.winfo_width()), int(self.cget("width")))
            h = max(int(self.winfo_height()), int(self.cget("height")))
            self.delete("all")
            normal, hover, active, fg, border = self.VARIANTS.get(self._variant, self.VARIANTS["secondary"])

            if self._disabled:
                fill = TOKENS["surface_2"]
                fg = TOKENS["fg_4"]
                outline = TOKENS["line_soft"]
            elif self._check_mode:
                fill = TOKENS["green_soft"]
                fg = TOKENS["green"]
                outline = TOKENS["green_line"]
            elif self._pressed:
                fill = active
                outline = TOKENS["line_2"] if self._variant != "primary" else active
            elif self._hover:
                fill = hover
                outline = TOKENS["line_2"] if self._variant in ("secondary", "ghost") else border
            else:
                fill = normal
                outline = border

            inset = 2 if self._pressed else 1
            if self._focused:
                _canvas_round_rect(
                    self, 0.5, 0.5, w - 0.5, h - 0.5, self._radius + 1,
                    fill="", outline=TOKENS["brand"], width=1.5,
                )
                inset = max(inset, 2.5)

            _canvas_round_rect(
                self, inset, inset, w - inset, h - inset, self._radius,
                fill=fill, outline=outline, width=1,
            )

            cy = h / 2 + (0.6 if self._pressed else 0.0)
            if self._check_mode:
                try:
                    f = tkfont.Font(
                        family=self._font_spec[0],
                        size=self._font_spec[1],
                        weight=self._font_spec[2] if len(self._font_spec) > 2 else "normal",
                    )
                    tw = f.measure(self._text)
                except Exception:
                    tw = len(self._text) * 10
                # 自绘矢量对勾（按真实文字宽度精准居中，零 Emoji）
                cx = w / 2 - tw / 2 - 4
                self.create_line(
                    cx - 4, cy, cx - 1, cy + 3.5, cx + 5, cy - 3.5,
                    fill=fg, width=2, capstyle="round", joinstyle="round",
                )
                self.create_text(w / 2 + 8, cy, text=self._text, fill=fg, font=self._font_spec)
            else:
                self.create_text(w / 2, cy, text=self._text, fill=fg, font=self._font_spec)

    class SegmentedTabs(tk.Canvas):
        """胶囊分段导航（带按需 60fps 缓动滑块，静止零 CPU 占用）。"""

        def __init__(
            self,
            parent,
            items: list[tuple[str, str]],
            on_change: Callable[[str], None],
            *,
            font_spec: tuple = ("Microsoft YaHei UI", 10, "bold"),
            mono_font: tuple = ("Consolas", 9),
            bg_outer: str = TOKENS["bg_2"],
            height: int = 38,
            tab_width: int = 128,
        ):
            self._items = items
            self._on_change = on_change
            self._font_spec = font_spec
            self._mono_font = mono_font
            self._height = height
            self._min_tab_w = tab_width
            self._tab_w = tab_width
            self._pad = max(4, int(round(height * 0.11)))
            self._active_idx = 0
            self._hover_idx = -1
            self._focused = False
            self._badges: dict[str, str] = {}
            self._slider_x = float(self._pad)
            self._anim_start = 0.0
            self._anim_from = float(self._pad)
            self._anim_to = float(self._pad)
            self._anim_id: Optional[str] = None

            self._tab_w = self._compute_tab_width()
            total_w = self._pad * 2 + self._tab_w * len(items)
            super().__init__(
                parent,
                width=total_w,
                height=height,
                bg=bg_outer,
                highlightthickness=0,
                bd=0,
                takefocus=1,
                cursor="hand2",
            )
            self.bind("<Motion>", self._on_motion)
            self.bind("<Leave>", self._on_leave)
            self.bind("<Button-1>", self._on_click)
            self.bind("<Left>", lambda _e: self.select_index(max(0, self._active_idx - 1)))
            self.bind("<Right>", lambda _e: self.select_index(min(len(self._items) - 1, self._active_idx + 1)))
            self.bind("<FocusIn>", lambda _e: self._set_focus(True))
            self.bind("<FocusOut>", lambda _e: self._set_focus(False))
            self._draw()

        @staticmethod
        def _measure(spec: tuple, text: str) -> int:
            try:
                f = tkfont.Font(
                    family=spec[0],
                    size=spec[1],
                    weight=spec[2] if len(spec) > 2 else "normal",
                )
                return int(f.measure(text))
            except Exception:
                return len(text) * 11

        def _badge_metrics(self, badge: str) -> tuple[int, int, int]:
            h = self._height
            pill_h = max(16, int(round(h * 0.50)))
            bw = self._measure(self._mono_font, badge)
            pill_w = max(int(round(pill_h * 1.15)), bw + int(round(pill_h * 0.65)))
            gap = max(6, int(round(h * 0.18)))
            return pill_w, pill_h, gap

        def _compute_tab_width(self) -> int:
            h = self._height
            side_pad = max(14, int(round(h * 0.42)))
            needed = self._min_tab_w
            for key, label in self._items:
                lw = self._measure(self._font_spec, label)
                badge = self._badges.get(key, "")
                if badge:
                    pill_w, _, gap = self._badge_metrics(badge)
                    content_w = lw + gap + pill_w
                else:
                    content_w = lw
                needed = max(needed, content_w + side_pad * 2)
            return int(needed)

        def _set_focus(self, focused: bool) -> None:
            self._focused = focused
            self._draw()

        def set_badge(self, key: str, value: str) -> None:
            self._badges[key] = value
            new_tab_w = self._compute_tab_width()
            if new_tab_w != self._tab_w:
                self._tab_w = new_tab_w
                self._slider_x = float(self._pad + self._active_idx * self._tab_w)
                self.configure(width=self._pad * 2 + self._tab_w * len(self._items))
            self._draw()

        def select_key(self, key: str, notify: bool = True) -> None:
            for i, (k, _) in enumerate(self._items):
                if k == key:
                    self.select_index(i, notify=notify)
                    return

        def select_index(self, idx: int, notify: bool = True) -> None:
            if not (0 <= idx < len(self._items)):
                return
            changed = idx != self._active_idx
            self._active_idx = idx
            target_x = float(self._pad + idx * self._tab_w)
            self._animate_to(target_x)
            if changed and notify:
                self._on_change(self._items[idx][0])

        def _animate_to(self, target_x: float) -> None:
            if self._anim_id is not None:
                try:
                    self.after_cancel(self._anim_id)
                except Exception:
                    pass
                self._anim_id = None
            self._anim_from = self._slider_x
            self._anim_to = target_x
            self._anim_start = time.perf_counter()
            self._step_anim()

        def _step_anim(self) -> None:
            elapsed = (time.perf_counter() - self._anim_start) / 0.19
            if elapsed >= 1.0:
                self._slider_x = self._anim_to
                self._anim_id = None
                self._draw()
                return
            t = _ease_out_expo(elapsed)
            self._slider_x = self._anim_from + (self._anim_to - self._anim_from) * t
            self._draw()
            self._anim_id = self.after(16, self._step_anim)

        def _idx_at(self, x: int) -> int:
            idx = int((x - self._pad) // self._tab_w)
            return idx if 0 <= idx < len(self._items) else -1

        def _on_motion(self, ev) -> None:
            idx = self._idx_at(ev.x)
            if idx != self._hover_idx:
                self._hover_idx = idx
                self._draw()

        def _on_leave(self, _e=None) -> None:
            if self._hover_idx != -1:
                self._hover_idx = -1
                self._draw()

        def _on_click(self, ev) -> None:
            idx = self._idx_at(ev.x)
            if idx != -1:
                self.select_index(idx, notify=True)

        def _draw(self) -> None:
            w = int(self.cget("width"))
            h = int(self.cget("height"))
            self.delete("all")
            # 外槽（支持键盘焦点品牌蓝高亮外框）
            _canvas_round_rect(
                self, 1, 1, w - 1, h - 1, h / 2,
                fill=TOKENS["surface"],
                outline=TOKENS["brand"] if self._focused else TOKENS["line"],
                width=1.4 if self._focused else 1,
            )
            # 选中滑块
            sx0 = self._slider_x
            sx1 = sx0 + self._tab_w
            _canvas_round_rect(
                self, sx0, self._pad, sx1, h - self._pad, (h - self._pad * 2) / 2,
                fill=TOKENS["surface_2"], outline=TOKENS["line_2"], width=1,
            )
            # 文字与计数徽标（基于实测字宽动态居中排布，100%~200% DPI 零重叠）
            for i, (key, label) in enumerate(self._items):
                cx = self._pad + i * self._tab_w + self._tab_w / 2.0
                cy = h / 2.0
                active = i == self._active_idx
                fg = TOKENS["fg"] if active else (TOKENS["fg_2"] if i == self._hover_idx else TOKENS["fg_3"])
                badge = self._badges.get(key, "")
                if badge:
                    lw = self._measure(self._font_spec, label)
                    pill_w, pill_h, gap = self._badge_metrics(badge)
                    group_w = lw + gap + pill_w
                    start_x = cx - group_w / 2.0
                    self.create_text(start_x, cy, text=label, fill=fg, font=self._font_spec, anchor="w")
                    bx0 = start_x + lw + gap
                    bx1 = bx0 + pill_w
                    _canvas_round_rect(
                        self, bx0, cy - pill_h / 2.0, bx1, cy + pill_h / 2.0, pill_h / 2.0,
                        fill=TOKENS["brand_soft"] if active else TOKENS["bg_2"],
                        outline=TOKENS["brand_line"] if active else TOKENS["line_soft"],
                        width=1,
                    )
                    self.create_text(
                        (bx0 + bx1) / 2.0, cy, text=badge,
                        fill=TOKENS["brand_hover"] if active else TOKENS["fg_3"],
                        font=self._mono_font,
                    )
                else:
                    self.create_text(cx, cy, text=label, fill=fg, font=self._font_spec)

    class ToggleSwitch(tk.Canvas):
        """UI Moments 风格平滑弹簧开关（支持鼠标与键盘 Space/Enter）。"""

        def __init__(
            self,
            parent,
            initial: bool = False,
            on_toggle: Optional[Callable[[bool], None]] = None,
            *,
            bg_outer: str = TOKENS["surface"],
            width: int = 44,
            height: int = 24,
        ):
            self._value = bool(initial)
            self._pos = 1.0 if self._value else 0.0
            self._on_toggle = on_toggle
            self._anim_id: Optional[str] = None
            self._anim_start = 0.0
            self._anim_from = self._pos
            self._anim_to = self._pos
            self._focused = False
            super().__init__(
                parent,
                width=width,
                height=height,
                bg=bg_outer,
                highlightthickness=0,
                bd=0,
                takefocus=1,
                cursor="hand2",
            )
            self.bind("<Button-1>", lambda _e: self.toggle())
            self.bind("<space>", lambda _e: self.toggle())
            self.bind("<Return>", lambda _e: self.toggle())
            self.bind("<FocusIn>", lambda _e: self._set_focus(True))
            self.bind("<FocusOut>", lambda _e: self._set_focus(False))
            self._draw()

        def _set_focus(self, focused: bool) -> None:
            self._focused = focused
            self._draw()

        def get(self) -> bool:
            return self._value

        def set(self, value: bool, animate: bool = True) -> None:
            self._value = bool(value)
            target = 1.0 if self._value else 0.0
            if not animate:
                self._pos = target
                self._draw()
                return
            if self._anim_id is not None:
                try:
                    self.after_cancel(self._anim_id)
                except Exception:
                    pass
            self._anim_from = self._pos
            self._anim_to = target
            self._anim_start = time.perf_counter()
            self._step()

        def toggle(self) -> None:
            new_val = not self._value
            self.set(new_val, animate=True)
            if self._on_toggle is not None:
                self._on_toggle(new_val)

        def _step(self) -> None:
            elapsed = (time.perf_counter() - self._anim_start) / 0.16
            if elapsed >= 1.0:
                self._pos = self._anim_to
                self._anim_id = None
                self._draw()
                return
            t = _ease_out_expo(elapsed)
            self._pos = self._anim_from + (self._anim_to - self._anim_from) * t
            self._draw()
            self._anim_id = self.after(16, self._step)

        def _draw(self) -> None:
            w = int(self.cget("width"))
            h = int(self.cget("height"))
            self.delete("all")
            track_fill = TOKENS["brand"] if self._pos > 0.5 else TOKENS["surface_2"]
            track_border = TOKENS["brand_hover"] if self._focused else (
                TOKENS["brand"] if self._pos > 0.5 else TOKENS["line_2"]
            )
            _canvas_round_rect(
                self, 1, 1, w - 1, h - 1, (h - 2) / 2,
                fill=track_fill, outline=track_border, width=1.2 if self._focused else 1,
            )
            r = (h - 8) / 2
            x_min = 4 + r
            x_max = w - 4 - r
            cx = x_min + (x_max - x_min) * self._pos
            cy = h / 2
            self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=TOKENS["white"], outline="", width=0)

    class StatusBadge(tk.Canvas):
        """高对比度状态胶囊徽标（带发光圆点与等宽/中文文字）。"""

        STYLES = {
            "online": (TOKENS["green_soft"], TOKENS["green_line"], TOKENS["green"], TOKENS["green"]),
            "brand": (TOKENS["brand_soft"], TOKENS["brand_line"], TOKENS["brand"], TOKENS["brand_hover"]),
            "warn": (TOKENS["amber_soft"], TOKENS["amber_line"], TOKENS["amber"], TOKENS["amber"]),
            "error": (TOKENS["red_soft"], TOKENS["red_line"], TOKENS["red"], TOKENS["red"]),
            "muted": (TOKENS["surface_2"], TOKENS["line"], TOKENS["fg_4"], TOKENS["fg_3"]),
        }

        def __init__(
            self,
            parent,
            text: str,
            kind: str = "muted",
            *,
            bg_outer: str = TOKENS["surface"],
            font_spec: tuple = ("Consolas", 9, "bold"),
            height: int = 26,
        ):
            self._text = text
            self._kind = kind
            self._font_spec = font_spec
            self._height = height
            super().__init__(parent, width=108, height=height, bg=bg_outer, highlightthickness=0, bd=0)
            self.set_state(text, kind)

        def set_state(self, text: str, kind: str = "muted") -> None:
            self._text = text
            self._kind = kind
            h = self._height
            try:
                f = tkfont.Font(family=self._font_spec[0], size=self._font_spec[1],
                                weight=self._font_spec[2] if len(self._font_spec) > 2 else "normal")
                tw = f.measure(text)
            except Exception:
                tw = len(text) * 8
            # 全量按胶囊高度 h 比例对称排布（高 DPI 下圆点、留白均不偏移不贴边）
            pad_l = max(9.0, h * 0.42)
            dot_r = max(3.2, h * 0.145)
            dot_cx = pad_l + dot_r
            gap = max(6.0, h * 0.28)
            text_x = dot_cx + dot_r + gap
            pad_r = max(10.0, h * 0.46)
            w = max(int(round(h * 2.6)), int(math.ceil(text_x + tw + pad_r)))
            self.configure(width=w)
            self.delete("all")
            bg, border, dot, fg = self.STYLES.get(kind, self.STYLES["muted"])
            _canvas_round_rect(self, 1, 1, w - 1, h - 1, h / 2.0, fill=bg, outline=border, width=1)
            cy = h / 2.0
            self.create_oval(dot_cx - dot_r, cy - dot_r, dot_cx + dot_r, cy + dot_r, fill=dot, outline="", width=0)
            self.create_text(text_x, cy, text=text, fill=fg, font=self._font_spec, anchor="w")

    class OsBadgeCanvas(tk.Canvas):
        """零 Emoji 矢量操作系统图标徽章（按 DPI 尺寸比例缩放）。"""

        def __init__(self, parent, os_type: str = "unknown", *, bg_outer: str = TOKENS["surface"], size: int = 38):
            super().__init__(parent, width=size, height=size, bg=bg_outer, highlightthickness=0, bd=0)
            self._size = size
            self.set_os(os_type)

        def set_os(self, os_type: str) -> None:
            key = peer_store.normalize_os_type(os_type)
            s = self._size
            k = s / 38.0
            self.delete("all")
            _canvas_round_rect(
                self, 1, 1, s - 1, s - 1, max(8, 10 * k),
                fill=TOKENS["surface_2"], outline=TOKENS["line"], width=1,
            )
            c = s / 2.0
            if key == "windows":
                gap = 1.6 * k
                sq = 6.2 * k
                col = TOKENS["brand_hover"]
                self.create_rectangle(c - gap - sq, c - gap - sq, c - gap, c - gap, fill=col, outline="")
                self.create_rectangle(c + gap, c - gap - sq, c + gap + sq, c - gap, fill=col, outline="")
                self.create_rectangle(c - gap - sq, c + gap, c - gap, c + gap + sq, fill=col, outline="")
                self.create_rectangle(c + gap, c + gap, c + gap + sq, c + gap + sq, fill=col, outline="")
            elif key == "linux":
                col = TOKENS["fg"]
                _canvas_round_rect(self, c - 9 * k, c - 7.5 * k, c + 9 * k, c + 7.5 * k, 3 * k, fill="", outline=col, width=max(1.4, 1.5 * k))
                self.create_line(c - 5.5 * k, c - 3 * k, c - 2 * k, c, c - 5.5 * k, c + 3 * k, fill=col, width=max(1.5, 1.6 * k), capstyle="round", joinstyle="round")
                self.create_line(c, c + 3 * k, c + 5.5 * k, c + 3 * k, fill=col, width=max(1.5, 1.6 * k), capstyle="round")
            elif key == "ohos":
                col = TOKENS["green"]
                self.create_oval(c - 8 * k, c - 8 * k, c + 8 * k, c + 8 * k, outline=col, width=max(1.6, 1.8 * k))
                self.create_oval(c - 3.5 * k, c - 3.5 * k, c + 3.5 * k, c + 3.5 * k, outline=TOKENS["fg"], width=max(1.4, 1.5 * k))
            else:
                col = TOKENS["fg_2"]
                _canvas_round_rect(self, c - 9 * k, c - 7.5 * k, c + 9 * k, c + 4.5 * k, 2.5 * k, fill="", outline=col, width=max(1.4, 1.5 * k))
                self.create_line(c - 4.5 * k, c + 8 * k, c + 4.5 * k, c + 8 * k, fill=col, width=max(1.5, 1.6 * k), capstyle="round")
                self.create_line(c, c + 4.5 * k, c, c + 8 * k, fill=col, width=max(1.4, 1.5 * k))

    class ThinDarkScrollbar(tk.Canvas):
        """极细深炭圆角滚动条指示器（内容未超视口时自动隐形，支持拖拽）。"""

        def __init__(self, parent, command: Callable[..., None], *, width: int = 8, bg: str = TOKENS["bg"]):
            super().__init__(parent, width=width, bg=bg, highlightthickness=0, bd=0)
            self._command = command
            self._first = 0.0
            self._last = 1.0
            self._hover = False
            self._dragging = False
            self._drag_offset = 0.0
            self.bind("<Configure>", lambda _e: self._draw())
            self.bind("<Enter>", lambda _e: self._set_hover(True))
            self.bind("<Leave>", lambda _e: self._set_hover(False))
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<B1-Motion>", self._on_drag)
            self.bind("<ButtonRelease-1>", self._on_release)

        def set(self, first: str | float, last: str | float) -> None:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(0.0, min(1.0, float(last)))
            self._draw()

        def _set_hover(self, hover: bool) -> None:
            self._hover = hover
            self._draw()

        def _is_needed(self) -> bool:
            return (self._last - self._first) < 0.995

        def _thumb_bounds(self) -> tuple[float, float]:
            h = max(1.0, float(self.winfo_height()))
            pad = 4.0
            usable = max(1.0, h - pad * 2)
            span = max(28.0, usable * (self._last - self._first))
            max_top = max(0.0, usable - span)
            denom = max(1e-6, 1.0 - (self._last - self._first))
            top = pad + max_top * (self._first / denom)
            return top, top + span

        def _on_press(self, ev) -> None:
            if not self._is_needed():
                return
            y0, y1 = self._thumb_bounds()
            if y0 <= ev.y <= y1:
                self._dragging = True
                self._drag_offset = ev.y - y0
            else:
                h = max(1.0, float(self.winfo_height()))
                self._command("moveto", max(0.0, min(1.0, ev.y / h - (self._last - self._first) / 2.0)))

        def _on_drag(self, ev) -> None:
            if not self._dragging or not self._is_needed():
                return
            h = max(1.0, float(self.winfo_height()))
            pad = 4.0
            usable = max(1.0, h - pad * 2)
            span = max(28.0, usable * (self._last - self._first))
            max_top = max(1.0, usable - span)
            frac = max(0.0, min(1.0, (ev.y - self._drag_offset - pad) / max_top))
            self._command("moveto", frac * (1.0 - (self._last - self._first)))

        def _on_release(self, _ev) -> None:
            self._dragging = False
            self._draw()

        def _draw(self) -> None:
            self.delete("all")
            if not self._is_needed():
                self.configure(cursor="arrow")
                return
            self.configure(cursor="hand2")
            w = max(4.0, float(self.winfo_width()))
            y0, y1 = self._thumb_bounds()
            fill = TOKENS["line_2"] if (self._hover or self._dragging) else TOKENS["line"]
            _canvas_round_rect(self, 1.5, y0, w - 1.5, y1, (w - 3.0) / 2.0, fill=fill, outline="", width=0)


# ---------------------------------------------------------------------------
# 托盘图标生成器（若无 PNG 时用 PIL 动态绘制极简品牌图标）
# ---------------------------------------------------------------------------

def _load_or_make_tray_image(icon_png: Path):
    if Image is None:
        return None
    if icon_png.exists():
        try:
            img = Image.open(icon_png).convert("RGBA")
            resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
            return img.resize((64, 64), resampling)
        except Exception:
            pass
    if ImageDraw is None:
        return None
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(17, 17, 19, 255), outline=(58, 123, 252, 255), width=3)
    draw.rounded_rectangle((16, 18, 48, 40), radius=4, outline=(250, 250, 250, 255), width=3)
    draw.line((26, 48, 38, 48), fill=(58, 123, 252, 255), width=3)
    return img


# ---------------------------------------------------------------------------
# 主应用：nn 远程跨平台旗舰桌面控制中心
# ---------------------------------------------------------------------------

class DesktopApp:
    """nn 远程桌面控制中心（被控端管理 + 远控设备管理）。"""

    def __init__(
        self,
        *,
        startup: bool = False,
        auto_start_server: bool = True,
        paths: Optional[dict[str, Path]] = None,
        headless: bool = False,
        single_guard: Optional[SingleInstanceGuard] = None,
        guard_acquired: bool = False,
    ):
        self.startup = startup
        self.auto_start_server = auto_start_server
        self.headless = headless
        self.paths = paths or resolve_runtime_paths()
        self.config_store = ConfigStore(self.paths["config_file"])
        self.autostart = AutostartManager(self.paths["app_dir"])
        if not headless:
            self.autostart.apply_installer_autostart_preference_once(self.paths["local_root"])
        self.service = HostServiceController(self.paths, self.config_store)
        self.peers = peer_store.PeerStore(self.paths["peers_file"])

        self._quitting = False
        self._poll_inflight = False
        self._probe_inflight = False
        self._ui_queue: queue.Queue = queue.Queue()
        self._tray_icon = None
        self._single_guard = single_guard or SingleInstanceGuard(self.paths["lock_file"], self.paths["wake_file"])
        self._guard_acquired = guard_acquired
        self._current_pair_code = ""
        self._last_info: Optional[dict[str, Any]] = None
        self._probe_results: dict[str, peer_store.ProbeResult] = {}
        self._active_tab = "host"
        self._toast_after: Optional[str] = None
        self._scale = 1.0

        self.root = None
        self._sans, self._mono = ("Microsoft YaHei UI", "Consolas")

        if not self.headless:
            self._init_gui()

    # ---------- GUI 初始化 ----------

    def _init_gui(self) -> None:
        if tk is None:
            raise RuntimeError("当前 Python 环境缺少 tkinter 模块，无法启动图形界面")
        self.root = tk.Tk()
        self._sans, self._mono = _choose_fonts()
        self.root.title(f"{APP_NAME} · 控制中心 v{__version__}")
        self.root.configure(bg=TOKENS["bg"])

        # DPI 感知缩放计算
        try:
            dpi = float(self.root.winfo_fpixels("1i"))
            scale = max(1.0, min(2.0, dpi / 96.0))
        except Exception:
            scale = 1.0
        self._scale = scale
        win_w = int(940 * min(scale, 1.35))
        win_h = int(680 * min(scale, 1.35))
        self.root.minsize(int(820 * min(scale, 1.2)), int(600 * min(scale, 1.2)))
        self._center_window(win_w, win_h)

        if self.paths["icon_ico"].exists() and sys.platform == "win32":
            try:
                self.root.iconbitmap(default=str(self.paths["icon_ico"]))
            except Exception:
                pass
        apply_dark_titlebar(self.root)

        self._build_layout()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close_requested)
        self.root.bind("<Control-Key-1>", lambda _e: self._tabs.select_key("host"))
        self.root.bind("<Control-Key-2>", lambda _e: self._tabs.select_key("remote"))

    def _center_window(self, w: int, h: int) -> None:
        assert self.root is not None
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _px(self, val: int) -> int:
        """按当前显示器 DPI 比例自适应缩放控件几何像素，保障 125%/150%/200% 缩放下不拥挤不裁切。"""
        return max(1, int(round(val * min(self._scale, 1.45))))

    def _f(self, size: int, weight: str = "normal", mono: bool = False) -> tuple:
        fam = self._mono if mono else self._sans
        return (fam, size, weight) if weight != "normal" else (fam, size)

    def _build_layout(self) -> None:
        assert self.root is not None

        # ====== 1. 顶部吸顶栏（#111113 + 1px 底线） ======
        topbar = tk.Frame(self.root, bg=TOKENS["bg_2"], height=self._px(64))
        topbar.pack(fill="x", side="top")
        topbar.pack_propagate(False)

        top_inner = tk.Frame(topbar, bg=TOKENS["bg_2"])
        top_inner.pack(fill="both", expand=True, padx=self._px(24))

        # 左侧品牌标识（自绘微徽标 + 标题 + 等宽版本号）
        brand_wrap = tk.Frame(top_inner, bg=TOKENS["bg_2"])
        brand_wrap.pack(side="left", pady=self._px(12))

        logo_s = self._px(32)
        logo_cv = tk.Canvas(brand_wrap, width=logo_s, height=logo_s, bg=TOKENS["bg_2"], highlightthickness=0, bd=0)
        logo_cv.pack(side="left", padx=(0, self._px(12)))
        k = logo_s / 32.0
        _canvas_round_rect(logo_cv, 1, 1, logo_s - 1, logo_s - 1, 9 * k, fill=TOKENS["surface_2"], outline=TOKENS["line_2"], width=1)
        _canvas_round_rect(logo_cv, 7 * k, 8 * k, 25 * k, 20 * k, 3 * k, fill="", outline=TOKENS["fg"], width=max(1.5, 1.6 * k))
        logo_cv.create_line(13 * k, 24 * k, 19 * k, 24 * k, fill=TOKENS["brand"], width=max(1.8, 2.0 * k), capstyle="round")
        logo_cv.create_oval(20.5 * k, 11 * k, 23 * k, 13.5 * k, fill=TOKENS["brand"], outline="")

        title_col = tk.Frame(brand_wrap, bg=TOKENS["bg_2"])
        title_col.pack(side="left")
        title_row = tk.Frame(title_col, bg=TOKENS["bg_2"])
        title_row.pack(anchor="w")
        tk.Label(
            title_row, text=APP_NAME, bg=TOKENS["bg_2"], fg=TOKENS["fg"],
            font=self._f(13, "bold"),
        ).pack(side="left")
        tk.Label(
            title_row, text=f"v{__version__}", bg=TOKENS["surface_2"], fg=TOKENS["fg_3"],
            font=self._f(8, mono=True), padx=6, pady=1,
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            title_col, text="跨平台桌面控制中心", bg=TOKENS["bg_2"], fg=TOKENS["fg_3"],
            font=self._f(8),
        ).pack(anchor="w")

        # 右侧分段胶囊导航
        self._tabs = SegmentedTabs(
            top_inner,
            items=[("host", "本机被控"), ("remote", "远控设备")],
            on_change=self._switch_tab,
            font_spec=self._f(10, "bold"),
            mono_font=self._f(8, "bold", mono=True),
            bg_outer=TOKENS["bg_2"],
            height=self._px(38),
            tab_width=self._px(134),
        )
        self._tabs.pack(side="right", pady=self._px(13))
        self._tabs.set_badge("remote", str(len(self.peers.list_peers())))

        # 顶栏 1px 发丝分隔线
        tk.Frame(self.root, bg=TOKENS["line"], height=1).pack(fill="x", side="top")

        # ====== 2. 底部轻量状态条 ======
        tk.Frame(self.root, bg=TOKENS["line_soft"], height=1).pack(fill="x", side="bottom")
        footer = tk.Frame(self.root, bg=TOKENS["bg_2"], height=self._px(34))
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)

        self._footer_info = tk.StringVar(
            value=f"端口 {self.service.http_port}  ·  数据目录 {self.paths['local_root']}"
        )
        tk.Label(
            footer, textvariable=self._footer_info, bg=TOKENS["bg_2"], fg=TOKENS["fg_4"],
            font=self._f(8, mono=True),
        ).pack(side="left", padx=24)

        self._toast_var = tk.StringVar(value="")
        self._toast_label = tk.Label(
            footer, textvariable=self._toast_var, bg=TOKENS["bg_2"], fg=TOKENS["brand_hover"],
            font=self._f(9),
        )
        self._toast_label.pack(side="right", padx=24)

        # ====== 3. 主内容容器 ======
        self._content_host = tk.Frame(self.root, bg=TOKENS["bg"])
        self._content_remote = tk.Frame(self.root, bg=TOKENS["bg"])

        self._build_host_page(self._content_host)
        self._build_remote_page(self._content_remote)

        self._content_host.pack(fill="both", expand=True, padx=24, pady=18)

    # ---------- (a) 本机被控页 ----------

    def _build_host_page(self, parent) -> None:
        # 卡片 1：服务状态与一键控制
        status_card = RoundedCard(parent, bg_outer=TOKENS["bg"], fill=TOKENS["surface"], outline=TOKENS["line"], pad_x=20, pad_y=16)
        status_card.pack(fill="x", pady=(0, 14))
        s_in = status_card.inner

        s_left = tk.Frame(s_in, bg=TOKENS["surface"])
        s_left.pack(side="left", fill="x", expand=True)

        row_top = tk.Frame(s_left, bg=TOKENS["surface"])
        row_top.pack(anchor="w")
        self._host_badge = StatusBadge(
            row_top, "正在探测", "warn",
            bg_outer=TOKENS["surface"], font_spec=self._f(9, "bold", mono=True), height=self._px(26),
        )
        self._host_badge.pack(side="left")

        self._host_title_var = tk.StringVar(value=socket.gethostname())
        tk.Label(
            row_top, textvariable=self._host_title_var, bg=TOKENS["surface"], fg=TOKENS["fg"],
            font=self._f(13, "bold"),
        ).pack(side="left", padx=(12, 0))

        self._host_meta_var = tk.StringVar(
            value=f"HTTP {self.service.http_port}  ·  中继：{self.config_store.relay_summary()}"
        )
        tk.Label(
            s_left, textvariable=self._host_meta_var, bg=TOKENS["surface"], fg=TOKENS["fg_3"],
            font=self._f(9, mono=True),
        ).pack(anchor="w", pady=(8, 0))

        s_btns = tk.Frame(s_in, bg=TOKENS["surface"])
        s_btns.pack(side="right", padx=(12, 0))
        bh = self._px(34)
        self._btn_start = PillButton(
            s_btns, "启动服务", self.on_start_service,
            variant="primary", font_spec=self._f(9, "bold"), height=bh, pad_x=self._px(14),
            bg_outer=TOKENS["surface"],
        )
        self._btn_start.pack(side="left", padx=(0, 8))
        self._btn_restart = PillButton(
            s_btns, "重启", self.on_restart_service,
            variant="secondary", font_spec=self._f(9, "bold"), height=bh, pad_x=self._px(14),
            bg_outer=TOKENS["surface"],
        )
        self._btn_restart.pack(side="left", padx=(0, 8))
        self._btn_stop = PillButton(
            s_btns, "停止", self.on_stop_service,
            variant="danger", font_spec=self._f(9, "bold"), height=bh, pad_x=self._px(14),
            bg_outer=TOKENS["surface"],
        )
        self._btn_stop.pack(side="left")
        status_card.sync_size()

        # 中间主区域：左侧二维码舞台 + 右侧配对密钥与操作
        mid_row = tk.Frame(parent, bg=TOKENS["bg"])
        mid_row.pack(fill="both", expand=True, pady=(0, 14))
        mid_row.columnconfigure(0, weight=0)
        mid_row.columnconfigure(1, weight=1)
        mid_row.rowconfigure(0, weight=1)

        # 左卡片：纯白圆角衬垫高清二维码舞台（显式紧致定宽 + 纵向对齐撑满）
        self._qr_size = int(216 * min(self._scale, 1.25))
        qr_pad_x = self._px(18)
        qr_pad_y = self._px(16)
        qr_card_w = self._qr_size + qr_pad_x * 2 + 8
        qr_card = RoundedCard(
            mid_row,
            bg_outer=TOKENS["bg"],
            fill=TOKENS["surface"],
            outline=TOKENS["line"],
            pad_x=qr_pad_x,
            pad_y=qr_pad_y,
            fixed_width=qr_card_w,
            stretch_height=True,
        )
        qr_card.grid(row=0, column=0, sticky="nsew", padx=(0, self._px(14)))
        self._qr_card = qr_card
        q_in = qr_card.inner

        tk.Label(
            q_in, text="扫码快速配对", bg=TOKENS["surface"], fg=TOKENS["fg"],
            font=self._f(11, "bold"),
        ).pack(anchor="w")
        tk.Label(
            q_in, text="离线本地生成 · 零外网请求", bg=TOKENS["surface"], fg=TOKENS["fg_3"],
            font=self._f(8),
        ).pack(anchor="w", pady=(2, self._px(12)))

        self._qr_canvas = tk.Canvas(
            q_in, width=self._qr_size, height=self._qr_size,
            bg=TOKENS["surface"], highlightthickness=0, bd=0,
        )
        self._qr_canvas.pack(anchor="center", expand=True)
        self._draw_qr_placeholder("等待服务就绪")

        self._qr_caption_var = tk.StringVar(value="QR Model 2 · 自动版本")
        tk.Label(
            q_in, textvariable=self._qr_caption_var, bg=TOKENS["surface"], fg=TOKENS["fg_4"],
            font=self._f(8, mono=True),
        ).pack(anchor="center", pady=(self._px(10), 0))

        # 右卡片：配对密钥框 + 快捷工具（启用 stretch_height 与左卡等高填满、零底部黑洞）
        pair_card = RoundedCard(
            mid_row,
            bg_outer=TOKENS["bg"],
            fill=TOKENS["surface"],
            outline=TOKENS["line"],
            pad_x=self._px(20),
            pad_y=self._px(16),
            stretch_height=True,
        )
        pair_card.grid(row=0, column=1, sticky="nsew")
        self._pair_card = pair_card
        p_in = pair_card.inner

        p_head = tk.Frame(p_in, bg=TOKENS["surface"])
        p_head.pack(fill="x")
        tk.Label(
            p_head, text="本机配对码（nn1:）", bg=TOKENS["surface"], fg=TOKENS["fg"],
            font=self._f(11, "bold"),
        ).pack(side="left")
        tk.Label(
            p_head, text="等同控制密码 · 勿外传", bg=TOKENS["amber_soft"], fg=TOKENS["amber"],
            font=self._f(8, "bold"), padx=8, pady=2,
        ).pack(side="right")

        code_frame = tk.Frame(
            p_in, bg=TOKENS["bg_2"], highlightbackground=TOKENS["line"], highlightthickness=1,
        )
        code_frame.pack(fill="both", expand=True, pady=(12, 12))
        self._code_text = tk.Text(
            code_frame,
            height=5,
            wrap="char",
            bg=TOKENS["bg_2"],
            fg=TOKENS["fg_2"],
            insertbackground=TOKENS["fg"],
            selectbackground=TOKENS["brand"],
            selectforeground=TOKENS["white"],
            font=self._f(9, mono=True),
            relief="flat",
            bd=0,
            padx=12,
            pady=10,
        )
        self._code_text.pack(fill="both", expand=True)
        self._set_code_display("服务启动后，这里会自动展示当前主机的 nn1: 配对码与二维码。")

        p_actions = tk.Frame(p_in, bg=TOKENS["surface"])
        p_actions.pack(fill="x")
        ah = self._px(36)
        self._btn_copy = PillButton(
            p_actions, "复制配对码", self.on_copy_pair_code,
            variant="accent_mono", font_spec=self._f(9, "bold"), height=ah, pad_x=self._px(16),
            bg_outer=TOKENS["surface"],
        )
        self._btn_copy.pack(side="left", padx=(0, 8))
        PillButton(
            p_actions, "打开配对页", self.on_open_pair_page,
            variant="secondary", font_spec=self._f(9), height=ah, pad_x=self._px(14),
            bg_outer=TOKENS["surface"],
        ).pack(side="left", padx=(0, 8))
        PillButton(
            p_actions, "网页控制台", self.on_open_web_console,
            variant="secondary", font_spec=self._f(9), height=ah, pad_x=self._px(14),
            bg_outer=TOKENS["surface"],
        ).pack(side="left", padx=(0, 8))
        PillButton(
            p_actions, "查看日志", self.on_open_log,
            variant="ghost", font_spec=self._f(9), height=ah, pad_x=self._px(12),
            bg_outer=TOKENS["surface"],
        ).pack(side="right")

        # 卡片 3：系统配置（开机自启 + 中继配置编辑器）
        cfg_card = RoundedCard(parent, bg_outer=TOKENS["bg"], fill=TOKENS["surface"], outline=TOKENS["line"], pad_x=20, pad_y=14)
        cfg_card.pack(fill="x")
        c_in = cfg_card.inner

        # 左侧：开机自启开关
        auto_wrap = tk.Frame(c_in, bg=TOKENS["surface"])
        auto_wrap.pack(side="left")
        self._autostart_switch = ToggleSwitch(
            auto_wrap,
            initial=self.autostart.is_enabled(),
            on_toggle=self.on_toggle_autostart,
            bg_outer=TOKENS["surface"],
            width=self._px(44),
            height=self._px(24),
        )
        self._autostart_switch.pack(side="left", padx=(0, 12))
        auto_txt = tk.Frame(auto_wrap, bg=TOKENS["surface"])
        auto_txt.pack(side="left")
        tk.Label(
            auto_txt, text="开机自动启动（当前用户）", bg=TOKENS["surface"], fg=TOKENS["fg"],
            font=self._f(10, "bold"),
        ).pack(anchor="w")
        tk.Label(
            auto_txt,
            text="写入 HKCU\\...\\Run" if sys.platform == "win32" else "写入 ~/.config/autostart/nn-remote.desktop",
            bg=TOKENS["surface"], fg=TOKENS["fg_3"], font=self._f(8, mono=True),
        ).pack(anchor="w")

        # 右侧：中继与网络配置按钮
        PillButton(
            c_in, "中继与端口配置", self.open_relay_config_dialog,
            variant="secondary", font_spec=self._f(9, "bold"), height=self._px(34), pad_x=self._px(14),
            bg_outer=TOKENS["surface"],
        ).pack(side="right")
        cfg_card.sync_size()

    # ---------- (b) 远控设备页 ----------

    def _build_remote_page(self, parent) -> None:
        # 顶部工具栏卡片
        bar = tk.Frame(parent, bg=TOKENS["bg"])
        bar.pack(fill="x", pady=(0, 14))

        bar_left = tk.Frame(bar, bg=TOKENS["bg"])
        bar_left.pack(side="left")
        tk.Label(
            bar_left, text="已保存的远控设备", bg=TOKENS["bg"], fg=TOKENS["fg"],
            font=self._f(13, "bold"),
        ).pack(anchor="w")
        self._remote_summary_var = tk.StringVar(
            value="支持控制 Windows / Linux / OpenHarmony 被控端 · Edge/Chrome 独立无边框窗口直连"
        )
        tk.Label(
            bar_left, textvariable=self._remote_summary_var, bg=TOKENS["bg"], fg=TOKENS["fg_3"],
            font=self._f(9),
        ).pack(anchor="w", pady=(3, 0))

        bar_right = tk.Frame(bar, bg=TOKENS["bg"])
        bar_right.pack(side="right")
        th = self._px(36)
        self._btn_probe_all = PillButton(
            bar_right, "刷新测速", self.probe_all_peers_async,
            variant="secondary", font_spec=self._f(9, "bold"), height=th, pad_x=self._px(14),
            bg_outer=TOKENS["bg"],
        )
        self._btn_probe_all.pack(side="left", padx=(0, 8))
        PillButton(
            bar_right, "+ 添加设备", lambda: self.open_peer_dialog(None),
            variant="primary", font_spec=self._f(9, "bold"), height=th, pad_x=self._px(16),
            bg_outer=TOKENS["bg"],
        ).pack(side="left")

        # 可滚动设备列表画布 + 极细深炭圆角滚动条指示器
        list_wrap = tk.Frame(parent, bg=TOKENS["bg"])
        list_wrap.pack(fill="both", expand=True)
        self._peer_list_wrap = list_wrap

        self._peer_canvas = tk.Canvas(list_wrap, bg=TOKENS["bg"], highlightthickness=0, bd=0)
        self._peer_canvas.pack(side="left", fill="both", expand=True)

        self._peer_scrollbar = ThinDarkScrollbar(
            list_wrap, self._peer_canvas.yview, width=self._px(8), bg=TOKENS["bg"]
        )
        self._peer_scrollbar.pack(side="right", fill="y", padx=(self._px(4), 0))
        self._peer_canvas.configure(yscrollcommand=self._peer_scrollbar.set)

        self._peer_inner = tk.Frame(self._peer_canvas, bg=TOKENS["bg"])
        self._peer_win = self._peer_canvas.create_window((0, 0), window=self._peer_inner, anchor="nw")

        def _sync_scrollregion(_e=None) -> None:
            bbox = self._peer_canvas.bbox("all")
            if bbox:
                self._peer_canvas.configure(scrollregion=bbox)
            self._peer_scrollbar.set(*self._peer_canvas.yview())

        self._sync_peer_scroll = _sync_scrollregion
        self._peer_inner.bind("<Configure>", _sync_scrollregion)
        self._peer_canvas.bind(
            "<Configure>",
            lambda e: (
                self._peer_canvas.itemconfigure(self._peer_win, width=e.width),
                _sync_scrollregion(),
            ),
        )
        # 全局悬停滚轮拦截：鼠标停在列表内任意卡片/按钮上均可滚动，且内容不满一屏绝不乱滚
        self._bind_peer_wheel()
        self._render_peer_list()

    def _bind_peer_wheel(self) -> None:
        if self.root is None:
            return

        def _pointer_in_peer_list() -> bool:
            if self._active_tab != "remote" or self.root is None or self._quitting:
                return False
            try:
                if not self._peer_list_wrap.winfo_ismapped():
                    return False
                px, py = self.root.winfo_pointerxy()
                wx = self._peer_list_wrap.winfo_rootx()
                wy = self._peer_list_wrap.winfo_rooty()
                ww = self._peer_list_wrap.winfo_width()
                wh = self._peer_list_wrap.winfo_height()
                return wx <= px <= wx + ww and wy <= py <= wy + wh
            except Exception:
                return False

        def _can_scroll() -> bool:
            try:
                content_h = self._peer_inner.winfo_reqheight()
                view_h = self._peer_canvas.winfo_height()
                return content_h > view_h + 2
            except Exception:
                return False

        def _on_wheel(ev) -> None:
            if not _pointer_in_peer_list() or not _can_scroll():
                return
            delta = getattr(ev, "delta", 0)
            if delta == 0:
                return
            units = -1 if delta > 0 else 1
            if abs(delta) >= 120:
                units = int(-delta / 120)
            self._peer_canvas.yview_scroll(units, "units")

        def _on_linux_wheel(step: int) -> None:
            if _pointer_in_peer_list() and _can_scroll():
                self._peer_canvas.yview_scroll(step, "units")

        self.root.bind_all("<MouseWheel>", _on_wheel, add="+")
        self.root.bind_all("<Button-4>", lambda _e: _on_linux_wheel(-1), add="+")
        self.root.bind_all("<Button-5>", lambda _e: _on_linux_wheel(1), add="+")

    def _render_peer_list(self) -> None:
        if self.headless or self.root is None:
            return
        for child in self._peer_inner.winfo_children():
            child.destroy()

        peers = self.peers.list_peers()
        self._tabs.set_badge("remote", str(len(peers)))

        if not peers:
            empty_card = RoundedCard(
                self._peer_inner, bg_outer=TOKENS["bg"], fill=TOKENS["surface"],
                outline=TOKENS["line"], pad_x=28, pad_y=36,
            )
            empty_card.pack(fill="x", pady=12)
            ei = empty_card.inner
            tk.Label(
                ei, text="尚未添加任何远控设备", bg=TOKENS["surface"], fg=TOKENS["fg"],
                font=self._f(13, "bold"),
            ).pack(anchor="center")
            tk.Label(
                ei,
                text="粘贴目标电脑（Windows / Linux / 开鸿）的 nn1: 配对码，即可自动测速并以无边框桌面窗口一键远控。",
                bg=TOKENS["surface"], fg=TOKENS["fg_3"], font=self._f(9),
            ).pack(anchor="center", pady=(8, 18))
            btn_row = tk.Frame(ei, bg=TOKENS["surface"])
            btn_row.pack(anchor="center")
            eh = self._px(38)
            PillButton(
                btn_row, "+ 粘贴 nn1: 配对码添加", lambda: self.open_peer_dialog(None),
                variant="primary", font_spec=self._f(10, "bold"), height=eh, pad_x=self._px(18),
                bg_outer=TOKENS["surface"],
            ).pack(side="left", padx=(0, self._px(10)))
            PillButton(
                btn_row, "从剪贴板快速导入", self.quick_import_from_clipboard,
                variant="secondary", font_spec=self._f(10), height=eh, pad_x=self._px(16),
                bg_outer=TOKENS["surface"],
            ).pack(side="left")
            empty_card.sync_size()
            if hasattr(self, "_sync_peer_scroll"):
                self._peer_canvas.after_idle(self._sync_peer_scroll)
            return

        for rec in peers:
            probe = self._probe_results.get(rec.id)
            card = RoundedCard(
                self._peer_inner, bg_outer=TOKENS["bg"], fill=TOKENS["surface"],
                outline=TOKENS["line"], hover_outline=TOKENS["line_2"], pad_x=18, pad_y=14,
            )
            card.pack(fill="x", pady=(0, 10))
            ci = card.inner

            # 左侧：OS 矢量图标 + 设备详情
            left = tk.Frame(ci, bg=TOKENS["surface"])
            left.pack(side="left", fill="x", expand=True)

            os_type = probe.os_type if (probe and probe.os_type != "unknown") else rec.os_type
            OsBadgeCanvas(left, os_type=os_type, bg_outer=TOKENS["surface"], size=self._px(40)).pack(
                side="left", padx=(0, 14)
            )

            info_col = tk.Frame(left, bg=TOKENS["surface"])
            info_col.pack(side="left", fill="x", expand=True)

            name_row = tk.Frame(info_col, bg=TOKENS["surface"])
            name_row.pack(anchor="w")
            tk.Label(
                name_row, text=rec.display_name, bg=TOKENS["surface"], fg=TOKENS["fg"],
                font=self._f(11, "bold"),
            ).pack(side="left")

            os_short, os_label = peer_store.os_display_meta(os_type)
            tk.Label(
                name_row, text=f"{os_short} · {os_label}", bg=TOKENS["surface_2"], fg=TOKENS["fg_3"],
                font=self._f(8, mono=True), padx=6, pady=1,
            ).pack(side="left", padx=(10, 8))

            # 在线/RTT 状态胶囊
            if probe is not None and probe.online and probe.rtt_ms is not None:
                badge_txt = f"{probe.route_label} · {probe.rtt_ms} ms"
                badge_kind = "online"
            elif probe is not None and not probe.online:
                badge_txt = probe.route_label or "离线"
                badge_kind = "muted"
            elif rec.online and rec.last_rtt_ms is not None:
                badge_txt = f"{rec.last_route or '在线'} · {rec.last_rtt_ms} ms"
                badge_kind = "online"
            else:
                badge_txt = "待测速"
                badge_kind = "muted"
            StatusBadge(
                name_row, badge_txt, badge_kind,
                bg_outer=TOKENS["surface"], font_spec=self._f(8, "bold", mono=True), height=self._px(22),
            ).pack(side="left")

            # 第二行：局域网 IP / 中继 / GPU 摘要
            meta_parts: list[str] = []
            if rec.hostname and rec.hostname != rec.display_name:
                meta_parts.append(rec.hostname)
            if rec.lan:
                meta_parts.append(f"LAN {rec.lan[0]}:{rec.port}")
            if rec.relay:
                meta_parts.append(f"Relay {rec.relay}")
            if rec.gpu and rec.gpu != "unknown":
                meta_parts.append(rec.gpu[:36])
            meta_str = "  ·  ".join(meta_parts) or "已保存配对密钥"
            tk.Label(
                info_col, text=meta_str, bg=TOKENS["surface"], fg=TOKENS["fg_3"],
                font=self._f(8, mono=True),
            ).pack(anchor="w", pady=(6, 0))

            # 右侧操作按钮
            right = tk.Frame(ci, bg=TOKENS["surface"])
            right.pack(side="right", padx=(12, 0))
            rh = self._px(34)
            PillButton(
                right, "连接远控", lambda r=rec: self.on_connect_peer(r),
                variant="primary", font_spec=self._f(9, "bold"), height=rh, pad_x=self._px(14),
                bg_outer=TOKENS["surface"],
            ).pack(side="left", padx=(0, 6))
            PillButton(
                right, "复制码", lambda r=rec: self.on_copy_peer_code(r),
                variant="secondary", font_spec=self._f(9), height=rh, pad_x=self._px(10),
                bg_outer=TOKENS["surface"],
            ).pack(side="left", padx=(0, 6))
            PillButton(
                right, "编辑", lambda r=rec: self.open_peer_dialog(r),
                variant="secondary", font_spec=self._f(9), height=rh, pad_x=self._px(10),
                bg_outer=TOKENS["surface"],
            ).pack(side="left", padx=(0, 6))
            PillButton(
                right, "删除", lambda r=rec: self.on_delete_peer(r),
                variant="ghost", font_spec=self._f(9), height=rh, pad_x=self._px(10),
                bg_outer=TOKENS["surface"],
            ).pack(side="left")
            card.sync_size()

        if hasattr(self, "_sync_peer_scroll"):
            self._peer_canvas.after_idle(self._sync_peer_scroll)

    # ---------- 深炭定制弹窗（添加/编辑设备、中继配置、确认框） ----------

    def _create_modal(self, title: str, width: int, height: int):
        assert self.root is not None
        prev_focus = self.root.focus_get()
        sw_w = self._px(width)
        sw_h = self._px(height)
        dlg = tk.Toplevel(self.root)
        dlg.title(title)
        dlg.configure(bg=TOKENS["bg"])
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.resizable(False, False)
        self.root.update_idletasks()
        px = self.root.winfo_rootx() + max(20, (self.root.winfo_width() - sw_w) // 2)
        py = self.root.winfo_rooty() + max(20, (self.root.winfo_height() - sw_h) // 2)
        dlg.geometry(f"{sw_w}x{sw_h}+{px}+{py}")
        apply_dark_titlebar(dlg)

        def _on_destroy(ev) -> None:
            if ev.widget is dlg and prev_focus is not None:
                try:
                    prev_focus.focus_set()
                except Exception:
                    pass

        dlg.bind("<Destroy>", _on_destroy)
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        return dlg

    def _fit_modal(self, dlg, min_width: int, min_height: int) -> None:
        """按控件真实渲染请求尺寸自适应扩展弹窗宽高并重新居中，杜绝高 DPI 底部裁切。"""
        assert self.root is not None
        dlg.update_idletasks()
        sw_w = self._px(min_width)
        sw_h = self._px(min_height)
        req_w = dlg.winfo_reqwidth() + self._px(8)
        req_h = dlg.winfo_reqheight() + self._px(8)
        max_w = max(sw_w, int(self.root.winfo_screenwidth() * 0.90))
        max_h = max(sw_h, int(self.root.winfo_screenheight() * 0.90))
        final_w = min(max_w, max(sw_w, req_w))
        final_h = min(max_h, max(sw_h, req_h))
        self.root.update_idletasks()
        px = max(12, self.root.winfo_rootx() + (self.root.winfo_width() - final_w) // 2)
        py = max(12, self.root.winfo_rooty() + (self.root.winfo_height() - final_h) // 2)
        dlg.minsize(final_w, final_h)
        dlg.geometry(f"{final_w}x{final_h}+{px}+{py}")
        dlg._fitted_size = (final_w, final_h)  # type: ignore[attr-defined]

    def _confirm_dark(self, title: str, message: str, confirm_label: str = "确定", danger: bool = False) -> bool:
        result = {"ok": False}
        dlg = self._create_modal(title, 420, 196)
        body = tk.Frame(dlg, bg=TOKENS["bg"], padx=self._px(22), pady=self._px(20))
        body.pack(fill="both", expand=True)
        tk.Label(body, text=title, bg=TOKENS["bg"], fg=TOKENS["fg"], font=self._f(12, "bold")).pack(anchor="w")
        tk.Label(
            body, text=message, bg=TOKENS["bg"], fg=TOKENS["fg_2"],
            font=self._f(9), wraplength=self._px(370), justify="left",
        ).pack(anchor="w", pady=(self._px(10), self._px(22)))
        btns = tk.Frame(body, bg=TOKENS["bg"])
        btns.pack(fill="x", side="bottom")

        def _accept() -> None:
            result["ok"] = True
            dlg.destroy()

        mh = self._px(34)
        PillButton(
            btns, confirm_label, _accept,
            variant="danger" if danger else "primary",
            font_spec=self._f(9, "bold"), height=mh, pad_x=self._px(16), bg_outer=TOKENS["bg"],
        ).pack(side="right")
        PillButton(
            btns, "取消", dlg.destroy,
            variant="secondary", font_spec=self._f(9), height=mh, pad_x=self._px(14), bg_outer=TOKENS["bg"],
        ).pack(side="right", padx=(0, self._px(8)))
        self._fit_modal(dlg, 420, 196)
        dlg.wait_window()
        return result["ok"]

    def open_peer_dialog(self, record: Optional[peer_store.PeerRecord]) -> None:
        is_edit = record is not None
        dlg = self._create_modal("编辑远控设备" if is_edit else "添加远控设备", 520, 360)
        body = tk.Frame(dlg, bg=TOKENS["bg"], padx=self._px(24), pady=self._px(20))
        body.pack(fill="both", expand=True)

        tk.Label(
            body, text="编辑远控设备" if is_edit else "通过 nn1: 配对码添加设备",
            bg=TOKENS["bg"], fg=TOKENS["fg"], font=self._f(13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            body, text="支持 Windows、Linux 与 OpenHarmony 被控端生成的 nn1: 配对码。",
            bg=TOKENS["bg"], fg=TOKENS["fg_3"], font=self._f(9),
        ).pack(anchor="w", pady=(self._px(4), self._px(14)))

        tk.Label(body, text="设备备注名（可选）", bg=TOKENS["bg"], fg=TOKENS["fg_2"], font=self._f(9, "bold")).pack(anchor="w")
        alias_var = tk.StringVar(value=record.alias if record else "")
        alias_entry = tk.Entry(
            body, textvariable=alias_var, bg=TOKENS["surface_2"], fg=TOKENS["fg"],
            insertbackground=TOKENS["fg"], relief="flat", font=self._f(10),
            highlightbackground=TOKENS["line"], highlightcolor=TOKENS["brand"], highlightthickness=1,
        )
        alias_entry.pack(fill="x", ipady=self._px(6), pady=(self._px(6), self._px(12)))

        tk.Label(body, text="nn1: 配对码", bg=TOKENS["bg"], fg=TOKENS["fg_2"], font=self._f(9, "bold")).pack(anchor="w")
        code_box = tk.Text(
            body, height=5, wrap="char", bg=TOKENS["surface_2"], fg=TOKENS["fg"],
            insertbackground=TOKENS["fg"], relief="flat", font=self._f(9, mono=True),
            highlightbackground=TOKENS["line"], highlightcolor=TOKENS["brand"], highlightthickness=1,
            padx=self._px(10), pady=self._px(8),
        )
        code_box.pack(fill="both", expand=True, pady=(self._px(6), self._px(8)))
        if record:
            code_box.insert("1.0", record.pair_code)

        err_var = tk.StringVar(value="")
        tk.Label(body, textvariable=err_var, bg=TOKENS["bg"], fg=TOKENS["red"], font=self._f(9)).pack(anchor="w")

        btn_row = tk.Frame(body, bg=TOKENS["bg"])
        btn_row.pack(fill="x", pady=(self._px(10), 0))

        def _paste_clip() -> None:
            try:
                txt = dlg.clipboard_get().strip()
                if txt:
                    code_box.delete("1.0", "end")
                    code_box.insert("1.0", txt)
            except Exception:
                pass

        def _save() -> None:
            raw_code = code_box.get("1.0", "end-1c").strip()
            alias = alias_var.get().strip()
            try:
                if is_edit and record is not None:
                    self.peers.update_peer(record.id, alias=alias, pair_code=raw_code)
                    self._show_toast("设备信息已更新")
                else:
                    self.peers.upsert_from_pair_code(raw_code, alias=alias)
                    self._show_toast("已添加远控设备")
            except Exception as exc:
                err_var.set(str(exc))
                return
            dlg.destroy()
            self._render_peer_list()
            self.probe_all_peers_async()

        mh = self._px(34)
        PillButton(
            btn_row, "粘贴剪贴板", _paste_clip,
            variant="ghost", font_spec=self._f(9), height=mh, pad_x=self._px(12), bg_outer=TOKENS["bg"],
        ).pack(side="left")
        PillButton(
            btn_row, "保存" if is_edit else "导入并保存", _save,
            variant="primary", font_spec=self._f(9, "bold"), height=mh, pad_x=self._px(18), bg_outer=TOKENS["bg"],
        ).pack(side="right")
        PillButton(
            btn_row, "取消", dlg.destroy,
            variant="secondary", font_spec=self._f(9), height=mh, pad_x=self._px(14), bg_outer=TOKENS["bg"],
        ).pack(side="right", padx=(0, self._px(8)))
        self._fit_modal(dlg, 520, 360)

    def open_relay_config_dialog(self) -> None:
        cfg = self.config_store.read()
        relay = cfg.get("relay") if isinstance(cfg.get("relay"), dict) else {}
        stun = cfg.get("stun") if isinstance(cfg.get("stun"), dict) else {}
        nnp2 = cfg.get("nnp2") if isinstance(cfg.get("nnp2"), dict) else {}

        dlg = self._create_modal("中继与端口配置", 520, 480)
        body = tk.Frame(dlg, bg=TOKENS["bg"], padx=self._px(24), pady=self._px(20))
        body.pack(fill="both", expand=True)

        tk.Label(body, text="中继服务器与网络配置", bg=TOKENS["bg"], fg=TOKENS["fg"], font=self._f(13, "bold")).pack(anchor="w")
        tk.Label(
            body, text=f"写入：{self.paths['config_file']}", bg=TOKENS["bg"], fg=TOKENS["fg_3"],
            font=self._f(8, mono=True),
        ).pack(anchor="w", pady=(self._px(4), self._px(12)))

        def _entry_row(label: str, default_val: str, mono: bool = True) -> tk.StringVar:
            tk.Label(body, text=label, bg=TOKENS["bg"], fg=TOKENS["fg_2"], font=self._f(9, "bold")).pack(anchor="w")
            var = tk.StringVar(value=default_val)
            tk.Entry(
                body, textvariable=var, bg=TOKENS["surface_2"], fg=TOKENS["fg"],
                insertbackground=TOKENS["fg"], relief="flat", font=self._f(9, mono=mono),
                highlightbackground=TOKENS["line"], highlightcolor=TOKENS["brand"], highlightthickness=1,
            ).pack(fill="x", ipady=self._px(5), pady=(self._px(4), self._px(9)))
            return var

        v_http = _entry_row("本机 HTTP 端口", str(cfg.get("http_port") or 48080))
        v_rhost = _entry_row("中继服务器地址（留空 = 仅局域网直连）", str(relay.get("host") or ""))
        v_rport = _entry_row("中继端口", str(relay.get("port") or 34433))
        v_ca = _entry_row("中继 CA 证书路径（自签证书钉扎，可选）", str(relay.get("ca_file") or ""))
        v_stun = _entry_row("STUN 主机（留空自动跟随中继主机）", str(stun.get("host") or ""))

        sec_row = tk.Frame(body, bg=TOKENS["bg"])
        sec_row.pack(fill="x", pady=(self._px(4), self._px(6)))
        sw_sec = ToggleSwitch(
            sec_row,
            initial=bool(nnp2.get("require_secure_ctrl", False)),
            bg_outer=TOKENS["bg"],
            width=self._px(44),
            height=self._px(24),
        )
        sw_sec.pack(side="left", padx=(0, self._px(10)))
        tk.Label(
            sec_row, text="强制 NNP2 控制通道 AES-GCM 加密（拒绝旧版明文控制）",
            bg=TOKENS["bg"], fg=TOKENS["fg_2"], font=self._f(9),
        ).pack(side="left")

        err_var = tk.StringVar(value="")
        tk.Label(body, textvariable=err_var, bg=TOKENS["bg"], fg=TOKENS["red"], font=self._f(9)).pack(anchor="w")

        btn_row = tk.Frame(body, bg=TOKENS["bg"])
        btn_row.pack(fill="x", side="bottom", pady=(self._px(10), 0))

        def _save_cfg() -> None:
            try:
                http_p = int(v_http.get().strip() or "48080")
                relay_p = int(v_rport.get().strip() or "34433")
                if not (1 <= http_p <= 65535 and 1 <= relay_p <= 65535):
                    raise ValueError("端口必须在 1 ~ 65535 之间")
            except ValueError as exc:
                err_var.set(f"端口格式错误：{exc}")
                return

            relay_host = v_rhost.get().strip()
            ca_file = v_ca.get().strip()
            stun_host = v_stun.get().strip()
            self.config_store.save_updates(
                {
                    "http_port": http_p,
                    "relay": {
                        "host": relay_host,
                        "port": relay_p,
                        "ca_file": ca_file,
                    },
                    "stun": {
                        "host": stun_host,
                        "port": int(stun.get("port") or 3478),
                    },
                    "nnp2": {
                        "require_secure_ctrl": sw_sec.get(),
                    },
                }
            )
            dlg.destroy()
            self._footer_info.set(f"端口 {self.service.http_port}  ·  数据目录 {self.paths['local_root']}")
            self._host_meta_var.set(f"HTTP {self.service.http_port}  ·  中继：{self.config_store.relay_summary()}")
            self._show_toast("配置已保存，点击「重启」立即生效")

        mh = self._px(34)
        PillButton(
            btn_row, "保存配置", _save_cfg,
            variant="primary", font_spec=self._f(9, "bold"), height=mh, pad_x=self._px(18), bg_outer=TOKENS["bg"],
        ).pack(side="right")
        PillButton(
            btn_row, "取消", dlg.destroy,
            variant="secondary", font_spec=self._f(9), height=mh, pad_x=self._px(14), bg_outer=TOKENS["bg"],
        ).pack(side="right", padx=(0, self._px(8)))
        self._fit_modal(dlg, 520, 480)

    # ---------- QR 与配对码展示 ----------

    def _draw_qr_placeholder(self, msg: str) -> None:
        if self.headless or self.root is None:
            return
        cv = self._qr_canvas
        s = self._qr_size
        cv.delete("all")
        _canvas_round_rect(cv, 1, 1, s - 1, s - 1, 16, fill=TOKENS["bg_2"], outline=TOKENS["line"], width=1)
        cv.create_text(s / 2, s / 2, text=msg, fill=TOKENS["fg_3"], font=self._f(9))

    def _update_pair_code_ui(self, code: str) -> None:
        if self.headless or self.root is None:
            return
        if not code:
            return
        if code == self._current_pair_code:
            return
        self._current_pair_code = code
        self._set_code_display(code)
        try:
            ec = "L" if len(code) > 220 else "M"
            qr = qr_minimal.encode_qr(code, ec_level=ec)
            qr_minimal.render_to_canvas(
                self._qr_canvas,
                qr,
                target_size=self._qr_size,
                border_modules=3,
                dark="#0b0b0c",
                light="#ffffff",
                pad_radius=16,
                outer_border=TOKENS["line"],
            )
            self._qr_caption_var.set(f"QR V{qr.version} ({qr.size}×{qr.size}) · EC-{qr.ec_level}")
        except Exception as exc:
            self._draw_qr_placeholder(f"QR 生成失败\n{exc}")

    def _set_code_display(self, text: str) -> None:
        if self.headless or self.root is None:
            return
        self._code_text.configure(state="normal")
        self._code_text.delete("1.0", "end")
        self._code_text.insert("1.0", text)
        self._code_text.configure(state="disabled")

    # ---------- 交互事件回调 ----------

    def _switch_tab(self, key: str) -> None:
        self._active_tab = key
        if key == "host":
            self._content_remote.pack_forget()
            self._content_host.pack(fill="both", expand=True, padx=24, pady=18)
        else:
            self._content_host.pack_forget()
            self._content_remote.pack(fill="both", expand=True, padx=24, pady=18)
            self._render_peer_list()
            if self.peers.list_peers() and not self._probe_results:
                self.probe_all_peers_async()

    def _show_toast(self, msg: str, duration_ms: int = 3200) -> None:
        if self.headless or self.root is None:
            return
        self._toast_var.set(msg)
        if self._toast_after is not None:
            try:
                self.root.after_cancel(self._toast_after)
            except Exception:
                pass
        self._toast_after = self.root.after(duration_ms, lambda: self._toast_var.set(""))

    def on_start_service(self) -> None:
        self._host_badge.set_state("正在启动", "warn")
        self._show_toast("正在启动本机被控服务…")

        def _work() -> None:
            ok, msg = self.service.start()
            self._ui_call(lambda: self._show_toast(msg))
            if not ok:
                self._ui_call(lambda: self._host_badge.set_state("启动失败", "error"))
                self._ui_call(lambda: self._set_code_display(f"{msg}\n\n{self.service.log_tail(14)}"))
            else:
                self._poll_host_status_bg()

        threading.Thread(target=_work, daemon=True).start()

    def on_stop_service(self) -> None:
        if not self._confirm_dark(
            "停止本机被控服务",
            "停止后，手机和其他电脑将无法远程连接这台机器。确定要停止吗？",
            confirm_label="停止服务",
            danger=True,
        ):
            return
        self._host_badge.set_state("正在停止", "warn")

        def _work() -> None:
            _, msg = self.service.stop()
            self._ui_call(lambda: self._host_badge.set_state("已停止", "muted"))
            self._ui_call(lambda: self._show_toast(msg))

        threading.Thread(target=_work, daemon=True).start()

    def on_restart_service(self) -> None:
        self._host_badge.set_state("正在重启", "warn")
        self._show_toast("正在重启本机被控服务…")

        def _work() -> None:
            self.service.stop()
            time.sleep(0.4)
            ok, msg = self.service.start()
            self._ui_call(lambda: self._show_toast(msg))
            if not ok:
                self._ui_call(lambda: self._host_badge.set_state("启动失败", "error"))
            else:
                self._poll_host_status_bg()

        threading.Thread(target=_work, daemon=True).start()

    def on_copy_pair_code(self) -> None:
        if not self._current_pair_code.startswith("nn1:"):
            self._show_toast("暂未生成配对码，请先启动服务")
            return
        if self.root is not None:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._current_pair_code)
            self.root.update()
            self._btn_copy.flash_success("已复制")
            self._show_toast("nn1: 配对码已复制到剪贴板")

    def on_open_pair_page(self) -> None:
        webbrowser.open(self.service.base_url + "/pair")

    def on_open_web_console(self) -> None:
        webbrowser.open(self.service.base_url + "/nn/")

    def on_open_log(self) -> None:
        log_file = self.paths["log_file"]
        log_file.parent.mkdir(parents=True, exist_ok=True)
        if not log_file.exists():
            log_file.write_text("（暂无日志）\n", encoding="utf-8")
        try:
            if sys.platform == "win32":
                os.startfile(str(log_file))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(log_file)])
            else:
                subprocess.Popen(["xdg-open", str(log_file)])
        except Exception:
            self._show_toast(f"日志路径：{log_file}")

    def on_toggle_autostart(self, enabled: bool) -> None:
        ok, msg = self.autostart.set_enabled(enabled)
        if not ok:
            self._autostart_switch.set(not enabled, animate=False)
        self._show_toast(msg)

    def quick_import_from_clipboard(self) -> None:
        if self.root is None:
            return
        try:
            txt = self.root.clipboard_get().strip()
        except Exception:
            self._show_toast("剪贴板为空或不可读")
            return
        try:
            rec = self.peers.upsert_from_pair_code(txt)
            self._show_toast(f"已导入设备：{rec.display_name}")
            self._render_peer_list()
            self.probe_all_peers_async()
        except Exception as exc:
            self._show_toast(f"剪贴板不是有效 nn1: 配对码：{exc}")

    def on_copy_peer_code(self, record: peer_store.PeerRecord) -> None:
        if self.root is None or not record.pair_code:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(record.pair_code)
        self.root.update()
        self._show_toast(f"已复制「{record.display_name}」的配对码")

    def on_connect_peer(self, record: peer_store.PeerRecord) -> None:
        probe = self._probe_results.get(record.id)
        try:
            url = peer_store.build_remote_control_url(record, probe=probe)
            _, msg = launch_remote_window(url)
            self._show_toast(f"{record.display_name}：{msg}")
        except Exception as exc:
            self._show_toast(f"打开远控窗口失败：{exc}")

    def on_delete_peer(self, record: peer_store.PeerRecord) -> None:
        if not self._confirm_dark(
            "删除远控设备",
            f"确定要从设备列表中移除「{record.display_name}」吗？（不会影响对方电脑）",
            confirm_label="删除",
            danger=True,
        ):
            return
        self.peers.delete_peer(record.id)
        self._probe_results.pop(record.id, None)
        self._render_peer_list()
        self._show_toast(f"已移除 {record.display_name}")

    # ---------- 后台轮询与并发测速（严禁主线程同步网络调用） ----------

    def _schedule_poll(self) -> None:
        if self._quitting or self.root is None:
            return
        if not self._poll_inflight:
            self._poll_inflight = True
            threading.Thread(target=self._poll_host_status_bg, daemon=True).start()
        self.root.after(2500, self._schedule_poll)

    def _poll_host_status_bg(self) -> None:
        try:
            health = self.service.check_health(timeout=0.9)
            if health is not None:
                info = self.service.fetch_info(timeout=1.2)
                code = self.service.build_local_pair_code(info=info)
                self._ui_call(lambda h=health, i=info, c=code: self._apply_host_online(h, i, c))
            else:
                proc_alive = self.service.proc is not None and self.service.proc.poll() is None
                offline_code = self.service.build_local_pair_code(info=None)
                self._ui_call(lambda alive=proc_alive, c=offline_code: self._apply_host_offline(alive, c))
        finally:
            self._poll_inflight = False

    def _apply_host_online(
        self, health: dict[str, Any], info: Optional[dict[str, Any]], code: str
    ) -> None:
        if self._quitting or self.root is None:
            return
        self._last_info = info
        self._host_badge.set_state("服务运行中", "online")
        hostname = str((info or {}).get("hostname") or health.get("hostname") or socket.gethostname())
        self._host_title_var.set(hostname)
        ips = (info or {}).get("ips") or []
        ip_str = ips[0] if ips else "127.0.0.1"
        os_name = (info or {}).get("platform_name") or platform.system()
        self._host_meta_var.set(
            f"{os_name}  ·  LAN {ip_str}:{self.service.http_port}  ·  中继：{self.config_store.relay_summary()}"
        )
        if code:
            self._update_pair_code_ui(code)

    def _apply_host_offline(self, starting: bool, offline_code: str) -> None:
        if self._quitting or self.root is None:
            return
        if starting:
            self._host_badge.set_state("正在启动", "warn")
        else:
            self._host_badge.set_state("未运行", "muted")
        if offline_code and not self._current_pair_code:
            self._update_pair_code_ui(offline_code)

    def probe_all_peers_async(self) -> None:
        if self._probe_inflight:
            return
        peers = self.peers.list_peers()
        if not peers:
            return
        self._probe_inflight = True
        self._show_toast(f"正在并发探测 {len(peers)} 台设备状态…")

        def _work() -> None:
            try:
                results = peer_store.probe_peers_concurrent(peers, timeout=2.0)
                for res in results.values():
                    self._probe_results[res.peer_id] = res
                    self.peers.apply_probe(res)
                online_cnt = sum(1 for r in results.values() if r.online)
                self._ui_call(self._render_peer_list)
                self._ui_call(lambda: self._show_toast(f"测速完成：{online_cnt}/{len(peers)} 台设备在线"))
            finally:
                self._probe_inflight = False

        threading.Thread(target=_work, daemon=True).start()

    # ---------- 系统托盘与窗口生命周期 ----------

    def _setup_tray(self) -> bool:
        if pystray is None:
            return False
        img = _load_or_make_tray_image(self.paths["icon_png"])
        if img is None:
            return False
        try:
            menu = pystray.Menu(
                pystray.MenuItem("打开控制中心", lambda _i, _m: self._ui_call(self.show_window), default=True),
                pystray.MenuItem("复制本机配对码", lambda _i, _m: self._ui_call(self.on_copy_pair_code)),
                pystray.MenuItem("打开网页控制台", lambda _i, _m: self._ui_call(self.on_open_web_console)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("停止服务并退出", lambda _i, _m: self._ui_call(self.quit_app)),
            )
            self._tray_icon = pystray.Icon(APP_ID, img, APP_NAME, menu)
            threading.Thread(target=self._tray_icon.run, name="nn-tray", daemon=True).start()
            return True
        except Exception:
            self._tray_icon = None
            return False

    def _ui_call(self, fn: Callable[[], None]) -> None:
        if not self._quitting:
            self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        if self._quitting or self.root is None:
            return
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                if self._quitting:
                    return
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        if not self._quitting and self.root is not None:
            self.root.after(60, self._drain_ui_queue)

    def show_window(self) -> None:
        if self.root is None or self._quitting:
            return
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.attributes("-topmost", True)
            self.root.after(150, lambda: self.root and self.root.attributes("-topmost", False))
        except Exception:
            pass
        self.root.focus_force()

    def on_close_requested(self) -> None:
        if self._tray_icon is not None:
            if self.root is not None:
                self.root.withdraw()
            return
        if self._confirm_dark(
            f"退出 {APP_NAME}",
            "关闭控制中心将停止由本窗口启动的本机被控服务，确定退出吗？",
            confirm_label="退出",
            danger=True,
        ):
            self.quit_app()

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            if self._tray_icon is not None:
                self._tray_icon.stop()
        except Exception:
            pass
        self.service.shutdown()
        self._single_guard.release()
        if self.root is not None:
            try:
                self.root.unbind_all("<MouseWheel>")
                self.root.unbind_all("<Button-4>")
                self.root.unbind_all("<Button-5>")
            except Exception:
                pass
            try:
                self.root.quit()
                self.root.destroy()
            except Exception:
                pass
            self.root = None

    def run(self) -> int:
        """完整运行入口（若已有实例运行，则前置唤醒对方后直接退出）。"""
        if not self._guard_acquired:
            if not self._single_guard.acquire():
                self._single_guard.notify_existing()
                if self.root is not None:
                    try:
                        self.root.destroy()
                    except Exception:
                        pass
                return 0
            self._guard_acquired = True

        self._single_guard.start_wake_listener(lambda: self._ui_call(self.show_window))
        if self.headless or self.root is None:
            return 0

        has_tray = self._setup_tray()
        self._drain_ui_queue()
        if self.startup and has_tray:
            self.root.withdraw()
        else:
            self.show_window()

        if self.auto_start_server:
            self.root.after(180, self.on_start_service)
        self.root.after(400, self._schedule_poll)
        try:
            self.root.mainloop()
        finally:
            self.quit_app()
        return 0


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="nn 远程跨平台桌面控制中心")
    parser.add_argument("--startup", action="store_true", help="开机自启静默启动到托盘")
    parser.add_argument("--no-auto-start", action="store_true", help="启动窗口时不自动拉起本机被控服务")
    parser.add_argument("--auto-start", action="store_true", help="启动窗口时自动拉起本机被控服务（默认开启）")
    parser.add_argument("--tab", choices=("host", "remote"), default="host", help="默认打开的功能页")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    # 关键：在创建 tk.Tk() 之前先开启 DPI Awareness V2 并持有单实例锁，0 闪窗 0 竞态！
    enable_dpi_awareness()
    args = parse_args(argv)
    paths = resolve_runtime_paths()

    guard = SingleInstanceGuard(paths["lock_file"], paths["wake_file"])
    if not guard.acquire():
        guard.notify_existing()
        return 0

    try:
        app = DesktopApp(
            startup=args.startup,
            auto_start_server=not args.no_auto_start,
            paths=paths,
            headless=False,
            single_guard=guard,
            guard_acquired=True,
        )
        if args.tab == "remote" and app.root is not None:
            app._tabs.select_key("remote", notify=True)
        return app.run()
    except Exception:
        guard.release()
        raise


if __name__ == "__main__":
    raise SystemExit(main())
