# Windows 安装包构建工程

本目录用于将 **nn 远程跨平台桌面控制中心**（`desktop/nn_desktop.py`）与 **Windows 被控端服务**（`host/server.py`）打包为单一 64 位 NSIS 安装程序 `nn-remote-setup-<VERSION>.exe`。

## 核心工程特性

- **单一版本事实源**：`build.ps1` 自动读取仓库根目录 `VERSION`，通过 `version_info.txt.in` 分别为 `nn-remote.exe` 与 `nn-host-server.exe` 生成独立 PE 版本资源，并通过 `/DAPP_VERSION` 与 `/DVI_VERSION` 注入 `nn-remote.nsi`。
- **显式双 PyInstaller Spec**：
  - `nn-remote-host.spec`：打包 `host/server.py` 为 `host/nn-host-server.exe`，显式补全 `uvicorn`、`fastapi`、`aiortc`、`av` 动态库、`websockets`、`aiohttp`、`cryptography`、`mss` 等隐藏依赖。
  - `nn-remote-desktop.spec`：打包 `desktop/nn_desktop.py` 为 `nn-remote.exe`（窗口态无控制台），包含零依赖二维码引擎、多设备簿及可选托盘 `pystray` / `Pillow`。
- **安全安装与安全卸载（严禁误删用户目录）**：
  - `.onVerifyInstDir` 禁止直接安装到盘符根目录、`Program Files`、`Windows`、`LocalAppData` 等公共父目录。
  - 卸载器禁用 `RMDir /r "$INSTDIR"`，仅显式清理安装包部署的 `host/`、`web/`、`desktop/`、`_internal/` 与受控文件，最后执行非递归 `RMDir "$INSTDIR"`。
  - 安装与卸载均显式启用 64 位注册表视图 `SetRegView 64`。
  - 卸载询问清理令牌与日志时，强制切回 `SetShellVarContext current`，确保精准删除当前登录用户的 `%LOCALAPPDATA%\nn-remote\`。
  - 正式管理员安装不在 UAC 上下文误写管理员 `HKCU` 开机自启，而是通过降权拉起的桌面控制中心在当前登录用户态读写 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`。

## 安装目录布局

```text
C:\Program Files\nn-remote\
  nn-remote.exe              # 桌面控制中心（被控端管理 + 多设备远控端 + 托盘）
  _internal\                 # 桌面端运行时
  host\
    nn-host-server.exe       # 被控端服务
    _internal\               # av / aiortc / numpy / uvicorn / cryptography 等依赖
  web\                       # 网页控制台
  desktop\                   # 桌面端包标识
  VERSION
  LICENSE
  THIRD_PARTY_NOTICES.md
  config.example.json
  nn-remote.ico
  nn-remote.png
  Uninstall.exe
```

所有运行期数据（`agent_token.txt`、TLS 证书、`config.json`、`peers.json`、日志）均保存在当前用户目录 `%LOCALAPPDATA%\nn-remote\`，与只读安装目录彻底隔离。

## 构建命令

环境要求：Windows 10/11 x64、Python 3.11+、NSIS 3.x（`makensis` 在 PATH）。

```powershell
# 正式管理员安装包
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1

# 免管理员当前用户测试包（输出 nn-remote-setup-<VERSION>-test.exe）
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -TestInstaller
```
