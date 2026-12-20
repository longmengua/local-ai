param([switch]$Offline, [switch]$SkipOpenTerminal, [switch]$DesktopBrowser)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.runtime'
$bundledUv = Join-Path $runtime 'tools/uv.exe'
$uv = if (Test-Path -LiteralPath $bundledUv) {$bundledUv} else {(Get-Command uv -ErrorAction Stop).Source}
$env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'
# 每個 clone 都在自己的根目錄重建虛擬環境。套件版本從 uv.lock 取得。
$env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot '.venv'
if (!$env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache' }
$options = @('sync','--locked','--python','3.12.16','--default-index','https://pypi.org/simple')
if ($Offline) {$options += '--offline'}
if ($DesktopBrowser) {$options += @('--extra','browser')}
Push-Location $PSScriptRoot
try {
  & $uv @options
  if ($LASTEXITCODE) {throw "uv sync failed with exit code $LASTEXITCODE"}
} finally {Pop-Location}

if (!$SkipOpenTerminal) {
    & (Join-Path $PSScriptRoot 'Setup-OpenTerminal.ps1') -Offline:$Offline

    # The chat backend must be available even when Docker Desktop is stopped.
    $webuiEnv = Join-Path $runtime 'open-webui-venv'
    $webuiPython = Join-Path $webuiEnv 'Scripts/python.exe'
    $offlineOption = @()
    if ($Offline) { $offlineOption += '--offline' }
    if (!(Test-Path -LiteralPath $webuiPython)) {
        & $uv venv --python 3.12.16 $webuiEnv @offlineOption
        if ($LASTEXITCODE) { throw 'Could not create the Open WebUI environment' }
    }
    $constraints = Join-Path $runtime 'migration-constraints/open-webui.txt'
    if (Test-Path -LiteralPath $constraints) { $offlineOption += @('--constraint', $constraints) }
    & $uv pip install --python $webuiPython --index-url https://pypi.org/simple open-webui==0.13.5 @offlineOption
    if ($LASTEXITCODE) { throw 'Open WebUI installation failed' }
}
