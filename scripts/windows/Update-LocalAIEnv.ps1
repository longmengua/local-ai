[CmdletBinding(SupportsShouldProcess)]
param([Parameter(Mandatory)][string]$Path)

$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $Path -Force
if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'The .env path must be a regular file.'
}

$keys = @{
    EAEP_MODE = 'LOCAL_AI_MODE'
    EAEP_PROVIDER = 'LOCAL_AI_PROVIDER'
    EAEP_TIMEOUT = 'LOCAL_AI_TIMEOUT'
    EAEP_CONCURRENCY = 'LOCAL_AI_CONCURRENCY'
    EAEP_TEST_MODEL = 'LOCAL_AI_TEST_MODEL'
}
$contents = [IO.File]::ReadAllText($file.FullName)
# Match a complete assignment so a line in a multiline quoted value stays intact.
$assignment = [regex]@'
(?im)^(?<prefix>[ \t]*(?:export[ \t]+)?)(?<key>[A-Z_][A-Z0-9_]*|'[^'\r\n]*')(?<value>[ \t]*=[ \t]*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\r\n]*)(?:[ \t]*(?:\#[^\r\n]*)?)?)(?=\r?$)
'@
$present = @{}
foreach ($match in $assignment.Matches($contents)) { $present[$match.Groups['key'].Value.Trim("'")] = $true }
foreach ($key in $keys.Keys) {
    if ($present.ContainsKey($key) -and $present.ContainsKey($keys[$key])) {
        throw "Duplicate configuration names for $($keys[$key]). Resolve the duplicate before migrating."
    }
}
$updated = $assignment.Replace($contents, {
    param($match)
    $name = $match.Groups['key'].Value
    $bareName = $name.Trim("'")
    if ($keys.ContainsKey($bareName)) {
        $updatedName = if ($name.StartsWith("'")) { "'" + $keys[$bareName] + "'" } else { $keys[$bareName] }
        return $match.Groups['prefix'].Value + $updatedName + $match.Groups['value'].Value
    }
    return $match.Value
})
if ($updated -ceq $contents -or !$PSCmdlet.ShouldProcess($file.FullName, 'Rename Local AI settings')) { return }
$temporary = Join-Path $file.DirectoryName ('.env-migration-' + [guid]::NewGuid().ToString('N'))
try {
    [IO.File]::WriteAllText($temporary, $updated, [Text.UTF8Encoding]::new($false))
    [IO.File]::Replace($temporary, $file.FullName, [NullString]::Value)
} finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
}
