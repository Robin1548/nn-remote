"""锁定 `key` 控制消息的键码约定（见 docs/architecture.md「key 消息的键码约定」）。

整数 = Android KeyEvent 键码；"0x.." 字符串 = Windows 虚拟键值；其余为键名。
各客户端（安卓、网页、开鸿）以及开鸿被控端都依赖这条约定，改动 resolve_vk 前请先看文档。
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

VK_RETURN = 0x0D
VK_A = 0x41
VK_B = 0x42


@unittest.skipUnless(sys.platform == "win32", "Requires Windows user32")
class KeyCodeConventionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import win_input

        cls.win_input = win_input

    def test_integer_is_android_keycode(self):
        self.assertEqual(self.win_input.resolve_vk(66), VK_RETURN)  # KEYCODE_ENTER
        self.assertEqual(self.win_input.resolve_vk(29), VK_A)       # KEYCODE_A
        self.assertEqual(self.win_input.resolve_vk("66"), VK_RETURN)

    def test_hex_string_is_windows_vk(self):
        self.assertEqual(self.win_input.resolve_vk("0x42"), VK_B)
        self.assertEqual(self.win_input.resolve_vk("0X0D"), VK_RETURN)

    def test_integer_vk_is_not_a_windows_vk(self):
        # 非 Android 客户端若误发整数 VK_B（0x42 = 66），会被当成 Android Enter。
        self.assertNotEqual(self.win_input.resolve_vk(VK_B), VK_B)
        self.assertEqual(self.win_input.resolve_vk(VK_B), VK_RETURN)

    def test_key_names(self):
        self.assertEqual(self.win_input.resolve_vk("ENTER"), VK_RETURN)
        self.assertEqual(self.win_input.resolve_vk("vk_return"), VK_RETURN)
        self.assertEqual(self.win_input.resolve_vk("a"), VK_A)
        self.assertEqual(self.win_input.resolve_vk("F5"), 0x74)
        self.assertIsNone(self.win_input.resolve_vk("not-a-key"))


if __name__ == "__main__":
    unittest.main()
