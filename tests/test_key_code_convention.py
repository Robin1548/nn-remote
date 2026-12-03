"""锁定 `key` 控制消息的键码约定（见 docs/architecture.md「key 消息的键码约定」）。

整数 = Android KeyEvent 键码；"0x.." 字符串 = Windows 虚拟键值；其余为键名。
各客户端（安卓、网页、开鸿）以及 Windows/Linux/开鸿被控端都依赖这条约定，改动 resolve_vk 前请先看文档。
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

import keymap  # noqa: E402
import linux_input  # noqa: E402

if sys.platform == "win32":
    import win_input  # noqa: E402
else:
    win_input = None  # type: ignore[assignment]

VK_RETURN = 0x0D
VK_A = 0x41
VK_B = 0x42


class KeyCodeConventionTests(unittest.TestCase):
    def _resolvers(self):
        resolvers = [keymap.resolve_vk, linux_input.resolve_vk]
        if win_input is not None:
            resolvers.insert(0, win_input.resolve_vk)
        return resolvers

    def test_integer_is_android_keycode(self):
        for fn in self._resolvers():
            self.assertEqual(fn(66), VK_RETURN)  # KEYCODE_ENTER
            self.assertEqual(fn(29), VK_A)       # KEYCODE_A
            self.assertEqual(fn("66"), VK_RETURN)

    def test_hex_string_is_windows_vk(self):
        for fn in self._resolvers():
            self.assertEqual(fn("0x42"), VK_B)
            self.assertEqual(fn("0X0D"), VK_RETURN)
            self.assertIsNone(fn("0xZZZZ"))

    def test_integer_vk_is_not_a_windows_vk(self):
        # 非 Android 客户端若误发整数 VK_B（0x42 = 66），会被当成 Android Enter。
        for fn in self._resolvers():
            self.assertNotEqual(fn(VK_B), VK_B)
            self.assertEqual(fn(VK_B), VK_RETURN)

    def test_key_names(self):
        for fn in self._resolvers():
            self.assertEqual(fn("ENTER"), VK_RETURN)
            self.assertEqual(fn("vk_return"), VK_RETURN)
            self.assertEqual(fn("a"), VK_A)
            self.assertEqual(fn("F5"), 0x74)
            self.assertIsNone(fn("not-a-key"))
            self.assertIsNone(fn(True))


if __name__ == "__main__":
    unittest.main()
