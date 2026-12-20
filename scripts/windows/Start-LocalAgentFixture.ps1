#Requires -Version 7.0
param([ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')][string]$RunId = 'direct-agent', [string]$Model)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$out = Join-Path $root "outputs/local-ai/$RunId"
$app = Join-Path $out 'desktop'
if (Test-Path -LiteralPath $app) { throw 'Fixture output already exists' }
$installed = Join-Path $env:LOCALAPPDATA 'LocalAI/backend/.runtime'
$installedPreferences = Get-Content -LiteralPath (Join-Path $installed 'desktop-preferences.json') -Raw | ConvertFrom-Json
if (!$Model) { $Model = $installedPreferences.Model }
if (!$Model) { throw 'No installed desktop model was selected' }
$modelFolder = $installedPreferences.ModelFolder
if (!$modelFolder) { $modelFolder = Join-Path $installed 'ollama-models' }
$workspace = Join-Path $out '測試 工作區'
New-Item -ItemType Directory -Path $app,$workspace -Force | Out-Null
& dotnet publish (Join-Path $root 'desktop/LocalAI.csproj') -c Release -o $app
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$backend = Join-Path $app 'backend'
$runtime = Join-Path $backend '.runtime'
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'desktop/Backend.ps1') -Destination $backend
Copy-Item -LiteralPath (Join-Path $root 'src') -Destination $backend -Recurse
$launcherFolder = Join-Path $backend 'scripts/windows'
New-Item -ItemType Directory -Force $launcherFolder | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'scripts/windows/start_engineering_webui.py') -Destination $launcherFolder
New-Item -ItemType Junction -Path (Join-Path $runtime 'open-webui-venv') -Target (Join-Path $installed 'open-webui-venv') | Out-Null
New-Item -ItemType Junction -Path (Join-Path $runtime 'ollama') -Target (Join-Path $installed 'ollama') | Out-Null
New-Item -ItemType Junction -Path (Join-Path $backend '.venv') -Target (Join-Path $root '.venv') | Out-Null
[IO.File]::WriteAllText((Join-Path $runtime 'desktop-setup-v1'), 'ready')
@{Model = $Model; ModelFolder = $modelFolder; Workspace = $workspace} | ConvertTo-Json |
    Set-Content -Encoding utf8 -LiteralPath (Join-Path $runtime 'desktop-preferences.json')
Get-ChildItem -LiteralPath $runtime -Directory | Select-Object -ExpandProperty Name
$process = Start-Process -FilePath (Join-Path $app 'LocalAI.exe') -ArgumentList '--isolated' -WorkingDirectory $app -PassThru
@{ pid = $process.Id; app = $app; workspace = $workspace; model = $Model; cdp = 'http://127.0.0.1:19222' } |
    ConvertTo-Json | Set-Content -Encoding utf8 -LiteralPath (Join-Path $out 'fixture.json')
