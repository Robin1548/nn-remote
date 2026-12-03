# nn 远程 Windows 安装包构建脚本（PowerShell 5.1 / 7+）
# 用法：
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -TestInstaller
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -SkipDeps -SkipBuild
[CmdletBinding()]
param(
    [switch]$SkipDeps,
    [switch]$SkipBuild,
    [switch]$TestInstaller,
    [string]$PythonExe = ''
)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {
}

$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$VersionFile = Join-Path $Repo 'VERSION'
$Venv = Join-Path $Repo '.venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Dist = Join-Path $PSScriptRoot 'dist'
$Build = Join-Path $PSScriptRoot 'build'
$Payload = Join-Path $Dist 'payload'
$Assets = Join-Path $PSScriptRoot 'assets'
$VersionTemplate = Join-Path $PSScriptRoot 'version_info.txt.in'

function Invoke-BuildStep {
    param(
        [string]$Name,
        [string]$Executable,
        [string[]]$Arguments
    )
    $global:LASTEXITCODE = 0
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $ok = $false
    $code = 0
    try {
        & $Executable @Arguments
        $ok = $?
        $code = $LASTEXITCODE
    } catch {
        $ErrorActionPreference = $prevPref
        throw "[build] $Name 执行异常：$($_.Exception.Message)"
    }
    $ErrorActionPreference = $prevPref
    if ((-not $ok) -or ($null -ne $code -and $code -ne 0)) {
        $rc = if ($null -ne $code -and $code -ne 0) { [int]$code } else { 1 }
        throw "[build] $Name 失败（退出码 $rc）"
    }
}

function Read-RepoVersion {
    if (-not (Test-Path -LiteralPath $VersionFile)) {
        throw "[build] 找不到仓库根目录 VERSION 文件：$VersionFile"
    }
    $ver = (Get-Content -LiteralPath $VersionFile -Raw -Encoding UTF8).Trim()
    if ($ver -notmatch '^(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?$') {
        throw "[build] VERSION 格式无效：$ver（期望如 1.1.0）"
    }
    $major = [int]$Matches[1]
    $minor = [int]$Matches[2]
    $patch = [int]$Matches[3]
    $buildNum = if ($Matches[4]) { [int]$Matches[4] } else { 0 }
    return @{
        Text  = "$major.$minor.$patch"
        Quad  = "$major.$minor.$patch.$buildNum"
        Major = $major
        Minor = $minor
        Patch = $patch
        Build = $buildNum
    }
}

function Render-VersionInfo {
    param(
        [hashtable]$Ver,
        [string]$Desc,
        [string]$InternalName,
        [string]$OrigFilename,
        [string]$OutPath
    )
    if (-not (Test-Path -LiteralPath $VersionTemplate)) {
        throw "[build] 找不到版本资源模板：$VersionTemplate"
    }
    $tpl = Get-Content -LiteralPath $VersionTemplate -Raw -Encoding UTF8
    $rendered = $tpl `
        -replace '__VER_MAJOR__', $Ver.Major `
        -replace '__VER_MINOR__', $Ver.Minor `
        -replace '__VER_PATCH__', $Ver.Patch `
        -replace '__VER_BUILD__', $Ver.Build `
        -replace '__VERSION_QUAD__', $Ver.Quad `
        -replace '__VERSION_STR__', $Ver.Text `
        -replace '__FILE_DESC__', $Desc `
        -replace '__INTERNAL_NAME__', $InternalName `
        -replace '__ORIG_FILENAME__', $OrigFilename
    $outDir = Split-Path -Parent $OutPath
    if (-not (Test-Path -LiteralPath $outDir)) {
        New-Item -ItemType Directory -Force -Path $outDir | Out-Null
    }
    [System.IO.File]::WriteAllText($OutPath, $rendered, [System.Text.UTF8Encoding]::new($false))
}

function Ensure-IconAssets {
    param([string]$PyExe)
    $ico = Join-Path $Assets 'nn-remote.ico'
    $png = Join-Path $Assets 'nn-remote.png'
    if ((Test-Path -LiteralPath $ico) -and (Test-Path -LiteralPath $png)) {
        return
    }
    $srcPng = Join-Path $Repo 'web\assets\icons\icon-512.png'
    if (-not (Test-Path -LiteralPath $srcPng)) {
        throw "[build] 缺少图标资源且未找到源图：$srcPng"
    }
    Write-Host '[build] 正在从 web/assets/icons/icon-512.png 自动生成 Windows 多尺寸图标...'
    New-Item -ItemType Directory -Force -Path $Assets | Out-Null
    $pyCode = @"
from PIL import Image
img = Image.open(r'$srcPng').convert('RGBA')
img.resize((256, 256), Image.Resampling.LANCZOS).save(r'$png', format='PNG')
img.save(r'$ico', format='ICO', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
"@
    Invoke-BuildStep -Name '生成图标资产' -Executable $PyExe -Arguments @('-c', $pyCode)
}

$Ver = Read-RepoVersion
Write-Host "[build] nn 远程 Windows 安装包构建 · 版本 $($Ver.Text) ($($Ver.Quad))"

if (-not (Test-Path -LiteralPath $Python)) {
    $basePy = if ($PythonExe) { $PythonExe } elseif ($env:NN_PYTHON) { $env:NN_PYTHON } else { 'python' }
    Write-Host "[build] 正在创建虚拟环境 .venv ($basePy) ..."
    Invoke-BuildStep -Name '创建 .venv' -Executable $basePy -Arguments @('-m', 'venv', $Venv)
    Invoke-BuildStep -Name '初始化 pip (ensurepip)' -Executable $Python -Arguments @('-m', 'ensurepip', '--upgrade')
}

if (-not $SkipDeps) {
    Write-Host '[build] 正在安装主机端与打包依赖...'
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        Invoke-BuildStep -Name 'uv 安装依赖' -Executable $uv.Source -Arguments @(
            'pip', 'install', '--python', $Python,
            '-r', (Join-Path $Repo 'host\requirements.txt'),
            'pyinstaller', 'pystray'
        )
    } else {
        Invoke-BuildStep -Name '升级 pip' -Executable $Python -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip')
        Invoke-BuildStep -Name 'pip 安装依赖' -Executable $Python -Arguments @(
            '-m', 'pip', 'install',
            '-r', (Join-Path $Repo 'host\requirements.txt'),
            'pyinstaller', 'pystray'
        )
    }
}

Ensure-IconAssets -PyExe $Python

$HostVerFile = Join-Path $Build 'version_info_host.txt'
$DesktopVerFile = Join-Path $Build 'version_info_desktop.txt'

if (-not $SkipBuild) {
    Write-Host '[build] 清理旧构建输出...'
    Remove-Item -Recurse -Force $Build, $Dist -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $Build, $Dist, $Payload | Out-Null

    # 分别为 host 与 desktop 生成独立 exe 版本资源，避免 OriginalFilename 错标
    Render-VersionInfo -Ver $Ver -Desc 'nn Remote Host Service' -InternalName 'nn-host-server' -OrigFilename 'nn-host-server.exe' -OutPath $HostVerFile
    Render-VersionInfo -Ver $Ver -Desc 'nn Remote Desktop Center' -InternalName 'nn-remote' -OrigFilename 'nn-remote.exe' -OutPath $DesktopVerFile

    $env:NN_VERSION_FILE_HOST = $HostVerFile
    $env:NN_VERSION_FILE_DESKTOP = $DesktopVerFile

    Write-Host '[build] 使用 nn-remote-host.spec 构建 nn-host-server.exe ...'
    Invoke-BuildStep -Name 'PyInstaller 构建 host' -Executable $Python -Arguments @(
        '-m', 'PyInstaller', '--noconfirm', '--clean',
        '--distpath', $Dist, '--workpath', (Join-Path $Build 'host'),
        (Join-Path $PSScriptRoot 'nn-remote-host.spec')
    )

    Write-Host '[build] 使用 nn-remote-desktop.spec 构建 nn-remote.exe ...'
    Invoke-BuildStep -Name 'PyInstaller 构建 desktop' -Executable $Python -Arguments @(
        '-m', 'PyInstaller', '--noconfirm', '--clean',
        '--distpath', $Dist, '--workpath', (Join-Path $Build 'desktop'),
        (Join-Path $PSScriptRoot 'nn-remote-desktop.spec')
    )
}

Write-Host '[build] 正在组装 NSIS payload 目录...'
Remove-Item -Recurse -Force $Payload -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Payload | Out-Null

Copy-Item -Recurse (Join-Path $Dist 'nn-remote') (Join-Path $Payload 'nn-remote')
Copy-Item -Recurse (Join-Path $Dist 'nn-host-server') (Join-Path $Payload 'host')
Copy-Item -Recurse (Join-Path $Repo 'web') (Join-Path $Payload 'web')

New-Item -ItemType Directory -Force -Path (Join-Path $Payload 'desktop') | Out-Null
Copy-Item (Join-Path $Repo 'desktop\__init__.py') (Join-Path $Payload 'desktop\__init__.py')

New-Item -ItemType Directory -Force -Path (Join-Path $Payload 'assets') | Out-Null
Copy-Item (Join-Path $Assets 'nn-remote.ico') (Join-Path $Payload 'assets\nn-remote.ico')
Copy-Item (Join-Path $Assets 'nn-remote.png') (Join-Path $Payload 'assets\nn-remote.png')
Copy-Item $VersionFile (Join-Path $Payload 'VERSION')
Copy-Item (Join-Path $Repo 'LICENSE') (Join-Path $Payload 'LICENSE')
Copy-Item (Join-Path $Repo 'THIRD_PARTY_NOTICES.md') (Join-Path $Payload 'THIRD_PARTY_NOTICES.md')
Copy-Item (Join-Path $Repo 'host\config.example.json') (Join-Path $Payload 'config.example.json')

$Makensis = Get-Command makensis -ErrorAction SilentlyContinue
if (-not $Makensis) {
    throw '[build] 未找到 makensis，请先安装 NSIS 3.x 并将其加入 PATH（例如 scoop install nsis）'
}

Write-Host '[build] 正在编译 NSIS 安装程序...'
$NsisArgs = @(
    '/V2',
    "/DPAYLOAD_DIR=$Payload",
    "/DOUT_DIR=$Dist",
    "/DAPP_VERSION=$($Ver.Text)",
    "/DVI_VERSION=$($Ver.Quad)"
)
if ($TestInstaller) {
    $NsisArgs += '/DTEST_PER_USER'
}
$NsisArgs += (Join-Path $PSScriptRoot 'nn-remote.nsi')
Invoke-BuildStep -Name 'NSIS 编译安装程序' -Executable $Makensis.Source -Arguments $NsisArgs

$Suffix = if ($TestInstaller) { '-test' } else { '' }
$InstallerName = "nn-remote-setup-$($Ver.Text)$Suffix.exe"
$Installer = Join-Path $Dist $InstallerName
if (-not (Test-Path -LiteralPath $Installer)) {
    throw "[build] 未生成预期的安装程序：$Installer"
}
$Hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Installer).Hash
Write-Host ''
Write-Host '[build] 构建完成'
Write-Host ("  version  : {0}" -f $Ver.Text)
Write-Host ("  installer: {0}" -f $Installer)
Write-Host ("  size     : {0:N1} MB" -f ((Get-Item -LiteralPath $Installer).Length / 1MB))
Write-Host ("  sha256   : {0}" -f $Hash)
