param(
    [switch]$NoWindow,
    [switch]$Desktop,
    [string]$ChatModel,
    [string]$Workspace,
    [string]$CodexModel,
    [ValidateRange(4096,262144)][int]$CodexContext = 16384
)
$ErrorActionPreference = 'Stop'
$log = Join-Path $PSScriptRoot 'logs/start-local-ai.log'
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
$mutexName = if ($Desktop) { 'Local\LocalAIDesktopStartup' } else { 'Local\LocalAIStartup' }
$mutex = [Threading.Mutex]::new($false, $mutexName)
$webPort = if ($Desktop) { [int]$env:LOCAL_AI_WEB_PORT } else { 3000 }
$ollamaPort = if ($Desktop) { [int]$env:LOCAL_AI_OLLAMA_PORT } else { 11434 }
$codexPort = if ($Desktop) { [int]$env:LOCAL_AI_CODEX_PORT } else { 11441 }
$web = "http://127.0.0.1:$webPort"
$ollama = "http://127.0.0.1:$ollamaPort"
$env:LOCAL_AI_WEB_PORT = [string]$webPort
$env:LOCAL_AI_OLLAMA_PORT = [string]$ollamaPort
$owned = $false
function Get-LocalJson([string]$url) {
    try { Invoke-RestMethod -Uri $url -TimeoutSec 2 } catch { $null }
}
function Wait-Ready([scriptblock]$probe, [int]$seconds, [string]$service) {
    $deadline = [DateTime]::UtcNow.AddSeconds($seconds)
    do {
        if (& $probe) { return }
        Start-Sleep -Seconds 2
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "$service did not become ready. See $log"
}
try {
    try { $owned = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $owned = $true }
    if (!$owned) { return }
    $codexSelectionPath = Join-Path $PSScriptRoot '.runtime/codex-default.json'
    if (!$Desktop -and !$CodexModel -and (Test-Path -LiteralPath $codexSelectionPath)) {
        $selection = Get-Content -Raw -LiteralPath $codexSelectionPath | ConvertFrom-Json
        $CodexModel = $selection.model
        $CodexContext = $selection.context
    }
    Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) Starting local AI"
    $chrome = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) |
        Where-Object { $_ } | ForEach-Object { Join-Path $_ 'Google/Chrome/Application/chrome.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (!$NoWindow -and !$chrome) { throw 'Google Chrome is not installed' }
    if (!(Get-LocalJson "$ollama/api/version")) {
        if ($Desktop) { throw 'The desktop Ollama service is not ready.' }
        $native = Join-Path $PSScriptRoot 'Start-LocalRuntime.ps1'
        $shell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
        $nativeErr = Join-Path $PSScriptRoot 'logs/start-native-error.log'
        $launch = @{
            FilePath = $shell
            ArgumentList = @('-NoProfile','-ExecutionPolicy','RemoteSigned','-File',('"'+$native+'"'))
            WorkingDirectory = $PSScriptRoot
            WindowStyle = 'Hidden'
            PassThru = $true
            RedirectStandardOutput = Join-Path $PSScriptRoot 'logs/start-native-output.log'
            RedirectStandardError = $nativeErr
        }
        $nativeProcess = Start-Process @launch
    }
    $requiredModel = if ($CodexModel) { $CodexModel } elseif ($ChatModel) { $ChatModel } else { 'qwen2.5-coder:7b' }
    Wait-Ready {
        if ($nativeProcess -and $nativeProcess.HasExited) { throw "Native launcher exited. See $nativeErr" }
        (Get-LocalJson "$ollama/api/tags").models.name -contains $requiredModel
    } 60 'Ollama model'
    $hasLegacyModel = !$Desktop -and (Get-LocalJson "$ollama/api/tags").models.name -contains 'qwen2.5-coder:7b'
    if ($hasLegacyModel -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot '.runtime/opencode/opencode.exe'))) {
        & (Join-Path $PSScriptRoot 'Start-Agent.ps1') -AdapterOnly
    }
    $machines = @()
    $defaultMachine = if ($ChatModel) { '' } else { 'local-windows-agent' }
    if ($ChatModel) { $env:LOCAL_AI_DEFAULT_MODEL = $ChatModel }
    if ($hasLegacyModel -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot '.runtime/open-terminal-venv/Scripts/open-terminal.exe'))) {
        $terminalKeyPath = Join-Path $PSScriptRoot '.runtime/open-terminal-key.txt'
        $terminalLaunch = Join-Path $PSScriptRoot 'Start-OpenTerminal.ps1'
        if (!(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 11438 -State Listen -ErrorAction SilentlyContinue)) {
            $shell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
            $terminalOptions = @{
                FilePath = $shell
                ArgumentList = @('-NoProfile','-ExecutionPolicy','RemoteSigned','-File',('"'+$terminalLaunch+'"'))
                WorkingDirectory = $PSScriptRoot
                WindowStyle = 'Hidden'
                RedirectStandardOutput = Join-Path $PSScriptRoot 'logs/open-terminal-out.log'
                RedirectStandardError = Join-Path $PSScriptRoot 'logs/open-terminal-error.log'
            }
            Start-Process @terminalOptions
        }
        Wait-Ready {
            (Test-Path -LiteralPath $terminalKeyPath) -and
                (Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 11438 -State Listen -ErrorAction SilentlyContinue)
        } 30 'Open Terminal'
        $terminalKey = [IO.File]::ReadAllText($terminalKeyPath).Trim()
        $machines += @{
            id = 'local-windows-agent'
            name = 'Windows OpenCode'
            url = 'http://127.0.0.1:11438'
            key = $terminalKey
            auth_type = 'bearer'
            config = @{chat_uploads = 'default'; access_grants = @()}
        }
        $env:LOCAL_AI_DEFAULT_MODEL = 'agent:local-windows-agent:opencode:ollama-qwen2-5-coder-7b-44b24d2e'
    }
    if ($CodexModel) {
        if ($CodexModel -notmatch '^[A-Za-z0-9][A-Za-z0-9:._/-]*$') { throw 'Invalid local model ID' }
        $codexKeyFile = Join-Path $PSScriptRoot ".runtime/codex-terminal-$codexPort/open-terminal-key.txt"
        if (!(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $codexPort -State Listen -ErrorAction SilentlyContinue)) {
            $codexTerminal = Join-Path $PSScriptRoot 'Start-CodexTerminal.ps1'
            $codexLaunch = @{
                FilePath = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
                ArgumentList = @('-NoProfile','-ExecutionPolicy','RemoteSigned','-File',('"' + $codexTerminal + '"'),
                    '-Model',$CodexModel,'-Context',$CodexContext,'-Port',$codexPort)
                WindowStyle = 'Hidden'
                RedirectStandardOutput = Join-Path $PSScriptRoot 'logs/codex-terminal-out.log'
                RedirectStandardError = Join-Path $PSScriptRoot 'logs/codex-terminal-error.log'
            }
            if ($Workspace) { $codexLaunch.ArgumentList += @('-Workspace', ('"' + $Workspace + '"')) }
            Start-Process @codexLaunch
        }
        Wait-Ready {
            (Test-Path -LiteralPath $codexKeyFile) -and
                (Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $codexPort -State Listen -ErrorAction SilentlyContinue)
        } 30 'Codex Open Terminal'
        $codexKey = [IO.File]::ReadAllText($codexKeyFile).Trim()
        $discovery = Invoke-RestMethod "http://127.0.0.1:$codexPort/agents" -Headers @{ Authorization = "Bearer $codexKey" } -TimeoutSec 30
        $codexModels = @($discovery.agents | Where-Object id -eq 'codex' | ForEach-Object { $_.models.id })
        if ($codexModels -notcontains $CodexModel) { throw 'Codex Terminal did not advertise the selected model' }
        $defaultMachine = 'local-codex'
        $tag = ($CodexModel -creplace '[^a-zA-Z0-9_-]+', '-').Trim('-')
        if ($tag -cne $CodexModel) {
            $digest = [Security.Cryptography.SHA256]::Create()
            try { $hash = [BitConverter]::ToString($digest.ComputeHash([Text.Encoding]::UTF8.GetBytes($CodexModel))) }
            finally { $digest.Dispose() }
            $tag += '-' + $hash.Replace('-', '').ToLowerInvariant().Substring(0,8)
        }
        $env:LOCAL_AI_DEFAULT_MODEL = "agent:$($defaultMachine):codex:$tag"
        $machines += @{
            id = $defaultMachine; name = 'Windows Codex'; url = "http://127.0.0.1:$codexPort"
            key = $codexKey; auth_type = 'bearer'; config = @{chat_uploads = 'default'; access_grants = @()}
        }
    }
    if (!(Get-LocalJson "$web/api/local-ai/health").host_approval) {
        if (Get-NetTCPConnection -LocalPort $webPort -State Listen -ErrorAction SilentlyContinue) {
            throw "Port $webPort is already in use."
        }
        $webPython = Join-Path $PSScriptRoot '.runtime/open-webui-venv/Scripts/python.exe'
        if (!(Test-Path -LiteralPath $webPython)) { throw 'Run Setup-LocalAI.ps1 to install Windows Open WebUI' }

        $env:LOCAL_AI_DEFAULT_MACHINE = $defaultMachine
        $env:LOCAL_AI_WEB_CHAT_ONLY = if ($ChatModel) { '1' } else { '0' }
        $env:LOCAL_AI_WEB_AGENT_MODEL = if ($Desktop -and $CodexModel) { $CodexModel } else { '' }
        if ($ChatModel) {
            # Ollama rejects tools for these models, including WebUI's built-ins.
            $env:DEFAULT_MODEL_METADATA = '{"capabilities":{"builtin_tools":false,"terminal":false}}'
        }
        $env:MACHINE_CONNECTIONS = ConvertTo-Json -Compress -Depth 6 -InputObject $machines
        $env:DEFAULT_MODELS = if ($env:LOCAL_AI_DEFAULT_MODEL) { $env:LOCAL_AI_DEFAULT_MODEL } else { 'qwen2.5-coder:7b' }
        $env:OLLAMA_BASE_URL = $ollama
        $env:WEBUI_AUTH = 'false'
        $env:WEBUI_NAME = 'Local AI'
        $env:ENABLE_OLLAMA_API = 'true'
        $env:ENABLE_OPENAI_API = 'false'
        $env:ENABLE_TOOL_PERMISSIONS = if ($ChatModel) { 'false' } else { 'true' }
        $env:ENABLE_TOOL_PERMISSIONS_AUTO = $env:ENABLE_TOOL_PERMISSIONS
        $env:ENABLE_WEB_SEARCH = 'false'
        $env:ENABLE_PERSISTENT_CONFIG = 'false'
        $env:OFFLINE_MODE = 'true'
        $env:HF_HUB_OFFLINE = '1'
        $env:PYTHONIOENCODING = 'utf-8'
        $webError = Join-Path $PSScriptRoot 'logs/open-webui-error.log'
        $webProcess = Start-Process -FilePath $webPython `
            -ArgumentList @('-B', ('"' + (Join-Path $PSScriptRoot 'scripts/windows/start_webui.py') + '"')) `
            -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $PSScriptRoot 'logs/open-webui.log') -RedirectStandardError $webError
        Wait-Ready {
            if ($webProcess.HasExited) { throw "Open WebUI exited. See $webError" }
            (Get-LocalJson "$web/api/local-ai/health").host_approval
        } 120 'Windows Open WebUI'
    }
    Wait-Ready { (Get-LocalJson "$web/health").status } 30 'Open WebUI'
    if ($CodexModel -or $ChatModel) {
        $auth = Invoke-RestMethod "$web/api/v1/auths/signin" -Method Post -ContentType 'application/json' -Body '{"email":"local-startup@example.com","password":"local-startup"}'
        $headers = @{ Authorization = "Bearer $($auth.token)" }
        $modelList = Invoke-RestMethod "$web/api/models?machine_id=$defaultMachine" -Headers $headers
        if ($modelList.data.id -notcontains $env:LOCAL_AI_DEFAULT_MODEL) { throw 'Open WebUI did not discover the selected model' }
        $settingsUrl = "$web/api/v1/users/user/settings"
        $settings = Invoke-RestMethod $settingsUrl -Headers $headers
        if (!$settings.ui) { $settings | Add-Member -Force NoteProperty ui ([pscustomobject]@{}) }
        $settings.ui | Add-Member -Force NoteProperty models @($env:LOCAL_AI_DEFAULT_MODEL)
        Invoke-RestMethod "$settingsUrl/update" -Headers $headers -Method Post -ContentType 'application/json' -Body ($settings | ConvertTo-Json -Depth 12) | Out-Null
        if (!$Desktop) { [IO.File]::WriteAllText($codexSelectionPath, (@{model=$CodexModel; context=$CodexContext} | ConvertTo-Json)) }
    }
    if (!$NoWindow) {
        $profile = Join-Path $PSScriptRoot '.runtime/chrome-app-profile'
        Start-Process -FilePath $chrome -ArgumentList @('--app=http://127.0.0.1:3000/',('--user-data-dir="'+$profile+'"'),'--no-first-run','--no-default-browser-check')
    }
    Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) Ready on $web/"
} catch {
    Add-Content -LiteralPath $log -Value "$(Get-Date -Format o) ERROR: $_"
    throw
} finally {
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
