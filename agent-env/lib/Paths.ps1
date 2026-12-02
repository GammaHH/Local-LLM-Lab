<#
    Resolves every machine path the agent-environment research needs, from
    config/paths.json. Dot-source this instead of writing an absolute path.

        . "$PSScriptRoot\..\lib\Paths.ps1"
        $p = Get-ObsfPaths
        $p.ProjectRoot      # the Codex worktree, wherever it currently is
        $p.ResearchRoot     # this research tree
        $p.CodexExe

    The project root is resolved from an ordered candidate list, so the move of
    the worktree from D:\OB-SF-Subclass to D:\OB-SF-Codex (completed by
    2026-12-03) needed no code change. A path that cannot be resolved is
    returned as $null with its name in .Unresolved, never guessed.

    lib\paths.mjs is the Node-side reader of the same config file.
#>

Set-StrictMode -Version 3.0

function Expand-ObsfEnvPath {
    param([Parameter(Mandatory)][AllowEmptyString()][string]$Path)
    if (-not $Path) { return $Path }
    [Environment]::ExpandEnvironmentVariables(($Path -replace '%([^%]+)%', '%$1%'))
}

function Get-ObsfPaths {
    [CmdletBinding()]
    param([string]$ConfigPath)

    if (-not $ConfigPath) {
        $ConfigPath = Join-Path (Split-Path -LiteralPath $PSScriptRoot) 'config\paths.json'
    }
    if (-not (Test-Path -LiteralPath $ConfigPath)) { throw "Path config not found: $ConfigPath" }

    $cfg = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json
    $unresolved = [System.Collections.Generic.List[string]]::new()

    $projectRoot = $null
    foreach ($candidate in $cfg.projectRootCandidates) {
        $expanded = Expand-ObsfEnvPath $candidate
        if (Test-Path -LiteralPath $expanded) { $projectRoot = $expanded; break }
    }
    if (-not $projectRoot) { $unresolved.Add('ProjectRoot') }

    $codexExe = $null
    foreach ($candidate in $cfg.codexExeCandidates) {
        $expanded = Expand-ObsfEnvPath $candidate
        if (Test-Path -LiteralPath $expanded) { $codexExe = $expanded; break }
    }
    if (-not $codexExe -and $cfg.PSObject.Properties['codexExeGlob']) {
        # The Codex package directory carries its version, so a glob survives an
        # upgrade that the candidate list has not caught up with.
        $match = Get-Item -Path (Expand-ObsfEnvPath $cfg.codexExeGlob) -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($match) { $codexExe = $match.FullName }
    }
    if (-not $codexExe) { $unresolved.Add('CodexExe') }

    $nodeExe = $null
    foreach ($candidate in $cfg.nodeExeCandidates) {
        $expanded = Expand-ObsfEnvPath $candidate
        if (Test-Path -LiteralPath $expanded) { $nodeExe = $expanded; break }
    }
    if (-not $nodeExe) {
        $cmd = Get-Command node -ErrorAction SilentlyContinue
        if ($cmd) { $nodeExe = $cmd.Source }
    }
    if (-not $nodeExe) { $unresolved.Add('NodeExe') }

    $researchRoot = Expand-ObsfEnvPath $cfg.researchRoot
    $paperRoot    = Expand-ObsfEnvPath $cfg.paperServerRoot

    $sf5SourceRoot = $null
    if ($cfg.PSObject.Properties['sf5SourceRootCandidates']) {
        foreach ($candidate in $cfg.sf5SourceRootCandidates) {
            $expanded = Expand-ObsfEnvPath $candidate
            if (Test-Path -LiteralPath $expanded) { $sf5SourceRoot = $expanded; break }
        }
    }
    if (-not $sf5SourceRoot) { $unresolved.Add('Sf5SourceRoot') }

    [pscustomobject]([ordered]@{
        ConfigPath          = $ConfigPath
        ProjectRoot         = $projectRoot
        ResearchRoot        = $researchRoot
        CodexHome           = Expand-ObsfEnvPath $cfg.codexHome
        CodexExe            = $codexExe
        NodeExe             = $nodeExe
        PaperServerRoot     = $paperRoot
        PaperPluginsDir     = if ($paperRoot) { Join-Path $paperRoot 'plugins' } else { $null }
        Sf5SourceRoot       = $sf5SourceRoot
        Sf5PinnedRef        = if ($cfg.PSObject.Properties['sf5PinnedRef']) { $cfg.sf5PinnedRef } else { 'HEAD' }
        BrokerStateDir      = Expand-ObsfEnvPath $cfg.brokerStateDir
        DelegationRoot      = if ($cfg.PSObject.Properties['delegationRoot']) { Expand-ObsfEnvPath $cfg.delegationRoot } else { $null }
        DelegationLogDir    = if ($cfg.PSObject.Properties['delegationLogDir']) { Expand-ObsfEnvPath $cfg.delegationLogDir } else { $null }
        OllamaBaseUrl       = $cfg.ollamaBaseUrl
        BrokerBaseUrl       = $cfg.brokerBaseUrl
        LegacyBenchmarkRoot = Expand-ObsfEnvPath $cfg.legacyBenchmarkRoot

        # Derived research locations.
        SkillSourceDir      = Join-Path $researchRoot 'skills'
        BenchmarkDir        = Join-Path $researchRoot 'benchmarks'
        RunsDir             = Join-Path $researchRoot 'runs'
        ManifestsDir        = Join-Path $researchRoot 'manifests'
        EvidenceDir         = Join-Path $researchRoot 'evidence'
        DashboardDir        = Join-Path $researchRoot 'dashboard'

        # The repository-scoped skill root inside whichever project root exists.
        SkillActivationDir  = if ($projectRoot) { Join-Path $projectRoot '.agents\skills' } else { $null }

        Unresolved          = @($unresolved)
    })
}
