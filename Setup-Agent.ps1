$ErrorActionPreference = 'Stop'
$dir = Join-Path $PSScriptRoot '.runtime/opencode'
$exe = Join-Path $dir 'opencode.exe'
if (Test-Path -LiteralPath $exe) {
    & $exe --version
    exit $LASTEXITCODE
}
New-Item -ItemType Directory -Force $dir | Out-Null
$zip = Join-Path $dir 'opencode-v2.5.0.zip'
$url = 'https://github.com/anomalyco/opencode/releases/download/v2.5.0/opencode-windows-x64.zip'
$sha256 = 'fd11c8b03af5d443ffea1173b4e991e91aedafcc34005d2580cc51fbe1a35ed6'
if (!(Test-Path -LiteralPath $zip) -or (Get-FileHash -LiteralPath $zip).Hash -ne $sha256) {
    curl.exe -fsSL --connect-timeout 15 --max-time 300 -o $zip $url
    if ($LASTEXITCODE) { throw 'OpenCode download failed' }
}
if ((Get-FileHash -LiteralPath $zip).Hash -ne $sha256) { throw 'OpenCode SHA-256 mismatch' }
Expand-Archive -LiteralPath $zip -DestinationPath $dir -Force
& $exe --version
exit $LASTEXITCODE
