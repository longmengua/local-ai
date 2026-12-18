param([Parameter(Mandatory)][ValidateSet('Core','Codex','Setup','Ollama','Assistant','WebView','Migrate')][string]$Action)

$ErrorActionPreference = 'Stop'
if ($Action -eq 'Migrate') {
    & (Join-Path $PSScriptRoot 'migration/Migrate-LocalAI.ps1') -DestinationInstallRoot (Split-Path $PSScriptRoot) -DesktopHosted -Confirm:$false
    return
}
$runtime = Join-Path $PSScriptRoot '.runtime'
$curl = Join-Path $env:SystemRoot 'System32/curl.exe'
$tar = Join-Path $env:SystemRoot 'System32/tar.exe'
New-Item -ItemType Directory -Force -Path $runtime | Out-Null

function Install-Release($Name, $Uri, $Sha256, $Executable) {
    $destination = Join-Path $runtime $Name
    if (Test-Path -LiteralPath (Join-Path $destination $Executable)) { return }

    $cache = Join-Path $runtime 'downloads'
    New-Item -ItemType Directory -Force -Path $cache | Out-Null
    $archive = Join-Path $cache ([IO.Path]::GetFileName([uri]$Uri))
    if (!(Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $Sha256) {
        Write-Output "Downloading $Name"
        & $curl --fail --location --silent --show-error --retry 3 --connect-timeout 20 --max-time 3600 --output "$archive.partial" $Uri
        if ($LASTEXITCODE) { throw "$Name download failed (curl $LASTEXITCODE)." }
        if ((Get-FileHash -LiteralPath "$archive.partial").Hash -ne $Sha256) { throw "$Name download checksum did not match." }
        Move-Item -Force -LiteralPath "$archive.partial" -Destination $archive
    }
    Write-Output "Extracting $Name"
    $temporary = Join-Path $cache ([guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temporary | Out-Null
    try {
        & $tar -xf $archive -C $temporary
        if ($LASTEXITCODE) { throw "$Name extraction failed (tar $LASTEXITCODE)." }
        $source = $temporary
        if (!(Test-Path -LiteralPath (Join-Path $source $Executable))) {
            $source = Get-ChildItem -LiteralPath $temporary -Directory |
                Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName $Executable) } |
                Select-Object -First 1 -ExpandProperty FullName
            if (!$source) { throw "The $Name release did not contain $Executable." }
        }
        $sourcePath = [IO.Path]::GetFullPath($source)
        $cachePath = [IO.Path]::GetFullPath($cache) + [IO.Path]::DirectorySeparatorChar
        $destinationPath = [IO.Path]::GetFullPath($destination)
        if (!$sourcePath.StartsWith($cachePath, [StringComparison]::OrdinalIgnoreCase) -or
            [IO.Path]::GetDirectoryName($destinationPath) -ne [IO.Path]::GetFullPath($runtime)) {
            throw 'Invalid runtime package paths.'
        }
        # Publish the complete verified package with one rename.
        [IO.Directory]::Move($sourcePath, $destinationPath)
        Remove-Item -LiteralPath $archive
    } finally {
        if ((Test-Path -LiteralPath $temporary) -and
            [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($temporary)) -eq [IO.Path]::GetFullPath($cache)) {
            Remove-Item -LiteralPath $temporary -Recurse -Force
        }
    }
}

function Install-Ollama {
    Install-Release ollama 'https://github.com/ollama/ollama/releases/download/v0.40.21/ollama-windows-amd64.zip' 'fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130' 'ollama.exe'
}

function Install-Codex {
    Install-Release codex 'https://github.com/openai/codex/releases/download/rust-v0.174.0-alpha.17/codex-package-x86_64-pc-windows-msvc.tar.gz' 'a67d0685617c48b262bc14c80902b7a17ba59ac2609b4db5a91adb65209c6bbf' 'bin/codex.exe'
}

switch ($Action) {
    'Core' { Install-Ollama }
    'Codex' { Install-Codex }
    'Setup' {
        Install-Release tools 'https://github.com/astral-sh/uv/releases/download/0.13.13/uv-x86_64-pc-windows-msvc.zip' 'b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a' 'uv.exe'
        Install-Ollama
        Install-Codex
        Write-Output 'Installing Python, Open WebUI and Open Terminal'
        & (Join-Path $PSScriptRoot 'Setup-LocalAI.ps1')
        [IO.File]::WriteAllText((Join-Path $runtime 'desktop-setup-v1'), 'ready')
    }
    'Ollama' {
        $env:OLLAMA_HOST = "127.0.0.1:$env:LOCAL_AI_OLLAMA_PORT"
        $env:OLLAMA_NO_CLOUD = '1'
        # Ollama's OpenAI-compatible Responses API uses this server-side default.
        $env:OLLAMA_CONTEXT_LENGTH = '16384'
        # The selected folder can be shared with another Ollama installation.
        $env:OLLAMA_NOPRUNE = '1'
        & (Join-Path $runtime 'ollama/ollama.exe') serve
        exit $LASTEXITCODE
    }
    'Assistant' {
        $env:LOCAL_AI_CODEX_EXE = Join-Path $runtime 'codex/bin/codex.exe'
        $options = @{ NoWindow = $true; Desktop = $true; Workspace = $env:LOCAL_AI_WORKSPACE }
        if ($env:LOCAL_AI_MODEL_SUPPORTS_TOOLS -eq '0') {
            $options.ChatModel = $env:LOCAL_AI_SELECTED_MODEL
        } else {
            $options.CodexModel = $env:LOCAL_AI_SELECTED_MODEL
            $options.CodexContext = [int]$env:LOCAL_AI_SELECTED_CONTEXT
        }
        & (Join-Path $PSScriptRoot 'Start-LocalAI.ps1') @options
    }
    'WebView' {
        $installer = Join-Path $runtime 'MicrosoftEdgeWebView2Setup.exe'
        & $curl --fail --location --silent --show-error --retry 3 --connect-timeout 20 --max-time 300 --output $installer 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'
        if ($LASTEXITCODE) { throw 'WebView2 download failed.' }
        $signature = Get-AuthenticodeSignature -LiteralPath $installer
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'CN=Microsoft Corporation(?:,|$)') {
            throw 'The WebView2 installer did not have a valid Microsoft signature.'
        }
        $setup = Start-Process -FilePath $installer -ArgumentList '/silent','/install' -WindowStyle Hidden -PassThru -Wait
        if ($setup.ExitCode) { throw "WebView2 install failed ($($setup.ExitCode))." }
        Remove-Item -LiteralPath $installer
    }
}
