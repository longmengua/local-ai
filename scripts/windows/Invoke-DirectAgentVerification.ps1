#Requires -Version 7.0
param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')][string]$RunId,
    [ValidateSet('Unit','Integration','Desktop','All')][string]$Suite = 'All',
    [switch]$Resume,
    [switch]$BuildInstaller
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$root = Join-Path $repo "outputs/local-ai/$RunId"
$python = Join-Path $repo '.venv/Scripts/python.exe'
$uv = Get-Command uv -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1
if (!$uv) { $uv = Join-Path $env:LOCALAPPDATA 'LocalAI/backend/.runtime/tools/uv.exe' }
$msi = Join-Path $repo 'dist/LocalAI-Windows-x64.msi'
$sha = (git -C $repo rev-parse --short HEAD).Trim()
$baseline = Join-Path $repo "outputs/local-ai/phase0-$sha"
if (!$Resume -and (Test-Path -LiteralPath $root)) { throw 'Select a new RunId or use -Resume.' }
if ($Resume -and !(Test-Path -LiteralPath $root)) { throw 'No run directory to resume.' }
New-Item -ItemType Directory -Force -Path $root | Out-Null
$acceptance = Join-Path $repo 'Local-AI-Phases/ACCEPTANCE.md'
if (Test-Path -LiteralPath $acceptance) { Copy-Item -LiteralPath $acceptance -Destination $root }
$checkFailures = 0
$checkBlocked = 0

function Check([string]$Name, [string]$Program, [string[]]$Arguments, [int]$Timeout = 180) {
    $log = Join-Path $root "$Name.log"
    if (!(Get-Command $Program -ErrorAction SilentlyContinue)) {
        "Unavailable: $Program" | Set-Content -LiteralPath $log
        $script:checkBlocked++
        return
    }
    $start = [Diagnostics.ProcessStartInfo]::new($Program)
    $start.WorkingDirectory = $repo
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in $Arguments) { $start.ArgumentList.Add($argument) }
    $process = [Diagnostics.Process]::Start($start)
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    try {
        $finished = $process.WaitForExit($Timeout * 1000)
        if (!$finished) { $process.Kill($true); $process.WaitForExit() }
        $code = if ($finished) { $process.ExitCode } else { 124 }
        @("Program: $Program", "Arguments: $($Arguments -join ' ')", "Exit code: $code",
          $stdout.GetAwaiter().GetResult(), $stderr.GetAwaiter().GetResult()) | Set-Content -LiteralPath $log -Encoding utf8
        if ($Name -eq 'desktop-e2e' -and $code -eq 2) { $script:checkBlocked++ }
        elseif ($code) { $script:checkFailures++ }
        Write-Host "$Name $code"
    } finally { $process.Dispose() }
}

$ownsFixture = $false
$fixturePath = Join-Path $root 'fixture.json'
Push-Location -LiteralPath $repo
try {
    if ($Suite -in @('Unit','All')) {
        Check 'uv-lock' $uv @('lock','--check')
        Check 'uv-sync' $uv @('sync','--locked','--extra','browser') 600
        Check 'ruff' $python @('-m','ruff','check','.')
        Check 'mypy' $python @('-m','mypy','src')
        Check 'pytest' $python @('-m','pytest','tests/unit','tests/security','-q')
        Check 'desktop-build' 'dotnet.exe' @('build','desktop/LocalAI.csproj','-c','Release') 600
        Check 'dotnet-tests' 'dotnet.exe' @('test','tests/dotnet/LocalAI.Tests.csproj','-c','Release') 600
        Check 'git-diff' 'git.exe' @('diff','--check')
    }
    if ($BuildInstaller) {
        Check 'msi' 'pwsh.exe' @('-NoProfile','-File','desktop/Build-Installer.ps1','-OutputDirectory',(Split-Path $msi)) 900
    }
    if ($Suite -in @('Desktop','All')) {
        $fixture = if (Test-Path -LiteralPath $fixturePath) { Get-Content -LiteralPath $fixturePath -Raw | ConvertFrom-Json }
        if (!$fixture) {
            Check 'fixture-start' 'pwsh.exe' @('-NoProfile','-File','scripts/windows/Start-LocalAgentFixture.ps1','-RunId',$RunId) 600
            $ownsFixture = Test-Path -LiteralPath $fixturePath
        } elseif (!(Get-Process -Id $fixture.pid -ErrorAction SilentlyContinue)) {
            $app = Join-Path $fixture.app 'LocalAI.exe'
            $process = Start-Process -FilePath $app -ArgumentList '--isolated' -WorkingDirectory $fixture.app -PassThru
            $fixture.pid = $process.Id
            $fixture | ConvertTo-Json | Set-Content -LiteralPath $fixturePath -Encoding utf8
            $ownsFixture = $true
        }
        if (Test-Path -LiteralPath $fixturePath) {
            $parameters = @('scripts/windows/verify_direct_desktop.mjs',$root,'all')
            if (Test-Path -LiteralPath (Join-Path $root 'desktop-all.json')) { $parameters += '--resume' }
            Check 'desktop-e2e' 'node.exe' $parameters 8500
        } else { $checkBlocked++ }
    }
    $platform = Join-Path $root 'platform'
    if ($Suite -in @('Integration','All')) {
        if (!(Test-Path -LiteralPath (Join-Path $platform 'platform.json'))) {
            New-Item -ItemType Directory -Force -Path $platform | Out-Null
            Check 'platform' $python @('scripts/windows/verify_direct_platform.py',$platform) 300
        }
        if ($BuildInstaller) {
            Check 'installer-lifecycle' 'pwsh.exe' @('-NoProfile','-File','tests/windows/Test-InstallerLifecycle.ps1',
                '-Evidence',(Join-Path $root 'installer-lifecycle.json')) 1500
        }
    }
    & $python scripts/windows/report_direct_agent.py $root $baseline (Join-Path $platform 'platform.json') (Join-Path $root 'installer-lifecycle.json') $msi
    $reportCode = $LASTEXITCODE
} finally {
    if ($ownsFixture -and (Test-Path -LiteralPath $fixturePath)) {
        $fixture = Get-Content -LiteralPath $fixturePath -Raw | ConvertFrom-Json
        $window = Get-Process -Id $fixture.pid -ErrorAction SilentlyContinue
        if ($window.Path -eq (Join-Path $fixture.app 'LocalAI.exe')) {
            $null = $window.CloseMainWindow()
            if (!$window.WaitForExit(15000)) { Stop-Process -Id $window.Id }
        }
    }
    Pop-Location
}
if ($checkFailures -or $reportCode -eq 1) { exit 1 }
if ($checkBlocked -or $reportCode -eq 2) { exit 2 }
exit $reportCode
