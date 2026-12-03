import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
HOST_DIR = REPO_ROOT / "host"
if str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))


class TestHostPathsAndFileManager(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Requires Windows user32")
    def test_win_display_backup_file_uses_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "custom_data"
            with mock.patch.dict(os.environ, {"NN_DATA_DIR": str(data_dir)}):
                import nn_config
                importlib.reload(nn_config)
                import win_display
                importlib.reload(win_display)

                expected = data_dir / "display_backup.json"
                self.assertEqual(Path(win_display.BACKUP_FILE), expected)

                sample = [{"device_name": r"\\.\DISPLAY1", "width": 1920, "height": 1080, "fps": 60}]
                win_display._save_backup(sample)
                self.assertTrue(expected.exists())
                saved = json.loads(expected.read_text(encoding="utf-8"))
                self.assertEqual(saved[r"\\.\DISPLAY1"]["width"], 1920)

    def test_shortcuts_match_allowed_roots_and_resolve(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upload_dir = tmp_path / "uploads"
            extra_dir = tmp_path / "shared"
            missing_dir = tmp_path / "does_not_exist"
            upload_dir.mkdir()
            extra_dir.mkdir()

            cfg_file = tmp_path / "config.json"
            cfg_file.write_text(
                json.dumps({
                    "data_dir": str(tmp_path / "data"),
                    "upload_dir": str(upload_dir),
                    "file_roots": [str(extra_dir), str(missing_dir)],
                }),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"NN_CONFIG": str(cfg_file)}):
                import nn_config
                importlib.reload(nn_config)
                import file_manager
                importlib.reload(file_manager)

                listing = file_manager.list_directory(None)
                shortcuts = listing["shortcuts"]
                self.assertTrue(shortcuts)
                paths = [sc["path"] for sc in shortcuts]
                self.assertIn(str(upload_dir.resolve()), paths)
                self.assertIn(str(extra_dir.resolve()), paths)
                self.assertNotIn(str(missing_dir.resolve()), paths)
                self.assertNotIn(r"E:\桌面", paths)

                for sc in shortcuts:
                    resolved = file_manager.safe_resolve(sc["path"])
                    self.assertTrue(resolved.exists() and resolved.is_dir())

    def test_safe_upload_target_sanitizes_filenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upload_dir = tmp_path / "uploads"
            upload_dir.mkdir()
            cfg_file = tmp_path / "config.json"
            cfg_file.write_text(
                json.dumps({"data_dir": str(tmp_path / "data"), "upload_dir": str(upload_dir)}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"NN_CONFIG": str(cfg_file)}):
                import nn_config
                importlib.reload(nn_config)
                import file_manager
                importlib.reload(file_manager)

                target, name = file_manager.safe_upload_target(upload_dir, "hello.txt")
                self.assertEqual(name, "hello.txt")
                self.assertEqual(target, (upload_dir / "hello.txt").resolve())

                target, name = file_manager.safe_upload_target(upload_dir, "../../evil.txt")
                self.assertEqual(name, "evil.txt")
                self.assertEqual(target.parent, upload_dir.resolve())

                target, name = file_manager.safe_upload_target(upload_dir, r"C:\Windows\win.ini")
                self.assertEqual(name, "win.ini")
                self.assertEqual(target.parent, upload_dir.resolve())

                for bad in ("", ".", "..", "...", "C:foo", "   "):
                    target, name = file_manager.safe_upload_target(upload_dir, bad)
                    self.assertTrue(name.startswith("upload_"), f"Expected fallback name for {bad!r}, got {name!r}")
                    self.assertEqual(target.parent, upload_dir.resolve())


if __name__ == "__main__":
    unittest.main()
