"""把手机端上传的客户端证书写进 Sunshine，让 Sunshine 备用引擎免 PIN 连接。

用法（需要管理员权限修改 Sunshine 配置目录时，请用管理员终端运行）：
    python scripts/register_sunshine_client.py [--state "C:\\Program Files\\Sunshine\\config\\sunshine_state.json"]

手机端在「设置 → 粘贴配对码」后会自动把证书上传到 host/data/certs/sunshine_clients/。
写入后需要重启 Sunshine 服务才会生效。
"""
import argparse
import json
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "host"))
import nn_config  # noqa: E402

DEFAULT_STATE = Path(r"C:\Program Files\Sunshine\config\sunshine_state.json")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default=nn_config.CONFIG["sunshine"].get("state_file") or str(DEFAULT_STATE))
    args = ap.parse_args()

    clients_dir = nn_config.CERTS_DIR / "sunshine_clients"
    clients = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(clients_dir.glob("*.json"))] \
        if clients_dir.exists() else []
    if not clients:
        print(f"没有待注册的手机证书（{clients_dir}）。先在手机 App 里粘贴配对码。")
        return 1

    state_path = Path(args.state)
    st = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    root = st.setdefault("root", {})
    devs = [d for d in root.get("named_devices", []) if isinstance(d, dict)]
    known = {d.get("cert", "").strip() for d in devs}
    added = 0
    for c in clients:
        if c["cert"].strip() in known:
            continue
        devs.append({"name": f"nn-{c['name']}", "cert": c["cert"], "uuid": str(uuid.uuid4()).upper()})
        added += 1
    root["named_devices"] = devs
    state_path.write_text(json.dumps(st, indent=4, ensure_ascii=False), encoding="utf-8")
    print(f"已写入 {added} 个新设备到 {state_path}（共 {len(devs)} 个）。请重启 Sunshine 服务。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
