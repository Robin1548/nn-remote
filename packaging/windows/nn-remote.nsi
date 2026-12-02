Unicode true

!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"

!define APP_NAME "nn 远程"
!define APP_VERSION "1.0.0"
!define APP_PUBLISHER "nn-remote"
!define APP_EXE "nn-remote.exe"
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

Name "${APP_NAME}"
OutFile "${OUT_DIR}\nn-remote-setup-${APP_VERSION}${INSTALLER_SUFFIX}.exe"
InstallDir "${INSTALL_DIR}"
InstallDirRegKey ${INSTALL_REG_ROOT} "${APP_REG_KEY}" "InstallDir"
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

VIProductVersion "1.0.0.0"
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
!define MUI_FINISHPAGE_RUN_TEXT "运行 ${APP_NAME}"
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

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "nn 远程需要 64 位 Windows 10/11。"
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext ${SHELL_CONTEXT}
FunctionEnd

Function LaunchApp
  ; 安装器以管理员运行；通过已有 explorer shell 启动，避免把主程序也提权。
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\${APP_EXE}"'
FunctionEnd

Section "核心服务 (必需)" SecCore
  SectionIn RO

  ; 升级时先停掉旧进程；失败不影响安装。
  nsExec::ExecToLog 'taskkill /IM ${APP_EXE} /F'
  Pop $0
  nsExec::ExecToLog 'taskkill /IM nn-host-server.exe /F'
  Pop $0

  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD_DIR}\nn-remote\*"
  SetOutPath "$INSTDIR\nn-host-server"
  File /r "${PAYLOAD_DIR}\nn-host-server\*"
  SetOutPath "$INSTDIR\web"
  File /r "${PAYLOAD_DIR}\web\*"

  SetOutPath "$INSTDIR"
  File "${PAYLOAD_DIR}\assets\nn-remote.ico"
  File "${PAYLOAD_DIR}\assets\nn-remote.png"
  File "${PAYLOAD_DIR}\LICENSE"
  File "${PAYLOAD_DIR}\THIRD_PARTY_NOTICES.md"
  File "${PAYLOAD_DIR}\config.example.json"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\nn 远程"
  CreateShortcut "$SMPROGRAMS\nn 远程\nn 远程.lnk" "$INSTDIR\${APP_EXE}"
  CreateShortcut "$SMPROGRAMS\nn 远程\卸载 nn 远程.lnk" "$INSTDIR\Uninstall.exe"

  ; 不管本次是否勾选开机启动，先清掉旧值；勾选时由下面的 Section 重写。
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote"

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
  CreateShortcut "$DESKTOP\nn 远程.lnk" "$INSTDIR\${APP_EXE}"
SectionEnd

Section "开机自动启动" SecAutostart
  ; 先清掉本次安装可能留下的旧值，再按选择写入。
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote" '"$INSTDIR\${APP_EXE}" --startup'
SectionEnd

Section "Windows 防火墙规则" SecFirewall
!ifdef TEST_PER_USER
  DetailPrint "TEST_PER_USER: skipping firewall rule"
!else
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="${FIREWALL_RULE}"'
  Pop $0
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="${FIREWALL_RULE}" dir=in action=allow program="$INSTDIR\nn-host-server\nn-host-server.exe" enable=yes profile=private,domain'
  Pop $0
!endif
SectionEnd

LangString DESC_SecCore ${LANG_SIMPCHINESE} "nn 远程主程序、被控服务、网页控制台和卸载器。"
LangString DESC_SecDesktop ${LANG_SIMPCHINESE} "在桌面创建 nn 远程快捷方式。"
LangString DESC_SecAutostart ${LANG_SIMPCHINESE} "登录 Windows 后自动启动被控端，关闭窗口后仍可在托盘运行。"
LangString DESC_SecFirewall ${LANG_SIMPCHINESE} "放行 nn 远程被控服务的入站连接（专用/域网络）。"

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} $(DESC_SecCore)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_SecDesktop)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAutostart} $(DESC_SecAutostart)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecFirewall} $(DESC_SecFirewall)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  nsExec::ExecToLog 'taskkill /IM ${APP_EXE} /F'
  Pop $0
  nsExec::ExecToLog 'taskkill /IM nn-host-server.exe /F'
  Pop $0
!ifndef TEST_PER_USER
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="${FIREWALL_RULE}"'
  Pop $0
!endif

  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "nn-remote"
  DeleteRegKey ${INSTALL_REG_ROOT} "${UNINST_KEY}"
  DeleteRegKey ${INSTALL_REG_ROOT} "${APP_REG_KEY}"

  SetShellVarContext ${SHELL_CONTEXT}
  Delete "$DESKTOP\nn 远程.lnk"
  RMDir /r "$SMPROGRAMS\nn 远程"

  IfSilent skip_data_prompt
    MessageBox MB_YESNO|MB_ICONQUESTION "是否同时删除本机的配对令牌、日志和本地配置？" IDNO skip_data_prompt
    RMDir /r "$LOCALAPPDATA\nn-remote"
  skip_data_prompt:

  RMDir /r "$INSTDIR"
SectionEnd
