# 参与贡献

欢迎提 issue 和 PR。

## 开发环境

- **主机端**：Windows 10/11，Python 3.11+。`scripts/start_host.ps1` 会创建 `.venv` 并安装依赖。改完代码直接重启 `host/server.py` 即可。
- **安卓端**：JDK 17 + Android SDK 35。在 `android/` 下运行 `gradlew assembleDebug`，或直接用 Android Studio 打开 `android/` 目录。
- **开鸿端**：DevEco Studio 与 OpenHarmony API 24 SDK。在 `ohos/` 下构建 HAP；详情见 [开鸿端构建与验证](ohos/README.md)。
- **中继**：只用 Python 标准库，见 [docs/relay.md](docs/relay.md)。

## 约定

- 提交前请确认没有把 `host/config.json`、`host/data/`、证书、签名文件放进提交（`.gitignore` 已经排除了这些）。
- 新增图标请用 Lucide（`scripts/icons/lucide2vd.py` 转换）或自己绘制，**不要使用来源不明或受版权保护的素材**，并在 `docs/ASSETS.md` 里登记来源。
- 改动 NNP2 / NNF2 / NNF3 协议时，检查主机端、安卓端、开鸿端和网页端的兼容性，并更新 [docs/architecture.md](docs/architecture.md)。
- 代码注释用中文或英文都可以，提交信息请写清楚改了什么、为什么改。

提交的代码将以 GPL-3.0 协议发布。
