import asyncio
import base64
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import posixpath
import signal
import socket
import ssl
import struct
import time
from typing import Optional
import urllib.parse
import uuid
import secrets
import weakref

LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = int(os.environ.get("NN_RELAY_PORT", "34433"))
_HERE = Path(__file__).resolve().parent
# 可选：把非 /nn 的流量透传给同机的 Tailscale derper（与它共用 443 等端口时用）；不设则直接断开
DERP_HOST = "127.0.0.1"
DERP_PORT = int(os.environ.get("NN_DERP_PORT", "0") or 0)
CERT_FILE = os.environ.get("NN_CERT_FILE", str(_HERE / "certs" / "relay.crt"))
KEY_FILE = os.environ.get("NN_KEY_FILE", str(_HERE / "certs" / "relay.key"))
PWA_ROOT = Path(os.environ.get("NN_PWA_ROOT", str(_HERE.parent / "web"))).resolve()
# 必填：与主机 data/certs/agent_token.txt 相同的令牌
AGENT_TOKEN = os.environ.get("NN_TOKEN", "").strip()

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WS_FRAME_BYTES = 32 * 1024 * 1024
MAX_WS_FRAGMENTS = 1024
MAX_WS_CONTROL_FRAMES = 128
MAX_HTTP_BODY_BYTES = 64 * 1024 * 1024
MAX_RPC_BODY_BYTES = 22 * 1024 * 1024
MAX_CONTROL_CLIENTS = 64
MAX_STREAM_CLIENTS = 32
MAX_PENDING_RPC = 256

FLAG_UNCHANGED = 0x01
FLAG_KEYFRAME = 0x02
FLAG_DELTA = 0x04

_writer_locks: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _get_writer_lock(writer: asyncio.StreamWriter) -> asyncio.Lock:
    lock = _writer_locks.get(writer)
    if lock is None:
        lock = asyncio.Lock()
        _writer_locks[writer] = lock
    return lock


class _PrefixedReader:
    """Prepends already-buffered bytes ahead of an asyncio.StreamReader (e.g. after HTTP upgrade)."""

    def __init__(self, reader: asyncio.StreamReader, prefix: bytes):
        self._reader = reader
        self._buf = bytearray(prefix)

    async def readexactly(self, n: int) -> bytes:
        if n <= 0:
            return b""
        if self._buf:
            if len(self._buf) >= n:
                out = bytes(self._buf[:n])
                del self._buf[:n]
                return out
            head = bytes(self._buf)
            self._buf.clear()
            tail = await self._reader.readexactly(n - len(head))
            return head + tail
        return await self._reader.readexactly(n)


def _parse_int(val, default: int, lo: Optional[int] = None, hi: Optional[int] = None) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        num = default
    if lo is not None:
        num = max(lo, num)
    if hi is not None:
        num = min(hi, num)
    return num


def _unmask_ws_payload(payload: bytes, mask_key: bytes) -> bytes:
    n = len(payload)
    if not n:
        return b""
    if n <= 65536:
        full_mask = (mask_key * ((n // 4) + 1))[:n]
        return (int.from_bytes(payload, "big") ^ int.from_bytes(full_mask, "big")).to_bytes(n, "big")
    chunk_size = 65536  # multiple of 4 so mask alignment stays constant
    chunk_mask = int.from_bytes(mask_key * (chunk_size // 4), "big")
    out = bytearray(n)
    for off in range(0, n, chunk_size):
        chunk = payload[off : off + chunk_size]
        clen = len(chunk)
        if clen == chunk_size:
            out[off : off + clen] = (int.from_bytes(chunk, "big") ^ chunk_mask).to_bytes(clen, "big")
        else:
            tail_mask = (mask_key * ((clen // 4) + 1))[:clen]
            out[off : off + clen] = (int.from_bytes(chunk, "big") ^ int.from_bytes(tail_mask, "big")).to_bytes(clen, "big")
    return bytes(out)


class StreamClientSlot:
    def __init__(self, writer: asyncio.StreamWriter, display_index: int, max_width: int, quality: int, fps: int):
        self.writer = writer
        self.display_index = display_index
        self.max_width = max_width
        self.quality = quality
        self.fps = fps
        self.pending: Optional[bytes] = None
        self.pending_flags: int = 0
        self.awaiting_keyframe: bool = False
        self.event = asyncio.Event()


host_ws: Optional[asyncio.StreamWriter] = None
host_meta: dict = {}
pending_rpc: dict[str, asyncio.Future] = {}
control_clients: dict[str, asyncio.StreamWriter] = {}

stream_host_ws: Optional[asyncio.StreamWriter] = None
stream_clients: dict[StreamClientSlot, bool] = {}
active_stream_disp: int = 0
latest_keyframe_pkt: Optional[bytes] = None
latest_keyframe_ts: float = 0.0
latest_keyframe_disp: int = 0
last_kf_req_ts: float = 0.0
_active_writers: set[asyncio.StreamWriter] = set()


def set_nodelay(writer: asyncio.StreamWriter) -> None:
    try:
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            is_closing = getattr(writer, "is_closing", None)
            if not (callable(is_closing) and is_closing()):
                writer.close()
        except Exception:
            pass


async def ws_send_frame(writer: asyncio.StreamWriter, opcode: int, payload: bytes):
    length = len(payload)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    frame = bytes(header) + payload
    async with _get_writer_lock(writer):
        writer.write(frame)
        await writer.drain()


async def ws_recv_frame(reader, on_ping=None):
    fragments = []
    final_opcode = None
    total_len = 0
    ctrl_frames = 0
    while True:
        hdr = await reader.readexactly(2)
        b1, b2 = hdr[0], hdr[1]
        fin = (b1 & 0x80) != 0
        opcode = b1 & 0x0F
        masked = (b2 & 0x80) != 0
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
        is_control = opcode >= 0x8
        if is_control and (not fin or length > 125):
            raise ValueError(f"Invalid WebSocket control frame: opcode={opcode}, fin={fin}, length={length}")
        if length > MAX_WS_FRAME_BYTES:
            raise ValueError(f"WebSocket frame too large: {length}")
        mask_key = await reader.readexactly(4) if masked else b""
        payload = await reader.readexactly(length) if length else b""
        if masked and payload:
            payload = _unmask_ws_payload(payload, mask_key)

        if opcode == 0x8:  # close
            return 0x8, b""
        if opcode == 0x9:  # ping
            ctrl_frames += 1
            if ctrl_frames > MAX_WS_CONTROL_FRAMES:
                raise ValueError("Too many WebSocket control frames")
            if not fragments:
                return 0x9, payload
            if on_ping is not None:
                await on_ping(payload)
            continue
        if opcode == 0xA:  # pong
            ctrl_frames += 1
            if ctrl_frames > MAX_WS_CONTROL_FRAMES:
                raise ValueError("Too many WebSocket control frames")
            continue
        if final_opcode is None:
            if opcode == 0x0:
                raise ValueError("Unexpected WebSocket continuation frame")
            final_opcode = opcode
        elif opcode != 0x0:
            raise ValueError(f"Expected continuation frame, got opcode={opcode}")
        if len(fragments) >= MAX_WS_FRAGMENTS:
            raise ValueError(f"Too many WebSocket fragments: >{MAX_WS_FRAGMENTS}")
        total_len += length
        if total_len > MAX_WS_FRAME_BYTES:
            raise ValueError(f"WebSocket message too large: {total_len}")
        fragments.append(payload)
        if fin:
            return final_opcode, b"".join(fragments)


def _check_ws_auth(headers: dict, query: dict) -> bool:
    tok = (headers.get("x-nn-token", "") or query.get("token", [""])[0]).strip()
    # 按字节比较：compare_digest 遇到含非 ASCII 字符的 str 会抛 TypeError
    return bool(AGENT_TOKEN) and bool(tok) and secrets.compare_digest(tok.encode("utf-8"), AGENT_TOKEN.encode("utf-8"))


def _validate_ws_key(headers: dict) -> Optional[str]:
    key = (headers.get("sec-websocket-key") or "").strip()
    if not key or len(key) > 256 or not key.isascii():
        return None
    if any(ch in key for ch in ("\r", "\n", " ", "\t")):
        return None
    return key


async def _upgrade_ws(writer: asyncio.StreamWriter, headers: dict) -> bool:
    key = _validate_ws_key(headers)
    if key is None:
        writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 25\r\nConnection: close\r\n\r\nInvalid Sec-WebSocket-Key")
        await writer.drain()
        return False
    accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
    resp = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    ).encode("ascii")
    writer.write(resp)
    await writer.drain()
    return True


def _is_safe_rpc_path(raw_target_path: str) -> bool:
    if not raw_target_path or not raw_target_path.startswith("/nn/api/"):
        return False
    low = raw_target_path.lower()
    if any(bad in low for bad in ("\\", "%5c", "%2e", "%2f", "%00")):
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_target_path):
        return False
    decoded_once = urllib.parse.unquote(raw_target_path)
    decoded_twice = urllib.parse.unquote(decoded_once)
    for cand in (raw_target_path, decoded_once, decoded_twice):
        if any(ch in cand for ch in ("\\", "?", "#", "\x00")):
            return False
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cand):
            return False
        if not cand.startswith("/nn/api/"):
            return False
        segs = cand.split("/")
        if any(seg in (".", "..") for seg in segs):
            return False
        norm = posixpath.normpath(cand[3:])
        if not (norm == "/api" or norm.startswith("/api/")):
            return False
    return True


def _sanitize_header_name(name: object) -> Optional[str]:
    s = str(name).strip()
    if not s or not s.isascii():
        return None
    for ch in s:
        if ord(ch) <= 0x20 or ord(ch) >= 0x7F or ch in ":()<>@,;\\\"/[]?={}":
            return None
    return s


def _sanitize_header_value(val: object) -> str:
    s = str(val).replace("\r", "").replace("\n", "").replace("\x00", "")
    return s.encode("latin-1", "ignore").decode("latin-1")


async def _notify_stream_sub(force_kf: bool = False) -> None:
    global active_stream_disp
    if stream_host_ws is None:
        return
    cnt = len(stream_clients)
    if cnt > 0:
        last_slot = list(stream_clients.keys())[-1]
        active_stream_disp = last_slot.display_index
        msg = {
            "type": "sub",
            "count": cnt,
            "display_index": last_slot.display_index,
            "max_width": last_slot.max_width,
            "quality": last_slot.quality,
            "fps": last_slot.fps,
            "keyframe": bool(force_kf),
        }
    else:
        msg = {"type": "sub", "count": 0}
    try:
        await ws_send_frame(stream_host_ws, 0x1, json.dumps(msg).encode("utf-8"))
    except Exception:
        pass


async def _request_stream_keyframe_throttled() -> None:
    global last_kf_req_ts
    if stream_host_ws is None:
        return
    now = time.monotonic()
    if (now - last_kf_req_ts) < 0.12:
        return
    last_kf_req_ts = now
    try:
        await ws_send_frame(stream_host_ws, 0x1, b'{"type":"keyframe"}')
    except Exception:
        pass


async def handle_ws_host(reader, writer: asyncio.StreamWriter, headers: dict, query: dict):
    global host_ws, host_meta
    if not _check_ws_auth(headers, query):
        writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nUnauthorized")
        await writer.drain()
        return

    if not await _upgrade_ws(writer, headers):
        return
    old_ws = host_ws
    host_ws = writer
    if old_ws is not None and old_ws is not writer:
        try:
            old_ws.close()
        except Exception:
            pass
    try:
        while True:
            opcode, payload = await ws_recv_frame(
                reader, on_ping=lambda p: ws_send_frame(writer, 0xA, p)
            )
            if opcode == 0x8:
                break
            if opcode == 0x9:
                await ws_send_frame(writer, 0xA, payload)
                continue
            if opcode == 0x1:
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                if mtype == "register":
                    host_meta = msg
                elif mtype == "rpc_resp":
                    rid = msg.get("id")
                    fut = pending_rpc.pop(rid, None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                elif mtype == "ctrl_resp":
                    cid = msg.get("cid")
                    c_writer = control_clients.get(cid)
                    inner = msg.get("msg")
                    if c_writer is not None and inner is not None:
                        try:
                            await ws_send_frame(c_writer, 0x1, json.dumps(inner).encode("utf-8"))
                        except Exception:
                            pass
    except Exception:
        pass
    finally:
        if host_ws is writer:
            host_ws = None
            for rid, fut in list(pending_rpc.items()):
                pending_rpc.pop(rid, None)
                if not fut.done():
                    fut.set_exception(ConnectionError("Host agent disconnected"))


async def handle_ws_stream_host(reader, writer: asyncio.StreamWriter, headers: dict, query: dict):
    global stream_host_ws, latest_keyframe_pkt, latest_keyframe_ts, latest_keyframe_disp
    if not _check_ws_auth(headers, query):
        writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nUnauthorized")
        await writer.drain()
        return

    if not await _upgrade_ws(writer, headers):
        return
    old_ws = stream_host_ws
    stream_host_ws = writer
    if old_ws is not None and old_ws is not writer:
        try:
            old_ws.close()
        except Exception:
            pass
    if stream_clients:
        await _notify_stream_sub(force_kf=True)

    try:
        while True:
            opcode, payload = await ws_recv_frame(
                reader, on_ping=lambda p: ws_send_frame(writer, 0xA, p)
            )
            if opcode == 0x8:
                break
            if opcode == 0x9:
                await ws_send_frame(writer, 0xA, payload)
                continue
            if opcode == 0x2 and len(payload) >= 26 and payload[:4] == b"NNF2":
                flags = payload[21]
                if flags == FLAG_KEYFRAME:
                    latest_keyframe_pkt = payload
                    latest_keyframe_ts = time.monotonic()
                    latest_keyframe_disp = active_stream_disp

                need_kf_req = False
                for slot in list(stream_clients.keys()):
                    if slot.awaiting_keyframe and flags != FLAG_KEYFRAME:
                        continue
                    if flags == FLAG_KEYFRAME:
                        slot.awaiting_keyframe = False
                        slot.pending = payload
                        slot.pending_flags = flags
                        slot.event.set()
                    elif slot.pending is None:
                        slot.pending = payload
                        slot.pending_flags = flags
                        slot.event.set()
                    else:
                        # Previous packet hasn't been drained yet due to client link backpressure
                        if flags == FLAG_UNCHANGED and slot.pending_flags in (FLAG_KEYFRAME, FLAG_DELTA):
                            # Keep unread image packet; ignore static heartbeat
                            continue
                        if slot.pending_flags in (FLAG_KEYFRAME, FLAG_DELTA) and flags == FLAG_DELTA:
                            # Delta chain would break if an unread image frame is overwritten
                            slot.awaiting_keyframe = True
                            slot.pending = None
                            slot.pending_flags = 0
                            need_kf_req = True
                        else:
                            slot.pending = payload
                            slot.pending_flags = flags
                            slot.event.set()

                if need_kf_req:
                    await _request_stream_keyframe_throttled()
    except Exception:
        pass
    finally:
        if stream_host_ws is writer:
            stream_host_ws = None


async def handle_ws_control(reader, writer: asyncio.StreamWriter, headers: dict, query: dict):
    global latest_keyframe_ts, active_stream_disp
    if not _check_ws_auth(headers, query):
        writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nUnauthorized")
        await writer.drain()
        return

    if len(control_clients) >= MAX_CONTROL_CLIENTS:
        send_http_response(
            writer, 503, "application/json", b'{"ok":false,"detail":"Too many control clients"}', keep_alive=False
        )
        await writer.drain()
        return

    if not await _upgrade_ws(writer, headers):
        return
    cid = str(uuid.uuid4())
    control_clients[cid] = writer
    try:
        while True:
            opcode, payload = await ws_recv_frame(
                reader, on_ping=lambda p: ws_send_frame(writer, 0xA, p)
            )
            if opcode == 0x8:
                break
            if opcode == 0x9:
                await ws_send_frame(writer, 0xA, payload)
                continue
            if opcode == 0x1:
                if host_ws is None:
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("t") == "stream_cfg":
                    latest_keyframe_ts = 0.0
                    for slot in list(stream_clients.keys()):
                        if "display_index" in msg:
                            slot.display_index = _parse_int(msg["display_index"], slot.display_index, lo=0)
                            active_stream_disp = slot.display_index
                        if "max_width" in msg:
                            slot.max_width = _parse_int(msg["max_width"], slot.max_width, lo=320, hi=2560)
                        if "quality" in msg:
                            slot.quality = _parse_int(msg["quality"], slot.quality, lo=25, hi=95)
                        if "fps" in msg:
                            slot.fps = _parse_int(msg["fps"], slot.fps, lo=10, hi=144)
                fwd = json.dumps({"type": "ctrl", "cid": cid, "msg": msg}).encode("utf-8")
                await ws_send_frame(host_ws, 0x1, fwd)
    except Exception:
        pass
    finally:
        control_clients.pop(cid, None)


def send_http_response(
    writer: asyncio.StreamWriter,
    status: int,
    content_type: str,
    body: bytes,
    extra_headers: dict = None,
    keep_alive: bool = True,
):
    reason = {
        200: "OK",
        204: "No Content",
        302: "Found",
        400: "Bad Request",
        401: "Unauthorized",
        404: "Not Found",
        405: "Method Not Allowed",
        413: "Payload Too Large",
        429: "Too Many Requests",
        500: "Internal Server Error",
        502: "Bad Gateway",
        503: "Service Unavailable",
    }.get(status, "OK")
    safe_ct = _sanitize_header_value(content_type) or "application/octet-stream"
    hdrs = [
        f"HTTP/1.1 {status} {reason}",
        f"Content-Type: {safe_ct}",
        f"Content-Length: {len(body)}",
        "Access-Control-Allow-Origin: *",
        "Access-Control-Allow-Headers: *",
        "Access-Control-Allow-Methods: GET, POST, OPTIONS",
        f"Connection: {'keep-alive' if keep_alive else 'close'}",
    ]
    if keep_alive:
        hdrs.append("Keep-Alive: timeout=60, max=2000")
    if extra_headers:
        skip = {"content-type", "content-length", "connection"}
        for k, v in extra_headers.items():
            clean_k = _sanitize_header_name(k)
            if clean_k is None or clean_k.lower() in skip:
                continue
            clean_v = _sanitize_header_value(v)
            hdrs.append(f"{clean_k}: {clean_v}")
    writer.write(("\r\n".join(hdrs) + "\r\n\r\n").encode("latin-1") + body)


async def handle_nn_http(
    method: str,
    full_path: str,
    headers: dict,
    body: bytes,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    leftover: bytes = b"",
) -> bool:
    parsed = urllib.parse.urlparse(full_path)
    path = parsed.path
    query = urllib.parse.parse_qs(parsed.query)
    keep_alive = headers.get("connection", "").lower() != "close"
    ws_reader = _PrefixedReader(reader, leftover) if leftover else reader

    if method == "OPTIONS":
        send_http_response(writer, 204, "text/plain", b"", keep_alive=keep_alive)
        await writer.drain()
        return keep_alive

    if path == "/nn/ws-host" and headers.get("upgrade", "").lower() == "websocket":
        await handle_ws_host(ws_reader, writer, headers, query)
        return False

    if path == "/nn/ws-stream-host" and headers.get("upgrade", "").lower() == "websocket":
        await handle_ws_stream_host(ws_reader, writer, headers, query)
        return False

    if path == "/nn/ws-control" and headers.get("upgrade", "").lower() == "websocket":
        await handle_ws_control(ws_reader, writer, headers, query)
        return False

    if path == "/nn/ws-stream" and headers.get("upgrade", "").lower() == "websocket":
        if not _check_ws_auth(headers, query):
            writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 12\r\n\r\nUnauthorized")
            await writer.drain()
            return False
        if len(stream_clients) >= MAX_STREAM_CLIENTS:
            send_http_response(
                writer, 503, "application/json", b'{"ok":false,"detail":"Too many stream clients"}', keep_alive=False
            )
            await writer.drain()
            return False
        if not await _upgrade_ws(writer, headers):
            return False
        if stream_host_ws is None:
            await ws_send_frame(writer, 0x8, b"")
            return False
        disp_idx = _parse_int(query.get("display_index", ["0"])[0], 0, lo=0)
        mw = _parse_int(query.get("max_width", ["1600"])[0], 1600, lo=320, hi=2560)
        qual = _parse_int(query.get("quality", ["70"])[0], 70, lo=25, hi=95)
        fps = _parse_int(query.get("fps", ["60"])[0], 60, lo=10, hi=144)

        slot = StreamClientSlot(writer, disp_idx, mw, qual, fps)
        stream_clients[slot] = True
        stop_ev = asyncio.Event()

        async def recv_ws_cfg():
            try:
                while not stop_ev.is_set():
                    opcode, payload = await ws_recv_frame(
                        ws_reader, on_ping=lambda p: ws_send_frame(writer, 0xA, p)
                    )
                    if opcode == 0x8:
                        break
                    if opcode == 0x9:
                        await ws_send_frame(writer, 0xA, payload)
                        continue
                    if opcode == 0x1:
                        try:
                            msg = json.loads(payload.decode("utf-8"))
                        except Exception:
                            continue
                        if not isinstance(msg, dict):
                            continue
                        t = msg.get("t")
                        if t == "stream_cfg":
                            if "display_index" in msg:
                                slot.display_index = _parse_int(msg["display_index"], slot.display_index, lo=0)
                            if "max_width" in msg:
                                slot.max_width = _parse_int(msg["max_width"], slot.max_width, lo=320, hi=2560)
                            if "quality" in msg:
                                slot.quality = _parse_int(msg["quality"], slot.quality, lo=25, hi=95)
                            if "fps" in msg:
                                slot.fps = _parse_int(msg["fps"], slot.fps, lo=10, hi=144)
                            await _notify_stream_sub(force_kf=True)
                        elif t == "keyframe":
                            await _request_stream_keyframe_throttled()
            except Exception:
                pass
            finally:
                stop_ev.set()
                slot.event.set()

        async def push_ws_frames():
            try:
                if (
                    latest_keyframe_pkt is not None
                    and (time.monotonic() - latest_keyframe_ts) <= 3.0
                    and latest_keyframe_disp == disp_idx
                ):
                    await ws_send_frame(writer, 0x2, latest_keyframe_pkt)
                await _notify_stream_sub(force_kf=True)
                while not stop_ev.is_set():
                    try:
                        await asyncio.wait_for(slot.event.wait(), timeout=2.0)
                    except asyncio.TimeoutError:
                        if stream_host_ws is None:
                            break
                        continue
                    pkt = slot.pending
                    slot.pending = None
                    slot.pending_flags = 0
                    slot.event.clear()
                    if pkt:
                        tr = getattr(writer, "transport", None)
                        if tr is not None and tr.get_write_buffer_size() > 131072:
                            await asyncio.sleep(0.01)
                        await asyncio.wait_for(ws_send_frame(writer, 0x2, pkt), timeout=8.0)
            except Exception:
                pass
            finally:
                stop_ev.set()

        t_r = asyncio.create_task(recv_ws_cfg())
        t_p = asyncio.create_task(push_ws_frames())
        try:
            await asyncio.wait({t_r, t_p}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stop_ev.set()
            t_r.cancel()
            t_p.cancel()
            await asyncio.gather(t_r, t_p, return_exceptions=True)
            stream_clients.pop(slot, None)
            await _notify_stream_sub(force_kf=False)
        return False

    if path == "/nn/api/stream.bin":
        if not _check_ws_auth(headers, query):
            send_http_response(writer, 401, "application/json", b'{"ok":false,"detail":"Unauthorized"}', keep_alive=False)
            await writer.drain()
            return False
        if stream_host_ws is None:
            send_http_response(writer, 503, "application/json", b'{"ok":false,"detail":"Host binary stream offline"}', keep_alive=False)
            await writer.drain()
            return False
        if len(stream_clients) >= MAX_STREAM_CLIENTS:
            send_http_response(writer, 503, "application/json", b'{"ok":false,"detail":"Too many stream clients"}', keep_alive=False)
            await writer.drain()
            return False

        disp_idx = _parse_int(query.get("display_index", ["0"])[0], 0, lo=0)
        mw = _parse_int(query.get("max_width", ["1280"])[0], 1280, lo=320, hi=2560)
        qual = _parse_int(query.get("quality", ["66"])[0], 66, lo=25, hi=95)
        fps = _parse_int(query.get("fps", ["50"])[0], 50, lo=10, hi=144)

        hdr = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: application/octet-stream\r\n"
            "Cache-Control: no-store, no-cache\r\n"
            "X-Accel-Buffering: no\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(hdr)
        await writer.drain()

        slot = StreamClientSlot(writer, disp_idx, mw, qual, fps)
        stream_clients[slot] = True
        try:
            if (
                latest_keyframe_pkt is not None
                and (time.monotonic() - latest_keyframe_ts) <= 3.0
                and latest_keyframe_disp == disp_idx
            ):
                writer.write(latest_keyframe_pkt)
                await asyncio.wait_for(writer.drain(), timeout=8.0)

            await _notify_stream_sub(force_kf=True)
            while True:
                try:
                    await asyncio.wait_for(slot.event.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    if stream_host_ws is None:
                        break
                    continue
                pkt = slot.pending
                slot.pending = None
                slot.pending_flags = 0
                slot.event.clear()
                if pkt:
                    writer.write(pkt)
                    await asyncio.wait_for(writer.drain(), timeout=8.0)
        except Exception:
            pass
        finally:
            stream_clients.pop(slot, None)
            await _notify_stream_sub(force_kf=False)
        return False

    if path == "/nn":
        send_http_response(writer, 302, "text/plain", b"", {"Location": "/nn/"}, keep_alive=keep_alive)
        await writer.drain()
        return keep_alive

    if path == "/nn/ca.crt":
        try:
            data = Path(CERT_FILE).read_bytes()
        except OSError:
            send_http_response(
                writer,
                404,
                "application/json; charset=utf-8",
                b'{"ok":false,"detail":"CA certificate not found"}',
                keep_alive=keep_alive,
            )
            await writer.drain()
            return keep_alive
        send_http_response(
            writer,
            200,
            "application/x-x509-ca-cert",
            data,
            {"Content-Disposition": 'attachment; filename="NN-Remote-BJ.crt"'},
            keep_alive=keep_alive,
        )
        await writer.drain()
        return keep_alive

    if path == "/nn/healthz":
        if method not in ("GET", "HEAD"):
            send_http_response(
                writer,
                405,
                "application/json; charset=utf-8",
                b'{"ok":false,"detail":"Method Not Allowed"}',
                {"Allow": "GET, HEAD", "Cache-Control": "no-store"},
                keep_alive=keep_alive,
            )
            await writer.drain()
            return keep_alive
        payload = {
            "ok": True,
            "host_connected": host_ws is not None,
        }
        out = json.dumps(payload).encode("utf-8")
        if method == "HEAD":
            hdrs = [
                "HTTP/1.1 200 OK",
                "Content-Type: application/json; charset=utf-8",
                f"Content-Length: {len(out)}",
                "Cache-Control: no-store",
                f"Connection: {'keep-alive' if keep_alive else 'close'}",
            ]
            if keep_alive:
                hdrs.append("Keep-Alive: timeout=60, max=2000")
            writer.write(("\r\n".join(hdrs) + "\r\n\r\n").encode("ascii"))
        else:
            send_http_response(
                writer,
                200,
                "application/json; charset=utf-8",
                out,
                {"Cache-Control": "no-store"},
                keep_alive=keep_alive,
            )
        await writer.drain()
        return keep_alive

    if path == "/nn/relay-status":
        payload = {
            "ok": True,
            "host_online": host_ws is not None,
            "stream_online": stream_host_ws is not None,
            "stream_clients": len(stream_clients),
        }
        if _check_ws_auth(headers, query):
            payload["host"] = host_meta
        out = json.dumps(payload).encode("utf-8")
        send_http_response(writer, 200, "application/json; charset=utf-8", out, keep_alive=keep_alive)
        await writer.drain()
        return keep_alive

    if path.startswith("/nn/api/"):
        raw_path_only = full_path.split("?", 1)[0].split("#", 1)[0]
        if not (_is_safe_rpc_path(raw_path_only) and _is_safe_rpc_path(path)):
            send_http_response(
                writer, 400, "application/json", b'{"ok":false,"detail":"Invalid API path"}', keep_alive=keep_alive
            )
            await writer.drain()
            return keep_alive
        if not _check_ws_auth(headers, query):
            send_http_response(writer, 401, "application/json", b'{"ok":false,"detail":"Unauthorized"}', keep_alive=keep_alive)
            await writer.drain()
            return keep_alive
        if len(body) > MAX_RPC_BODY_BYTES:
            send_http_response(
                writer, 413, "application/json", b'{"ok":false,"detail":"Payload Too Large"}', keep_alive=keep_alive
            )
            await writer.drain()
            return keep_alive
        if host_ws is None:
            send_http_response(writer, 503, "application/json", b'{"ok":false,"detail":"Home PC nn-host-agent offline"}', keep_alive=keep_alive)
            await writer.drain()
            return keep_alive
        if len(pending_rpc) >= MAX_PENDING_RPC:
            send_http_response(
                writer, 503, "application/json", b'{"ok":false,"detail":"Too many pending RPC requests"}', keep_alive=keep_alive
            )
            await writer.drain()
            return keep_alive

        forward_path = path[3:]  # strip /nn -> /api/...
        flat_query = {k: v[-1] for k, v in query.items() if k != "token"}
        rid = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        pending_rpc[rid] = fut
        req_msg = json.dumps({
            "type": "rpc_req",
            "id": rid,
            "method": method,
            "path": forward_path,
            "query": flat_query,
            "content_type": headers.get("content-type", ""),
            "body_b64": base64.b64encode(body).decode("ascii"),
        }).encode("utf-8")
        try:
            await ws_send_frame(host_ws, 0x1, req_msg)
            resp = await asyncio.wait_for(fut, timeout=28.0)
            raw_body = base64.b64decode(resp.get("body_b64", ""))
            send_http_response(
                writer,
                int(resp.get("status", 200)),
                resp.get("content_type", "application/json"),
                raw_body,
                extra_headers=resp.get("headers"),
                keep_alive=keep_alive,
            )
        except Exception as e:
            pending_rpc.pop(rid, None)
            send_http_response(
                writer,
                502,
                "application/json",
                json.dumps({"ok": False, "error": str(e)}).encode("utf-8"),
                keep_alive=keep_alive,
            )
        await writer.drain()
        return keep_alive

    # Static PWA files under /nn/
    rel = path[len("/nn/"):].lstrip("/")
    if not rel:
        rel = "index.html"
    target = (PWA_ROOT / rel).resolve()
    if PWA_ROOT not in target.parents and target != PWA_ROOT:
        send_http_response(writer, 404, "text/plain", b"Not Found", keep_alive=keep_alive)
        await writer.drain()
        return keep_alive
    if not target.exists() or not target.is_file():
        target = PWA_ROOT / "index.html"
    if not target.exists():
        send_http_response(writer, 404, "text/plain", b"PWA not uploaded yet", keep_alive=keep_alive)
        await writer.drain()
        return keep_alive

    ctype, _ = mimetypes.guess_type(str(target))
    if target.suffix == ".webmanifest" or target.name == "manifest.json":
        ctype = "application/manifest+json; charset=utf-8"
    elif not ctype:
        ctype = "application/octet-stream"
    elif ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
        ctype += "; charset=utf-8"
    send_http_response(writer, 200, ctype, target.read_bytes(), {"Cache-Control": "no-cache"}, keep_alive=keep_alive)
    await writer.drain()
    return keep_alive


async def read_http_message(
    reader: asyncio.StreamReader,
    initial_buf: bytes = b"",
    timeout_s: float = 60.0,
    body_timeout_s: float = 25.0,
):
    loop = asyncio.get_running_loop()
    buf = bytearray(initial_buf)
    hdr_deadline = loop.time() + timeout_s
    while b"\r\n\r\n" not in buf and len(buf) < 65536:
        remaining = hdr_deadline - loop.time()
        if remaining <= 0:
            raise asyncio.TimeoutError("HTTP header timeout")
        chunk = await asyncio.wait_for(reader.read(4096), timeout=remaining)
        if not chunk:
            return None
        buf.extend(chunk)

    hdr_end = buf.find(b"\r\n\r\n")
    if hdr_end == -1:
        return None
    hdr_bytes = bytes(buf[:hdr_end])
    rest = buf[hdr_end + 4:]
    lines = hdr_bytes.decode("latin1").split("\r\n")
    parts = lines[0].split(" ")
    method = parts[0] if len(parts) > 0 else ""
    target = parts[1] if len(parts) > 1 else "/"
    headers = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    try:
        clen = int(headers.get("content-length", "0") or "0")
    except ValueError:
        return None
    if clen < 0 or clen > MAX_HTTP_BODY_BYTES:
        return None
    body_buf = bytearray(rest)
    body_deadline = loop.time() + body_timeout_s
    while len(body_buf) < clen:
        remaining = body_deadline - loop.time()
        if remaining <= 0:
            raise asyncio.TimeoutError("HTTP body timeout")
        more = await asyncio.wait_for(reader.read(min(65536, clen - len(body_buf))), timeout=remaining)
        if not more:
            return None
        body_buf.extend(more)

    body_bytes = bytes(body_buf[:clen])
    leftover = bytes(body_buf[clen:])
    raw_first = hdr_bytes + b"\r\n\r\n" + bytes(body_buf)
    return method, target, headers, body_bytes, leftover, raw_first


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    set_nodelay(writer)
    _active_writers.add(writer)
    try:
        msg = await read_http_message(reader, b"", timeout_s=15.0)
        if msg is None:
            return
        method, target, headers, body, leftover, raw_first = msg

        if target == "/nn" or target.startswith("/nn/") or target.startswith("/nn?"):
            while True:
                keep_alive = await handle_nn_http(method, target, headers, body, reader, writer, leftover=leftover)
                if not keep_alive:
                    break
                next_msg = await read_http_message(reader, leftover, timeout_s=60.0)
                if next_msg is None:
                    break
                method, target, headers, body, leftover, _ = next_msg
                if not (target == "/nn" or target.startswith("/nn/") or target.startswith("/nn?")):
                    break
            return

        # 非 /nn 流量：配置了 NN_DERP_PORT 才透传给本机 derper，否则直接关闭
        if not DERP_PORT:
            return
        derp_ssl = ssl.create_default_context()
        derp_ssl.check_hostname = False
        derp_ssl.verify_mode = ssl.CERT_NONE
        d_reader, d_writer = await asyncio.open_connection(DERP_HOST, DERP_PORT, ssl=derp_ssl)
        set_nodelay(d_writer)
        d_writer.write(raw_first)
        await d_writer.drain()
        await asyncio.gather(pipe(reader, d_writer), pipe(d_reader, writer))
    except asyncio.CancelledError:
        raise
    except Exception:
        pass
    finally:
        _active_writers.discard(writer)
        try:
            is_closing = getattr(writer, "is_closing", None)
            if not (callable(is_closing) and is_closing()):
                writer.close()
        except Exception:
            pass


async def shutdown_relay(server: Optional[asyncio.AbstractServer] = None, wait_timeout: float = 5.0) -> None:
    global host_ws, stream_host_ws
    if server is not None:
        server.close()

    for rid, fut in list(pending_rpc.items()):
        pending_rpc.pop(rid, None)
        if not fut.done():
            fut.set_exception(ConnectionError("Relay server shutting down"))

    writers_to_close: list[asyncio.StreamWriter] = []
    seen: set[int] = set()

    def _collect(w: Optional[asyncio.StreamWriter]) -> None:
        if w is not None and id(w) not in seen:
            seen.add(id(w))
            writers_to_close.append(w)

    _collect(host_ws)
    _collect(stream_host_ws)
    for w in list(control_clients.values()):
        _collect(w)
    for slot in list(stream_clients.keys()):
        slot.event.set()
        _collect(slot.writer)
    for w in list(_active_writers):
        _collect(w)

    host_ws = None
    stream_host_ws = None
    control_clients.clear()
    stream_clients.clear()
    _active_writers.clear()

    for w in writers_to_close:
        try:
            is_closing = getattr(w, "is_closing", None)
            if not (callable(is_closing) and is_closing()):
                w.close()
        except Exception:
            try:
                w.close()
            except Exception:
                pass

    async def _await_close(w: asyncio.StreamWriter) -> None:
        wait_closed = getattr(w, "wait_closed", None)
        if callable(wait_closed):
            try:
                await wait_closed()
            except Exception:
                pass

    if writers_to_close:
        try:
            await asyncio.wait_for(
                asyncio.gather(*(_await_close(w) for w in writers_to_close), return_exceptions=True),
                timeout=wait_timeout,
            )
        except asyncio.TimeoutError:
            pass

    if server is not None:
        try:
            await asyncio.wait_for(server.wait_closed(), timeout=wait_timeout)
        except asyncio.TimeoutError:
            pass


def _install_shutdown_signals(loop: asyncio.AbstractEventLoop, stop_event: asyncio.Event):
    installed_loop_sigs: list[int] = []
    prev_handlers: dict[int, object] = {}
    candidate_sigs = [s for s in (signal.SIGINT, getattr(signal, "SIGTERM", None)) if s is not None]

    for sig in candidate_sigs:
        try:
            loop.add_signal_handler(sig, stop_event.set)
            installed_loop_sigs.append(sig)
        except (NotImplementedError, RuntimeError, ValueError):
            try:
                prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, lambda _signum, _frame: loop.call_soon_threadsafe(stop_event.set))
            except (ValueError, OSError):
                pass

    def _restore() -> None:
        for sig in installed_loop_sigs:
            try:
                loop.remove_signal_handler(sig)
            except Exception:
                pass
        for sig, prev in prev_handlers.items():
            try:
                signal.signal(sig, prev)
            except Exception:
                pass

    return _restore


async def main():
    if not AGENT_TOKEN:
        raise SystemExit("请设置环境变量 NN_TOKEN（与主机 data/certs/agent_token.txt 一致），否则任何人都能通过中继控制你的电脑")
    if not (os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE)):
        raise SystemExit(f"找不到 TLS 证书：{CERT_FILE} / {KEY_FILE}（见 docs/relay.md 生成方法）")
    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_ctx.load_cert_chain(CERT_FILE, KEY_FILE)
    server = await asyncio.start_server(handle_client, LISTEN_HOST, LISTEN_PORT, ssl=ssl_ctx, limit=1024 * 1024)
    print(
        f"nn-relay listening on {LISTEN_HOST}:{LISTEN_PORT}"
        + (f" (derp passthrough -> {DERP_HOST}:{DERP_PORT})" if DERP_PORT else ""),
        flush=True,
    )
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()
    restore_signals = _install_shutdown_signals(loop, stop_event)
    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        restore_signals()
        print("nn-relay shutting down gracefully...", flush=True)
        await shutdown_relay(server)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
