$ErrorActionPreference = 'Stop'
$project = Split-Path (Split-Path $PSScriptRoot)
$migrate = Join-Path $project 'desktop/Migrate-LocalAI.ps1'
$fixtureRoot = Join-Path ([IO.Path]::GetTempPath()) ('local-ai-test-' + [guid]::NewGuid().ToString('N'))
$source = Join-Path $fixtureRoot 'source'
$destination = Join-Path $fixtureRoot 'destination'
$runtime = Join-Path $source 'backend/.runtime'
$upgraded = Join-Path $destination 'backend/.runtime'

function Write-Fixture([string]$root, [string]$file, [string]$contents) {
    $path = Join-Path $root $file
    New-Item -ItemType Directory -Force -Path (Split-Path $path) | Out-Null
    [IO.File]::WriteAllText($path, $contents)
}

function Assert-File([string]$root, [string]$file, [string]$expected) {
    if ([IO.File]::ReadAllText((Join-Path $root $file)) -cne $expected) {
        throw "Fixture did not match: $file"
    }
}

try {
    $fixtures = @{
        'ollama-models/blobs/model' = 'synthetic model'
        'open-webui-data/webui.db' = 'synthetic chat db'
        'open-webui-data/webui.db-wal' = 'synthetic chat wal'
        'open-webui-data/.webui_secret_key' = 'synthetic signing key'
        'codex-terminal-11541/open-terminal-key.txt' = 'synthetic terminal key'
        'codex-terminal-11541/sessions/example.jsonl' = '{"session":"synthetic"}'
        'webview/Local State' = 'synthetic browser state'
        'local-workspace/code.txt' = 'synthetic workspace'
    }
    foreach ($key in $fixtures.Keys) { Write-Fixture $runtime $key $fixtures[$key] }
    Write-Fixture $runtime 'open-terminal-venv/pyvenv.cfg' 'old absolute path'
    Write-Fixture $runtime 'open-webui-venv/pyvenv.cfg' 'old absolute path'
    Write-Fixture $runtime 'python/portable-cache.txt' 'old generated Python cache'
    Write-Fixture $runtime 'desktop-setup-v1' 'ready'
    Write-Fixture $source 'backend/.venv/pyvenv.cfg' 'old absolute path'
    $modelFolder = Join-Path $fixtureRoot 'external-models'
    $preferences = @{Model='example:tag'; ModelFolder=$modelFolder; Workspace=(Join-Path $runtime 'local-workspace')}
    Write-Fixture $runtime 'desktop-preferences.json' ($preferences | ConvertTo-Json)
    $multiline = @('SECRET="line 1', 'EAEP_CONCURRENCY=keep', 'line 3"')
    $originalEnv = (@('EAEP_MODE=OFFLINE', 'export EAEP_PROVIDER=ollama', "'EAEP_TIMEOUT'=45", 'EAEP_TEST_MODEL=example:tag') +
        $multiline + @('EAEP_CONCURRENCY=2', '')) -join [Environment]::NewLine
    $expectedEnv = (@('LOCAL_AI_MODE=OFFLINE', 'export LOCAL_AI_PROVIDER=ollama', "'LOCAL_AI_TIMEOUT'=45", 'LOCAL_AI_TEST_MODEL=example:tag') +
        $multiline + @('LOCAL_AI_CONCURRENCY=2', '')) -join [Environment]::NewLine
    Write-Fixture $source 'backend/.env' $originalEnv

    & $migrate -SourceInstallRoot $source -DestinationInstallRoot $destination -WhatIf
    if (Test-Path -LiteralPath $destination) { throw 'Preview wrote to the destination.' }

    Write-Fixture $destination '.desktop-migration/.local-ai-migration-stage' 'Local AI migration v1'
    Write-Fixture $destination '.desktop-migration/.runtime/abandoned.txt' 'interrupted copy'
    & $migrate -SourceInstallRoot $source -DestinationInstallRoot $destination -Confirm:$false
    if (Test-Path -LiteralPath (Join-Path $upgraded 'abandoned.txt')) { throw 'An incomplete copy was published.' }
    if (Test-Path -LiteralPath (Join-Path $destination '.desktop-migration')) { throw 'Migration staging was not cleaned up.' }
    foreach ($key in $fixtures.Keys) {
        Assert-File $runtime $key $fixtures[$key]
        Assert-File $upgraded $key $fixtures[$key]
    }
    Assert-File $source 'backend/.env' $originalEnv
    Assert-File $destination 'backend/.env' $expectedEnv
    $saved = Get-Content -Raw -LiteralPath (Join-Path $upgraded 'desktop-preferences.json') | ConvertFrom-Json
    if ($saved.ModelFolder -ne $modelFolder -or $saved.Workspace -ne (Join-Path $upgraded 'local-workspace')) {
        throw 'A workspace or external model location was migrated incorrectly.'
    }
    foreach ($path in 'backend/.venv', 'backend/.runtime/open-terminal-venv', 'backend/.runtime/open-webui-venv', 'backend/.runtime/python', 'backend/.runtime/desktop-setup-v1') {
        if (Test-Path -LiteralPath (Join-Path $destination $path)) { throw "Old generated state copied: $path" }
    }
    Write-Fixture $upgraded 'open-webui-data/webui.db' 'new chat state'
    & $migrate -SourceInstallRoot $source -DestinationInstallRoot $destination -Confirm:$false
    Assert-File $upgraded 'open-webui-data/webui.db' 'new chat state'
    Assert-File $runtime 'open-webui-data/webui.db' 'synthetic chat db'

    $conflict = Join-Path $fixtureRoot 'conflict'
    Write-Fixture $conflict 'backend/.env' 'LOCAL_AI_TIMEOUT=99'
    $rejected = $false
    try { & $migrate -SourceInstallRoot $source -DestinationInstallRoot $conflict -Confirm:$false }
    catch {
        if ($_.Exception.Message -notmatch 'Destination \.env has different settings') { throw }
        $rejected = $true
    }
    if (!$rejected -or (Test-Path -LiteralPath (Join-Path $conflict 'backend/.runtime'))) {
        throw 'A conflicting migration published runtime data.'
    }
    Assert-File $conflict 'backend/.env' 'LOCAL_AI_TIMEOUT=99'

    $appData = Join-Path $fixtureRoot 'app-data'
    $desktopSource = Join-Path $appData 'LocalCodingAssistant/backend/.runtime'
    $desktopTarget = Join-Path $appData 'LocalAI/backend'
    Write-Fixture $desktopSource 'open-webui-data/webui.db' 'hosted migration fixture'
    New-Item -ItemType Directory -Force -Path (Join-Path $desktopTarget 'migration') | Out-Null
    Copy-Item -LiteralPath (Join-Path $project 'desktop/Backend.ps1') -Destination $desktopTarget
    Copy-Item -LiteralPath $migrate -Destination (Join-Path $desktopTarget 'migration')
    $localAppDataBefore = $env:LOCALAPPDATA
    $desktopInstance = [Threading.Mutex]::new($false, 'Local\LocalAIDesktop')
    if (!$desktopInstance.WaitOne(0)) { $desktopInstance.Dispose(); throw 'Close the desktop app before running this fixture.' }
    try {
        $env:LOCALAPPDATA = $appData
        & (Join-Path $desktopTarget 'Backend.ps1') -Action Migrate
    } finally {
        $env:LOCALAPPDATA = $localAppDataBefore
        $desktopInstance.ReleaseMutex()
        $desktopInstance.Dispose()
    }
    Assert-File $desktopTarget '.runtime/open-webui-data/webui.db' 'hosted migration fixture'
    Assert-File $desktopSource 'open-webui-data/webui.db' 'hosted migration fixture'
    Write-Output 'PASS: migration preview, data retention, clean rebuild, repeated runs, conflict protection and rollback source.'
} finally {
    $fullPath = [IO.Path]::GetFullPath($fixtureRoot)
    if ([IO.Path]::GetDirectoryName($fullPath) -eq [IO.Path]::GetTempPath().TrimEnd('\') -and
        [IO.Path]::GetFileName($fullPath) -match '^local-ai-test-[0-9a-f]{32}$' -and (Test-Path -LiteralPath $fullPath)) {
        Remove-Item -LiteralPath $fullPath -Recurse -Force
    }
}
$global:LASTEXITCODE = 0
