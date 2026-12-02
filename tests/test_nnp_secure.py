"""NNP2 secure control channel tests (token-derived AES-GCM key + sequence nonce)."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "host"))

import nn_config  # noqa: E402
import nnp_secure  # noqa: E402


class SecureChannelTests(unittest.TestCase):
    def test_key_derivation_is_session_bound(self):
        key_a = nnp_secure.derive_key("nn_test_token", b"sid-0001")
        key_b = nnp_secure.derive_key("nn_test_token", b"sid-0002")
        self.assertEqual(len(key_a), 32)
        self.assertNotEqual(key_a, key_b)

    def test_roundtrip_and_tamper_rejection(self):
        token = "nn_test_token"
        sid = b"sid-0001"
        key = nnp_secure.derive_key(token, sid)
        seq = 7
        header = b"H" * 28
        plaintext = b'{"t":"key","k":"A","ev":"down"}'
        ciphertext = nnp_secure.encrypt(key, seq, header, plaintext)
        self.assertEqual(nnp_secure.decrypt(key, seq, header, ciphertext), plaintext)

        broken = bytearray(ciphertext)
        broken[0] ^= 0x01
        self.assertIsNone(nnp_secure.decrypt(key, seq, header, bytes(broken)))
        self.assertIsNone(nnp_secure.decrypt(key, seq + 1, header, ciphertext))

    def test_replay_window(self):
        window = nnp_secure.ReplayWindow(bits=64)
        self.assertTrue(window.accept(1))
        self.assertTrue(window.accept(2))
        self.assertFalse(window.accept(2))
        self.assertTrue(window.accept(2, allow_duplicate=True))
        self.assertFalse(window.accept(1))
        self.assertTrue(window.accept(100))
        self.assertTrue(window.accept(50))
        self.assertFalse(window.accept(50))
        self.assertFalse(window.accept(1))


class PairCodeTests(unittest.TestCase):
    def test_pair_code_advertises_secure_control(self):
        code = nn_config.pair_code("nn_test_token")
        raw = code[len("nn1:"):]
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        self.assertEqual(payload.get("secure"), 1)

    def test_require_secure_ctrl_defaults_off_and_has_env_override(self):
        self.assertFalse(nn_config.DEFAULTS["nnp2"]["require_secure_ctrl"])
        self.assertIn("NN_NNP2_REQUIRE_SECURE_CTRL", nn_config._ENV_MAP)

    def test_env_override_enables_require_secure_ctrl(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "NN_CONFIG": str(Path(tmp) / "missing.json"),
                "NN_DATA_DIR": str(Path(tmp) / "data"),
                "NN_NNP2_REQUIRE_SECURE_CTRL": "1",
            }
            with mock.patch.dict(os.environ, env):
                cfg = nn_config.load()
            self.assertTrue(cfg["nnp2"]["require_secure_ctrl"])


if __name__ == "__main__":
    unittest.main()
