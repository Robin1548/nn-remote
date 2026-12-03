"""Security regression tests for /pair 0-click RCE hardening, /api/info metadata,
relay RPC path traversal defense, QR SVG generation, and NNP2 session hijack protection.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
HOST_DIR = REPO_ROOT / "host"
if str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))


def _load_isolated_server(tmp_path: Path):
    """Import/reload host/server.py inside an isolated temporary data/upload directory."""
    env_patch = mock.patch.dict(
        os.environ,
        {
            "NN_CONFIG": str(tmp_path / "missing.json"),
            "NN_DATA_DIR": str(tmp_path / "data"),
            "NN_UPLOAD_DIR": str(tmp_path / "uploads"),
            "NN_HTTP_PORT": "48080",
            "NN_HTTPS_PORT": "48443",
        },
        clear=False,
    )
    env_patch.start()
    # Replace stub webrtc_stream if test_nnp2_secure_ctrl.py loaded one earlier in discover
    ws_mod = sys.modules.get("webrtc_stream")
    if ws_mod is not None and not getattr(ws_mod, "__file__", None):
        sys.modules.pop("webrtc_stream", None)
    import nn_config
    import file_manager
    import webrtc_stream
    import udp_p2p
    importlib.reload(nn_config)
    importlib.reload(file_manager)
    udp_p2p.webrtc_stream = webrtc_stream
    import server
    importlib.reload(server)
    return server, env_patch


class TestPairSecurityAndApiInfo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.server, self._env_patch = _load_isolated_server(self.tmp_path)
        self.local_client = TestClient(self.server.app, client=("127.0.0.1", 51234))
        self.v6_client = TestClient(self.server.app, client=("::1", 51234))
        self.remote_client = TestClient(self.server.app, client=("192.168.1.50", 51234))

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_legitimate_localhost_pair_access_and_security_headers(self):
        for client, host_hdr in (
            (self.local_client, "127.0.0.1:48080"),
            (self.local_client, "localhost:48080"),
            (self.local_client, "127.0.0.1:48443"),
            (self.v6_client, "[::1]:48080"),
        ):
            with self.subTest(host=host_hdr):
                resp = client.get("/pair", headers={"Host": host_hdr})
                self.assertEqual(resp.status_code, 200)
                self.assertNotIn("access-control-allow-origin", resp.headers)
                self.assertIn("no-store", resp.headers.get("cache-control", "").lower())
                self.assertEqual(resp.headers.get("x-frame-options", "").upper(), "DENY")
                self.assertIn("default-src 'none'", resp.headers.get("content-security-policy", ""))
                self.assertEqual(resp.headers.get("referrer-policy", "").lower(), "no-referrer")

                body = resp.text
                self.assertIn("<svg", body)
                self.assertIn("nn1:", body)
                self.assertIn("copyBtn", body)
                # Zero external CDN/network references in /pair HTML (excluding standard W3C SVG xmlns)
                cleaned_body = body.replace("http://www.w3.org/2000/svg", "")
                self.assertIsNone(re.search(r"https?://", cleaned_body, re.IGNORECASE))
                self.assertIsNone(re.search(r"<script[^>]+src=", body, re.IGNORECASE))
                self.assertIsNone(re.search(r"<link[^>]+href=", body, re.IGNORECASE))

    def test_dns_rebinding_host_headers_are_rejected_403(self):
        bad_hosts = [
            "evil.com:48080",
            "127.0.0.1.evil.com:48080",
            "localhost.evil.com:48080",
            "192.168.1.5:48080",
            "127.0.0.1:9999",
            "127.0.0.1:99999",
            "127.0.0.1@evil.com:48080",
            "evil.com",
        ]
        for bad_host in bad_hosts:
            with self.subTest(host=bad_host):
                resp = self.local_client.get("/pair", headers={"Host": bad_host})
                self.assertEqual(resp.status_code, 403)
                self.assertNotIn("access-control-allow-origin", resp.headers)
                self.assertNotIn(self.server.API_TOKEN, resp.text)

    def test_cross_origin_and_referer_and_sec_fetch_site_rejected_403(self):
        attack_headers_list = [
            {"Host": "127.0.0.1:48080", "Origin": "https://evil.com"},
            {"Host": "127.0.0.1:48080", "Origin": "http://evil.com:48080"},
            {"Host": "127.0.0.1:48080", "Origin": "http://127.0.0.1:3000"},
            {"Host": "127.0.0.1:48080", "Origin": "http://localhost:48080"},
            {"Host": "127.0.0.1:48080", "Origin": "null"},
            {"Host": "127.0.0.1:48080", "Referer": "https://evil.com/exploit.html"},
            {"Host": "127.0.0.1:48080", "Referer": "http://127.0.0.1:3000/page"},
            {"Host": "127.0.0.1:48080", "Sec-Fetch-Site": "cross-site"},
            {"Host": "127.0.0.1:48080", "Sec-Fetch-Site": "same-site"},
        ]
        for hdrs in attack_headers_list:
            with self.subTest(headers=hdrs):
                resp = self.local_client.get("/pair", headers=hdrs)
                self.assertEqual(resp.status_code, 403)
                self.assertNotIn("access-control-allow-origin", resp.headers)
                self.assertNotIn(self.server.API_TOKEN, resp.text)

    def test_cors_preflight_on_pair_is_blocked_without_acao(self):
        resp = self.local_client.options(
            "/pair",
            headers={
                "Host": "127.0.0.1:48080",
                "Origin": "https://evil.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn("access-control-allow-origin", resp.headers)
        self.assertNotIn("access-control-allow-methods", resp.headers)

    def test_remote_client_ip_cannot_access_pair_even_with_local_host(self):
        resp = self.remote_client.get("/pair", headers={"Host": "127.0.0.1:48080"})
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn("access-control-allow-origin", resp.headers)
        self.assertNotIn(self.server.API_TOKEN, resp.text)

    def test_same_origin_pair_origin_allowed_but_no_acao_leaked(self):
        resp = self.local_client.get(
            "/pair",
            headers={
                "Host": "127.0.0.1:48080",
                "Origin": "http://127.0.0.1:48080",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("access-control-allow-origin", resp.headers)

    def test_regular_api_keeps_cors_for_pwa(self):
        resp = self.local_client.get(
            "/api/health",
            headers={"Host": "127.0.0.1:48080", "Origin": "https://pwa.example.com"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("access-control-allow-origin"), "*")

    def test_api_info_exposes_os_platform_name_and_version(self):
        resp = self.local_client.get(
            "/api/info",
            headers={"Host": "127.0.0.1:48080", "X-NN-Token": self.server.API_TOKEN},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["os"], sys.platform)
        self.assertIn(data["platform_name"], ("Windows", "Linux", "macOS"))
        self.assertTrue(isinstance(data["version"], str) and len(data["version"]) > 0)

    def test_relay_rpc_rejects_path_traversal_to_pair(self):
        bad_paths = [
            "/pair",
            "/api/../pair",
            "/api/%2e%2e/pair",
            "/api/%252e%252e/pair",
            "/api/%25252e%25252e/pair",
            "/api/..%2fpair",
            "/api/%2e%2e%2fpair",
            "/api/./info",
            "/api//info",
            "/api/files\\..\\pair",
            "/api/health?foo=bar",
            "/ca.crt",
        ]
        for bad in bad_paths:
            with self.subTest(path=bad):
                self.assertIsNone(self.server._sanitize_relay_rpc_path(bad))
                res = asyncio.run(self.server._handle_relay_rpc({"id": "1", "method": "GET", "path": bad}))
                self.assertEqual(res["status"], 400)
        # Valid API routes continue to pass cleanly
        for good in ("/api/health", "/api/files/list", "/api/preview.jpg", "/api/stream.bin"):
            with self.subTest(good=good):
                self.assertEqual(self.server._sanitize_relay_rpc_path(good), good)


class TestQrSvgAndNnp2Hardening(unittest.TestCase):
    def test_qr_svg_encodes_long_nn1_pair_code(self):
        import qr_svg

        sample = "nn1:" + "eyJ2IjoxLCJuYW1lIjoibGludXgtYm94IiwidG9rZW4iOiJubl90ZXN0X3Rva2VuXzEyMzQ1Njc4OTAiLCJsYW4iOlsiMTkyLjE2OC4xLjEwMCJdLCJwb3J0Ijo0ODA4MCwicmVsYXkiOiJodHRwczovL3JlbGF5LmV4YW1wbGUuY29tOjM0NDMzL25uIiwic2VjdXJlIjoxfQ"
        mat = qr_svg.generate_qr_matrix(sample)
        n = len(mat)
        self.assertEqual(n, len(mat[0]))
        self.assertGreaterEqual(n, 45)
        # Verify 7x7 finder pattern corners (top-left, top-right, bottom-left)
        for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
            self.assertTrue(mat[fr][fc])
            self.assertTrue(mat[fr + 3][fc + 3])
            self.assertFalse(mat[fr + 1][fc + 1])

        svg = qr_svg.render_qr_svg(sample)
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn("</svg>", svg)
        svg_no_ns = svg.replace("http://www.w3.org/2000/svg", "")
        self.assertNotIn("http://", svg_no_ns)
        self.assertNotIn("https://", svg_no_ns)

    def test_qr_iso18004_capacity_and_reed_solomon_all_versions(self):
        import qr_svg

        for level in ("M", "L"):
            for ver in range(1, 21):
                mat, func = qr_svg._build_base_matrix(ver)
                n = len(mat)
                avail_bits = sum(1 for r in range(n) for c in range(n) if not func[r][c])
                ec_per, groups = qr_svg._EC_TABLE[level][ver]
                tot_blocks = sum(cnt for cnt, _ in groups)
                tot_data = sum(cnt * cw for cnt, cw in groups)
                tot_cw = tot_data + tot_blocks * ec_per
                self.assertEqual(avail_bits, tot_cw * 8 + qr_svg._REMAINDER_BITS[ver])

                data_cw = qr_svg._encode_data_codewords(b"nn1:verify", ver, tot_data)
                pos = 0
                for cnt, blen in groups:
                    for _ in range(cnt):
                        blk = data_cw[pos : pos + blen]
                        pos += blen
                        ec = qr_svg._rs_remainder(blk, ec_per)
                        full = blk + ec
                        for r_idx in range(ec_per):
                            root = qr_svg._GF_EXP[r_idx]
                            val = 0
                            for coeff in full:
                                val = qr_svg._gf_mul(val, root) ^ coeff
                            self.assertEqual(val, 0)
        self.assertEqual(qr_svg._format_bits("M", 0), 0x5412)
        self.assertEqual(qr_svg._format_bits("L", 0), 0x77C4)
        self.assertEqual(qr_svg._version_bits(7), 0x07C94)
        self.assertEqual(qr_svg._version_bits(20), 0x149A6)

    def test_nnp2_invalid_ciphertext_cannot_hijack_session_address(self):
        import udp_p2p

        srv = udp_p2p.UdpP2PServer()
        token = "nn_hijack_test_token"
        tag = hashlib.sha256(("nnp2:" + token).encode("utf-8")).digest()[:8]
        srv._token = token
        srv._auth_tag = tag
        srv._exec_control_json = lambda raw: b'{"ok":true}'

        class _Sock:
            def sendto(self, data, addr):
                pass

        legit_sock = _Sock()
        attacker_sock = _Sock()
        legit_addr = ("10.0.0.10", 50001)
        attacker_addr = ("203.0.113.99", 60001)
        sid = b"hijack01"

        hello = udp_p2p.HELLO_STRUCT.pack(
            udp_p2p.MAGIC, udp_p2p.PTYPE_HELLO, 0x04 | 0x01, 0, tag, 0, sid
        )
        srv._handle_packet(legit_sock, legit_addr, hello)
        self.assertEqual(srv._sessions[sid].addr, legit_addr)

        # Attacker sends bogus encrypted packet with valid tag + sid
        hdr = udp_p2p.CTRL_HDR_STRUCT.pack(
            udp_p2p.MAGIC, udp_p2p.PTYPE_CTRL_ENC, 0, 0, tag, 1, sid
        )
        srv._handle_packet(attacker_sock, attacker_addr, hdr + b"\x00" * 40)

        # Session address & socket MUST remain untouched!
        self.assertEqual(srv._sessions[sid].addr, legit_addr)
        self.assertIs(srv._sessions[sid].sock, legit_sock)


if __name__ == "__main__":
    unittest.main()
