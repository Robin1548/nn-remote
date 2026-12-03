"""Cross-platform safe file manager with strict realpath/symlink confinement.

Design guarantees:
  - Importing this module NEVER creates directories on the user's real Desktop
    (fixes Issue #12). UPLOAD_DIR is created lazily via ensure_upload_dir().
  - Honors NN_UPLOAD_DIR environment variable (highest priority) and
    nn_config.CONFIG["upload_dir"].
  - On Linux, detects localized user dirs (~/Desktop, ~/桌面, ~/Downloads, ~/下载,
    ~/Documents, ~/文档) and XDG user-dirs (~/.config/user-dirs.dirs / xdg-user-dir).
  - Resolves all symlinks / junctions with os.path.realpath and compares normalized
    paths via os.path.commonpath to prevent symlink, case, or prefix escapes.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Optional

import nn_config

_HOME = Path(os.path.expanduser("~"))

_WIN_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _parse_xdg_user_dirs(home: Path) -> dict[str, Path]:
    """Parse ~/.config/user-dirs.dirs without spawning subprocesses."""
    result: dict[str, Path] = {}
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    dirs_file = xdg_cfg / "user-dirs.dirs"
    try:
        if dirs_file.is_file():
            for raw_line in dirs_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if not key.startswith("XDG_") or not key.endswith("_DIR") or not val:
                    continue
                if val.startswith("$HOME/"):
                    p = home / val[len("$HOME/"):]
                elif val == "$HOME":
                    p = home
                else:
                    p = Path(os.path.expandvars(os.path.expanduser(val)))
                result[key] = p
    except Exception:
        pass
    return result


def _xdg_user_dir_cli(kind: str) -> Optional[Path]:
    """Optional fallback to xdg-user-dir CLI on Linux when user-dirs.dirs is absent."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        proc = subprocess.run(
            ["xdg-user-dir", kind],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if proc.returncode == 0:
            out = (proc.stdout or "").strip()
            if out and out != str(_HOME):
                return Path(out)
    except Exception:
        pass
    return None


def _detect_user_dirs(home: Path, plat: Optional[str] = None) -> tuple[list[tuple[Path, str]], Path]:
    """Discover candidate Desktop/Downloads/Documents directories and default upload base."""
    cur_plat = plat or sys.platform
    is_linux = cur_plat.startswith("linux")

    well_known: list[tuple[Path, str]] = []
    seen_keys: set[str] = set()

    def add_candidate(p: Optional[Path], label: str) -> None:
        if p is None:
            return
        try:
            key = os.path.normcase(os.path.abspath(os.fspath(p)))
        except Exception:
            return
        if key not in seen_keys:
            seen_keys.add(key)
            well_known.append((p, label))

    desktop_base: Optional[Path] = None
    if is_linux:
        xdg = _parse_xdg_user_dirs(home)
        for xdg_key, cli_kind, cn_name, en_name, label in (
            ("XDG_DESKTOP_DIR", "DESKTOP", "桌面", "Desktop", "桌面"),
            ("XDG_DOWNLOAD_DIR", "DOWNLOAD", "下载", "Downloads", "下载"),
            ("XDG_DOCUMENTS_DIR", "DOCUMENTS", "文档", "Documents", "文档"),
        ):
            p_xdg = xdg.get(xdg_key)
            if p_xdg is None and plat is None:
                p_xdg = _xdg_user_dir_cli(cli_kind)
            if p_xdg is not None:
                add_candidate(p_xdg, label)
                if xdg_key == "XDG_DESKTOP_DIR" and desktop_base is None:
                    desktop_base = p_xdg
            add_candidate(home / en_name, label)
            add_candidate(home / cn_name, label)
        if desktop_base is None:
            for cand in (home / "Desktop", home / "桌面"):
                if cand.is_dir():
                    desktop_base = cand
                    break
        if desktop_base is None:
            desktop_base = home / "Desktop"
    else:
        desktop_base = home / "Desktop"
        add_candidate(home / "Desktop", "桌面")
        add_candidate(home / "Downloads", "下载")
        add_candidate(home / "Documents", "文档")

    return well_known, desktop_base


def _resolve_upload_dir(home: Path, default_desktop: Path) -> Path:
    env_dir = (os.environ.get("NN_UPLOAD_DIR") or "").strip()
    if env_dir:
        return Path(os.path.expanduser(env_dir))
    cfg_dir = str(nn_config.CONFIG.get("upload_dir") or "").strip()
    if cfg_dir:
        return Path(os.path.expanduser(cfg_dir))
    return default_desktop / "nn快传"


_WELL_KNOWN_DIRS, _DEFAULT_DESKTOP = _detect_user_dirs(_HOME)
# 手机端上传的文件默认放到桌面「nn快传」文件夹；可通过 NN_UPLOAD_DIR 或 config.json 的 upload_dir 指定。
# 注意：不在 import 时自动创建目录，避免污染测试机或非 Windows 用户桌面（Issue #12）。
UPLOAD_DIR = _resolve_upload_dir(_HOME, _DEFAULT_DESKTOP)

# 文件管理只允许访问这些目录（及其子目录）；可在 config.json 的 file_roots 里追加
ALLOWED_ROOTS: list[Path] = [
    UPLOAD_DIR,
    *[p for p, _ in _WELL_KNOWN_DIRS],
    *[Path(os.path.expanduser(str(p))) for p in nn_config.CONFIG.get("file_roots", []) if str(p).strip()],
]


def ensure_upload_dir() -> Path:
    """Lazily create UPLOAD_DIR when an upload or explicit initialization needs it."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return UPLOAD_DIR


def _norm_real(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def _is_within(child: Path | str, root: Path | str) -> bool:
    try:
        c = _norm_real(child)
        r = _norm_real(root)
    except Exception:
        return False
    if c == r:
        return True
    try:
        return os.path.commonpath([c, r]) == r
    except ValueError:
        return False


def _is_allowed(path: Path) -> bool:
    try:
        raw = os.fspath(path)
        if "\x00" in raw:
            return False
        real_p = _norm_real(path)
    except Exception:
        return False
    for root in ALLOWED_ROOTS:
        try:
            real_r = _norm_real(root)
        except Exception:
            continue
        if real_p == real_r:
            return True
        try:
            if os.path.commonpath([real_p, real_r]) == real_r:
                return True
        except ValueError:
            continue
    return False


def safe_resolve(path_str: Optional[str]) -> Path:
    if not path_str:
        return Path(os.path.realpath(os.fspath(UPLOAD_DIR)))
    if "\x00" in path_str:
        raise PermissionError("Invalid null byte in path")
    p = Path(os.path.realpath(path_str))
    if _is_allowed(p):
        return p
    raise PermissionError(f"Access outside allowed roots: {path_str}")


def safe_upload_target(folder: Path, filename: Optional[str]) -> tuple[Path, str]:
    """Sanitize an uploaded filename and verify the resolved destination stays inside folder."""
    raw = (filename or "").replace("\x00", "").strip()
    parts = [seg for seg in re.split(r"[/\\]+", raw) if seg]
    candidate = parts[-1].strip() if parts else ""
    # Strip trailing dots/spaces (Windows silently trims them and could turn 'CON.' into 'CON')
    candidate = candidate.rstrip(". ")
    stem_upper = candidate.split(".", 1)[0].strip().upper() if candidate else ""
    if (
        not candidate
        or candidate in (".", "..")
        or not candidate.strip(". ")
        or ":" in candidate
        or stem_upper in _WIN_RESERVED_NAMES
        or any(ord(ch) < 32 for ch in candidate)
    ):
        candidate = f"upload_{int(time.time())}"
    folder_resolved = Path(os.path.realpath(os.fspath(folder)))
    direct_target = folder_resolved / candidate
    # Refuse overwriting an existing symlink (could point outside folder)
    if direct_target.is_symlink():
        raise PermissionError(f"Refusing to overwrite symlink destination: {filename}")
    target = Path(os.path.realpath(os.fspath(direct_target)))
    if target == folder_resolved or not _is_within(target, folder_resolved):
        raise PermissionError(f"Upload target escapes destination directory: {filename}")
    return target, candidate


def _build_shortcuts() -> list[dict]:
    """Build directory shortcuts strictly from existing ALLOWED_ROOTS."""
    well_known = [(UPLOAD_DIR, "nn快传目录"), *_WELL_KNOWN_DIRS]
    label_by_key: dict[str, str] = {}
    for path, label in well_known:
        try:
            label_by_key[_norm_real(path)] = label
        except Exception:
            continue

    shortcuts: list[dict] = []
    seen: set[str] = set()
    for root in ALLOWED_ROOTS:
        try:
            resolved = Path(os.path.realpath(os.fspath(root)))
            key = os.path.normcase(str(resolved))
            if key in seen or not resolved.exists() or not resolved.is_dir():
                continue
            if not _is_allowed(resolved):
                continue
            seen.add(key)
            name = label_by_key.get(key) or resolved.name or str(resolved)
            shortcuts.append({"name": name, "path": str(resolved), "is_dir": True})
        except Exception:
            continue
    return shortcuts


def list_directory(path_str: Optional[str] = None) -> dict:
    if not path_str:
        upload_entries: list[dict] = []
        if UPLOAD_DIR.exists() and UPLOAD_DIR.is_dir():
            upload_entries = list_directory(str(UPLOAD_DIR))["entries"]
        return {
            "path": "",
            "shortcuts": _build_shortcuts(),
            "entries": upload_entries,
        }

    target = safe_resolve(path_str)
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError(f"Directory not found: {target}")

    entries = []
    for item in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
        if item.name.startswith("$") or item.name in ("System Volume Information",):
            continue
        # Reject symlinks pointing outside ALLOWED_ROOTS
        if not _is_allowed(item):
            continue
        try:
            st = item.stat()
            entries.append({
                "name": item.name,
                "path": str(item),
                "is_dir": item.is_dir(),
                "size": 0 if item.is_dir() else st.st_size,
                "mtime": int(st.st_mtime),
            })
        except OSError:
            continue
    parent = target.parent
    return {
        "path": str(target),
        "parent": str(parent) if parent != target and _is_allowed(parent) else "",
        "entries": entries[:300],
    }
