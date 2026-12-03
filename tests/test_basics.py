"""基础回归测试：文件管理、显示备份路径、安卓键码、键盘布局、中继请求体上限。

这些测试只覆盖不依赖 GPU / Android 运行时的纯逻辑，方便在 Windows 与 Linux 主机端快速回归，
且严格使用临时目录，绝不污染真实用户桌面。
"""
from __future__ import annotations

import asyncio
import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "host"))
sys.path.insert(0, str(REPO / "relay"))

import keymap  # noqa: E402
import linux_display  # noqa: E402
import nn_config  # noqa: E402
import relay_server  # noqa: E402

if sys.platform == "win32":
    import win_display  # noqa: E402
    import win_input  # noqa: E402
else:
    win_display = None  # type: ignore[assignment]
    win_input = None  # type: ignore[assignment]

from scripts import gen_keyboards  # noqa: E402


class FileManagerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self.upload_dir = tmp_path / "nn_uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = tmp_path / "data"
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "NN_CONFIG": str(tmp_path / "missing_config.json"),
                "NN_DATA_DIR": str(self.data_dir),
                "NN_UPLOAD_DIR": str(self.upload_dir),
            },
            clear=False,
        )
        self._env_patch.start()
        importlib.reload(nn_config)
        import file_manager as fm
        self.fm = importlib.reload(fm)

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_every_shortcut_is_inside_allowed_roots(self):
        data = self.fm.list_directory()
        shortcuts = data.get("shortcuts") or []
        self.assertTrue(shortcuts, "文件管理首页至少应有一个快捷入口")
        for shortcut in shortcuts:
            with self.subTest(shortcut=shortcut.get("name")):
                # 快捷方式必须能被 safe_resolve 接受，否则 Android/网页点击后就是 403。
                self.fm.safe_resolve(shortcut["path"])

    def test_parent_of_allowed_root_is_not_leaked(self):
        data = self.fm.list_directory(str(self.fm.UPLOAD_DIR))
        parent = data.get("parent") or ""
        if parent:
            # 如果返回了 parent，它也必须位于允许范围内，避免 UI 点上去 403。
            self.fm.safe_resolve(parent)

    def test_filesystem_roots_are_still_rejected(self):
        roots = ("C:\\", "D:\\", "E:\\") if sys.platform == "win32" else ("/", "/etc", "/root")
        for path in roots:
            with self.subTest(path=path):
                with self.assertRaises(PermissionError):
                    self.fm.safe_resolve(path)


class DisplayBackupTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "win_display relies on Win32 DLLs")
    def test_backup_file_lives_in_configured_data_dir(self):
        importlib.reload(nn_config)
        importlib.reload(win_display)
        backup = Path(win_display.BACKUP_FILE).resolve()
        self.assertEqual(backup.parent, Path(nn_config.DATA_DIR).resolve())

    def test_linux_display_backup_file_lives_in_configured_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            with mock.patch.dict(os.environ, {"NN_DATA_DIR": str(data_dir)}):
                importlib.reload(nn_config)
                importlib.reload(linux_display)
                backup = Path(linux_display.BACKUP_FILE).resolve()
                self.assertEqual(backup.parent, data_dir.resolve())


class AndroidKeycodeTests(unittest.TestCase):
    def test_special_and_numpad_keycodes_are_mapped(self):
        expected = {
            116: 0x91,  # SCROLL_LOCK
            120: 0x2C,  # SYSRQ / PrintScreen
            121: 0x13,  # BREAK / Pause
            143: 0x90,  # NUM_LOCK
            144: 0x60,  # NUMPAD_0
            145: 0x61,
            146: 0x62,
            147: 0x63,
            148: 0x64,
            149: 0x65,
            150: 0x66,
            151: 0x67,
            152: 0x68,
            153: 0x69,
            154: 0x6F,  # NUMPAD_DIVIDE
            155: 0x6A,  # NUMPAD_MULTIPLY
            156: 0x6D,  # NUMPAD_SUBTRACT
            157: 0x6B,  # NUMPAD_ADD
            158: 0x6E,  # NUMPAD_DOT
            160: 0x0D,  # NUMPAD_ENTER
        }
        for android_code, vk in expected.items():
            with self.subTest(android_code=android_code):
                self.assertEqual(keymap.resolve_vk(android_code), vk)
                if win_input is not None:
                    self.assertEqual(win_input.resolve_vk(android_code), vk)


class KeyboardLayoutTests(unittest.TestCase):
    def test_symbol_keys_declare_force_shift(self):
        symbol_keys = [
            item
            for row in gen_keyboards.symbol["keyRowList"]
            for item in row["keyItemList"]
            if item.get("displayName") in ("!", "@", "#", "$", "%", "^", "&", "*", "(", ")")
        ]
        self.assertTrue(symbol_keys)
        for item in symbol_keys:
            with self.subTest(display=item.get("displayName")):
                self.assertTrue(item.get("forceShift"), "符号面板的 shifted 字符必须带 forceShift")


class RelayBodyLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_oversized_body_is_rejected_before_reading(self):
        reader = asyncio.StreamReader()
        reader.feed_data(
            b"POST /nn/api/files/upload HTTP/1.1\r\n"
            b"Content-Length: 999999999\r\n\r\n"
        )
        reader.feed_eof()
        # 中继在解析到超限 Content-Length 后直接拒绝，不会进入 body 读取循环。
        msg = await relay_server.read_http_message(reader, timeout_s=1.0)
        self.assertIsNone(msg)


if __name__ == "__main__":
    unittest.main()
