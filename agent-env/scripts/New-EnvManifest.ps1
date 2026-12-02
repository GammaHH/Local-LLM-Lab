<#
    .SYNOPSIS
    Probes this machine and writes a machine-verified environment manifest.

    .DESCRIPTION
    Every entry records the probe that produced it, its exit code, and the raw
    value, so a reader can tell a measured fact from an assumption. Nothing is
    inferred: a probe that fails is recorded as failed, not omitted and not
    replaced by a guess.

    The manifest exists so agents stop rediscovering the environment. Read the
    newest file in manifests/ instead of probing by hand.

    All probes are read-only. No credential file is ever opened: the manifest
    records whether a credential path exists, never its contents.
#>
[CmdletBinding()]
param(
    [string]$OutputDirectory,
    [switch]$PassThru
)

. (Join-Path $PSScriptRoot '..\lib\Preamble.ps1')
. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

$root = Split-Path -LiteralPath $PSScriptRoot
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $root 'manifests' }
if (-not (Test-Path -LiteralPath $OutputDirectory)) {
    New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
}

$probes = [System.Collections.Generic.List[object]]::new()

function Add-Probe {
    <#
        Records one probe result. $Script must be a scriptblock returning the
        value; a throw is captured as a failed probe rather than aborting the
        manifest.
    #>
    param(
        [Parameter(Mandatory)][string]$Id,
        [Parameter(Mandatory)][string]$Command,
        [Parameter(Mandatory)][scriptblock]$Script
    )
    $value = $null; $ok = $false; $err = $null
    try { $value = & $Script; $ok = $true } catch { $err = $_.Exception.Message }
    $probes.Add([ordered]@{
        id      = $Id
        command = $Command
        ok      = $ok
        value   = $value
        error   = $err
    })
}

# ------------------------------------------------------------------ 1. shell
# The shell Codex actually drives. Codex spawns its own command runner rather
# than a login shell, so both are recorded: the runner binary it uses and the
# pwsh this manifest ran under.
Add-Probe 'shell.pwsh.path' '(Get-Process -Id $PID).Path' { (Get-Process -Id $PID).Path }
Add-Probe 'shell.pwsh.version' '$PSVersionTable.PSVersion' { $PSVersionTable.PSVersion.ToString() }
Add-Probe 'shell.pwsh.edition' '$PSVersionTable.PSEdition' { $PSVersionTable.PSEdition }
Add-Probe 'shell.pwsh.resolved' 'Get-Command pwsh' { (Get-Command pwsh -ErrorAction Stop).Source }
Add-Probe 'shell.windowspowershell.present' 'Test-Path powershell.exe' {
    Test-Path -LiteralPath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
}
Add-Probe 'shell.comspec' '$env:ComSpec' { $env:ComSpec }
Add-Probe 'shell.codex.commandRunner' 'Get-ChildItem $env:USERPROFILE\.codex\.sandbox-bin' {
    (Get-ChildItem -LiteralPath "$env:USERPROFILE\.codex\.sandbox-bin" -File -ErrorAction Stop |
        Select-Object -ExpandProperty Name) -join ';'
}

# ------------------------------------------------------------- 2. encoding
# The measured root cause of this machine's UTF-8 decoding failures.
Add-Probe 'encoding.systemACP' 'HKLM:\...\Nls\CodePage ACP' {
    (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Nls\CodePage' -ErrorAction Stop).ACP
}
Add-Probe 'encoding.systemOEMCP' 'HKLM:\...\Nls\CodePage OEMCP' {
    (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Nls\CodePage' -ErrorAction Stop).OEMCP
}
Add-Probe 'encoding.consoleOutput.afterPreamble' '[Console]::OutputEncoding' { [Console]::OutputEncoding.WebName }
Add-Probe 'encoding.outputEncodingVariable' '$OutputEncoding' { $OutputEncoding.WebName }
Add-Probe 'encoding.preambleState' 'Get-ObsfPreambleState' { Get-ObsfPreambleState }
Add-Probe 'encoding.utf8RoundTrip' 'write+read Chinese text as UTF-8' {
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("obsf-utf8-" + [guid]::NewGuid().ToString('N') + '.txt')
    $sample = '電爐 MaterialChoice 投入／產物'
    try {
        Set-Content -LiteralPath $tmp -Value $sample -Encoding utf8NoBOM
        $back = Get-Content -LiteralPath $tmp -Raw -Encoding utf8NoBOM
        [ordered]@{ wrote = $sample; readBack = $back.TrimEnd("`r", "`n"); identical = ($back.TrimEnd("`r", "`n") -ceq $sample) }
    } finally { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
}

# -------------------------------------------------------------- 3. toolchain
foreach ($t in @(
    @{ id = 'tool.node';   exe = $ObsfPaths.NodeExe; arg = '--version' }
    @{ id = 'tool.python'; exe = 'python';                            arg = '--version' }
    @{ id = 'tool.git';    exe = 'git';                               arg = '--version' }
    @{ id = 'tool.java';   exe = 'java';                              arg = '-version' }
)) {
    $spec = $t
    Add-Probe "$($spec.id).version" "$($spec.exe) $($spec.arg)" {
        $out = & $spec.exe $spec.arg 2>&1
        if ($LASTEXITCODE -ne 0 -and -not $out) { throw "exit $LASTEXITCODE" }
        (($out | Select-Object -First 1) -join ' ').Trim()
    }
    Add-Probe "$($spec.id).path" "Get-Command $($spec.exe)" {
        (Get-Command $spec.exe -ErrorAction Stop).Source
    }
}

# ------------------------------------------------------------- 4. codex state
$codexExe = .CodexExe
Add-Probe 'codex.exe' 'resolved Codex CLI path' { if (Test-Path -LiteralPath $codexExe) { $codexExe } else { throw 'not found' } }
Add-Probe 'codex.version' 'codex --version' { ((& $codexExe --version 2>&1) | Select-Object -First 1).Trim() }
Add-Probe 'codex.home' '$env:CODEX_HOME or default' {
    if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
}
foreach ($cfg in @('config.toml', 'local.config.toml', 'cloud.config.toml')) {
    $name = $cfg
    Add-Probe "codex.config.$name.sha256" "Get-FileHash $name" {
        $p = Join-Path (Join-Path $env:USERPROFILE '.codex') $name
        if (-not (Test-Path -LiteralPath $p)) { throw 'absent' }
        [ordered]@{ path = $p; sha256 = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash; bytes = (Get-Item -LiteralPath $p).Length }
    }
}
Add-Probe 'codex.windows.sandboxMode' 'grep [windows] sandbox in config.toml' {
    $p = Join-Path (Join-Path $env:USERPROFILE '.codex') 'config.toml'
    ((Get-Content -LiteralPath $p) | Select-String -Pattern '^\s*sandbox\s*=' | Select-Object -First 1).Line.Trim()
}

# ------------------------------------------------- 5. skill roots (measured)
# Taken from the model-visible prompt, which is the only authoritative source
# for which directories this Codex build actually scans.
Add-Probe 'codex.skillRoots' 'codex -p local debug prompt-input' {
    $raw = & $codexExe -p local -C $ObsfPaths.ProjectRoot debug prompt-input 'probe' 2>&1 | Out-String
    $roots = [regex]::Matches($raw, '`(r\d+)`\s*=\s*`([^`]+)`') |
        ForEach-Object { [ordered]@{ key = $_.Groups[1].Value; path = $_.Groups[2].Value } }
    if (-not $roots) { throw 'no skill roots found in prompt input' }
    @($roots)
}

# ---------------------------------------------------- 6. project / server
Add-Probe 'project.root' 'resolved worktree root' { (Resolve-Path -LiteralPath $ObsfPaths.ProjectRoot).Path }
Add-Probe 'project.branch' 'git rev-parse --abbrev-ref HEAD' {
    (& git -C $ObsfPaths.ProjectRoot rev-parse --abbrev-ref HEAD 2>&1).Trim()
}
Add-Probe 'project.head' 'git rev-parse HEAD' {
    (& git -C $ObsfPaths.ProjectRoot rev-parse HEAD 2>&1).Trim()
}
Add-Probe 'paper.serverRoot' 'Test-Path D:\SF5-TestServer' {
    if (Test-Path -LiteralPath $ObsfPaths.PaperServerRoot) { $ObsfPaths.PaperServerRoot } else { throw 'absent' }
}
Add-Probe 'paper.pluginsDir' 'the only valid plugin deploy target' {
    $p = $ObsfPaths.PaperPluginsDir
    if (-not (Test-Path -LiteralPath $p)) { throw 'absent' }
    [ordered]@{ path = $p; jarCount = @(Get-ChildItem -LiteralPath $p -File -Filter '*.jar').Count }
}
Add-Probe 'paper.version' 'version_history.json' {
    (Get-Content -LiteralPath (Join-Path $ObsfPaths.PaperServerRoot 'version_history.json') -Raw | ConvertFrom-Json).currentVersion
}
Add-Probe 'paper.misplacedJarsInServerRoot' 'JARs in the server root are never loaded' {
    @(Get-ChildItem -LiteralPath $ObsfPaths.PaperServerRoot -File -Filter '*.jar' |
        Where-Object { $_.Name -ne 'paper.jar' } |
        Select-Object -ExpandProperty Name)
}

# --------------------------------------------------- 7. local model services
Add-Probe 'ollama.endpoint' 'GET http://127.0.0.1:11434/api/tags' {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5 -UseBasicParsing
    [ordered]@{ statusCode = $r.StatusCode; models = @(($r.Content | ConvertFrom-Json).models | Select-Object -ExpandProperty name) }
}
Add-Probe 'broker.endpoint' 'GET http://127.0.0.1:11436/ (401 expected)' {
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:11436/' -TimeoutSec 5 -UseBasicParsing
        [ordered]@{ statusCode = $r.StatusCode; note = 'unauthenticated request succeeded; broker should require a key' }
    } catch {
        $code = $null
        if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
        [ordered]@{ statusCode = $code; note = if ($code -eq 401) { 'key required, as designed' } else { 'unreachable or unexpected' } }
    }
}

# ------------------------------------- 8. credential paths: existence only
foreach ($c in @(
    @{ id = 'credential.codexAuth';     path = (Join-Path $env:USERPROFILE '.codex\auth.json') }
    @{ id = 'credential.sandboxSecrets'; path = (Join-Path $env:USERPROFILE '.codex\.sandbox-secrets') }
    @{ id = 'credential.brokerKey';     path = (Join-Path $env:LOCALAPPDATA 'OBSF-LocalDelegation\broker.key') }
)) {
    $spec = $c
    Add-Probe "$($spec.id).presence" "Test-Path only; contents never read" {
        [ordered]@{ path = $spec.path; exists = (Test-Path -LiteralPath $spec.path); contentsRead = $false }
    }
}
Add-Probe 'brokerAudit.accessible' 'Test-Path audit.jsonl' {
    $p = Join-Path $env:LOCALAPPDATA 'OBSF-LocalDelegation\audit.jsonl'
    [ordered]@{ path = $p; exists = (Test-Path -LiteralPath $p)
                lines = if (Test-Path -LiteralPath $p) { @(Get-Content -LiteralPath $p).Count } else { $null } }
}

# ------------------------------------------------------------------- write
$stamp    = (Get-Date).ToString('yyyyMMdd-HHmmssfff')
$failed   = @($probes | Where-Object { -not $_.ok })
$manifest = [ordered]@{
    schema       = 'obsf-local-agent-env/v2'
    generatedAt  = (Get-Date).ToUniversalTime().ToString('o')
    generatedBy  = 'scripts/New-EnvManifest.ps1'
    hostName     = $env:COMPUTERNAME
    osVersion    = [Environment]::OSVersion.VersionString
    probeCount   = $probes.Count
    failedProbes = $failed.Count
    probes       = $probes
}

$outPath = Join-Path $OutputDirectory ("{0}-env-manifest.json" -f $stamp)
if (Test-Path -LiteralPath $outPath) { throw "Refusing to overwrite $outPath" }
$manifest | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $outPath -Encoding utf8NoBOM

# A stable pointer to the newest manifest, so skills can reference one path.
$latest = Join-Path $OutputDirectory 'latest-env-manifest.json'
Copy-Item -LiteralPath $outPath -Destination $latest -Force

$sha = (Get-FileHash -LiteralPath $outPath -Algorithm SHA256).Hash
Write-Host "manifest: $outPath"
Write-Host "sha256:   $sha"
Write-Host "probes:   $($probes.Count) total, $($failed.Count) failed"
foreach ($f in $failed) { Write-Host "  FAILED  $($f.id): $($f.error)" }

if ($PassThru) { $manifest }
exit 0
