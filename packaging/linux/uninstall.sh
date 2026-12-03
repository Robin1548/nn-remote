#!/usr/bin/env bash
# nn-remote Linux 安全卸载脚本
# 严格按照安装清单 (.nn-install-manifest) 逐个移除已安装文件，
# 绝不对安装根目录执行递归 rm -rf，确保不会误删任何用户自有文件。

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
XDG_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
XDG_CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}"

# 若从安装目录内部运行 uninstall.sh，自动推导该安装目录；否则默认 ~/.local/share/nn-remote
DEFAULT_INSTALL_DIR="$XDG_DATA_DIR/nn-remote"
CANDIDATE_PARENT="$(cd -P "$SCRIPT_DIR/../.." >/dev/null 2>&1 && pwd || true)"
if [[ -n "$CANDIDATE_PARENT" && -f "$CANDIDATE_PARENT/.nn-install-manifest" ]]; then
    DEFAULT_INSTALL_DIR="$CANDIDATE_PARENT"
fi

INSTALL_DIR="$DEFAULT_INSTALL_DIR"
PURGE=0
ASSUME_YES=0

log_info() {
    printf '[nn-uninstall] %s\n' "$*"
}

log_warn() {
    printf '[nn-uninstall][WARN] %s\n' "$*" >&2
}

log_err() {
    printf '[nn-uninstall][ERROR] %s\n' "$*" >&2
}

usage() {
    cat <<'EOF'
用法: packaging/linux/uninstall.sh [选项]

选项:
  --prefix <目录>      指定要卸载的 nn-remote 安装目录（默认自动检测或 ~/.local/share/nn-remote）
  --purge              额外清理应用数据目录（host/data、host/config.json、.venv、~/.config/nn-remote）
  -y, --yes            配合 --purge 使用，跳过交互确认提示
  -h, --help           显示此帮助信息

安全保证:
  本脚本仅逐项删除 .nn-install-manifest 清单内的文件，并使用非递归 rmdir 回收空目录，
  绝不对安装目录或父目录执行 rm -rf。
EOF
}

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
    while [[ "$raw" != "/" && "$raw" == */ ]]; do
        raw="${raw%/}"
    done
    printf '%s\n' "$raw"
}

validate_safe_prefix() {
    local target="$1"
    local home_norm
    home_norm="$(normalize_path "$HOME")"
    if [[ -z "$target" || "$target" == "/" || "$target" == "$home_norm" || "$target" == *".."* ]]; then
        log_err "非法的卸载目录路径: '$target'"
        exit 1
    fi
}

# 校验清单中的每一条路径都在严格允许的卸载白名单内
is_allowed_manifest_entry() {
    local entry="$1"
    local install_root="$2"
    local expected_service="$3"
    local expected_desktop="$4"
    local expected_autostart="$5"

    # 必须是绝对路径且无任何路径穿越片段
    [[ -n "$entry" && "$entry" == /* ]] || return 1
    case "/$entry/" in
        *"/../"*|*"/./"*) return 1 ;;
    esac
    [[ "$entry" != "/" && "$entry" != "$install_root" ]] || return 1

    # 白名单 1：位于安装根目录之下的具体路径
    if [[ "$entry" == "$install_root/"* ]]; then
        return 0
    fi
    # 白名单 2：精确匹配的 systemd 用户服务、桌面菜单项、开机自启项
    if [[ "$entry" == "$expected_service" || "$entry" == "$expected_desktop" || "$entry" == "$expected_autostart" ]]; then
        return 0
    fi
    return 1
}

# 安全清理已知固定子目录（仅在 --purge 且二次确认后调用，拒绝符号链接与非法路径）
safe_purge_known_subdir() {
    local parent="$1"
    local child_name="$2"

    validate_safe_prefix "$parent"
    if [[ -z "$child_name" || "$child_name" == "." || "$child_name" == ".." || "$child_name" == *"/"* ]]; then
        log_err "内部校验失败：非法子目录名 '$child_name'"
        return 1
    fi

    local target="$parent/$child_name"
    if [[ -L "$target" ]]; then
        log_warn "跳过符号链接（为安全不递归删除）: $target"
        return 0
    fi
    if [[ -d "$target" ]]; then
        log_info "正在清理数据目录: $target"
        # 仅删除已校验为本应用内部固定命名的真实子目录
        find "$target" -depth -mindepth 1 \( -type f -o -type l \) -exec rm -f -- {} +
        find "$target" -depth -mindepth 1 -type d -exec rmdir -- {} + 2>/dev/null || true
        rmdir -- "$target" 2>/dev/null || true
    fi
}

confirm_purge() {
    if (( ASSUME_YES == 1 )); then
        return 0
    fi
    if [[ ! -t 0 ]]; then
        log_warn "当前为非交互终端，未指定 --yes，跳过 --purge 数据清理以防误删。"
        return 1
    fi
    printf '\n即将永久删除以下 nn-remote 数据与配置（包含访问令牌与本地证书）:\n'
    printf '  - %s/host/data\n' "$INSTALL_DIR"
    printf '  - %s/host/config.json\n' "$INSTALL_DIR"
    printf '  - %s/.venv\n' "$INSTALL_DIR"
    printf '  - %s/nn-remote（桌面控制中心配置，如存在）\n' "$XDG_CONFIG_DIR"
    local ans=""
    printf '确认永久删除上述数据吗？[y/N]: '
    read -r ans || ans=""
    case "$ans" in
        y|Y|yes|YES) return 0 ;;
        *)
            log_info "已取消数据清理，保留用户数据与配置文件。"
            return 1
            ;;
    esac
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
            --purge)
                PURGE=1
                ;;
            -y|--yes)
                ASSUME_YES=1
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

    INSTALL_DIR="$(normalize_path "$INSTALL_DIR")"
    validate_safe_prefix "$INSTALL_DIR"

    if [[ -d "$INSTALL_DIR" ]]; then
        INSTALL_DIR="$(cd -P "$INSTALL_DIR" >/dev/null 2>&1 && pwd)"
        validate_safe_prefix "$INSTALL_DIR"
    fi

    local manifest_file="$INSTALL_DIR/.nn-install-manifest"
    local meta_file="$INSTALL_DIR/.nn-install-meta"

    if [[ ! -f "$manifest_file" ]]; then
        log_err "未找到安装清单文件: $manifest_file"
        log_err "为防止误删非 nn-remote 文件，拒绝盲目删除目录 '$INSTALL_DIR'。"
        log_err "请确认 --prefix 指定的是由 packaging/linux/install.sh 安装的目录。"
        exit 1
    fi

    local service_file="$XDG_CONFIG_DIR/systemd/user/nn-remote-host.service"
    local desktop_file="$XDG_DATA_DIR/applications/nn-remote.desktop"
    local autostart_file="$XDG_CONFIG_DIR/autostart/nn-remote.desktop"

    # 1. 停止 systemd 用户服务与后台主机进程
    if command -v systemctl >/dev/null 2>&1; then
        if systemctl --user show-environment >/dev/null 2>&1; then
            if systemctl --user is-active --quiet nn-remote-host.service 2>/dev/null || \
               systemctl --user is-enabled --quiet nn-remote-host.service 2>/dev/null; then
                log_info "正在停止并禁用 nn-remote-host.service ..."
                systemctl --user disable --now nn-remote-host.service >/dev/null 2>&1 || true
            fi
        fi
    fi

    if [[ -x "$INSTALL_DIR/scripts/start_host.sh" ]]; then
        "$INSTALL_DIR/scripts/start_host.sh" --stop >/dev/null 2>&1 || true
    fi

    # 2. 按安装清单逐项删除文件（先读入内存数组，再删除，避免删除自身影响）
    local -a manifest_entries=()
    local -a parent_dirs=()
    while IFS= read -r entry || [[ -n "$entry" ]]; do
        [[ -n "$entry" ]] || continue
        manifest_entries+=("$entry")
    done < "$manifest_file"

    local removed_count=0
    local skipped_count=0
    for entry in "${manifest_entries[@]}"; do
        if ! is_allowed_manifest_entry "$entry" "$INSTALL_DIR" "$service_file" "$desktop_file" "$autostart_file"; then
            log_warn "清单条目超出允许范围，已安全跳过: $entry"
            skipped_count=$((skipped_count + 1))
            continue
        fi
        if [[ -d "$entry" && ! -L "$entry" ]]; then
            log_warn "清单条目为目录而非文件，跳过 rm: $entry"
            skipped_count=$((skipped_count + 1))
            continue
        fi
        if [[ -e "$entry" || -L "$entry" ]]; then
            rm -f -- "$entry"
            removed_count=$((removed_count + 1))
        fi
        if [[ "$entry" == "$INSTALL_DIR/"* ]]; then
            parent_dirs+=("$(dirname "$entry")")
        fi
    done

    # 若桌面控制中心曾写入用户开机自启项，精确移除该单个文件
    if [[ -f "$autostart_file" || -L "$autostart_file" ]]; then
        rm -f -- "$autostart_file"
        log_info "已移除开机自启项: $autostart_file"
    fi

    # 移除安装清单与元数据文件本身
    rm -f -- "$manifest_file" "$meta_file"
    log_info "已按清单移除 $removed_count 个文件（跳过 $skipped_count 项）。"

    # 3. 可选清理数据目录（仅当用户明确传入 --purge 并确认）
    if (( PURGE == 1 )); then
        if confirm_purge; then
            if [[ -f "$INSTALL_DIR/host/config.json" || -L "$INSTALL_DIR/host/config.json" ]]; then
                rm -f -- "$INSTALL_DIR/host/config.json"
                log_info "已删除配置文件: $INSTALL_DIR/host/config.json"
            fi
            if [[ -d "$INSTALL_DIR/host" ]]; then
                safe_purge_known_subdir "$INSTALL_DIR/host" "data"
                safe_purge_known_subdir "$INSTALL_DIR/host" "__pycache__"
            fi
            if [[ -d "$INSTALL_DIR/desktop" ]]; then
                safe_purge_known_subdir "$INSTALL_DIR/desktop" "__pycache__"
            fi
            if [[ -d "$INSTALL_DIR/relay" ]]; then
                safe_purge_known_subdir "$INSTALL_DIR/relay" "__pycache__"
            fi
            safe_purge_known_subdir "$INSTALL_DIR" ".venv"
            if [[ -d "$XDG_CONFIG_DIR/nn-remote" ]]; then
                safe_purge_known_subdir "$XDG_CONFIG_DIR" "nn-remote"
            fi
        fi
    else
        log_info "保留用户数据与配置（如 host/data、host/config.json、.venv）；如需彻底清理请附加 --purge。"
    fi

    # 4. 仅使用非递归 rmdir 自底向上清理安装产生的空目录（绝不删除非空目录）
    # 收集所有位于 INSTALL_DIR 内的祖先子目录，按路径长度降序排列
    local -a all_sub_dirs=()
    local d=""
    for d in "${parent_dirs[@]+"${parent_dirs[@]}"}" \
             "$INSTALL_DIR/packaging/linux" \
             "$INSTALL_DIR/packaging" \
             "$INSTALL_DIR/scripts" \
             "$INSTALL_DIR/host" \
             "$INSTALL_DIR/desktop" \
             "$INSTALL_DIR/relay" \
             "$INSTALL_DIR/docs" \
             "$INSTALL_DIR/web"; do
        while [[ -n "$d" && "$d" == "$INSTALL_DIR/"* && "$d" != "$INSTALL_DIR" ]]; do
            all_sub_dirs+=("$d")
            d="$(dirname "$d")"
        done
    done

    if (( ${#all_sub_dirs[@]} > 0 )); then
        while IFS= read -r dir_to_rmdir; do
            [[ -n "$dir_to_rmdir" && -d "$dir_to_rmdir" && ! -L "$dir_to_rmdir" ]] || continue
            rmdir -- "$dir_to_rmdir" 2>/dev/null || true
        done < <(printf '%s\n' "${all_sub_dirs[@]}" | awk '{ print length($0) "\t" $0 }' | LC_ALL=C sort -rn | cut -f2- | awk '!seen[$0]++')
    fi

    # 仅当安装目录完全为空时才回收自身
    if [[ -d "$INSTALL_DIR" && ! -L "$INSTALL_DIR" ]]; then
        if rmdir -- "$INSTALL_DIR" 2>/dev/null; then
            log_info "已移除空的安装目录: $INSTALL_DIR"
        else
            log_info "安装目录非空（仍含保留的数据或其它文件），已安全保留: $INSTALL_DIR"
        fi
    fi

    # 5. 刷新 systemd 与桌面菜单缓存
    if command -v systemctl >/dev/null 2>&1; then
        if systemctl --user show-environment >/dev/null 2>&1; then
            systemctl --user daemon-reload >/dev/null 2>&1 || true
        fi
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$XDG_DATA_DIR/applications" >/dev/null 2>&1 || true
    fi

    log_info "卸载完成。"
}

main "$@"
