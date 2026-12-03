"""nn 远程跨平台桌面控制中心包（被控端管理 + 多设备远控端）。"""
from __future__ import annotations

from pathlib import Path
import sys

APP_NAME = "nn 远程"
APP_ID = "nn-remote"


def get_version() -> str:
    """从仓库根目录或安装目录的 VERSION 文件读取单一事实源版本号。"""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "VERSION")
        if hasattr(sys, "_MEIPASS"):
            candidates.append(Path(getattr(sys, "_MEIPASS")) / "VERSION")
    pkg_dir = Path(__file__).resolve().parent
    candidates.append(pkg_dir.parent / "VERSION")
    candidates.append(pkg_dir / "VERSION")
    for path in candidates:
        try:
            if path.is_file():
                ver = path.read_text(encoding="utf-8").strip()
                if ver:
                    return ver
        except OSError:
            continue
    return "1.1.0"


__version__ = get_version()
__all__ = ["APP_NAME", "APP_ID", "__version__", "get_version"]
