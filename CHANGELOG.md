# 更新日志 / Changelog

本文件记录 `nn-remote` 各版本的主要变更，格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [1.1.0] - 2026-12-04

### 新增（Added）
- **Linux 原生被控端**：
  - 引入跨平台抽象层 `host/platform_backend.py` 与纯 Python 键码转换模块 `host/keymap.py`，解耦 Win32 依赖。
  - 新增 Linux 后端模块：`host/linux_input.py`（优先 `libX11`/`libXtst` 注入，支持 `xdotool`/`ydotool` 回退与剪贴板工具适配）、`host/linux_display.py`（`xrandr` + `mss` 多显示器枚举与分辨率切换）、`host/linux_capture.py`（X11/`mss` 屏幕采集，`h264_nvenc` → `h264_vaapi` → `libx264` 编码器自动探测）与 `host/linux_ime_watch.py`。
  - 新增 Linux 启动与部署工具链：`scripts/start_host.sh`（支持 `--background`/`--stop`/`--status`/`--pair` 与基于 SHA-256 的依赖校验）、`packaging/linux/`（用户级安装/卸载脚本、`systemd --user` 服务单元、`.desktop` 桌面入口）及使用指南 [docs/linux.md](docs/linux.md)。
- **跨平台桌面控制中心与 Windows 安装包**：
  - 新增 `desktop/`（`nn_desktop.py`、`qr_minimal.py`、`peer_store.py`），在 Windows 与 Linux 上统一提供「本机被控」与「远控设备」管理界面，内置零外部依赖的纯 Python 二维码生成器（支持扫码配对）、多设备簿、局域网/中继 RTT 并发探测、独立无边框浏览器窗口（`--app=`）远控启动、单实例唤醒与 Windows Per-Monitor DPI V2 清晰渲染。
  - 新增安全加固的 Windows NSIS 安装包构建工程 `packaging/windows/`，版本号统一从仓库根目录 `VERSION` 读取。
- **Android 与 Web PWA 升级**：
  - Android 端（`versionName 1.1.0`）：扩展为多设备簿（自动向下兼容旧单设备配置迁移），支持前台温和检测剪贴板 `nn1:` 配对码、识别主机系统类型（Windows / Linux / OpenHarmony）、网络切换指数退避自动重连与可选性能 HUD。
  - Web PWA 端：支持直接粘贴 `nn1:` 配对码与本地多设备管理、通过 `#pair=` 一次性哈希导入后立即清理 URL、全面屏 `safe-area-inset-*` 安全区适配、主机系统徽标与新版 Service Worker 缓存策略。
- **自建中继与工程基建**：
  - 中继服务 `relay/relay_server.py` 新增免鉴权只读健康检查端点 `GET /nn/healthz`（返回 `{"ok": true, "host_connected": bool}`，不泄露主机元数据）与 `SIGINT`/`SIGTERM` 优雅停机连接清理。
  - 新增公网中继一键部署脚本 `scripts/install_relay.sh`。
  - 新增 `.gitattributes` 跨平台换行符规范、GitHub Actions CI（Ubuntu/Windows 双矩阵 Python/Node 单测、Shell 语法校验、Android Debug 构建）与 tag 触发的 Release 打包流水线，以及 Issue / PR 协作模板。
- 主机端 `/api/info` 新增 `os`、`platform_name` 与 `version` 字段，供控制端识别被控系统与版本。

### 安全（Security）
- **加固 `/pair` 配对页防跨域与 DNS Rebinding**：仅允许本机 `Host` 头（`127.0.0.1` / `localhost` / `[::1]`）访问，拒绝跨站 `Origin`/`Referer` 请求（返回 `403`），禁止向 `/pair` 返回 `Access-Control-Allow-Origin`，并附加 `Cache-Control: no-store` 与 `X-Frame-Options: DENY`；内嵌零外网请求的本地 SVG 二维码。
- **加固中继服务（`relay/relay_server.py`）安全与并发抗压**：拒绝 `/nn/api/` 路径穿越与超限 RPC 请求体（防踢断 `host_ws`），增加 WebSocket 分片数/控制帧上限并保持分片途中穿插 `ping` 不丢帧，校验 `Sec-WebSocket-Key` 合法性，HTTP 读取改用线性 `bytearray` 与总超时防 Slowloris，清洗响应头防 CRLF 注入，并限制并发连接/挂起 RPC 上限且隔离单条畸形 JSON。
- 加固主机端文件管理器的符号链接 / `realpath` 路径逃逸校验，以及 Web 端设备名/路径渲染的 HTML 转义防护。

### 修复（Fixed）
- 修复 Windows `scripts/start_host.ps1` 依赖安装失败后仍继续启动服务的问题（#10）：逐步骤校验退出码，并基于 `host/requirements.txt` SHA-256 哈希实现失败自动重试与成功跳过；新增 `-Background` / `-Desktop` / `-Stop` / `-Status` / `-Pair` 参数。
- 修复非 Windows 环境下导入 `host/` 模块报错及单测触碰真实用户桌面的问题（#12）。
- 修复 Web 端悬浮球多指触摸误触与 `touchcancel` 后拖动/点击状态残留的问题（#13），并新增 `tests/web_touch_floatball.test.mjs` 回归测试。
- 修复 Windows 卸载器潜在误删非程序文件、卸载用户数据时未切回当前用户目录以及只读安装目录下日志路径初始化问题。

## [1.0.1] - 2026-12-02

### 新增（Added）
- NNP2 控制通道新增每会话 AES-256-GCM 加密（`CTRL_ENC`），支持 `nnp2.require_secure_ctrl`（及 `NN_NNP2_REQUIRE_SECURE_CTRL=1`）禁止明文控制降级（#6）。
- 新增 OpenHarmony / 开鸿原生客户端 `ohos/`（#5），并在首帧解码确认后再锁定 UDP 线路以降低画面与输入排队（#7）。
- 明确控制消息格式与 `key` 消息键码约定（区分 Android 整数键码与 `"0x.."` Windows VK）。

### 安全与修复（Security & Fixed）
- 主机端连接中继支持 `relay.insecure_tls` 与 `relay.ca_file` 证书钉扎，令牌比对改用常量时间按字节比较，且 `ca_file` 异常不再阻断主机端本地启动（#2）。
- 中继端串行化 WebSocket 写锁、保留 HTTP Upgrade 粘包缓冲、主机断线时立即使挂起 RPC 失败、限制 WebSocket 帧与 HTTP 请求体上限，并脱敏未鉴权的 `/nn/relay-status`（#3）。
- 移除硬编码个人路径并对齐文件快捷入口与 `ALLOWED_ROOTS`（#1）；修复基础路径、键盘映射、Android 存储与中继边界问题（#4）。

## [1.0.0] - 2026-12-02

### 新增（Added）
- 首次开源发布：
  - `host/`：Windows 主机端（DXGI 桌面复制 + NVENC/x264 编码 + NNP2 UDP XOR-FEC/NACK/BWE + SendInput 键鼠注入 + 多显示器/隐私屏/输入法联动）。
  - `android/`：Android 客户端（MediaCodec 硬件解码、指针/触控双模式、虚拟鼠标、键盘、文件互传、Sunshine 备用引擎）。
  - `relay/`：纯 Python 标准库可选自建中继服务。
  - `web/`：由主机端或中继直接提供的浏览器 PWA 客户端。
  - 令牌与本地 HTTPS 证书于本机生成，通过 `nn1:` 配对码完成导入，默认仅局域网直连。
