"""Cross-platform and Linux native backend tests.

Validates:
  - Non-Windows safe imports (keymap, file_manager, platform_backend, linux_*, udp_p2p)
    with zero WinDLL dependency and zero desktop pollution.
  - Linux keycode -> X11 KeySym / xdotool / evdev mapping and mocked libX11+libXtst
    key/mouse injection (including Android forceShift down/up modifiers).
  - Wayland / headless input backend fallback detection & clipboard routing.
  - xrandr multi-display parsing, resolution switching, backup/restore, privacy stub.
  - Linux H.264 encoder probing order (h264_nvenc -> h264_vaapi -> libx264).
  - Cross-platform placeholder font discovery, terminal command dispatch, app launchers,
    and Linux XDG / localized user directory detection.
"""
from __future__ import annotations

import ctypes
import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
HOST_DIR = REPO_ROOT / "host"
if str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))

import keymap  # noqa: E402
import linux_capture  # noqa: E402
import linux_display  # noqa: E402
import linux_ime_watch  # noqa: E402
import linux_input  # noqa: E402
import platform_backend  # noqa: E402


SAMPLE_XRANDR = """\
Screen 0: minimum 320 x 200, current 4480 x 1440, maximum 16384 x 16384
DP-1 connected primary 2560x1440+0+0 (normal left inverted right x axis y axis) 597mm x 336mm
   2560x1440     59.95 + 143.91*  120.00
   1920x1080     60.00   120.00
   1280x720      60.00
   640x480       59.94
HDMI-1 connected 1920x1080+2560+0 left (normal left inverted right x axis y axis) 527mm x 296mm
   1920x1080     60.00*+  50.00
   1600x900      60.00
DP-2 disconnected (normal left inverted right x axis y axis)
eDP-1 connected (normal left inverted right x axis y axis)
   1920x1080     60.00 +
"""


class _FakeX11Lib:
    def __init__(self):
        self.flushed = 0
        self.closed = 0
        self.keysym_map = {
            0xFF0D: 36,   # Return
            0xFFE1: 50,   # Shift_L
            0xFFE3: 37,   # Control_L
            0x0063: 54,   # 'c'
            0x0061: 38,   # 'a'
            0x0031: 10,   # '1'
            0x0021: 10,   # '!'
            0x0068: 43,   # 'h'
            0x0069: 31,   # 'i'
            0xFFEB: 133,  # Super_L
        }

    def XOpenDisplay(self, name):
        return 0x12345678

    def XCloseDisplay(self, dpy):
        self.closed += 1
        return 0

    def XDefaultScreen(self, dpy):
        return 0

    def XRootWindow(self, dpy, scr):
        return 1

    def XDisplayWidth(self, dpy, scr):
        return 2560

    def XDisplayHeight(self, dpy, scr):
        return 1440

    def XKeysymToKeycode(self, dpy, keysym):
        return self.keysym_map.get(int(keysym), 0)

    def XFlush(self, dpy):
        self.flushed += 1
        return 1

    def XQueryPointer(self, dpy, root, r_ret, c_ret, rx, ry, wx, wy, mask):
        rx._obj.value = 640
        ry._obj.value = 480
        return 1


class _FakeXtstLib:
    def __init__(self):
        self.events: list[tuple] = []

    def XTestFakeMotionEvent(self, dpy, scr, x, y, delay):
        self.events.append(("motion_abs", x, y))
        return 1

    def XTestFakeRelativeMotionEvent(self, dpy, dx, dy, delay):
        self.events.append(("motion_rel", dx, dy))
        return 1

    def XTestFakeButtonEvent(self, dpy, btn, is_press, delay):
        self.events.append(("btn", btn, bool(is_press)))
        return 1

    def XTestFakeKeyEvent(self, dpy, keycode, is_press, delay):
        self.events.append(("key", keycode, bool(is_press)))
        return 1


class KeymapAndLinuxInputTests(unittest.TestCase):
    def test_keymap_x11_xdotool_evdev_mappings(self):
        self.assertEqual(keymap.resolve_vk(66), 0x0D)
        self.assertEqual(keymap.vk_to_x11_keysym(0x0D), 0xFF0D)
        self.assertEqual(keymap.vk_to_xdotool(0x0D), "Return")
        self.assertEqual(keymap.vk_to_evdev(0x0D), 28)

        # Letters map to lowercase X11 KeySyms so Ctrl+C does not imply Shift
        self.assertEqual(keymap.resolve_vk("0x43"), 0x43)
        self.assertEqual(keymap.vk_to_x11_keysym(0x43), ord("c"))
        self.assertEqual(keymap.vk_to_xdotool(0x43), "c")

        # Super / Meta / Win aliases
        self.assertEqual(keymap.resolve_vk("super"), 0x5B)
        self.assertEqual(keymap.vk_to_x11_keysym(0x5B), 0xFFEB)
        self.assertEqual(keymap.vk_to_evdev(0x5B), 125)

        # Invalid hex / bool never crash
        self.assertIsNone(keymap.resolve_vk("0xGGGG"))
        self.assertIsNone(keymap.resolve_vk(False))

    def test_mocked_x11_mouse_and_keyboard_injection(self):
        x11 = _FakeX11Lib()
        xtst = _FakeXtstLib()
        fake_backend = linux_input._X11Backend(libx11=x11, libxtst=xtst)
        self.assertTrue(fake_backend.is_available())

        with mock.patch.object(linux_input, "_x11_backend", fake_backend), \
             mock.patch.object(linux_input, "detect_input_backend", return_value="x11"):
            sent = linux_input.send_mouse(
                "click_abs", nx=0.5, ny=0.5, button="left", display_rect=(100, 200, 1001, 501)
            )
            self.assertEqual(sent, 3)
            self.assertIn(("motion_abs", 600, 450), xtst.events)
            self.assertIn(("btn", 1, True), xtst.events)
            self.assertIn(("btn", 1, False), xtst.events)

            xtst.events.clear()
            sent_w = linux_input.send_mouse("wheel", wheel=240, hwheel=-120)
            self.assertEqual(sent_w, 6)  # 2 vertical notches (4 events) + 1 horiz notch (2 events)
            self.assertEqual(xtst.events.count(("btn", 4, True)), 2)
            self.assertEqual(xtst.events.count(("btn", 6, True)), 1)

            # Android forceShift symbol key sends down/up with mods=["SHIFT"]
            xtst.events.clear()
            linux_input.send_key_event(0x31, action="down", modifiers=["SHIFT"])
            linux_input.send_key_event(0x31, action="up", modifiers=["SHIFT"])
            self.assertEqual(
                xtst.events,
                [("key", 50, True), ("key", 10, True), ("key", 10, False), ("key", 50, False)],
            )

            xtst.events.clear()
            linux_input.send_combo(["CTRL", "C"])
            self.assertEqual(
                xtst.events,
                [("key", 37, True), ("key", 54, True), ("key", 54, False), ("key", 37, False)],
            )

            xtst.events.clear()
            linux_input.send_unicode_text("Hi!")
            # 'H' (no mapping in minimal table -> skipped), 'i' -> 31, '!' -> Shift(50)+10
            self.assertIn(("key", 31, True), xtst.events)
            self.assertIn(("key", 50, True), xtst.events)
            self.assertIn(("key", 10, True), xtst.events)

            pos = linux_input.get_cursor_pos()
            self.assertEqual(pos, {"ok": True, "x": 640, "y": 480})

    def test_wayland_and_fallback_backend_detection(self):
        with mock.patch.object(linux_input.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}" if name == "ydotool" else None):
            self.assertEqual(
                linux_input.detect_input_backend({"WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland"}),
                "ydotool",
            )
        with mock.patch.object(linux_input.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}" if name == "xdotool" else None):
            orig_avail = linux_input._x11_backend._available
            try:
                linux_input._x11_backend._available = False
                self.assertEqual(
                    linux_input.detect_input_backend({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"}),
                    "xdotool",
                )
            finally:
                linux_input._x11_backend._available = orig_avail

        with mock.patch.object(linux_input.shutil, "which", return_value=None):
            self.assertEqual(linux_input.detect_input_backend({}), "none")


class LinuxDisplayTests(unittest.TestCase):
    def test_parse_xrandr_multi_monitor(self):
        displays = linux_display.parse_xrandr_output(SAMPLE_XRANDR)
        self.assertEqual(len(displays), 2)  # DP-2 disconnected & eDP-1 inactive skipped

        d0, d1 = displays
        self.assertEqual(d0["index"], 0)
        self.assertEqual(d0["device_name"], "DP-1")
        self.assertTrue(d0["primary"])
        self.assertEqual((d0["x"], d0["y"], d0["width"], d0["height"]), (0, 0, 2560, 1440))
        self.assertEqual(d0["fps"], 144)
        self.assertEqual(d0["orientation"], 0)
        # 640x480 filtered out (<800x600); 2560x1440 max_fps=144
        res_pairs = [(r["width"], r["height"]) for r in d0["resolutions"]]
        self.assertIn((2560, 1440), res_pairs)
        self.assertNotIn((640, 480), res_pairs)
        self.assertEqual(d0["resolutions"][0]["max_fps"], 144)

        self.assertEqual(d1["index"], 1)
        self.assertEqual(d1["device_name"], "HDMI-1")
        self.assertFalse(d1["primary"])
        self.assertEqual((d1["x"], d1["y"], d1["width"], d1["height"]), (2560, 0, 1920, 1080))
        self.assertEqual(d1["fps"], 60)
        self.assertEqual(d1["orientation"], 3)  # left -> 3

    def test_apply_and_restore_resolution_with_mocked_xrandr(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup_path = str(Path(tmp) / "display_backup.json")
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd == ["xrandr", "--query"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=SAMPLE_XRANDR, stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch.object(linux_display, "BACKUP_FILE", backup_path), \
                 mock.patch.dict(os.environ, {"DISPLAY": ":0"}), \
                 mock.patch.object(linux_display.shutil, "which", return_value="/usr/bin/xrandr"), \
                 mock.patch.object(linux_display.subprocess, "run", side_effect=fake_run):
                res = linux_display.apply_resolution("DP-1", 1920, 1080, 120)
                self.assertTrue(res["ok"])
                self.assertTrue(Path(backup_path).exists())
                self.assertIn(["xrandr", "--output", "DP-1", "--mode", "1920x1080", "--rate", "120"], calls)

                restored = linux_display.restore_resolution()
                self.assertTrue(restored["ok"])
                self.assertFalse(Path(backup_path).exists())

    def test_privacy_overlay_graceful_degradation(self):
        st = linux_display.privacy_overlay.set_enabled(True)
        self.assertFalse(st["enabled"])
        self.assertFalse(st["supported"])


def _import_real_webrtc_stream():
    """Ensure we load the real host/webrtc_stream.py even if another test installed a stub."""
    existing = sys.modules.get("webrtc_stream")
    if existing is None or not getattr(existing, "__file__", None):
        sys.modules.pop("webrtc_stream", None)
    import webrtc_stream
    return webrtc_stream


class LinuxCaptureAndEncoderTests(unittest.TestCase):
    def test_session_detection_wayland_x11_headless(self):
        wl = linux_capture.detect_session_info({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"})
        self.assertEqual(wl["session_type"], "wayland")
        self.assertIn("Wayland", wl["hint"])

        x11 = linux_capture.detect_session_info({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"})
        self.assertEqual(x11["session_type"], "x11")
        self.assertEqual(x11["hint"], "")

        hl = linux_capture.detect_session_info({})
        self.assertEqual(hl["session_type"], "headless")
        self.assertTrue(hl["hint"])

    def test_h264_encoder_probe_order_on_linux(self):
        webrtc_stream = _import_real_webrtc_stream()

        plan = linux_capture.get_h264_encoder_plan("linux", direct_bgr0=False)
        self.assertEqual([c["codec"] for c in plan], ["h264_nvenc", "h264_vaapi", "libx264"])

        # Case 1: NVENC fails, VAAPI succeeds
        tried = []

        class _DummyCtx:
            def __init__(self, name):
                self.name = name
                self.options = {}

            def open(self):
                if self.name == "h264_nvenc":
                    raise RuntimeError("no nvidia gpu")

        def fake_create(name, mode):
            tried.append(name)
            return _DummyCtx(name)

        enc = webrtc_stream._FastH264Encoder(platform_override="linux")
        with mock.patch.object(webrtc_stream.av.CodecContext, "create", side_effect=fake_create):
            enc._open_codec(1280, 720, 4_000_000, 60, direct_bgr0=False)
        self.assertEqual(tried, ["h264_nvenc", "h264_vaapi"])
        self.assertTrue(enc.codec_name.startswith("h264_vaapi"))

        # Case 2: Both NVENC and VAAPI fail -> libx264
        tried.clear()

        class _DummyCtxCpu(_DummyCtx):
            def open(self):
                if self.name in ("h264_nvenc", "h264_vaapi"):
                    raise RuntimeError("hw unavailable")

        with mock.patch.object(webrtc_stream.av.CodecContext, "create", side_effect=lambda n, m: (tried.append(n) or _DummyCtxCpu(n))):
            enc._open_codec(1280, 720, 4_000_000, 60, direct_bgr0=False)
        self.assertEqual(tried, ["h264_nvenc", "h264_vaapi", "libx264"])
        self.assertEqual(enc.codec_name, "libx264")

    def test_placeholder_image_works_without_windows_fonts(self):
        webrtc_stream = _import_real_webrtc_stream()

        with mock.patch.object(linux_capture, "find_ui_font_path", return_value=None):
            img = webrtc_stream._make_placeholder_image(640, 360, "Linux Standby")
            self.assertEqual(img.size, (640, 360))


class PlatformBackendAndLinuxDirsTests(unittest.TestCase):
    def test_platform_backend_linux_and_stub_without_windll(self):
        linux_b = platform_backend.load_backend("linux")
        self.assertEqual(linux_b.name, "Linux")
        self.assertIs(linux_b.input, linux_input)
        self.assertIs(linux_b.display, linux_display)
        self.assertIs(linux_b.ime_watcher, linux_ime_watch.ime_watcher)
        self.assertIsNone(linux_b.dxgi_capture)

        mac_b = platform_backend.load_backend("darwin")
        self.assertEqual(mac_b.name, "macOS")
        self.assertEqual(mac_b.display.list_displays(), [])
        self.assertEqual(mac_b.input.send_unicode_text("abc"), 0)

    def test_terminal_and_app_launch_command_dispatch(self):
        self.assertEqual(
            platform_backend.build_terminal_command("echo hi", plat="win32"),
            ["powershell", "-NoProfile", "-Command", "echo hi"],
        )
        with mock.patch.object(platform_backend.shutil, "which", side_effect=lambda x: "/bin/bash" if x == "bash" else None):
            self.assertEqual(
                platform_backend.build_terminal_command("echo hi", plat="linux"),
                ["bash", "-lc", "echo hi"],
            )
        with mock.patch.object(platform_backend.shutil, "which", return_value=None):
            self.assertEqual(
                platform_backend.build_terminal_command("echo hi", plat="linux"),
                ["sh", "-c", "echo hi"],
            )

        linux_tools = {"xdg-open", "gnome-system-monitor", "gnome-terminal", "gedit", "gnome-calculator"}
        which_mock = lambda name: f"/usr/bin/{name}" if name in linux_tools else None
        self.assertEqual(
            platform_backend.build_app_launch_command("browser", plat="linux", which_fn=which_mock),
            ["xdg-open", "https://www.bing.com"],
        )
        self.assertEqual(
            platform_backend.build_app_launch_command("explorer", plat="linux", which_fn=which_mock)[0],
            "xdg-open",
        )
        self.assertEqual(
            platform_backend.build_app_launch_command("taskmgr", plat="linux", which_fn=which_mock),
            ["gnome-system-monitor"],
        )
        self.assertEqual(
            platform_backend.build_app_launch_command("cmd", plat="linux", which_fn=which_mock),
            ["gnome-terminal"],
        )

    def test_linux_file_manager_detects_xdg_and_localized_dirs(self):
        import file_manager

        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            cfg = fake_home / ".config"
            cfg.mkdir()
            (fake_home / "桌面").mkdir()
            (fake_home / "下载").mkdir()
            (fake_home / "文档").mkdir()
            (cfg / "user-dirs.dirs").write_text(
                'XDG_DESKTOP_DIR="$HOME/桌面"\n'
                'XDG_DOWNLOAD_DIR="$HOME/下载"\n'
                'XDG_DOCUMENTS_DIR="$HOME/文档"\n',
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg)}):
                well_known, desktop_base = file_manager._detect_user_dirs(fake_home, plat="linux")
            paths = [p for p, _ in well_known]
            self.assertEqual(desktop_base, fake_home / "桌面")
            self.assertIn(fake_home / "桌面", paths)
            self.assertIn(fake_home / "Desktop", paths)
            self.assertIn(fake_home / "下载", paths)
            self.assertIn(fake_home / "文档", paths)

    def test_linux_ime_watcher_click_event(self):
        watcher = linux_ime_watch.LinuxImeFocusWatcher()
        events = []
        watcher.add_listener(events.append)
        watcher.configure(lambda: (0, 0, 1920, 1080), lambda: "ibeam")
        watcher.start()
        try:
            with mock.patch.object(linux_ime_watch, "_probe_active_window_class", return_value="gnome-terminal"):
                watcher.notify_click(0.5, 0.4, "ibeam")
                import time
                deadline = time.monotonic() + 1.5
                while not events and time.monotonic() < deadline:
                    time.sleep(0.02)
            self.assertTrue(events)
            self.assertTrue(events[-1]["open"])
            self.assertEqual(events[-1]["reason"], "ibeam_click")
        finally:
            watcher.stop()

    def test_non_windows_import_isolation_has_no_windll(self):
        # Verify core cross-platform modules do not touch ctypes.WinDLL when imported
        # under simulated sys.platform == "linux".
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {
                "NN_CONFIG": str(tmp_path / "missing.json"),
                "NN_DATA_DIR": str(tmp_path / "data"),
                "NN_UPLOAD_DIR": str(tmp_path / "desktop_unused" / "nn快传"),
            }
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(sys, "platform", "linux"), \
                 mock.patch.object(ctypes, "WinDLL", side_effect=AssertionError("WinDLL must not be called on Linux"), create=True):
                import nn_config
                import file_manager
                importlib.reload(nn_config)
                importlib.reload(file_manager)
                importlib.reload(keymap)
                importlib.reload(linux_display)
                importlib.reload(linux_input)
                importlib.reload(linux_capture)
                importlib.reload(linux_ime_watch)
                b = platform_backend.load_backend("linux")
                self.assertEqual(b.name, "Linux")
                self.assertFalse((tmp_path / "desktop_unused").exists())


if __name__ == "__main__":
    unittest.main()
