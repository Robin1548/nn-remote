#!/usr/bin/env bash
# nn-remote 公网 Linux 中继服务器一键部署脚本
# 功能：
#   1. 生成高强度随机 NN_TOKEN（或复用 --token 指定的令牌）
#   2. 生成带 IP / DNS SAN 的 10 年自签 TLS 证书（relay/certs/relay.crt & relay.key）
#   3. 安装并启动 /etc/systemd/system/nn-relay.service（令牌安全存放于 0600 环境文件）
#   4. 使用 curl 探测 https://127.0.0.1:<port>/nn/healthz 验证服务就绪
#   5. 输出可直接粘贴到被控端 host/config.json 的 JSON 片段与防火墙放行指令

set -euo pipefail

resolve_script_dir() {
    local src="${BASH_SOURCE[0]}"
    local dir=""
    while [[ -L "$src" ]]; do
        dir="$(cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd)"
        src="$(readlink "$src")"
        [[ "$src" != /* ]] && src="$dir/$src"
    done
    cd -P "$(dirname "$src")" >/dev/null 2>&1 && pwd
}

SCRIPT_DIR="$(resolve_script_dir)"
REPO_DIR="$(cd -P "$SCRIPT_DIR/.." >/dev/null 2>&1 && pwd)"

RELAY_HOST=""
RELAY_PORT="34433"
PORT_EXPLICIT=0
RELAY_TOKEN=""
INSTALL_DIR="/opt/nn-remote"
SERVICE_USER="nn-relay"
NON_INTERACTIVE=0
FORCE_CERT=0
ENV_DIR="/etc/nn-relay"
ENV_FILE="$ENV_DIR/relay.env"
SERVICE_FILE="/etc/systemd/system/nn-relay.service"

OPENSSL_CNF_TMP=""
cleanup_tmp() {
    if [[ -n "$OPENSSL_CNF_TMP" && -f "$OPENSSL_CNF_TMP" ]]; then
        rm -f -- "$OPENSSL_CNF_TMP"
    fi
}
trap cleanup_tmp EXIT

log_info() {
    printf '[nn-relay] %s\n' "$*"
}

log_warn() {
    printf '[nn-relay][WARN] %s\n' "$*" >&2
}

log_err() {
    printf '[nn-relay][ERROR] %s\n' "$*" >&2
}

usage() {
    cat <<'EOF'
用法: sudo bash scripts/install_relay.sh [选项]

选项:
      --host <IP或域名>       公网 IP 地址或域名（写入 TLS SAN 与 config.json 片段）
      --port <端口>           中继监听端口（默认: 34433，范围 1-65535）
      --token <令牌>          指定 NN_TOKEN（不传则自动生成高强度随机令牌）
      --install-dir <目录>    中继安装目录（默认: /opt/nn-remote）
      --service-user <用户>   systemd 运行用户（默认: nn-relay，不存在时自动创建）
      --force-cert            已有证书时强制重新签发 10 年自签证书
  -y, --non-interactive       非交互模式（不阻塞询问；必须同时提供 --host）
  -h, --help                  显示此帮助信息

示例:
  sudo bash scripts/install_relay.sh --host 203.0.113.10 --port 34433 --non-interactive
  sudo bash scripts/install_relay.sh --host relay.example.com --token 'nn_your_existing_token'
EOF
}

quote_systemd_path() {
    local p="$1"
    if [[ "$p" =~ [[:space:]\"\'\\] ]]; then
        local escaped="$p"
        escaped="${escaped//\\/\\\\}"
        escaped="${escaped//\"/\\\"}"
        printf '"%s"' "$escaped"
    else
        printf '%s' "$p"
    fi
}

detect_default_ip() {
    local ip=""
    if command -v ip >/dev/null 2>&1; then
        ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}' || true)"
    fi
    if [[ -z "$ip" ]] && command -v hostname >/dev/null 2>&1; then
        ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
    fi
    printf '%s' "$ip"
}

validate_port() {
    local p="$1"
    if [[ ! "$p" =~ ^[0-9]+$ ]] || (( p < 1 || p > 65535 )); then
        log_err "无效端口号: '$p'（必须为 1-65535 之间的整数）。"
        exit 2
    fi
}

validate_host() {
    local h="$1"
    if [[ -z "$h" ]]; then
        log_err "公网主机地址（--host）不能为空。"
        exit 2
    fi
    if [[ "$h" =~ [[:space:]\'\"\\,/\;] ]]; then
        log_err "公网主机地址包含非法字符: '$h'（仅允许填写纯 IP 地址或域名，不要带 https:// 或端口）。"
        exit 2
    fi
}

validate_install_dir() {
    local d="$1"
    if [[ -z "$d" || "$d" != /* || "$d" == *".."* ]]; then
        log_err "非法的安装目录（必须为不含 .. 的绝对路径）: '$d'"
        exit 2
    fi
    case "$d" in
        "/"|"/bin"|"/boot"|"/dev"|"/etc"|"/home"|"/lib"|"/lib64"|"/opt"|"/proc"|"/root"|"/run"|"/sbin"|"/srv"|"/sys"|"/tmp"|"/usr"|"/usr/local"|"/var")
            log_err "拒绝将系统顶层目录作为安装路径: $d（例如请使用 /opt/nn-remote）"
            exit 2
            ;;
    esac
}

require_root() {
    if [[ "$(id -u)" -ne 0 ]]; then
        log_err "安装 systemd 系统服务需要 root 权限。"
        log_err "请使用 sudo 运行: sudo bash \"$0\" $*"
        exit 1
    fi
}

check_prerequisites() {
    local missing=()
    command -v python3 >/dev/null 2>&1 || missing+=("python3")
    command -v openssl >/dev/null 2>&1 || missing+=("openssl")
    command -v systemctl >/dev/null 2>&1 || missing+=("systemctl(systemd)")

    if (( ${#missing[@]} > 0 )); then
        log_err "缺少以下必需工具: ${missing[*]}"
        log_err "  Ubuntu/Debian: sudo apt update && sudo apt install -y python3 openssl curl"
        log_err "  Fedora/RHEL:   sudo dnf install -y python3 openssl curl"
        log_err "  Arch/Manjaro:  sudo pacman -S --needed python openssl curl"
        exit 1
    fi

    if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        local ver
        ver="$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null || printf 'unknown')"
        log_err "python3 版本过低（当前: $ver，最低要求: 3.10）。"
        exit 1
    fi

    if ! command -v curl >/dev/null 2>&1; then
        log_warn "未检测到 curl，健康检查阶段将自动回退使用 python3 探测 /nn/healthz。"
    fi

    if [[ ! -f "$REPO_DIR/relay/relay_server.py" ]]; then
        log_err "未在源目录找到 relay/relay_server.py: $REPO_DIR"
        exit 1
    fi
}

generate_token() {
    python3 -c 'import secrets; print("nn_" + secrets.token_urlsafe(32))'
}

ensure_service_user() {
    if id -u "$SERVICE_USER" >/dev/null 2>&1; then
        return 0
    fi
    local nologin_shell="/usr/sbin/nologin"
    [[ -x "$nologin_shell" ]] || nologin_shell="/sbin/nologin"
    [[ -x "$nologin_shell" ]] || nologin_shell="/bin/false"

    if command -v useradd >/dev/null 2>&1; then
        log_info "正在创建专用系统运行用户: $SERVICE_USER"
        useradd --system --no-create-home --home-dir "$INSTALL_DIR" --shell "$nologin_shell" "$SERVICE_USER"
    elif command -v adduser >/dev/null 2>&1; then
        log_info "正在创建专用系统运行用户: $SERVICE_USER"
        adduser --system --no-create-home --home "$INSTALL_DIR" --shell "$nologin_shell" "$SERVICE_USER"
    else
        log_warn "无法创建用户 $SERVICE_USER，自动回退使用 nobody。"
        SERVICE_USER="nobody"
    fi
}

deploy_files() {
    mkdir -p "$INSTALL_DIR/relay/certs"
    local src_real dst_real
    src_real="$(cd -P "$REPO_DIR" && pwd)"
    dst_real="$(cd -P "$INSTALL_DIR" && pwd)"
    INSTALL_DIR="$dst_real"

    if [[ "$src_real" != "$dst_real" ]]; then
        log_info "正在部署中继程序与网页端静态资源到: $INSTALL_DIR"
        cp -f -- "$src_real/relay/relay_server.py" "$INSTALL_DIR/relay/relay_server.py"
        if [[ -d "$src_real/web" ]]; then
            mkdir -p "$INSTALL_DIR/web"
            # 仅逐文件同步 web/，保留目录内其他自定义项
            while IFS= read -r -d '' f; do
                local rel="${f#"$src_real/"}"
                mkdir -p "$(dirname "$INSTALL_DIR/$rel")"
                cp -f -- "$f" "$INSTALL_DIR/$rel"
            done < <(find "$src_real/web" -type f -print0)
        fi
    else
        log_info "使用当前目录就地部署中继: $INSTALL_DIR"
    fi

    # 确保服务用户拥有目录读取权限
    chmod 0755 "$INSTALL_DIR" "$INSTALL_DIR/relay"
    chmod 0644 "$INSTALL_DIR/relay/relay_server.py"
    if [[ -d "$INSTALL_DIR/web" ]]; then
        chmod -R a+rX "$INSTALL_DIR/web"
    fi
}

generate_self_signed_cert() {
    local cert_dir="$INSTALL_DIR/relay/certs"
    local cert_file="$cert_dir/relay.crt"
    local key_file="$cert_dir/relay.key"

    mkdir -p "$cert_dir"

    if [[ -f "$cert_file" && -f "$key_file" && "$FORCE_CERT" -eq 0 ]]; then
        if (( NON_INTERACTIVE == 1 )); then
            log_info "检测到现有 TLS 证书，保留不变（如需重签请传 --force-cert）: $cert_file"
            chown "$SERVICE_USER" "$cert_dir" "$cert_file" "$key_file" 2>/dev/null || true
            chmod 0750 "$cert_dir"
            chmod 0644 "$cert_file"
            chmod 0600 "$key_file"
            return 0
        else
            local ans=""
            printf '检测到已有证书 %s，是否重新签发 10 年自签证书？[y/N]: ' "$cert_file"
            read -r ans || ans=""
            case "$ans" in
                y|Y|yes|YES) ;;
                *)
                    log_info "保留现有证书: $cert_file"
                    chown "$SERVICE_USER" "$cert_dir" "$cert_file" "$key_file" 2>/dev/null || true
                    chmod 0750 "$cert_dir"
                    chmod 0644 "$cert_file"
                    chmod 0600 "$key_file"
                    return 0
                    ;;
            esac
        fi
    fi

    # 精准识别 IPv4 / IPv6 / DNS 并生成 SAN 列表
    local san_ext=""
    san_ext="$(python3 - "$RELAY_HOST" <<'PY'
import ipaddress
import sys

host = sys.argv[1].strip()
entries = []
try:
    ip = ipaddress.ip_address(host)
    entries.append(f"IP:{ip}")
    if str(ip) != "127.0.0.1":
        entries.append("IP:127.0.0.1")
    entries.append("DNS:localhost")
except ValueError:
    entries.append(f"DNS:{host}")
    if host.lower() != "localhost":
        entries.append("DNS:localhost")
    entries.append("IP:127.0.0.1")

print(",".join(entries))
PY
)"

    OPENSSL_CNF_TMP="$(mktemp "${TMPDIR:-/tmp}/nn-relay-openssl.XXXXXX.cnf")"
    cat > "$OPENSSL_CNF_TMP" <<EOF
[req]
default_bits       = 2048
distinguished_name = req_distinguished_name
x509_extensions    = v3_req
prompt             = no

[req_distinguished_name]
CN = ${RELAY_HOST:0:64}

[v3_req]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, digitalSignature, keyEncipherment, keyCertSign
extendedKeyUsage = serverAuth
subjectAltName = ${san_ext}
EOF

    log_info "正在生成 10 年自签 TLS 证书（SAN: ${san_ext}）..."
    openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 3650 \
        -config "$OPENSSL_CNF_TMP" -extensions v3_req \
        -keyout "$key_file" -out "$cert_file" 2>/dev/null

    chown "$SERVICE_USER" "$cert_dir" "$cert_file" "$key_file" 2>/dev/null || true
    chmod 0750 "$cert_dir"
    chmod 0644 "$cert_file"
    chmod 0600 "$key_file"
    log_info "TLS 证书已生成: $cert_file (私钥权限 0600: $key_file)"
}

install_systemd_service() {
    local cert_file="$INSTALL_DIR/relay/certs/relay.crt"
    local key_file="$INSTALL_DIR/relay/certs/relay.key"
    local pwa_root="$INSTALL_DIR/web"
    local python_abs
    python_abs="$(command -v python3)"

    mkdir -p "$ENV_DIR"
    chmod 0700 "$ENV_DIR"

    # 将 NN_TOKEN 与运行参数写入仅 root 可读的 0600 环境文件（systemd 降权前读取）
    umask 077
    cat > "$ENV_FILE" <<EOF
NN_TOKEN=${RELAY_TOKEN}
NN_RELAY_PORT=${RELAY_PORT}
NN_CERT_FILE=${cert_file}
NN_KEY_FILE=${key_file}
NN_PWA_ROOT=${pwa_root}
EOF
    chmod 0600 "$ENV_FILE"
    umask 022

    local wd_q py_q script_q
    wd_q="$(quote_systemd_path "$INSTALL_DIR")"
    py_q="$(quote_systemd_path "$python_abs")"
    script_q="$(quote_systemd_path "$INSTALL_DIR/relay/relay_server.py")"

    local cap_lines=""
    if (( RELAY_PORT < 1024 )); then
        cap_lines=$'AmbientCapabilities=CAP_NET_BIND_SERVICE\nCapabilityBoundingSet=CAP_NET_BIND_SERVICE'
    fi

    cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=nn-remote Public Relay Server
Documentation=https://github.com/Robin1548/nn-remote
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${SERVICE_USER}
WorkingDirectory=${wd_q}
EnvironmentFile=${ENV_FILE}
Environment=PYTHONUNBUFFERED=1
ExecStart=${py_q} ${script_q}
Restart=always
RestartSec=3
TimeoutStopSec=15
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
${cap_lines}

[Install]
WantedBy=multi-user.target
EOF
    chmod 0644 "$SERVICE_FILE"
    log_info "已写入 systemd 服务配置: $SERVICE_FILE"

    systemctl daemon-reload
    systemctl enable nn-relay.service >/dev/null 2>&1 || systemctl enable nn-relay.service
    systemctl restart nn-relay.service
}

probe_relay_health() {
    local cert_file="$INSTALL_DIR/relay/certs/relay.crt"
    local health_url="https://127.0.0.1:${RELAY_PORT}/nn/healthz"
    local resp=""
    local ok=0
    local i=0

    log_info "正在探测中继健康接口: $health_url ..."
    while (( i < 30 )); do
        if command -v curl >/dev/null 2>&1; then
            if resp="$(curl -fsS --noproxy '*' --cacert "$cert_file" --max-time 2 "$health_url" 2>/dev/null)" && [[ "$resp" == *'"ok"'* ]]; then
                ok=1
                break
            elif resp="$(curl -kfsS --noproxy '*' --max-time 2 "$health_url" 2>/dev/null)" && [[ "$resp" == *'"ok"'* ]]; then
                ok=1
                break
            fi
        else
            if resp="$(python3 - "$health_url" "$cert_file" <<'PY' 2>/dev/null
import ssl
import sys
import urllib.request

url, ca = sys.argv[1], sys.argv[2]
ctx = ssl.create_default_context(cafile=ca)
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=ctx),
)
with opener.open(url, timeout=2) as r:
    if r.status != 200:
        sys.exit(1)
    sys.stdout.write(r.read().decode("utf-8", errors="replace"))
PY
)" && [[ "$resp" == *'"ok"'* ]]; then
                ok=1
                break
            fi
        fi
        sleep 0.5
        i=$((i + 1))
    done

    if (( ok == 1 )); then
        log_info "健康探测通过（/nn/healthz）: $resp"
        return 0
    fi

    log_err "中继服务健康探测失败（15 秒内未收到 HTTP 200 响应）: $health_url"
    log_err "以下为服务状态与最近日志："
    systemctl --no-pager -l status nn-relay.service >&2 || true
    journalctl --no-pager -u nn-relay.service -n 30 >&2 || true
    exit 1
}

print_summary() {
    local cert_file="$INSTALL_DIR/relay/certs/relay.crt"
    local config_json=""
    config_json="$(python3 - "$RELAY_HOST" "$RELAY_PORT" <<'PY'
import json
import sys

host = sys.argv[1]
port = int(sys.argv[2])
snippet = {
    "relay": {
        "host": host,
        "port": port,
        "ca_file": "data/certs/relay.crt",
    },
    "stun": {
        "host": host,
        "port": 3478,
    },
}
print(json.dumps(snippet, ensure_ascii=False, indent=2))
PY
)"

    printf '\n'
    printf '========================================================================\n'
    printf '  nn-remote 自建中继部署成功！\n'
    printf '========================================================================\n'
    printf '  中继地址:    https://%s:%s/nn/\n' "$RELAY_HOST" "$RELAY_PORT"
    printf '  健康接口:    https://%s:%s/nn/healthz\n' "$RELAY_HOST" "$RELAY_PORT"
    printf '  服务名称:    nn-relay.service（环境文件: %s）\n' "$ENV_FILE"
    printf '  TLS 公钥:    %s\n' "$cert_file"
    printf '  NN_TOKEN:    %s\n' "$RELAY_TOKEN"
    printf '\n'
    printf '[1] 同步访问令牌（必填，两端令牌必须完全一致）：\n'
    printf '  将上面的 NN_TOKEN 写入被控端电脑的 host/data/certs/agent_token.txt，\n'
    printf '  或用电脑端已有令牌重新执行：\n'
    printf '    sudo bash "%s/scripts/install_relay.sh" --host "%s" --port "%s" --token "<电脑端令牌>" --non-interactive\n' "$REPO_DIR" "$RELAY_HOST" "$RELAY_PORT"
    printf '\n'
    printf '[2] 复制自签公钥到被控端以开启严格 TLS 证书校验（推荐）：\n'
    printf '    scp root@%s:%s host/data/certs/relay.crt\n' "$RELAY_HOST" "$cert_file"
    printf '  （若暂不复制公钥，可将下方配置中的 ca_file 留空并设 "insecure_tls": true）\n'
    printf '\n'
    printf '[3] 直接粘贴到被控端 host/config.json 的配置片段：\n'
    printf '%s\n' "$config_json"
    printf '\n'
    printf '[4] 防火墙放行指令（请在服务器防火墙及云厂商安全组同时放行）：\n'
    printf '  # UFW (Ubuntu / Debian)\n'
    printf '    sudo ufw allow %s/tcp comment "nn-remote relay"\n' "$RELAY_PORT"
    printf '    # 如同机部署 coturn STUN/TURN，同时放行 3478:\n'
    printf '    sudo ufw allow 3478/udp comment "nn-remote stun"\n'
    printf '    sudo ufw allow 3478/tcp comment "nn-remote stun"\n'
    printf '\n'
    printf '  # firewalld (CentOS / RHEL / Fedora)\n'
    printf '    sudo firewall-cmd --permanent --add-port=%s/tcp\n' "$RELAY_PORT"
    printf '    sudo firewall-cmd --permanent --add-port=3478/udp\n'
    printf '    sudo firewall-cmd --permanent --add-port=3478/tcp\n'
    printf '    sudo firewall-cmd --reload\n'
    printf '\n'
    printf '  # iptables\n'
    printf '    sudo iptables -I INPUT -p tcp --dport %s -j ACCEPT\n' "$RELAY_PORT"
    printf '\n'
    printf '[5] 常用运维命令：\n'
    printf '    systemctl status nn-relay.service\n'
    printf '    journalctl -u nn-relay.service -f\n'
    printf '    curl -fsS --cacert "%s" "https://127.0.0.1:%s/nn/healthz"\n' "$cert_file" "$RELAY_PORT"
    printf '========================================================================\n'
}

main() {
    local orig_args=("$@")
    while (( $# > 0 )); do
        case "$1" in
            --host)
                if (( $# < 2 )); then
                    log_err "--host 需要提供 IP 或域名参数。"
                    exit 2
                fi
                RELAY_HOST="$2"
                shift
                ;;
            --host=*)
                RELAY_HOST="${1#--host=}"
                ;;
            --port)
                if (( $# < 2 )); then
                    log_err "--port 需要提供端口号参数。"
                    exit 2
                fi
                RELAY_PORT="$2"
                PORT_EXPLICIT=1
                shift
                ;;
            --port=*)
                RELAY_PORT="${1#--port=}"
                PORT_EXPLICIT=1
                ;;
            --token)
                if (( $# < 2 )); then
                    log_err "--token 需要提供令牌参数。"
                    exit 2
                fi
                RELAY_TOKEN="$2"
                shift
                ;;
            --token=*)
                RELAY_TOKEN="${1#--token=}"
                ;;
            --install-dir)
                if (( $# < 2 )); then
                    log_err "--install-dir 需要提供目录参数。"
                    exit 2
                fi
                INSTALL_DIR="$2"
                shift
                ;;
            --install-dir=*)
                INSTALL_DIR="${1#--install-dir=}"
                ;;
            --service-user)
                if (( $# < 2 )); then
                    log_err "--service-user 需要提供用户名参数。"
                    exit 2
                fi
                SERVICE_USER="$2"
                shift
                ;;
            --service-user=*)
                SERVICE_USER="${1#--service-user=}"
                ;;
            --force-cert)
                FORCE_CERT=1
                ;;
            -y|--non-interactive)
                NON_INTERACTIVE=1
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                log_err "未知参数: $1"
                usage >&2
                exit 2
                ;;
        esac
        shift
    done

    require_root "${orig_args[@]+"${orig_args[@]}"}"
    check_prerequisites

    # 交互式补全必填参数
    if (( NON_INTERACTIVE == 0 )); then
        if [[ -z "$RELAY_HOST" ]]; then
            local detected_ip=""
            detected_ip="$(detect_default_ip)"
            if [[ -n "$detected_ip" ]]; then
                printf '请输入中继服务器的公网 IP 或域名 [默认: %s]: ' "$detected_ip"
                read -r RELAY_HOST || RELAY_HOST=""
                [[ -n "$RELAY_HOST" ]] || RELAY_HOST="$detected_ip"
            else
                printf '请输入中继服务器的公网 IP 或域名: '
                read -r RELAY_HOST || RELAY_HOST=""
            fi
        fi

        if (( PORT_EXPLICIT == 0 )); then
            local input_port=""
            printf '请输入中继监听端口 [默认: %s]: ' "$RELAY_PORT"
            read -r input_port || input_port=""
            [[ -n "$input_port" ]] && RELAY_PORT="$input_port"
        fi

        if [[ -z "$RELAY_TOKEN" ]]; then
            local input_token=""
            printf '请输入已有 NN_TOKEN（直接回车将自动生成高强度随机令牌）: '
            read -r input_token || input_token=""
            RELAY_TOKEN="$input_token"
        fi
    else
        if [[ -z "$RELAY_HOST" ]]; then
            log_err "非交互模式（--non-interactive）下必须通过 --host 指定公网 IP 或域名。"
            exit 2
        fi
    fi

    validate_host "$RELAY_HOST"
    validate_port "$RELAY_PORT"
    validate_install_dir "$INSTALL_DIR"

    if [[ -z "$RELAY_TOKEN" ]]; then
        RELAY_TOKEN="$(generate_token)"
        log_info "已自动生成高强度随机 NN_TOKEN。"
    else
        if [[ "$RELAY_TOKEN" =~ [[:space:]] ]]; then
            log_err "NN_TOKEN 不能包含空白或换行字符。"
            exit 2
        fi
    fi

    ensure_service_user
    deploy_files
    generate_self_signed_cert
    install_systemd_service
    probe_relay_health
    print_summary
}

main "$@"
