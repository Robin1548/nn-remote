# nn 远程主机端启动脚本（Windows PowerShell）
#   首次运行：创建 .venv 并安装依赖，然后启动 host/server.py。
#   参数 -Background：用 pythonw 后台运行（无窗口），日志写到 host/data/agent.log。
param([switch]$Background)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$hostDir = Join-Path $repo 'host'
$venv = Join-Path $repo '.venv'

if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) {
    Write-Host '[nn] 创建虚拟环境 .venv ...'
    python -m venv $venv
    & (Join-Path $venv 'Scripts\python.exe') -m pip install --upgrade pip
    & (Join-Path $venv 'Scripts\python.exe') -m pip install -r (Join-Path $hostDir 'requirements.txt')
}

if ($Background) {
    Start-Process -FilePath (Join-Path $venv 'Scripts\pythonw.exe') -ArgumentList 'server.py' `
        -WorkingDirectory $hostDir -WindowStyle Hidden
    Write-Host '[nn] 已在后台启动。浏览器打开 http://127.0.0.1:48080/pair 查看配对码。'
} else {
    Push-Location $hostDir
    try { & (Join-Path $venv 'Scripts\python.exe') server.py } finally { Pop-Location }
}
