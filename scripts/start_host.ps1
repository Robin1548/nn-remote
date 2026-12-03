# nn 远程主机端启动脚本（Windows PowerShell）
#   首次运行：创建 .venv 并安装依赖，然后启动 host/server.py。
#   参数 -Background：用 pythonw 后台运行（无窗口），日志写到 host/data/agent.log。
param([switch]$Background)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$hostDir = Join-Path $repo 'host'
$venv = Join-Path $repo '.venv'

$venvPython = Join-Path $venv 'Scripts\python.exe'
$depsReady = Join-Path $venv '.nn-host-deps-ready'
$requirements = Join-Path $hostDir 'requirements.txt'

if (-not (Test-Path $venvPython -PathType Leaf)) {
    if (Test-Path $depsReady) { Remove-Item -LiteralPath $depsReady }
    Write-Host '[nn] 创建虚拟环境 .venv ...'
    python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败（退出码 $LASTEXITCODE）。" }
}

$requirementsHash = (Get-FileHash -LiteralPath $requirements -Algorithm SHA256).Hash
if (-not (Test-Path $depsReady -PathType Leaf) -or
    ([string](Get-Content -LiteralPath $depsReady -Raw)).Trim() -ne $requirementsHash) {
    Write-Host '[nn] 安装主机端依赖 ...'
    & $venvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "升级 pip 失败（退出码 $LASTEXITCODE）。重新运行脚本可重试。" }
    & $venvPython -m pip install -r $requirements
    if ($LASTEXITCODE -ne 0) { throw "安装主机端依赖失败（退出码 $LASTEXITCODE）。重新运行脚本可重试。" }
    Set-Content -LiteralPath $depsReady -Value $requirementsHash -Encoding ascii
}

if ($Background) {
    Start-Process -FilePath (Join-Path $venv 'Scripts\pythonw.exe') -ArgumentList 'server.py' `
        -WorkingDirectory $hostDir -WindowStyle Hidden
    Write-Host '[nn] 已在后台启动。浏览器打开 http://127.0.0.1:48080/pair 查看配对码。'
} else {
    Push-Location $hostDir
    try { & $venvPython server.py } finally { Pop-Location }
}
