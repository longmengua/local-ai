param([switch]$Remove)
$ErrorActionPreference = 'Stop'
# Recreate per-user shortcuts from the current clone path on each install.
$locations = @([Environment]::GetFolderPath('Startup'),[Environment]::GetFolderPath('Programs'))
$shell = New-Object -ComObject WScript.Shell
$launcher = Join-Path $PSScriptRoot 'Start-LocalAI.ps1'
$previousRoot = Join-Path (Split-Path $PSScriptRoot) 'local-coding-assistant'
$previousLauncher = Join-Path $previousRoot 'Start-LocalAI.ps1'
foreach ($location in $locations) {
    $path = Join-Path $location 'Local AI (Browser).lnk'
    $previousPath = Join-Path $location 'Local Coding Assistant.lnk'
    $ownedPrevious = $false
    if (Test-Path -LiteralPath $previousPath) {
        $previous = $shell.CreateShortcut($previousPath)
        $ownedPrevious = $previous.Arguments.Contains('"' + $previousLauncher + '"') -or
            $previous.Arguments.Contains('"' + $launcher + '"')
    }
    if ($Remove) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
        if ($ownedPrevious) { Remove-Item -LiteralPath $previousPath }
        continue
    }
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
    $link.Arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $launcher + '"'
    $link.WorkingDirectory = $PSScriptRoot
    $link.Description = 'Launch Local AI in Chrome'
    $chrome = Join-Path $env:ProgramFiles 'Google/Chrome/Application/chrome.exe'
    if (Test-Path -LiteralPath $chrome) { $link.IconLocation = "$chrome,0" }
    $link.Save()
    if ($ownedPrevious) { Remove-Item -LiteralPath $previousPath }
    Write-Output $path
}
