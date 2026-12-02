import asyncio
import json
from pathlib import Path
import struct
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
RELAY_DIR = REPO_ROOT / "relay"
if str(RELAY_DIR) not in sys.path:
    sys.path.insert(0, str(RELAY_DIR))

import relay_server  # noqa: E402


def _make_masked_ws_frame(opcode: int, payload: bytes, mask_key: bytes = b"\x12\x34\x56\x78") -> bytes:
    hdr = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        hdr.append(0x80 | n)
    elif n < 65536:
        hdr.append(0x80 | 126)
        hdr.extend(struct.pack("!H", n))
    else:
        hdr.append(0x80 | 127)
        hdr.extend(struct.pack("!Q", n))
    masked = bytes(payload[i] ^ mask_key[i % 4] for i in range(n))
    return bytes(hdr) + mask_key + masked


class _FakeWriter:
    def __init__(self):
        self.chunks: list[bytes] = []
        self.closed = False
        self._draining = False

    def write(self, data: bytes):
        self.chunks.append(data)

    async def drain(self):
        if self._draining:
            raise AssertionError("concurrent drain() detected")
        self._draining = True
        try:
            await asyncio.sleep(0.005)
        finally:
            self._draining = False

    def close(self):
        self.closed = True


class TestRelayServer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._orig_token = relay_server.AGENT_TOKEN
        self._orig_host_ws = relay_server.host_ws
        self._orig_host_meta = relay_server.host_meta
        self._orig_pending = dict(relay_server.pending_rpc)
        relay_server.AGENT_TOKEN = "test-secret-token"
        relay_server.host_ws = None
        relay_server.host_meta = {"hostname": "secret-pc", "ips": ["192.168.1.50"]}
        relay_server.pending_rpc.clear()

    def tearDown(self):
        relay_server.AGENT_TOKEN = self._orig_token
        relay_server.host_ws = self._orig_host_ws
        relay_server.host_meta = self._orig_host_meta
        relay_server.pending_rpc.clear()
        relay_server.pending_rpc.update(self._orig_pending)

    def test_unmask_ws_payload_matches_reference(self):
        mask = b"\xde\xad\xbe\xef"
        for size in (0, 1, 3, 4, 17, 65536, 65539, 140000):
            raw = bytes((i * 31) & 0xFF for i in range(size))
            masked = bytes(raw[i] ^ mask[i % 4] for i in range(size))
            self.assertEqual(relay_server._unmask_ws_payload(masked, mask), raw)

    async def test_ws_send_frame_serializes_concurrent_drains(self):
        writer = _FakeWriter()
        await asyncio.gather(*(
            relay_server.ws_send_frame(writer, 0x1, f"msg-{i}".encode())
            for i in range(10)
        ))
        self.assertEqual(len(writer.chunks), 10)

    async def test_ws_recv_frame_rejects_oversized_length(self):
        reader = asyncio.StreamReader()
        oversized = relay_server.MAX_WS_FRAME_BYTES + 1
        hdr = bytes([0x82, 0x7F]) + struct.pack("!Q", oversized)
        reader.feed_data(hdr)
        reader.feed_eof()
        with self.assertRaises(ValueError):
            await relay_server.ws_recv_frame(reader)

    async def test_read_http_message_bounds_and_truncation(self):
        for raw_req in (
            b"POST /nn/api/ping HTTP/1.1\r\nContent-Length: not-a-num\r\n\r\n",
            b"POST /nn/api/ping HTTP/1.1\r\nContent-Length: -5\r\n\r\n",
            f"POST /nn/api/ping HTTP/1.1\r\nContent-Length: {relay_server.MAX_HTTP_BODY_BYTES + 1}\r\n\r\n".encode(),
            b"POST /nn/api/ping HTTP/1.1\r\nContent-Length: 10\r\n\r\nabc",
        ):
            reader = asyncio.StreamReader()
            reader.feed_data(raw_req)
            reader.feed_eof()
            res = await relay_server.read_http_message(reader)
            self.assertIsNone(res, f"Expected None for {raw_req!r}")

    async def test_pipelined_ws_upgrade_preserves_leftover_frame(self):
        reg_msg = json.dumps({"type": "register", "hostname": "my-pc"}).encode("utf-8")
        ws_frames = _make_masked_ws_frame(0x1, reg_msg) + _make_masked_ws_frame(0x8, b"")
        upgrade_req = (
            b"GET /nn/ws-host?token=test-secret-token HTTP/1.1\r\n"
            b"Host: relay.local\r\n"
            b"Upgrade: websocket\r\n"
            b"Connection: Upgrade\r\n"
            b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n"
            + ws_frames
        )
        reader = asyncio.StreamReader()
        reader.feed_data(upgrade_req)
        reader.feed_eof()

        msg = await relay_server.read_http_message(reader)
        self.assertIsNotNone(msg)
        method, target, headers, body, leftover, _ = msg
        self.assertTrue(leftover, "Expected pipelined WebSocket bytes in leftover")

        writer = _FakeWriter()
        await relay_server.handle_nn_http(method, target, headers, body, reader, writer, leftover=leftover)
        self.assertEqual(relay_server.host_meta.get("hostname"), "my-pc")

    async def test_host_disconnect_fails_pending_rpc_immediately(self):
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        fut = asyncio.get_running_loop().create_future()
        relay_server.pending_rpc["req-1"] = fut

        reader.feed_data(_make_masked_ws_frame(0x8, b""))
        reader.feed_eof()
        await relay_server.handle_ws_host(
            reader,
            writer,
            {"sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ=="},
            {"token": ["test-secret-token"]},
        )
        self.assertTrue(fut.done())
        with self.assertRaises(ConnectionError):
            fut.result()
        self.assertEqual(relay_server.pending_rpc, {})

    async def test_relay_status_redacts_host_meta_without_token(self):
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        await relay_server.handle_nn_http("GET", "/nn/relay-status", {}, b"", reader, writer)
        raw_resp = b"".join(writer.chunks)
        body = json.loads(raw_resp.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
        self.assertTrue(body["ok"])
        self.assertNotIn("host", body)

        writer2 = _FakeWriter()
        await relay_server.handle_nn_http(
            "GET", "/nn/relay-status", {"x-nn-token": "test-secret-token"}, b"", reader, writer2
        )
        raw_resp2 = b"".join(writer2.chunks)
        body2 = json.loads(raw_resp2.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
        self.assertEqual(body2["host"]["hostname"], "secret-pc")

    async def test_api_fails_closed_when_token_empty(self):
        relay_server.AGENT_TOKEN = ""
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        await relay_server.handle_nn_http("GET", "/nn/api/health", {}, b"", reader, writer)
        raw_resp = b"".join(writer.chunks)
        self.assertTrue(raw_resp.startswith(b"HTTP/1.1 401 Unauthorized"))

    async def test_non_ascii_token_is_rejected_not_crashing(self):
        # compare_digest 对含非 ASCII 字符的 str 会抛 TypeError；必须按字节比较并返回 401
        self.assertFalse(relay_server._check_ws_auth({"x-nn-token": "令牌"}, {}))
        self.assertFalse(relay_server._check_ws_auth({}, {"token": ["tést"]}))
        self.assertTrue(relay_server._check_ws_auth({"x-nn-token": "test-secret-token"}, {}))
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        await relay_server.handle_nn_http("GET", "/nn/api/health", {"x-nn-token": "令牌"}, b"", reader, writer)
        self.assertTrue(b"".join(writer.chunks).startswith(b"HTTP/1.1 401 Unauthorized"))


if __name__ == "__main__":
    unittest.main()
