<#
    .SYNOPSIS
    Runs the fixed V2 validation benchmark through the local Codex profile and
    writes a machine-derived metric record.

    .DESCRIPTION
    The task prompt in benchmarks/task-prompt.md is byte-identical between the
    "before" and "after" runs; only the environment differs. Everything measured
    comes from the `codex exec --json` event stream, not from the agent's prose.

    The run is read-only by construction:
      * sandbox mode read-only,
      * approval policy never, so nothing can escalate mid-run,
      * the task forbids touching the Paper server or any Slimefun JAR, and
      * parse-benchmark.mjs flags any such command as a constraint violation.

    .EXAMPLE
    pwsh -NoProfile -File .\Invoke-V2Benchmark.ps1 -Label before
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('before', 'after')][string]$Label,
    [string]$CodexProfile = 'local',
    [string]$WorkingRoot = $ObsfPaths.ProjectRoot,
    [int]$TimeoutSeconds = 1800,
    # Benchmark state lives OUTSIDE the working root on purpose. The first
    # attempt kept ground-truth.json inside D:\OB-SF-Subclass and the agent read
    # it, citing the answer key as a source. Previous runs' last-message.txt
    # would leak answers the same way. The read-only Codex sandbox denies
    # %LOCALAPPDATA%, which keeps all of it out of reach.
    [string]$StateRoot = (Join-Path $env:LOCALAPPDATA 'OBSF-AgentEnvV2\benchmarks')
)

. (Join-Path $PSScriptRoot '..\lib\Preamble.ps1')
. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

$root       = Split-Path -LiteralPath $PSScriptRoot
$benchDir   = Join-Path $root 'benchmarks'
$promptPath = Join-Path $benchDir 'task-prompt.md'
$gtPath     = Join-Path $StateRoot 'ground-truth.json'

if ($StateRoot -like "$WorkingRoot*") {
    throw "StateRoot must be outside the working root, otherwise the agent can read the answer key: $StateRoot"
}
if (-not (Test-Path -LiteralPath $StateRoot)) { New-Item -ItemType Directory -Path $StateRoot -Force | Out-Null }

foreach ($required in @($promptPath, $gtPath)) {
    if (-not (Test-Path -LiteralPath $required)) { throw "Missing benchmark input: $required" }
}

$codex = $ObsfPaths.CodexExe
if (-not (Test-Path -LiteralPath $codex)) { throw "Codex CLI not found at $codex" }

# Fresh, timestamped output set. Never reuse a run directory.
$stamp  = (Get-Date).ToString('yyyyMMdd-HHmmssfff')
$runDir = Join-Path $StateRoot ("{0}-{1}" -f $stamp, $Label)
if (Test-Path -LiteralPath $runDir) { throw "Run directory already exists: $runDir" }
New-Item -ItemType Directory -Path $runDir -Force | Out-Null

$eventsPath  = Join-Path $runDir 'events.jsonl'
$stderrPath  = Join-Path $runDir 'cli.stderr.log'
$lastMsgPath = Join-Path $runDir 'last-message.txt'
$runPath     = Join-Path $runDir 'run.json'
$metricsPath = Join-Path $runDir 'metrics.json'

# Record the exact environment this run saw, so a later comparison is auditable.
$envState = Get-ObsfPreambleState
$skillRootsProbe = Join-Path $runDir 'prompt-input.json'

$promptBytes  = (Get-Item -LiteralPath $promptPath).Length
$promptSha    = (Get-FileHash -LiteralPath $promptPath -Algorithm SHA256).Hash

# The prompt is delivered on stdin, not as an argv element. Passing a multi-line
# prompt through -ArgumentList lets PowerShell word-split it, which Codex then
# rejects as unexpected positional arguments. '-' tells `codex exec` to read the
# instructions from stdin.
$arguments = @(
    'exec'
    '-p', $CodexProfile
    '-C', $WorkingRoot
    '-s', 'read-only'
    '--json'
    '-o', $lastMsgPath
    '--skip-git-repo-check'
    '-'
)

Write-Host "[$Label] profile=$CodexProfile sandbox=read-only root=$WorkingRoot"
Write-Host "[$Label] prompt sha256=$promptSha ($promptBytes bytes)"
Write-Host "[$Label] run dir=$runDir"

# Capture the model-visible prompt for this profile alongside the run, so the
# context cost of the environment under test is recorded with its own results.
& $codex -p $CodexProfile -C $WorkingRoot debug prompt-input 'probe' *> $skillRootsProbe
$promptInputExit = $LASTEXITCODE

$exitCode  = $null
$completed = $false
$startedAt = Get-Date

$proc = Start-Process -FilePath $codex -ArgumentList $arguments `
    -RedirectStandardInput $promptPath `
    -RedirectStandardOutput $eventsPath -RedirectStandardError $stderrPath `
    -NoNewWindow -PassThru
if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
    try { $proc.Kill($true) } catch { }
    $finishedAt = Get-Date
    $timedOut   = $true
} else {
    $finishedAt = Get-Date
    $timedOut   = $false
}
$completed = -not $timedOut
$exitCode  = if ($completed) { $proc.ExitCode } else { $null }

$wall = [math]::Round(($finishedAt - $startedAt).TotalSeconds, 2)

$run = [ordered]@{
    label            = $Label
    profile          = $CodexProfile
    sandbox          = 'read-only'
    workingRoot      = $WorkingRoot
    model            = $null   # filled from the event stream by the parser if present
    startedAt        = $startedAt.ToUniversalTime().ToString('o')
    finishedAt       = $finishedAt.ToUniversalTime().ToString('o')
    wallClockSeconds = $wall
    completed        = $completed
    timedOut         = $timedOut
    exitCode         = $exitCode
    promptSha256     = $promptSha
    promptBytes      = $promptBytes
    codexExe         = $codex
    codexVersion     = (& $codex --version 2>&1 | Select-Object -First 1)
    promptInputBytes = if (Test-Path -LiteralPath $skillRootsProbe) { (Get-Item -LiteralPath $skillRootsProbe).Length } else { $null }
    promptInputExit  = $promptInputExit
    environment      = $envState
}
$run | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $runPath -Encoding utf8NoBOM

Write-Host "[$Label] wall=${wall}s completed=$completed exitCode=$exitCode"

& $ObsfPaths.NodeExe (Join-Path $PSScriptRoot 'parse-benchmark.mjs') `
    $eventsPath $lastMsgPath $gtPath $runPath $metricsPath
$parseExit = $LASTEXITCODE
if ($parseExit -ne 0) { throw "parse-benchmark.mjs failed with exit $parseExit" }

Write-Host "[$Label] metrics=$metricsPath"
[pscustomobject]@{ Label = $Label; RunDir = $runDir; WallClockSeconds = $wall; ExitCode = $exitCode; Metrics = $metricsPath }
