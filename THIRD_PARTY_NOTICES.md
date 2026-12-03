# 第三方组件

nn 远程整体以 GPL-3.0 发布。以下第三方组件按各自协议使用。

## 随源码 / 安装包分发

| 组件 | 位置 | 协议 | 说明 |
|---|---|---|---|
| [Moonlight for Android](https://github.com/moonlight-stream/moonlight-android)（`com.limelight.*`） | `android/app/src/main/java/com/limelight/` | GPL-3.0 | Sunshine 备用引擎的协议栈 |
| [moonlight-common-c](https://github.com/moonlight-stream/moonlight-common-c)（`libmoonlight-core.so`） | `android/app/src/main/jniLibs/*/` | GPL-3.0 | 预编译的原生库，源码见上游仓库 |
| [EasyTier](https://github.com/EasyTier/EasyTier)（`libeasytier_node.so`） | `android/app/src/main/jniLibs/*/` | LGPL-3.0 | 预编译的 easytier-core，作为独立进程运行，用于可选的组网兜底 |
| [Lucide](https://lucide.dev) 图标 | `android/app/src/main/res/drawable/` | ISC | 已转换为 Android VectorDrawable，逐个列表见 [docs/ASSETS.md](docs/ASSETS.md) |
| [LibVNCClient](https://github.com/LibVNC/libvncserver/tree/8c71f093189b3eba77529240140bcb72eb1481ed) | 开鸿 HAP（`libnn_decoder.so`） | GPL-2.0-or-later | 固定提交 `8c71f093189b3eba77529240140bcb72eb1481ed`，连接本机 VNC；[许可证](https://github.com/LibVNC/libvncserver/blob/8c71f093189b3eba77529240140bcb72eb1481ed/COPYING) |
| [cpp-httplib](https://github.com/yhirose/cpp-httplib/tree/v0.69.0) | 开鸿 HAP（`libnn_decoder.so`） | MIT | 固定版本 `v0.69.0`，提供 HTTP 和 WebSocket；[许可证](https://github.com/yhirose/cpp-httplib/blob/v0.69.0/LICENSE) |
| [nlohmann/json](https://github.com/nlohmann/json/tree/v3.12.0) | 开鸿 HAP（`libnn_decoder.so`） | MIT | 固定版本 `v3.12.0`，解析控制消息；[许可证](https://github.com/nlohmann/json/blob/v3.12.0/LICENSE.MIT) |

## 依赖（构建或运行时下载）

| 组件 | 协议 |
|---|---|
| AndroidX AppCompat / ConstraintLayout / RecyclerView / Core、Material Components | Apache-2.0 |
| OkHttp | Apache-2.0 |
| Bouncy Castle | MIT |
| JCodec | BSD-2-Clause |
| JmDNS | Apache-2.0 |
| FastAPI、Pydantic、Uvicorn、python-multipart | MIT / BSD-3-Clause |
| websockets、aiohttp、NumPy、PyAV、aiortc、cryptography、mss、Pillow | BSD / Apache-2.0 / MIT-CMU（各自仓库为准） |
| FFmpeg（PyAV 内置） | LGPL-2.1+ |

## 素材说明

界面里的图标除 Lucide 外，均为本项目原创绘制（见 `scripts/icons/`）；键盘布局、虚拟按键方案由 `scripts/gen_keyboards.py` 生成。

本项目与网易 UU 远程、NVIDIA、Moonlight、Sunshine、EasyTier 没有任何关联；提到的商标归各自所有者所有。
