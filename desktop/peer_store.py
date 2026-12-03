"""nn 远程设备簿、nn1: 配对码编解码、并发测速与安全连接 URL 构造。"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import ssl
import sys
import time
from typing import Any, Optional
from urllib.parse import quote, urlparse
import urllib.error
import urllib.request
import uuid


PAIR_PREFIX = "nn1:"
MAX_PAIR_CODE_CHARS = 16384
DEFAULT_HTTP_PORT = 48080
DEFAULT_HTTPS_PORT = 48443


def _is_safe_host_token(host: str) -> bool:
    """校验局域网主机/IP 字符串，防命令/URL 注入。"""
    if not host or len(host) > 255 or host.startswith("-"):
        return False
    for ch in host:
        if ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in ('"', "'", "\\", "/", "?", "#", "@", "`", ";", "|", "&", "<", ">"):
            return False
    return True


def sanitize_http_url(raw_url: str) -> str:
    """校验并规范化 http/https URL，严防 --app= 参数注入、javascript:/file:// 协议或控制字符。"""
    url = (raw_url or "").strip()
    if not url:
        return ""
    if len(url) > 2048 or url.startswith("-"):
        raise ValueError("URL 长度超限或含非法前缀")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in ('"', "'", "\\", "`", "<", ">") for ch in url):
        raise ValueError("URL 包含非法空白、引号或控制字符")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ValueError(f"仅允许 http:// 或 https:// 协议：{url}")
    if parsed.username or parsed.password:
        raise ValueError("不允许 URL 内嵌凭据")
    if not _is_safe_host_token(parsed.hostname):
        raise ValueError(f"非法主机名：{parsed.hostname}")
    return url.rstrip("/")


def normalize_relay_url(raw_url: str) -> str:
    """校验并规范化中继地址：仅填 origin（无路径）时自动补齐 /nn，已带 /nn 不重复拼接。"""
    clean = sanitize_http_url(raw_url)
    if not clean:
        return ""
    parsed = urlparse(clean)
    path = (parsed.path or "").rstrip("/")
    if not path:
        return f"{clean}/nn"
    return clean


def get_app_data_dir() -> Path:
    """返回当前用户态应用数据目录（绝不写入安装目录）。"""
    env_dir = os.environ.get("NN_DESKTOP_DIR") or os.environ.get("NN_LOCAL_ROOT")
    if env_dir:
        return Path(env_dir)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "nn-remote"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "nn-remote"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "nn-remote"


def default_peers_file() -> Path:
    env_file = os.environ.get("NN_PEERS_FILE")
    if env_file:
        return Path(env_file)
    return get_app_data_dir() / "peers.json"


def encode_pair_code(payload: dict[str, Any]) -> str:
    """将配对信息字典编码为标准 nn1:<base64url(JSON)> 配对码。"""
    if not isinstance(payload, dict):
        raise ValueError("pair payload must be a dict")
    token = str(payload.get("token") or "").strip()
    if not token:
        raise ValueError("pair payload missing non-empty token")
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return PAIR_PREFIX + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_pair_code(code: str) -> dict[str, Any]:
    """解析并校验 nn1: 配对码，返回规范化字典。"""
    text = (code or "").strip()
    if len(text) > MAX_PAIR_CODE_CHARS:
        raise ValueError(f"配对码长度超过安全上限（{MAX_PAIR_CODE_CHARS} 字符）")
    if not text.startswith(PAIR_PREFIX):
        raise ValueError("配对码必须以 nn1: 开头")
    b64_part = text[len(PAIR_PREFIX) :].strip()
    if not b64_part:
        raise ValueError("配对码内容为空")
    pad = "=" * ((4 - len(b64_part) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode((b64_part + pad).encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"配对码格式无效：{exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError("配对码载荷必须为 JSON 对象")
    token = str(obj.get("token") or "").strip()
    if not token:
        raise ValueError("配对码缺少访问令牌 (token)")

    lan_raw = obj.get("lan") or []
    if isinstance(lan_raw, str):
        lan_candidates = [lan_raw.strip()] if lan_raw.strip() else []
    elif isinstance(lan_raw, list):
        lan_candidates = [str(item).strip() for item in lan_raw if str(item).strip()]
    else:
        lan_candidates = []
    lan_list = [ip for ip in lan_candidates if _is_safe_host_token(ip)]

    try:
        port = int(obj.get("port") or DEFAULT_HTTP_PORT)
        if not (1 <= port <= 65535):
            port = DEFAULT_HTTP_PORT
    except (TypeError, ValueError):
        port = DEFAULT_HTTP_PORT

    try:
        https_port = int(obj.get("https_port") or DEFAULT_HTTPS_PORT)
        if not (1 <= https_port <= 65535):
            https_port = DEFAULT_HTTPS_PORT
    except (TypeError, ValueError):
        https_port = DEFAULT_HTTPS_PORT

    relay_raw = str(obj.get("relay") or "").strip()
    relay = normalize_relay_url(relay_raw) if relay_raw else ""
    name = str(obj.get("name") or obj.get("hostname") or "").strip() or (
        lan_list[0] if lan_list else "未命名设备"
    )
    os_hint = normalize_os_type(obj.get("os"), obj.get("platform_name"))

    return {
        "v": int(obj.get("v") or 1),
        "name": name,
        "token": token,
        "lan": lan_list,
        "port": port,
        "https_port": https_port,
        "relay": relay,
        "easytier": obj.get("easytier") if isinstance(obj.get("easytier"), dict) else None,
        "secure": int(obj.get("secure") or 0),
        "os": os_hint,
        "raw": obj,
    }


def normalize_os_type(os_raw: Any = None, platform_name: Any = None, gpu: Any = None) -> str:
    """归一化远端系统类型：windows / linux / ohos / macos / unknown。"""
    combined = f"{os_raw or ''} {platform_name or ''} {gpu or ''}".lower()
    if any(k in combined for k in ("ohos", "openharmony", "harmony", "kaihong", "开鸿")):
        return "ohos"
    if any(k in combined for k in ("win32", "windows", "cygwin", "msys")):
        return "windows"
    if any(k in combined for k in ("darwin", "macos", "osx", "mac os")):
        return "macos"
    if any(k in combined for k in ("linux", "ubuntu", "debian", "fedora", "arch", "x11", "wayland")):
        return "linux"
    return "unknown"


def os_display_meta(os_type: str) -> tuple[str, str]:
    """返回系统徽标简写与可读标签（零 Emoji）。"""
    key = normalize_os_type(os_type)
    mapping = {
        "windows": ("WIN", "Windows"),
        "linux": ("LNX", "Linux"),
        "ohos": ("OHOS", "OpenHarmony"),
        "macos": ("MAC", "macOS"),
        "unknown": ("HOST", "未知系统"),
    }
    return mapping.get(key, ("HOST", "未知系统"))


@dataclass
class PeerRecord:
    id: str
    alias: str
    hostname: str
    pair_code: str
    token: str
    lan: list[str] = field(default_factory=list)
    port: int = DEFAULT_HTTP_PORT
    https_port: int = DEFAULT_HTTPS_PORT
    relay: str = ""
    os_type: str = "unknown"
    platform_name: str = ""
    version: str = ""
    gpu: str = ""
    last_rtt_ms: Optional[int] = None
    last_route: str = ""
    last_base_url: str = ""
    online: bool = False
    added_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    @property
    def display_name(self) -> str:
        return (self.alias or self.hostname or "未命名设备").strip()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PeerRecord":
        lan = data.get("lan") or []
        if not isinstance(lan, list):
            lan = []
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            alias=str(data.get("alias") or ""),
            hostname=str(data.get("hostname") or data.get("name") or ""),
            pair_code=str(data.get("pair_code") or ""),
            token=str(data.get("token") or ""),
            lan=[str(x) for x in lan if str(x).strip()],
            port=int(data.get("port") or DEFAULT_HTTP_PORT),
            https_port=int(data.get("https_port") or DEFAULT_HTTPS_PORT),
            relay=str(data.get("relay") or ""),
            os_type=normalize_os_type(data.get("os_type"), data.get("platform_name")),
            platform_name=str(data.get("platform_name") or ""),
            version=str(data.get("version") or ""),
            gpu=str(data.get("gpu") or ""),
            last_rtt_ms=int(data["last_rtt_ms"]) if data.get("last_rtt_ms") is not None else None,
            last_route=str(data.get("last_route") or ""),
            last_base_url=str(data.get("last_base_url") or ""),
            online=bool(data.get("online", False)),
            added_at=float(data.get("added_at") or time.time()),
            updated_at=float(data.get("updated_at") or time.time()),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProbeResult:
    peer_id: str
    online: bool
    rtt_ms: Optional[int] = None
    route_label: str = "离线"
    base_url: str = ""
    os_type: str = "unknown"
    platform_name: str = ""
    hostname: str = ""
    gpu: str = ""
    version: str = ""
    error: str = ""


class PeerStore:
    """持久化远控设备列表（JSON 原子写入，跨平台用户目录存储）。"""

    def __init__(self, path: Optional[Path | str] = None):
        self.path = Path(path) if path is not None else default_peers_file()
        self._peers: list[PeerRecord] = []
        self.load()

    def load(self) -> list[PeerRecord]:
        self._peers = []
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return []
        items = raw.get("peers") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return []
        for item in items:
            if isinstance(item, dict) and item.get("token"):
                try:
                    self._peers.append(PeerRecord.from_dict(item))
                except Exception:
                    continue
        return list(self._peers)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": time.time(),
            "peers": [p.to_dict() for p in self._peers],
        }
        data_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        if sys.platform != "win32":
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, data_bytes)
            finally:
                os.close(fd)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        else:
            tmp.write_bytes(data_bytes)
        os.replace(tmp, self.path)

    def list_peers(self) -> list[PeerRecord]:
        return list(self._peers)

    def get_peer(self, peer_id: str) -> Optional[PeerRecord]:
        for p in self._peers:
            if p.id == peer_id:
                return p
        return None

    def upsert_from_pair_code(self, pair_code: str, alias: str = "") -> PeerRecord:
        parsed = decode_pair_code(pair_code)
        now = time.time()
        clean_code = pair_code.strip()
        clean_alias = alias.strip()

        # 按 token 去重更新
        for existing in self._peers:
            if existing.token == parsed["token"]:
                existing.pair_code = clean_code
                existing.hostname = parsed["name"] or existing.hostname
                if clean_alias:
                    existing.alias = clean_alias
                existing.lan = parsed["lan"]
                existing.port = parsed["port"]
                existing.https_port = parsed["https_port"]
                existing.relay = parsed["relay"]
                if parsed["os"] != "unknown":
                    existing.os_type = parsed["os"]
                existing.updated_at = now
                self.save()
                return existing

        rec = PeerRecord(
            id=uuid.uuid4().hex[:12],
            alias=clean_alias or parsed["name"],
            hostname=parsed["name"],
            pair_code=clean_code,
            token=parsed["token"],
            lan=parsed["lan"],
            port=parsed["port"],
            https_port=parsed["https_port"],
            relay=parsed["relay"],
            os_type=parsed["os"],
            added_at=now,
            updated_at=now,
        )
        self._peers.append(rec)
        self.save()
        return rec

    def update_peer(
        self,
        peer_id: str,
        *,
        alias: Optional[str] = None,
        pair_code: Optional[str] = None,
        os_type: Optional[str] = None,
        platform_name: Optional[str] = None,
        hostname: Optional[str] = None,
        gpu: Optional[str] = None,
        version: Optional[str] = None,
        last_rtt_ms: Optional[int] = None,
        last_route: Optional[str] = None,
        last_base_url: Optional[str] = None,
        online: Optional[bool] = None,
    ) -> PeerRecord:
        rec = self.get_peer(peer_id)
        if rec is None:
            raise KeyError(f"Peer not found: {peer_id}")
        if pair_code is not None and pair_code.strip():
            parsed = decode_pair_code(pair_code)
            rec.pair_code = pair_code.strip()
            rec.token = parsed["token"]
            rec.hostname = parsed["name"] or rec.hostname
            rec.lan = parsed["lan"]
            rec.port = parsed["port"]
            rec.https_port = parsed["https_port"]
            rec.relay = parsed["relay"]
            if parsed["os"] != "unknown":
                rec.os_type = parsed["os"]
        if alias is not None:
            rec.alias = alias.strip() or rec.hostname or rec.alias
        if hostname:
            rec.hostname = hostname
        if os_type:
            rec.os_type = normalize_os_type(os_type, platform_name)
        if platform_name:
            rec.platform_name = platform_name
        if gpu:
            rec.gpu = gpu
        if version:
            rec.version = version
        if last_rtt_ms is not None or online is False:
            rec.last_rtt_ms = last_rtt_ms
        if last_route is not None:
            rec.last_route = last_route
        if last_base_url is not None:
            rec.last_base_url = last_base_url
        if online is not None:
            rec.online = online
        rec.updated_at = time.time()
        self.save()
        return rec

    def rename_peer(self, peer_id: str, alias: str) -> PeerRecord:
        return self.update_peer(peer_id, alias=alias)

    def delete_peer(self, peer_id: str) -> bool:
        before = len(self._peers)
        self._peers = [p for p in self._peers if p.id != peer_id]
        if len(self._peers) != before:
            self.save()
            return True
        return False

    def apply_probe(self, result: ProbeResult) -> Optional[PeerRecord]:
        rec = self.get_peer(result.peer_id)
        if rec is None:
            return None
        return self.update_peer(
            result.peer_id,
            hostname=result.hostname or rec.hostname,
            os_type=result.os_type if result.os_type != "unknown" else rec.os_type,
            platform_name=result.platform_name or rec.platform_name,
            gpu=result.gpu or rec.gpu,
            version=result.version or rec.version,
            last_rtt_ms=result.rtt_ms if result.online else None,
            last_route=result.route_label,
            last_base_url=result.base_url if result.online else rec.last_base_url,
            online=result.online,
        )


def _no_proxy_opener(verify_tls: bool = True) -> urllib.request.OpenerDirector:
    handlers: list[Any] = [urllib.request.ProxyHandler({})]
    if not verify_tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def _fetch_info_json(url: str, token: str, timeout: float, verify_tls: bool) -> tuple[dict[str, Any], int]:
    t0 = time.perf_counter()
    req = urllib.request.Request(
        url,
        headers={
            "X-NN-Token": token,
            "Accept": "application/json",
            "User-Agent": "nn-remote-desktop",
        },
        method="GET",
    )
    opener = _no_proxy_opener(verify_tls=verify_tls)
    with opener.open(req, timeout=timeout) as resp:
        if getattr(resp, "status", 200) != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        data = json.loads(resp.read().decode("utf-8", "replace"))
    rtt_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
    return data, rtt_ms


def _probe_single_candidate(
    info_url: str,
    base_url: str,
    route_label: str,
    token: str,
    timeout: float,
    verify_tls: bool,
) -> tuple[int, str, str, dict[str, Any]]:
    data, rtt_ms = _fetch_info_json(info_url, token, timeout=timeout, verify_tls=verify_tls)
    return rtt_ms, route_label, base_url, data


def probe_peer(peer: PeerRecord, timeout: float = 2.0) -> ProbeResult:
    """并发探测一台设备的局域网直连与中继可达性，选出最低 RTT 通道并识别系统类型。"""
    candidates: list[tuple[str, str, str, bool]] = []
    seen_urls: set[str] = set()

    for ip in peer.lan:
        clean_ip = ip.strip()
        if not clean_ip:
            continue
        base_http = f"http://{clean_ip}:{peer.port}"
        info_http = f"{base_http}/api/info"
        if info_http not in seen_urls:
            seen_urls.add(info_http)
            candidates.append((info_http, f"{base_http}/nn/", f"局域网 {clean_ip}", True))

    if peer.relay:
        relay_base = normalize_relay_url(peer.relay).rstrip("/")
        info_relay = f"{relay_base}/api/info"
        if info_relay not in seen_urls:
            seen_urls.add(info_relay)
            # 中继可能使用自签证书，先允许探测并在直连页由浏览器/系统处理
            candidates.append((info_relay, f"{relay_base}/", "中继通道", False))

    if not candidates:
        return ProbeResult(peer_id=peer.id, online=False, route_label="无可用地址", error="未配置局域网 IP 或中继地址")

    best: Optional[tuple[int, str, str, dict[str, Any]]] = None
    last_err = ""
    with ThreadPoolExecutor(max_workers=min(6, len(candidates))) as pool:
        futs = [
            pool.submit(_probe_single_candidate, info_url, base_url, label, peer.token, timeout, verify_tls)
            for info_url, base_url, label, verify_tls in candidates
        ]
        for fut in as_completed(futs):
            try:
                cand = fut.result()
                if best is None or cand[0] < best[0]:
                    best = cand
            except Exception as exc:
                last_err = str(exc)

    if best is None:
        return ProbeResult(
            peer_id=peer.id,
            online=False,
            route_label="离线",
            os_type=peer.os_type,
            platform_name=peer.platform_name,
            hostname=peer.hostname,
            error=last_err or "连接超时",
        )

    rtt_ms, route_label, base_url, info = best
    os_type = normalize_os_type(info.get("os"), info.get("platform_name"), info.get("gpu"))
    if os_type == "unknown":
        os_type = peer.os_type
    return ProbeResult(
        peer_id=peer.id,
        online=True,
        rtt_ms=rtt_ms,
        route_label=route_label,
        base_url=base_url,
        os_type=os_type,
        platform_name=str(info.get("platform_name") or ""),
        hostname=str(info.get("hostname") or peer.hostname),
        gpu=str(info.get("gpu") or ""),
        version=str(info.get("version") or ""),
    )


def probe_peers_concurrent(
    peers: list[PeerRecord], timeout: float = 2.0, max_workers: int = 8
) -> dict[str, ProbeResult]:
    """并发探测多台设备在线状态与延迟。"""
    if not peers:
        return {}
    results: dict[str, ProbeResult] = {}
    with ThreadPoolExecutor(max_workers=min(max_workers, len(peers))) as pool:
        fut_map = {pool.submit(probe_peer, peer, timeout): peer.id for peer in peers}
        for fut in as_completed(fut_map):
            pid = fut_map[fut]
            try:
                results[pid] = fut.result()
            except Exception as exc:
                results[pid] = ProbeResult(peer_id=pid, online=False, route_label="探测失败", error=str(exc))
    return results


def build_remote_control_url(peer: PeerRecord, probe: Optional[ProbeResult] = None) -> str:
    """构造无 Token 泄露风险的远控桌面 URL（使用 URL fragment #pair=...）。"""
    base = ""
    if probe and probe.online and probe.base_url:
        base = probe.base_url
    elif peer.last_base_url:
        base = peer.last_base_url
    elif peer.lan:
        base = f"http://{peer.lan[0]}:{peer.port}/nn/"
    elif peer.relay:
        base = normalize_relay_url(peer.relay).rstrip("/") + "/"
    else:
        raise ValueError("该设备没有可用的局域网地址或中继地址")

    # 严格校验 scheme/主机/非法字符，彻底阻断 Edge/Chrome --app= 参数注入
    safe_base = sanitize_http_url(base)
    clean_base = safe_base.split("#", 1)[0].split("?", 1)[0]
    if not clean_base.endswith("/"):
        clean_base += "/"

    # fragment (#pair=...) 不会被发送到 HTTP 服务端日志或 Referer 头中
    code = (peer.pair_code or "").strip()
    if not code.startswith(PAIR_PREFIX):
        code = encode_pair_code(
            {
                "v": 1,
                "name": peer.hostname or peer.alias,
                "token": peer.token,
                "lan": peer.lan,
                "port": peer.port,
                "relay": peer.relay,
                "secure": 1,
            }
        )
    full_url = f"{clean_base}#pair={quote(code, safe=':')}"
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in ('"', "'", "\\", "`") for ch in full_url):
        raise ValueError("生成的远控 URL 包含非法字符")
    return full_url
