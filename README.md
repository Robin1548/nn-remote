<div align="center">

<img src="web/assets/icons/icon-192.png" width="96" alt="nn 远程">

# nn 远程

**低延迟、高画质、完全自托管的跨平台远程桌面方案：支持 Windows / Linux 被控，Android / Web PWA / 桌面控制中心 / 开鸿多端接入，不依赖任何商业服务器。**

[English](#english) · [快速开始](#快速开始) · [Linux 指南](docs/linux.md) · [开鸿端](ohos/README.md) · [架构](docs/architecture.md) · [自建中继](docs/relay.md) · [更新日志](CHANGELOG.md)

</div>

---

## v1.1 全端能力矩阵

| 角色 | 平台 / 形态 | 目录 | 核心能力 |
|---|---|---|---|
| **被控端（Host）** | Windows 10/11 | [`host/`](host) | DXGI 桌面复制、NVENC/x264 编码、NNP2 UDP（FEC/NACK/BWE）、SendInput 键鼠注入、多显示器/隐私屏/输入法联动 |
| **被控端（Host）** | Linux（X11 优先） | [`host/`](host) · [`packaging/linux/`](packaging/linux) | `mss`/X11 采集、`h264_nvenc` / `h264_vaapi` / `libx264` 自动选择、`libXtst`（`xdotool`/`ydotool` 回退）注入、`xrandr` 多屏切换、systemd 用户服务，见 [docs/linux.md](docs/linux.md) |
| **控制端（Client）** | Android | [`android/`](android) | MediaCodec 硬件解码、双操控模式、虚拟鼠标、键盘、文件互传、多设备簿、剪贴板 `nn1:` 导入、断线自动重连、性能 HUD、Sunshine 备用引擎 |
| **控制端（Client）** | Web PWA | [`web/`](web) | 浏览器直连（主机端或中继提供）、粘贴 `nn1:` 配对码、多设备管理、`#pair=` 一次性导入、全面屏安全区适配 |
| **控制端（Client）** | Windows / Linux 桌面控制中心 | [`desktop/`](desktop) | 统一管理「本机被控」与「远控设备」、本地高清二维码展示（扫码配对）、多设备 RTT 测速、独立应用窗口远控 |
| **控制端（Client）** | OpenHarmony / 开鸿 | [`ohos/`](ohos) | UDP P2P 优先、原生 H.264 解码、远程屏幕与键鼠，见 [ohos/README.md](ohos/README.md) |
| **中继（可选）** | 公网 Linux 服务器 | [`relay/`](relay) | 仅 Python 标准库；跨网信令与画面转发、提供 Web PWA、`/nn/healthz` 免鉴权探针、优雅停机与一键部署脚本 |

## 特性

以下为项目总体能力；开鸿端当前支持范围见 [ohos/README.md](ohos/README.md)，Linux X11 / Wayland 差异见 [docs/linux.md](docs/linux.md)。

- **低延迟串流**：Windows 端采用 DXGI + NVENC 超低延迟编码，Linux 端支持 `h264_nvenc` / `h264_vaapi` / `libx264` 自动探测；自研 NNP2 UDP 传输（XOR-FEC 前向纠错 + 单包 NACK 重传 + 带宽估计），局域网实测 1440P 55–60 FPS、端到端约 20 ms。
- **画质自适应**：结合客户端档位、带宽估计与分辨率上限动态调整码率；广域网弱网时自动切换半分辨率，恢复后带迟滞回升原生分辨率。
- **端到端控制加密与本机配对防护**：
  - NNP2 控制通道支持每会话 **AES-256-GCM 加密**（`CTRL_ENC`），可在主机端开启 `nnp2.require_secure_ctrl` 强制拒绝明文控制。
  - 本机 `/pair` 配对页强制校验本机 `Host` 头（防 DNS Rebinding）并拦截跨站 `Origin`/`Referer`（403），内嵌零外部请求的本地 SVG 二维码。
- **多端协同与双操控模式**：
  - 移动端支持*鼠标指针*与*屏幕触控*双模式、虚拟鼠标滚轮盘、系统输入法上屏中文、完整键盘与三态粘滞修饰键。
  - 支持文件互传、剪贴板同步、多显示器切换、远程终端、游戏虚拟按键、隐私屏与批注。
- **完全自托管**：默认仅局域网直连；跨网访问时可自建中继，令牌与证书全部在本地生成。

## 快速开始

### 1. 被控端与桌面控制中心

#### Windows 10/11

- **安装包方式**：从 [Releases](../../releases) 下载 Windows 安装包（由 [`packaging/windows/`](packaging/windows) 构建），安装后启动桌面控制中心即可。
- **源码方式**（需要 Python 3.11+；有 NVIDIA 显卡时自动使用 NVENC，否则使用 x264）：

```powershell
git clone https://github.com/Robin1548/nn-remote.git
cd nn-remote
.\scripts\start_host.ps1
```

常用参数：`.\scripts\start_host.ps1 -Desktop`（同时打开桌面控制中心）、`-Background`（后台启动）、`-Status`（检查状态）、`-Pair`（打印配对码）、`-Stop`（停止后台服务）。也可以直接运行 `python desktop/nn_desktop.py` 启动图形化桌面控制中心。

首次运行会创建 `.venv`、安装依赖（若某步失败会立即中止，重跑自动重试），并在 `host/data/` 下生成访问令牌与本地 HTTPS 证书。启动后终端会打印 `nn1:` 开头的**配对码**，也可在本机浏览器打开 <http://127.0.0.1:48080/pair> 或在桌面控制中心「本机被控」页直接展示二维码供扫码/复制。

> 配对码包含访问令牌，等同于电脑控制密码，请勿泄露。若怀疑泄露，删除 `host/data/certs/agent_token.txt` 后重启主机端即可重新生成。

Windows 防火墙需放行 TCP `48080` / `48443` 和 UDP `48081–48083`。

#### Linux（Ubuntu / Debian / Arch / Fedora 等）

需要 Python 3.10+（推荐 3.11+），X11 会话开箱体验最完整。完整依赖安装、Wayland 说明与 `systemd --user` 开机自启见 **[docs/linux.md](docs/linux.md)**。

```bash
git clone https://github.com/Robin1548/nn-remote.git
cd nn-remote
./scripts/start_host.sh
```

支持 `--background` / `--status` / `--pair` / `--stop` 参数；如需安装桌面入口与用户级 systemd 服务，运行 `./packaging/linux/install.sh`。

### 2. 客户端连接与扫码配对

- **桌面控制中心（Windows / Linux 互控）**：运行 `python desktop/nn_desktop.py`（或使用桌面快捷方式）。在「本机被控」页可启停本机服务并展示本机 `nn1:` 二维码；在「远控设备」页粘贴目标电脑的 `nn1:` 配对码，即可并发探测局域网/中继 RTT 并以独立应用窗口连接远控。
- **Android**：从 [Releases](../../releases) 下载 APK 或[自行构建](#构建安卓端)。在首页点击添加设备粘贴 `nn1:` 配对码（App 回到前台时也会温和检测剪贴板中的新配对码并提示导入），支持多台设备管理与主机系统类型识别。
- **Web PWA**：在同一局域网用浏览器打开 `http://<主机IP>:48080/`（或跨网打开中继 `https://<中继>:34433/nn/`），粘贴 `nn1:` 配对码即可保存并连接；从桌面控制中心或本机配对二维码进入时通过 `#pair=` 一次性导入后自动清空 URL。
- **OpenHarmony / 开鸿**：按 [ohos/README.md](ohos/README.md) 构建 HAP 并粘贴同一个 `nn1:` 配对码。

### 3. 外网访问（自建中继，可选）

跨网络访问时，准备一台有公网 IP 的 Linux 服务器：

- **一键部署**：在公网服务器运行：
  ```bash
  sudo bash scripts/install_relay.sh
  ```
  脚本会自动生成强随机 `NN_TOKEN`、带 SAN 的 TLS 证书、安装并启动 `nn-relay.service`、通过 `/nn/healthz` 验证服务可用，并输出可直接粘贴到被控端 `host/config.json` 的配置片段。
- **手动部署与进阶配置**（Let's Encrypt、coturn STUN/TURN、`ca_file` 证书钉扎、Tailscale DERP 复用）：见 [docs/relay.md](docs/relay.md)。

修改主机端 `host/config.json` 并重启后，重新获取配对码并在客户端更新一次即可。

## 构建安卓端

需要 JDK 17 和 Android SDK（compileSdk 35）：

```powershell
cd android
.\gradlew.bat assembleRelease   # Linux/macOS 使用 ./gradlew assembleRelease
```

产物位于 `android/app/build/outputs/apk/release/`。未配置签名时默认使用 debug 签名；正式签名说明见 [`android/app/build.gradle`](android/app/build.gradle) 中的 `keystore.properties` 注释。

## 配置

主机端完整配置项见 [`host/config.example.json`](host/config.example.json)。复制为 `host/config.json` 后按需修改，也可用环境变量覆盖（`NN_HTTP_PORT`、`NN_RELAY_HOST`、`NN_STUN_HOST`、`NN_DATA_DIR`、`NN_NNP2_REQUIRE_SECURE_CTRL` 等）。

## 安全说明

- **令牌鉴权**：所有控制与管理 API 都需要访问令牌（`X-NN-Token`，常量时间按字节比对）；中继未设置 `NN_TOKEN` 时拒绝启动。
- **NNP2 控制通道加密**：新配对码启用每会话 AES-256-GCM 加密（`CTRL_ENC`）。默认兼容旧客户端的明文控制；如需防伪造/降级，请在 `host/config.json` 开启 `nnp2.require_secure_ctrl`（旧版客户端将无法控制）。`CTRL_ACK` 响应体与视频帧目前仍为明文，建议在可信网络或 VPN 内使用。
- **`/pair` 本机同源防护**：`/pair` 仅接受本机 `Host` 头（`127.0.0.1` / `localhost` / `[::1]`）并拒绝跨站 `Origin`/`Referer` 请求，且不附加 `Access-Control-Allow-Origin`，防止外部网页跨域读取配对令牌。
- **文件访问边界**：文件管理仅允许访问上传目录、桌面、下载、文档及 `file_roots` 显式授权目录，并执行 `realpath` 校验防范符号链接越界。
- **主机权限**：主机端以当前用户权限注入键鼠和执行终端命令，请只在可信设备与网络中使用。漏洞报告流程见 [SECURITY.md](SECURITY.md)。

## 开源协议

本项目以 **GPL-3.0** 发布，见 [LICENSE](LICENSE)。

安卓端的 Sunshine 备用引擎使用了 [Moonlight](https://github.com/moonlight-stream/moonlight-android) 的代码（GPL-3.0），这也是整个项目采用 GPL-3.0 的原因。其它第三方组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

本项目与网易 UU 远程、NVIDIA、Moonlight、Sunshine 及 EasyTier 没有任何关联。

---

## English

**nn-remote** is a low-latency, self-hosted remote desktop suite with no commercial servers.

### Platform Matrix (v1.1)

- **Hosts**: Windows 10/11 (`host/`, DXGI + NVENC/x264 + NNP2 UDP + SendInput) and Linux (`host/` + `scripts/start_host.sh` + `packaging/linux/`, X11 `libXtst`/`xrandr`/`mss` + NVENC/VAAPI/x264; see [docs/linux.md](docs/linux.md)).
- **Clients**:
  - **Android** (`android/`): hardware H.264 decoding, pointer & touch modes, virtual mouse, keyboard, file transfer, multi-device book, clipboard `nn1:` import, auto-reconnect, performance HUD.
  - **Web PWA** (`web/`): served by the host or relay, `nn1:` pairing import, multi-device storage, one-shot `#pair=` hash import, mobile safe-area layout.
  - **Desktop Control Center** (`desktop/`): cross-platform Windows/Linux UI for managing the local host (with offline QR pairing code display) and connecting to remote peers in a standalone browser app window.
  - **OpenHarmony** (`ohos/`): UDP P2P-first native client (see [ohos/README.md](ohos/README.md)).
- **Relay (optional)** (`relay/`): Python standard-library HTTPS/WSS relay with `/nn/healthz` unauthenticated health probe, graceful shutdown, and one-command Linux setup (`scripts/install_relay.sh`; see [docs/relay.md](docs/relay.md)).

### Security Highlights

- Per-session **AES-256-GCM** encryption (`CTRL_ENC`) for NNP2 control packets (`nnp2.require_secure_ctrl` disables plaintext fallback).
- Local-only `/pair` endpoint protected against DNS rebinding (`Host` allowlist), cross-origin fetches (`Origin`/`Referer` checks, no CORS wildcard), and external asset leaks (inline local SVG QR code).
- Constant-time token checks on all control APIs and relay connections; `ALLOWED_ROOTS` + `realpath` boundary enforcement for file operations.

### Quick Start

- **Windows host**: run `.\scripts\start_host.ps1` (or `.\scripts\start_host.ps1 -Desktop` / install the Windows NSIS package from [Releases](../../releases)), then scan or copy the `nn1:` pairing code from <http://127.0.0.1:48080/pair> or the Desktop Control Center.
- **Linux host**: run `./scripts/start_host.sh` (or `./packaging/linux/install.sh` for user-level systemd & desktop entries); see [docs/linux.md](docs/linux.md).
- **Clients**: paste the `nn1:` code into the Android app, Web PWA, Desktop Control Center (`python desktop/nn_desktop.py`), or OpenHarmony client.
- **Remote access**: deploy your own relay with `sudo bash scripts/install_relay.sh` or follow [docs/relay.md](docs/relay.md).

Licensed under **GPL-3.0**. See [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [SECURITY.md](SECURITY.md).
