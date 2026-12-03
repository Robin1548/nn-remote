#!/usr/bin/env bash
# nn-remote Linux 主机端启动与管理脚本
# 支持：
#   ./scripts/start_host.sh                 前台运行（供终端或 systemd ExecStart 使用）
#   ./scripts/start_host.sh -b|--background 后台运行并写日志与 PID 文件
#   ./scripts/start_host.sh --stop          优雅停止后台进程及进程组
#   ./scripts/start_host.sh --status        检查 PID 与本机 /api/health 状态
#   ./scripts/start_host.sh --pair          打印本机配对码并尝试打开配对页面
#   ./scripts/start_host.sh --help          显示帮助信息

set -euo pipefail

# 解析脚本真实所在目录（兼容符号链接与含空格路径）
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
HOST_DIR="$REPO_DIR/host"
VENV_DIR="$REPO_DIR/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"
REQ_FILE="$HOST_DIR/requirements.txt"
STAMP_FILE="$VENV_DIR/.requirements.sha256"

log_info() {
    printf '[nn] %s\n' "$*"
}

log_warn() {
    printf '[nn][WARN] %s\n' "$*" >&2
}

log_err() {
    printf '[nn][ERROR] %s\n' "$*" >&2
}

usage() {
    cat <<'EOF'
用法: scripts/start_host.sh [选项]

选项:
  (无参数)             前台启动 nn-remote Linux 被控端服务
  -b, --background     后台启动，日志写入 host/data/agent.log 并记录 PID 文件
      --stop           优雅停止由 --background 启动的后台进程及进程组
      --status         检查后台进程 PID 与本机 /api/health 健康状态
      --pair           打印本机 nn1: 配对码；若本机服务在线且有桌面则打开配对页
      --no-open        配合 --pair 使用，仅打印配对码与 URL，不自动打开浏览器
      --setup-only     仅初始化虚拟环境并校验/安装 Python 依赖，不启动服务
  -h, --help           显示此帮助信息

环境变量:
  NN_PYTHON            指定用于创建虚拟环境的 Python 3.10+ 解释器路径
  NN_HTTP_PORT         覆盖监听 HTTP 端口（默认 48080，或读 host/config.json）
  NN_DATA_DIR          覆盖数据目录（默认 host/data）
  NN_CONFIG            指定自定义 config.json 路径
EOF
}

# 查找并校验 Python >= 3.10
PYTHON_BIN=""
find_python() {
    local candidate="${NN_PYTHON:-python3}"
    if ! command -v "$candidate" >/dev/null 2>&1; then
        log_err "未找到 Python 解释器: $candidate（需要 Python 3.10 及以上版本）。"
        log_err "请先安装 Python 3："
        log_err "  Ubuntu/Debian: sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
        log_err "  Fedora/RHEL:   sudo dnf install -y python3 python3-pip"
        log_err "  Arch/Manjaro:  sudo pacman -S --needed python python-pip"
        return 1
    fi

    if ! "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        local ver
        ver="$("$candidate" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null || printf 'unknown')"
        log_err "检测到 $candidate 版本过低（当前: $ver，最低要求: 3.10）。"
        log_err "请安装 Python 3.10+，或通过环境变量 NN_PYTHON=/path/to/python3.11 指定解释器。"
        return 1
    fi

    PYTHON_BIN="$candidate"
}

# 读取有效配置（http_port 与 data_dir），与 host/nn_config.py 保持一致
HTTP_PORT="48080"
DATA_DIR="$HOST_DIR/data"
PID_FILE="$DATA_DIR/host.pid"
LOG_FILE="$DATA_DIR/agent.log"

load_runtime_paths() {
    local py=""
    if [[ -x "$VENV_PYTHON" ]]; then
        py="$VENV_PYTHON"
    elif [[ -n "$PYTHON_BIN" ]]; then
        py="$PYTHON_BIN"
    elif command -v "${NN_PYTHON:-python3}" >/dev/null 2>&1; then
        py="${NN_PYTHON:-python3}"
    fi

    if [[ -n "$py" ]]; then
        local parsed=""
        if parsed="$("$py" - "$HOST_DIR" <<'PY' 2>/dev/null
import json
import os
import sys
from pathlib import Path

host_dir = Path(sys.argv[1])
cfg_file = Path(os.environ.get("NN_CONFIG", str(host_dir / "config.json")))
cfg = {}
if cfg_file.is_file():
    try:
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}

port = os.environ.get("NN_HTTP_PORT") or cfg.get("http_port") or 48080
try:
    port = int(port)
except Exception:
    port = 48080

data_dir_raw = os.environ.get("NN_DATA_DIR") or cfg.get("data_dir") or "data"
data_dir = Path(data_dir_raw)
if not data_dir.is_absolute():
    data_dir = host_dir / data_dir

print(port)
print(data_dir)
PY
)"; then
            local p_line d_line
            p_line="$(printf '%s\n' "$parsed" | sed -n '1p')"
            d_line="$(printf '%s\n' "$parsed" | sed -n '2p')"
            if [[ "$p_line" =~ ^[0-9]+$ ]]; then
                HTTP_PORT="$p_line"
            fi
            if [[ -n "$d_line" ]]; then
                DATA_DIR="$d_line"
            fi
        fi
    else
        if [[ -n "${NN_HTTP_PORT:-}" && "${NN_HTTP_PORT}" =~ ^[0-9]+$ ]]; then
            HTTP_PORT="${NN_HTTP_PORT}"
        fi
        if [[ -n "${NN_DATA_DIR:-}" ]]; then
            if [[ "${NN_DATA_DIR}" == /* ]]; then
                DATA_DIR="${NN_DATA_DIR}"
            else
                DATA_DIR="$HOST_DIR/${NN_DATA_DIR}"
            fi
        fi
    fi

    PID_FILE="$DATA_DIR/host.pid"
    LOG_FILE="$DATA_DIR/agent.log"
}

compute_sha256() {
    local file="$1"
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$file" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$file" | awk '{print $1}'
    else
        "$PYTHON_BIN" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$file"
    fi
}

is_venv_healthy() {
    [[ -x "$VENV_PYTHON" ]] || return 1
    "$VENV_PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1 || return 1
    "$VENV_PYTHON" -m pip --version >/dev/null 2>&1 || return 1
    return 0
}

ensure_venv_and_deps() {
    find_python

    if [[ ! -f "$REQ_FILE" ]]; then
        log_err "未找到依赖文件: $REQ_FILE"
        exit 1
    fi

    if ! is_venv_healthy; then
        if [[ -e "$VENV_DIR" ]]; then
            log_warn "检测到现有虚拟环境不完整或已损坏，正在重新创建: $VENV_DIR"
            # 安全防呆：仅允许清理明确位于仓库根目录下的 .venv
            if [[ "$VENV_DIR" == "$REPO_DIR/.venv" && -n "$REPO_DIR" && "$REPO_DIR" != "/" ]]; then
                rm -rf -- "$VENV_DIR"
            else
                log_err "异常的虚拟环境路径，拒绝自动清理: $VENV_DIR"
                exit 1
            fi
        fi

        log_info "正在创建虚拟环境: $VENV_DIR ..."
        if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
            log_err "创建虚拟环境失败（可能缺少 python3-venv / ensurepip 模块）。"
            log_err "请安装对应系统包后重试："
            log_err "  Ubuntu/Debian: sudo apt update && sudo apt install -y python3-venv"
            log_err "  Fedora/RHEL:   sudo dnf install -y python3"
            log_err "  Arch/Manjaro:  sudo pacman -S --needed python"
            exit 1
        fi

        if ! is_venv_healthy; then
            log_err "虚拟环境创建完成但校验失败（缺少可用 python 或 pip）：$VENV_DIR"
            exit 1
        fi
    fi

    local req_hash=""
    req_hash="$(compute_sha256 "$REQ_FILE")"
    if [[ -z "$req_hash" ]]; then
        log_err "计算 $REQ_FILE 的 SHA-256 哈希失败。"
        exit 1
    fi

    local saved_hash=""
    if [[ -f "$STAMP_FILE" ]]; then
        saved_hash="$(tr -d '[:space:]' < "$STAMP_FILE" 2>/dev/null || true)"
    fi

    if [[ -n "$saved_hash" && "$saved_hash" == "$req_hash" ]]; then
        return 0
    fi

    # 删除旧标记，确保若安装中断，下次运行必定重新校验并安装
    rm -f -- "$STAMP_FILE"

    log_info "正在升级 pip ..."
    if ! "$VENV_PYTHON" -m pip install --upgrade pip; then
        log_err "pip 升级失败（pip install --upgrade pip 返回非零），已中止启动。请检查网络或代理配置后重新运行本脚本。"
        exit 1
    fi

    log_info "正在安装主机端 Python 依赖 ($REQ_FILE) ..."
    if ! "$VENV_PYTHON" -m pip install -r "$REQ_FILE"; then
        log_err "依赖安装失败（pip install -r host/requirements.txt 返回非零），已中止启动，不会拉起 server.py。"
        log_err "修复网络或系统编译依赖后直接重新运行本脚本即可自动重试，无需手动删除 .venv。"
        exit 1
    fi

    # 仅在全部依赖安装成功后原子写入 SHA-256 标记
    local tmp_stamp="$STAMP_FILE.tmp.$$"
    printf '%s\n' "$req_hash" > "$tmp_stamp"
    mv -f -- "$tmp_stamp" "$STAMP_FILE"
    log_info "依赖安装完成，已记录校验标记: $STAMP_FILE"
}

# 检查 Linux 图形会话类型与 X11/Wayland 系统依赖，仅提示不阻断正常启动
check_linux_session_and_deps() {
    if [[ "$(uname -s 2>/dev/null || true)" != "Linux" ]]; then
        return 0
    fi

    local display_val="${DISPLAY:-}"
    local wayland_val="${WAYLAND_DISPLAY:-}"
    local session_type="${XDG_SESSION_TYPE:-}"

    if [[ -n "$wayland_val" || "$session_type" == "wayland" ]]; then
        log_warn "检测到当前为 Wayland 会话（WAYLAND_DISPLAY=${wayland_val:-未设}, XDG_SESSION_TYPE=${session_type:-未设}）。"
        log_warn "Linux 全屏采集与原生低延迟键鼠注入在 X11/Xorg 会话下体验最完整；Wayland 下采集可能受限或仅可见 XWayland 窗口。"
        log_warn "建议在登录界面切换至 X11/Xorg 会话；若坚持使用 Wayland，请安装 wl-clipboard 与 ydotool（详见 docs/linux.md）。"

        local wl_missing=()
        command -v wl-copy >/dev/null 2>&1 || command -v wl-paste >/dev/null 2>&1 || wl_missing+=("wl-clipboard")
        command -v ydotool >/dev/null 2>&1 || wl_missing+=("ydotool")
        if (( ${#wl_missing[@]} > 0 )); then
            log_warn "Wayland 可选工具缺失: ${wl_missing[*]}"
            log_warn "  Ubuntu/Debian: sudo apt install -y wl-clipboard ydotool"
            log_warn "  Fedora/RHEL:   sudo dnf install -y wl-clipboard ydotool"
            log_warn "  Arch/Manjaro:  sudo pacman -S --needed wl-clipboard ydotool"
        fi
    elif [[ -n "$display_val" ]]; then
        log_info "检测到 X11 图形会话（DISPLAY=$display_val）。"
    else
        log_warn "未检测到 DISPLAY 或 WAYLAND_DISPLAY 环境变量（可能处于纯 SSH 或无头环境）。"
        log_warn "若本机已登录桌面，可通过 export DISPLAY=:0 指定显示，或使用 systemd --user 服务启动。"
    fi

    # 检查 X11 关键动态库与工具
    local py_check="${VENV_PYTHON}"
    [[ -x "$py_check" ]] || py_check="${PYTHON_BIN:-python3}"

    local missing=()
    if command -v "$py_check" >/dev/null 2>&1; then
        if ! "$py_check" -c 'import ctypes; ctypes.CDLL("libX11.so.6")' >/dev/null 2>&1; then
            missing+=("libX11.so.6")
        fi
        if ! "$py_check" -c 'import ctypes; ctypes.CDLL("libXtst.so.6")' >/dev/null 2>&1; then
            missing+=("libXtst.so.6")
        fi
    fi

    command -v xrandr >/dev/null 2>&1 || missing+=("xrandr")
    if ! command -v xclip >/dev/null 2>&1 && ! command -v xsel >/dev/null 2>&1; then
        missing+=("xclip/xsel")
    fi

    if (( ${#missing[@]} > 0 )); then
        log_warn "检测到以下 Linux X11 运行依赖缺失: ${missing[*]}"
        log_warn "缺少这些组件会导致键鼠注入、多屏分辨率切换或剪贴板同步降级，请按发行版安装："
        log_warn "  Ubuntu/Debian: sudo apt update && sudo apt install -y libxtst6 libx11-6 x11-xserver-utils xclip xdotool x11-utils"
        log_warn "  Fedora/RHEL:   sudo dnf install -y libXtst libX11 xrandr xclip xdotool xorg-x11-utils"
        log_warn "  Arch/Manjaro:  sudo pacman -S --needed libxtst libx11 xorg-xrandr xclip xdotool xorg-xprop"
    fi
}

is_pid_running() {
    local pid="$1"
    [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null
}

is_nn_host_process() {
    local pid="$1"
    is_pid_running "$pid" || return 1
    local cmd=""
    if [[ -r "/proc/$pid/cmdline" ]]; then
        cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
    else
        cmd="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    fi
    [[ "$cmd" == *"server.py"* ]]
}

probe_health() {
    local url="http://127.0.0.1:${HTTP_PORT}/api/health"
    if command -v curl >/dev/null 2>&1; then
        curl -fsS --noproxy '*' --max-time 2 "$url" 2>/dev/null
        return $?
    fi
    local py=""
    if [[ -x "$VENV_PYTHON" ]]; then
        py="$VENV_PYTHON"
    elif command -v "${NN_PYTHON:-python3}" >/dev/null 2>&1; then
        py="${NN_PYTHON:-python3}"
    fi
    if [[ -n "$py" ]]; then
        "$py" - "$url" <<'PY' 2>/dev/null
import sys
import urllib.request

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(sys.argv[1], timeout=2) as resp:
    if resp.status != 200:
        sys.exit(1)
    sys.stdout.write(resp.read().decode("utf-8", errors="replace"))
PY
        return $?
    fi
    return 1
}

read_pid_file() {
    if [[ -f "$PID_FILE" ]]; then
        tr -d '[:space:]' < "$PID_FILE" 2>/dev/null || true
    fi
}

do_stop() {
    load_runtime_paths
    local pid=""
    pid="$(read_pid_file)"

    if [[ -z "$pid" ]]; then
        log_info "未找到后台 PID 文件（$PID_FILE），后台服务似乎未运行。"
        return 0
    fi

    if ! is_pid_running "$pid"; then
        log_warn "PID 文件中的进程（PID=$pid）已不存在，正在清理过期 PID 文件。"
        rm -f -- "$PID_FILE"
        return 0
    fi

    if ! is_nn_host_process "$pid"; then
        log_warn "PID=$pid 对应的进程并非 nn-remote server.py，为避免误杀不发送终止信号，仅清理过期 PID 文件。"
        rm -f -- "$PID_FILE"
        return 1
    fi

    local target_pgid="" self_pgid=""
    target_pgid="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d '[:space:]' || true)"
    self_pgid="$(ps -o pgid= -p "$$" 2>/dev/null | tr -d '[:space:]' || true)"

    local kill_group=0
    if [[ "$target_pgid" =~ ^[0-9]+$ && "$target_pgid" -gt 1 && "$target_pgid" != "$self_pgid" ]]; then
        kill_group=1
    fi

    if (( kill_group == 1 )); then
        log_info "正在优雅停止 nn-remote 后台进程组（PID=$pid, PGID=$target_pgid）..."
        kill -TERM -- "-$target_pgid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    else
        log_info "正在优雅停止 nn-remote 后台进程（PID=$pid）..."
        if command -v pkill >/dev/null 2>&1; then
            pkill -TERM -P "$pid" 2>/dev/null || true
        fi
        kill -TERM "$pid" 2>/dev/null || true
    fi

    local waited=0
    while is_pid_running "$pid" && (( waited < 80 )); do
        sleep 0.1
        waited=$((waited + 1))
    done

    if is_pid_running "$pid"; then
        log_warn "进程未在超时内退出，发送 SIGKILL 强制结束..."
        if (( kill_group == 1 )); then
            kill -KILL -- "-$target_pgid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
        else
            if command -v pkill >/dev/null 2>&1; then
                pkill -KILL -P "$pid" 2>/dev/null || true
            fi
            kill -KILL "$pid" 2>/dev/null || true
        fi
        sleep 0.2
    fi

    rm -f -- "$PID_FILE"
    if is_pid_running "$pid"; then
        log_err "停止进程 PID=$pid 失败，请手动检查。"
        return 1
    fi

    log_info "nn-remote 后台服务已停止。"
}

do_status() {
    load_runtime_paths
    local pid="" pid_state="未记录"
    pid="$(read_pid_file)"
    if [[ -n "$pid" ]]; then
        if is_nn_host_process "$pid"; then
            pid_state="运行中 (PID=$pid)"
        elif is_pid_running "$pid"; then
            pid_state="PID=$pid 已被其它进程复用（过期 PID 文件）"
        else
            pid_state="已退出（残留 PID=$pid）"
        fi
    fi

    local health_resp="" health_ok=0
    if health_resp="$(probe_health)"; then
        health_ok=1
    fi

    printf 'nn-remote 主机端状态:\n'
    printf '  仓库目录: %s\n' "$REPO_DIR"
    printf '  后台 PID: %s (%s)\n' "$pid_state" "$PID_FILE"
    printf '  日志文件: %s\n' "$LOG_FILE"
    printf '  健康接口: http://127.0.0.1:%s/api/health -> ' "$HTTP_PORT"
    if (( health_ok == 1 )); then
        printf '正常 (%s)\n' "$health_resp"
        return 0
    else
        printf '未响应\n'
        return 3
    fi
}

do_pair() {
    local no_open="$1"
    load_runtime_paths

    local py=""
    if [[ -x "$VENV_PYTHON" ]]; then
        py="$VENV_PYTHON"
    else
        find_python
        py="$PYTHON_BIN"
    fi

    local code=""
    if ! code="$("$py" - "$HOST_DIR" <<'PY'
import sys
from pathlib import Path

host_dir = Path(sys.argv[1])
sys.path.insert(0, str(host_dir))
import nn_config

tok = nn_config.load_or_create_token()
print(nn_config.pair_code(tok))
PY
)"; then
        log_err "生成或读取配对码失败，请确认 $HOST_DIR/nn_config.py 完整。"
        exit 1
    fi

    local pair_url="http://127.0.0.1:${HTTP_PORT}/pair"
    printf '\n'
    printf '=== nn-remote 本机配对码（含访问令牌，等同控制密码，请勿外传）===\n'
    printf '%s\n' "$code"
    printf '==================================================================\n'
    printf '本机配对页面（含二维码）: %s\n' "$pair_url"

    if probe_health >/dev/null 2>&1; then
        if (( no_open == 0 )) && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] && command -v xdg-open >/dev/null 2>&1; then
            log_info "正在通过默认浏览器打开本机配对页面 ..."
            nohup xdg-open "$pair_url" >/dev/null 2>&1 &
        fi
    else
        log_warn "本机服务当前未启动，配对页面暂不可访问；请先运行 ./scripts/start_host.sh 或 --background。"
    fi
}

do_start_background() {
    ensure_venv_and_deps
    load_runtime_paths
    check_linux_session_and_deps

    local existing_pid=""
    existing_pid="$(read_pid_file)"
    if [[ -n "$existing_pid" ]] && is_nn_host_process "$existing_pid"; then
        log_info "nn-remote 已在后台运行（PID=$existing_pid）。如需重启，请先运行 --stop。"
        return 0
    fi

    mkdir -p "$DATA_DIR"
    rm -f -- "$PID_FILE"

    log_info "正在后台启动 nn-remote 主机端，日志写入: $LOG_FILE"
    local bg_pid=""
    if ! bg_pid="$("$VENV_PYTHON" - "$VENV_PYTHON" "$HOST_DIR" "$LOG_FILE" <<'PY'
import os
import subprocess
import sys

py_bin, host_dir, log_file = sys.argv[1], sys.argv[2], sys.argv[3]
server_py = os.path.join(host_dir, "server.py")
with open(log_file, "ab", buffering=0) as lf, open(os.devnull, "rb") as devnull:
    proc = subprocess.Popen(
        [py_bin, server_py],
        cwd=host_dir,
        stdin=devnull,
        stdout=lf,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
print(proc.pid)
PY
)"; then
        log_err "后台拉起 server.py 失败。"
        exit 1
    fi
    if [[ ! "$bg_pid" =~ ^[0-9]+$ ]]; then
        log_err "获取后台进程 PID 失败（得到: $bg_pid）。"
        exit 1
    fi
    printf '%s\n' "$bg_pid" > "$PID_FILE"

    # 等待服务拉起并探测健康接口（最多约 6 秒）
    local i=0 ready=0
    while (( i < 30 )); do
        if ! is_pid_running "$bg_pid"; then
            log_err "后台进程（PID=$bg_pid）启动后立即退出！请查看日志：$LOG_FILE"
            if [[ -f "$LOG_FILE" ]]; then
                tail -n 20 "$LOG_FILE" >&2 || true
            fi
            rm -f -- "$PID_FILE"
            exit 1
        fi
        if probe_health >/dev/null 2>&1; then
            ready=1
            break
        fi
        sleep 0.2
        i=$((i + 1))
    done

    if (( ready == 1 )); then
        log_info "nn-remote 已在后台就绪（PID=$bg_pid）。"
    else
        log_warn "后台进程已启动（PID=$bg_pid），但 /api/health 暂未就绪，请稍后运行 --status 或查看日志：$LOG_FILE"
    fi
    log_info "打开 http://127.0.0.1:${HTTP_PORT}/pair 或运行 ./scripts/start_host.sh --pair 获取配对码。"
}

do_start_foreground() {
    ensure_venv_and_deps
    load_runtime_paths
    check_linux_session_and_deps

    mkdir -p "$DATA_DIR"
    log_info "启动 nn-remote 主机端（HTTP 端口: ${HTTP_PORT}）..."
    log_info "本机配对页面: http://127.0.0.1:${HTTP_PORT}/pair"
    cd "$HOST_DIR"
    exec "$VENV_PYTHON" "$HOST_DIR/server.py"
}

main() {
    local mode="foreground"
    local no_open=0

    while (( $# > 0 )); do
        case "$1" in
            -b|--background)
                mode="background"
                ;;
            --stop)
                mode="stop"
                ;;
            --status)
                mode="status"
                ;;
            --pair)
                mode="pair"
                ;;
            --no-open)
                no_open=1
                ;;
            --setup-only)
                mode="setup"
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

    case "$mode" in
        foreground) do_start_foreground ;;
        background) do_start_background ;;
        stop)       do_stop ;;
        status)     do_status ;;
        pair)       do_pair "$no_open" ;;
        setup)      ensure_venv_and_deps ;;
    esac
}

main "$@"
