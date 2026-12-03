# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for nn-host-server.exe (nn 远程 Windows 被控端服务)."""
from __future__ import annotations

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_DIR = SPEC_DIR.parents[1]
HOST_DIR = REPO_DIR / "host"
ASSETS_DIR = SPEC_DIR / "assets"

version_file_env = os.environ.get("NN_VERSION_FILE_HOST", "")
VERSION_FILE = version_file_env if (version_file_env and Path(version_file_env).is_file()) else None
ICON_FILE = str(ASSETS_DIR / "nn-remote.ico") if (ASSETS_DIR / "nn-remote.ico").is_file() else None


def _safe_submodules(pkg: str) -> list[str]:
    try:
        return collect_submodules(pkg)
    except Exception:
        return []


def _safe_binaries(pkg: str) -> list[tuple[str, str]]:
    try:
        return collect_dynamic_libs(pkg)
    except Exception:
        return []


# 显式收集延迟导入或按平台条件导入的依赖与本地模块
hiddenimports: list[str] = [
    "nn_config",
    "file_manager",
    "udp_p2p",
    "webrtc_stream",
    "nnp_secure",
    "dxgi_capture",
    "win_display",
    "win_ime_watch",
    "win_input",
    "keymap",
    "platform_backend",
    "qr_svg",
    "mss",
    "mss.windows",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "multipart",
    "python_multipart",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

for pkg_name in (
    "uvicorn",
    "fastapi",
    "starlette",
    "pydantic",
    "anyio",
    "websockets",
    "aiohttp",
    "aiortc",
    "aioice",
    "pyee",
    "cryptography",
    "av",
):
    hiddenimports.extend(_safe_submodules(pkg_name))

# 去重保持顺序
hiddenimports = list(dict.fromkeys(hiddenimports))

binaries = []
binaries.extend(_safe_binaries("av"))
binaries.extend(_safe_binaries("cryptography"))

datas = []
version_src = REPO_DIR / "VERSION"
if version_src.is_file():
    datas.append((str(version_src), "."))

a = Analysis(
    [str(HOST_DIR / "server.py")],
    pathex=[str(HOST_DIR), str(REPO_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="nn-host-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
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
    name="nn-host-server",
)
