"""nn 远程 Windows 启动器 / 托盘助手。

安装包把它放在 nn-remote.exe；它负责：
  * 在后台启动 nn-host-server.exe（无控制台窗口）
  * 显示本机配对码，复制 / 打开配对页 / 打开网页控制台
  * 关闭窗口时缩到托盘，保持远程服务运行
  * 托盘里可以停止服务并退出

不依赖 Qt / WebView2，只用 tkinter + 标准库；pystray 可选。
"""
from __future__ import annotations

import ctypes
import html
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import tkinter as tk
from tkinter import messagebox, ttk

try:
    import pystray
    from PIL import Image
except Exception:  # 打包时缺少可选托盘库也不影响主窗口
    pystray = None
    Image = None


APP_NAME = "nn 远程"
APP_ID = "nn-remote"
VERSION = "1.0.0"

FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[2]
SERVER_EXE = Path(os.environ.get("NN_SERVER_EXE") or (APP_DIR / "nn-host-server" / "nn-host-server.exe"))
WEB_DIR = Path(os.environ.get("NN_WEB_DIR") or (APP_DIR / "web"))

LOCAL_ROOT = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / APP_ID
DATA_DIR = Path(os.environ.get("NN_DATA_DIR") or (LOCAL_ROOT / "data"))
CONFIG_FILE = Path(os.environ.get("NN_CONFIG") or (LOCAL_ROOT / "config.json"))
LOG_DIR = LOCAL_ROOT / "logs"
LOG_FILE = LOG_DIR / "host.log"
ICON_ICO = APP_DIR / "nn-remote.ico"
ICON_PNG = APP_DIR / "nn-remote.png"


def _read_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _http_port() -> int:
    raw = os.environ.get("NN_HTTP_PORT") or _read_config().get("http_port") or 48080
    try:
        return int(raw)
    except Exception:
        return 48080


HTTP_PORT = _http_port()
BASE_URL = f"http://127.0.0.1:{HTTP_PORT}"


def _http_get(path: str, timeout: float = 0.8) -> str:
    with urllib.request.urlopen(BASE_URL + path, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def is_healthy() -> bool:
    try:
        data = json.loads(_http_get("/api/health"))
        return data.get("service") == "nn-host-agent"
    except Exception:
        return False


def read_pair_code() -> str:
    page = _http_get("/pair", timeout=1.2)
    match = re.search(r"<textarea[^>]*>(.*?)</textarea>", page, re.S | re.I)
    if not match:
        return ""
    return html.unescape(match.group(1)).strip()


def _rotate_log() -> None:
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 4 * 1024 * 1024:
            backup = LOG_FILE.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            LOG_FILE.rename(backup)
    except OSError:
        pass


class Launcher:
    def __init__(self, startup: bool = False):
        self.startup = startup
        self.server_proc: subprocess.Popen | None = None
        self.log_handle = None
        self.tray_icon = None
        self.ui_queue: queue.Queue = queue.Queue()
        self._quitting = False
        self._last_error = ""
        self._mutex = None
        self._single_instance = self._claim_single_instance()

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} {VERSION}")
        self.root.geometry("680x500")
        self.root.minsize(560, 420)
        self._center_window()
        try:
            if ICON_ICO.exists():
                self.root.iconbitmap(default=str(ICON_ICO))
        except Exception:
            pass

        self._build_ui()
        if self._single_instance:
            self._setup_tray()
            self._drain_ui_queue()
            self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
            if self.startup:
                self.root.withdraw()
            self.ensure_server_async()

    # ---------- window / layout ----------

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w, h = 680, 500
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2)}")

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 20, "bold"))
        style.configure("Subtle.TLabel", foreground="#6b7280", font=("Microsoft YaHei UI", 9))
        style.configure("Accent.TButton", font=("Microsoft YaHei UI", 10, "bold"))

        outer = ttk.Frame(self.root, padding=(24, 20, 24, 16))
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        if ICON_PNG.exists():
            try:
                image = tk.PhotoImage(file=str(ICON_PNG)).subsample(2)
                self._logo = image
                ttk.Label(header, image=image).pack(side="left", padx=(0, 14))
            except Exception:
                pass
        head_text = ttk.Frame(header)
        head_text.pack(side="left", fill="x", expand=True)
        ttk.Label(head_text, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(head_text, text="Windows 被控端 · 手机扫码/粘贴配对码即可连接", style="Subtle.TLabel").pack(anchor="w", pady=(4, 0))

        status_row = ttk.Frame(outer)
        status_row.pack(fill="x", pady=(18, 8))
        self.status_dot = tk.Label(status_row, text="●", fg="#9ca3af", font=("Microsoft YaHei UI", 12))
        self.status_dot.pack(side="left")
        self.status_var = tk.StringVar(value="正在启动服务…")
        ttk.Label(status_row, textvariable=self.status_var, font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(6, 0))

        code_box = ttk.LabelFrame(outer, text=" 手机配对码 ", padding=(12, 10))
        code_box.pack(fill="both", expand=True, pady=(6, 12))
        self.code_text = tk.Text(
            code_box, height=4, wrap="char", font=("Consolas", 9),
            relief="flat", bg="#f8fafc", fg="#111827", padx=10, pady=8,
            highlightthickness=1, highlightbackground="#e5e7eb",
        )
        self.code_text.pack(fill="both", expand=True)
        self.code_text.insert("1.0", "服务启动后，这里会显示 nn1: 开头的配对码。")
        self.code_text.configure(state="disabled")

        hint = ttk.Label(
            outer,
            text="配对码包含访问令牌，等同于这台电脑的控制密码，请勿发给不信任的人。",
            style="Subtle.TLabel",
        )
        hint.pack(anchor="w", pady=(0, 12))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="复制配对码", style="Accent.TButton", command=self.copy_code).pack(side="left")
        ttk.Button(buttons, text="打开配对页面", command=self.open_pair_page).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="刷新", command=self.ensure_server_async).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="查看日志", command=self.open_log).pack(side="right")
        ttk.Button(buttons, text="停止服务", command=self.stop_service).pack(side="right", padx=(0, 8))

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(16, 0))
        self.info_var = tk.StringVar(value=f"端口 {HTTP_PORT} · 数据目录 {LOCAL_ROOT}")
        ttk.Label(footer, textvariable=self.info_var, style="Subtle.TLabel").pack(side="left")
        ttk.Button(footer, text="打开网页控制台", command=self.open_web_console).pack(side="right")

    # ---------- single instance ----------

    def _claim_single_instance(self) -> bool:
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            self._mutex = kernel32.CreateMutexW(None, False, "Local\\nn-remote-launcher")
            already = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
            return not already
        except Exception:
            return True

    # ---------- server ----------

    def ensure_server_async(self) -> None:
        if is_healthy():
            self._set_status("服务运行中", "#16a34a")
            self._refresh_pair_async()
            return
        if self.server_proc is not None and self.server_proc.poll() is None:
            self._set_status("正在启动服务…", "#d97706")
            self._wait_ready(time.monotonic() + 35.0)
            return
        if not SERVER_EXE.exists():
            self._set_status("找不到 nn-host-server.exe", "#dc2626")
            self._set_code(f"安装不完整：{SERVER_EXE}")
            return
        self._set_status("正在启动服务…", "#d97706")
        self.root.after(200, self._start_server)

    def _start_server(self) -> None:
        try:
            if is_healthy():
                self._set_status("服务运行中", "#16a34a")
                self._refresh_pair_async()
                return
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            _rotate_log()
            self.log_handle = open(LOG_FILE, "ab", buffering=0)
            env = os.environ.copy()
            env["NN_DATA_DIR"] = str(DATA_DIR)
            env["NN_WEB_DIR"] = str(WEB_DIR)
            env["NN_CONFIG"] = str(CONFIG_FILE)
            env["PYTHONUTF8"] = "1"
            env["PYTHONUNBUFFERED"] = "1"
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
                flags |= subprocess.CREATE_NEW_PROCESS_GROUP
            self.server_proc = subprocess.Popen(
                [str(SERVER_EXE)],
                cwd=str(APP_DIR),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
                creationflags=flags,
                close_fds=True,
            )
            self._wait_ready(time.monotonic() + 35.0)
        except Exception as e:
            self._last_error = str(e)
            if self.log_handle is not None:
                try:
                    self.log_handle.close()
                except Exception:
                    pass
                self.log_handle = None
            self._set_status("启动失败", "#dc2626")
            self._set_code(f"启动失败：{e}\n\n日志：{LOG_FILE}")

    def _wait_ready(self, deadline: float) -> None:
        if is_healthy():
            self._set_status("服务运行中", "#16a34a")
            self._refresh_pair_async()
            return
        proc = self.server_proc
        if proc is not None and proc.poll() is not None:
            self._set_status("服务已退出", "#dc2626")
            self._set_code(self._log_tail())
            return
        if time.monotonic() >= deadline:
            self._set_status("启动超时", "#dc2626")
            self._set_code(self._log_tail())
            return
        self.root.after(500, lambda: self._wait_ready(deadline))

    def _refresh_pair_async(self) -> None:
        def work():
            try:
                code = read_pair_code()
                self.ui_queue.put(lambda c=code: self._set_code(c or "暂时无法读取配对码，请查看日志。"))
            except Exception as e:
                msg = f"读取配对码失败：{e}\n\n{self._log_tail()}"
                self.ui_queue.put(lambda m=msg: self._set_code(m))
        threading.Thread(target=work, daemon=True).start()

    def _log_tail(self, lines: int = 18) -> str:
        try:
            content = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(content[-lines:]) or "（暂无日志）"
        except Exception:
            return "（暂无日志）"

    def _stop_server(self) -> None:
        proc = self.server_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        else:
            try:
                subprocess.run(
                    ["taskkill", "/IM", "nn-host-server.exe", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=5,
                )
            except Exception:
                pass
        self.server_proc = None
        if self.log_handle is not None:
            try:
                self.log_handle.close()
            except Exception:
                pass
            self.log_handle = None

    # ---------- UI helpers ----------

    def _set_status(self, text: str, color: str) -> None:
        self.status_var.set(text)
        self.status_dot.configure(fg=color)

    def _set_code(self, text: str) -> None:
        self.code_text.configure(state="normal")
        self.code_text.delete("1.0", "end")
        self.code_text.insert("1.0", text)
        self.code_text.configure(state="disabled")

    def copy_code(self) -> None:
        code = self.code_text.get("1.0", "end-1c").strip()
        if not code.startswith("nn1:"):
            messagebox.showinfo(APP_NAME, "还没有可复制的配对码，等服务启动后再试。", parent=self.root)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        self.root.update()
        self._set_status("配对码已复制", "#2563eb")

    def open_pair_page(self) -> None:
        webbrowser.open(BASE_URL + "/pair")

    def open_web_console(self) -> None:
        webbrowser.open(BASE_URL + "/nn/")

    def open_log(self) -> None:
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            os.startfile(str(LOG_FILE))
        except Exception:
            messagebox.showinfo(APP_NAME, f"日志文件：\n{LOG_FILE}", parent=self.root)

    def stop_service(self) -> None:
        if not messagebox.askyesno(APP_NAME, "停止服务后，手机将无法连接这台电脑。确定停止吗？", parent=self.root):
            return
        self._set_status("正在停止服务…", "#d97706")
        self._stop_server()
        self._set_status("服务已停止", "#6b7280")

    # ---------- tray ----------

    def _setup_tray(self) -> bool:
        if pystray is None or Image is None or not ICON_PNG.exists():
            return False
        try:
            image = Image.open(ICON_PNG)
            menu = pystray.Menu(
                pystray.MenuItem("打开配对窗口", lambda icon, item: self._ui_call(self.show_window), default=True),
                pystray.MenuItem("打开配对页面", lambda icon, item: self._ui_call(self.open_pair_page)),
                pystray.MenuItem("打开网页控制台", lambda icon, item: self._ui_call(self.open_web_console)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("停止服务并退出", lambda icon, item: self._ui_call(self.quit_app)),
            )
            self.tray_icon = pystray.Icon(APP_ID, image, APP_NAME, menu)
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
            return True
        except Exception:
            self.tray_icon = None
            return False

    def _ui_call(self, fn) -> None:
        self.ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        try:
            while True:
                fn = self.ui_queue.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        self.root.after(80, self._drain_ui_queue)

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_to_tray(self) -> None:
        if self.tray_icon is not None:
            self.root.withdraw()
            return
        if messagebox.askyesno(APP_NAME, "关闭窗口将停止远程服务，确定退出吗？", parent=self.root):
            self.quit_app()
        else:
            self.root.deiconify()

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            if self.tray_icon is not None:
                self.tray_icon.stop()
        except Exception:
            pass
        self._stop_server()
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        if not self._single_instance:
            if not self.startup:
                webbrowser.open(BASE_URL + "/pair")
            try:
                self.root.destroy()
            except Exception:
                pass
            return
        if self.startup and self.tray_icon is None:
            # 没有托盘库时不要静默躲起来，至少让用户看到窗口。
            self.root.deiconify()
        self.root.mainloop()


def main() -> None:
    startup = "--startup" in sys.argv
    app = Launcher(startup=startup)
    app.run()


if __name__ == "__main__":
    main()
