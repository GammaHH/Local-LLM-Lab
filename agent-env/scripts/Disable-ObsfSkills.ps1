<#
    .SYNOPSIS
    Rolls back Enable-ObsfSkills.ps1, removing only what it created.

    .DESCRIPTION
    Reads evidence/skill-activation-state.json and removes exactly the targets
    recorded there. A target that is neither a symlink nor marked with the
    .obsf-activated sentinel is left in place and reported, so an unmanaged
    skill directory can never be deleted by a rollback.

    Canonical sources in 開發資料\local-agent-env-v2\skills\ are never touched.
    Verifies afterwards that Codex no longer lists the skills.
#>
[CmdletBinding()]
param([switch]$SkipVerification)

. (Join-Path $PSScriptRoot '..\lib\Preamble.ps1')
. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

$root      = Split-Path -LiteralPath $PSScriptRoot
$statePath = Join-Path (Join-Path $root 'evidence') 'skill-activation-state.json'

if (-not (Test-Path -LiteralPath $statePath)) {
    Write-Host "No activation state at $statePath - nothing to roll back."
    exit 0
}

$state   = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
$removed = [System.Collections.Generic.List[object]]::new()
$kept    = [System.Collections.Generic.List[object]]::new()

foreach ($i in $state.installed) {
    $target = $i.target
    if (-not (Test-Path -LiteralPath $target)) {
        $kept.Add([ordered]@{ name = $i.name; target = $target; reason = 'already absent' })
        continue
    }
    $item      = Get-Item -LiteralPath $target -Force
    $isLink    = [bool]$item.LinkType
    $isSentinel = Test-Path -LiteralPath (Join-Path $target '.obsf-activated')

    if (-not ($isLink -or $isSentinel)) {
        $kept.Add([ordered]@{ name = $i.name; target = $target; reason = 'unmanaged directory; left in place' })
        Write-Host "KEPT      $($i.name): unmanaged, not removed"
        continue
    }

    Remove-Item -LiteralPath $target -Recurse -Force
    $removed.Add([ordered]@{ name = $i.name; target = $target; wasLink = $isLink })
    $how = 'copy'
    if ($isLink) { $how = 'symlink' }
    Write-Host ("removed   {0,-28} ({1})" -f $i.name, $how)
}

$result = [ordered]@{
    schema         = 'obsf-skill-rollback/v1'
    rolledBackAt   = (Get-Date).ToUniversalTime().ToString('o')
    statePath      = $statePath
    removed        = $removed
    kept           = $kept
}

if (-not $SkipVerification) {
    $codex = $ObsfPaths.CodexExe
    $promptRaw = & $codex -p local -C $ObsfPaths.ProjectRoot debug prompt-input 'probe' 2>&1 | Out-String
    $stillListed = @()
    foreach ($i in $state.installed) {
        if ($promptRaw -match [regex]::Escape("- $($i.name):")) { $stillListed += $i.name }
    }
    $result['verification'] = [ordered]@{
        promptInputExitCode = $LASTEXITCODE
        stillListed         = $stillListed
        clean               = ($stillListed.Count -eq 0)
    }
    if ($stillListed.Count) { Write-Host "STILL LISTED: $($stillListed -join ', ')" }
}

$outPath = Join-Path (Join-Path $root 'evidence') ((Get-Date).ToString('yyyyMMdd-HHmmssfff') + '-skill-rollback.json')
$result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $outPath -Encoding utf8NoBOM
Remove-Item -LiteralPath $statePath -Force

Write-Host ''
Write-Host "removed: $($removed.Count)  kept: $($kept.Count)"
Write-Host "evidence: $outPath"
if ($result.Contains('verification') -and -not $result['verification']['clean']) { exit 1 }
exit 0
