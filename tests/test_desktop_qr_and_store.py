"""桌面控制中心（qr_minimal / peer_store / nn_desktop）与 Windows 安全打包规范回归测试。"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import desktop  # noqa: E402
from desktop import nn_desktop, peer_store, qr_minimal  # noqa: E402


# ---------------------------------------------------------------------------
# QR Code Model 2 逆向解码与 RS 伴随式校验辅助函数（数学级证明矩阵 100% 符合 ISO 18004）
# ---------------------------------------------------------------------------

def _gf_eval_poly(codeword: list[int], alpha_pow: int) -> int:
    """计算码字多项式在 GF(256) 元素 alpha^alpha_pow 处的值。"""
    x = 1
    for _ in range(alpha_pow):
        x = qr_minimal._gf_mul(x, 0x02)
    val = 0
    for c in codeword:
        val = qr_minimal._gf_mul(val, x) ^ c
    return val


def _decode_and_verify_qr_byte_mode(qr: qr_minimal.QrCode) -> bytes:
    """从 QrCode 矩阵独立逆向读取格式位、去掩码、反交错、校验全部 RS 伴随式为 0，并还原 Byte Mode 载荷。"""
    size = qr.size
    modules = qr.modules

    # 1. 验证两份格式信息位完全匹配期望 BCH(15,5)
    expected_fmt = qr_minimal.format_bits_for(qr.ec_level, qr.mask)
    fmt1 = 0
    for i in range(6):
        fmt1 |= (1 if modules[i][8] else 0) << i
    fmt1 |= (1 if modules[7][8] else 0) << 6
    fmt1 |= (1 if modules[8][8] else 0) << 7
    fmt1 |= (1 if modules[8][7] else 0) << 8
    for i in range(9, 15):
        fmt1 |= (1 if modules[8][14 - i] else 0) << i

    fmt2 = 0
    for i in range(8):
        fmt2 |= (1 if modules[8][size - 1 - i] else 0) << i
    for i in range(8, 15):
        fmt2 |= (1 if modules[size - 15 + i][8] else 0) << i

    if fmt1 != expected_fmt or fmt2 != expected_fmt:
        raise AssertionError(f"Format bits mismatch: fmt1={fmt1:#x} fmt2={fmt2:#x} expected={expected_fmt:#x}")

    # 2. 反读所有数据/纠错比特
    _, is_func = qr_minimal._draw_function_patterns(qr.version, qr.ec_level)
    raw_bits: list[int] = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = (size - 1 - vert) if upward else vert
                if not is_func[y][x]:
                    bit = modules[y][x]
                    if qr_minimal._apply_mask_cond(qr.mask, x, y):
                        bit = not bit
                    raw_bits.append(1 if bit else 0)
        right -= 2

    total_cw = qr_minimal.get_num_raw_data_modules(qr.version) // 8
    all_cw: list[int] = []
    for i in range(total_cw):
        b = 0
        for k in range(8):
            b = (b << 1) | raw_bits[i * 8 + k]
        all_cw.append(b)

    # 3. 反交错还原各数据块与纠错块，校验每个块全部 RS 伴随式必须 == 0
    ec_idx, _ = qr_minimal.EC_LEVELS[qr.ec_level]
    num_blocks = qr_minimal.NUM_ERROR_CORRECTION_BLOCKS[ec_idx][qr.version]
    ecc_len = qr_minimal.ECC_CODEWORDS_PER_BLOCK[ec_idx][qr.version]
    num_short = num_blocks - (total_cw % num_blocks)
    short_data_len = (total_cw // num_blocks) - ecc_len

    data_blocks: list[list[int]] = [[] for _ in range(num_blocks)]
    ecc_blocks: list[list[int]] = [[] for _ in range(num_blocks)]
    idx = 0
    for col in range(short_data_len + 1):
        for blk_i in range(num_blocks):
            if col == short_data_len and blk_i < num_short:
                continue
            data_blocks[blk_i].append(all_cw[idx])
            idx += 1
    for _ in range(ecc_len):
        for blk_i in range(num_blocks):
            ecc_blocks[blk_i].append(all_cw[idx])
            idx += 1

    for blk_i in range(num_blocks):
        full_block = data_blocks[blk_i] + ecc_blocks[blk_i]
        for root_pow in range(ecc_len):
            syndrome = _gf_eval_poly(full_block, root_pow)
            if syndrome != 0:
                raise AssertionError(
                    f"RS syndrome non-zero at V{qr.version}-{qr.ec_level} block={blk_i} root={root_pow}: {syndrome}"
                )

    # 4. 拼接数据码字并解析 Byte Mode (0100) 载荷
    data_bytes = [b for blk in data_blocks for b in blk]
    bit_stream: list[int] = []
    for b in data_bytes:
        for k in range(7, -1, -1):
            bit_stream.append((b >> k) & 1)

    def read_int(pos: int, nbits: int) -> tuple[int, int]:
        v = 0
        for k in range(nbits):
            v = (v << 1) | bit_stream[pos + k]
        return v, pos + nbits

    mode, pos = read_int(0, 4)
    if mode != 0b0100:
        raise AssertionError(f"Expected Byte mode (4), got {mode}")
    cnt_bits = 8 if qr.version <= 9 else 16
    length, pos = read_int(pos, cnt_bits)
    out = bytearray()
    for _ in range(length):
        val, pos = read_int(pos, 8)
        out.append(val)
    return bytes(out)


class QrMinimalTests(unittest.TestCase):
    def _assert_finder_pattern(self, modules: tuple[tuple[bool, ...], ...], top: int, left: int) -> None:
        for dy in range(7):
            for dx in range(7):
                dist = max(abs(dx - 3), abs(dy - 3))
                expected = dist != 2
                self.assertEqual(
                    modules[top + dy][left + dx],
                    expected,
                    f"Finder mismatch at ({left + dx}, {top + dy})",
                )

    def test_finder_timing_dark_module_and_version_info(self) -> None:
        # 典型 nn1: 配对码（长度约 220，必然覆盖 Version >= 7 带版本信息与多组对齐图形）
        sample_pair = peer_store.encode_pair_code(
            {
                "v": 1,
                "name": "WORKSTATION-WIN11",
                "token": "nn_abcdefghijklmnopqrstuvwxyz0123456789",
                "lan": ["192.168.10.22", "10.0.0.8"],
                "port": 48080,
                "relay": "https://relay.example.com:34433/nn",
                "secure": 1,
            }
        )
        qr = qr_minimal.encode_qr(sample_pair, ec_level="M")
        self.assertGreaterEqual(qr.version, 7)
        self.assertEqual(qr.size, qr.version * 4 + 17)
        self.assertEqual(len(qr.modules), qr.size)
        self.assertTrue(all(len(row) == qr.size for row in qr.modules))

        # 三个 7x7 定位符
        self._assert_finder_pattern(qr.modules, 0, 0)
        self._assert_finder_pattern(qr.modules, 0, qr.size - 7)
        self._assert_finder_pattern(qr.modules, qr.size - 7, 0)

        # Timing Pattern (row 6 & col 6, 8..size-9)
        for i in range(8, qr.size - 8):
            self.assertEqual(qr.modules[6][i], i % 2 == 0)
            self.assertEqual(qr.modules[i][6], i % 2 == 0)

        # 固定深色模块 (8, 4*V + 9)
        self.assertTrue(qr.modules[qr.size - 8][8])

        # Version >= 7 的两份 18-bit 版本信息对称一致
        expected_vbits = qr_minimal.version_bits_for(qr.version)
        for i in range(18):
            expected_bit = ((expected_vbits >> i) & 1) != 0
            a = qr.size - 11 + (i % 3)
            b = i // 3
            self.assertEqual(qr.modules[b][a], expected_bit)
            self.assertEqual(qr.modules[a][b], expected_bit)

    def test_roundtrip_decode_and_rs_syndrome_across_lengths_and_ec_levels(self) -> None:
        long_pair = peer_store.encode_pair_code(
            {
                "v": 1,
                "name": "实验室-Ubuntu-GPU节点",
                "token": "nn_" + "T" * 48,
                "lan": ["192.168.1.101", "172.16.0.10", "10.10.20.30"],
                "port": 48080,
                "relay": "https://relay.my-homelab.example.org:34433/nn",
                "easytier": {
                    "node": "tcp://et.example.org:11010",
                    "udp_node": "udp://et.example.org:11010",
                    "virtual_host": "10.144.144.2",
                    "net_name": "nn-private-mesh",
                    "net_secret": "mesh-secret-key-2026",
                },
                "secure": 1,
            }
        )
        cases = [
            ("hi", "L"),
            ("nn1:short-test", "H"),
            ("中文UTF-8设备名", "Q"),
            (long_pair, "L"),
            (long_pair, "M"),
            (long_pair, "Q"),
            ("nn1:" + "X" * 620, "L"),
        ]
        for text, ec in cases:
            with self.subTest(length=len(text), ec=ec):
                qr = qr_minimal.encode_qr(text, ec_level=ec)
                decoded = _decode_and_verify_qr_byte_mode(qr)
                self.assertEqual(decoded.decode("utf-8"), text)

    def test_make_matrix_svg_and_ascii_exports(self) -> None:
        mat = qr_minimal.make_matrix("nn1:demo", ec_level="M")
        self.assertEqual(len(mat), 21)
        qr = qr_minimal.encode_qr("nn1:demo", ec_level="M")
        svg = qr_minimal.to_svg(qr)
        self.assertTrue(svg.startswith("<svg ") and svg.endswith("</svg>"))
        self.assertIn("shape-rendering=\"crispEdges\"", svg)
        ascii_art = qr_minimal.to_ascii(qr)
        self.assertTrue(len(ascii_art.splitlines()) >= 10)


class PeerStoreAndSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.peers_path = Path(self.tmp.name) / "peers.json"
        self.store = peer_store.PeerStore(self.peers_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_pair_code_encode_decode_roundtrip(self) -> None:
        payload = {
            "v": 1,
            "name": "Dev-Linux",
            "token": "nn_secret_abc123",
            "lan": ["192.168.50.8", "10.0.0.5"],
            "port": 48080,
            "relay": "https://relay.example.com:34433/nn",
            "secure": 1,
            "os": "linux",
        }
        code = peer_store.encode_pair_code(payload)
        self.assertTrue(code.startswith("nn1:"))
        parsed = peer_store.decode_pair_code(code)
        self.assertEqual(parsed["name"], "Dev-Linux")
        self.assertEqual(parsed["token"], "nn_secret_abc123")
        self.assertEqual(parsed["lan"], ["192.168.50.8", "10.0.0.5"])
        self.assertEqual(parsed["port"], 48080)
        self.assertEqual(parsed["relay"], "https://relay.example.com:34433/nn")
        self.assertEqual(parsed["os"], "linux")

    def test_malicious_pair_codes_and_url_injection_blocked(self) -> None:
        # 1. 非 nn1: / 缺 token / 超长输入
        with self.assertRaises(ValueError):
            peer_store.decode_pair_code("not-nn1")
        with self.assertRaises(ValueError):
            peer_store.decode_pair_code("nn1:" + "A" * (peer_store.MAX_PAIR_CODE_CHARS + 10))
        with self.assertRaises(ValueError):
            peer_store.encode_pair_code({"name": "no-token"})

        # 2. 恶意 relay 协议或参数注入（防 Edge/Chrome --app= 注入）
        for bad_relay in (
            "javascript:alert(1)",
            "file:///C:/Windows/win.ini",
            "--gpu-launcher=calc.exe",
            "https://evil.com/nn --headless",
            "https://evil.com/nn\" --no-sandbox",
            "https://user:pass@evil.com/nn",
        ):
            with self.subTest(bad_relay=bad_relay):
                bad_code = peer_store.encode_pair_code(
                    {"v": 1, "name": "evil", "token": "nn_x", "relay": bad_relay}
                )
                with self.assertRaises(ValueError):
                    peer_store.decode_pair_code(bad_code)

        # 3. 中继 origin 自动补齐 /nn，且已带 /nn 绝不重复拼接
        self.assertEqual(
            peer_store.normalize_relay_url("https://relay.example.com:34433"),
            "https://relay.example.com:34433/nn",
        )
        self.assertEqual(
            peer_store.normalize_relay_url("https://relay.example.com:34433/"),
            "https://relay.example.com:34433/nn",
        )
        self.assertEqual(
            peer_store.normalize_relay_url("https://relay.example.com:34433/nn/"),
            "https://relay.example.com:34433/nn",
        )
        origin_only_code = peer_store.encode_pair_code(
            {"v": 1, "name": "R", "token": "nn_rtok", "lan": [], "relay": "https://relay.example.com:34433"}
        )
        rec_relay = self.store.upsert_from_pair_code(origin_only_code)
        self.assertEqual(rec_relay.relay, "https://relay.example.com:34433/nn")
        relay_ctrl_url = peer_store.build_remote_control_url(rec_relay)
        self.assertTrue(relay_ctrl_url.startswith("https://relay.example.com:34433/nn/#pair=nn1:"))
        self.assertNotIn("/nn/nn", relay_ctrl_url)

    def test_peer_store_crud_dedup_and_persistence(self) -> None:
        c1 = peer_store.encode_pair_code(
            {"v": 1, "name": "Host-A", "token": "nn_tok_a", "lan": ["192.168.1.2"], "port": 48080}
        )
        c2 = peer_store.encode_pair_code(
            {"v": 1, "name": "Host-B", "token": "nn_tok_b", "lan": ["192.168.1.3"], "port": 48080, "os": "ohos"}
        )

        r1 = self.store.upsert_from_pair_code(c1, alias="主力台式机")
        r2 = self.store.upsert_from_pair_code(c2)
        self.assertEqual(len(self.store.list_peers()), 2)
        self.assertEqual(r1.display_name, "主力台式机")
        self.assertEqual(r2.os_type, "ohos")

        # 重复导入同 token 走更新不重复建条目
        c1_updated = peer_store.encode_pair_code(
            {"v": 1, "name": "Host-A2", "token": "nn_tok_a", "lan": ["192.168.1.99"], "port": 48080}
        )
        r1_again = self.store.upsert_from_pair_code(c1_updated)
        self.assertEqual(len(self.store.list_peers()), 2)
        self.assertEqual(r1_again.id, r1.id)
        self.assertEqual(r1_again.lan, ["192.168.1.99"])

        # 重命名与重新加载持久化
        self.store.rename_peer(r1.id, "工作站-主控")
        reloaded = peer_store.PeerStore(self.peers_path)
        self.assertEqual(reloaded.get_peer(r1.id).display_name, "工作站-主控")
        self.assertFalse(list(Path(self.tmp.name).glob("*.tmp")), "原子写入不应遗留 .tmp 文件")

        # 构造远控 URL 必须使用 #pair= fragment，绝不把 token 放入 query string
        url = peer_store.build_remote_control_url(reloaded.get_peer(r1.id))
        self.assertTrue(url.startswith("http://192.168.1.99:48080/nn/#pair=nn1:"))
        self.assertNotIn("?token=", url)

        # 删除
        self.assertTrue(reloaded.delete_peer(r2.id))
        self.assertEqual(len(reloaded.list_peers()), 1)

    def test_concurrent_probe_detects_online_rtt_and_os(self) -> None:
        token = "nn_probe_token_123"

        class _InfoHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api/info" and self.headers.get("X-NN-Token") == token:
                    body = json.dumps(
                        {
                            "ok": True,
                            "hostname": "lab-ubuntu-01",
                            "os": "linux",
                            "platform_name": "Linux",
                            "gpu": "NVIDIA RTX 4090",
                            "version": "1.1.0",
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(401)
                    self.end_headers()

            def log_message(self, _fmt, *_args):
                return

        srv = HTTPServer(("127.0.0.1", 0), _InfoHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            code = peer_store.encode_pair_code(
                {"v": 1, "name": "temp", "token": token, "lan": ["127.0.0.1"], "port": port}
            )
            rec = self.store.upsert_from_pair_code(code)
            results = peer_store.probe_peers_concurrent([rec], timeout=2.0)
            res = results[rec.id]
            self.assertTrue(res.online)
            self.assertIsNotNone(res.rtt_ms)
            self.assertEqual(res.os_type, "linux")
            self.assertEqual(res.hostname, "lab-ubuntu-01")
            updated = self.store.apply_probe(res)
            self.assertEqual(updated.os_type, "linux")
            self.assertTrue(updated.online)
        finally:
            srv.shutdown()
            srv.server_close()


class DesktopHeadlessAndPackagingTests(unittest.TestCase):
    def test_version_single_source_of_truth(self) -> None:
        ver_file = REPO_ROOT / "VERSION"
        self.assertTrue(ver_file.is_file())
        self.assertEqual(ver_file.read_text(encoding="utf-8").strip(), "1.1.0")
        self.assertEqual(desktop.__version__, "1.1.0")

    def test_headless_desktop_app_and_config_store_and_single_instance_wake(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            paths = nn_desktop.resolve_runtime_paths()
            paths.update(
                {
                    "local_root": base,
                    "data_dir": base / "data",
                    "log_dir": base / "logs",
                    "log_file": base / "logs" / "host.log",
                    "config_file": base / "config.json",
                    "wake_file": base / "desktop.wake.json",
                    "lock_file": base / "desktop.lock",
                    "peers_file": base / "peers.json",
                }
            )

            # ConfigStore 保留未知字段
            cfg = nn_desktop.ConfigStore(paths["config_file"])
            cfg.save_updates({"custom_flag": True, "relay": {"host": "r.example.com", "port": 34433}})
            cfg.save_updates({"http_port": 49080})
            saved = cfg.read()
            self.assertTrue(saved.get("custom_flag"))
            self.assertEqual(saved["http_port"], 49080)
            self.assertEqual(saved["relay"]["host"], "r.example.com")

            # 无头实例化 DesktopApp
            app = nn_desktop.DesktopApp(paths=paths, headless=True, auto_start_server=False)
            self.assertEqual(app.service.http_port, 49080)
            app.quit_app()

            # 单实例锁与本地 TCP 唤醒通道实测
            mutex_name = f"Local\\nn-remote-test-{time.time_ns()}"
            woke = threading.Event()
            g1 = nn_desktop.SingleInstanceGuard(paths["lock_file"], paths["wake_file"], mutex_name=mutex_name)
            g2 = nn_desktop.SingleInstanceGuard(paths["lock_file"], paths["wake_file"], mutex_name=mutex_name)
            try:
                self.assertTrue(g1.acquire())
                port = g1.start_wake_listener(woke.set)
                self.assertGreater(port, 0)
                self.assertFalse(g2.acquire(), "第二个实例不得重复抢占单实例锁")
                self.assertTrue(g2.notify_existing(), "副实例必须成功唤醒首实例")
                self.assertTrue(woke.wait(timeout=1.5), "首实例必须触发前置唤醒回调")
            finally:
                g2.release()
                g1.release()

    def test_nsis_installer_security_invariants(self) -> None:
        nsi = (REPO_ROOT / "packaging" / "windows" / "nn-remote.nsi").read_text(encoding="utf-8")
        # P0: 严禁 RMDir /r "$INSTDIR"
        self.assertIsNone(
            re.search(r'RMDir\s+/r\s+"\$INSTDIR"\s*$', nsi, re.IGNORECASE | re.MULTILINE),
            "nn-remote.nsi 严禁使用 RMDir /r \"$INSTDIR\"",
        )
        # P0: 必须有非递归 RMDir "$INSTDIR" 与 .onVerifyInstDir 路径校验
        self.assertIn('RMDir "$INSTDIR"', nsi)
        self.assertIn("Function .onVerifyInstDir", nsi)
        # P0: 卸载器必须有 un.onInit 与 SetRegView 64
        self.assertIn("Function un.onInit", nsi)
        self.assertGreaterEqual(nsi.count("SetRegView 64"), 2)
        # P0: 删除用户令牌前必须切回 SetShellVarContext current
        self.assertRegex(
            nsi,
            r'SetShellVarContext\s+current\s+RMDir\s+/r\s+"\$LOCALAPPDATA\\nn-remote"',
        )
        # P1: 卸载同时清理防火墙与 HKCU/HKLM 启动项
        self.assertIn('DeleteRegValue HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Run" "nn-remote"', nsi)
        self.assertIn('DeleteRegValue HKLM "Software\\Microsoft\\Windows\\CurrentVersion\\Run" "nn-remote"', nsi)
        self.assertIn('netsh advfirewall firewall delete rule name="${FIREWALL_RULE}"', nsi)
        # P1: host PyInstaller spec 包含新增模块 qr_svg
        host_spec = (REPO_ROOT / "packaging" / "windows" / "nn-remote-host.spec").read_text(encoding="utf-8")
        self.assertIn('"qr_svg"', host_spec)

    def test_non_windows_import_without_ctypes_wintypes(self) -> None:
        """回归验证 #51.1：非 Windows 平台缺失 ctypes.wintypes 时导入 desktop 模块绝不崩溃。"""
        import subprocess

        code = (
            "import sys, ctypes, tempfile\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "sys.platform = 'linux'\n"
            "sys.modules['ctypes.wintypes'] = None\n"
            "if hasattr(ctypes, 'wintypes'): delattr(ctypes, 'wintypes')\n"
            "from desktop import nn_desktop, peer_store, qr_minimal\n"
            "assert nn_desktop.wintypes is None\n"
            "assert nn_desktop.enable_dpi_awareness() == 'non-windows'\n"
            "with tempfile.TemporaryDirectory() as td:\n"
            "    p = nn_desktop.resolve_runtime_paths()\n"
            "    base = Path(td)\n"
            "    p.update({'local_root': base, 'data_dir': base/'d', 'log_dir': base/'l', 'log_file': base/'l/h.log', "
            "'config_file': base/'c.json', 'wake_file': base/'w.json', 'lock_file': base/'lk', 'peers_file': base/'p.json'})\n"
            "    app = nn_desktop.DesktopApp(paths=p, headless=True, auto_start_server=False)\n"
            "    app.quit_app()\n"
            "print('NON_WIN_OK')\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        self.assertEqual(res.returncode, 0, f"stdout={res.stdout}\nstderr={res.stderr}")
        self.assertIn("NON_WIN_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
