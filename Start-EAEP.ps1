param([switch]$VerifyModel)

# Compatibility for earlier teaching material. New installations use Start-LocalRuntime.ps1.
& (Join-Path $PSScriptRoot 'Start-LocalRuntime.ps1') -VerifyModel:$VerifyModel
exit $LASTEXITCODE
