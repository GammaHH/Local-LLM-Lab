<#
    .SYNOPSIS
    Parses every V2 PowerShell file and every V2 JavaScript file without
    executing any of them, and fails on the first syntax error.

    .DESCRIPTION
    Added because a `try/catch` used as an expression inside a hashtable passed
    review but failed at parse time, which wasted a benchmark launch. Run this
    before any script in this directory is executed.
#>
[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

$root    = Split-Path -LiteralPath $PSScriptRoot
$results = [System.Collections.Generic.List[object]]::new()

foreach ($file in Get-ChildItem -LiteralPath $root -Recurse -File -Include '*.ps1', '*.psm1') {
    $tokens = $null
    $errors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile(
        $file.FullName, [ref]$tokens, [ref]$errors)
    $results.Add([pscustomobject]@{
        File   = $file.FullName.Substring($root.Length + 1)
        Kind   = 'powershell'
        Errors = $errors.Count
        First  = if ($errors.Count) { "$($errors[0].Extent.StartLineNumber): $($errors[0].Message)" } else { '' }
    })
}

# The AST parser accepts some constructs that fail at runtime, because `if` in
# an operand position parses as a command name. Both of these shipped past a
# clean parse and failed only when executed, so they are checked textually.
$runtimeTraps = @(
    # Written as a non-capturing alternation so this pattern does not match
    # itself when the gate scans its own source.
    @{ Pattern = '\((?:if|try)\s'; Message = 'if/try used as an operand; resolve the branch into a variable first' }
    # Added 2026-12-03. A de-hardcoding pass left five scripts assigning a bare
    # `.CodexExe` property access: the variable in front of the dot had been
    # eaten. A leading-dot token parses cleanly as a dot-sourced command name,
    # so the AST gate passed all five and every one of them failed at runtime
    # with "無法將 '.CodexExe' 字詞辨識為 Cmdlet". Assigning a bare property
    # access is never intended here. This comment deliberately avoids writing
    # the offending form out, so the gate does not flag its own source.
    @{ Pattern = '=\s*\.[A-Za-z]'; Message = 'assignment of a bare property access; the variable before the dot is missing' }
)
foreach ($file in Get-ChildItem -LiteralPath $root -Recurse -File -Include '*.ps1', '*.psm1') {
    $text = Get-Content -LiteralPath $file.FullName -Raw
    foreach ($trap in $runtimeTraps) {
        $hits = [regex]::Matches($text, $trap.Pattern)
        if ($hits.Count) {
            $results.Add([pscustomobject]@{
                File   = $file.FullName.Substring($root.Length + 1)
                Kind   = 'runtime-trap'
                Errors = $hits.Count
                First  = $trap.Message
            })
        }
    }
}

$node = $ObsfPaths.NodeExe
foreach ($file in Get-ChildItem -LiteralPath $root -Recurse -File -Include '*.mjs', '*.cjs', '*.js') {
    $stderr = & $node --check $file.FullName 2>&1
    $ok     = $LASTEXITCODE -eq 0
    $results.Add([pscustomobject]@{
        File   = $file.FullName.Substring($root.Length + 1)
        Kind   = 'javascript'
        Errors = if ($ok) { 0 } else { 1 }
        First  = if ($ok) { '' } else { ($stderr | Select-Object -First 1) -join ' ' }
    })
}

$results | Sort-Object Kind, File | Format-Table -AutoSize | Out-String -Width 200 | Write-Host

$bad = @($results | Where-Object Errors -gt 0)
if ($bad.Count) {
    Write-Host "SYNTAX FAILED: $($bad.Count) file(s)"
    exit 1
}
if ($results.Count -eq 0) {
    # Parsing nothing is not a pass. An empty result means the discovery itself
    # broke, which is how this gate first reported a false "SYNTAX OK".
    Write-Host 'SYNTAX FAILED: no files were parsed; check the search root'
    exit 2
}
Write-Host "SYNTAX OK: $($results.Count) file(s) parsed, 0 errors"
exit 0
