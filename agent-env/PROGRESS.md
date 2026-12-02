# PROGRESS — agent-env (Local Agent Environment V2)

Last updated 2026-12-02. This file tracks the agent-environment workstream only.
The lab's own M0–M8 milestones are in the repository root `PROGRESS.md`, which
this workstream does not touch.

Status vocabulary is defined in [../CLAUDE.md](../CLAUDE.md).

## Completed

| Item | Evidence |
| --- | --- |
| Shell and encoding root cause established | `manifests/latest-env-manifest.json`: ACP/OEMCP 950, `[Console]::OutputEncoding` default `big5`, `$OutputEncoding` `utf-8` |
| `lib/Preamble.ps1` — process-only UTF-8, `cmd.exe` wrapper, exit-code discipline | `encoding.utf8RoundTrip` probe, `identical: true` |
| Environment manifest generator | 42 probes, 0 failed, SHA-256 `021B8EA9…A70C15` |
| Four skills authored | `skills/obsf-{pwsh-exec,bounded-exploration,evidence-audit,paper-plugin-deploy}/SKILL.md` |
| Community skills evaluated before building custom ones | FINDINGS.md §4 — none installed, reasons recorded |
| Activation + rollback with verified discovery | `Enable-ObsfSkills.ps1` 4/4 discovered; `Disable-ObsfSkills.ps1` `clean: true` |
| Skill context cost measured, both profiles, both phases | `evidence/*-skill-context-{baseline,post-activation}.json` |
| Guardrail investigation | FINDINGS.md §5 — flags enumerated from `codex features list`; nothing enabled |
| Artifact vs runtime acceptance gate | `Test-PluginAcceptance.ps1`; both verdicts exercised against the real JAR |
| Credential containment measured | 77 env vars vs 42 in the Codex child, no secrets present |
| `local.config.toml` change, keys validated | `--strict-config` exit 0; bogus-key control rejected with file:line |
| Benchmark harness + deterministic scorer | `Invoke-V2Benchmark.ps1`, `parse-benchmark.mjs` |
| Four benchmark runs, all preserved | `runs/` — including the contaminated and the drifted run |
| Broker audit reconciliation for task `2d9c5bf0` | PASS; resolves the earlier PARTIAL in the OB-SF validation record |
| Rollback verified complete | config restored byte-identically; both profiles back to baseline |
| Migration to this research tree, paths de-hardcoded | `config/paths.json` + `lib/Paths.ps1`; `Test-V2Syntax.ps1` 10/10 parse |
| Six observability tools evaluated | ../HANDOFF.md — all six confirmed to exist via GitHub API; conclusions recorded |

## Pending

| Item | Why it is still open |
| --- | --- |
| **One clean after-run in a frozen environment** | The only gap between V2 PARTIAL and PASS. Needs the concurrent Codex session quiet and ground truth captured immediately beforehand. |
| Dashboard implementation | Evaluation done, choice not made. See ../HANDOFF.md "Dashboard decision". |
| Hard cloud-profile skill isolation | Needs `[[skills.config]] enabled = false` entries in `cloud.config.toml`, deliberately not touched. |
| Tool-budget / repeated-failure guardrail | Design recorded; needs global `hooks.json` and its own review. |
| QLoRA metric plumbing | No training has been run; `summary.json` is the intended ingestion point. |
| Unit tests for the research scripts | Only `Test-V2Syntax.ps1` exists; the rest were validated by execution. |

## Not done, deliberately

- No model trained or replaced.
- No community skill or monitoring stack installed.
- Sandbox security unchanged; no `--dangerously-*` flag in any measured run.
- The misplaced `Slimefun-5.3.3.jar` in the Paper server root was left exactly as
  found — correcting it is a server change and out of scope.
- The Minecraft server was never started, stopped or modified.

## Defects found in this workstream's own harness

Ten, all recorded in FINDINGS.md "Harness defects found and fixed". The two that
mattered most:

- **Answer-key contamination** — the ground truth sat inside the working root and
  an agent read it, producing a meaningless 16/16. All benchmark state now lives
  outside any agent's working root, and the scorer invalidates any run touching
  it.
- **A failure record was deleted** before the no-deleting-evidence rule was
  applied. Its content is reproduced in FINDINGS.md. Nothing has been deleted
  since, and the contaminated run is retained with an `INVALID.md`.
