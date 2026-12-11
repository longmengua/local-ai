$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot '.runtime'
$terminal = Join-Path $runtime 'open-terminal-venv/Scripts/open-terminal.exe'
$opencode = Join-Path $runtime 'opencode/opencode.exe'
if (!(Test-Path -LiteralPath $terminal) -or !(Test-Path -LiteralPath $opencode)) {
    throw 'Install OpenCode and Open Terminal first'
}
$keyPath = Join-Path $runtime 'open-terminal-key.txt'
if (!(Test-Path -LiteralPath $keyPath)) {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    [IO.File]::WriteAllText($keyPath, [Convert]::ToBase64String($bytes))
}
$env:OPEN_TERMINAL_API_KEY = [IO.File]::ReadAllText($keyPath).Trim()
$env:OPEN_TERMINAL_AGENTS = 'opencode'
$env:OPEN_TERMINAL_ENABLE_BROWSER = 'false'
$env:OPEN_TERMINAL_ENABLE_DESKTOP = 'false'
$env:OPENCODE_DISABLE_MODELS_FETCH = '1'
$env:OPENCODE_DISABLE_AUTOUPDATE = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:XDG_CONFIG_HOME = Join-Path $runtime 'agent-config'
$agentConfigDir = Join-Path $env:XDG_CONFIG_HOME 'opencode'
New-Item -ItemType Directory -Force $agentConfigDir | Out-Null
$agentConfig = Get-Content -Raw (Join-Path $PSScriptRoot 'opencode.jsonc') | ConvertFrom-Json
$workspaceRoot = Split-Path $PSScriptRoot -Parent
$workspaces = [string[]](Get-Content -Raw (Join-Path $PSScriptRoot 'deployment/agent-workspaces.json') | ConvertFrom-Json)
foreach ($name in $workspaces) {
    if ($name -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') { throw 'Invalid agent workspace name' }
}
$workspaces = @($workspaces | Where-Object { Test-Path -LiteralPath (Join-Path $workspaceRoot $_) -PathType Container })
if (!$workspaces) { throw 'No configured agent workspaces are present' }
$agentConfig.permissions += @(
    @{action='read'; resource='*'; effect='deny'}
    @{action='edit'; resource='*'; effect='deny'}
    @{action='glob'; resource='*'; effect='deny'}
    @{action='grep'; resource='*'; effect='deny'}
)
foreach ($name in $workspaces) {
    $agentConfig.permissions += @(
        @{action='read'; resource=$name; effect='allow'}
        @{action='read'; resource="$name/*"; effect='allow'}
        @{action='edit'; resource="$name/*"; effect='ask'}
    )
}
foreach ($pattern in '*/.env*','*.pem','*.key','*/.git/*','*/.runtime/*','*/runtime/*','*/logs/*','*/.venv/*') {
    $agentConfig.permissions += @(
        @{action='read'; resource=$pattern; effect='deny'}
        @{action='edit'; resource=$pattern; effect='deny'}
    )
}
$workspaceIndex = foreach ($name in $workspaces) {
    $path = Join-Path $workspaceRoot $name
    # Supply discovery hints from the installed workspace. The agent still opens
    # files to establish their contents and can explore paths absent from this list.
    $entries = Get-ChildItem -LiteralPath $path -File |
        Where-Object { $_.Name -notmatch '^\.|\.(pem|key)$' } |
        Select-Object -First 40 -ExpandProperty Name
    "$name entries: $($entries -join ', ')"
}
$agentConfig | Add-Member -Force -NotePropertyName agents -NotePropertyValue @{
    build = @{
        system = ("You are a Windows development assistant. The workspace root is $workspaceRoot. " +
            "Read only within these authorized repositories: " +
            ($workspaces -join ', ') +
            ". Workspace file hints: " + ($workspaceIndex -join '; ') + ". " +
            "Infer the repository and relevant files from the full conversation, including answers to earlier questions. " +
            "Match project names without regard to case. A project name and a broad request are enough to start investigating. " +
            "If the user recalls only a file type or rough location, use those as search clues. Ask for clarification " +
            "only if you cannot identify the project or relevant files after exploring the authorized workspace. " +
            "A reference to the workspace root is a location hint. Use the repository named in the conversation " +
            "and open a relevant file within it. Do not send the workspace root or an approximate spelling of it to read. " +
            "Prefix every read or edit path with the chosen repository folder. " +
            "If the relevant file is in the workspace hints, read that file first. " +
            "Otherwise use read on the repository directory to find files that match the task. " +
            "If a read fails because a file is absent, inspect its directory and continue searching. " +
            "Use earlier turns to identify the project or subject. Use the latest turn to decide what to do. " +
            "When asked to perform an operation, find its prerequisites and proceed to the appropriate tool " +
            "and approval step. When asked what happened, distinguish tool evidence from plans or documentation. " +
            "Read the files relevant to the task. Before changing files, read that repository's AGENTS.md. " +
            "Use tools to verify facts and do not repeat completed reads. " +
            "Summarize evidence, changes, and actual test results in the user's language. For Chinese, use Traditional Chinese. " +
            "Get approval for editing or shell execution. Never claim an unexecuted tool succeeded.")
    }
}
[IO.File]::WriteAllText((Join-Path $agentConfigDir 'opencode.json'), ($agentConfig | ConvertTo-Json -Depth 15))
$env:PATH = "$(Split-Path $opencode);$(Join-Path $PSScriptRoot '.venv/Scripts');$env:PATH"
& $terminal run --isolated --host 127.0.0.1 --port 11438 --cwd $workspaceRoot --cors-allowed-origins http://127.0.0.1:3000
exit $LASTEXITCODE
