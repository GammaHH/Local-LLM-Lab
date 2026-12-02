<#
    .SYNOPSIS
    Measures what the installed skills cost in model-visible context, for both
    the local and the cloud profile.

    .DESCRIPTION
    Renders the model-visible prompt with `codex debug prompt-input` for each
    profile and measures the whole prompt plus the <skills_instructions> block
    in isolation. Run it before activation and again after, then diff the two
    records: that is the evidence that activation did not enlarge the cloud
    profile's default context.

    On units: bytes and characters here are exact. This script does not invent a
    token count - no offline tokenizer for the configured models is available on
    this machine. The authoritative token figures are the model-reported
    input_tokens captured per benchmark run in benchmarks/<stamp>-<label>/metrics.json.
    The byte and character deltas are what this script is for, and the skills
    budget Codex itself applies is a character budget.

    Read-only. Renders a prompt; sends no inference request.
#>
[CmdletBinding()]
param(
    [string[]]$Profiles = @('local', 'cloud'),
    [Parameter(Mandatory)][ValidateSet('baseline', 'post-activation')][string]$Phase,
    [string]$WorkingRoot = $ObsfPaths.ProjectRoot
)

. (Join-Path $PSScriptRoot '..\lib\Preamble.ps1')
. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

$root     = Split-Path -LiteralPath $PSScriptRoot
$evidence = Join-Path $root 'evidence'
if (-not (Test-Path -LiteralPath $evidence)) { New-Item -ItemType Directory -Path $evidence -Force | Out-Null }

$codex = $ObsfPaths.CodexExe
if (-not (Test-Path -LiteralPath $codex)) { throw "Codex CLI not found at $codex" }

$stamp   = (Get-Date).ToString('yyyyMMdd-HHmmssfff')
$records = [System.Collections.Generic.List[object]]::new()

foreach ($p in $Profiles) {
    $raw  = & $codex -p $p -C $WorkingRoot debug prompt-input 'probe' 2>&1 | Out-String
    $exit = $LASTEXITCODE

    # Keep the rendered prompt as evidence for this phase and profile.
    $rawPath = Join-Path $evidence ("{0}-prompt-input-{1}-{2}.json" -f $stamp, $Phase, $p)
    Set-Content -LiteralPath $rawPath -Value $raw -Encoding utf8NoBOM

    # prompt-input emits JSON, so the message text arrives with \n escapes.
    # Measure the decoded text, otherwise escape sequences are counted as
    # content and line-anchored patterns never match.
    $decoded = $raw
    try {
        $items = $raw | ConvertFrom-Json
        # Under Set-StrictMode 3.0 a missing property throws, and not every
        # prompt item has `content` (the cloud profile leads with an
        # additional_tools item), so every hop is checked before it is read.
        $parts = foreach ($item in $items) {
            if (-not $item.PSObject.Properties['content']) { continue }
            foreach ($c in $item.content) {
                if ($c -and $c.PSObject.Properties['text'] -and $c.text) { $c.text }
            }
        }
        if ($parts) { $decoded = ($parts -join "`n") }
    } catch {
        Write-Host "  (warning: could not parse prompt-input as JSON for profile $p; measuring raw text)"
    }
    $raw = $decoded

    # The skills block is delimited in the developer message. Measure it alone so
    # the skill cost is separated from everything else in the prompt.
    $skillsBlock  = ''
    $m = [regex]::Match($raw, '<skills_instructions>(?<body>.*?)</skills_instructions>', 'Singleline')
    if ($m.Success) { $skillsBlock = $m.Groups['body'].Value }

    # One "- name: description (file: rN/...)" line per listed skill.
    $listed = [regex]::Matches($skillsBlock, '(?m)^\s*-\s+(?<name>[A-Za-z0-9._-]+):\s') |
        ForEach-Object { $_.Groups['name'].Value }
    $roots = [regex]::Matches($skillsBlock, '`(?<k>r\d+)`\s*=\s*`(?<p>[^`]+)`') |
        ForEach-Object { [ordered]@{ key = $_.Groups['k'].Value; path = $_.Groups['p'].Value } }

    $records.Add([ordered]@{
        profile              = $p
        promptInputExitCode  = $exit
        promptBytes          = [Text.Encoding]::UTF8.GetByteCount($raw)
        promptChars          = $raw.Length
        skillsBlockPresent   = $m.Success
        skillsBlockBytes     = [Text.Encoding]::UTF8.GetByteCount($skillsBlock)
        skillsBlockChars     = $skillsBlock.Length
        listedSkillCount     = @($listed).Count
        listedSkills         = @($listed)
        skillRoots           = @($roots)
        obsfSkillsListed     = @($listed | Where-Object { $_ -like 'obsf-*' })
        rawPromptEvidence    = $rawPath
    })

    Write-Host ("{0,-6} prompt={1,7} B  skills-block={2,6} B  skills-listed={3,2}  obsf={4}" -f `
        $p, [Text.Encoding]::UTF8.GetByteCount($raw), [Text.Encoding]::UTF8.GetByteCount($skillsBlock),
        @($listed).Count, @($listed | Where-Object { $_ -like 'obsf-*' }).Count)
}

$out = [ordered]@{
    schema      = 'obsf-skill-context/v1'
    phase       = $Phase
    measuredAt  = (Get-Date).ToUniversalTime().ToString('o')
    workingRoot = $WorkingRoot
    unitsNote   = 'bytes and chars are exact; token counts come from benchmark metrics.json (model-reported input_tokens)'
    profiles    = $records
}

$outPath = Join-Path $evidence ("{0}-skill-context-{1}.json" -f $stamp, $Phase)
$out | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $outPath -Encoding utf8NoBOM
Write-Host ''
Write-Host "record: $outPath"
exit 0
