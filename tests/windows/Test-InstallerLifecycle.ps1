param([string]$Evidence)

$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot)
$builder = Join-Path $repo 'desktop/Build-Installer.ps1'
$code = [Guid]::NewGuid()
$work = Join-Path $repo ".runtime/installer-fixtures/$code"
$installed = Join-Path $env:LOCALAPPDATA "LocalAI-Fixture-$code"
$versionFile = Join-Path $installed 'fixture-build.txt'
$data = Join-Path $installed 'backend/.runtime/native-history/fixture.json'
$windowsInstaller = Join-Path $env:SystemRoot 'System32/msiexec.exe'
$initial = Join-Path $work 'initial'
$upgrade = Join-Path $work 'upgrade'
$broken = Join-Path $work 'failure'
$name = 'LocalAI-Windows-x64.msi'

function Invoke-FixtureMsi([string]$verb, [string]$package, [string]$label) {
    $log = Join-Path $work "$label.log"
    $quote = [char]34
    $arguments = "$verb $quote$package$quote /qn /norestart /L*v $quote$log$quote"
    $operation = Start-Process -FilePath $windowsInstaller -WindowStyle Hidden -Wait -PassThru -ArgumentList $arguments
    return $operation.ExitCode
}

function Assert-State([string]$version) {
    if (!(Test-Path -LiteralPath (Join-Path $installed 'LocalAI.exe')) -or
        [IO.File]::ReadAllText($versionFile) -ne $version -or [IO.File]::ReadAllText($data) -ne 'synthetic chat') {
        throw "The app version or preserved data was incorrect after installer operation $version."
    }
}

& $builder -OutputDirectory $initial -FixtureCode $code -FixtureVersion '1.0.0'
& $builder -OutputDirectory $upgrade -FixtureCode $code -FixtureVersion '1.1.0'
& $builder -OutputDirectory $broken -FixtureCode $code -FixtureVersion '1.2.0' -FixtureFailure
$active = Join-Path $initial $name
try {
    if ((Invoke-FixtureMsi '/i' $active 'install') -ne 0) { throw "Isolated installation failed. See $work." }
    New-Item -ItemType Directory -Force -Path (Split-Path $data) | Out-Null
    [IO.File]::WriteAllText($data, 'synthetic chat')
    Assert-State '1.0.0'

    $next = Join-Path $upgrade $name
    if ((Invoke-FixtureMsi '/i' $next 'upgrade') -ne 0) { throw "Isolated upgrade failed. See $work." }
    $active = $next
    Assert-State '1.1.0'

    $failed = Invoke-FixtureMsi '/i' (Join-Path $broken $name) 'forced-rollback'
    if ($failed -ne 1603 -or !(Select-String -Quiet -SimpleMatch 'Intentional installer rollback fixture.' -LiteralPath (Join-Path $work 'forced-rollback.log'))) {
        throw "The expected installer rollback was not observed. See $work."
    }
    Assert-State '1.1.0'

    if ((Invoke-FixtureMsi '/x' $active 'uninstall') -ne 0) { throw "Isolated uninstall failed. See $work." }
    $active = $null
    if ((Test-Path -LiteralPath (Join-Path $installed 'LocalAI.exe')) -or [IO.File]::ReadAllText($data) -ne 'synthetic chat') {
        throw 'Uninstall did not remove the binaries and preserve the data.'
    }
    if ($Evidence) {
        @{clean_install=$true; upgrade=$true; injected_failure_rollback=$true; uninstall=$true; data_retained=$true} |
            ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath $Evidence
    }
    Write-Output 'PASS: Windows Installer install, upgrade, rollback, uninstall and retention.'
} finally {
    if ($active -and (Test-Path -LiteralPath (Join-Path $installed 'LocalAI.exe'))) {
        [void](Invoke-FixtureMsi '/x' $active 'cleanup')
    }
}
