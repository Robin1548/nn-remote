# 参与贡献

欢迎提交 Issue 和 Pull Request。非 Windows 平台（Linux / macOS）同样可以直接开发并运行本项目绝大多数测试，不需要 Windows 环境即可参与主机抽象层、Linux 后端、桌面控制中心、Web PWA、中继、Android 与开鸿客户端的开发。

## 开发环境

- **主机端（Windows / Linux）**：Python 3.11+。
  - Windows：`.\scripts\start_host.ps1` 自动创建 `.venv` 并安装依赖；改完代码重启 `host/server.py` 即可。
  - Linux：`./scripts/start_host.sh` 自动准备 `.venv` 并检测 X11/Wayland 依赖，完整说明见 [docs/linux.md](docs/linux.md)。
- **桌面控制中心（Windows / Linux）**：运行 `python desktop/nn_desktop.py`（基于 Python 标准库 `tkinter`；系统托盘支持可选 `pystray` 与 `Pillow`）。
- **Web PWA**：静态文件位于 `web/`，由主机端或中继直接提供，修改后刷新浏览器即可验证（改动静态资源清单时同步更新 `web/sw.js` 缓存版本号）。
- **Android 端**：JDK 17 + Android SDK 35。可在 `android/` 下执行 Gradle 构建，或直接用 Android Studio 打开。
- **OpenHarmony 端**：DevEco Studio 与 OpenHarmony API 24 SDK，详见 [ohos/README.md](ohos/README.md)。
- **中继服务**：只使用 Python 3.10+ 标准库，无需安装第三方包，详见 [docs/relay.md](docs/relay.md)。

## 本地测试与检查

提交 PR 前请在本地运行对应范围的测试（GitHub Actions CI 会在 Ubuntu 与 Windows 双矩阵上自动执行以下检查）：

### 1. Python 单元测试（Windows / Linux 均适用）

```bash
# 全量 Python 单元测试（非 Windows 环境会自动跳过纯 Win32 DLL 与 PowerShell 专项用例）
python -m unittest discover -s tests -v

# 仅运行中继单元测试（纯标准库，无需安装 host/requirements.txt）
python -m unittest tests/test_relay_server.py -v
```

在 Windows 上如改动了 `scripts/start_host.ps1` 或 `desktop/`，也可定向运行：

```powershell
python -m unittest tests/test_start_host_ps1.py tests/test_desktop_qr_and_store.py -v
```

### 2. Node.js 单元测试（Windows / Linux 均适用，需 Node.js 24+）

```bash
# 开鸿协议与链路测试
node --test ohos/tests/client.test.mjs

# Web 悬浮球触摸手势回归测试
node --test tests/web_touch_floatball.test.mjs
```

### 3. Shell 脚本与空白字符检查（Linux / macOS / Git Bash）

```bash
# 校验全部 shell 脚本语法（须使用 LF 换行符，详见 .gitattributes）
bash -n scripts/*.sh packaging/linux/*.sh

# 检查空白与冲突标记
git diff --check
```

### 4. Android 构建校验

```bash
# Linux / macOS
cd android && ./gradlew assembleDebug

# Windows PowerShell
cd android; .\gradlew.bat assembleDebug
```

## 约定

- **换行符规范**：仓库通过 `.gitattributes` 统一管理换行符（`*.sh` 及源码/文档强制 `LF`，`*.ps1` / `*.bat` 强制 `CRLF`）。请勿把 CRLF 引入 `.sh` 脚本。
- **切勿提交敏感与构建文件**：提交前确认未包含 `host/config.json`、`host/data/`、证书、签名文件、`android/local.properties`、`.apk`、`.exe` 等（`.gitignore` 已排除）。
- **图标与素材**：新增图标请使用 Lucide（`scripts/icons/lucide2vd.py` 转换）或原创绘制，**不要使用来源不明或受版权保护的素材**，并在 `docs/ASSETS.md` 中登记来源。
- **协议兼容性**：改动 NNP2 / NNF2 / NNF3 协议或 `key` 键码约定时，请同步核对主机端（Windows / Linux）、Android、OpenHarmony 与 Web PWA 兼容性，并更新 [docs/architecture.md](docs/architecture.md)。
- 代码注释中英文均可，提交信息请简明说明改动原因与内容。

提交的代码将以 **GPL-3.0** 协议发布。
