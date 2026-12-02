param(
  [switch]$SkipDeps,
  [switch]$SkipBuild,
  [switch]$TestInstaller
)

$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Venv = Join-Path $Repo ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Dist = Join-Path $PSScriptRoot "dist"
$Build = Join-Path $PSScriptRoot "build"
$Payload = Join-Path $Dist "payload"
$Assets = Join-Path $PSScriptRoot "assets"

if (-not (Test-Path $Python)) {
  Write-Host "[build] creating .venv ..."
  python -m venv $Venv
  & $Python -m ensurepip --upgrade | Out-Host
}

if (-not $SkipDeps) {
  Write-Host "[build] installing host + packaging dependencies ..."
  if (Get-Command uv -ErrorAction SilentlyContinue) {
    & uv pip install --python $Python -r (Join-Path $Repo "host\requirements.txt") pyinstaller pystray
  } else {
    & $Python -m pip install --upgrade pip
    & $Python -m pip install -r (Join-Path $Repo "host\requirements.txt") pyinstaller pystray
  }
  if ($LASTEXITCODE -ne 0) { throw "dependency install failed" }
}

if (-not $SkipBuild) {
  Write-Host "[build] cleaning previous outputs ..."
  Remove-Item -Recurse -Force $Build, $Dist -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force -Path $Dist, $Payload | Out-Null

  Write-Host "[build] building nn-host-server.exe ..."
  & $Python -m PyInstaller --noconfirm --clean --name nn-host-server --onedir --console `
    --icon (Join-Path $Assets "nn-remote.ico") `
    --version-file (Join-Path $PSScriptRoot "version_info.txt") `
    --distpath $Dist --workpath $Build --specpath $PSScriptRoot `
    (Join-Path $Repo "host\server.py")
  if ($LASTEXITCODE -ne 0) { throw "server build failed" }

  Write-Host "[build] building nn-remote.exe launcher ..."
  & $Python -m PyInstaller --noconfirm --clean --name nn-remote --onedir --windowed `
    --icon (Join-Path $Assets "nn-remote.ico") `
    --version-file (Join-Path $PSScriptRoot "version_info.txt") `
    --distpath $Dist --workpath $Build --specpath $PSScriptRoot `
    --collect-all pystray `
    (Join-Path $PSScriptRoot "nn_launcher.py")
  if ($LASTEXITCODE -ne 0) { throw "launcher build failed" }
}

# Assemble the exact layout expected by nn-remote.nsi.
Write-Host "[build] assembling payload ..."
Remove-Item -Recurse -Force $Payload -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Payload | Out-Null
Copy-Item -Recurse (Join-Path $Dist "nn-remote") (Join-Path $Payload "nn-remote")
Copy-Item -Recurse (Join-Path $Dist "nn-host-server") (Join-Path $Payload "nn-host-server")
Copy-Item -Recurse (Join-Path $Repo "web") (Join-Path $Payload "web")
New-Item -ItemType Directory -Force -Path (Join-Path $Payload "assets") | Out-Null
Copy-Item (Join-Path $Assets "nn-remote.ico") (Join-Path $Payload "assets\nn-remote.ico")
Copy-Item (Join-Path $Assets "nn-remote.png") (Join-Path $Payload "assets\nn-remote.png")
Copy-Item (Join-Path $Repo "LICENSE") (Join-Path $Payload "LICENSE")
Copy-Item (Join-Path $Repo "THIRD_PARTY_NOTICES.md") (Join-Path $Payload "THIRD_PARTY_NOTICES.md")
Copy-Item (Join-Path $Repo "host\config.example.json") (Join-Path $Payload "config.example.json")

$Makensis = (Get-Command makensis -ErrorAction SilentlyContinue)
if (-not $Makensis) { throw "makensis not found; install NSIS 3.x and put it on PATH" }

Write-Host "[build] compiling installer ..."
$NsisArgs = @("/V2", "/DPAYLOAD_DIR=$Payload", "/DOUT_DIR=$Dist")
if ($TestInstaller) { $NsisArgs += "/DTEST_PER_USER" }
& $Makensis.Source @NsisArgs (Join-Path $PSScriptRoot "nn-remote.nsi")
if ($LASTEXITCODE -ne 0) { throw "NSIS build failed" }

$InstallerName = if ($TestInstaller) { "nn-remote-setup-1.0.0-test.exe" } else { "nn-remote-setup-1.0.0.exe" }
$Installer = Join-Path $Dist $InstallerName
if (-not (Test-Path $Installer)) { throw "installer not produced: $Installer" }
$Hash = (Get-FileHash -Algorithm SHA256 $Installer).Hash
Write-Host ""
Write-Host "[build] OK"
Write-Host ("  installer: {0}" -f $Installer)
Write-Host ("  size     : {0:N1} MB" -f ((Get-Item $Installer).Length / 1MB))
Write-Host ("  sha256   : {0}" -f $Hash)
