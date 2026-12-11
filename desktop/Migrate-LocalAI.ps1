[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$SourceInstallRoot = (Join-Path $env:LOCALAPPDATA 'LocalCodingAssistant'),
    [string]$DestinationInstallRoot = (Join-Path $env:LOCALAPPDATA 'LocalAI'),
    [switch]$DesktopHosted
)

$ErrorActionPreference = 'Stop'
$sourceFullPath = [IO.Path]::GetFullPath($SourceInstallRoot)
$targetFullPath = [IO.Path]::GetFullPath($DestinationInstallRoot)
if ($sourceFullPath -eq [IO.Path]::GetPathRoot($sourceFullPath) -or $targetFullPath -eq [IO.Path]::GetPathRoot($targetFullPath)) {
    throw 'A drive root cannot be used for migration.'
}
$sourceRoot = $sourceFullPath.TrimEnd('\')
$targetRoot = $targetFullPath.TrimEnd('\')
$comparison = [StringComparison]::OrdinalIgnoreCase
if ($sourceRoot.Equals($targetRoot, $comparison) -or $sourceRoot.StartsWith("$targetRoot\", $comparison) -or
    $targetRoot.StartsWith("$sourceRoot\", $comparison)) {
    throw 'Use separate source and destination installation directories.'
}

function Assert-NoLink([string]$path) {
    if ((Test-Path -LiteralPath $path) -and ((Get-Item -Force -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "A migration path is a junction or symbolic link: $path"
    }
}

$sourceBackend = Join-Path $sourceRoot 'backend'
$targetBackend = Join-Path $targetRoot 'backend'
$sourceRuntime = Join-Path $sourceBackend '.runtime'
$targetRuntime = Join-Path $targetBackend '.runtime'
$sourceEnv = Join-Path $sourceBackend '.env'
$targetEnv = Join-Path $targetBackend '.env'
$marker = 'desktop-data-migration-v1'
foreach ($path in $sourceRoot, $sourceBackend, $sourceRuntime, $sourceEnv, $targetRoot, $targetBackend, $targetRuntime, $targetEnv) {
    Assert-NoLink $path
}
if (Test-Path -LiteralPath (Join-Path $targetRuntime $marker) -PathType Leaf) {
    Write-Output 'Local AI data was already migrated.'
    return
}
if (Test-Path -LiteralPath $targetRuntime) {
    throw 'The destination already has runtime data. Back it up and use an empty destination for migration.'
}
if (!(Test-Path -LiteralPath $sourceRuntime -PathType Container) -and !(Test-Path -LiteralPath $sourceEnv -PathType Leaf)) {
    throw 'No legacy Local AI data was found.'
}
if (!$PSCmdlet.ShouldProcess($targetBackend, 'Copy legacy Local AI data, leaving the original intact')) { return }

# These are generated paths or disposable caches. The new setup recreates the
# environments using the installed package versions captured separately below.
$venvs = @('open-terminal-venv', 'open-webui-venv')
$excluded = @($venvs + 'python' + 'uv-cache' + 'downloads' | ForEach-Object { Join-Path $sourceRuntime $_ })
function Assert-DataTree([string]$root) {
    $pending = New-Object 'System.Collections.Generic.Stack[string]'
    $pending.Push($root)
    while ($pending.Count) {
        foreach ($item in Get-ChildItem -Force -LiteralPath $pending.Pop()) {
            if ($excluded -contains $item.FullName) { continue }
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Migration found a linked data item. Resolve it before copying: $($item.FullName)"
            }
            if ($item.PSIsContainer) { $pending.Push($item.FullName) }
        }
    }
}

function Save-Constraints([string]$destination) {
    $uv = Join-Path $sourceRuntime 'tools/uv.exe'
    foreach ($venv in $venvs) {
        $python = Join-Path $sourceRuntime "$venv/Scripts/python.exe"
        if (!(Test-Path -LiteralPath $python -PathType Leaf)) { continue }
        if (!(Test-Path -LiteralPath $uv -PathType Leaf)) { throw 'The source uv executable is required to preserve dependency versions.' }
        $versions = @(& $uv pip freeze --python $python --exclude-editable)
        if ($LASTEXITCODE -or !$versions.Count -or ($versions | Where-Object { $_ -notmatch '^[A-Za-z0-9_.-]+==[A-Za-z0-9_.+!-]+$' })) {
            throw "Could not capture exact installed versions for $venv."
        }
        New-Item -ItemType Directory -Force -Path $destination | Out-Null
        [IO.File]::WriteAllLines((Join-Path $destination ($venv.Replace('-venv', '.txt'))), [string[]]$versions)
    }
}

function Update-Preferences([string]$file) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { return }
    $preferences = Get-Content -Raw -LiteralPath $file | ConvertFrom-Json
    if (!$preferences) { throw 'Could not read the desktop preferences.' }
    foreach ($key in 'ModelFolder', 'Workspace') {
        $value = $preferences.PSObject.Properties[$key]
        if (!$value -or !$value.Value -or ![IO.Path]::IsPathRooted([string]$value.Value)) { continue }
        $original = [IO.Path]::GetFullPath([string]$value.Value).TrimEnd('\')
        if ($original.Equals($sourceRuntime, $comparison) -or $original.StartsWith("$sourceRuntime\", $comparison)) {
            $value.Value = $targetRuntime + $original.Substring($sourceRuntime.Length)
        }
    }
    [IO.File]::WriteAllText($file, ($preferences | ConvertTo-Json -Depth 32))
}

$stage = Join-Path $targetRoot '.desktop-migration'
$stageMarker = Join-Path $stage '.local-ai-migration-stage'
$stageSignature = 'Local AI migration v1'
function Clear-MigrationStage {
    if (!(Test-Path -LiteralPath $stage)) { return }
    Assert-NoLink $targetRoot
    Assert-NoLink $stage
    if ([IO.Path]::GetDirectoryName($stage) -ne $targetRoot -or [IO.Path]::GetFileName($stage) -ne '.desktop-migration') {
        throw 'Unexpected migration staging directory.'
    }
    $content = @(Get-ChildItem -Force -LiteralPath $stage)
    if (!$content.Count) {
        Remove-Item -LiteralPath $stage
        return
    }
    Assert-NoLink $stageMarker
    if (!(Test-Path -LiteralPath $stageMarker -PathType Leaf) -or [IO.File]::ReadAllText($stageMarker) -ne $stageSignature) {
        throw 'The migration staging directory contains unrecognized files.'
    }
    Assert-DataTree $stage
    Remove-Item -LiteralPath $stage -Recurse -Force
}

$held = @()
$staging = $false
try {
    $desktopMutex = 'Local\LocalAIDesktop'
    $mutexNames = @('Local\LocalAIDataMigration', 'Local\LocalCodingAssistantDesktop')
    if ($DesktopHosted) {
        # An in-app operation runs as a child of the desktop, which holds the new lock.
        $desktopInstance = $null
        if (![Threading.Mutex]::TryOpenExisting($desktopMutex, [ref]$desktopInstance)) {
            throw 'The desktop application instance is required.'
        }
        $desktopInstance.Dispose()
    } else {
        $mutexNames += $desktopMutex
    }
    foreach ($name in $mutexNames) {
        $mutex = [Threading.Mutex]::new($false, $name)
        try {
            try { $acquired = $mutex.WaitOne(0) }
            catch [Threading.AbandonedMutexException] { $acquired = $true }
            if (!$acquired) { throw 'Close Local AI before starting migration.' }
            $held += $mutex
        } catch { $mutex.Dispose(); throw }
    }

    New-Item -ItemType Directory -Force -Path $targetBackend | Out-Null
    Clear-MigrationStage
    $stageRuntime = Join-Path $stage '.runtime'
    New-Item -ItemType Directory -Path $stage | Out-Null
    $staging = $true
    [IO.File]::WriteAllText($stageMarker, $stageSignature)
    New-Item -ItemType Directory -Path $stageRuntime | Out-Null
    if (Test-Path -LiteralPath $sourceRuntime -PathType Container) {
        Assert-DataTree $sourceRuntime
        $robocopy = Join-Path $env:SystemRoot 'System32/robocopy.exe'
        & $robocopy $sourceRuntime $stageRuntime /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ /SL /NJH /NJS /NFL /NDL /NP /XD @excluded /XF desktop-setup-v1 $marker | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "Runtime copy failed (Robocopy $LASTEXITCODE)." }
        Save-Constraints (Join-Path $stageRuntime 'migration-constraints')
        Update-Preferences (Join-Path $stageRuntime 'desktop-preferences.json')
    }
    if (Test-Path -LiteralPath $sourceEnv -PathType Leaf) {
        $stagedEnv = Join-Path $stage '.env'
        Copy-Item -LiteralPath $sourceEnv -Destination $stagedEnv
        $envMigration = Join-Path $PSScriptRoot 'Update-LocalAIEnv.ps1'
        if (!(Test-Path -LiteralPath $envMigration)) {
            $envMigration = Join-Path (Split-Path $PSScriptRoot) 'scripts/windows/Update-LocalAIEnv.ps1'
        }
        & $envMigration -Path $stagedEnv -Confirm:$false
        if (Test-Path -LiteralPath $targetEnv) {
            if ((Get-FileHash -LiteralPath $stagedEnv).Hash -ne (Get-FileHash -LiteralPath $targetEnv).Hash) {
                throw 'Destination .env has different settings. Preserve it and resolve the difference before migration.'
            }
        } else {
            [IO.File]::Move($stagedEnv, $targetEnv)
        }
    }
    [IO.File]::WriteAllText((Join-Path $stageRuntime $marker), '1')
    Assert-NoLink $targetRoot
    Assert-NoLink $targetBackend
    [IO.Directory]::Move($stageRuntime, $targetRuntime)
    Write-Output 'Local AI data migrated.'
} finally {
    try { if ($staging) { Clear-MigrationStage } }
    finally { foreach ($mutex in $held) { $mutex.ReleaseMutex(); $mutex.Dispose() } }
}
