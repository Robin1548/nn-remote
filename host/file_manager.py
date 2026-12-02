import os
from pathlib import Path
import re
import time
from typing import Optional

import nn_config

_HOME = Path(os.path.expanduser("~"))
# 手机端上传的文件默认放到桌面「nn快传」文件夹；可在 config.json 的 upload_dir 里改
UPLOAD_DIR = Path(nn_config.CONFIG.get("upload_dir") or (_HOME / "Desktop" / "nn快传"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 文件管理只允许访问这些目录（及其子目录）；可在 config.json 的 file_roots 里追加
ALLOWED_ROOTS = [
    UPLOAD_DIR,
    _HOME / "Desktop",
    _HOME / "Downloads",
    _HOME / "Documents",
    *[Path(p) for p in nn_config.CONFIG.get("file_roots", [])],
]


def _is_allowed(path: Path) -> bool:
    try:
        p = path.resolve()
    except Exception:
        return False
    for root in ALLOWED_ROOTS:
        try:
            r = root.resolve()
        except Exception:
            continue
        if p == r or r in p.parents:
            return True
    return False


def safe_resolve(path_str: Optional[str]) -> Path:
    if not path_str:
        return UPLOAD_DIR
    p = Path(path_str).resolve()
    if _is_allowed(p):
        return p
    raise PermissionError(f"Access outside allowed roots: {path_str}")


def safe_upload_target(folder: Path, filename: Optional[str]) -> tuple[Path, str]:
    """Sanitize an uploaded filename and verify the resolved destination stays inside folder."""
    raw = (filename or "").replace("\x00", "").strip()
    parts = [seg for seg in re.split(r"[/\\]+", raw) if seg]
    candidate = parts[-1].strip() if parts else ""
    if not candidate or candidate in (".", "..") or not candidate.strip(". ") or ":" in candidate:
        candidate = f"upload_{int(time.time())}"
    folder_resolved = folder.resolve()
    target = (folder_resolved / candidate).resolve()
    if folder_resolved not in target.parents:
        raise PermissionError(f"Upload target escapes destination directory: {filename}")
    return target, candidate


def _build_shortcuts() -> list[dict]:
    """Build directory shortcuts strictly from existing ALLOWED_ROOTS."""
    well_known = [
        (UPLOAD_DIR, "nn快传目录"),
        (_HOME / "Desktop", "桌面"),
        (_HOME / "Downloads", "下载"),
        (_HOME / "Documents", "文档"),
    ]
    label_by_key: dict[str, str] = {}
    for path, label in well_known:
        try:
            label_by_key[os.path.normcase(str(path.resolve()))] = label
        except Exception:
            continue

    shortcuts: list[dict] = []
    seen: set[str] = set()
    for root in ALLOWED_ROOTS:
        try:
            resolved = root.resolve()
            key = os.path.normcase(str(resolved))
            if key in seen or not resolved.exists() or not resolved.is_dir():
                continue
            seen.add(key)
            name = label_by_key.get(key) or resolved.name or str(resolved)
            shortcuts.append({"name": name, "path": str(resolved), "is_dir": True})
        except Exception:
            continue
    return shortcuts


def list_directory(path_str: Optional[str] = None) -> dict:
    if not path_str:
        return {
            "path": "",
            "shortcuts": _build_shortcuts(),
            "entries": list_directory(str(UPLOAD_DIR))["entries"],
        }

    target = safe_resolve(path_str)
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError(f"Directory not found: {target}")

    entries = []
    for item in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
        if item.name.startswith("$") or item.name in ("System Volume Information",):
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
