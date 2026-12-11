param([switch]$AdapterOnly, [switch]$Web)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot '.runtime/opencode/opencode.exe'
if (!(Test-Path -LiteralPath $exe)) { throw 'Run Setup-Agent.ps1 first' }
$python = (Resolve-Path (Join-Path $PSScriptRoot '.venv/Scripts/python.exe')).Path
$models = Invoke-RestMethod -TimeoutSec 5 http://127.0.0.1:11434/api/tags
if ($models.models.name -notcontains 'qwen2.5-coder:7b') { throw 'The configured Ollama model is missing' }
function Test-AgentAdapter {
    try {
        $reply = Invoke-RestMethod -TimeoutSec 2 http://127.0.0.1:11436/health
        return $reply.service -eq 'ollama-agent-tool-adapter'
    } catch { return $false }
}
if (!(Test-AgentAdapter)) {
    $logs = Join-Path $PSScriptRoot 'logs'
    New-Item -ItemType Directory -Force $logs | Out-Null
    $launch = @{
        FilePath = $python
        ArgumentList = @('-B','-m','uvicorn','agent_tool_adapter:app','--app-dir',
                         'scripts/windows','--host','127.0.0.1','--port','11436','--no-access-log')
        WorkingDirectory = $PSScriptRoot
        WindowStyle = 'Hidden'
        PassThru = $true
        RedirectStandardOutput = Join-Path $logs 'agent-adapter-out.log'
        RedirectStandardError = Join-Path $logs 'agent-adapter-error.log'
    }
    $process = Start-Process @launch
    for ($attempt = 0; $attempt -lt 40 -and !$process.HasExited; $attempt++) {
        if (Test-AgentAdapter) { break }
        Start-Sleep -Milliseconds 250
    }
    if (!(Test-AgentAdapter)) { throw 'Agent adapter did not start. See logs/agent-adapter-error.log' }
}
if ($AdapterOnly) { return }
$env:OPENCODE_DISABLE_MODELS_FETCH = '1'
$env:OPENCODE_DISABLE_AUTOUPDATE = '1'
if ($Web) {
    $passwordFile = Join-Path $PSScriptRoot '.runtime/opencode/web-password.txt'
    if (!(Test-Path -LiteralPath $passwordFile)) {
        $bytes = New-Object byte[] 32
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        [IO.File]::WriteAllText($passwordFile, [Convert]::ToBase64String($bytes))
    }
    $env:OPENCODE_PASSWORD = [IO.File]::ReadAllText($passwordFile).Trim()
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("opencode:$env:OPENCODE_PASSWORD"))
    $headers = @{ Authorization = "Basic $encoded" }
    function Test-AgentWeb {
        try {
            $null = Invoke-RestMethod -TimeoutSec 2 -Headers $headers http://127.0.0.1:4096/api/info
            return $true
        } catch { return $false }
    }
    if (!(Test-AgentWeb)) {
        if (Get-NetTCPConnection -LocalPort 4096 -State Listen -ErrorAction SilentlyContinue) {
            throw 'Port 4096 is already in use or the server password differs'
        }
        $webLaunch = @{
            FilePath = $exe
            ArgumentList = @('serve','--hostname','127.0.0.1','--port','4096')
            WorkingDirectory = $PSScriptRoot
            WindowStyle = 'Hidden'
            PassThru = $true
            RedirectStandardOutput = Join-Path $PSScriptRoot '.runtime/opencode/web-out.log'
            RedirectStandardError = Join-Path $PSScriptRoot 'logs/opencode-web-error.log'
        }
        $webProcess = Start-Process @webLaunch
        for ($attempt = 0; $attempt -lt 40 -and !$webProcess.HasExited; $attempt++) {
            if (Test-AgentWeb) { break }
            Start-Sleep -Milliseconds 250
        }
        if (!(Test-AgentWeb)) { throw 'OpenCode Web did not become ready' }
    }
    Write-Output 'OpenCode Web is ready at http://127.0.0.1:4096/'
    return
}
Push-Location $PSScriptRoot
try {
    & $exe --standalone
    if ($LASTEXITCODE) { throw "OpenCode exited with code $LASTEXITCODE" }
} finally { Pop-Location }
