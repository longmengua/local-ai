param([string]$OutputDirectory)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
if (!$OutputDirectory) { $OutputDirectory = Join-Path $root 'dist' }
$build = Join-Path $root '.runtime/desktop-build'
$wixDir = Join-Path $build 'wix'
$wix = Join-Path $wixDir 'wix.exe'
$payload = Join-Path $build ("payload-" + [guid]::NewGuid().ToString('N'))
$backend = Join-Path $payload 'backend'

New-Item -ItemType Directory -Force -Path $OutputDirectory, $payload | Out-Null
$OutputDirectory = (Resolve-Path -LiteralPath $OutputDirectory).Path
try {
    if (!(Test-Path -LiteralPath $wix)) {
        dotnet tool install wix --version 5.0.2 --tool-path $wixDir
        if ($LASTEXITCODE) { throw 'Could not install the WiX build tool.' }
    }
    dotnet publish (Join-Path $PSScriptRoot 'LocalAI.csproj') -c Release -r win-x64 --self-contained true -o $payload -p:DebugType=None -p:DebugSymbols=false
    if ($LASTEXITCODE) { throw 'Desktop application build failed.' }

    # The installer stages a fixed source allowlist and cannot pick up a local .runtime, model or chat database.
    $files = @(
        'Start-LocalAI.ps1', 'Start-CodexTerminal.ps1', 'Setup-LocalAI.ps1', 'Setup-OpenTerminal.ps1',
        'pyproject.toml', 'uv.lock', 'deployment/open-webui-agent-default.js',
        'scripts/windows/start_webui.py', 'scripts/windows/local_codex_profile.py',
        'scripts/windows/webui_host_approval.py', 'scripts/windows/webui_restart_recovery.py',
        'scripts/windows/task_completion.py'
    )
    $files += Get-ChildItem -LiteralPath (Join-Path $root 'src') -Recurse -File -Filter '*.py' |
        ForEach-Object { $_.FullName.Substring($root.Length + 1) }
    foreach ($file in $files) {
        $target = Join-Path $backend $file
        New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
        Copy-Item -LiteralPath (Join-Path $root $file) -Destination $target
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Backend.ps1') -Destination $backend
    $migration = Join-Path $backend 'migration'
    New-Item -ItemType Directory -Path $migration | Out-Null
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Migrate-LocalAI.ps1') -Destination $migration
    Copy-Item -LiteralPath (Join-Path $root 'scripts/windows/Update-LocalAIEnv.ps1') -Destination $migration

    Push-Location $PSScriptRoot
    try {
        & $wix build -arch x64 -pdbtype none -d "Payload=$payload" -out (Join-Path $OutputDirectory 'LocalAI-Windows-x64.msi') Installer.wxs
        if ($LASTEXITCODE) { throw 'MSI packaging failed.' }
    } finally { Pop-Location }
} finally {
    if ((Test-Path -LiteralPath $payload) -and
        [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($payload)) -eq [IO.Path]::GetFullPath($build)) {
        Remove-Item -LiteralPath $payload -Recurse -Force
    }
}
