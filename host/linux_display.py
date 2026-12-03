"""Linux multi-display enumeration, resolution switching, backup/restore, and privacy stub.

Uses `xrandr --query` on X11 with `mss` monitor fallback so headless / Wayland
environments continue working cleanly without throwing exceptions.
Public API matches host/win_display.py.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Optional

try:
    import nn_config
    _DATA_DIR = nn_config.DATA_DIR
except Exception:
    _DATA_DIR = Path(__file__).resolve().parent / "data"

BACKUP_FILE = str(_DATA_DIR / "display_backup.json")

_OUTPUT_RE = re.compile(
    r"^(\S+)\s+connected\s+(?:(primary)\s+)?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)(?:\s+(normal|left|inverted|right))?"
)
_MODE_RE = re.compile(r"^\s+(\d+)x(\d+)i?\s+(.+)$")
_RATE_RE = re.compile(r"(\d+(?:\.\d+)?)([*+]*)")
_ORIENTATION_MAP = {"normal": 0, "right": 1, "inverted": 2, "left": 3}


def parse_xrandr_output(text: str) -> list[dict]:
    """Parse `xrandr --query` text into canonical nn-remote display descriptors."""
    displays: list[dict] = []
    current: Optional[dict] = None
    modes_by_wh: dict[tuple[int, int], int] = {}

    def flush_current() -> None:
        nonlocal current, modes_by_wh
        if current is None:
            return
        res_list = sorted(
            (
                {"width": w, "height": h, "max_fps": f}
                for (w, h), f in modes_by_wh.items()
                if w >= 800 and h >= 600
            ),
            key=lambda r: (r["width"] * r["height"], r["max_fps"]),
            reverse=True,
        )
        if not res_list:
            res_list = [{"width": current["width"], "height": current["height"], "max_fps": current["fps"]}]
        current["resolutions"] = res_list[:16]
        displays.append(current)
        current = None
        modes_by_wh = {}

    for line in (text or "").splitlines():
        if not line.startswith((" ", "\t")):
            flush_current()
            m = _OUTPUT_RE.match(line)
            if not m:
                continue
            dev_name = m.group(1)
            is_primary = bool(m.group(2))
            w = int(m.group(3))
            h = int(m.group(4))
            x = int(m.group(5))
            y = int(m.group(6))
            orient = _ORIENTATION_MAP.get((m.group(7) or "normal").lower(), 0)
            current = {
                "index": len(displays),
                "device_name": dev_name,
                "name": dev_name,
                "primary": is_primary,
                "x": x,
                "y": y,
                "width": w,
                "height": h,
                "fps": 60,
                "orientation": orient,
                "resolutions": [],
            }
            modes_by_wh = {}
        elif current is not None:
            mm = _MODE_RE.match(line)
            if not mm:
                continue
            mw, mh = int(mm.group(1)), int(mm.group(2))
            rates_raw = mm.group(3)
            for rm in _RATE_RE.finditer(rates_raw):
                fps_val = max(1, int(round(float(rm.group(1)))))
                flags = rm.group(2)
                if "*" in flags and mw == current["width"] and mh == current["height"]:
                    current["fps"] = fps_val
                prev = modes_by_wh.get((mw, mh), 0)
                if fps_val > prev:
                    modes_by_wh[(mw, mh)] = fps_val

    flush_current()

    # Re-index and ensure at least one primary monitor is flagged
    if displays and not any(d["primary"] for d in displays):
        displays[0]["primary"] = True
    for i, d in enumerate(displays):
        d["index"] = i
    return displays


def _list_displays_mss() -> list[dict]:
    try:
        import mss
        with mss.mss() as sct:
            mons = sct.monitors[1:] if len(sct.monitors) > 1 else sct.monitors
            results = []
            for i, mon in enumerate(mons):
                w = int(mon.get("width", 0))
                h = int(mon.get("height", 0))
                if w <= 0 or h <= 0:
                    continue
                results.append({
                    "index": len(results),
                    "device_name": f"DISPLAY-{i + 1}",
                    "name": f"Monitor {i + 1}",
                    "primary": len(results) == 0,
                    "x": int(mon.get("left", 0)),
                    "y": int(mon.get("top", 0)),
                    "width": w,
                    "height": h,
                    "fps": 60,
                    "orientation": 0,
                    "resolutions": [{"width": w, "height": h, "max_fps": 60}],
                })
            return results
    except Exception:
        return []


def list_displays() -> list[dict]:
    if shutil.which("xrandr") and os.environ.get("DISPLAY"):
        try:
            proc = subprocess.run(
                ["xrandr", "--query"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                parsed = parse_xrandr_output(proc.stdout)
                if parsed:
                    return parsed
        except Exception:
            pass
    return _list_displays_mss()


def _save_backup(displays: list[dict]) -> None:
    if os.path.exists(BACKUP_FILE):
        return
    os.makedirs(os.path.dirname(BACKUP_FILE), exist_ok=True)
    data = {
        d["device_name"]: {"width": d["width"], "height": d["height"], "fps": d["fps"]}
        for d in displays
    }
    with open(BACKUP_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def apply_resolution(
    device_name: str,
    width: int,
    height: int,
    fps: Optional[int] = None,
    save_backup: bool = True,
) -> dict:
    displays = list_displays()
    target = next((d for d in displays if d["device_name"] == device_name), None)
    if not target and displays:
        target = next((d for d in displays if d["primary"]), displays[0])
    if not target:
        return {"ok": False, "error": "No attached displays found"}

    if not shutil.which("xrandr") or not os.environ.get("DISPLAY"):
        return {
            "ok": False,
            "error": "xrandr is unavailable (Wayland or headless session does not support xrandr mode switching)",
            "device_name": target["device_name"],
        }

    if save_backup:
        _save_backup(displays)

    mode_str = f"{int(width)}x{int(height)}"
    cmd = ["xrandr", "--output", target["device_name"], "--mode", mode_str]
    if fps:
        cmd.extend(["--rate", str(int(fps))])

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5.0, check=False)
        if res.returncode != 0 and fps:
            res = subprocess.run(
                ["xrandr", "--output", target["device_name"], "--mode", mode_str],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
        ok = res.returncode == 0
        out = {
            "ok": ok,
            "code": int(res.returncode),
            "device_name": target["device_name"],
            "width": int(width),
            "height": int(height),
        }
        if not ok:
            out["error"] = (res.stderr or res.stdout or "xrandr failed").strip()
        return out
    except Exception as e:
        return {"ok": False, "error": str(e), "device_name": target["device_name"]}


def adapt_for_phone(
    phone_w: int,
    phone_h: int,
    fps: Optional[int] = None,
    device_name: Optional[str] = None,
) -> dict:
    displays = list_displays()
    if not displays:
        return {"ok": False, "error": "No display"}
    target = next((d for d in displays if d["device_name"] == device_name), None) or next(
        (d for d in displays if d["primary"]), displays[0]
    )
    _save_backup(displays)

    pw = max(phone_w, phone_h)
    ph = min(phone_w, phone_h)
    target_ratio = pw / max(1, ph)

    best = None
    best_score = 1e9
    for r in target.get("resolutions") or []:
        w, h = r["width"], r["height"]
        if w < 1280 or h < 720:
            continue
        ratio = w / max(1, h)
        ratio_diff = abs(ratio - target_ratio)
        size_penalty = abs(h - 1080) / 3000.0
        score = ratio_diff * 10.0 + size_penalty
        if score < best_score:
            best_score = score
            best = r

    if not best:
        return {"ok": False, "error": "No suitable resolution mode found"}

    out = apply_resolution(
        target["device_name"], best["width"], best["height"], fps or best["max_fps"], save_backup=False
    )
    out["adapted_from"] = f"{pw}x{ph}"
    out["matched_mode"] = best
    return out


def restore_resolution() -> dict:
    if not os.path.exists(BACKUP_FILE):
        return {"ok": True, "message": "No backup resolution stored"}
    with open(BACKUP_FILE, "r", encoding="utf-8") as f:
        backup = json.load(f)
    results = []
    for dev_name, mode in backup.items():
        results.append(apply_resolution(dev_name, mode["width"], mode["height"], mode["fps"], save_backup=False))
    try:
        os.remove(BACKUP_FILE)
    except OSError:
        pass
    return {"ok": all(r.get("ok") for r in results), "restored": results}


class LinuxPrivacyOverlay:
    """Graceful degraded privacy overlay on Linux (X11/Wayland lacks WDA_EXCLUDEFROMCAPTURE)."""

    def status(self) -> dict:
        return {
            "enabled": False,
            "capture_excluded": False,
            "supported": False,
            "message": "Linux 平台暂不支持隐私遮罩屏（不影响远程画面与操控）",
        }

    def set_enabled(self, enabled: bool) -> dict:
        return self.status()


privacy_overlay = LinuxPrivacyOverlay()
