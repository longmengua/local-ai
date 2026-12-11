param([switch]$Offline)

# Compatibility for earlier teaching material that installed only the Python environment.
& (Join-Path $PSScriptRoot 'Setup-LocalAI.ps1') -SkipOpenTerminal -Offline:$Offline
