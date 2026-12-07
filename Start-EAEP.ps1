param([switch]$VerifyModel)
$ErrorActionPreference = 'Stop'
# 以腳本自己的位置解析路徑，可從其他工作目錄啟動。
$runtime = Join-Path $PSScriptRoot '.runtime'
$python = (Resolve-Path (Join-Path $PSScriptRoot '.venv/Scripts/python.exe')).Path
$ollama = (Resolve-Path (Join-Path $runtime 'ollama/ollama.exe')).Path
$models = Join-Path $runtime 'ollama-models'
$launcher = Join-Path $PSScriptRoot 'scripts/windows/verify_native.py'
$env:PYTHONDONTWRITEBYTECODE = '1'
$options = @('--serve')
if ($VerifyModel) { $options += '--test-7b' }
& $python $launcher $ollama $models @options
exit $LASTEXITCODE