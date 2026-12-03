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
    @unittest.skipUnless(sys.platform == "win32", "win_display uses Win32 DLLs")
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

    def test_linux_display_backup_file_uses_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "linux_data"
            with mock.patch.dict(os.environ, {"NN_DATA_DIR": str(data_dir)}):
                import nn_config
                importlib.reload(nn_config)
                import linux_display
                importlib.reload(linux_display)

                expected = data_dir / "display_backup.json"
                self.assertEqual(Path(linux_display.BACKUP_FILE), expected)

                sample = [{"device_name": "DP-1", "width": 2560, "height": 1440, "fps": 144}]
                linux_display._save_backup(sample)
                self.assertTrue(expected.exists())
                saved = json.loads(expected.read_text(encoding="utf-8"))
                self.assertEqual(saved["DP-1"]["width"], 2560)

    def test_import_file_manager_does_not_create_upload_dir_eagerly(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pending_upload = tmp_path / "never_created_on_import" / "nn快传"
            with mock.patch.dict(
                os.environ,
                {
                    "NN_CONFIG": str(tmp_path / "missing.json"),
                    "NN_DATA_DIR": str(tmp_path / "data"),
                    "NN_UPLOAD_DIR": str(pending_upload),
                },
            ):
                import nn_config
                importlib.reload(nn_config)
                import file_manager
                importlib.reload(file_manager)

                self.assertEqual(file_manager.UPLOAD_DIR, pending_upload)
                self.assertFalse(pending_upload.exists(), "import file_manager 不得自动创建目录")

                # 仅在显式调用 ensure_upload_dir() 时才创建
                file_manager.ensure_upload_dir()
                self.assertTrue(pending_upload.is_dir())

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
            with mock.patch.dict(
                os.environ,
                {"NN_CONFIG": str(cfg_file), "NN_UPLOAD_DIR": ""},
            ):
                import nn_config
                importlib.reload(nn_config)
                import file_manager
                importlib.reload(file_manager)

                listing = file_manager.list_directory(None)
                shortcuts = listing["shortcuts"]
                self.assertTrue(shortcuts)
                paths = [sc["path"] for sc in shortcuts]
                self.assertIn(os.path.realpath(str(upload_dir)), paths)
                self.assertIn(os.path.realpath(str(extra_dir)), paths)
                self.assertNotIn(os.path.realpath(str(missing_dir)), paths)
                self.assertNotIn(r"E:\桌面", paths)

                for sc in shortcuts:
                    resolved = file_manager.safe_resolve(sc["path"])
                    self.assertTrue(resolved.exists() and resolved.is_dir())

    def test_safe_upload_target_sanitizes_filenames_and_reserved_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upload_dir = tmp_path / "uploads"
            upload_dir.mkdir()
            cfg_file = tmp_path / "config.json"
            cfg_file.write_text(
                json.dumps({"data_dir": str(tmp_path / "data"), "upload_dir": str(upload_dir)}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"NN_CONFIG": str(cfg_file), "NN_UPLOAD_DIR": ""}):
                import nn_config
                importlib.reload(nn_config)
                import file_manager
                importlib.reload(file_manager)

                target, name = file_manager.safe_upload_target(upload_dir, "hello.txt")
                self.assertEqual(name, "hello.txt")
                self.assertEqual(target, Path(os.path.realpath(str(upload_dir / "hello.txt"))))

                target, name = file_manager.safe_upload_target(upload_dir, "../../evil.txt")
                self.assertEqual(name, "evil.txt")
                self.assertEqual(target.parent, Path(os.path.realpath(str(upload_dir))))

                target, name = file_manager.safe_upload_target(upload_dir, r"C:\Windows\win.ini")
                self.assertEqual(name, "win.ini")
                self.assertEqual(target.parent, Path(os.path.realpath(str(upload_dir))))

                for bad in ("", ".", "..", "...", "C:foo", "   ", "CON", "NUL.txt", "COM1.", "prn.log"):
                    target, name = file_manager.safe_upload_target(upload_dir, bad)
                    self.assertTrue(name.startswith("upload_"), f"Expected fallback name for {bad!r}, got {name!r}")
                    self.assertEqual(target.parent, Path(os.path.realpath(str(upload_dir))))

    def test_symlink_escape_outside_allowed_roots_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upload_dir = tmp_path / "uploads"
            outside_dir = tmp_path / "secret_outside"
            upload_dir.mkdir()
            outside_dir.mkdir()
            secret_file = outside_dir / "secret.txt"
            secret_file.write_text("top-secret", encoding="utf-8")

            link_path = upload_dir / "escape_link.txt"
            try:
                os.symlink(secret_file, link_path)
            except (OSError, NotImplementedError):
                self.skipTest("OS/privilege does not permit creating symlinks")

            with mock.patch.dict(
                os.environ,
                {
                    "NN_CONFIG": str(tmp_path / "missing.json"),
                    "NN_DATA_DIR": str(tmp_path / "data"),
                    "NN_UPLOAD_DIR": str(upload_dir),
                },
            ):
                import nn_config
                importlib.reload(nn_config)
                import file_manager
                importlib.reload(file_manager)

                with self.assertRaises(PermissionError):
                    file_manager.safe_resolve(str(link_path))

                with self.assertRaises(PermissionError):
                    file_manager.safe_upload_target(upload_dir, "escape_link.txt")

                listing = file_manager.list_directory(str(upload_dir))
                names = [e["name"] for e in listing["entries"]]
                self.assertNotIn("escape_link.txt", names)


if __name__ == "__main__":
    unittest.main()
