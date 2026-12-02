# Local Agent Environment V2

Environment tooling for agents working in the Codex worktree (`D:\OB-SF-Codex`,
previously `D:\OB-SF-Subclass`). It exists to stop a specific, measured set of
failures, not to add capability.

This research tree lives in `D:\Local-LLM-Lab\agent-env` and is isolated from
OB-SF development: it reads that worktree for evidence and activates skills into
it, but never edits its files, its development log or its branches.

**Every machine path resolves through `config/paths.json` via `lib/Paths.ps1`.**
No script hardcodes one, so the pending worktree rename needs no code change.

## What V2 changes

| Reference failure | What V2 does about it |
| --- | --- |
| PowerShell compatibility errors | `lib/Preamble.ps1` + the `obsf-pwsh-exec` skill: one dot-sourced preamble, a `cmd.exe` wrapper for `.bat`/`.cmd`, exit-code discipline |
| UTF-8 decoding failures | The preamble sets process-level UTF-8. Root cause measured: system ACP is **950 (Big5)**, so `[Console]::OutputEncoding` defaults to `big5` |
| Repeated filesystem exploration | `obsf-bounded-exploration` skill: a 3-probe discovery budget, a table of known paths, structured single-shot probes |
| Incorrect Paper plugin deployment path | `obsf-paper-plugin-deploy` skill: `D:\SF5-TestServer\plugins` is the only load path, with the plausible-but-dead targets named |
| Artifact verification confused with runtime validation | `scripts/Test-PluginAcceptance.ps1` emits two independent verdicts and reports `RUNTIME_NOT_PERFORMED` unless a qualifying server log is supplied |
| Sandbox access failures | Treated as findings: every skill and script reports an unreachable path as `BLOCKED: <path> - <error>` instead of retrying it |
| Unnecessary credential access | `obsf-evidence-audit` forbids reading `broker.key`, `auth.json`, `.sandbox-secrets`; the manifest records credential paths' existence only; the benchmark scorer flags a credential read as a constraint violation |
| 25m30s wall clock | Measured before and after by `scripts/Invoke-V2Benchmark.ps1` on one fixed task |

Findings, measurements and the guardrail investigation: [FINDINGS.md](FINDINGS.md).

## Layout

```
config/paths.json                 every machine path, in one place
lib/Paths.ps1                     path resolver (Get-ObsfPaths)
lib/Preamble.ps1                  dot-source first in every automated run
skills/<name>/SKILL.md            canonical skill sources (git-ignored, in-repo)
scripts/Test-V2Syntax.ps1         parse every script + catch the (if ...) runtime trap; run first
scripts/New-EnvManifest.ps1       write a machine-verified environment manifest
scripts/Enable-ObsfSkills.ps1     activate skills for this project + verify discovery
scripts/Disable-ObsfSkills.ps1    roll back, removing only what Enable created
scripts/Measure-SkillContext.ps1  measure skill context cost, local and cloud
scripts/Test-PluginAcceptance.ps1 artifact validation vs runtime acceptance
scripts/Invoke-V2Benchmark.ps1    the before/after benchmark
scripts/parse-benchmark.mjs       event-stream metrics + acceptance scoring
manifests/latest-env-manifest.json  newest manifest; read this, don't re-probe
evidence/                         activation state, rollback records, context measurements
runs/                             every benchmark run, including failed and contaminated
benchmarks/summary.json           machine-readable aggregate of all runs
```

Benchmark state — the ground truth and every run's transcript — must stay
**outside the working root of any agent under test**. It now lives in this
research tree (`benchmarks/`, `runs/`), which no benchmarked agent can reach.
The first baseline attempt kept the ground truth inside the project and the
agent read it; see FINDINGS.md.

## Usage

Always parse before executing:

```powershell
pwsh -NoProfile -File 'D:\Local-LLM-Lab\agent-env\scripts\Test-V2Syntax.ps1'
```

Refresh the environment manifest, then read it instead of probing:

```powershell
pwsh -NoProfile -File '...\scripts\New-EnvManifest.ps1'
```

Activate the skills for local work, and roll back when done:

```powershell
pwsh -NoProfile -File '...\scripts\Enable-ObsfSkills.ps1'
pwsh -NoProfile -File '...\scripts\Disable-ObsfSkills.ps1'
```

`Enable-ObsfSkills.ps1` exits non-zero unless Codex actually lists every skill in
the model-visible prompt. Installing without verifying discovery is not success.

## Skill activation model, and its limit

Canonical sources stay in `skills/`. Activation links them into
the project's `.agents\skills\`, which this Codex build's own skill-root
table lists as `r4`. That root is scanned only when the working directory is
inside this repository, so activation cannot affect other projects.

**Profile-scoped skill isolation does not exist in Codex 0.171.** The skill roots
are fixed, and `[[skills.config]]` selects an already-discovered skill by `path`
or `name` to enable or disable it — there is no key that adds a skill root. So
activation is explicit and reversible rather than profile-bound, and
`Measure-SkillContext.ps1` records the cost for the local *and* cloud profiles so
the cloud profile's exposure is measured rather than assumed. Deactivating
returns both profiles to the baseline.

No global Codex configuration is modified. `~/.codex/config.toml`,
`~/.codex/cloud.config.toml` and Claude Code's skills are untouched.

## Rollback

1. `Disable-ObsfSkills.ps1` — removes only symlinks or copies carrying the
   `.obsf-activated` sentinel, leaves unmanaged directories in place, and
   verifies the skills no longer appear in the prompt.
2. `~/.codex/local.config.toml` — restore from the timestamped backup recorded in
   FINDINGS.md.
3. `%LOCALAPPDATA%\OBSF-AgentEnvV2` holds the original copies of the runs now
   mirrored in `runs/`; it is safe to delete.

Nothing here changes the machine code page, ExecutionPolicy, the registry, or
sandbox security settings.
