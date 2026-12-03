# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for nn-remote.exe (nn 远程桌面控制中心)."""
from __future__ import annotations

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_DIR = SPEC_DIR.parents[1]
DESKTOP_DIR = REPO_DIR / "desktop"
ASSETS_DIR = SPEC_DIR / "assets"

version_file_env = os.environ.get("NN_VERSION_FILE_DESKTOP", "")
VERSION_FILE = version_file_env if (version_file_env and Path(version_file_env).is_file()) else None
ICON_FILE = str(ASSETS_DIR / "nn-remote.ico") if (ASSETS_DIR / "nn-remote.ico").is_file() else None


def _safe_submodules(pkg: str) -> list[str]:
    try:
        return collect_submodules(pkg)
    except Exception:
        return []


hiddenimports: list[str] = [
    "desktop",
    "desktop.qr_minimal",
    "desktop.peer_store",
    "desktop.nn_desktop",
    "tkinter",
    "tkinter.font",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "pystray",
    "pystray._win32",
]
hiddenimports.extend(_safe_submodules("pystray"))
hiddenimports.extend(_safe_submodules("PIL"))
hiddenimports = list(dict.fromkeys(hiddenimports))

datas = []
for src, dst in (
    (REPO_DIR / "VERSION", "."),
    (ASSETS_DIR / "nn-remote.ico", "."),
    (ASSETS_DIR / "nn-remote.png", "."),
):
    if src.is_file():
        datas.append((str(src), dst))

a = Analysis(
    [str(DESKTOP_DIR / "nn_desktop.py")],
    pathex=[str(REPO_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["numpy", "av", "aiortc", "fastapi", "uvicorn", "matplotlib", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="nn-remote",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=ICON_FILE,
    version=VERSION_FILE,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="nn-remote",
)
