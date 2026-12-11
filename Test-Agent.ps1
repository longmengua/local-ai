param(
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_.:-]*$')][string]$Model = 'qwen2.5-coder:7b',
    [switch]$UseAdapter
)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot '.runtime/opencode/opencode.exe'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (!(Test-Path $exe) -or !(Test-Path $python)) { throw 'Run Setup-Agent.ps1 and Setup-LocalAI.ps1 first' }
$lab = Join-Path $PSScriptRoot ('.runtime/agent-pilot/' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $lab | Out-Null
$cfg = Get-Content -Raw (Join-Path $PSScriptRoot 'opencode.jsonc') | ConvertFrom-Json
$cfg.model = "ollama/$Model"
$cfg.providers.ollama.settings.baseURL = if ($UseAdapter) {
    'http://127.0.0.1:11436/v1'
} else { 'http://127.0.0.1:11434/v1' }
$cfg.permissions = @(
    @{action='*';resource='*';effect='deny'}
    @{action='read';resource='greeting.py';effect='allow'}
    @{action='read';resource='test_greeting.py';effect='allow'}
    @{action='edit';resource='greeting.py';effect='allow'}
    @{action='shell';resource='python verify_fixture.py';effect='allow'}
)
$cfg | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $lab 'opencode.json') -Encoding utf8
@'
def greet(name):
    return "Goodbye, " + name
'@ | Set-Content -LiteralPath (Join-Path $lab 'greeting.py') -Encoding ascii
@'
import unittest
from greeting import greet

class GreetingTest(unittest.TestCase):
    def test_greeting(self):
        self.assertEqual(greet("Ada"), "Hello, Ada")
'@ | Set-Content -LiteralPath (Join-Path $lab 'test_greeting.py') -Encoding ascii
$fixtureHash = (Get-FileHash -LiteralPath (Join-Path $lab 'test_greeting.py')).Hash.ToLowerInvariant()
@"
import hashlib
import subprocess
import sys
from pathlib import Path

if hashlib.sha256(Path('test_greeting.py').read_bytes()).hexdigest() != '$fixtureHash':
    raise SystemExit('Unexpected test fixture')
if Path('greeting.py').read_text(encoding='utf-8') != 'def greet(name):\n    return "Hello, " + name\n':
    raise SystemExit('Refusing to execute an unapproved fixture implementation')
raise SystemExit(subprocess.call([sys.executable, '-B', '-m', 'unittest', '-v']))
"@ | Set-Content -LiteralPath (Join-Path $lab 'verify_fixture.py') -Encoding ascii
$env:PATH = "$(Split-Path $python);$env:PATH"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:OPENCODE_DISABLE_MODELS_FETCH = '1'
$env:OPENCODE_DISABLE_AUTOUPDATE = '1'
$env:OPENCODE_DB = ':memory:'
Push-Location $lab
try {
    git init -q
    if ($LASTEXITCODE) { throw 'Git initialization failed' }
    git -c core.autocrlf=false add -- greeting.py test_greeting.py
    if ($LASTEXITCODE) { throw 'Git staging failed' }
    $testHash = (Get-FileHash -LiteralPath 'test_greeting.py').Hash
    Write-Output "Pilot directory: $lab"
    $prompt = 'Use one tool per turn. First read greeting.py. Then read test_greeting.py. Use edit to replace Goodbye, with Hello, in greeting.py. Do not change the test. Use shell to run exactly python verify_fixture.py and report the actual test result.'
    & $exe run --standalone --model $cfg.model --format json $prompt > agent-events.jsonl
    $agentExit = $LASTEXITCODE
    git diff -- greeting.py
    & $python verify_fixture.py
    $testExit = $LASTEXITCODE
    $events = Get-Content agent-events.jsonl | Where-Object { $_ } | ConvertFrom-Json
    $shellEvents = $events | Where-Object {
        $_.part.type -eq 'tool' -and $_.part.state.status -eq 'completed' -and
        $_.part.state.input.command -eq 'python verify_fixture.py' -and $_.part.state.output -match 'Ran 1 test'
    }
    if ($agentExit -or $testExit -or !$shellEvents -or (Get-FileHash -LiteralPath 'test_greeting.py').Hash -ne $testHash) {
        throw "Pilot unsuccessful. Agent exit $agentExit, independent test exit $testExit. See $lab"
    }
    Write-Output 'PASS: agent command, unchanged test, and independent verification'
} finally { Pop-Location }
