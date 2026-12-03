# 第三方组件

nn 远程整体以 GPL-3.0 发布。以下第三方组件按各自协议使用。

## 随源码 / 安装包分发

| 组件 | 位置 | 协议 | 说明 |
|---|---|---|---|
| [Moonlight for Android](https://github.com/moonlight-stream/moonlight-android)（`com.limelight.*`） | `android/app/src/main/java/com/limelight/` | GPL-3.0 | Sunshine 备用引擎的协议栈 |
| [moonlight-common-c](https://github.com/moonlight-stream/moonlight-common-c)（`libmoonlight-core.so`） | `android/app/src/main/jniLibs/*/` | GPL-3.0 | 预编译的原生库，源码见上游仓库 |
| [EasyTier](https://github.com/EasyTier/EasyTier)（`libeasytier_node.so`） | `android/app/src/main/jniLibs/*/` | LGPL-3.0 | 预编译的 easytier-core，作为独立进程运行，用于可选的组网兜底 |
| [Lucide](https://lucide.dev) 图标 | `android/app/src/main/res/drawable/` | ISC | 已转换为 Android VectorDrawable，逐个列表见 [docs/ASSETS.md](docs/ASSETS.md) |

## 依赖（构建或运行时下载）

| 组件 | 协议 | 说明 |
|---|---|---|
| AndroidX AppCompat / ConstraintLayout / RecyclerView / Core、Material Components | Apache-2.0 | Android UI 组件 |
| OkHttp | Apache-2.0 | Android HTTP/WebSocket 客户端 |
| Bouncy Castle | MIT | Android 证书与加密支持 |
| JCodec | BSD-2-Clause | Android 媒体辅助 |
| JmDNS | Apache-2.0 | Android 局域网服务发现 |
| FastAPI、Pydantic、Uvicorn、python-multipart | MIT / BSD-3-Clause | 主机端 HTTP/WebSocket 服务 |
| websockets、aiohttp、NumPy、PyAV、aiortc、cryptography、mss、Pillow | BSD / Apache-2.0 / MIT-CMU（以各自仓库为准） | 主机端采集、编码、传输与加密 |
| FFmpeg（PyAV 内置） | LGPL-2.1+ | 音视频编解码底层库 |
| pystray（可选） | LGPL-3.0 | 桌面控制中心系统托盘图标支持 |
| PyInstaller、NSIS（仅 Windows 打包构建期） | GPL-2.0-or-later（含 bootloader 例外）/ zlib | 构建 Windows 可执行程序与安装包 |

## 素材说明

界面里的图标除 Lucide 外，均为本项目原创绘制（见 `scripts/icons/`）；桌面端二维码编码器（`desktop/qr_minimal.py`）与配对页 SVG 二维码均为本项目纯代码实现，无第三方二维码库依赖；键盘布局、虚拟按键方案由 `scripts/gen_keyboards.py` 生成。

本项目与网易 UU 远程、NVIDIA、Moonlight、Sunshine、EasyTier 没有任何关联；提到的商标归各自所有者所有。
