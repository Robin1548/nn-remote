import asyncio
import base64
from contextlib import asynccontextmanager
import html as _html
import json
import os
from pathlib import Path
import platform
import posixpath
import re
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from typing import Optional
from urllib.parse import unquote, urlparse
import uuid


def _redirect_null_stdio() -> None:
    """Only redirect stdout/stderr when launched without a console (e.g. pythonw).

    Honors NN_DATA_DIR first and falls back to the OS temp dir if the install
    directory (such as C:\\Program Files\\nn-remote or /opt/nn-remote) is read-only.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    candidates = []
    env_data = (os.environ.get("NN_DATA_DIR") or "").strip()
    if env_data:
        candidates.append(Path(env_data) / "agent.log")
    candidates.append(Path(__file__).resolve().parent / "data" / "agent.log")
    candidates.append(Path(tempfile.gettempdir()) / "nn-remote" / "agent.log")
    for log_path in candidates:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            lf = open(log_path, "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = lf
            if sys.stderr is None:
                sys.stderr = lf
            return
        except OSError:
            continue


_redirect_null_stdio()

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_manager
import nn_config
import platform_backend
import qr_svg
import udp_p2p
import webrtc_stream

CFG = nn_config.CONFIG
CERTS_DIR = nn_config.CERTS_DIR
PWA_DIR = Path(CFG["web_dir"])
TOKEN_FILE = nn_config.TOKEN_FILE
APP_VERSION = nn_config.read_app_version("1.1.0")
# 自建中继（可选）。留空则不建立中继通道，只支持局域网直连。
RELAY_HOST = CFG["relay"]["host"]
RELAY_PORT = int(CFG["relay"]["port"])
RELAY_WS_URL = f"wss://{RELAY_HOST}:{RELAY_PORT}/nn/ws-host"
RELAY_STREAM_WS_URL = f"wss://{RELAY_HOST}:{RELAY_PORT}/nn/ws-stream-host"
STUN_HOST = CFG["stun"]["host"] or RELAY_HOST
STUN_PORT = int(CFG["stun"]["port"])
REQUIRE_SECURE_CTRL = bool((CFG.get("nnp2") or {}).get("require_secure_ctrl", False))
HTTP_PORT = int(CFG["http_port"])
HTTPS_PORT = int(CFG["https_port"])
SUNSHINE_PORT = int((CFG.get("sunshine") or {}).get("port", 47984))

MAX_TERMINAL_OUTPUT_CHARS = 1_048_576  # 1 MiB cap to prevent OOM
MAX_WS_CTRL_BYTES = 256 * 1024         # 256 KiB per WS control message
MAX_RELAY_RPC_RESP_BYTES = 20 * 1024 * 1024  # 20 MiB (< 32 MiB WS frame after base64)
MAX_UPLOAD_BYTES = max(1, int(os.environ.get("NN_MAX_UPLOAD_MB", "512") or "512")) * 1024 * 1024

_LOCAL_CLIENT_HOSTS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
_LOCAL_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost|\[::1\])(?::([1-9][0-9]{0,4}))?$", re.IGNORECASE)
_PAIR_SECURITY_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
}
_CORS_HEADER_NAMES = {
    b"access-control-allow-origin",
    b"access-control-allow-credentials",
    b"access-control-allow-methods",
    b"access-control-allow-headers",
    b"access-control-expose-headers",
    b"access-control-max-age",
}


def choose_source_ipv4(target_ip: str) -> Optional[str]:
    src_ip, _ = udp_p2p.choose_physical_route(target_ip)
    return src_ip


API_TOKEN = nn_config.load_or_create_token()
nn_config.ensure_tls_certs()


def _is_valid_token(supplied: Optional[str]) -> bool:
    # 按字节比较：compare_digest 遇到含非 ASCII 字符的 str 会抛 TypeError（变成 500 而不是 401）
    return bool(supplied) and bool(API_TOKEN) and secrets.compare_digest(
        supplied.encode("utf-8"), API_TOKEN.encode("utf-8")
    )


def verify_token(
    x_nn_token: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
):
    supplied = x_nn_token or token
    if not _is_valid_token(supplied):
        raise HTTPException(status_code=401, detail="Invalid or missing nn-remote token")
    return True


_RPC_SAFE_PATH_RE = re.compile(r"^/api/[A-Za-z0-9_./-]+$")


def _unquote_fixpoint(s: str, max_rounds: int = 5) -> str:
    cur = s
    for _ in range(max_rounds):
        nxt = unquote(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


def _is_pair_path(path: str) -> bool:
    if not path:
        return False
    norm = posixpath.normpath(_unquote_fixpoint(path).replace("\\", "/"))
    return norm in ("/pair", "/nn/pair") or norm.startswith("/pair/") or norm.startswith("/nn/pair/")


def _allowed_pair_ports(request: Request) -> set[int]:
    ports = {int(HTTP_PORT), int(HTTPS_PORT), 80, 443}
    srv = request.scope.get("server")
    if isinstance(srv, (tuple, list)) and len(srv) >= 2 and isinstance(srv[1], int) and 1 <= srv[1] <= 65535:
        ports.add(int(srv[1]))
    return ports


def _parse_local_host_header(raw_host: str, allowed_ports: set[int]) -> Optional[tuple[str, Optional[int]]]:
    """Strictly validate Host header against loopback names and allowed ports (anti-DNS-rebinding)."""
    if not raw_host or any(c.isspace() for c in raw_host):
        return None
    m = _LOCAL_HOST_RE.match(raw_host)
    if not m:
        return None
    host_name = m.group(1).lower()
    if host_name == "[::1]":
        host_name = "::1"
    port_str = m.group(2)
    if port_str is not None:
        port = int(port_str)
        if port < 1 or port > 65535 or port not in allowed_ports:
            return None
        return host_name, port
    return host_name, None


def _origin_matches_local_host(url_str: str, expected_host: str, expected_port: Optional[int], default_scheme: str) -> bool:
    """Return True iff Origin/Referer URL is strictly same-origin with the validated localhost Host."""
    if not url_str or url_str.strip().lower() == "null":
        return False
    try:
        parsed = urlparse(url_str.strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1") or host != expected_host:
        return False
    try:
        u_port = parsed.port
    except ValueError:
        return False
    eff_origin_port = u_port if u_port is not None else (443 if parsed.scheme == "https" else 80)
    eff_req_port = expected_port if expected_port is not None else (443 if default_scheme == "https" else 80)
    return eff_origin_port == eff_req_port


def _validate_pair_request(request: Request) -> None:
    """Enforce loopback client, strict loopback Host header, and same-origin Origin/Referer on /pair."""
    if request.client is None or request.client.host not in _LOCAL_CLIENT_HOSTS:
        raise HTTPException(status_code=403, detail="pair code is only shown on localhost")

    host_values = request.headers.getlist("host")
    if len(host_values) != 1:
        raise HTTPException(status_code=403, detail="invalid Host header")

    parsed_host = _parse_local_host_header(host_values[0], _allowed_pair_ports(request))
    if parsed_host is None:
        raise HTTPException(status_code=403, detail="Host header not allowed for /pair")
    req_host, req_port = parsed_host
    req_scheme = (request.scope.get("scheme") or "http").lower()

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site and sec_fetch_site not in ("none", "same-origin"):
        raise HTTPException(status_code=403, detail="cross-site request rejected")

    origin = request.headers.get("origin")
    if origin is not None:
        if not _origin_matches_local_host(origin, req_host, req_port, req_scheme):
            raise HTTPException(status_code=403, detail="cross-origin request rejected")

    referer = request.headers.get("referer")
    if referer is not None:
        if not _origin_matches_local_host(referer, req_host, req_port, req_scheme):
            raise HTTPException(status_code=403, detail="cross-origin referer rejected")


def _sanitize_relay_rpc_path(raw_path: object) -> Optional[str]:
    """Validate tunneled relay RPC path: strict allowlist under /api/, zero percent-encoding or traversal."""
    if not isinstance(raw_path, str) or not raw_path:
        return None
    # All legitimate host /api/* endpoints are fixed ASCII routes without percent-encoded path params.
    # Rejecting '%' outright eliminates double/multi percent-encoding normalization bypasses (e.g. %252e%252e).
    if "%" in raw_path or "//" in raw_path:
        return None
    if not _RPC_SAFE_PATH_RE.match(raw_path):
        return None
    segments = raw_path.split("/")[1:]
    if any(seg in ("", ".", "..") for seg in segments):
        return None
    norm = posixpath.normpath(raw_path)
    if norm != raw_path or not norm.startswith("/api/"):
        return None
    return norm


def get_local_ips() -> list[str]:
    ips = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith(("127.", "169.254.", "100.", "198.18.", "198.19.")):
                continue
            if ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


_MAIN_LOOP: Optional[asyncio.AbstractEventLoop] = None
_ACTIVE_CTRL_WS: set[WebSocket] = set()
_ACTIVE_RELAY_WS: list = []


def _broadcast_server_event(ev: dict) -> None:
    try:
        udp_p2p.p2p_server.broadcast_event(ev)
    except Exception:
        pass
    loop = _MAIN_LOOP
    if loop is None or loop.is_closed():
        return
    txt = json.dumps(ev, ensure_ascii=False)

    async def _push_all():
        dead = []
        for ws in list(_ACTIVE_CTRL_WS):
            try:
                await ws.send_text(txt)
            except Exception:
                dead.append(ws)
        for ws in dead:
            _ACTIVE_CTRL_WS.discard(ws)

    try:
        loop.call_soon_threadsafe(lambda: asyncio.create_task(_push_all()))
    except Exception:
        pass


def _boost_host_process_priority() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=False)
        proc = k32.GetCurrentProcess()
        # HIGH_PRIORITY_CLASS (0x00000080) to escape Windows Task Scheduler BELOW_NORMAL default
        k32.SetPriorityClass(proc, 0x00000080)

        # Disable EcoQoS / ProcessPowerThrottling (ProcessInformationClass = 4)
        class _PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [
                ("Version", wintypes.ULONG),
                ("ControlMask", wintypes.ULONG),
                ("StateMask", wintypes.ULONG),
            ]

        pts = _PROCESS_POWER_THROTTLING_STATE(Version=1, ControlMask=0x1, StateMask=0x0)
        k32.SetProcessInformation(proc, 4, ctypes.byref(pts), ctypes.sizeof(pts))
    except Exception:
        pass


# HTTP / HTTPS 两个 uvicorn 服务共用同一个 app，lifespan 会进入两次。
# 共享的后台服务（P2P、输入法监听、中继连接）只能启动一份：中继看到同一主机的
# 第二条连接会关掉旧连接，两份连接会互相顶替、反复重连。所以用引用计数，
# 第一个进入时启动，最后一个退出时停止。
_LIFESPAN_REFS = 0
_RELAY_TASKS: list = []


def _relay_tls_ready() -> bool:
    """检查中继 TLS 配置。配置有误时只禁用中继，不影响局域网直连。"""
    try:
        _, verified = nn_config.build_relay_ssl_context(CFG["relay"])
    except Exception as e:
        print(f"[nn] 中继 TLS 配置有误，已跳过中继连接（局域网直连不受影响）：{e}", flush=True)
        return False
    if not verified:
        print(
            "[nn] 提示：中继 TLS 证书校验未开启（兼容自签证书）。"
            "建议在 host/config.json 中配置 relay.ca_file 钉扎自签证书，或使用域名证书并设置 relay.insecure_tls=false。",
            flush=True,
        )
    return True


@asynccontextmanager
async def lifespan(app_inst: FastAPI):
    global _MAIN_LOOP, _LIFESPAN_REFS, _rpc_http_session
    _LIFESPAN_REFS += 1
    ime_w = platform_backend.get_ime_watcher()
    if _LIFESPAN_REFS == 1:
        _boost_host_process_priority()
        _MAIN_LOOP = asyncio.get_running_loop()
        udp_p2p.p2p_server.start(API_TOKEN, STUN_HOST, STUN_PORT,
                                 require_secure_ctrl=REQUIRE_SECURE_CTRL)
        print("[nn] 配对码（在手机 App「我的 → 设置」的密钥框里粘贴，含访问令牌，勿外传）：\n"
              + nn_config.pair_code(API_TOKEN), flush=True)
        ime_w.configure(
            rect_provider=lambda: webrtc_stream.rtc_manager._get_display_rect(None),
            cursor_provider=webrtc_stream.get_cursor_shape,
        )
        ime_w.add_listener(_broadcast_server_event)
        ime_w.start()
        if RELAY_HOST and _relay_tls_ready():
            _RELAY_TASKS[:] = [asyncio.create_task(relay_bridge_loop()), asyncio.create_task(relay_stream_loop())]
    try:
        yield
    finally:
        _LIFESPAN_REFS -= 1
        if _LIFESPAN_REFS == 0:
            ime_w.stop()
            for t in _RELAY_TASKS:
                t.cancel()
            _RELAY_TASKS.clear()
            udp_p2p.p2p_server.stop()
            try:
                webrtc_stream.live_frame_hub.stop()
            except Exception:
                pass
            try:
                await webrtc_stream.rtc_manager.close_all()
            except Exception:
                pass
            if _rpc_http_session is not None and not _rpc_http_session.closed:
                try:
                    await _rpc_http_session.close()
                except Exception:
                    pass
                _rpc_http_session = None


class _PathAwareCORSMiddleware:
    """Applies permissive CORS to API/PWA paths while strictly isolating /pair from CORS.

    Guarantees that malicious external origins can NEVER read /pair (even via preflight
    or simple GET), never receive Access-Control-Allow-Origin headers on /pair, and
    always receive Cache-Control: no-store, X-Frame-Options: DENY, and strict CSP.
    """

    def __init__(self, inner_app):
        self.inner_app = inner_app
        self.cors_app = CORSMiddleware(
            inner_app,
            allow_origins=["*"],
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.inner_app(scope, receive, send)
            return

        path = scope.get("path", "")
        if not _is_pair_path(path):
            await self.cors_app(scope, receive, send)
            return

        # Reject CORS preflight (OPTIONS) to /pair outright with zero ACAO headers.
        if (scope.get("method") or "").upper() == "OPTIONS":
            resp = JSONResponse(
                status_code=403,
                content={"detail": "CORS preflight forbidden on /pair"},
                headers=dict(_PAIR_SECURITY_HEADERS),
            )
            await resp(scope, receive, send)
            return

        async def send_hardened(message):
            if message.get("type") == "http.response.start":
                raw_headers = [
                    (k, v)
                    for (k, v) in message.get("headers", [])
                    if k.lower() not in _CORS_HEADER_NAMES
                ]
                existing = {k.lower() for k, _ in raw_headers}
                for hk, hv in _PAIR_SECURITY_HEADERS.items():
                    if hk.lower().encode("latin-1") not in existing:
                        raw_headers.append((hk.encode("latin-1"), hv.encode("latin-1")))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.inner_app(scope, receive, send_hardened)


app = FastAPI(title="NN-Remote Host Agent", version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def strip_nn_api_prefix(request: Request, call_next):
    if request.scope.get("path", "").startswith("/nn/api/"):
        request.scope["path"] = request.scope["path"][3:]
    return await call_next(request)


# Outer wrapper so /pair is completely isolated before any route/CORS layer
app.add_middleware(_PathAwareCORSMiddleware)


class TextInputReq(BaseModel):
    text: str


class MouseInputReq(BaseModel):
    event: str = "move_rel"
    dx: float = 0.0
    dy: float = 0.0
    nx: Optional[float] = None
    ny: Optional[float] = None
    button: str = "left"
    wheel: int = 0
    hwheel: int = 0
    display_index: Optional[int] = None


class KeyInputReq(BaseModel):
    key: str | int
    action: str = "tap"
    modifiers: Optional[list[str]] = None


class SystemActionReq(BaseModel):
    action: str


class ClipboardReq(BaseModel):
    text: str


class DisplayModeReq(BaseModel):
    action: str = "set"  # set | adapt | restore | privacy
    device_name: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[int] = None
    enabled: Optional[bool] = None


class WebRTCOfferReq(BaseModel):
    session_id: Optional[str] = None
    sdp: str
    type: str = "offer"
    display_index: int = 0
    fps: int = 60
    max_width: int = 1920
    bitrate_bps: int = 8_000_000


class TerminalExecReq(BaseModel):
    cmd: str
    cwd: Optional[str] = None


class AppLaunchReq(BaseModel):
    app: str


def _kill_process_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


@app.post("/api/terminal/exec", dependencies=[Depends(verify_token)])
def api_terminal_exec(req: TerminalExecReq):
    work_dir = req.cwd.strip() if req.cwd and os.path.isdir(req.cwd.strip()) else str(Path.home())
    cmd_text = req.cmd or ""
    argv = platform_backend.build_terminal_command(cmd_text)
    popen_kwargs: dict = {
        "cwd": work_dir,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    proc: Optional[subprocess.Popen] = None
    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
        stdout, stderr = proc.communicate(timeout=20)
        out = (stdout or "") + (stderr or "")
        if len(out) > MAX_TERMINAL_OUTPUT_CHARS:
            out = out[:MAX_TERMINAL_OUTPUT_CHARS] + "\n[输出已截断，超过 1MB 上限]\n"
        return {"ok": True, "output": out, "code": proc.returncode, "cwd": work_dir}
    except subprocess.TimeoutExpired:
        if proc is not None:
            _kill_process_tree(proc)
            try:
                proc.communicate(timeout=2)
            except Exception:
                pass
        return {"ok": False, "output": "[命令执行超时 20s，已终止进程树]\n", "code": -1, "cwd": work_dir}
    except Exception as e:
        return {"ok": False, "output": f"[执行异常] {e}\n", "code": -1, "cwd": work_dir}


@app.post("/api/apps/launch", dependencies=[Depends(verify_token)])
def api_apps_launch(req: AppLaunchReq):
    key = (req.app or "").strip().lower()
    args = platform_backend.build_app_launch_command(key)
    if not args:
        raise HTTPException(status_code=400, detail=f"Unsupported or unavailable app: {key}")
    try:
        popen_kwargs: dict = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = 0x00000008 | 0x00000200
        else:
            popen_kwargs["start_new_session"] = True
        subprocess.Popen(args, **popen_kwargs)
        return {"ok": True, "app": key}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/health")
def health():
    return {"ok": True, "service": "nn-host-agent", "hostname": platform.node()}


_GPU_NAME: Optional[str] = None


def _gpu_name() -> str:
    global _GPU_NAME
    if _GPU_NAME is None:
        _GPU_NAME = platform_backend.get_gpu_name()
    return _GPU_NAME


def _render_pair_html(code: str, hostname: str, plat_name: str, lan_ips: list[str]) -> str:
    """Render UI Moments monochrome quiet-luxury local pairing page (zero external requests, zero Emoji)."""
    qr_markup = qr_svg.render_qr_svg(
        code,
        quiet_zone=4,
        dark_color="#111113",
        light_color="#ffffff",
        size_px=224,
    )
    esc_code = _html.escape(code, quote=True)
    esc_host = _html.escape(hostname or "nn-host", quote=True)
    esc_plat = _html.escape(plat_name, quote=True)
    esc_ver = _html.escape(APP_VERSION, quote=True)
    lan_text = _html.escape(
        f"{lan_ips[0]}:{HTTP_PORT}" if lan_ips else f"127.0.0.1:{HTTP_PORT}",
        quote=True,
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<title>nn远程 · 本机配对</title>
<script>
(function(){{
  var s=window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';
  try{{var saved=localStorage.getItem('nn_pair_theme');if(saved==='light'||saved==='dark')s=saved;}}catch(e){{}}
  document.documentElement.dataset.theme=s;
}})();
</script>
<style>
:root, :root[data-theme="dark"] {{
  color-scheme: dark;
  --c-bg: #0b0b0c;
  --c-bg-2: #111113;
  --c-surface: #161618;
  --c-surface-2: #222225;
  --c-fg: #fafafa;
  --c-fg-2: #c8c8cd;
  --c-fg-3: #96969d;
  --c-line: rgb(250 250 250 / .09);
  --c-line-2: rgb(250 250 250 / .20);
  --accent: #fafafa;
  --on-accent: #0b0b0c;
  --accent-soft: rgb(250 250 250 / .08);
  --brand: #5b8fff;
  --brand-soft: rgb(91 143 255 / .14);
  --ok: #4ade80;
  --warn-fg: #ffd27a;
  --warn-bg: rgb(255 210 122 / .08);
  --warn-line: rgb(255 210 122 / .22);
  --shadow: 0 1px 2px rgb(0 0 0 / .55), 0 18px 44px -16px rgb(0 0 0 / .65);
  --f-sans: Geist, 'PingFang SC', 'HarmonyOS Sans SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Noto Sans SC', 'Noto Sans CJK SC', system-ui, sans-serif;
  --f-mono: 'Geist Mono', ui-monospace, 'SFMono-Regular', Consolas, monospace;
  --r-sm: 10px;
  --r-md: 16px;
  --r-lg: 22px;
  --r-pill: 999px;
  --ease: cubic-bezier(.16, 1, .3, 1);
  --spring: cubic-bezier(.3, 1.45, .5, 1);
}}
:root[data-theme="light"] {{
  color-scheme: light;
  --c-bg: #fafafa;
  --c-bg-2: #ffffff;
  --c-surface: #f2f2f3;
  --c-surface-2: #e7e7e9;
  --c-fg: #18181b;
  --c-fg-2: #45454b;
  --c-fg-3: #6b6b72;
  --c-line: rgb(24 24 27 / .09);
  --c-line-2: rgb(24 24 27 / .20);
  --accent: #18181b;
  --on-accent: #fafafa;
  --accent-soft: rgb(24 24 27 / .06);
  --brand: #3a7bfc;
  --brand-soft: rgb(58 123 252 / .10);
  --ok: #16a34a;
  --warn-fg: #92400e;
  --warn-bg: rgb(217 119 6 / .08);
  --warn-line: rgb(217 119 6 / .24);
  --shadow: 0 1px 2px rgb(0 0 0 / .06), 0 16px 38px -18px rgb(24 24 27 / .18);
}}
::view-transition-old(root), ::view-transition-new(root) {{
  animation-duration: .32s;
  animation-timing-function: cubic-bezier(.4, 0, .2, 1);
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; min-height: 100%; }}
body {{
  background: var(--c-bg);
  color: var(--c-fg);
  font: 400 14px/1.6 var(--f-sans);
  -webkit-font-smoothing: antialiased;
  font-synthesis: none;
  display: grid;
  place-items: center;
  padding: clamp(16px, 4vw, 36px);
}}
.shell {{
  width: 100%;
  max-width: 520px;
  background: var(--c-bg-2);
  border: 1px solid var(--c-line);
  border-radius: var(--r-lg);
  box-shadow: var(--shadow);
  overflow: hidden;
  contain: layout paint;
}}
.topbar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 20px;
  border-bottom: 1px solid var(--c-line);
}}
.brand {{
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}}
.brand-mark {{
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: var(--c-surface);
  border: 1px solid var(--c-line);
  display: grid;
  place-items: center;
  color: var(--brand);
  flex: none;
}}
.brand-title {{
  font-size: 15px;
  font-weight: 620;
  letter-spacing: -.01em;
  margin: 0;
  white-space: nowrap;
}}
.eyebrow {{
  font: 500 11px/1.2 var(--f-mono);
  color: var(--c-fg-3);
  font-variant-numeric: tabular-nums;
}}
.icon-btn {{
  width: 38px;
  height: 38px;
  min-width: 38px;
  border-radius: var(--r-pill);
  border: 1px solid var(--c-line);
  background: var(--c-surface);
  color: var(--c-fg-2);
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: border-color .2s var(--ease), color .2s var(--ease), transform .2s var(--spring);
}}
.icon-btn svg {{
  grid-area: 1 / 1;
  transition: opacity .22s var(--ease), transform .28s var(--spring);
}}
.icon-btn .ic-moon {{ opacity: 0; transform: rotate(-25deg) scale(.8); }}
:root[data-theme="light"] .icon-btn .ic-sun {{ opacity: 0; transform: rotate(25deg) scale(.8); }}
:root[data-theme="light"] .icon-btn .ic-moon {{ opacity: 1; transform: none; }}
.icon-btn:hover {{ border-color: var(--c-line-2); color: var(--c-fg); }}
.icon-btn:active {{ transform: scale(.93); }}
.icon-btn:focus-visible, .copy-btn:focus-visible, .code-box:focus-visible {{
  outline: 2px solid var(--brand);
  outline-offset: 2px;
}}
.stage {{
  background: var(--c-surface);
  border-bottom: 1px solid var(--c-line);
  padding: 28px 20px 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
}}
.qr-pad {{
  background: #ffffff;
  border-radius: var(--r-md);
  padding: 12px;
  border: 1px solid rgb(24 24 27 / .10);
  box-shadow: 0 8px 24px -12px rgb(0 0 0 / .45);
  line-height: 0;
}}
.qr-pad svg {{
  display: block;
  width: min(224px, 62vw);
  height: auto;
}}
.meta-row {{
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}}
.pill-tag {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: var(--r-pill);
  border: 1px solid var(--c-line);
  background: var(--c-bg-2);
  color: var(--c-fg-2);
  font: 500 11px/1.2 var(--f-mono);
  font-variant-numeric: tabular-nums;
}}
.dot {{
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ok);
  flex: none;
}}
.body {{
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}}
.desc {{
  margin: 0;
  color: var(--c-fg-2);
  font-size: 13px;
  line-height: 1.65;
  text-wrap: pretty;
}}
.code-box {{
  width: 100%;
  min-height: 92px;
  resize: none;
  padding: 12px 14px;
  border-radius: var(--r-sm);
  border: 1px solid var(--c-line);
  background: var(--c-surface);
  color: var(--c-fg);
  font: 400 12px/1.55 var(--f-mono);
  word-break: break-all;
  transition: border-color .2s var(--ease);
}}
.code-box:hover {{ border-color: var(--c-line-2); }}
.actions {{
  display: flex;
  gap: 10px;
  align-items: center;
}}
.copy-btn {{
  flex: 1;
  min-height: 44px;
  padding: 0 18px;
  border-radius: var(--r-pill);
  border: 1px solid transparent;
  background: var(--accent);
  color: var(--on-accent);
  font: 560 13.5px/1 var(--f-sans);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  cursor: pointer;
  transition: transform .22s var(--spring), opacity .2s var(--ease), background-color .2s var(--ease);
}}
.copy-btn:hover {{ opacity: .92; }}
.copy-btn:active {{ transform: scale(.96); }}
.copy-btn.copied {{
  background: var(--brand);
  color: #ffffff;
}}
.ic-stack {{
  display: grid;
  width: 16px;
  height: 16px;
}}
.ic-stack svg {{
  grid-area: 1 / 1;
  transition: opacity .22s var(--ease), transform .28s var(--spring);
}}
.ic-check {{
  opacity: 0;
  transform: scale(.7);
}}
.ic-check path {{
  stroke-dasharray: 24;
  stroke-dashoffset: 24;
  transition: stroke-dashoffset .34s var(--ease) .06s;
}}
.copy-btn.copied .ic-copy {{
  opacity: 0;
  transform: scale(.7);
}}
.copy-btn.copied .ic-check {{
  opacity: 1;
  transform: scale(1);
}}
.copy-btn.copied .ic-check path {{
  stroke-dashoffset: 0;
}}
.notice {{
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 13px;
  border-radius: var(--r-sm);
  border: 1px solid var(--warn-line);
  background: var(--warn-bg);
  color: var(--warn-fg);
  font-size: 12px;
  line-height: 1.55;
}}
.notice svg {{
  flex: none;
  margin-top: 2px;
}}
@media (pointer: coarse) {{
  .icon-btn {{ width: 44px; height: 44px; min-width: 44px; }}
  .code-box {{ font-size: 16px; }}
}}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{
    animation-duration: .001ms !important;
    transition-duration: .001ms !important;
  }}
}}
</style>
</head>
<body>
<main class="shell" aria-label="nn远程本机配对">
  <header class="topbar">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="4" width="18" height="12" rx="2"/>
          <path d="M8 20h8M12 16v4"/>
        </svg>
      </div>
      <div>
        <h1 class="brand-title">nn远程 · 本机配对</h1>
        <div class="eyebrow">LOCALHOST ONLY · v{esc_ver}</div>
      </div>
    </div>
    <button type="button" id="themeBtn" class="icon-btn" aria-label="切换深浅主题" title="切换主题">
      <svg class="ic-sun" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>
      </svg>
      <svg class="ic-moon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>
      </svg>
    </button>
  </header>

  <section class="stage" aria-label="配对二维码">
    <div class="qr-pad">{qr_markup}</div>
    <div class="meta-row">
      <span class="pill-tag"><span class="dot" aria-hidden="true"></span>{esc_host}</span>
      <span class="pill-tag">{esc_plat}</span>
      <span class="pill-tag">{lan_text}</span>
    </div>
  </section>

  <section class="body">
    <p class="desc">使用手机客户端扫码，或复制下方 <code style="font-family:var(--f-mono)">nn1:</code> 配对密钥并粘贴到客户端「添加设备 / 连接设置」中。</p>
    <textarea id="pairCode" class="code-box" readonly spellcheck="false" aria-label="nn1 配对密钥">{esc_code}</textarea>
    <div class="actions">
      <button type="button" id="copyBtn" class="copy-btn">
        <span class="ic-stack" aria-hidden="true">
          <svg class="ic-copy" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
            <rect x="9" y="9" width="13" height="13" rx="2"/>
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>
          </svg>
          <svg class="ic-check" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M5 13l4 4L19 7"/>
          </svg>
        </span>
        <span id="copyLabel">复制配对密钥</span>
      </button>
    </div>
    <div class="notice" role="note">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
        <path d="M12 8v4M12 16h.01"/>
      </svg>
      <span>安全提示：此二维码与密钥包含本机完整控制令牌，等同于主机密码。本页面仅限本机回环访问，禁止任何跨站读取，请勿截图或分享给他人。</span>
    </div>
  </section>
</main>
<script>
(function(){{
  var btn=document.getElementById('copyBtn');
  var lbl=document.getElementById('copyLabel');
  var box=document.getElementById('pairCode');
  var timer=0;
  function markCopied(){{
    btn.classList.add('copied');
    lbl.textContent='已复制到剪贴板';
    clearTimeout(timer);
    timer=setTimeout(function(){{
      btn.classList.remove('copied');
      lbl.textContent='复制配对密钥';
    }},2000);
  }}
  btn.addEventListener('click',function(){{
    var val=box.value;
    if(navigator.clipboard&&navigator.clipboard.writeText){{
      navigator.clipboard.writeText(val).then(markCopied,function(){{
        box.focus();box.select();try{{document.execCommand('copy');markCopied();}}catch(e){{}}
      }});
    }}else{{
      box.focus();box.select();try{{document.execCommand('copy');markCopied();}}catch(e){{}}
    }}
  }});
  box.addEventListener('click',function(){{box.select();}});
  var tBtn=document.getElementById('themeBtn');
  function syncAria(){{
    var isLight=document.documentElement.dataset.theme==='light';
    tBtn.setAttribute('aria-pressed',isLight?'true':'false');
  }}
  syncAria();
  tBtn.addEventListener('click',function(){{
    var next=document.documentElement.dataset.theme==='light'?'dark':'light';
    var apply=function(){{
      document.documentElement.dataset.theme=next;
      try{{localStorage.setItem('nn_pair_theme',next);}}catch(e){{}}
      syncAria();
    }};
    var reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if(document.startViewTransition&&!reduce){{document.startViewTransition(apply);}}else{{apply();}}
  }});
}})();
</script>
</body>
</html>"""


@app.get("/pair")
def pair_page(request: Request):
    """只允许本机同源访问：展示纯本地高清 QR 二维码与配对密钥。"""
    _validate_pair_request(request)
    code = nn_config.pair_code(API_TOKEN)
    html = _render_pair_html(
        code=code,
        hostname=platform.node(),
        plat_name=platform_backend.platform_name(),
        lan_ips=get_local_ips(),
    )
    return Response(content=html, media_type="text/html; charset=utf-8", headers=dict(_PAIR_SECURITY_HEADERS))


@app.get("/api/ping")
def api_ping():
    return {"ok": True, "ts": int(time.time() * 1000)}


@app.get("/ca.crt")
def download_ca():
    ca_path = CERTS_DIR / "nn_ca_cert.pem"
    if not ca_path.exists():
        raise HTTPException(status_code=404, detail="CA cert missing")
    return FileResponse(ca_path, media_type="application/x-x509-ca-cert", filename="NN-Remote-RootCA.crt")


class SunshineClientCert(BaseModel):
    name: str = "android"
    uniqueid: str = ""
    cert: str


@app.post("/api/sunshine/client-cert", dependencies=[Depends(verify_token)])
def sunshine_client_cert(body: SunshineClientCert):
    """保存手机端的 Sunshine 客户端证书；运行 scripts/register_sunshine_client.py 后 Sunshine 即可免 PIN 信任它。"""
    if "BEGIN CERTIFICATE" not in body.cert or len(body.cert) > 8192:
        raise HTTPException(status_code=400, detail="invalid certificate")
    d = CERTS_DIR / "sunshine_clients"
    d.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(ch for ch in (body.uniqueid or "unknown") if ch.isalnum())[:32] or "unknown"
    (d / f"{safe_id}.json").write_text(
        json.dumps({"name": body.name[:64], "uniqueid": safe_id, "cert": body.cert}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"ok": True}


@app.get("/api/ice", dependencies=[Depends(verify_token)])
def ice_servers():
    """给网页端 WebRTC 用的 ICE 服务器列表（来自 config.json）。"""
    out = []
    stun_host = CFG["stun"]["host"] or RELAY_HOST
    if stun_host:
        out.append({"urls": f"stun:{stun_host}:{STUN_PORT}"})
    turn = CFG.get("turn") or {}
    if turn.get("urls"):
        out.append({"urls": list(turn["urls"]), "username": turn.get("username", ""),
                    "credential": turn.get("credential", "")})
    return {"ice_servers": out}


@app.get("/api/info", dependencies=[Depends(verify_token)])
def host_info():
    disp = platform_backend.get_display_backend()
    inp = platform_backend.get_input_backend()
    ime_w = platform_backend.get_ime_watcher()
    displays = disp.list_displays()
    return {
        "ok": True,
        "hostname": platform.node(),
        "os": sys.platform,
        "platform_name": platform_backend.platform_name(),
        "version": APP_VERSION,
        "gpu": _gpu_name(),
        "ips": get_local_ips(),
        "sunshine_port": SUNSHINE_PORT,
        "agent_http_port": HTTP_PORT,
        "agent_https_port": HTTPS_PORT,
        "displays": displays,
        "privacy": disp.privacy_overlay.status(),
        "upload_dir": str(file_manager.UPLOAD_DIR),
        "p2p": udp_p2p.p2p_server.status(),
        "cursor_pos": inp.get_cursor_pos(),
        "last_mouse": inp.get_last_mouse_event(),
        "ime": ime_w.get_state(),
        "stream": {
            **webrtc_stream.live_frame_hub.get_stream_params(),
            **webrtc_stream.live_frame_hub.get_stats(),
        },
    }


@app.post("/api/stream/motion-test", dependencies=[Depends(verify_token)])
def api_stream_motion_test(seconds: float = Query(default=0.0)):
    return webrtc_stream.live_frame_hub.set_motion_overlay(seconds)


@app.get("/api/preview.jpg", dependencies=[Depends(verify_token)])
def preview_jpg(
    display_index: int = 0,
    max_width: int = 640,
    quality: int = 72,
    fast: int = 0,
    wait_seq: int = 0,
):
    q = max(25, min(95, int(quality)))
    mw = max(320, min(2560, int(max_width)))
    if int(fast) == 1:
        data, seq, ow, oh, cursor = webrtc_stream.live_frame_hub.get_latest_jpeg(
            display_index=display_index, max_width=mw, quality=q, wait_seq=int(wait_seq)
        )
        return Response(
            content=data,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "no-store",
                "X-NN-Seq": str(seq),
                "X-NN-Width": str(ow),
                "X-NN-Height": str(oh),
                "X-NN-Cursor": cursor,
            },
        )
    data = webrtc_stream.capture_preview_jpeg(display_index=display_index, max_width=mw, quality=q)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/input/text", dependencies=[Depends(verify_token)])
def api_input_text(req: TextInputReq):
    sent = platform_backend.get_input_backend().send_unicode_text(req.text)
    return {"ok": True, "sent": sent, "length": len(req.text)}


@app.post("/api/input/mouse", dependencies=[Depends(verify_token)])
def api_input_mouse(req: MouseInputReq):
    inp = platform_backend.get_input_backend()
    ime_w = platform_backend.get_ime_watcher()
    disp_idx = (
        req.display_index
        if req.display_index is not None
        else webrtc_stream.live_frame_hub.get_stream_params().get("display_index", 0)
    )
    rect = webrtc_stream.rtc_manager.get_display_rect(disp_idx)
    sent = inp.send_mouse(
        req.event,
        dx=req.dx,
        dy=req.dy,
        nx=req.nx,
        ny=req.ny,
        button=req.button,
        wheel=req.wheel,
        hwheel=req.hwheel,
        display_rect=rect,
    )
    if req.event.lower() in ("click_abs", "dblclick_abs", "up_abs", "click", "up") and req.button.lower() == "left":
        ime_w.notify_click(req.nx, req.ny, webrtc_stream.get_cursor_shape())
    return {"ok": True, "sent": sent}


@app.post("/api/input/key", dependencies=[Depends(verify_token)])
def api_input_key(req: KeyInputReq):
    inp = platform_backend.get_input_backend()
    vk = inp.resolve_vk(req.key)
    if vk is None:
        raise HTTPException(status_code=400, detail=f"Unsupported key: {req.key}")
    sent = inp.send_key_event(vk, action=req.action, modifiers=req.modifiers)
    return {"ok": True, "vk": vk, "sent": sent}


@app.post("/api/system/action", dependencies=[Depends(verify_token)])
def api_system_action(req: SystemActionReq):
    res = platform_backend.get_input_backend().run_system_action(req.action)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Action failed"))
    return res


@app.get("/api/clipboard", dependencies=[Depends(verify_token)])
def api_get_clipboard():
    return {"ok": True, "text": platform_backend.get_input_backend().get_clipboard_text()}


@app.post("/api/clipboard", dependencies=[Depends(verify_token)])
def api_set_clipboard(req: ClipboardReq):
    ok = platform_backend.get_input_backend().set_clipboard_text(req.text)
    return {"ok": ok}


@app.get("/api/displays", dependencies=[Depends(verify_token)])
def api_list_displays():
    disp = platform_backend.get_display_backend()
    return {
        "ok": True,
        "displays": disp.list_displays(),
        "privacy": disp.privacy_overlay.status(),
    }


@app.post("/api/displays/mode", dependencies=[Depends(verify_token)])
def api_display_mode(req: DisplayModeReq):
    disp = platform_backend.get_display_backend()
    act = req.action.lower()
    if act == "adapt":
        return disp.adapt_for_phone(req.width or 2400, req.height or 1080, req.fps, req.device_name)
    if act == "restore":
        return disp.restore_resolution()
    if act == "privacy":
        return {"ok": True, **disp.privacy_overlay.set_enabled(bool(req.enabled))}
    if act == "set":
        if not req.width or not req.height:
            raise HTTPException(status_code=400, detail="width and height required")
        return disp.apply_resolution(req.device_name or "", req.width, req.height, req.fps)
    raise HTTPException(status_code=400, detail=f"Unknown display action: {req.action}")


@app.get("/api/files/list", dependencies=[Depends(verify_token)])
def api_files_list(path: Optional[str] = Query(default=None)):
    try:
        return {"ok": True, **file_manager.list_directory(path)}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/files/download", dependencies=[Depends(verify_token)])
def api_files_download(path: str = Query(...)):
    try:
        target = file_manager.safe_resolve(path)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=target.name)


@app.post("/api/files/upload", dependencies=[Depends(verify_token)])
async def api_files_upload(file: UploadFile = File(...), dest_dir: Optional[str] = Query(default=None)):
    try:
        if dest_dir:
            folder = file_manager.safe_resolve(dest_dir)
            folder.mkdir(parents=True, exist_ok=True)
        else:
            folder = file_manager.ensure_upload_dir()
        target, safe_name = file_manager.safe_upload_target(folder, file.filename)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    tmp_path = target.parent / f".nn_upload_{uuid.uuid4().hex}.tmp"
    size = 0
    try:
        with open(tmp_path, "wb") as out:
            while True:
                chunk = await file.read(1024 * 512)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Uploaded file exceeds size limit")
                await asyncio.to_thread(out.write, chunk)
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return {"ok": True, "path": str(target), "name": safe_name, "size": size}


@app.get("/api/stream.bin", dependencies=[Depends(verify_token)])
async def api_stream_bin(
    request: Request,
    display_index: int = 0,
    max_width: int = 1280,
    quality: int = 66,
    fps: int = 50,
):
    webrtc_stream.live_frame_hub.set_stream_params(
        display_index=display_index,
        max_width=max_width,
        quality=quality,
        fps=fps,
    )
    webrtc_stream.live_frame_hub.request_keyframe()

    async def frame_gen():
        last_seq = 0
        need_kf = True
        while not await request.is_disconnected():
            pkt, seq, flags = await asyncio.to_thread(
                webrtc_stream.live_frame_hub.get_next_packet, last_seq, 0.25
            )
            if not pkt or seq == last_seq:
                continue
            if last_seq > 0 and seq > last_seq + 1 and flags == webrtc_stream.FLAG_DELTA:
                need_kf = True
                webrtc_stream.live_frame_hub.request_keyframe()
                continue
            if need_kf and flags != webrtc_stream.FLAG_KEYFRAME:
                webrtc_stream.live_frame_hub.request_keyframe()
                continue
            if flags == webrtc_stream.FLAG_KEYFRAME:
                need_kf = False
            last_seq = seq
            yield pkt

    return StreamingResponse(
        frame_gen(),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/webrtc/offer", dependencies=[Depends(verify_token)])
async def api_webrtc_offer(req: WebRTCOfferReq):
    sid = req.session_id or str(uuid.uuid4())
    ans = await webrtc_stream.rtc_manager.handle_offer(
        sid,
        req.sdp,
        req.type,
        {"display_index": req.display_index, "fps": req.fps, "max_width": req.max_width, "bitrate_bps": req.bitrate_bps},
    )
    return {"ok": True, **ans}


@app.post("/api/webrtc/close", dependencies=[Depends(verify_token)])
async def api_webrtc_close(session_id: str = Query(...)):
    await webrtc_stream.rtc_manager.close_session(session_id)
    return {"ok": True}


@app.post("/api/p2p/offer", dependencies=[Depends(verify_token)])
def api_p2p_offer(payload: dict):
    return udp_p2p.p2p_server.handle_offer(payload)


@app.websocket("/ws/control")
@app.websocket("/nn/ws-control")
async def ws_control(websocket: WebSocket, token: Optional[str] = Query(default=None)):
    if not _is_valid_token(websocket.headers.get("x-nn-token") or token):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    _ACTIVE_CTRL_WS.add(websocket)
    sess_display_idx = int(webrtc_stream.live_frame_hub.get_stream_params().get("display_index", 0))
    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw.encode("utf-8", errors="ignore")) > MAX_WS_CTRL_BYTES:
                continue
            try:
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    continue
                t = msg.get("t")
                if t == "stream_cfg" and msg.get("display_index") is not None:
                    try:
                        sess_display_idx = max(0, int(msg["display_index"]))
                    except (TypeError, ValueError):
                        pass
                elif t == "mouse_abs" and msg.get("display_index") is None:
                    msg["display_index"] = sess_display_idx
                resp = webrtc_stream.rtc_manager.dispatch_control(msg)
                if resp is not None:
                    await websocket.send_text(json.dumps(resp))
            except (json.JSONDecodeError, ValueError, TypeError):
                # Ignore malformed single message without dropping the whole control channel
                continue
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _ACTIVE_CTRL_WS.discard(websocket)


@app.websocket("/ws/stream")
@app.websocket("/nn/ws-stream")
async def ws_stream(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
    display_index: int = Query(default=0),
    max_width: int = Query(default=1600),
    quality: int = Query(default=70),
    fps: int = Query(default=60),
):
    if not _is_valid_token(websocket.headers.get("x-nn-token") or token):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    webrtc_stream.live_frame_hub.set_stream_params(
        display_index=display_index,
        max_width=max_width,
        quality=quality,
        fps=fps,
    )
    webrtc_stream.live_frame_hub.request_keyframe()
    stop_ev = asyncio.Event()

    async def recv_cfg():
        try:
            while not stop_ev.is_set():
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                t = msg.get("t")
                if t == "stream_cfg":
                    try:
                        webrtc_stream.live_frame_hub.set_stream_params(
                            display_index=msg.get("display_index"),
                            max_width=msg.get("max_width"),
                            quality=msg.get("quality"),
                            fps=msg.get("fps"),
                        )
                        webrtc_stream.live_frame_hub.request_keyframe()
                    except (TypeError, ValueError):
                        continue
                elif t == "keyframe":
                    webrtc_stream.live_frame_hub.request_keyframe()
        except Exception:
            stop_ev.set()

    async def push_frames():
        last_seq = 0
        need_kf = True
        try:
            while not stop_ev.is_set():
                pkt, seq, flags = await asyncio.to_thread(
                    webrtc_stream.live_frame_hub.get_next_packet, last_seq, 0.25
                )
                if not pkt or seq == last_seq:
                    continue
                if last_seq > 0 and seq > last_seq + 1 and flags == webrtc_stream.FLAG_DELTA:
                    need_kf = True
                    webrtc_stream.live_frame_hub.request_keyframe()
                    continue
                if need_kf and flags != webrtc_stream.FLAG_KEYFRAME:
                    webrtc_stream.live_frame_hub.request_keyframe()
                    continue
                if flags == webrtc_stream.FLAG_KEYFRAME:
                    need_kf = False
                last_seq = seq
                await websocket.send_bytes(pkt)
        except Exception:
            stop_ev.set()

    t_recv = asyncio.create_task(recv_cfg())
    t_push = asyncio.create_task(push_frames())
    try:
        await asyncio.wait({t_recv, t_push}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stop_ev.set()
        t_recv.cancel()
        t_push.cancel()


@app.get("/nn")
def redirect_nn(request: Request):
    q = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(url=f"/nn/{q}", status_code=302)


# Mount PWA static frontend if present (avoid mkdir failure on read-only install dirs)
if PWA_DIR.is_dir():
    app.mount("/nn", StaticFiles(directory=str(PWA_DIR), html=True), name="pwa")
else:
    try:
        PWA_DIR.mkdir(parents=True, exist_ok=True)
        app.mount("/nn", StaticFiles(directory=str(PWA_DIR), html=True), name="pwa")
    except OSError:
        pass


_rpc_http_session = None


async def _get_rpc_session():
    global _rpc_http_session
    import aiohttp
    if _rpc_http_session is None or _rpc_http_session.closed:
        connector = aiohttp.TCPConnector(limit=32, keepalive_timeout=60)
        _rpc_http_session = aiohttp.ClientSession(connector=connector)
    return _rpc_http_session


def _json_rpc_resp(req_id: str, data: dict, status: int = 200) -> dict:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return {
        "type": "rpc_resp",
        "id": req_id,
        "status": status,
        "content_type": "application/json; charset=utf-8",
        "body_b64": base64.b64encode(raw).decode("ascii"),
    }


async def _handle_relay_rpc(payload: dict) -> dict:
    """Handles tunneled HTTP/API calls sent from the self-hosted signaling relay with zero-hop hot paths."""
    req_id = payload.get("id")
    method = str(payload.get("method", "GET") or "GET").upper()
    raw_path = payload.get("path", "/api/health")
    path = _sanitize_relay_rpc_path(raw_path)
    if path is None:
        return _json_rpc_resp(req_id, {"ok": False, "error": "Invalid or disallowed RPC path"}, status=400)

    query = payload.get("query", {}) or {}
    if not isinstance(query, dict):
        query = {}
    body_b64 = payload.get("body_b64", "")
    body_bytes = base64.b64decode(body_b64) if body_b64 else b""

    # Direct in-process fast paths (avoids loopback HTTP session churn)
    if method == "GET" and path == "/api/health":
        return _json_rpc_resp(req_id, health())
    if method == "GET" and path == "/api/ping":
        return _json_rpc_resp(req_id, api_ping())
    if method == "GET" and path == "/api/info":
        return _json_rpc_resp(req_id, await asyncio.to_thread(host_info))
    if method == "GET" and path == "/api/preview.jpg":
        disp_idx = int(query.get("display_index", 0) or 0)
        mw = max(320, min(2560, int(query.get("max_width", 640) or 640)))
        qual = max(25, min(95, int(query.get("quality", 72) or 72)))
        fast = int(query.get("fast", 0) or 0)
        wait_seq = int(query.get("wait_seq", 0) or 0)
        if fast == 1:
            jpg, seq, ow, oh, cursor = await asyncio.to_thread(
                webrtc_stream.live_frame_hub.get_latest_jpeg, disp_idx, mw, qual, wait_seq
            )
            return {
                "type": "rpc_resp",
                "id": req_id,
                "status": 200,
                "content_type": "image/jpeg",
                "headers": {
                    "Cache-Control": "no-store",
                    "X-NN-Seq": str(seq),
                    "X-NN-Width": str(ow),
                    "X-NN-Height": str(oh),
                    "X-NN-Cursor": cursor,
                },
                "body_b64": base64.b64encode(jpg).decode("ascii"),
            }
        jpg = await asyncio.to_thread(webrtc_stream.capture_preview_jpeg, disp_idx, mw, qual)
        return {
            "type": "rpc_resp",
            "id": req_id,
            "status": 200,
            "content_type": "image/jpeg",
            "headers": {"Cache-Control": "no-store"},
            "body_b64": base64.b64encode(jpg).decode("ascii"),
        }
    if method == "POST" and path == "/api/input/mouse":
        data = json.loads(body_bytes.decode("utf-8") or "{}")
        res = await asyncio.to_thread(api_input_mouse, MouseInputReq(**data))
        return _json_rpc_resp(req_id, res)
    if method == "POST" and path == "/api/input/key":
        data = json.loads(body_bytes.decode("utf-8") or "{}")
        res = await asyncio.to_thread(api_input_key, KeyInputReq(**data))
        return _json_rpc_resp(req_id, res)
    if method == "POST" and path == "/api/input/text":
        data = json.loads(body_bytes.decode("utf-8") or "{}")
        res = await asyncio.to_thread(api_input_text, TextInputReq(**data))
        return _json_rpc_resp(req_id, res)
    if method == "POST" and path == "/api/terminal/exec":
        data = json.loads(body_bytes.decode("utf-8") or "{}")
        res = await asyncio.to_thread(api_terminal_exec, TerminalExecReq(**data))
        return _json_rpc_resp(req_id, res)
    if method == "POST" and path == "/api/apps/launch":
        data = json.loads(body_bytes.decode("utf-8") or "{}")
        res = await asyncio.to_thread(api_apps_launch, AppLaunchReq(**data))
        return _json_rpc_resp(req_id, res)
    if method == "POST" and path == "/api/p2p/offer":
        data = json.loads(body_bytes.decode("utf-8") or "{}")
        res = await asyncio.to_thread(udp_p2p.p2p_server.handle_offer, data)
        return _json_rpc_resp(req_id, res)

    import aiohttp
    session = await _get_rpc_session()
    url = f"http://127.0.0.1:{HTTP_PORT}{path}"
    headers = {"X-NN-Token": API_TOKEN}
    if payload.get("content_type"):
        headers["Content-Type"] = payload["content_type"]

    async with session.request(method, url, params=query, data=body_bytes, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as resp:
        chunks = bytearray()
        async for chunk in resp.content.iter_chunked(65536):
            if len(chunks) + len(chunk) > MAX_RELAY_RPC_RESP_BYTES:
                return _json_rpc_resp(
                    req_id,
                    {"ok": False, "error": "Response exceeds relay RPC size limit (20MB)"},
                    status=413,
                )
            chunks.extend(chunk)
        return {
            "type": "rpc_resp",
            "id": req_id,
            "status": resp.status,
            "content_type": resp.headers.get("Content-Type", "application/json"),
            "body_b64": base64.b64encode(bytes(chunks)).decode("ascii"),
        }


def _set_ws_nodelay(ws) -> None:
    try:
        sock = ws.transport.get_extra_info("socket") if getattr(ws, "transport", None) else None
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass


async def _run_ws_direct(url: str, ssl_ctx: ssl.SSLContext, session_coro):
    parsed = urlparse(url)
    host = parsed.hostname or RELAY_HOST
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    src_ip, if_idx = udp_p2p.choose_physical_route(host)
    kwargs = dict(
        ssl=ssl_ctx,
        proxy=None,
        compression=None,
        ping_interval=15,
        ping_timeout=10,
        max_size=32 * 1024 * 1024,
    )
    if src_ip:
        sock = None
        try:
            loop = asyncio.get_running_loop()
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setblocking(False)
            if if_idx is not None:
                udp_p2p.bind_socket_to_physical_if(sock, if_idx)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.bind((src_ip, 0))
            await asyncio.wait_for(loop.sock_connect(sock, (host, port)), timeout=6.0)
            async with websockets.connect(url, sock=sock, server_hostname=host, **kwargs) as ws:
                _set_ws_nodelay(ws)
                await session_coro(ws)
            return
        except Exception:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    if src_ip:
        try:
            async with websockets.connect(url, local_addr=(src_ip, 0), **kwargs) as ws:
                _set_ws_nodelay(ws)
                await session_coro(ws)
            return
        except Exception:
            pass
    async with websockets.connect(url, **kwargs) as ws:
        _set_ws_nodelay(ws)
        await session_coro(ws)


async def relay_bridge_loop():
    """Maintains an outbound TLS WebSocket to the self-hosted relay (/nn/ws-host) bypassing local proxy."""
    ssl_ctx, _ = nn_config.build_relay_ssl_context(CFG["relay"])

    async def handle_session(ws):
        await ws.send(json.dumps({
            "type": "register",
            "hostname": platform.node(),
            "ips": get_local_ips(),
            "sunshine_port": SUNSHINE_PORT,
            "agent_http_port": HTTP_PORT,
        }))

        async def heartbeat():
            while True:
                await asyncio.sleep(15)
                await ws.send(json.dumps({"type": "heartbeat", "ts": int(time.time())}))

        hb_task = asyncio.create_task(heartbeat())
        try:
            async for msg in ws:
                try:
                    data = json.loads(msg)
                    if not isinstance(data, dict):
                        continue
                except Exception:
                    continue
                mtype = data.get("type")
                if mtype == "rpc_req":
                    asyncio.create_task(_respond_rpc(ws, data))
                elif mtype == "ctrl":
                    inner = data.get("msg")
                    if not isinstance(inner, dict):
                        continue
                    cid = data.get("cid")
                    try:
                        if inner.get("t") in ("clip_get", "clip_set", "shortcut"):
                            resp = await asyncio.to_thread(webrtc_stream.rtc_manager.dispatch_control, inner)
                        else:
                            resp = webrtc_stream.rtc_manager.dispatch_control(inner)
                    except Exception:
                        resp = None
                    if resp is not None and cid is not None:
                        await ws.send(json.dumps({"type": "ctrl_resp", "cid": cid, "msg": resp}))
        finally:
            hb_task.cancel()

    while True:
        try:
            await _run_ws_direct(f"{RELAY_WS_URL}?token={API_TOKEN}", ssl_ctx, handle_session)
        except Exception:
            await asyncio.sleep(2.5)


async def relay_stream_loop():
    """Maintains dedicated outbound binary stream WebSocket to the self-hosted relay."""
    ssl_ctx, _ = nn_config.build_relay_ssl_context(CFG["relay"])

    async def handle_stream_session(ws):
        sub_state = {"count": 0}
        sub_event = asyncio.Event()

        async def recv_loop():
            async for msg in ws:
                if not isinstance(msg, str):
                    continue
                try:
                    data = json.loads(msg)
                    if not isinstance(data, dict):
                        continue
                except Exception:
                    continue
                mtype = data.get("type")
                if mtype == "sub":
                    try:
                        cnt = int(data.get("count", 0))
                    except (TypeError, ValueError):
                        continue
                    sub_state["count"] = cnt
                    if cnt > 0:
                        try:
                            webrtc_stream.live_frame_hub.set_stream_params(
                                display_index=data.get("display_index"),
                                max_width=data.get("max_width"),
                                quality=data.get("quality"),
                                fps=data.get("fps"),
                            )
                        except (TypeError, ValueError):
                            pass
                        if data.get("keyframe"):
                            webrtc_stream.live_frame_hub.request_keyframe()
                        sub_event.set()
                    else:
                        sub_event.clear()
                elif mtype == "keyframe":
                    webrtc_stream.live_frame_hub.request_keyframe()

        async def send_loop():
            last_seq = 0
            need_kf = True
            while True:
                if sub_state["count"] <= 0:
                    sub_event.clear()
                    await sub_event.wait()
                    last_seq = 0
                    need_kf = True
                    webrtc_stream.live_frame_hub.request_keyframe()
                    continue

                if udp_p2p.p2p_server.has_active_h264_peer():
                    await asyncio.sleep(0.25)
                    continue

                tr = getattr(ws, "transport", None)
                if tr is not None and tr.get_write_buffer_size() > 65536:
                    await asyncio.sleep(0.012)
                    continue

                pkt, seq, flags = await asyncio.to_thread(
                    webrtc_stream.live_frame_hub.get_next_packet, last_seq, 0.25
                )
                if not pkt or seq == last_seq:
                    continue
                if last_seq > 0 and seq > last_seq + 1 and flags == webrtc_stream.FLAG_DELTA:
                    need_kf = True
                    webrtc_stream.live_frame_hub.request_keyframe()
                    continue
                if need_kf and flags != webrtc_stream.FLAG_KEYFRAME:
                    webrtc_stream.live_frame_hub.request_keyframe()
                    continue
                if flags == webrtc_stream.FLAG_KEYFRAME:
                    need_kf = False
                last_seq = seq
                await ws.send(pkt)

        t_recv = asyncio.create_task(recv_loop())
        t_send = asyncio.create_task(send_loop())
        try:
            done, pending = await asyncio.wait({t_recv, t_send}, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            for d in done:
                if not d.cancelled():
                    exc = d.exception()
                    if exc:
                        raise exc
        finally:
            t_recv.cancel()
            t_send.cancel()

    while True:
        try:
            await _run_ws_direct(f"{RELAY_STREAM_WS_URL}?token={API_TOKEN}", ssl_ctx, handle_stream_session)
        except Exception:
            await asyncio.sleep(2.5)


async def _respond_rpc(ws, data: dict):
    try:
        res = await _handle_relay_rpc(data)
    except Exception as e:
        res = {
            "type": "rpc_resp",
            "id": data.get("id"),
            "status": 502,
            "content_type": "application/json",
            "body_b64": base64.b64encode(json.dumps({"ok": False, "error": str(e)}).encode()).decode("ascii"),
        }
    try:
        await ws.send(json.dumps(res))
    except Exception:
        pass


async def serve_both():
    cert = CERTS_DIR / "server_cert.pem"
    key = CERTS_DIR / "server_key.pem"
    servers = [
        uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=HTTP_PORT, log_level="info")),
    ]
    if cert.exists() and key.exists():
        servers.append(
            uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="0.0.0.0",
                    port=HTTPS_PORT,
                    ssl_certfile=str(cert),
                    ssl_keyfile=str(key),
                    log_level="warning",
                )
            )
        )
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    asyncio.run(serve_both())
