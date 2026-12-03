"""scripts/start_host.ps1 自动化回归测试（使用真实 Windows PowerShell 5.1 + mock python.bat）。

覆盖 Issue #10 与全部核心开关：
  - python -m venv 创建失败立即中止，不拉起 server.py
  - pip install --upgrade pip 失败立即中止、不写哈希、重跑自动重试
  - pip install -r host/requirements.txt 失败立即中止、不写哈希、重跑自动重试
  - 全部依赖成功后写入 .venv/.requirements.sha256，二次运行直接跳过安装
  - host/requirements.txt 变更后自动重装并更新哈希
  - -Desktop 开关拉起 desktop/nn_desktop.py
  - -Status / -Pair 对本地 HTTP 接口实测
  - -Stop 防 PID 复用误杀并清理 host.pid
"""
from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_SRC = REPO_ROOT / "scripts" / "start_host.ps1"

# Mock python.bat：根据命令行参数与环境变量模拟 venv / pip / server.py / nn_desktop.py
# 注意：使用 goto 标签避免 Windows cmd.exe 嵌套 if (...) 块内 exit /b 返回码异常。
MOCK_PYTHON_BAT = r"""@echo off
echo CALL: %*>>"%MOCK_LOG%"

if /i "%~1"=="-m" if /i "%~2"=="venv" goto :do_venv
if /i "%~1"=="-m" if /i "%~2"=="pip" if /i "%~3"=="install" if /i "%~4"=="--upgrade" goto :do_pip_upgrade
if /i "%~1"=="-m" if /i "%~2"=="pip" if /i "%~3"=="install" if /i "%~4"=="-r" goto :do_pip_req
if /i "%~1"=="server.py" goto :do_server

echo %~1 | findstr /i "nn_desktop.py" >nul
if not errorlevel 1 goto :do_desktop
exit /b 0

:do_venv
if "%MOCK_FAIL_VENV%"=="1" (
    echo [mock-python] venv failed>&2
    exit /b 17
)
if not exist "%~3\Scripts" mkdir "%~3\Scripts"
copy /Y "%~f0" "%~3\Scripts\python.bat" >nul
exit /b 0

:do_pip_upgrade
if "%MOCK_FAIL_PIP_UPGRADE%"=="1" (
    echo [mock-python] pip upgrade failed>&2
    exit /b 23
)
echo [mock-python] pip upgraded
exit /b 0

:do_pip_req
if "%MOCK_FAIL_PIP_INSTALL%"=="1" (
    echo [mock-python] pip requirements install failed>&2
    exit /b 29
)
echo [mock-python] requirements installed
exit /b 0

:do_server
echo SERVER_STARTED>>"%MOCK_LOG%"
echo [mock-python] server.py started
exit /b 0

:do_desktop
echo DESKTOP_STARTED %*>>"%MOCK_LOG%"
echo [mock-python] desktop started
exit /b 0
"""


@unittest.skipUnless(sys.platform == "win32", "start_host.ps1 仅在 Windows PowerShell 下运行")
class StartHostPs1Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "host" / "data").mkdir(parents=True)
        (self.root / "desktop").mkdir(parents=True)
        (self.root / "mockbin").mkdir(parents=True)

        self.script_path = self.root / "scripts" / "start_host.ps1"
        shutil.copy2(SCRIPT_SRC, self.script_path)

        self.req_file = self.root / "host" / "requirements.txt"
        self.req_file.write_text("fastapi>=0.110\nuvicorn>=0.29\n", encoding="utf-8")
        (self.root / "host" / "server.py").write_text("print('stub')\n", encoding="utf-8")
        (self.root / "desktop" / "nn_desktop.py").write_text("print('desktop stub')\n", encoding="utf-8")

        self.mock_py = self.root / "mockbin" / "python.bat"
        self.mock_py.write_text(MOCK_PYTHON_BAT, encoding="ascii")
        self.mock_log = self.root / "mock_calls.log"
        self.stamp_file = self.root / ".venv" / ".requirements.sha256"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run_ps1(
        self, extra_args: list[str] | None = None, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["MOCK_LOG"] = str(self.mock_log)
        env["NN_PYTHON"] = str(self.mock_py)
        env["PATH"] = str(self.root / "mockbin") + os.pathsep + env.get("PATH", "")
        for k in ("MOCK_FAIL_VENV", "MOCK_FAIL_PIP_UPGRADE", "MOCK_FAIL_PIP_INSTALL", "NN_HTTP_PORT", "NN_DATA_DIR"):
            env.pop(k, None)
        if extra_env:
            env.update(extra_env)

        ps_exe = shutil.which("powershell.exe") or "powershell.exe"
        cmd = [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.script_path)]
        if extra_args:
            cmd.extend(extra_args)
        return subprocess.run(
            cmd,
            cwd=str(self.root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )

    def _read_log(self) -> str:
        return self.mock_log.read_text(encoding="utf-8", errors="replace") if self.mock_log.exists() else ""

    def _sha256_req(self) -> str:
        return hashlib.sha256(self.req_file.read_bytes()).hexdigest().lower()

    def test_venv_creation_failure_aborts_without_starting_server(self) -> None:
        res = self._run_ps1(extra_env={"MOCK_FAIL_VENV": "1"})
        self.assertNotEqual(res.returncode, 0, f"预期非零退出，实际 stdout={res.stdout} stderr={res.stderr}")
        self.assertEqual(res.returncode, 17)
        self.assertFalse(self.stamp_file.exists(), "venv 失败不得写入哈希文件")
        log = self._read_log()
        self.assertNotIn("SERVER_STARTED", log, "venv 创建失败后绝不能启动 server.py")
        self.assertIn("失败", res.stderr + res.stdout)

    def test_pip_upgrade_failure_aborts_and_retries_on_rerun(self) -> None:
        # 第一次：pip --upgrade 失败
        res1 = self._run_ps1(extra_env={"MOCK_FAIL_PIP_UPGRADE": "1"})
        self.assertEqual(res1.returncode, 23, f"stderr={res1.stderr}")
        self.assertFalse(self.stamp_file.exists(), "pip 升级失败不得写入哈希文件")
        self.assertNotIn("SERVER_STARTED", self._read_log(), "pip 升级失败绝不能启动 server.py")

        # 第二次：无需删除 .venv 直接重跑，应自动重试安装并拉起 server.py
        self.mock_log.unlink(missing_ok=True)
        res2 = self._run_ps1()
        self.assertEqual(res2.returncode, 0, f"重跑应成功：stdout={res2.stdout} stderr={res2.stderr}")
        log2 = self._read_log()
        self.assertIn("--upgrade pip", log2)
        self.assertIn("requirements.txt", log2)
        self.assertIn("SERVER_STARTED", log2)
        self.assertTrue(self.stamp_file.exists())
        self.assertEqual(self.stamp_file.read_text(encoding="utf-8").strip(), self._sha256_req())

    def test_pip_requirements_install_failure_aborts_and_retries_on_rerun(self) -> None:
        # 第一次：pip install -r 失败
        res1 = self._run_ps1(extra_env={"MOCK_FAIL_PIP_INSTALL": "1"})
        self.assertEqual(res1.returncode, 29, f"stderr={res1.stderr}")
        self.assertFalse(self.stamp_file.exists(), "依赖安装失败不得写入哈希文件")
        self.assertNotIn("SERVER_STARTED", self._read_log(), "依赖安装失败绝不能启动 server.py")

        # 第二次：直接重跑（不删 .venv）应自动重装并成功
        self.mock_log.unlink(missing_ok=True)
        res2 = self._run_ps1()
        self.assertEqual(res2.returncode, 0, f"stderr={res2.stderr}")
        log2 = self._read_log()
        self.assertIn("-r", log2)
        self.assertIn("SERVER_STARTED", log2)
        self.assertEqual(self.stamp_file.read_text(encoding="utf-8").strip(), self._sha256_req())

    def test_skips_install_when_hash_matches_and_reinstalls_on_change(self) -> None:
        # 首次完整安装
        res1 = self._run_ps1()
        self.assertEqual(res1.returncode, 0, f"stderr={res1.stderr}")
        hash1 = self._sha256_req()
        self.assertEqual(self.stamp_file.read_text(encoding="utf-8").strip(), hash1)

        # 二次运行：哈希匹配，应完全跳过 pip 安装直接启动 server.py
        self.mock_log.unlink(missing_ok=True)
        res2 = self._run_ps1()
        self.assertEqual(res2.returncode, 0, f"stderr={res2.stderr}")
        log2 = self._read_log()
        self.assertNotIn("-m pip", log2, f"哈希匹配时应跳过 pip 安装，实际日志：\n{log2}")
        self.assertIn("SERVER_STARTED", log2)

        # 修改 host/requirements.txt：哈希变化，必须自动重装并更新哈希
        self.req_file.write_text("fastapi>=0.115\nuvicorn>=0.30\nPillow>=10\n", encoding="utf-8")
        hash2 = self._sha256_req()
        self.assertNotEqual(hash1, hash2)
        self.mock_log.unlink(missing_ok=True)

        res3 = self._run_ps1()
        self.assertEqual(res3.returncode, 0, f"stderr={res3.stderr}")
        log3 = self._read_log()
        self.assertIn("--upgrade pip", log3)
        self.assertIn("requirements.txt", log3)
        self.assertIn("SERVER_STARTED", log3)
        self.assertEqual(self.stamp_file.read_text(encoding="utf-8").strip(), hash2)

    def test_desktop_switch_launches_desktop_center(self) -> None:
        res = self._run_ps1(extra_args=["-Desktop"])
        self.assertEqual(res.returncode, 0, f"stderr={res.stderr}")
        log = self._read_log()
        self.assertIn("DESKTOP_STARTED", log)
        self.assertIn("--auto-start", log)

    def test_status_and_pair_switches_against_local_http_server(self) -> None:
        sample_code = "nn1:eyJ2IjoxLCJuYW1lIjoiVEVTVCIsInRva2VuIjoibm5fdGVzdF90b2tlbiJ9"

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api/health":
                    body = json.dumps({"ok": True, "service": "nn-host-agent", "hostname": "MOCK-PC"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/pair":
                    body = f"<html><body><textarea>{sample_code}</textarea></body></html>".encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, _fmt, *_args):
                return

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            st = self._run_ps1(extra_args=["-Status", "-Port", str(port)])
            self.assertEqual(st.returncode, 0, f"stdout={st.stdout} stderr={st.stderr}")
            self.assertIn("运行中", st.stdout)
            self.assertIn("MOCK-PC", st.stdout)

            pr = self._run_ps1(extra_args=["-Pair", "-Port", str(port)])
            self.assertEqual(pr.returncode, 0, f"stdout={pr.stdout} stderr={pr.stderr}")
            self.assertIn(sample_code, pr.stdout)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_stop_switch_does_not_kill_unrelated_pid_and_cleans_pid_file(self) -> None:
        # 写入当前 unittest 进程自身 PID 模拟 PID 复用：-Stop 必须识别出它不是 server.py 且不误杀
        pid_file = self.root / "host" / "data" / "host.pid"
        pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        res = self._run_ps1(extra_args=["-Stop"])
        self.assertEqual(res.returncode, 0, f"stdout={res.stdout} stderr={res.stderr}")
        self.assertFalse(pid_file.exists(), "执行 -Stop 后必须清理 host.pid")


if __name__ == "__main__":
    unittest.main()
