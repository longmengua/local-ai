param([switch]$Offline)

$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.runtime'
$bundledUv = Join-Path $runtime 'tools/uv.exe'
$uv = if (Test-Path -LiteralPath $bundledUv) { $bundledUv } else { (Get-Command uv -ErrorAction Stop).Source }
$terminalEnv = Join-Path $runtime 'open-terminal-venv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'
$env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache'
$python = Join-Path $terminalEnv 'Scripts/python.exe'
$offlineOption = @()
if ($Offline) { $offlineOption += '--offline' }
if (!(Test-Path -LiteralPath $python)) {
    & $uv venv --python 3.12.16 $terminalEnv @offlineOption
    if ($LASTEXITCODE) { throw 'Could not create the Open Terminal environment' }
}
$constraints = Join-Path $runtime 'migration-constraints/open-terminal.txt'
if (Test-Path -LiteralPath $constraints) { $offlineOption += @('--constraint', $constraints) }
& $uv pip install --python $python --index-url https://pypi.org/simple open-terminal==0.19.0 @offlineOption
if ($LASTEXITCODE) { throw 'Open Terminal installation failed' }
