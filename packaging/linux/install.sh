#!/usr/bin/env bash
# nn-remote Linux 用户级安装脚本
# 默认安装到 ~/.local/share/nn-remote（或通过 --prefix 指定自定义目录），
# 安装 systemd --user 服务与桌面应用快捷方式，并记录严格安装清单供安全卸载使用。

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
REPO_DIR="$(cd -P "$SCRIPT_DIR/../.." >/dev/null 2>&1 && pwd)"

XDG_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
XDG_CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}"

INSTALL_DIR="$XDG_DATA_DIR/nn-remote"
INSTALL_SERVICE=1
ENABLE_SERVICE=0
INSTALL_DESKTOP=1
SETUP_VENV=0

log_info() {
    printf '[nn-install] %s\n' "$*"
}

log_warn() {
    printf '[nn-install][WARN] %s\n' "$*" >&2
}

log_err() {
    printf '[nn-install][ERROR] %s\n' "$*" >&2
}

usage() {
    cat <<'EOF'
用法: packaging/linux/install.sh [选项]

选项:
  --prefix <目录>      指定安装目录（默认: ~/.local/share/nn-remote）
  --enable-service     安装后立即执行 systemctl --user enable --now nn-remote-host.service
  --no-service         跳过安装 systemd --user 服务文件
  --no-desktop         跳过安装桌面快捷方式 (.desktop)
  --setup-venv         安装完成后立即初始化 .venv 并安装 Python 依赖
  -h, --help           显示此帮助信息
EOF
}

# 将路径规范化为绝对路径（不要求末尾目录已存在）
normalize_path() {
    local raw="$1"
    if [[ "$raw" == "~" ]]; then
        raw="$HOME"
    elif [[ "$raw" == "~/"* ]]; then
        raw="$HOME/${raw#~/}"
    fi
    if [[ "$raw" != /* ]]; then
        raw="$(pwd)/$raw"
    fi
    # 去除多余尾部斜杠（保留根 /）
    while [[ "$raw" != "/" && "$raw" == */ ]]; do
        raw="${raw%/}"
    done
    printf '%s\n' "$raw"
}

validate_install_dir() {
    local target="$1"
    if [[ -z "$target" || "$target" == *".."* ]]; then
        log_err "非法的安装目录路径: '$target'"
        exit 1
    fi

    local home_norm
    home_norm="$(normalize_path "$HOME")"
    local xdg_data_norm
    xdg_data_norm="$(normalize_path "$XDG_DATA_DIR")"

    case "$target" in
        "/"|"/bin"|"/boot"|"/dev"|"/etc"|"/home"|"/lib"|"/lib64"|"/opt"|"/proc"|"/root"|"/run"|"/sbin"|"/srv"|"/sys"|"/tmp"|"/usr"|"/usr/local"|"/usr/local/share"|"/usr/share"|"/var"|"$home_norm"|"$home_norm/.local"|"$home_norm/.config"|"$xdg_data_norm")
            log_err "拒绝将系统或顶层共享目录作为安装根目录: $target"
            log_err "请指定独立的 nn-remote 子目录，例如: --prefix \"$xdg_data_norm/nn-remote\" 或 --prefix \"/opt/nn-remote\""
            exit 1
            ;;
    esac
}

# 纯字面量安全模板替换（不受 sed 分隔符或 &/\ 特殊字符影响）
replace_literal_in_line() {
    local line="$1"
    local token="$2"
    local value="$3"
    local out=""
    while [[ "$line" == *"$token"* ]]; do
        out+="${line%%"$token"*}$value"
        line="${line#*"$token"}"
    done
    printf '%s' "$out$line"
}

# 按 XDG Desktop Entry Exec 规范转义参数路径（含空格或特殊字符时加双引号）
quote_desktop_arg() {
    local arg="$1"
    if [[ "$arg" =~ [[:space:]\"\`\$\\\'\&\|\;\<\>\(\)\*\?\#\~] ]]; then
        local escaped="$arg"
        escaped="${escaped//\\/\\\\}"
        escaped="${escaped//\"/\\\"}"
        escaped="${escaped//\$/\\\$}"
        escaped="${escaped//\`/\\\`}"
        printf '"%s"' "$escaped"
    else
        printf '%s' "$arg"
    fi
}

# 按 systemd ExecStart / WorkingDirectory 规范转义含空格路径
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

MANIFEST_TMP=""
cleanup_tmp() {
    if [[ -n "$MANIFEST_TMP" && -f "$MANIFEST_TMP" ]]; then
        rm -f -- "$MANIFEST_TMP"
    fi
}
trap cleanup_tmp EXIT

record_manifest() {
    printf '%s\n' "$1" >> "$MANIFEST_TMP"
}

copy_single_file() {
    local src="$1"
    local dst="$2"
    local dst_dir
    dst_dir="$(dirname "$dst")"
    mkdir -p "$dst_dir"
    if [[ "$src" != "$dst" ]]; then
        cp -f -- "$src" "$dst"
    fi
    record_manifest "$dst"
}

copy_tree() {
    local rel_dir="$1"
    local src_root="$REPO_DIR/$rel_dir"
    local dst_root="$INSTALL_DIR/$rel_dir"

    if [[ ! -d "$src_root" ]]; then
        return 0
    fi

    while IFS= read -r -d '' src_file; do
        local rel_path="${src_file#"$REPO_DIR/"}"
        # 跳过运行态数据、用户配置、缓存与编译产物
        case "$rel_path" in
            host/data/*|host/config.json|*/__pycache__/*|__pycache__/*|*.pyc|*.pyo|*/.DS_Store)
                continue
                ;;
        esac
        copy_single_file "$src_file" "$INSTALL_DIR/$rel_path"
    done < <(find "$src_root" -type f -print0)
}

main() {
    while (( $# > 0 )); do
        case "$1" in
            --prefix)
                if (( $# < 2 )); then
                    log_err "--prefix 需要指定目录参数。"
                    exit 2
                fi
                INSTALL_DIR="$2"
                shift
                ;;
            --prefix=*)
                INSTALL_DIR="${1#--prefix=}"
                ;;
            --enable-service)
                ENABLE_SERVICE=1
                ;;
            --no-service)
                INSTALL_SERVICE=0
                ;;
            --no-desktop)
                INSTALL_DESKTOP=0
                ;;
            --setup-venv)
                SETUP_VENV=1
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

    if [[ ! -f "$REPO_DIR/host/server.py" || ! -f "$REPO_DIR/scripts/start_host.sh" ]]; then
        log_err "未在源目录中找到 nn-remote 核心文件: $REPO_DIR"
        exit 1
    fi

    INSTALL_DIR="$(normalize_path "$INSTALL_DIR")"
    validate_install_dir "$INSTALL_DIR"

    mkdir -p "$INSTALL_DIR"
    # 解析规范绝对路径（处理已有符号链接父目录）
    INSTALL_DIR="$(cd -P "$INSTALL_DIR" >/dev/null 2>&1 && pwd)"
    validate_install_dir "$INSTALL_DIR"

    MANIFEST_TMP="$(mktemp "${TMPDIR:-/tmp}/nn-manifest.XXXXXX")"

    if [[ "$REPO_DIR" == "$INSTALL_DIR" ]]; then
        log_info "目标目录与源目录相同，执行就地配置与清单生成: $INSTALL_DIR"
    else
        log_info "正在安装 nn-remote 到: $INSTALL_DIR"
    fi

    # 复制运行时所需目录（自动保留已有 host/data 与 host/config.json）
    copy_tree "host"
    copy_tree "web"
    copy_tree "desktop"
    copy_tree "relay"
    copy_tree "packaging/linux"

    # 复制核心 Linux 运维脚本
    for script_rel in "scripts/start_host.sh" "scripts/install_relay.sh"; do
        if [[ -f "$REPO_DIR/$script_rel" ]]; then
            copy_single_file "$REPO_DIR/$script_rel" "$INSTALL_DIR/$script_rel"
        fi
    done

    # 复制文档与基础元信息文件
    for doc_rel in "VERSION" "LICENSE" "README.md" "THIRD_PARTY_NOTICES.md" "docs/linux.md" "docs/relay.md"; do
        if [[ -f "$REPO_DIR/$doc_rel" ]]; then
            copy_single_file "$REPO_DIR/$doc_rel" "$INSTALL_DIR/$doc_rel"
        fi
    done

    # 配置脚本可执行权限
    for exec_rel in \
        "scripts/start_host.sh" \
        "scripts/install_relay.sh" \
        "packaging/linux/install.sh" \
        "packaging/linux/uninstall.sh" \
        "desktop/nn_desktop.py"; do
        if [[ -f "$INSTALL_DIR/$exec_rel" ]]; then
            chmod 0755 "$INSTALL_DIR/$exec_rel"
        fi
    done

    # 安装 systemd --user 服务文件
    local service_dir="$XDG_CONFIG_DIR/systemd/user"
    local service_file="$service_dir/nn-remote-host.service"
    local service_tpl="$REPO_DIR/packaging/linux/nn-remote-host.service"
    if (( INSTALL_SERVICE == 1 )); then
        if [[ ! -f "$service_tpl" ]]; then
            log_err "缺少 systemd 服务模板: $service_tpl"
            exit 1
        fi
        mkdir -p "$service_dir"
        local wd_val exec_val
        wd_val="$(quote_systemd_path "$INSTALL_DIR/host")"
        exec_val="$(quote_systemd_path "$INSTALL_DIR/scripts/start_host.sh")"

        : > "$service_file"
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" == "WorkingDirectory=%h/.local/share/nn-remote/host" ]]; then
                line="WorkingDirectory=$wd_val"
            elif [[ "$line" == "ExecStart=%h/.local/share/nn-remote/scripts/start_host.sh" ]]; then
                line="ExecStart=$exec_val"
            else
                line="$(replace_literal_in_line "$line" "%h/.local/share/nn-remote" "$INSTALL_DIR")"
            fi
            printf '%s\n' "$line" >> "$service_file"
        done < "$service_tpl"
        chmod 0644 "$service_file"
        record_manifest "$service_file"
        log_info "已安装 systemd 用户服务: $service_file"
    fi

    # 安装 XDG 桌面快捷方式
    local apps_dir="$XDG_DATA_DIR/applications"
    local desktop_file="$apps_dir/nn-remote.desktop"
    local desktop_tpl="$REPO_DIR/packaging/linux/nn-remote.desktop"
    if (( INSTALL_DESKTOP == 1 )); then
        if [[ ! -f "$desktop_tpl" ]]; then
            log_err "缺少桌面快捷方式模板: $desktop_tpl"
            exit 1
        fi
        mkdir -p "$apps_dir"
        local desktop_script="$INSTALL_DIR/desktop/nn_desktop.py"
        local exec_arg
        exec_arg="$(quote_desktop_arg "$desktop_script")"

        : > "$desktop_file"
        while IFS= read -r line || [[ -n "$line" ]]; do
            line="$(replace_literal_in_line "$line" "@EXEC_SCRIPT@" "$exec_arg")"
            line="$(replace_literal_in_line "$line" "@INSTALL_DIR@" "$INSTALL_DIR")"
            printf '%s\n' "$line" >> "$desktop_file"
        done < "$desktop_tpl"
        chmod 0755 "$desktop_file"
        record_manifest "$desktop_file"
        log_info "已安装桌面快捷方式: $desktop_file"

        if [[ ! -f "$desktop_script" ]]; then
            log_warn "注意: 当前目录尚未包含 $desktop_script（桌面控制中心文件），合并 desktop/ 模块后快捷方式即可直接启动。"
        fi

        if command -v update-desktop-database >/dev/null 2>&1; then
            update-desktop-database "$apps_dir" >/dev/null 2>&1 || true
        fi
    fi

    # 写出严格安装清单（去重排序）与元数据，供 uninstall.sh 安全按清单卸载
    local manifest_file="$INSTALL_DIR/.nn-install-manifest"
    local meta_file="$INSTALL_DIR/.nn-install-meta"
    LC_ALL=C sort -u "$MANIFEST_TMP" > "$manifest_file"
    {
        printf 'INSTALL_DIR=%s\n' "$INSTALL_DIR"
        printf 'SERVICE_FILE=%s\n' "$service_file"
        printf 'DESKTOP_FILE=%s\n' "$desktop_file"
    } > "$meta_file"

    # 刷新并可选启用 systemd 用户服务
    if (( INSTALL_SERVICE == 1 )) && command -v systemctl >/dev/null 2>&1; then
        if systemctl --user show-environment >/dev/null 2>&1; then
            systemctl --user daemon-reload >/dev/null 2>&1 || true
            if (( ENABLE_SERVICE == 1 )); then
                if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
                    systemctl --user import-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_SESSION_TYPE XDG_CURRENT_DESKTOP 2>/dev/null || true
                fi
                log_info "正在启用并启动 nn-remote-host.service ..."
                systemctl --user enable --now nn-remote-host.service
            fi
        elif (( ENABLE_SERVICE == 1 )); then
            log_warn "当前环境未连接到 systemd --user 总线，无法自动执行 --enable-service。"
            log_warn "请在桌面终端登录后手动运行: systemctl --user enable --now nn-remote-host.service"
        fi
    fi

    # 可选立即准备虚拟环境与 Python 依赖（复用 start_host.sh 的严格校验与哈希重试逻辑）
    if (( SETUP_VENV == 1 )); then
        log_info "正在预初始化虚拟环境与依赖 ..."
        "$INSTALL_DIR/scripts/start_host.sh" --setup-only
    fi

    printf '\n'
    log_info "安装完成！"
    printf '  安装目录:   %s\n' "$INSTALL_DIR"
    if (( INSTALL_SERVICE == 1 )); then
        printf '  用户服务:   %s\n' "$service_file"
    fi
    if (( INSTALL_DESKTOP == 1 )); then
        printf '  桌面入口:   %s\n' "$desktop_file"
    fi
    printf '\n下一步:\n'
    printf '  1. 前台试运行（首次自动创建 .venv 并安装依赖）:\n'
    printf '     "%s/scripts/start_host.sh"\n' "$INSTALL_DIR"
    printf '  2. 或开启开机自启:\n'
    printf '     systemctl --user enable --now nn-remote-host.service\n'
    printf '  3. 查看本机配对码:\n'
    printf '     "%s/scripts/start_host.sh" --pair\n' "$INSTALL_DIR"
    printf '  4. 如需安全卸载:\n'
    printf '     "%s/packaging/linux/uninstall.sh"\n' "$INSTALL_DIR"
}

main "$@"
