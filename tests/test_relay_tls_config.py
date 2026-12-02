import importlib
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
HOST_DIR = REPO_ROOT / "host"
if str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))


class TestRelayTlsConfig(unittest.TestCase):
    def _load_nn_config(self, env: dict[str, str]):
        with mock.patch.dict(os.environ, env, clear=False):
            import nn_config
            return importlib.reload(nn_config)

    def test_default_keeps_self_signed_compat(self):
        with tempfile.TemporaryDirectory() as tmp:
            nn_config = self._load_nn_config({"NN_DATA_DIR": str(Path(tmp) / "data")})
            ctx, verified = nn_config.build_relay_ssl_context({"host": "1.2.3.4", "port": 34433})
            self.assertFalse(verified)
            self.assertFalse(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode, ssl.CERT_NONE)

    def test_insecure_tls_false_enables_system_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            nn_config = self._load_nn_config({
                "NN_DATA_DIR": str(Path(tmp) / "data"),
                "NN_RELAY_INSECURE_TLS": "false",
            })
            self.assertIs(nn_config.CONFIG["relay"]["insecure_tls"], False)
            ctx, verified = nn_config.build_relay_ssl_context(nn_config.CONFIG["relay"])
            self.assertTrue(verified)
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_ca_file_enables_verification_automatically(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data_dir = tmp_path / "data"
            nn_config = self._load_nn_config({"NN_DATA_DIR": str(data_dir)})
            nn_config.ensure_tls_certs()
            ca_cert = data_dir / "certs" / "nn_ca_cert.pem"
            if not ca_cert.exists():
                self.skipTest("cryptography not installed in test environment")

            ctx, verified = nn_config.build_relay_ssl_context({
                "host": "127.0.0.1",
                "port": 34433,
                "insecure_tls": None,
                "ca_file": str(ca_cert),
            })
            self.assertTrue(verified)
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_missing_ca_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            nn_config = self._load_nn_config({"NN_DATA_DIR": str(Path(tmp) / "data")})
            with self.assertRaises(FileNotFoundError):
                nn_config.build_relay_ssl_context({
                    "host": "127.0.0.1",
                    "port": 34433,
                    "insecure_tls": None,
                    "ca_file": str(Path(tmp) / "nonexistent.crt"),
                })

    def test_explicit_insecure_true_overrides_ca_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            nn_config = self._load_nn_config({"NN_DATA_DIR": str(Path(tmp) / "data")})
            ctx, verified = nn_config.build_relay_ssl_context({
                "host": "127.0.0.1",
                "port": 34433,
                "insecure_tls": True,
                "ca_file": str(Path(tmp) / "ignored.crt"),
            })
            self.assertFalse(verified)
            self.assertEqual(ctx.verify_mode, ssl.CERT_NONE)

    def test_env_overrides_relay_tls_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_file = tmp_path / "config.json"
            cfg_file.write_text(json.dumps({"data_dir": str(tmp_path / "data")}), encoding="utf-8")
            nn_config = self._load_nn_config({
                "NN_CONFIG": str(cfg_file),
                "NN_RELAY_HOST": "relay.example.com",
                "NN_RELAY_INSECURE_TLS": "0",
                "NN_RELAY_CA_FILE": "certs/relay.crt",
            })
            self.assertEqual(nn_config.CONFIG["relay"]["host"], "relay.example.com")
            self.assertIs(nn_config.CONFIG["relay"]["insecure_tls"], False)
            self.assertEqual(nn_config.CONFIG["relay"]["ca_file"], "certs/relay.crt")


if __name__ == "__main__":
    unittest.main()
