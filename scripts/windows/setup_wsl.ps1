param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$list = ((& wsl --list --verbose | Out-String) -replace [char]0,'')
if ($LASTEXITCODE -ne 0) { throw 'WSL inventory failed' }
if ($list -match '(?im)^\s*\*?\s*Ubuntu\S*\s+') {
    Write-Output 'Existing Ubuntu found. Verify it is WSL2 using wsl --list --verbose.'
    exit 0
}
if (!$Apply) {
    Write-Output 'Dry run. With authorization rerun using -Apply to install Ubuntu 24.04.'
    exit 0
}
& wsl --install Ubuntu-24.04 --web-download --no-launch
if ($LASTEXITCODE -ne 0) { throw "Ubuntu installation failed: $LASTEXITCODE" }
& wsl --list --verbose
if ($LASTEXITCODE -ne 0) { throw 'WSL verification failed' }
