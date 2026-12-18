param(
    [Parameter(Mandatory)][string]$Model,
    [ValidateRange(4096,262144)][int]$Context = 16384,
    [ValidateRange(1024,65535)][int]$Port = 11439,
    [string]$Workspace
)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.runtime'
$state = Join-Path $runtime "codex-terminal-$Port"
$terminal = Join-Path $runtime 'open-terminal-venv/Scripts/open-terminal.exe'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$codex = if ($env:LOCAL_AI_CODEX_EXE) { $env:LOCAL_AI_CODEX_EXE } else { (Get-Command codex.exe -ErrorAction Stop).Source }
$webPort = if ($env:LOCAL_AI_WEB_PORT) { [int]$env:LOCAL_AI_WEB_PORT } else { 3000 }
if (!$Workspace) { $Workspace = $PSScriptRoot }
$workspaceDirectory = (Resolve-Path -LiteralPath $Workspace -ErrorAction Stop).Path
if (!(Test-Path -LiteralPath $terminal) -or !(Test-Path -LiteralPath $python)) {
    throw 'The project Python environment and Open Terminal are required'
}

$adapterProcess = $null
try {
    $profileOptions = @($Model, '--context', $Context, '--state', $state)
    if ($Model -ceq 'deepseek-r1:14b') {
        $adapterPort = $Port + 1
        if ($adapterPort -gt 65535 -or (Get-NetTCPConnection -LocalPort $adapterPort -State Listen -ErrorAction SilentlyContinue)) {
            throw "DeepSeek Responses adapter port $adapterPort is unavailable"
        }
        $ollamaPort = if ($env:LOCAL_AI_OLLAMA_PORT) { [int]$env:LOCAL_AI_OLLAMA_PORT } else { 11434 }
        New-Item -ItemType Directory -Path $state -Force | Out-Null
        $adapterScript = Join-Path $PSScriptRoot 'scripts/windows/deepseek_responses.py'
        $adapterProcess = Start-Process -FilePath $python -WindowStyle Hidden -PassThru `
            -ArgumentList @('-B', ('"' + $adapterScript + '"'), $adapterPort, $ollamaPort, '--context', $Context) `
            -RedirectStandardError (Join-Path $state 'responses-error.log')
        $ready = $false
        $deadline = [DateTime]::UtcNow.AddSeconds(12)
        do {
            if ($adapterProcess.HasExited) { break }
            try {
                $health = Invoke-RestMethod "http://127.0.0.1:$adapterPort/health" -TimeoutSec 1
                $ready = $health.service -eq 'local-ai-deepseek-responses'
            } catch {
                Start-Sleep -Milliseconds 250
            }
        } while (!$ready -and [DateTime]::UtcNow -lt $deadline)
        if (!$ready -or $adapterProcess.HasExited) { throw "DeepSeek Responses adapter failed to start. See $state/responses-error.log" }
        $profileOptions += @('--responses-port', $adapterPort)
    }
    & $python -B (Join-Path $PSScriptRoot 'scripts/windows/local_codex_profile.py') @profileOptions
    if ($LASTEXITCODE) { throw 'Could not prepare the local Codex profile' }
    $keyFile = Join-Path $state 'open-terminal-key.txt'
    if (!(Test-Path -LiteralPath $keyFile)) {
        $bytes = New-Object byte[] 32
        $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
        [IO.File]::WriteAllText($keyFile, [Convert]::ToBase64String($bytes))
    }
    # Only the child Open Terminal and its Codex processes see these settings.
    $env:CODEX_HOME = $state
    $env:OPEN_TERMINAL_API_KEY = [IO.File]::ReadAllText($keyFile).Trim()
    $env:OPEN_TERMINAL_CODEX_COMMAND = $codex
    $env:OPEN_TERMINAL_AGENTS = 'codex'
    $env:OPEN_TERMINAL_ENABLE_BROWSER = 'false'
    $env:OPEN_TERMINAL_ENABLE_DESKTOP = 'false'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:OPENAI_API_KEY = $null
    $env:CODEX_API_KEY = $null
    $env:OPENAI_BASE_URL = $null
    $env:PATH = "$(Split-Path $python);$env:PATH"
    & $terminal run --isolated --host 127.0.0.1 --port $Port --cwd $workspaceDirectory --cors-allowed-origins "http://localhost:$webPort,http://127.0.0.1:$webPort"
    exit $LASTEXITCODE
} finally {
    if ($adapterProcess -and !$adapterProcess.HasExited) {
        Stop-Process -InputObject $adapterProcess -ErrorAction SilentlyContinue
    }
}
