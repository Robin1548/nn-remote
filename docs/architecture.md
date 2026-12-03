# 架构

```
 ┌──────── 控制端（Clients）─────────┐               ┌──────────── 被控端（Windows / Linux：host/）───────────┐
 │ android/  Android 原生 App        │   HTTP / WS   │ server.py          FastAPI：REST / /pair / 控制 WS     │
 │ desktop/  Windows/Linux 桌面中心   │◄─────────────►│ webrtc_stream.py   采集 → 编码 → LiveFrameHub          │
 │ web/      浏览器 PWA              │               │ udp_p2p.py         NNP2 UDP：FEC / NACK / BWE / 加密    │
 │ ohos/     OpenHarmony 原生客户端   │◄═══ UDP ═════►│ keymap.py          跨平台纯 Python 键码解析             │
 └───────────────────────────────────┘               │ platform_backend   按系统分发原生后端                  │
                  ▲                                  │  ├ Windows: dxgi_capture / win_input / win_display /    │
                  │ 跨网时                            │  │           win_ime_watch                            │
                  ▼                                  │  └ Linux:   linux_capture / linux_input /               │
         ┌──────── relay/（可选）────────┐            │             linux_display / linux_ime_watch           │
         │ relay_server.py  /nn/*        │◄──────────┴───────────────────────────────────────────────────────┘
         │  信令转发 / 画面中转 / Web PWA │       出站 WebSocket（主机主动连接中继）
         │  /nn/healthz / 优雅停机       │
         └───────────────────────────────┘
```

## 跨平台主机抽象层（`host/platform_backend.py`）

主机端将平台相关的采集、输入、显示器管理与输入法监听统一收敛至 `host/platform_backend.py`：

- **键码解耦（`host/keymap.py`）**：将 `resolve_vk`、`ANDROID_KEYCODE_TO_VK` 与 `VK_MAP` 抽离为无 Win32 依赖的纯 Python 模块，供 Windows、Linux 后端及跨平台单元测试复用；`win_input.py` 保留兼容导出。
- **Windows 后端**：继续委托 `dxgi_capture.py`（DXGI 桌面复制 + `mss` 兜底）、`win_input.py`（`SendInput`）、`win_display.py`（多显示器/分辨率/隐私屏）与 `win_ime_watch.py`（输入框焦点监听）。
- **Linux 后端**：
  - `linux_input.py`：优先通过 `ctypes` 加载 `libX11.so.6` / `libXtst.so.6` 实现键鼠注入，未安装 `libXtst` 或处于 Wayland 会话时平滑降级至 `xdotool` / `ydotool`；剪贴板适配 `wl-copy`/`wl-paste` 与 `xclip`/`xsel`。
  - `linux_display.py`：通过 `xrandr`（辅以 `mss` 兜底）枚举多显示器、查询并切换分辨率及还原配置；隐私屏在不支持的环境下返回明确降级提示。
  - `linux_capture.py`：基于 `mss` / X11 采集屏幕，并在 Wayland 会话下输出清晰的运行提示。
  - `linux_ime_watch.py`：提供轻量化焦点轮询与无桌面环境降级。
  - 终端与文件管理：`server.py` 的远程终端在 Linux 使用 `bash -lc`（回退 `sh -c`）；`file_manager.py` 支持 `NN_UPLOAD_DIR` 与惰性建目录、识别 XDG 常用用户目录并执行 `realpath` 防符号链接逃逸校验。
- **无图形环境 / 其它系统**：`platform_backend.py` 提供无副作用的安全降级存根，确保非 Windows 环境下导入与测试不报错。

## 桌面控制中心（`desktop/`）

`desktop/` 提供基于 Python 标准库 `tkinter`（可选 `pystray` + `Pillow` 托盘）的跨平台图形控制中心：

- `desktop/nn_desktop.py`：包含「本机被控」与「远控设备」两大视图，负责启停本地 `host/server.py` 进程树（退出时优雅回收）、编辑 `host/config.json` 中继配置、管理用户态开机自启、单实例互斥与窗口前置唤醒，以及 Windows Per-Monitor DPI V2 渲染。
- `desktop/qr_minimal.py`：纯 Python 零外部依赖的 QR Code Model 2 编码器，将本机 `nn1:` 配对码直接渲染至画布供手机扫码。
- `desktop/peer_store.py`：将已导入的远端设备保存在用户数据目录的 `peers.json`，并发探测局域网/中继在线状态与 RTT；发起远控时通过本地 Edge/Chrome `--app=` 独立窗口打开 Web PWA，并通过 URL `#pair=` 哈希一次性传入连接参数（页面加载后立即用 `history.replaceState` 清除 URL）。

## 连接建立与 `/pair` 本机防护

1. **配对与 `/pair` 安全校验**：
   - 主机端首次启动生成访问令牌，并将「令牌 + 局域网 IP + 中继地址 + EasyTier 配置 + `secure` 标记」打包为配对码（`nn1:` + base64url JSON，见 `host/nn_config.py::pair_code`）。
   - `/pair` 页面仅面向被控机本机开放：`host/server.py` 强制校验 `Host` 头仅允许 `127.0.0.1` / `localhost` / `[::1]`（防 DNS Rebinding），拒绝非本机同源的 `Origin` / `Referer`（返回 `403`），不对 `/pair` 输出 `Access-Control-Allow-Origin`，并附带 `Cache-Control: no-store` 与 `X-Frame-Options: DENY`。页面内嵌纯本地生成的 SVG 二维码，不向任何外部域名发起请求。
   - `/api/info` 返回主机名、端口、以及 `os`、`platform_name`（`Windows` / `Linux` / `macOS`）与 `version` 字段，供 Android、Web PWA 与桌面控制中心展示对应系统标识。
2. **选路**（Android `P2PRouteManager` / 桌面与 Web 并发探测）：并行探测以下路径，取最快的一条：
   - 配对码里的局域网 IP 和手动填写的 IP（HTTP 48080）
   - 中继 `/nn/api/info`
   - 可选的 EasyTier 虚拟 IP
3. **P2P 打洞**（`UdpP2PClient` ↔ `udp_p2p.py`）：
   - 双方都向 STUN 服务器探测自己的公网地址。
   - 客户端通过控制 WebSocket 或中继发送 `p2p_offer`，带上自己的候选地址。
   - 主机回 PUNCH，HELLO/PONG 往返测出 RTT。
   - 局域网候选（UDP 48082）始终并行保留；局域网通了会自动迁移过去。
4. **串流**：P2P 通了就走 UDP；没通时画面经 HTTP 长连接或中继 WebSocket 传输（`/nn/ws-stream`）。

## 视频管线

```
Windows: DXGI 桌面复制（mss 兜底）─► BGRA 帧 ─► NVENC / libx264 H.264（无 B 帧，VBV≈1.5 帧）
Linux:   mss / X11 采集          ─► BGRA 帧 ─► h264_nvenc → h264_vaapi → libx264 自动探测
                                              └► 无 H.264 解码能力的客户端：NNF2 脏矩形 JPEG
```

- **码率**：取客户端所选画质档位的目标码率、带宽估计、分辨率上限三者中最小的值。码率变化 ≥35%（间隔 1 s）或 ≥15%（间隔 3 s）才重配编码器，因为重配会插入关键帧。
- **半分辨率**：
  - 广域网带宽估计低于 4.5 Mbps 且持续 2 秒，切到半分辨率。
  - 回升到 7 Mbps 以上且持续 3 秒，再切回原生分辨率。
  - 局域网始终使用原生分辨率。
- **带宽估计**：
  - RTT 比基线高出 24 ms 以上，或丢包率超过 5.5% 时，按 ×0.85 下调；情况更严重时按 ×0.72 下调。
  - 链路平稳时每 0.8 秒按 +8% 探测上调。
  - 上限是 min(目标码率×1.1, 30 Mbps)。
- **发送节奏**：令牌桶。大帧按码率×2.2 发送、突发 10 个包；小帧按码率×1.8 发送、突发 6 个包，让帧在半个帧间隔内发完。

## NNP2 UDP 协议

每个包以 4 字节魔数 `NNP2` 开头，后跟 1 字节类型：

| 类型 | 值 | 说明 |
|---|---|---|
| HELLO / PONG | 0x01 / 0x02 | 保活与 RTT 测量；HELLO 尾部附带 QoS 遥测（minRtt / curRtt / 丢包率） |
| PUNCH | 0x03 | 打洞 |
| CTRL / CTRL_ACK | 0x10 / 0x11 | 键鼠等控制消息（JSON），可靠投递；旧客户端兼容 |
| CTRL_ENC | 0x15 | AES-256-GCM 加密的控制消息（JSON），头部 28 字节作 AAD |
| PLI | 0x12 | 请求关键帧（最小间隔 200 ms） |
| SERVER_EVENT | 0x13 | 主机事件：输入框获得焦点、光标形状变化等 |
| NACK | 0x14 | 单包重传请求 |
| FRAME_FRAG | 0x20 | 视频帧分片（`FLAG_RTX` 0x80 = 重传包） |
| FEC | 0x21 | 分组 XOR 校验包（每 4 个分片 1 个） |
| BYE | 0x1F | 断开 |

包的认证标签是 `sha256("nnp2:" + 令牌)` 的前 8 字节，这样不知道令牌的人发来的包会被直接丢弃。

配对码带 `secure: 1` 时，安卓端控制包改用 `CTRL_ENC`：每会话密钥 `key = SHA256("nnp2-ctrl-v1:" + 令牌 + sid)`，nonce 为 8 字节 0 + 4 字节序号，AES-GCM tag 128 bit，28 字节 CTRL 头作为 AAD。HELLO flags 的 `0x04` 位声明要求加密，主机收到后拒绝该会话的明文 CTRL。未知 sid 的 `CTRL` / `CTRL_ENC` 一律丢弃，客户端必须先发 HELLO 建立会话。

默认仍接受明文 `CTRL`，以兼容旧版安卓和开鸿客户端；因此默认只保证控制内容保密，不防伪造/降级。开启 `nnp2.require_secure_ctrl`（或环境变量 `NN_NNP2_REQUIRE_SECURE_CTRL=1`）后，主机会拒绝所有明文控制，包括不带 `0x04` 标志的 HELLO 会话；旧客户端将无法控制，修改后需重启主机端。`CTRL_ACK` 的响应体仍为明文，当前只加密控制请求。当前视频帧仍为明文。

## 视频帧封装

- `NNF3`：H.264 Annex-B 帧，带序号、宽高、光标 ID、关键帧标志。
- `NNF2`：脏矩形 JPEG（`!4sI6HBBI` 头 + 数据），供网页端或无硬件解码时使用。

## 中继服务（`relay/relay_server.py`）

中继使用纯 Python 标准库 `asyncio` + TLS，按路径分流：

- `/nn/ws-host` & `/nn/ws-stream-host`：主机端主动发起的出站控制/视频通道（需 `X-NN-Token`）。
- `/nn/ws-control` & `/nn/ws-stream` & `/nn/api/*`：客户端控制、画面与 RPC 转发（均需令牌鉴权，且主机断线时立即使挂起 RPC 失败）。
- `/nn/healthz`：免鉴权轻量只读探针（`GET`/`HEAD`），仅返回 `{"ok": true, "host_connected": bool}` 并设 `Cache-Control: no-store`，绝不泄露主机名、IP、令牌或连接细节。
- `/nn/relay-status`：未鉴权时隐藏 `host` 字段，鉴权后才返回主机注册元数据。
- `/nn/`：提供静态 Web PWA 文件。
- **优雅停机**：捕获 `SIGINT` / `SIGTERM` 后停止监听新连接，立即失败挂起 RPC 并有序关闭全部活跃连接。

## 输入

- 移动端在本地完成全部手势识别（Android `NnGestureEngine` / `NnThumbMouseView` / 三键层，Web `touch-engine.js`），再发送归一化绝对坐标、相对位移、按键或滚轮事件。
- 主机端经 `platform_backend.py` 路由至 Windows `win_input.py`（`SendInput`）或 Linux `linux_input.py`（`libXtst`/`xdotool`/`ydotool`）。按键名到虚拟键码的解析统一在 `host/keymap.py::resolve_vk`。
- 电脑上输入框获得焦点时，焦点监听模块发出事件，移动端会自动弹出输入法。

### 控制消息

控制消息是 JSON 对象，用 `t` 字段区分类型。NNP2 `CTRL` / `CTRL_ENC`、`/ws/control` WebSocket 和中继转发的控制消息格式相同，主机端统一由 `webrtc_stream.py::dispatch_control` 处理。

| `t` | 字段 | 说明 |
|---|---|---|
| `key` | `k`、`ev`、`mods` | 按键。`k` 的格式见下文；`ev` 取 `down` / `up` / `tap`（默认 `tap`）；`mods` 是可选的修饰键名数组，如 `["CTRL","SHIFT"]` |
| `text` | `s` | 输入一段 Unicode 文本（不经过键码映射） |
| `mouse_abs` | `nx`、`ny`、`ev`、`btn` | 归一化坐标 0–1；`ev` 如 `move_abs` / `click_abs` / `down_abs` / `up_abs` |
| `mouse_rel` | `dx`、`dy` | 相对位移（像素） |
| `mouse_btn` | `ev`、`btn` | `btn` 取 `left` / `right` / `middle` |
| `wheel` | `dx`、`dy` | 滚轮 |
| `shortcut` | `a` | 系统快捷操作，如 `copy`，见 `SHORTCUTS` |

#### `key` 消息的键码约定（新增客户端必读）

主机端按 **JSON 值的类型** 判断 `k` 是哪种键码，规则在 `host/keymap.py::resolve_vk`（`win_input.py` 保持兼容导出）：

| `k` 的写法 | 含义 | 例子 |
|---|---|---|
| **整数** | **Android `KeyEvent` 键码**，经 `ANDROID_KEYCODE_TO_VK` 转成 Windows VK | `66` → Enter（0x0D），`29` → A（0x41） |
| 纯数字字符串 | 同上，按 Android 键码处理 | `"66"` → Enter |
| `"0x"` 开头的十六进制字符串 | **Windows 虚拟键值**，直接使用 | `"0x42"` → B，`"0x0D"` → Enter |
| 键名（不区分大小写，可带 `VK_` 前缀） | 查键名表 | `"ENTER"`、`"vk_return"`、`"F5"`、`"NUMLOCK"` |
| 单个字母或数字 | 对应字母键或数字键 | `"a"` → A，`"5"` → 5 |

不同客户端应该这样发：

- **安卓端**：发整数 Android 键码，没有键码时发键名。
- **网页端、开鸿端，以及其它不是 Android 的客户端**：发 `"0x.."` 字符串或键名，**不要发整数 VK**。整数会被当作 Android 键码，例如 VK_B（0x42 = 66）会变成 Enter。
- **符号**（`!`、`@` 等）：用 `text` 消息发送，或者发对应的键再在 `mods` 里带 `SHIFT`。不要把符号放在 `k` 里，单个符号字符会按字符编码当作 VK 解析，例如 `"!"`（0x21）会变成 PageUp。
- Android 映射表里没有的整数，目前会原样当作 VK 使用，这是旧行为，新代码不要依赖它。

Linux 被控端或开鸿被控端接收这些消息时，同样先按此规则解析为统一 VK，再映射到各自平台键码（如 X11 KeySym），以保证跨端兼容。

## 备用引擎（Sunshine）

安卓端内置 Moonlight 协议栈（`com.limelight.*`）。在设置里选「局域网硬件流」时，改为连接电脑上的 [Sunshine](https://github.com/LizardByte/Sunshine)，此时原生引擎仍保持一条低码率连接，用来传控制消息和输入法事件。

Sunshine 需要先信任手机的客户端证书：手机配对后会自动上传证书，然后在电脑上运行 `scripts/register_sunshine_client.py`。
