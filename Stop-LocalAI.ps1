[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = 'Stop'
$mutex = [Threading.Mutex]::new($false, 'Local\LocalAIStartup')
$owned = $false
try {
    try { $owned = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $owned = $true }
    if (!$owned) { throw 'Local AI is currently starting or stopping. Wait for that operation to finish.' }

    # Match both the service and this checkout before stopping its listener.
    $components = [ordered]@{
        '3000' = 'start_webui\.py'
        '11441' = 'open-terminal'
        '11440' = 'open-terminal'
        '11439' = 'open-terminal'
        '11438' = 'open-terminal'
        '4096' = 'opencode\.exe'
        '11436' = 'agent_tool_adapter'
        '8000' = 'local_ai\.main'
        '11434' = 'ollama\.exe'
    }
    foreach ($component in $components.GetEnumerator()) {
        $port = [int]$component.Key
        $listeners = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($processId in $listeners) {
            $process = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $processId)
            if (!$process) { continue }
            $parent = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $process.ParentProcessId)
            $origin = [string]$process.CommandLine + ' ' + [string]$process.ExecutablePath + ' ' + [string]$parent.CommandLine
            if ($origin.IndexOf(($PSScriptRoot + '\'), [StringComparison]::OrdinalIgnoreCase) -lt 0 -or $origin -notmatch $component.Value) {
                Write-Warning "Port $port is occupied by a process outside this checkout."
                continue
            }
            if ($PSCmdlet.ShouldProcess("Local AI port $port (PID $processId)", 'Stop')) {
                Stop-Process -Id $processId
                Wait-Process -Id $processId -Timeout 10 -ErrorAction SilentlyContinue
                if (Get-Process -Id $processId -ErrorAction SilentlyContinue) {
                    throw "Local AI process on port $port did not exit."
                }
            }
        }
    }
    if (!$WhatIfPreference) { Write-Output 'Local AI stopped.' }
} finally {
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
