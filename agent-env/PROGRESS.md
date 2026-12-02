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

### 2026-12-03 session

| Item | Evidence |
| --- | --- |
| Machine state re-validated after reboot, as manifest probes | `manifests/20261203-002245119-env-manifest.json`, SHA-256 `F06CEC62…6D850` — 51 probes, 1 failed (`codex.skillRoots`, correct while skills are off) |
| WSL2 + Ubuntu 24.04.5 + CUDA passthrough confirmed | `wsl.gpuPassthrough` probe: `/dev/dxg`, `libcuda.so.1`, `cuInit` ok, `cuDriverGetVersion` 13050, 1 device |
| Docker confirmed absent **and** confirmed necessary | `docker.windowsCli` probe `present: false`; `lab/sandbox.py` has only `docker` and `local-unsandboxed` modes |
| WSL cannot reach the Windows Ollama | Loopback and gateway `172.26.176.1` both HTTP `000`; Ollama bound to `127.0.0.1:11434` only. No change applied |
| Worktree rename absorbed with no code edit | `D:\OB-SF-Subclass` gone, `D:\OB-SF-Codex` present, `projectRootCandidates` resolved it |
| Delegation broker migrated out of the OB-SF worktree | `delegation/delegation.mjs`; byte-identical copy first (`b76c9638…24f876`), five path-only edits, `diff` recorded in FINDINGS.md. Security controls unchanged and enumerated in `delegation/README.md`. Still inactive |
| Node-side path resolver added | `lib/paths.mjs`, same contract as `lib/Paths.ps1`; `sf5SourceRoot`, `delegationRoot`, `delegationLogDir` added to `config/paths.json` |
| Stale skill instructions repaired | Three SKILL.md files dot-sourced a preamble path that no longer exists; rewritten and both targets confirmed present |
| Three more harness defects found and fixed | FINDINGS.md defects 11–13. Defect 11 had left **five scripts dead at runtime** while the syntax gate reported 0 errors |
| Syntax gate hardened against defect 11's class | New textual trap, verified against a deliberately broken control file |
| Observability decision made | `Jamalianpour/ollama-monitor` recommended, `traceroost/core` rejected on three grounds. Nothing installed |
| QLoRA feasibility settled | ../TRAINING.md — both deployed models are quantised GGUF and untrainable; trainable checkpoints and licences identified; 9 B fits 16 GB, 27 B does not |

## Pending

| Item | Why it is still open |
| --- | --- |
| **One clean after-run in a frozen environment** | **Now blocked against the existing baseline.** `benchmarks/task-prompt.md` names `D:\OB-SF-Subclass` as the working root and that directory no longer exists. The prompt was deliberately not edited — its hash is what makes the four preserved runs comparable. Settling V2 now needs a v2 prompt *and* its own new before-run. |
| Dashboard implementation | Decision made 2026-12-03 (ollama-monitor for the runtime axis, a local HTML renderer over `summary.json` for experiments). Both await approval; nothing installed. |
| Docker install | M1/M2 cannot run without it and it is absent. Needs approval; see ../TRAINING.md. |
| WSL networking choice | The harness can only run inside WSL once it can reach Ollama. `networkingMode=mirrored` recommended. Not applied. |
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
