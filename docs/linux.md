# Linux 使用与部署指南

nn-remote 原生支持将 Linux 桌面作为**被控端**（`host/`）与**控制端**（`desktop/nn_desktop.py` 桌面控制中心或浏览器 Web 端），并支持在公网 Linux 服务器上通过一键脚本部署自建中继（`relay/`）。

---

## 1. 系统要求

| 项目 | 要求 |
|---|---|
| 发行版 | Ubuntu 22.04+ / Debian 12+、Fedora 39+、Arch Linux / Manjaro，或其它带 `systemd` 的主流发行版 |
| Python | **Python 3.10+**（推荐 3.11+），需附带 `venv` 与 `pip` 模块 |
| 显示服务 | **推荐 X11 / Xorg**（完整功能）；Wayland 仅提供受限降级支持（见下文说明） |
| 桌面控制中心 | 需要系统 Python 附带 `tkinter`（`python3-tk` / `python3-tkinter` / `tk`） |
| 视频编码 | 启动时按 `h264_nvenc`（NVIDIA）→ `h264_vaapi`（Intel / AMD）→ `libx264`（CPU 软件编码）自动探测 |

---

## 2. X11 与 Wayland 说明

在终端执行以下命令可查看当前桌面会话类型：

```bash
echo "XDG_SESSION_TYPE=${XDG_SESSION_TYPE:-unset} DISPLAY=${DISPLAY:-unset} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-unset}"
```

### 能力对照

| 能力 | X11 / Xorg（推荐） | Wayland |
|---|---|---|
| 屏幕采集 | 完整支持（`mss` / X11 原生采集） | 受 Wayland 隔离限制，`mss`/X11 通常黑屏或仅可见 XWayland 窗口 |
| 键鼠注入 | 原生低延迟（`ctypes` 直调 `libX11.so.6` + `libXtst.so.6`，可回退 `xdotool`） | 降级为 `ydotool`（需额外配置 `ydotoold` 与 `/dev/uinput` 权限） |
| 多屏与分辨率切换 | 完整支持（`xrandr` 枚举、切屏、改分辨率与还原） | 仅基础信息兜底，不支持 `xrandr` 切换分辨率 |
| 剪贴板同步 | 支持（`xclip` 或 `xsel`） | 支持（`wl-clipboard`，即 `wl-copy` / `wl-paste`） |
| 输入法 / 窗口焦点感知 | 支持（`xprop` / `xdotool`） | 自动优雅降级，不影响连接 |

### 如何切换至 X11 / Xorg 会话

若当前为 Wayland 且需要完整的被控端远控体验，建议注销并在登录界面切换为 X11：

- **Ubuntu / GNOME (GDM)**：在登录界面点击用户名 → 点击右下角齿轮图标 → 选择 **Ubuntu on Xorg**（或 **GNOME on Xorg**）后再输入密码登录。
- **KDE Plasma (SDDM)**：在登录界面左下角会话下拉框选择 **Plasma (X11)**。
- **持久化默认 Xorg（可选，GNOME/GDM）**：在 `/etc/gdm3/custom.conf`（Fedora 为 `/etc/gdm/custom.conf`）中取消注释 `WaylandEnable=false` 并重启显示管理器。

---

## 3. 系统依赖安装

`scripts/start_host.sh` 会自动创建独立虚拟环境 `.venv` 并安装 Python 依赖，但在运行前请先按发行版安装系统级运行库与桌面工具。

### Ubuntu / Debian

```bash
sudo apt update
sudo apt install -y \
  python3 python3-venv python3-pip python3-tk \
  libxtst6 libx11-6 x11-xserver-utils xclip xdotool x11-utils \
  curl fonts-noto-cjk
```

### Fedora / RHEL

```bash
sudo dnf install -y \
  python3 python3-pip python3-tkinter \
  libXtst libX11 xrandr xclip xdotool xorg-x11-utils \
  curl google-noto-sans-cjk-sc-fonts
```

### Arch Linux / Manjaro

```bash
sudo pacman -S --needed \
  python python-pip tk \
  libxtst libx11 xorg-xrandr xclip xdotool xorg-xprop \
  curl noto-fonts-cjk
```

> **说明**：
> - `libXtst` + `libX11` 用于原生低延迟键鼠注入；`xrandr`（Debian/Ubuntu 在 `x11-xserver-utils` 包中）用于多显示器与分辨率管理；`xclip` 用于剪贴板同步；`xprop`（Debian/Ubuntu 在 `x11-utils`、Fedora 在 `xorg-x11-utils` 中）与 `xdotool` 用于窗口焦点检测及输入兜底；`python3-tk` 用于运行图形桌面控制中心 `desktop/nn_desktop.py`。
> - 若在 Wayland 下尝试降级运行，可额外安装 `wl-clipboard` 与 `ydotool`。

---

## 4. 快速开始与主机端脚本

克隆仓库后，可直接使用 `scripts/start_host.sh` 启动和管理被控端：

```bash
git clone https://github.com/Robin1548/nn-remote.git
cd nn-remote
./scripts/start_host.sh
```

首次运行会自动完成以下校验与初始化：

1. 检查 `python3`（`>= 3.10`）与 `.venv` 完整性（残缺时自动重建）。
2. 执行 `pip install --upgrade pip` 与 `pip install -r host/requirements.txt`；**任意一步失败会立即非零退出，绝不带病启动 `server.py`**。
3. 全部依赖安装成功后，将 `host/requirements.txt` 的 SHA-256 写入 `.venv/.requirements.sha256`；后续运行哈希一致直接跳过安装，若上次安装中断或 `requirements.txt` 有更新则自动重新安装。
4. 自动检测当前 `DISPLAY` / `WAYLAND_DISPLAY` 会话类型及 `libXtst`/`xrandr`/`xclip` 依赖并输出友好提示。

### 常用命令参数

| 命令 | 说明 |
|---|---|
| `./scripts/start_host.sh` | 前台启动被控端（适合首次调试或 `systemd` 调用） |
| `./scripts/start_host.sh -b` 或 `--background` | 后台启动，日志写入 `host/data/agent.log`，PID 记录至 `host/data/host.pid` |
| `./scripts/start_host.sh --status` | 检查后台 PID 存活状态并探测 `http://127.0.0.1:48080/api/health` |
| `./scripts/start_host.sh --pair` | 在终端打印 `nn1:` 配对码；若本机服务在线且处于桌面会话则自动打开本机配对页 |
| `./scripts/start_host.sh --pair --no-open` | 仅在终端打印 `nn1:` 配对码与配对页 URL，不拉起浏览器 |
| `./scripts/start_host.sh --stop` | 优雅停止由 `--background` 启动的后台进程及其进程组 |
| `./scripts/start_host.sh --setup-only` | 仅初始化 `.venv` 并安装校验 Python 依赖，不启动服务 |
| `./scripts/start_host.sh --help` | 查看完整参数与环境变量说明 |

> **本机配对页安全机制**：`http://127.0.0.1:48080/pair` 仅接受来自本机回环地址且 `Host` 头为 `127.0.0.1` / `localhost` / `[::1]` 的同源请求，内置纯本地生成的二维码（无外部 CDN 请求），防止局域网或恶意网页跨域窃取令牌。

---

## 5. 用户级安装与 systemd 开机自启

### 一键安装到用户目录

```bash
./packaging/linux/install.sh
```

默认行为：

- 将运行时文件安装到 `~/.local/share/nn-remote`（已存在的 `host/config.json` 与 `host/data/` 在升级安装时会被自动保留，不会被覆盖）。
- 安装用户级 systemd 服务单元到 `~/.config/systemd/user/nn-remote-host.service`。
- 安装桌面菜单快捷方式到 `~/.local/share/applications/nn-remote.desktop`（启动 `python3 <安装目录>/desktop/nn_desktop.py`）。
- 为所有脚本配置可执行权限，并写入安装清单 `.nn-install-manifest` 供后续安全卸载使用。

支持的可选参数：

```bash
# 自定义安装前缀，并立即初始化依赖且启用开机自启
./packaging/linux/install.sh --prefix "$HOME/apps/nn-remote" --setup-venv --enable-service

# 仅部署主机服务（跳过桌面快捷方式）
./packaging/linux/install.sh --no-desktop
```

### 管理 systemd 用户服务

```bash
# 重新加载用户单元并设置开机自启 + 立即启动
systemctl --user daemon-reload
systemctl --user enable --now nn-remote-host.service

# 查看运行状态与实时日志
systemctl --user status nn-remote-host.service
journalctl --user -u nn-remote-host.service -f

# 重启或停止服务
systemctl --user restart nn-remote-host.service
systemctl --user stop nn-remote-host.service
```

### 图形环境变量继承（重要）

`packaging/linux/nn-remote-host.service` 已配置：

```ini
PassEnvironment=DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_SESSION_TYPE XDG_RUNTIME_DIR XDG_CURRENT_DESKTOP DBUS_SESSION_BUS_ADDRESS
Restart=on-failure
```

大多数主流桌面环境（GNOME / KDE / XFCE）登录时会自动将 `DISPLAY` 与 `XAUTHORITY` 导入 `systemd --user`。如果使用精简窗口管理器（如 i3、bspwm、Openbox）或通过 SSH 远程启动服务时发现无法采集画面，请按以下任一方式补全：

1. **在桌面会话内导入当前环境**（推荐写入 `~/.xprofile` 或窗口管理器自启脚本）：

   ```bash
   systemctl --user import-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_SESSION_TYPE XDG_CURRENT_DESKTOP
   systemctl --user restart nn-remote-host.service
   ```

2. **通过 drop-in 覆盖文件固定显示变量**：

   ```bash
   systemctl --user edit nn-remote-host.service
   ```

   在编辑器中填入（按实际 `echo "$DISPLAY"` 与 `echo "$XAUTHORITY"` 结果调整）：

   ```ini
   [Service]
   Environment=DISPLAY=:0
   Environment=XAUTHORITY=%h/.Xauthority
   ```

   保存后执行 `systemctl --user restart nn-remote-host.service`。

> 若希望用户在未打开 SSH 终端的情况下保持 `systemd --user` 后台常驻，可执行 `sudo loginctl enable-linger "$USER"`（注意：屏幕采集仍需要本机图形桌面会话处于登录状态）。

### 安全卸载

卸载脚本严格按 `.nn-install-manifest` 清单逐项删除已安装文件，并使用非递归 `rmdir` 清理空目录，绝不会递归删除用户自有文件：

```bash
# 标准卸载（保留 host/data 令牌、host/config.json 与 .venv，方便重装复用）
~/.local/share/nn-remote/packaging/linux/uninstall.sh

# 彻底卸载并交互确认清理令牌、配置、日志、虚拟环境与桌面控制中心配置
~/.local/share/nn-remote/packaging/linux/uninstall.sh --purge

# 如安装时使用了自定义前缀
/path/to/nn-remote/packaging/linux/uninstall.sh --prefix "/path/to/nn-remote"
```

---

## 6. 桌面控制中心使用

安装完成后，可在应用菜单搜索并启动 **nn 远程控制中心**（`nn-remote`），或在终端直接运行：

```bash
python3 ~/.local/share/nn-remote/desktop/nn_desktop.py
```

桌面控制中心包含两大功能页：

- **本机被控**：
  - 实时显示本机服务运行状态，支持一键启动、停止与重启 `host/server.py`。
  - 纯本地离线生成并展示 `nn1:` 配对二维码（手机端/平板端可直接扫码或复制配对码导入）。
  - 可视化编辑 `host/config.json`（中继地址、STUN、安全选项等）与查看运行日志。
  - 一键开关开机自启（在 Linux 下自动管理 `~/.config/autostart/nn-remote.desktop`）。
- **远控设备**：
  - 导入并管理多台 Windows / Linux / OpenHarmony 被控主机（数据保存在 `~/.config/nn-remote/peers.json`）。
  - 并发探测各主机局域网与中继在线状态、系统类型及 RTT 延迟。
  - 点击「连接远控」直接以独立应用窗口（优先 Chromium / Chrome / Edge `--app=` 模式，无则回退默认浏览器）打开网页控制端。

---

## 7. 防火墙与外网自建中继

### 被控端局域网防火墙

被控端默认监听以下端口：

| 端口 | 协议 | 用途 |
|---|---|---|
| `48080` | TCP | HTTP API、WebSocket 与本机配对页 |
| `48443` | TCP | HTTPS 服务（自动生成本地根 CA 与证书） |
| `48081–48083` | UDP | UDP P2P 低延迟视频流与加密控制通道 |

按发行版放行端口：

```bash
# Ubuntu / Debian (ufw)
sudo ufw allow 48080/tcp comment "nn-remote HTTP"
sudo ufw allow 48443/tcp comment "nn-remote HTTPS"
sudo ufw allow 48081:48083/udp comment "nn-remote UDP P2P"

# Fedora / RHEL (firewalld)
sudo firewall-cmd --permanent --add-port=48080/tcp
sudo firewall-cmd --permanent --add-port=48443/tcp
sudo firewall-cmd --permanent --add-port=48081-48083/udp
sudo firewall-cmd --reload
```

### 外网自建中继一键部署

若手机与 Linux 电脑不在同一局域网，可在有公网 IP 的 Linux 服务器上使用一键脚本部署中继（零第三方 Python 依赖）：

```bash
# 交互模式
sudo bash scripts/install_relay.sh

# 非交互参数化部署示例
sudo bash scripts/install_relay.sh \
  --host 203.0.113.10 \
  --port 34433 \
  --non-interactive
```

脚本会自动完成：生成高强度随机 `NN_TOKEN`、签发带 IP/DNS SAN 的 10 年自签 TLS 证书（`relay/certs/relay.crt` 与 `relay.key`）、安装并启动 `/etc/systemd/system/nn-relay.service`、使用 `curl` 探测 `/nn/healthz` 健康接口，最后直接输出可粘贴到被控端 `host/config.json` 的 JSON 片段与防火墙放行指令。更多中继细节（含域名证书与 coturn STUN/TURN）见 [docs/relay.md](relay.md)。

---

## 8. 常见问题排障

### 1. Wayland 下画面黑屏或键鼠无响应
- **原因**：Wayland 默认禁止普通进程跨窗口截屏与全局键鼠注入。
- **解决**：执行 `echo "$XDG_SESSION_TYPE"` 确认会话类型；若为 `wayland`，注销并在登录界面切换至 **Xorg / X11** 会话后重新启动服务。

### 2. `systemd --user` 启动后日志报 `Cannot open display` 或画面为占位图
- **原因**：用户服务启动时未能继承桌面会话的 `DISPLAY` 或 `XAUTHORITY`。
- **解决**：在图形桌面终端中执行 `systemctl --user import-environment DISPLAY XAUTHORITY` 并重启服务，或按第 5 节通过 `systemctl --user edit nn-remote-host.service` 写入 `Environment=DISPLAY=:0` 与 `Environment=XAUTHORITY=%h/.Xauthority`。

### 3. 运行 `start_host.sh` 报错 `ensurepip is not available` 或创建 `.venv` 失败
- **原因**：Ubuntu / Debian 默认拆分了 `venv` 标准库模块。
- **解决**：执行 `sudo apt update && sudo apt install -y python3-venv` 后重新运行 `./scripts/start_host.sh`。

### 4. 首次安装依赖时断网或失败，需要手动删 `.venv` 吗？
- **不需要**。`scripts/start_host.sh` 仅在 `pip install --upgrade pip` 和 `pip install -r host/requirements.txt` 全部成功后才写入 `.venv/.requirements.sha256` 标记；失败时不会写入标记也不会启动 `server.py`。修复网络或配置镜像源（如 `PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`）后直接重跑即可自动继续安装。

### 5. 启动桌面控制中心报 `ModuleNotFoundError: No module named 'tkinter'`
- **原因**：系统未安装 Python 的 Tk 图形库绑定。
- **解决**：按第 3 节安装 `python3-tk`（Ubuntu/Debian）、`python3-tkinter`（Fedora）或 `tk`（Arch）。

### 6. 占位画面中文显示为方块或乱码
- **原因**：系统缺少常见 CJK 字体。
- **解决**：安装 Noto CJK 或文泉驿字体（如 Ubuntu/Debian 执行 `sudo apt install -y fonts-noto-cjk` 或 `fonts-wqy-microhei`）后重启服务。

### 7. Intel / AMD 硬件编码（VA-API）未生效，回退到了 `libx264`
- **检查**：确认当前用户属于 `render` 与 `video` 用户组（`groups "$USER"`），如不在则执行 `sudo usermod -aG render,video "$USER"` 并重新登录；同时确认系统已安装 VA-API 驱动（如 Ubuntu/Debian 的 `intel-media-va-driver` 或 `mesa-va-drivers`）。

### 8. 访问令牌不慎泄露如何重置？
- 停止主机服务（`./scripts/start_host.sh --stop` 或 `systemctl --user stop nn-remote-host.service`）。
- 删除 `host/data/certs/agent_token.txt`（默认安装路径为 `~/.local/share/nn-remote/host/data/certs/agent_token.txt`）。
- 重新启动服务即可自动生成全新的高强度随机令牌；若配置了自建中继，请同步更新中继环境文件 `/etc/nn-relay/relay.env` 中的 `NN_TOKEN` 并执行 `sudo systemctl restart nn-relay.service`。
