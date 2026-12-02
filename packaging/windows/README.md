# Windows 安装包

这个目录生成 `nn-remote-setup-1.0.0.exe`：一个 NSIS 安装器，安装 nn 远程的 Windows 被控端。

## 安装后是什么样

```text
C:\Program Files\nn-remote\
  nn-remote.exe              # 配对窗口 + 托盘助手（独立 PyInstaller 目录）
  _internal\                 # 启动器运行时
  nn-host-server\
    nn-host-server.exe       # 被控端服务（独立 PyInstaller 目录）
    _internal\               # av / aiortc / numpy / uvicorn 等依赖
  web\                       # 网页控制台
  nn-remote.ico
  nn-remote.png
  Uninstall.exe
```

- 安装器请求管理员权限（写入 `Program Files` 和防火墙规则），主程序通过桌面/开始菜单快捷方式以当前用户启动。
- 默认勾选：桌面快捷方式、开机自动启动、Windows 防火墙规则（专用/域网络）。
- 启动器关闭窗口后缩到托盘；托盘菜单可以打开配对窗口、打开网页控制台、停止服务并退出。
- 配对码、令牌、证书和日志放在 `%LOCALAPPDATA%\nn-remote\`，不在安装目录，升级不会覆盖。
- 卸载器会停止进程、删除快捷方式/防火墙规则/注册表，并询问是否删除本地配对数据。

## 构建

需要：

- Windows 10/11 x64
- Python 3.11+（仓库 `.venv`）
- NSIS 3.x（`makensis` 在 PATH；`scoop install nsis`）
- 网络（首次安装 PyInstaller / pystray 依赖）

```powershell
# 在仓库根目录
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

产物：

```text
packaging\windows\dist\nn-remote-setup-1.0.0.exe
```

脚本会：

1. 检查/创建 `.venv`，安装 `host/requirements.txt`、PyInstaller、pystray（`-SkipDeps` 可跳过）。
2. 用 PyInstaller 构建 `nn-host-server.exe` 和 `nn-remote.exe`（`-SkipBuild` 可跳过）。
3. 组装 `dist\payload`。
4. 用 NSIS 编译安装器，并打印 SHA-256。

## 测试版安装包

安装器默认需要 UAC。做自动化验收时可以生成一个当前用户、免管理员的测试包：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -TestInstaller
```

它会输出 `dist\nn-remote-setup-1.0.0-test.exe`，安装到 `%LOCALAPPDATA%\Programs\nn-remote-test`，并跳过防火墙规则；卸载器和快捷方式逻辑与正式包一致。

## 说明

- 安装器没有代码签名证书；Windows SmartScreen 可能提示“未知发布者”。正式发布建议给两个 exe 和安装器签名。
- 没有内核驱动/Windows 服务；被控端在登录用户会话中运行，这样 DXGI 捕获和键鼠注入才能正常工作。
- 如果局域网无法连接，先确认网络配置为“专用网络”，并检查安装器是否成功添加 `nn-remote-host` 防火墙规则。
