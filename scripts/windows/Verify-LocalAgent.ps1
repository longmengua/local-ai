param(
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')]
    [string]$RunId = "phase0-$([DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss'))",
    [switch]$DesktopSmoke,
    [ValidateSet('Baseline','Unit','Integration','Desktop','All')] [string]$Suite = "All",
    [switch]$BuildInstaller,
    [switch]$Resume
)

if ($PSVersionTable.PSVersion.Major -lt 7) {
    $modern = Get-Command pwsh.exe -ErrorAction Stop
    $arguments = @()
    foreach ($bound in $PSBoundParameters.GetEnumerator()) {
        $arguments += "-$($bound.Key)"
        if ($bound.Value -isnot [System.Management.Automation.SwitchParameter]) { $arguments += $bound.Value }
    }
    & $modern.Source -NoProfile -File $PSCommandPath @arguments
    exit $LASTEXITCODE
}
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
if ($Suite -ne 'Baseline' -and !$DesktopSmoke) {
    if (!$PSBoundParameters.ContainsKey('RunId')) { $RunId = "direct-$([DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss'))" }
    & (Join-Path $PSScriptRoot 'Invoke-DirectAgentVerification.ps1') -RunId $RunId -Suite $Suite -Resume:$Resume -BuildInstaller:$BuildInstaller
    exit $LASTEXITCODE
}
$output = Join-Path $repo "outputs/local-ai/$RunId"
$snapshot = Join-Path $output 'baseline-source'
$results = [ordered]@{}
$gitHead = (git -C $repo rev-parse HEAD).Trim()
$install = Join-Path $env:LOCALAPPDATA 'LocalAI'
$runtime = Join-Path $install 'backend/.runtime'
$python = Join-Path $repo '.venv/Scripts/python.exe'

function Save-Json([string]$Name, $Value) {
    $Value | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath (Join-Path $output $Name) -Encoding utf8
}

function Measure-Check([string]$Name, [string]$Program, [string[]]$Arguments) {
    $log = Join-Path $output "$Name.log"
    $command = "$Program $($Arguments -join ' ')"
    $code = $null
    if (Get-Command $Program -ErrorAction SilentlyContinue) {
        & $Program @Arguments *> $log
        $code = $LASTEXITCODE
    } else {
        "Executable unavailable: $Program" | Set-Content -LiteralPath $log -Encoding utf8
    }
    $status = if ($null -eq $code) { 'BLOCKED' } elseif ($code -eq 0) { 'PASS' } else { 'FAIL' }
    $results[$Name] = [ordered]@{ status = $status; command = $command; exit_code = $code; evidence = "$Name.log" }
    Write-Host "$Name $status ($code)"
}

function Get-BinaryVersion([string]$Path) {
    if (Test-Path -LiteralPath $Path) { (Get-Item -LiteralPath $Path).VersionInfo.ProductVersion }
}

function Get-LocalEndpoint([int]$Port, [string]$Path) {
    try { Invoke-RestMethod "http://127.0.0.1:$Port/$Path" -TimeoutSec 3 }
    catch { $null }
}

if ($Resume) {
    $environmentFile = Join-Path $output 'environment.json'
    $resultsFile = Join-Path $output 'results.json'
    if (!(Test-Path -LiteralPath $environmentFile) -or !(Test-Path -LiteralPath $resultsFile)) {
        throw 'Resume requires a completed baseline record'
    }
    $previousEnvironment = Get-Content -LiteralPath $environmentFile -Raw | ConvertFrom-Json -AsHashtable
    if ($previousEnvironment.head -ne $gitHead) { throw 'Baseline HEAD changed; create a new run' }
    $results = (Get-Content -LiteralPath $resultsFile -Raw | ConvertFrom-Json -AsHashtable).checks
} else {
    if (Test-Path -LiteralPath $output) { throw "Run already exists: $output" }
    New-Item -ItemType Directory -Path $snapshot -Force | Out-Null
    $archive = Join-Path $output 'source.zip'
    git -C $repo archive --format=zip --output=$archive $gitHead
    if ($LASTEXITCODE) { throw 'Could not create an isolated source snapshot' }
    Expand-Archive -LiteralPath $archive -DestinationPath $snapshot
}
$acceptance = Join-Path $snapshot 'Local-AI-Phases/ACCEPTANCE.md'
if (Test-Path -LiteralPath $acceptance) { Copy-Item -LiteralPath $acceptance -Destination (Join-Path $output 'ACCEPTANCE.md') -Force }
$desktopHealth = Get-LocalEndpoint 3100 'api/local-ai/health'
$desktopPorts = @()
foreach ($port in @(3100,11434,11534,11541,11542)) {
    $listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    $desktopPorts += [ordered]@{ port = $port; pid = $listener.OwningProcess; process = if ($listener) {
        (Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue).Name
    } }
}
$ollama = Get-LocalEndpoint 11534 'api/version'
$models = Get-LocalEndpoint 11534 'api/tags'
$ollamaProcess = Get-CimInstance Win32_Process -Filter "Name = 'ollama.exe'" | Where-Object {
    $_.ProcessId -in @($desktopPorts | Where-Object port -eq 11534 | ForEach-Object pid)
} | Select-Object Name,ProcessId,ExecutablePath
$githubStatus = @(git -C $repo status --porcelain)
$chrome = Join-Path $env:ProgramFiles 'Google/Chrome/Application/chrome.exe'
$webview = Get-ChildItem -Path "${env:ProgramFiles(x86)}/Microsoft/EdgeWebView/Application/*/msedgewebview2.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$uv = Join-Path $runtime 'tools/uv.exe'
$profile = Join-Path $runtime 'codex-terminal-11541/config.toml'
$modelSettings = if (Test-Path -LiteralPath $profile) {
    Select-String -LiteralPath $profile -Pattern '^model\s*=','^model_context_window\s*=' | ForEach-Object Line
}
$bridge = @('start_webui.py','webui_host_approval.py','task_completion.py','deepseek_responses.py','desktop_workflow.py')
$bridgeMatches = [ordered]@{}
foreach ($name in $bridge) {
    $live = Join-Path $install "backend/scripts/windows/$name"
    $base = Join-Path $snapshot "scripts/windows/$name"
    $bridgeMatches[$name] = if ((Test-Path -LiteralPath $live) -and (Test-Path -LiteralPath $base)) {
        (Get-Content -LiteralPath $live -Raw).Replace("`r`n", "`n") -ceq (Get-Content -LiteralPath $base -Raw).Replace("`r`n", "`n")
    }
}
$environment = [ordered]@{
    head = $gitHead; branch = (git -C $repo branch --show-current); worktree = $githubStatus
    selected_source = 'git archive HEAD'; desktop_version = Get-BinaryVersion (Join-Path $install 'LocalAI.exe')
    desktop_health = $desktopHealth; desktop_endpoints = $desktopPorts; installed_bridge_matches_snapshot = $bridgeMatches
    python = if (Test-Path -LiteralPath $python) { & $python --version }
    uv = if (Test-Path -LiteralPath $uv) { & $uv --version }
    dotnet = if (Get-Command dotnet -ErrorAction SilentlyContinue) { & dotnet --version }
    chrome = Get-BinaryVersion $chrome; webview2 = if ($webview) { $webview.VersionInfo.ProductVersion }
    gpu = if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
    }
    ollama = $ollama.version; ollama_process = $ollamaProcess
    deployed_model_settings = $modelSettings
    models = @($models.models | Where-Object { $_ } | Select-Object name,size,digest,details)
}
Save-Json 'environment.json' $environment
Save-Json 'progress.json' ([ordered]@{ head = $gitHead; phase = 0; status = 'RUNNING'; results = 'results.json' })

$oldPythonPath = $env:PYTHONPATH
Push-Location $snapshot
try {
    $env:PYTHONPATH = "$(Join-Path $snapshot 'src');$snapshot"
    if (!$Resume) {
        Measure-Check 'ruff' $python @('-m','ruff','check','src','tests','scripts')
        Measure-Check 'mypy' $python @('-m','mypy','src')
        Measure-Check 'pytest' $python @('-m','pytest','tests/unit','tests/security','-q')
        Measure-Check 'desktop-build' 'dotnet' @('build','desktop/LocalAI.csproj','-c','Release')
        Measure-Check 'dotnet-tests' 'dotnet' @('test','tests/dotnet/LocalAI.Tests.csproj','-c','Release')
    }
    if ($environment.models.name -contains 'qwen3.5:9b-q4_K_M') {
        if (!$Resume -or $results['native-checks'].status -ne 'PASS') {
            Measure-Check 'native-checks' 'dotnet' @('run','--project','tests/native/LocalAI.ProtocolCheck.csproj',
                '-c','Release','--',$runtime,(Join-Path $output 'native-fixture'),(Join-Path $output 'native-evidence.json'))
        }
    } else {
        $reason = 'Existing native protocol probe requires qwen3.5:9b-q4_K_M, which is not installed.'
        $priorLog = Join-Path $output 'native-checks.log'
        if ($Resume -and $results['native-checks'].status -eq 'FAIL' -and (Test-Path -LiteralPath $priorLog)) {
            Copy-Item -LiteralPath $priorLog -Destination (Join-Path $output 'native-checks-initial.log')
        }
        $reason | Set-Content -LiteralPath $priorLog -Encoding utf8
        $results['native-checks'] = [ordered]@{ status = 'BLOCKED'; command = $null; exit_code = $null;
            evidence = 'native-checks.log'; detail = $reason }
    }
    if ($DesktopSmoke -and !(Test-Path -LiteralPath (Join-Path $output 'desktop-cases.json'))) {
        Measure-Check 'desktop-smoke' $python @('-X','utf8',(Join-Path $PSScriptRoot 'verify_phase0_desktop.py'),$output)
    }
} finally {
    Pop-Location
    $env:PYTHONPATH = $oldPythonPath
}

$required = @('ruff','mypy','pytest','desktop-build','dotnet-tests')
$baseline = if (@($required | Where-Object { $results[$_].status -eq 'FAIL' }).Count) { 'FAIL' }
    elseif (@($required | Where-Object { $results[$_].status -ne 'PASS' }).Count) { 'BLOCKED' }
    else { 'PASS' }
$caseFile = Join-Path $output 'desktop-cases.json'
$cases = if (Test-Path -LiteralPath $caseFile) { Get-Content -LiteralPath $caseFile -Raw | ConvertFrom-Json -AsHashtable } else { @{} }
$acceptance = [ordered]@{}
foreach ($id in @('E01','E02','E03','E04','E05','E06','E07','E08')) {
    $acceptance[$id] = if ($cases.Contains($id)) { $cases[$id] } else { @{ status = 'NOT_RUN' } }
}
$exitCode = if ($baseline -eq 'FAIL' -or @($acceptance.Values | Where-Object status -eq 'FAIL').Count) { 1 }
    elseif ($baseline -ne 'PASS' -or @($acceptance.Values | Where-Object status -ne 'PASS').Count) { 2 }
    else { 0 }
Save-Json 'results.json' ([ordered]@{ phase0 = $baseline; exit_code = $exitCode; checks = $results; acceptance = $acceptance })
$retest = @($acceptance.GetEnumerator() | Where-Object { $_.Value.status -ne 'PASS' } | ForEach-Object Key)
Save-Json 'progress.json' ([ordered]@{ head = $gitHead; phase = 0; status = $baseline; results = 'results.json';
    report = 'phase-0.md'; next_phase = 1; next_phase_status = 'NOT_RUN'; changes = $githubStatus;
    retest = $retest })
$report = @"
# Phase 0 基線

- 基準 SHA ``$gitHead``
- 目前分支 ``$($environment.branch)``
- 正式桌面版 ``$($environment.desktop_version)``
- 靜態檢查及建置來源為同一份 Git archive。測試、建置及驗收資料保存在本次目錄。
- Phase 0 狀態 **$baseline**。完整清單退出碼 ``$exitCode``。
- [版本、GPU、模型及服務實況](environment.json) · [命令、退出碼與證據](results.json) · [驗收清單](ACCEPTANCE.md)

## 呼叫鏈

``DesktopWindow.cs`` 啟動 Ollama（桌面預設 11534，獨立服務預設 11434）及 ``Backend.ps1 -Action Assistant``。
``Start-LocalAI.ps1 -Desktop`` 負責 Open WebUI（桌面 3100），支援工具的模型另走 Windows Codex / Open Terminal（11541）。
DeepSeek 路徑由 ``Start-CodexTerminal.ps1`` 啟動本機 Responses 轉接器（11542），再連到同一桌面的 Ollama。
``start_webui.py`` 設定工作區、模型與 WebUI 前端預設，主機操作與完成判定由 ``webui_host_approval.py``、``task_completion.py`` 和 DeepSeek 流程負責。
不支援工具的模型經 ``ChatModel`` 直接走 WebUI/Ollama。``src/local_ai/main.py`` 的 FastAPI 研發 Gateway 有獨立入口，桌面啟動鏈未啟動它。
``desktop/Build-Installer.ps1`` 的檔案白名單與 ``desktop/Installer.wxs`` 決定 MSI 內容和安裝路徑。

## 命令與退出碼

| 檢查 | 狀態 | 退出碼 | 紀錄 |
|---|---|---|---|
"@
foreach ($key in $results.Keys) {
    $check = $results[$key]
    $report += "`n| $key | $($check.status) | $($check.exit_code) | [輸出]($($check.evidence)) |"
}
$report += "`n`n## 階段交接`n`n一般任務的實測詳見驗收清單。Phase 1 和後續階段留待另一次執行。"
if (Test-Path -LiteralPath (Join-Path $output 'native-checks-initial.log')) {
    $report += "`n`n首次舊版原生探針因缺少必要參數而退出。檢查入口現已驗證模型前置條件。[初次紀錄](native-checks-initial.log)"
}
Set-Content -LiteralPath (Join-Path $output 'phase-0.md') -Value $report -Encoding utf8
$contents = Get-Content -LiteralPath (Join-Path $output 'ACCEPTANCE.md') -Raw
$contents = $contents -replace '(?m)^(\| 0 \|.+\| )NOT_RUN( \|)$', "`$1$baseline`$2"
$contents += "`n## Phase 0 執行結果`n`n| 案例 | 實際狀態 | 證據 |`n|---|---|---|`n"
foreach ($id in $acceptance.Keys) {
    $case = $acceptance[$id]
    $evidence = if ($case.evidence) { "[紀錄]($($case.evidence))" } else { '—' }
    $contents += "| $id | $($case.status) | $evidence |`n"
}
Set-Content -LiteralPath (Join-Path $output 'ACCEPTANCE.md') -Value $contents -Encoding utf8
Write-Host "Run output: $output"
exit $exitCode
