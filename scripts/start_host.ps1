# nn 远程主机端启动脚本（Windows PowerShell 5.1 / 7+）
# 用法：
#   .\scripts\start_host.ps1               首次自动创建 .venv、校验安装依赖后前台启动 host/server.py
#   .\scripts\start_host.ps1 -Background   后台无窗口启动 host/server.py，并记录 PID
#   .\scripts\start_host.ps1 -Desktop      启动跨平台桌面控制中心（desktop/nn_desktop.py）
#   .\scripts\start_host.ps1 -Stop         停止后台运行的主机端服务进程树
#   .\scripts\start_host.ps1 -Status       查看主机端进程状态与本地健康检查接口
#   .\scripts\start_host.ps1 -Pair         读取并打印本机 nn1: 配对码
[CmdletBinding()]
param(
    [switch]$Background,
    [switch]$Desktop,
    [switch]$Stop,
    [switch]$Status,
    [switch]$Pair,
    [string]$PythonExe = '',
    [int]$Port = 0
)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {
}

$repo = Split-Path -Parent $PSScriptRoot
$hostDir = Join-Path $repo 'host'
$desktopScript = Join-Path $repo 'desktop\nn_desktop.py'
$venv = Join-Path $repo '.venv'
$reqFile = Join-Path $hostDir 'requirements.txt'
$stampFile = Join-Path $venv '.requirements.sha256'
$dataDir = if ($env:NN_DATA_DIR) { $env:NN_DATA_DIR } else { Join-Path $hostDir 'data' }
$pidFile = Join-Path $dataDir 'host.pid'

function Write-ErrLine {
    param([string]$Message)
    [Console]::Error.WriteLine($Message)
}

function Get-ConfiguredHttpPort {
    param([int]$OverridePort)
    if ($OverridePort -gt 0) {
        return $OverridePort
    }
    if ($env:NN_HTTP_PORT) {
        $parsed = 0
        if ([int]::TryParse($env:NN_HTTP_PORT, [ref]$parsed) -and $parsed -gt 0) {
            return $parsed
        }
    }
    $cfgPath = if ($env:NN_CONFIG) { $env:NN_CONFIG } else { Join-Path $hostDir 'config.json' }
    if (Test-Path -LiteralPath $cfgPath) {
        try {
            $cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($null -ne $cfg.http_port -and [int]$cfg.http_port -gt 0) {
                return [int]$cfg.http_port
            }
        } catch {
        }
    }
    return 48080
}

function Resolve-BasePython {
    param([string]$Preferred)
    if ($Preferred) {
        return $Preferred
    }
    if ($env:NN_PYTHON) {
        return $env:NN_PYTHON
    }
    $cmd = Get-Command 'python' -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    $pyLauncher = Get-Command 'py' -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        return $pyLauncher.Source
    }
    Write-ErrLine '[nn] 错误：未在 PATH 中找到 python，请先安装 Python 3.10+ 或通过 -PythonExe 指定路径。'
    exit 1
}

function Resolve-VenvPython {
    param(
        [string]$VenvDir,
        [switch]$Windowless
    )
    $scriptsDir = Join-Path $VenvDir 'Scripts'
    $candidates = if ($Windowless) {
        @('pythonw.exe', 'python.exe', 'pythonw.cmd', 'python.cmd', 'python.bat')
    } else {
        @('python.exe', 'python.cmd', 'python.bat')
    }
    foreach ($name in $candidates) {
        $p = Join-Path $scriptsDir $name
        if (Test-Path -LiteralPath $p) {
            return $p
        }
    }
    return $null
}

function Invoke-CheckedStep {
    param(
        [string]$StepName,
        [string]$Executable,
        [string[]]$Arguments
    )
    $global:LASTEXITCODE = 0
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $cmdOk = $false
    $exitCode = 0
    try {
        & $Executable @Arguments
        $cmdOk = $?
        $exitCode = $LASTEXITCODE
    } catch {
        $ErrorActionPreference = $prevPref
        Write-ErrLine "[nn] 错误：$StepName 执行异常：$($_.Exception.Message)"
        exit 1
    }
    $ErrorActionPreference = $prevPref

    if ((-not $cmdOk) -or ($null -ne $exitCode -and $exitCode -ne 0)) {
        $finalCode = if ($null -ne $exitCode -and $exitCode -ne 0) { [int]$exitCode } else { 1 }
        Write-ErrLine "[nn] 错误：$StepName 失败（退出码 $finalCode），已中止启动，未拉起 host/server.py。"
        exit $finalCode
    }
}

function Get-RequirementsHash {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        Write-ErrLine "[nn] 错误：找不到依赖清单文件 $Path"
        exit 1
    }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = $null
    try {
        $stream = [System.IO.File]::OpenRead($Path)
        $hashBytes = $sha.ComputeHash($stream)
        return ([System.BitConverter]::ToString($hashBytes) -replace '-', '').ToLowerInvariant()
    } finally {
        if ($null -ne $stream) {
            $stream.Dispose()
        }
        $sha.Dispose()
    }
}

function Ensure-VenvAndDeps {
    $venvPy = Resolve-VenvPython -VenvDir $venv
    if (-not $venvPy) {
        $basePy = Resolve-BasePython -Preferred $PythonExe
        Write-Host "[nn] 正在创建虚拟环境 .venv（$basePy）..."
        $venvArgs = @('-m', 'venv', $venv)
        if ([System.IO.Path]::GetFileNameWithoutExtension($basePy).ToLowerInvariant() -eq 'py') {
            $venvArgs = @('-3', '-m', 'venv', $venv)
        }
        Invoke-CheckedStep -StepName '创建虚拟环境 (python -m venv)' -Executable $basePy -Arguments $venvArgs
        $venvPy = Resolve-VenvPython -VenvDir $venv
        if (-not $venvPy) {
            Write-ErrLine "[nn] 错误：虚拟环境创建后未找到 $venv\Scripts\python.exe，已中止启动。"
            exit 1
        }
    }

    $expectedHash = Get-RequirementsHash -Path $reqFile
    $installedHash = ''
    if (Test-Path -LiteralPath $stampFile) {
        try {
            $installedHash = (Get-Content -LiteralPath $stampFile -Raw -Encoding UTF8).Trim().ToLowerInvariant()
        } catch {
            $installedHash = ''
        }
    }

    if ($installedHash -eq $expectedHash) {
        Write-Host '[nn] 依赖校验通过（requirements.txt 哈希匹配），跳过安装。'
        return
    }

    if (Test-Path -LiteralPath $stampFile) {
        Remove-Item -LiteralPath $stampFile -Force -ErrorAction SilentlyContinue
        Write-Host '[nn] 检测到 host/requirements.txt 已变更，正在重新安装依赖...'
    } else {
        Write-Host '[nn] 正在安装主机端 Python 依赖...'
    }

    Invoke-CheckedStep -StepName '升级 pip (pip install --upgrade pip)' -Executable $venvPy -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip')
    Invoke-CheckedStep -StepName '安装依赖 (pip install -r host/requirements.txt)' -Executable $venvPy -Arguments @('-m', 'pip', 'install', '-r', $reqFile)

    # 仅在全部依赖安装成功后才写入哈希标记，防止中断残留导致后续跳过安装
    [System.IO.File]::WriteAllText($stampFile, "$expectedHash`n", [System.Text.UTF8Encoding]::new($false))
    Write-Host '[nn] 依赖安装完成并已写入 .venv\.requirements.sha256。'
}

function Get-HealthResponse {
    param([int]$HttpPort)
    $url = "http://127.0.0.1:$HttpPort/api/health"
    try {
        $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($resp.StatusCode -eq 200) {
            return ($resp.Content | ConvertFrom-Json)
        }
    } catch {
    }
    return $null
}

function Get-RecordedPid {
    if (-not (Test-Path -LiteralPath $pidFile)) {
        return 0
    }
    try {
        $raw = (Get-Content -LiteralPath $pidFile -Raw -Encoding UTF8).Trim()
        $parsed = 0
        if ([int]::TryParse($raw, [ref]$parsed) -and $parsed -gt 0) {
            return $parsed
        }
    } catch {
    }
    return 0
}

function Test-PidAlive {
    param([int]$TargetPid)
    if ($TargetPid -le 0) {
        return $false
    }
    try {
        $null = Get-Process -Id $TargetPid -ErrorAction Stop
        return $true
    } catch {
        return $false
    }
}

function Stop-ProcessTreeByPid {
    param([int]$TargetPid)
    if ($TargetPid -le 0) {
        return $false
    }
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & taskkill.exe /PID $TargetPid /T /F 2>$null | Out-Null
        $ok = ($LASTEXITCODE -eq 0)
    } catch {
        $ok = $false
    } finally {
        $ErrorActionPreference = $prevPref
    }
    if (-not $ok -and (Test-PidAlive -TargetPid $TargetPid)) {
        try {
            Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
            $ok = $true
        } catch {
        }
    }
    return $ok
}

function Test-IsProjectHostProcess {
    param([int]$TargetPid)
    if ($TargetPid -le 0) {
        return $false
    }
    try {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$TargetPid" -ErrorAction Stop
        if ($null -eq $proc) {
            return $false
        }
        $cmdLine = [string]$proc.CommandLine
        if (-not $cmdLine) {
            return $false
        }
        $cmdLow = $cmdLine.ToLowerInvariant()
        $repoLow = $repo.ToLowerInvariant()
        # 防止 PID 复用误杀：命令行必须包含 server.py，且要么包含当前仓库路径，要么进程名为 python/pythonw/cmd
        if (-not $cmdLow.Contains('server.py')) {
            return $false
        }
        if ($cmdLow.Contains($repoLow)) {
            return $true
        }
        $nameLow = ([string]$proc.Name).ToLowerInvariant()
        return ($nameLow -in @('python.exe', 'pythonw.exe', 'cmd.exe'))
    } catch {
        return $false
    }
}

function Invoke-StopMode {
    $stopped = @()
    $recordedPid = Get-RecordedPid
    if ($recordedPid -gt 0 -and (Test-PidAlive -TargetPid $recordedPid)) {
        if (Test-IsProjectHostProcess -TargetPid $recordedPid) {
            if (Stop-ProcessTreeByPid -TargetPid $recordedPid) {
                $stopped += $recordedPid
            }
        } else {
            Write-Host "[nn] 提示：PID=$recordedPid 对应进程不是 nn 远程服务（可能已被系统复用），已跳过避免误杀。"
        }
    }
    if (Test-Path -LiteralPath $pidFile) {
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }

    # 仅兜底清理命令行明确指向本仓库 host/server.py 的残留进程，避免误杀其他 Python
    try {
        $repoNorm = $repo.ToLowerInvariant()
        $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue
        foreach ($p in $procs) {
            $cmdLine = [string]$p.CommandLine
            if (-not $cmdLine) { continue }
            $cmdLow = $cmdLine.ToLowerInvariant()
            if ($cmdLow.Contains('server.py') -and $cmdLow.Contains($repoNorm)) {
                $pidVal = [int]$p.ProcessId
                if ($stopped -notcontains $pidVal) {
                    if (Stop-ProcessTreeByPid -TargetPid $pidVal) {
                        $stopped += $pidVal
                    }
                }
            }
        }
    } catch {
    }

    if ($stopped.Count -gt 0) {
        Write-Host ("[nn] 已停止后台主机服务进程（PID: {0}）。" -f ($stopped -join ', '))
    } else {
        Write-Host '[nn] 未发现运行中的后台主机服务进程。'
    }
    exit 0
}

function Invoke-StatusMode {
    param([int]$HttpPort)
    $recordedPid = Get-RecordedPid
    $pidAlive = Test-PidAlive -TargetPid $recordedPid
    $health = Get-HealthResponse -HttpPort $HttpPort

    if ($null -ne $health -and $health.service -eq 'nn-host-agent') {
        $hostName = if ($health.hostname) { $health.hostname } else { $env:COMPUTERNAME }
        $pidInfo = if ($pidAlive) { "PID=$recordedPid" } else { 'PID=外部启动' }
        Write-Host "[nn] 状态：运行中（$pidInfo，主机=$hostName，端口=$HttpPort，健康接口正常）"
        exit 0
    }

    if ($pidAlive) {
        Write-Host "[nn] 状态：进程存活（PID=$recordedPid），但健康接口 http://127.0.0.1:$HttpPort/api/health 暂未就绪。"
        exit 1
    }

    Write-Host "[nn] 状态：未运行（http://127.0.0.1:$HttpPort/api/health 无响应）。"
    exit 1
}

function Invoke-PairMode {
    param([int]$HttpPort)
    $pairUrl = "http://127.0.0.1:$HttpPort/pair"
    try {
        $resp = Invoke-WebRequest -Uri $pairUrl -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        $m = [regex]::Match($resp.Content, '<textarea[^>]*>([\s\S]*?)</textarea>', [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
        if ($m.Success) {
            $code = [System.Net.WebUtility]::HtmlDecode($m.Groups[1].Value).Trim()
            if ($code.StartsWith('nn1:')) {
                Write-Host '[nn] 本机配对码（含访问令牌，请勿外传）：'
                Write-Host $code
                exit 0
            }
        }
    } catch {
    }

    # 服务未启动时，若虚拟环境与本地令牌已存在，尝试离线读取 nn_config.pair_code
    $venvPy = Resolve-VenvPython -VenvDir $venv
    if ($venvPy) {
        $prevPref = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $out = & $venvPy -c "import sys; sys.path.insert(0, r'$hostDir'); import nn_config; print(nn_config.pair_code(nn_config.load_or_create_token()))" 2>$null
        $rc = $LASTEXITCODE
        $ErrorActionPreference = $prevPref
        if ($rc -eq 0 -and $out) {
            $line = ($out | Select-Object -Last 1).ToString().Trim()
            if ($line.StartsWith('nn1:')) {
                Write-Host '[nn] 本机配对码（离线读取，请先启动服务后再连接）：'
                Write-Host $line
                exit 0
            }
        }
    }

    Write-ErrLine "[nn] 无法获取配对码：请先启动服务后访问 $pairUrl 。"
    exit 1
}

$httpPort = Get-ConfiguredHttpPort -OverridePort $Port

if ($Stop) {
    Invoke-StopMode
}
if ($Status) {
    Invoke-StatusMode -HttpPort $httpPort
}
if ($Pair) {
    Invoke-PairMode -HttpPort $httpPort
}

Ensure-VenvAndDeps
$venvPy = Resolve-VenvPython -VenvDir $venv
if (-not $venvPy) {
    Write-ErrLine "[nn] 错误：找不到虚拟环境 Python（$venv\Scripts\python.exe）。"
    exit 1
}

if ($Background) {
    if (-not (Test-Path -LiteralPath $dataDir)) {
        New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
    }
    $bgPy = Resolve-VenvPython -VenvDir $venv -Windowless
    $proc = Start-Process -FilePath $bgPy -ArgumentList 'server.py' `
        -WorkingDirectory $hostDir -WindowStyle Hidden -PassThru
    [System.IO.File]::WriteAllText($pidFile, "$($proc.Id)`n", [System.Text.UTF8Encoding]::new($false))
    Write-Host "[nn] 已在后台启动（PID: $($proc.Id)）。浏览器打开 http://127.0.0.1:$httpPort/pair 查看配对码。"

    if ($Desktop) {
        if (-not (Test-Path -LiteralPath $desktopScript)) {
            Write-ErrLine "[nn] 错误：找不到桌面控制中心脚本 $desktopScript"
            exit 1
        }
        Start-Process -FilePath $bgPy -ArgumentList @($desktopScript) -WorkingDirectory $repo | Out-Null
        Write-Host '[nn] 已同时启动桌面控制中心。'
    }
    exit 0
}

if ($Desktop) {
    if (-not (Test-Path -LiteralPath $desktopScript)) {
        Write-ErrLine "[nn] 错误：找不到桌面控制中心脚本 $desktopScript"
        exit 1
    }
    Write-Host '[nn] 正在启动 nn 远程桌面控制中心...'
    Push-Location $repo
    try {
        $global:LASTEXITCODE = 0
        & $venvPy $desktopScript --auto-start
        $rc = if ($null -ne $LASTEXITCODE) { [int]$LASTEXITCODE } else { 0 }
    } finally {
        Pop-Location
    }
    exit $rc
}

Write-Host '[nn] 正在前台启动主机端服务 host/server.py ...'
Push-Location $hostDir
try {
    $global:LASTEXITCODE = 0
    & $venvPy 'server.py'
    $rc = if ($null -ne $LASTEXITCODE) { [int]$LASTEXITCODE } else { 0 }
} finally {
    Pop-Location
}
exit $rc
