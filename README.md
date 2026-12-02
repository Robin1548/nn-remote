<div align="center">

<img src="web/assets/icons/icon-192.png" width="96" alt="nn 远程">

# nn 远程

**从 Android 或开鸿远程控制 Windows 电脑：低延迟、高画质、可自建、不依赖任何商业服务器。**

[English](#english) · [快速开始](#快速开始) · [开鸿端](ohos/README.md) · [架构](docs/architecture.md) · [自建中继](docs/relay.md)

</div>

---

nn 远程包含以下组件：

| 组件 | 目录 | 运行在 | 作用 |
|---|---|---|---|
| 主机端 | [`host/`](host) | 被控的 Windows 电脑 | 采集屏幕（DXGI）、NVENC/x264 硬件编码、UDP P2P 传输、注入键鼠 |
| 安卓端 | [`android/`](android) | 手机 / 平板 | 硬件解码显示、手势与虚拟鼠标、键盘、文件传输 |
| 开鸿端 | [`ohos/`](ohos) | 开鸿 / OpenHarmony | UDP P2P 优先、原生 H.264 解码、远程屏幕与键鼠 |
| 中继（可选） | [`relay/`](relay) | 一台有公网 IP 的服务器 | 不在同一局域网时转发信令和画面，并协助 P2P 打洞 |

另附一个网页端 [`web/`](web)（PWA），由主机端直接提供，浏览器打开即可用。

## 特性

以下为项目总体能力；开鸿端首版支持范围见 [开鸿说明](ohos/README.md)。

- **低延迟串流**：DXGI 桌面复制 + NVENC 超低延迟编码，自研 UDP 传输（XOR-FEC 前向纠错 + 单包 NACK 重传 + 带宽估计），局域网实测 1440P 55–60 FPS、端到端约 20 ms。
- **画质自适应**：按手机选的画质档位传目标码率，网络变差时自动降到半分辨率，恢复后再升回（带迟滞，不会来回跳）。
- **双操控模式**：
  - *鼠标指针*：手指在屏幕上像触控板一样移动光标；底部左右键、中键、滚轮条可长按拖到任意位置。
  - *屏幕触控*：点哪点哪；附带可拖动的虚拟鼠标面板，有十字滚动盘（偏离中心越远滚得越快）。
- **键盘**：系统输入法直接上屏中文；另有快捷键条和完整电脑键盘（含 F 区、小键盘），修饰键三态粘滞。
- **其它**：文件互传、剪贴板同步、多显示器切换、终端、游戏虚拟按键、隐私屏、批注。
- **完全自托管**：默认只走局域网；要外网访问时自己部署中继，令牌和证书都在本机生成。

## 快速开始

### 1. 电脑端（Windows 10/11）

需要 Python 3.11+。有 NVIDIA 显卡时自动用 NVENC，否则用 x264 软件编码。

```powershell
git clone https://github.com/Robin1548/nn-remote.git
cd nn-remote
.\scripts\start_host.ps1
```

首次运行会创建 `.venv`、安装依赖，并在 `host/data/` 下生成访问令牌和本地 HTTPS 证书。启动后终端会打印一段**配对码**（`nn1:` 开头），也可以在电脑浏览器打开 <http://127.0.0.1:48080/pair> 查看。

> 配对码里含访问令牌，等同于电脑的控制密码，不要发给别人。如果泄露，删除 `host/data/certs/agent_token.txt` 后重启主机端，令牌会重新生成。

Windows 防火墙需要放行 TCP 48080/48443 和 UDP 48081–48083（首次运行时系统会弹窗询问）。

### 2. 客户端

**Android**：从 [Releases](../../releases) 下载 APK，或者[自己构建](#构建安卓端)。

打开 App → **我的 → 设置**，把配对码粘贴到"连接密钥"框里，点保存。手机和电脑在同一局域网时，电脑会出现在首页"可控设备"里，点进去即可远控。

**开鸿 / OpenHarmony**：按 [构建说明](ohos/README.md) 生成 HAP。打开后粘贴同一个 `nn1:` 配对码，可以选择保存配对。

### 3. 外网访问（可选）

不在同一局域网时，需要一台有公网 IP 的服务器运行中继，详见 [docs/relay.md](docs/relay.md)。配置好后在电脑端 `host/config.json` 里填上中继地址，重新获取配对码，再到客户端上粘贴一次。

## 构建安卓端

需要 JDK 17 和 Android SDK（compileSdk 35）。

```powershell
cd android
.\gradlew.bat assembleRelease
```

产物在 `android/app/build/outputs/apk/release/`。没有配置签名时使用 debug 签名；正式签名的方法见 [`android/app/build.gradle`](android/app/build.gradle) 里 `keystore.properties` 的说明。

## 配置

主机端的所有配置项见 [`host/config.example.json`](host/config.example.json)。复制为 `host/config.json` 后修改，也可以用环境变量覆盖（`NN_HTTP_PORT`、`NN_RELAY_HOST`、`NN_STUN_HOST`、`NN_DATA_DIR` 等）。

## 安全说明

- 所有 API 都需要访问令牌（请求头 `X-NN-Token`）；中继也必须配置同一个令牌才能启动。
- 新配对码会启用 NNP2 控制通道的 AES-256-GCM 加密（键鼠、文本、快捷键）。升级主机端后请重新配对一次。默认仍兼容旧客户端的明文控制；要防伪造/降级，请在 `host/config.json` 开启 `nnp2.require_secure_ctrl`（旧版安卓和开鸿客户端会无法控制）。`CTRL_ACK` 响应体和视频帧目前仍是明文，仍建议只在可信网络/VPN 内使用。
- 文件管理只能访问上传目录、桌面、下载、文档，以及你在 `file_roots` 里显式加入的目录。
- 主机端会以当前用户权限注入键鼠和执行终端命令，请只在你信任的网络和设备上使用。
- 发现安全问题请看 [SECURITY.md](SECURITY.md)。

## 开源协议

本项目以 **GPL-3.0** 发布，见 [LICENSE](LICENSE)。

安卓端的 Sunshine 备用引擎使用了 [Moonlight](https://github.com/moonlight-stream/moonlight-android) 的代码（GPL-3.0），这也是整个项目采用 GPL-3.0 的原因。其它第三方组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

本项目与网易 UU 远程、NVIDIA、Moonlight 及 Sunshine 项目没有任何关联。

---

## English

**nn-remote** lets you control a Windows PC from Android or [OpenHarmony](ohos/README.md). It is fully self-hostable and talks to no commercial servers.

- `host/`: Windows agent (Python). It handles DXGI capture, NVENC/x264 encoding, a custom UDP transport (XOR-FEC + NACK + BWE), and input injection.
- `android/`: Android client. It provides hardware decoding, touch/pointer modes, a virtual mouse, a keyboard, and file transfer.
- `relay/`: an optional relay for access outside the LAN. `web/` is a browser client served by the host.

Quick start: run `scripts/start_host.ps1` on the PC and copy the printed pairing code (`nn1:…`). Then paste it into the Android app under *我的 → 设置*. The project is licensed under GPL-3.0.
