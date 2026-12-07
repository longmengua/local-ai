param([switch]$Offline)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.runtime'
$bundledUv = Join-Path $runtime 'tools/uv.exe'
$uv = if (Test-Path -LiteralPath $bundledUv) {$bundledUv} else {(Get-Command uv -ErrorAction Stop).Source}
$env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'
$env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot '.venv'
if (!$env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache' }
$options = @('sync','--locked','--python','3.12.16','--default-index','https://pypi.org/simple')
if ($Offline) {$options += '--offline'}
Push-Location $PSScriptRoot
try {
  & $uv @options
  if ($LASTEXITCODE) {throw "uv sync failed with exit code $LASTEXITCODE"}
} finally {Pop-Location}