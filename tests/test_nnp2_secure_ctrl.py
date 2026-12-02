"""NNP2 control-channel enforcement tests.

These drive UdpP2PServer._handle_packet directly so the security invariants are
covered without opening sockets or starting the capture pipeline.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import types
import unittest

REPO = Path(__file__).resolve().parents[1]
HOST = REPO / "host"
if str(HOST) not in sys.path:
    sys.path.insert(0, str(HOST))

# udp_p2p imports webrtc_stream for the live capture hub; the control path under
# test never touches it. Keep this stub minimal and install it before import.
if "webrtc_stream" not in sys.modules:
    _fake = types.ModuleType("webrtc_stream")
    _fake.FLAG_UNCHANGED = 0
    _fake.FLAG_KEYFRAME = 1
    _fake.FLAG_DELTA = 2
    _fake.live_frame_hub = types.SimpleNamespace(
        update_network_bwe=lambda *args: None,
        request_keyframe=lambda: None,
        get_next_h264_packet=lambda *args: (b"", 0, 0),
        get_next_packet=lambda *args: (b"", 0, 0),
        get_effective_bitrate_bps=lambda: 8_000_000,
    )
    _fake.rtc_manager = types.SimpleNamespace(dispatch_control=lambda msg: {"ok": True})
    sys.modules["webrtc_stream"] = _fake

import nnp_secure  # noqa: E402
import udp_p2p  # noqa: E402

TOKEN = "nn_test_token"
TAG = hashlib.sha256(("nnp2:" + TOKEN).encode("utf-8")).digest()[:8]
ADDR = ("10.0.0.2", 50000)


class _Sock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((data, addr))


class _ControlCase(unittest.TestCase):
    def setUp(self):
        self.server = udp_p2p.UdpP2PServer()
        self.server._token = TOKEN
        self.server._auth_tag = TAG
        self.executed = []
        self.server._exec_control_json = self._record_exec
        self.sock = _Sock()

    def _record_exec(self, raw_json):
        self.executed.append(raw_json)
        return b'{"ok":true}'

    def _hello(self, sid, flags=0):
        pkt = udp_p2p.HELLO_STRUCT.pack(
            udp_p2p.MAGIC, udp_p2p.PTYPE_HELLO, flags, 0, TAG, 0, sid
        )
        self.server._handle_packet(self.sock, ADDR, pkt)

    def _ctrl(self, sid, seq, payload, *, encrypted, need_ack=False):
        ptype = udp_p2p.PTYPE_CTRL_ENC if encrypted else udp_p2p.PTYPE_CTRL
        header = udp_p2p.CTRL_HDR_STRUCT.pack(
            udp_p2p.MAGIC, ptype, 1 if need_ack else 0, 0, TAG, seq, sid
        )
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if encrypted:
            key = nnp_secure.derive_key(TOKEN, sid)
            body = nnp_secure.encrypt(key, seq, header, body)
        return header + body


class UnknownSidTests(_ControlCase):
    def test_plaintext_control_without_hello_is_dropped(self):
        sid = b"new-sidy"
        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 1, {"t": "key", "k": "A", "ev": "down"}, encrypted=False),
        )
        self.assertEqual(self.executed, [])
        self.assertNotIn(sid, self.server._sessions)

    def test_encrypted_control_without_hello_is_dropped(self):
        sid = b"new-sidz"
        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 1, {"t": "key", "k": "A", "ev": "down"}, encrypted=True),
        )
        self.assertEqual(self.executed, [])
        self.assertNotIn(sid, self.server._sessions)


class SecureSessionTests(_ControlCase):
    def test_secure_hello_rejects_plaintext_and_accepts_encrypted(self):
        sid = b"secure01"
        self._hello(sid, flags=0x04)
        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 1, {"t": "key", "k": "A", "ev": "down"}, encrypted=False),
        )
        self.assertEqual(self.executed, [])

        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 2, {"t": "key", "k": "A", "ev": "up"}, encrypted=True),
        )
        self.assertEqual(len(self.executed), 1)
        self.assertIn(b'"ev":"up"', self.executed[0])

    def test_default_accepts_plaintext_after_plain_hello(self):
        sid = b"legacy01"
        self._hello(sid, flags=0)
        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 1, {"t": "key", "k": "A", "ev": "down"}, encrypted=False),
        )
        self.assertEqual(len(self.executed), 1)

    def test_require_secure_rejects_plaintext_on_plain_hello(self):
        self.server._require_secure_ctrl = True
        sid = b"plain001"
        self._hello(sid, flags=0)
        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 1, {"t": "key", "k": "A", "ev": "down"}, encrypted=False),
        )
        self.assertEqual(self.executed, [])

        self.server._handle_packet(
            self.sock, ADDR,
            self._ctrl(sid, 2, {"t": "key", "k": "A", "ev": "up"}, encrypted=True),
        )
        self.assertEqual(len(self.executed), 1)


class ReplayTests(_ControlCase):
    def test_duplicate_need_ack_uses_cache_not_execution(self):
        sid = b"dedup001"
        self._hello(sid, flags=0x04)
        pkt = self._ctrl(sid, 1, {"t": "text", "s": "hello"}, encrypted=True, need_ack=True)
        self.server._handle_packet(self.sock, ADDR, pkt)
        self.server._handle_packet(self.sock, ADDR, pkt)
        self.assertEqual(len(self.executed), 1)
        self.assertEqual(len(self.sock.sent), 3)  # HELLO PONG + two ACKs

    def test_replay_after_dedup_eviction_is_not_executed(self):
        sid = b"evict001"
        self._hello(sid, flags=0x04)
        first = self._ctrl(sid, 1, {"t": "text", "s": "first"}, encrypted=True, need_ack=True)
        self.server._handle_packet(self.sock, ADDR, first)
        self.assertEqual(len(self.executed), 1)

        # Push seq 1 out of the 64-entry ACK cache while it stays in the 1024-entry replay window.
        for seq in range(2, 67):
            self.server._handle_packet(
                self.sock, ADDR,
                self._ctrl(sid, seq, {"t": "text", "s": str(seq)}, encrypted=True, need_ack=True),
            )
        self.assertEqual(len(self.executed), 66)

        self.server._handle_packet(self.sock, ADDR, first)
        self.assertEqual(len(self.executed), 66)


if __name__ == "__main__":
    unittest.main()
