; nn 远程 Windows 安全安装包脚本 (NSIS 3.x)
; 安全设计要点：
;   1. 版本号由 build.ps1 从仓库根目录 VERSION 通过 /DAPP_VERSION 与 /DVI_VERSION 统一注入；
;   2. 严禁递归删除安装根目录：仅显式删除安装包自身部署的受控子目录与文件，最后执行非递归 RMDir "$INSTDIR"；
;   3. .onVerifyInstDir 拦截盘符根目录、Program Files / Windows / LocalAppData 本身等危险路径；
;   4. 安装器 .onInit 与卸载器 un.onInit 均显式设置 SetRegView 64，彻底杜绝 WOW6432Node 残留；
;   5. 卸载删除令牌与日志前强制切回 SetShellVarContext current，真正清理当前登录用户 %LOCALAPPDATA%\nn-remote；
;   6. 正式管理员安装绝不向管理员账户 HKCU 误写开机自启，而是写入 DefaultAutostart 交由桌面端在当前用户态管理。

Unicode true

!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"
!include "StrFunc.nsh"

!ifndef APP_VERSION
  !define APP_VERSION "1.1.0"
!endif
!ifndef VI_VERSION
  !define VI_VERSION "1.1.0.0"
!endif

!define APP_NAME "nn 远程"
!define APP_PUBLISHER "nn-remote"
!define APP_EXE "nn-remote.exe"
!define HOST_EXE "nn-host-server.exe"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\nn-remote"
!define APP_REG_KEY "Software\nn-remote"
!define FIREWALL_RULE "nn-remote-host"

!ifndef PAYLOAD_DIR
  !define PAYLOAD_DIR "dist\payload"
!endif
!ifndef OUT_DIR
  !define OUT_DIR "dist"
!endif

!define ASSETS "${__FILEDIR__}\assets"

!ifdef TEST_PER_USER
  !define INSTALL_REG_ROOT HKCU
  !define SHELL_CONTEXT current
  !define INSTALL_DIR "$LOCALAPPDATA\Programs\nn-remote-test"
  !define INSTALLER_SUFFIX "-test"
!else
  !define INSTALL_REG_ROOT HKLM
  !define SHELL_CONTEXT all
  !define INSTALL_DIR "$PROGRAMFILES64\nn-remote"
  !define INSTALLER_SUFFIX ""
!endif

Name "${APP_NAME} ${APP_VERSION}"
OutFile "${OUT_DIR}\nn-remote-setup-${APP_VERSION}${INSTALLER_SUFFIX}.exe"
InstallDir "${INSTALL_DIR}"
!ifdef TEST_PER_USER
  RequestExecutionLevel user
!else
  RequestExecutionLevel admin
!endif
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "${APP_NAME} ${APP_VERSION}"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VI_VERSION}"
VIAddVersionKey /LANG=2052 "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=2052 "FileDescription" "${APP_NAME} 安装程序"
VIAddVersionKey /LANG=2052 "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=2052 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=2052 "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey /LANG=2052 "LegalCopyright" "GPL-3.0"

!define MUI_ABORTWARNING
!define MUI_ICON "${ASSETS}\nn-remote.ico"
!define MUI_UNICON "${ASSETS}\nn-remote.ico"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "运行 ${APP_NAME} 控制中心"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${__FILEDIR__}\..\..\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "SimpChinese"

; ---------------------------------------------------------------------------
; 安装器初始化与安全安装目录校验
; ---------------------------------------------------------------------------

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "nn 远程需要 64 位 Windows 10/11。"
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext ${SHELL_CONTEXT}

  ; InstallDirRegKey 在 .onInit 前以 32 位视图读取，此处手动用 64 位视图回读已有安装路径（未传 /D= 时）
  ${If} "$INSTDIR" == "${INSTALL_DIR}"
    ReadRegStr $0 ${INSTALL_REG_ROOT} "${APP_REG_KEY}" "InstallDir"
    ${If} "$0" != ""
      StrCpy $INSTDIR "$0"
    ${EndIf}
  ${EndIf}
FunctionEnd

Function .onVerifyInstDir
  ; 拒绝空路径与盘符根目录（如 C:\ / D:\）
  StrLen $0 "$INSTDIR"
  ${If} $0 <= 3
    Abort
  ${EndIf}

  ; 拒绝直接安装到系统公共目录本身（必须使用独立子目录，例如 C:\Program Files\nn-remote）
  ${If} "$INSTDIR" == "$WINDIR"
  ${OrIf} "$INSTDIR" == "$SYSDIR"
  ${OrIf} "$INSTDIR" == "$PROGRAMFILES"
  ${OrIf} "$INSTDIR" == "$PROGRAMFILES64"
  ${OrIf} "$INSTDIR" == "$COMMONFILES"
  ${OrIf} "$INSTDIR" == "$COMMONFILES64"
  ${OrIf} "$INSTDIR" == "$LOCALAPPDATA"
  ${OrIf} "$INSTDIR" == "$APPDATA"
  ${OrIf} "$INSTDIR" == "$PROFILE"
  ${OrIf} "$INSTDIR" == "$DESKTOP"
  ${OrIf} "$INSTDIR" == "$DOCUMENTS"
    Abort
  ${EndIf}
FunctionEnd

Function LaunchApp
  ; 安装器以管理员运行；通过已有 explorer shell 降权拉起主程序，避免把管理员令牌继承给桌面端
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\${APP_EXE}"'
FunctionEnd

; ---------------------------------------------------------------------------
; 安装组件
; ---------------------------------------------------------------------------

Section "核心服务与控制中心 (必需)" SecCore
  SectionIn RO

  ; 升级覆盖前先强制结束旧进程树，并等待句柄释放
  nsExec::ExecToLog 'taskkill /IM ${APP_EXE} /T /F'
  Pop $0
  nsExec::ExecToLog 'taskkill /IM ${HOST_EXE} /T /F'
  Pop $0
  Sleep 500

  ; 覆盖升级前先清理受控子目录内的旧版 DLL / 静态文件（绝不递归删除 $INSTDIR 本身）
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\host"
  RMDir /r "$INSTDIR\nn-host-server"
  RMDir /r "$INSTDIR\web"
  RMDir /r "$INSTDIR\desktop"

  ; 升级时先清旧防火墙规则；仅当用户勾选 SecFirewall 时再按新路径重建
!ifndef TEST_PER_USER
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="${FIREWALL_RULE}"'
  Pop $0
!endif

  ; 部署桌面控制中心主程序（$INSTDIR\nn-remote.exe + $INSTDIR\_internal\）
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD_DIR}\nn-remote\*"

  ; 部署被控端服务（$INSTDIR\host\nn-host-server.exe + $INSTDIR\host\_internal\）
  SetOutPath "$INSTDIR\host"
  File /r "${PAYLOAD_DIR}\host\*"

  ; 部署网页控制台（$INSTDIR\web\）
  SetOutPath "$INSTDIR\web"
  File /r "${PAYLOAD_DIR}\web\*"

  ; 部署桌面端资源清单（$INSTDIR\desktop\）
  SetOutPath "$INSTDIR\desktop"
  File /r "${PAYLOAD_DIR}\desktop\*"

  ; 部署根级只读元数据与图标文件
  SetOutPath "$INSTDIR"
  File "${PAYLOAD_DIR}\assets\nn-remote.ico"
  File "${PAYLOAD_DIR}\assets\nn-remote.png"
  File "${PAYLOAD_DIR}\VERSION"
  File "${PAYLOAD_DIR}\LICENSE"
  File "${PAYLOAD_DIR}\THIRD_PARTY_NOTICES.md"
  File "${PAYLOAD_DIR}\config.example.json"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  SetShellVarContext ${SHELL_CONTEXT}
  CreateDirectory "$SMPROGRAMS\nn 远程"
  CreateShortcut "$SMPROGRAMS\nn 远程\nn 远程.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\nn-remote.ico"
  CreateShortcut "$SMPROGRAMS\nn 远程\卸载 nn 远程.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\nn-remote.ico"

  ; 默认关闭安装期自启偏好；勾选 SecAutostart 时再置为 1
  WriteRegDWORD ${INSTALL_REG_ROOT} "${APP_REG_KEY}" "DefaultAutostart" 0
!ifdef TEST_PER_USER
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote"
!endif

  WriteRegStr ${INSTALL_REG_ROOT} "${APP_REG_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr ${INSTALL_REG_ROOT} "${APP_REG_KEY}" "Version" "${APP_VERSION}"
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${APP_EXE}"
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr ${INSTALL_REG_ROOT} "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD ${INSTALL_REG_ROOT} "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD ${INSTALL_REG_ROOT} "${UNINST_KEY}" "NoRepair" 1
SectionEnd

Section "桌面快捷方式" SecDesktop
  SetShellVarContext ${SHELL_CONTEXT}
  CreateShortcut "$DESKTOP\nn 远程.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\nn-remote.ico"
SectionEnd

Section "开机自动启动（当前登录用户）" SecAutostart
  ; 避免 UAC 管理员上下文误写管理员账户 HKCU：
  ; 正式包将 DefaultAutostart=1 写入 HKLM，由桌面控制中心首次在当前登录用户态降权启动时同步写入当前用户 HKCU\...\Run；
  ; 免管理员 TEST_PER_USER 包本身即运行在当前用户态，可直接写当前用户 HKCU。
  WriteRegDWORD ${INSTALL_REG_ROOT} "${APP_REG_KEY}" "DefaultAutostart" 1
!ifdef TEST_PER_USER
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote" '"$INSTDIR\${APP_EXE}" --startup'
!endif
SectionEnd

Section "Windows 防火墙规则" SecFirewall
!ifdef TEST_PER_USER
  DetailPrint "TEST_PER_USER: skipping firewall rule"
!else
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="${FIREWALL_RULE}" dir=in action=allow program="$INSTDIR\host\${HOST_EXE}" enable=yes profile=private,domain'
  Pop $0
!endif
SectionEnd

LangString DESC_SecCore ${LANG_SIMPCHINESE} "nn 远程桌面控制中心、被控服务、网页控制台与安全卸载器。"
LangString DESC_SecDesktop ${LANG_SIMPCHINESE} "在桌面创建 nn 远程快捷方式。"
LangString DESC_SecAutostart ${LANG_SIMPCHINESE} "登录当前 Windows 账户后自动启动控制中心与被控服务（由桌面端用户态管理，可随时开关）。"
LangString DESC_SecFirewall ${LANG_SIMPCHINESE} "放行 nn 远程被控服务在专用网络与域网络中的入站连接。"

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} $(DESC_SecCore)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_SecDesktop)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAutostart} $(DESC_SecAutostart)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecFirewall} $(DESC_SecFirewall)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; ---------------------------------------------------------------------------
; 卸载器初始化与安全卸载（严禁递归删除整个安装根目录）
; ---------------------------------------------------------------------------

Function un.onInit
  SetRegView 64
  SetShellVarContext ${SHELL_CONTEXT}
FunctionEnd

Section "Uninstall"
  ; 1. 停止进程树并等待文件句柄释放
  nsExec::ExecToLog 'taskkill /IM ${APP_EXE} /T /F'
  Pop $0
  nsExec::ExecToLog 'taskkill /IM ${HOST_EXE} /T /F'
  Pop $0
  Sleep 500

  ; 2. 清理防火墙规则
!ifndef TEST_PER_USER
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="${FIREWALL_RULE}"'
  Pop $0
!endif

  ; 3. 清理开机自启项（同时清理当前用户态 HKCU 与 HKLM 防止残留）与 64 位注册表卸载信息
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote"
  DeleteRegValue HKLM "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote"
  DeleteRegKey ${INSTALL_REG_ROOT} "${UNINST_KEY}"
  DeleteRegKey ${INSTALL_REG_ROOT} "${APP_REG_KEY}"

  ; 4. 清理快捷方式（与安装上下文一致）
  SetShellVarContext ${SHELL_CONTEXT}
  Delete "$DESKTOP\nn 远程.lnk"
  Delete "$SMPROGRAMS\nn 远程\nn 远程.lnk"
  Delete "$SMPROGRAMS\nn 远程\卸载 nn 远程.lnk"
  RMDir "$SMPROGRAMS\nn 远程"

  ; 5. 删除当前用户令牌、设备簿、本地配置和日志前，必须显式切回 SetShellVarContext current！
  ;    否则在 all 上下文下 $LOCALAPPDATA 会错指向 C:\ProgramData 导致 %LOCALAPPDATA%\nn-remote 漏删！
  IfSilent skip_data_prompt
    MessageBox MB_YESNO|MB_ICONQUESTION "是否同时删除当前用户的配对令牌、设备簿、日志和本地配置？" IDNO skip_data_prompt
    SetShellVarContext current
    RMDir /r "$LOCALAPPDATA\nn-remote"
  skip_data_prompt:

  ; 6. 仅显式删除安装包部署的受控子目录与文件，严禁递归删除 $INSTDIR 本身
  RMDir /r "$INSTDIR\host"
  RMDir /r "$INSTDIR\nn-host-server"
  RMDir /r "$INSTDIR\web"
  RMDir /r "$INSTDIR\desktop"
  RMDir /r "$INSTDIR\_internal"

  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\nn-remote.ico"
  Delete "$INSTDIR\nn-remote.png"
  Delete "$INSTDIR\VERSION"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.md"
  Delete "$INSTDIR\config.example.json"
  Delete "$INSTDIR\Uninstall.exe"

  ; 仅在目录已空时移除安装目录，保护用户误选目录中的非 nn-remote 文件
  RMDir "$INSTDIR"
SectionEnd
