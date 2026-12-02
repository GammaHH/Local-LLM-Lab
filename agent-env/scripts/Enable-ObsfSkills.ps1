<#
    .SYNOPSIS
    Activates the V2 skills for this project by linking them into the
    repository-scoped skill root, and verifies Codex actually discovered them.

    .DESCRIPTION
    Canonical skill sources stay in the repository at
    開發資料\local-agent-env-v2\skills\. This script links each one into
    D:\OB-SF-Subclass\.agents\skills\, which the measured skill-root table of
    this Codex build lists as root r4. That root is scanned only when the
    working directory is inside this repository, so activation cannot leak into
    other projects.

    Profile-scoped skill isolation does not exist in Codex 0.171: the skill
    roots are fixed and `[[skills.config]]` can only enable or disable a skill
    that was already discovered, with no key to add a root. Activation is
    therefore explicit and reversible rather than profile-bound, and
    Measure-SkillContext.ps1 records the context cost for both profiles so the
    cloud profile's exposure is measured rather than assumed.

    No global Codex configuration is touched. Nothing outside this repository
    and the repository-scoped skill root is written.
#>
[CmdletBinding()]
param(
    [string]$SkillRoot = $ObsfPaths.SkillActivationDir,
    [switch]$ForceCopy
)

. (Join-Path $PSScriptRoot '..\lib\Preamble.ps1')
. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

$root      = Split-Path -LiteralPath $PSScriptRoot
$sourceDir = Join-Path $root 'skills'
$statePath = Join-Path (Join-Path $root 'evidence') 'skill-activation-state.json'

if (-not (Test-Path -LiteralPath $sourceDir)) { throw "No canonical skill sources at $sourceDir" }
if (-not (Test-Path -LiteralPath $SkillRoot)) { throw "Skill root does not exist: $SkillRoot" }

$sources = @(Get-ChildItem -LiteralPath $sourceDir -Directory |
    Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'SKILL.md') })
if ($sources.Count -eq 0) { throw "No skill directories containing SKILL.md under $sourceDir" }

$installed = [System.Collections.Generic.List[object]]::new()

foreach ($s in $sources) {
    $target = Join-Path $SkillRoot $s.Name

    if (Test-Path -LiteralPath $target) {
        $existing = Get-Item -LiteralPath $target -Force
        # Only ever replace something this script created. Anything else is
        # someone else's skill and is left untouched.
        if ($existing.LinkType -or (Test-Path -LiteralPath (Join-Path $target '.obsf-activated'))) {
            Remove-Item -LiteralPath $target -Recurse -Force
        } else {
            throw "Refusing to replace an unmanaged skill directory: $target"
        }
    }

    $method = $null
    if (-not $ForceCopy) {
        try {
            New-Item -ItemType SymbolicLink -Path $target -Target $s.FullName -ErrorAction Stop | Out-Null
            $method = 'symlink'
        } catch {
            # Creating a symlink needs Developer Mode or elevation. Falling back
            # to a copy is expected, not an error, but it means edits to the
            # canonical source need a re-run of this script.
            $method = $null
        }
    }
    if (-not $method) {
        Copy-Item -LiteralPath $s.FullName -Destination $target -Recurse -Force
        Set-Content -LiteralPath (Join-Path $target '.obsf-activated') `
            -Value "copied from $($s.FullName)" -Encoding utf8NoBOM
        $method = 'copy'
    }

    $skillMd = Join-Path $s.FullName 'SKILL.md'
    $installed.Add([ordered]@{
        name         = $s.Name
        source       = $s.FullName
        target       = $target
        method       = $method
        sourceSha256 = (Get-FileHash -LiteralPath $skillMd -Algorithm SHA256).Hash
        sourceBytes  = (Get-Item -LiteralPath $skillMd).Length
    })
    Write-Host ("activated {0,-28} via {1}" -f $s.Name, $method)
}

# ------------------------------------------------- verify actual discovery
# Installation is not success. Codex must list the skills in the model-visible
# prompt, otherwise the activation did nothing.
$codex = $ObsfPaths.CodexExe
$promptRaw = & $codex -p local -C $ObsfPaths.ProjectRoot debug prompt-input 'probe' 2>&1 | Out-String
$promptInputExit = $LASTEXITCODE

$discovered = @()
$missing    = @()
foreach ($i in $installed) {
    if ($promptRaw -match [regex]::Escape("- $($i.name):")) { $discovered += $i.name } else { $missing += $i.name }
}

$state = [ordered]@{
    schema          = 'obsf-skill-activation/v1'
    activatedAt     = (Get-Date).ToUniversalTime().ToString('o')
    skillRoot       = $SkillRoot
    canonicalSource = $sourceDir
    installed       = $installed
    verification    = [ordered]@{
        promptInputExitCode = $promptInputExit
        discovered          = $discovered
        missing             = $missing
        allDiscovered       = ($missing.Count -eq 0)
    }
}
$stateDir = Split-Path -LiteralPath $statePath
if (-not (Test-Path -LiteralPath $stateDir)) { New-Item -ItemType Directory -Path $stateDir -Force | Out-Null }
$state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $statePath -Encoding utf8NoBOM

Write-Host ''
Write-Host "state:      $statePath"
Write-Host "discovered: $($discovered.Count)/$($installed.Count)"
if ($missing.Count) {
    Write-Host "NOT DISCOVERED: $($missing -join ', ')"
    Write-Host 'Activation FAILED: Codex did not list every skill. Run Disable-ObsfSkills.ps1 and investigate.'
    exit 1
}
Write-Host 'Activation verified: every skill appears in the model-visible prompt.'
exit 0
