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


def _make_masked_ws_frame(
    opcode: int,
    payload: bytes,
    mask_key: bytes = b"\x12\x34\x56\x78",
    fin: bool = True,
) -> bytes:
    hdr = bytearray([(0x80 if fin else 0x00) | (opcode & 0x0F)])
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

    def is_closing(self) -> bool:
        return self.closed

    async def wait_closed(self):
        self.waited = True


class _FakeServer:
    def __init__(self):
        self.closed = False
        self.waited = False

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.waited = True


class TestRelayServer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._orig_token = relay_server.AGENT_TOKEN
        self._orig_host_ws = relay_server.host_ws
        self._orig_stream_host_ws = relay_server.stream_host_ws
        self._orig_host_meta = relay_server.host_meta
        self._orig_pending = dict(relay_server.pending_rpc)
        self._orig_control_clients = dict(relay_server.control_clients)
        self._orig_stream_clients = dict(relay_server.stream_clients)
        self._orig_active_writers = set(relay_server._active_writers)
        relay_server.AGENT_TOKEN = "test-secret-token"
        relay_server.host_ws = None
        relay_server.stream_host_ws = None
        relay_server.host_meta = {"hostname": "secret-pc", "ips": ["192.168.1.50"]}
        relay_server.pending_rpc.clear()
        relay_server.control_clients.clear()
        relay_server.stream_clients.clear()
        relay_server._active_writers.clear()

    def tearDown(self):
        relay_server.AGENT_TOKEN = self._orig_token
        relay_server.host_ws = self._orig_host_ws
        relay_server.stream_host_ws = self._orig_stream_host_ws
        relay_server.host_meta = self._orig_host_meta
        relay_server.pending_rpc.clear()
        relay_server.pending_rpc.update(self._orig_pending)
        relay_server.control_clients.clear()
        relay_server.control_clients.update(self._orig_control_clients)
        relay_server.stream_clients.clear()
        relay_server.stream_clients.update(self._orig_stream_clients)
        relay_server._active_writers.clear()
        relay_server._active_writers.update(self._orig_active_writers)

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

    async def test_healthz_unauthenticated_and_redacted(self):
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        await relay_server.handle_nn_http("GET", "/nn/healthz", {}, b"", reader, writer)
        raw_resp = b"".join(writer.chunks)
        hdrs_raw, body_raw = raw_resp.split(b"\r\n\r\n", 1)
        self.assertTrue(hdrs_raw.startswith(b"HTTP/1.1 200 OK"))
        self.assertIn(b"Cache-Control: no-store", hdrs_raw)
        body = json.loads(body_raw.decode("utf-8"))
        self.assertEqual(body, {"ok": True, "host_connected": False})
        self.assertNotIn(b"secret-pc", raw_resp)
        self.assertNotIn(b"192.168.1.50", raw_resp)
        self.assertNotIn(b"test-secret-token", raw_resp)

    async def test_healthz_reports_host_connected_without_leaking_metadata(self):
        relay_server.host_ws = _FakeWriter()
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        await relay_server.handle_nn_http(
            "GET",
            "/nn/healthz",
            {"x-nn-token": "test-secret-token"},
            b"",
            reader,
            writer,
        )
        raw_resp = b"".join(writer.chunks)
        self.assertTrue(raw_resp.startswith(b"HTTP/1.1 200 OK"))
        body = json.loads(raw_resp.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
        self.assertEqual(body, {"ok": True, "host_connected": True})
        self.assertNotIn(b"secret-pc", raw_resp)
        self.assertNotIn(b"192.168.1.50", raw_resp)

    async def test_healthz_head_and_method_not_allowed(self):
        reader = asyncio.StreamReader()
        writer_head = _FakeWriter()
        await relay_server.handle_nn_http("HEAD", "/nn/healthz", {}, b"", reader, writer_head)
        raw_head = b"".join(writer_head.chunks)
        hdrs_raw, body_raw = raw_head.split(b"\r\n\r\n", 1)
        self.assertTrue(hdrs_raw.startswith(b"HTTP/1.1 200 OK"))
        self.assertEqual(body_raw, b"")

        writer_post = _FakeWriter()
        await relay_server.handle_nn_http("POST", "/nn/healthz", {}, b"", reader, writer_post)
        raw_post = b"".join(writer_post.chunks)
        self.assertTrue(raw_post.startswith(b"HTTP/1.1 405 Method Not Allowed"))
        self.assertIn(b"Allow: GET, HEAD", raw_post)

    async def test_shutdown_relay_closes_server_and_all_connections(self):
        server = _FakeServer()
        host_writer = _FakeWriter()
        stream_host_writer = _FakeWriter()
        ctrl_writer = _FakeWriter()
        stream_writer = _FakeWriter()
        extra_writer = _FakeWriter()

        relay_server.host_ws = host_writer
        relay_server.stream_host_ws = stream_host_writer
        relay_server.control_clients["cid-1"] = ctrl_writer
        slot = relay_server.StreamClientSlot(stream_writer, 0, 1280, 70, 60)
        relay_server.stream_clients[slot] = True
        relay_server._active_writers.add(extra_writer)

        fut = asyncio.get_running_loop().create_future()
        relay_server.pending_rpc["req-shutdown"] = fut

        await relay_server.shutdown_relay(server, wait_timeout=1.0)

        self.assertTrue(server.closed)
        self.assertTrue(server.waited)
        self.assertTrue(fut.done())
        with self.assertRaises(ConnectionError):
            fut.result()
        self.assertTrue(slot.event.is_set())
        for w in (host_writer, stream_host_writer, ctrl_writer, stream_writer, extra_writer):
            self.assertTrue(w.closed)
            self.assertTrue(getattr(w, "waited", False))
        self.assertIsNone(relay_server.host_ws)
        self.assertIsNone(relay_server.stream_host_ws)
        self.assertEqual(relay_server.control_clients, {})
        self.assertEqual(relay_server.stream_clients, {})
        self.assertEqual(relay_server._active_writers, set())
        self.assertEqual(relay_server.pending_rpc, {})

    async def test_install_and_restore_shutdown_signals(self):
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        restore = relay_server._install_shutdown_signals(loop, stop_event)
        try:
            self.assertFalse(stop_event.is_set())
        finally:
            restore()

    async def test_ws_recv_frame_rejects_excessive_empty_fragments(self):
        reader = asyncio.StreamReader()
        first = _make_masked_ws_frame(0x1, b"", fin=False)
        cont = _make_masked_ws_frame(0x0, b"", fin=False)
        reader.feed_data(first + cont * relay_server.MAX_WS_FRAGMENTS)
        reader.feed_eof()
        with self.assertRaises(ValueError):
            await relay_server.ws_recv_frame(reader)

    async def test_ws_recv_frame_preserves_fragments_across_interleaved_ping(self):
        reader = asyncio.StreamReader()
        pings: list[bytes] = []

        async def _on_ping(p: bytes):
            pings.append(p)

        frames = (
            _make_masked_ws_frame(0x1, b"hello ", fin=False)
            + _make_masked_ws_frame(0x9, b"hb", fin=True)
            + _make_masked_ws_frame(0x0, b"world", fin=True)
        )
        reader.feed_data(frames)
        reader.feed_eof()
        opcode, payload = await relay_server.ws_recv_frame(reader, on_ping=_on_ping)
        self.assertEqual(opcode, 0x1)
        self.assertEqual(payload, b"hello world")
        self.assertEqual(pings, [b"hb"])

    async def test_upgrade_ws_rejects_missing_or_non_ascii_key(self):
        for bad_headers in (
            {},
            {"sec-websocket-key": ""},
            {"sec-websocket-key": "非ASCII键"},
            {"sec-websocket-key": "abc\r\nX-Evil: 1"},
        ):
            writer = _FakeWriter()
            ok = await relay_server._upgrade_ws(writer, bad_headers)
            self.assertFalse(ok)
            self.assertTrue(b"".join(writer.chunks).startswith(b"HTTP/1.1 400 Bad Request"))

    async def test_rpc_rejects_path_traversal_and_oversized_body(self):
        relay_server.host_ws = _FakeWriter()
        reader = asyncio.StreamReader()
        auth = {"x-nn-token": "test-secret-token"}
        for bad_path in (
            "/nn/api/../pair",
            "/nn/api/%2e%2e/pair",
            "/nn/api/%252e%252e/pair",
            "/nn/api/..\\pair",
            "/nn/api/files/../../pair",
        ):
            writer = _FakeWriter()
            await relay_server.handle_nn_http("GET", bad_path, auth, b"", reader, writer)
            self.assertTrue(
                b"".join(writer.chunks).startswith(b"HTTP/1.1 400 Bad Request"),
                f"Expected 400 for {bad_path}",
            )
        self.assertEqual(relay_server.host_ws.chunks, [])

        orig_limit = relay_server.MAX_RPC_BODY_BYTES
        try:
            relay_server.MAX_RPC_BODY_BYTES = 16
            writer_big = _FakeWriter()
            await relay_server.handle_nn_http("POST", "/nn/api/files/upload", auth, b"x" * 17, reader, writer_big)
            self.assertTrue(b"".join(writer_big.chunks).startswith(b"HTTP/1.1 413 Payload Too Large"))
            self.assertEqual(relay_server.host_ws.chunks, [])
        finally:
            relay_server.MAX_RPC_BODY_BYTES = orig_limit

    async def test_read_http_message_total_deadline_stops_slowloris(self):
        reader = asyncio.StreamReader()

        async def _drip():
            for b in b"GET /nn/healthz HTTP/1.1\r\nHost: x\r\n\r\n":
                # 间隔需明显大于 Windows 默认 15.625ms 计时器分辨率，避免同 tick 批量就绪
                await asyncio.sleep(0.04)
                reader.feed_data(bytes([b]))

        drip_task = asyncio.create_task(_drip())
        try:
            with self.assertRaises(asyncio.TimeoutError):
                await relay_server.read_http_message(reader, timeout_s=0.12)
        finally:
            drip_task.cancel()
            await asyncio.gather(drip_task, return_exceptions=True)

    async def test_malformed_json_does_not_disconnect_host_or_control_ws(self):
        reader = asyncio.StreamReader()
        writer = _FakeWriter()
        reg_msg = json.dumps({"type": "register", "hostname": "survived-pc"}).encode("utf-8")
        reader.feed_data(
            _make_masked_ws_frame(0x1, b"{not-json")
            + _make_masked_ws_frame(0x1, b"[1,2,3]")
            + _make_masked_ws_frame(0x1, reg_msg)
            + _make_masked_ws_frame(0x8, b"")
        )
        reader.feed_eof()
        await relay_server.handle_ws_host(
            reader,
            writer,
            {"sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ=="},
            {"token": ["test-secret-token"]},
        )
        self.assertEqual(relay_server.host_meta.get("hostname"), "survived-pc")

        host_writer = _FakeWriter()
        relay_server.host_ws = host_writer
        c_reader = asyncio.StreamReader()
        c_writer = _FakeWriter()
        c_reader.feed_data(
            _make_masked_ws_frame(0x1, b"not-json")
            + _make_masked_ws_frame(0x1, b"null")
            + _make_masked_ws_frame(0x1, b'{"t":"key","k":"ENTER","ev":"tap"}')
            + _make_masked_ws_frame(0x8, b"")
        )
        c_reader.feed_eof()
        await relay_server.handle_ws_control(
            c_reader,
            c_writer,
            {"sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ=="},
            {"token": ["test-secret-token"]},
        )
        self.assertEqual(len(host_writer.chunks), 1)
        self.assertIn(b'"ENTER"', host_writer.chunks[0])

    async def test_send_http_response_sanitizes_crlf_and_non_ascii_headers(self):
        writer = _FakeWriter()
        relay_server.send_http_response(
            writer,
            200,
            "application/json\r\nX-Bad: 1",
            b"{}",
            extra_headers={
                "X-Safe": "ok\r\nSet-Cookie: evil=1",
                "Bad\r\nHeader": "drop-me",
                "X-Unicode": "中文值-ok",
            },
        )
        raw = b"".join(writer.chunks)
        hdrs_raw = raw.split(b"\r\n\r\n", 1)[0]
        self.assertNotIn(b"\r\nX-Bad:", hdrs_raw)
        self.assertNotIn(b"\r\nSet-Cookie:", hdrs_raw)
        self.assertNotIn(b"drop-me", hdrs_raw)
        self.assertIn(b"X-Unicode: -ok", hdrs_raw)

    async def test_ca_crt_missing_returns_404_json(self):
        orig_cert = relay_server.CERT_FILE
        try:
            relay_server.CERT_FILE = str(REPO_ROOT / "relay" / "certs" / "__nonexistent__.crt")
            reader = asyncio.StreamReader()
            writer = _FakeWriter()
            await relay_server.handle_nn_http("GET", "/nn/ca.crt", {}, b"", reader, writer)
            self.assertTrue(b"".join(writer.chunks).startswith(b"HTTP/1.1 404 Not Found"))
        finally:
            relay_server.CERT_FILE = orig_cert

    async def test_client_and_pending_rpc_limits(self):
        orig_ctrl = relay_server.MAX_CONTROL_CLIENTS
        orig_rpc = relay_server.MAX_PENDING_RPC
        try:
            relay_server.MAX_CONTROL_CLIENTS = 1
            relay_server.control_clients["existing"] = _FakeWriter()
            w_ctrl = _FakeWriter()
            await relay_server.handle_ws_control(
                asyncio.StreamReader(),
                w_ctrl,
                {"sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ=="},
                {"token": ["test-secret-token"]},
            )
            self.assertTrue(b"".join(w_ctrl.chunks).startswith(b"HTTP/1.1 503 Service Unavailable"))

            relay_server.MAX_PENDING_RPC = 1
            relay_server.host_ws = _FakeWriter()
            relay_server.pending_rpc["busy"] = asyncio.get_running_loop().create_future()
            w_rpc = _FakeWriter()
            await relay_server.handle_nn_http(
                "GET",
                "/nn/api/info",
                {"x-nn-token": "test-secret-token"},
                b"",
                asyncio.StreamReader(),
                w_rpc,
            )
            self.assertTrue(b"".join(w_rpc.chunks).startswith(b"HTTP/1.1 503 Service Unavailable"))
        finally:
            relay_server.MAX_CONTROL_CLIENTS = orig_ctrl
            relay_server.MAX_PENDING_RPC = orig_rpc


if __name__ == "__main__":
    unittest.main()
