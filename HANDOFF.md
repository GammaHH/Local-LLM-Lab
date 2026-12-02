# HANDOFF

Written 2026-12-02, end of the session that built Local Agent Environment V2.
Read [CLAUDE.md](CLAUDE.md) for standing rules and [INDEX.md](INDEX.md) for
where everything lives.

## Originating session

| Item | Value |
| --- | --- |
| Session ID | `51dffaba-ead2-43fd-ad60-72b4a25a6652` |
| Transcript | `C:\Users\Owner\.claude\projects\D--OB-SF-Subclass\51dffaba-ead2-43fd-ad60-72b4a25a6652.jsonl` (4,353,185 B at close) |
| Launched from | `D:\OB-SF-Subclass` (being renamed `D:\OB-SF-Codex`) |
| Auto-memory dir | `C:\Users\Owner\.claude\projects\D--OB-SF\memory\` — **empty**; no memory files and no `MEMORY.md` existed, so nothing was migrated from it. Left untouched. |
| Prior `CLAUDE.md` | none existed anywhere (OB-SF uses `AGENTS.md` instead) |

Earlier transcripts from the same worktree, preserved:
`9917bc84-8632-4c21-b5ed-cfd69d31f2f5.jsonl`,
`c0937cc5-ebcb-4731-96cd-a0baff08bb80.jsonl`.

## V2 acceptance — final status

Full detail and evidence: [agent-env/FINDINGS.md](agent-env/FINDINGS.md).

| # | Objective | Status |
| --- | --- | --- |
| 1 | Detect and verify the shell Codex actually uses | **PASS** — Codex spawns its own `codex-command-runner` under `sandbox = "elevated"`; commands observed running as `pwsh.exe` 7.7.0 Core in the event stream. No config key exists to choose the shell. |
| 2 | Prefer PowerShell 7 and UTF-8 | **PARTIAL** — `pwsh` is enforced and the preamble round-trips UTF-8 byte-identically. But the reference failure's UTF-8 errors **were not reproduced**: the baseline event stream contains correct UTF-8. The fix is preventive, not a demonstrated repair. |
| 3 | Machine-verified environment manifest | **PASS** — 42 probes, 0 failed, each carrying its own probe command and raw value. |
| 4 | Reusable skills | **PASS** for build/activation/discovery (4/4 verified in the model-visible prompt); **PARTIAL** for effect — see objective 8. |
| 5 | Deterministic guardrails (investigation only) | **PASS as an investigation; nothing enabled.** Token/tool budgets are under-development flags or absent. The only mechanism that can deny a tool call today is a `permission_request`/`PreToolUse` hook. Not implemented: `hooks.json` is global config, out of scope. |
| 6 | Separate artifact validation from runtime acceptance | **PASS** — two independent verdicts; `RUNTIME_NOT_PERFORMED` unless a qualifying log is supplied. Exercised both ways against the real JAR without touching the server. |
| 7 | Prevent unnecessary credential access | **PASS** — measured contrast: 77 env vars in a normal shell, four of them credential-bearing (two third-party API key/secret vars, two bot/messaging tokens; names withheld); the Codex child got 42 and none of those four. Credential files recorded by existence only. |
| 8 | Local/cloud isolation | **PARTIAL** — only `local.config.toml` changed (both keys confirmed recognised via `--strict-config`); `config.toml` and `cloud.config.toml` untouched. But skill discovery is per-directory, not per-profile, so the cloud profile also gained +1,481 B **while activated** (exactly 0 once deactivated). |
| — | Benchmark before/after | **PARTIAL** — efficiency improved markedly; accuracy first regressed, was fixed, but no single controlled pair shows both. |
| — | Rollback | **PASS** — 4/4 removed, unmanaged `dune-init` preserved, discovery clean, `local.config.toml` restored byte-identically (`71AC8672…265C`). Both profiles back to baseline byte-for-byte. |
| — | Broker audit reconciliation for task `2d9c5bf0` | **PASS** (resolves the earlier PARTIAL) — `submit` 12:08:35.251Z, `finish` 12:08:59.855Z, digest `7b0f9578…fdf549bb`, 738/385 tokens, 3 read ranges at `3d284a62`, all matching the dev log. Read directly from `audit.jsonl`; `broker.key` never opened. |
| — | Broker audit **from inside the Codex sandbox** | **BLOCKED** — `%LOCALAPPDATA%\OBSF-LocalDelegation\audit.jsonl` is denied to the read-only sandbox (`UnauthorizedAccessException`). Expected and correctly reported by both after-runs. |

**Overall: PARTIAL.** V2 is sound, reversible and evidenced, but one clean
controlled run is missing.

## Current environment state

Everything was rolled back. Nothing is left active.

- Skills **deactivated**; `D:\OB-SF-Subclass\.agents\skills\` holds only
  `dune-init`.
- `~/.codex/local.config.toml` restored to `71AC8672…265C`.
- No models resident in Ollama; GPU at 1,803 MiB of 16,311 MiB used, so ~14.5 GiB
  free for the WSL build.
- No benchmark process from this session remains. The two live `codex.exe`
  processes are the app's own `app-server`/`exec-server`, not benchmark runs.
- `D:\OB-SF\.git\info\exclude` carries `/.agents/skills/obsf-*/` so activation
  copies can never be committed by the concurrent Codex session. This is a
  local-only exclude; no tracked `.gitignore` was edited.

## Next actions, in order

1. **One clean after-run** to settle the V2 verdict. Requires: no concurrent
   writer in the project worktree, ground truth captured immediately before, and
   `Enable-ObsfSkills.ps1` run first. Then compare against the preserved baseline
   `runs/20261202-221132142-before`. This is the only thing between PARTIAL and
   PASS.
2. **Decide the dashboard approach** — evaluation is done, implementation is not.
   See below.
3. Optional, if hard cloud-profile isolation is wanted: add one
   `[[skills.config]]` block with `enabled = false` per skill to
   `cloud.config.toml`. That file was deliberately not touched.
4. Optional: the guardrail hook design in FINDINGS.md §5, if a tool-call budget
   is actually wanted. It needs global `hooks.json` and its own review.

## Dashboard decision — pending, do not implement yet

Six candidate tools were evaluated by fetching each README through the GitHub
API (`raw.githubusercontent.com` is unreachable from this machine). All six
exist. Findings:

| Repo | License | Stars | Last push | Fit |
| --- | --- | ---: | --- | --- |
| `traceroost/core` | MIT | 15 | 2026-11-30 | Most active. OTEL-centric (150 mentions), SQLite, JSONL, Windows documented, reads Codex/Claude Code/Copilot/OpenCode. OTEL would admit custom metrics, but means adopting a pipeline. |
| `kollinger/llm-usage-dashboard` | MIT | 3 | 2026-11-13 | Node/Express + vanilla JS, Electron **Windows NSIS installer and portable EXE**. Reads Codex, Claude Code, Gemini, Copilot CLI, **Ollama** (token capture via an optional built-in proxy). Has an opt-in private cloud sync that must stay off. No custom-metric mechanism. |
| `Jamalianpour/ollama-monitor` | MIT | 4 | 2026-06-15 | The **only** one with GPU utilisation, VRAM and temperature (NVIDIA/AMD), plus Ollama request metrics and 7-day SQLite history. Windows via NSSM. Needs Python/FastAPI + Flutter. Reads no agent sessions or benchmark files. |
| `LyleMi/AgentMeter` | Apache-2.0 | 1 | 2026-09-26 | Best privacy posture: "No proxy, no cloud service, no telemetry." Reads local agent JSONL into SQLite, with generic JSONL source detection. Windows support barely mentioned. No custom metrics. |
| `simple10/agents-observe` | MIT | 740 | 2026-09-04 | Hook-based live Claude Code session observability. Docker-oriented, no Windows instructions, no Ollama, no GPU. Different purpose. |
| `KB1SLN-Labs/agent-observability` | **none** | 18 | 2026-06-24 | OTel Collector + Prometheus + Loki via Docker. **No license — legal blocker**, plus the heaviest install. Reject. |

**Conclusion:** none of the six ingests what is actually needed — our own
per-run `metrics.json` / `events.jsonl` experiment results, with invalid and
contaminated runs marked distinctly, `N/A` for missing data, and room for QLoRA
loss/VRAM/learning-rate series later. They all consume *agent session usage*
telemetry, and none documents a benchmark adapter or custom-metric schema.

The genuinely missing component is therefore a **deterministic adapter** over the
existing harness output; `parse-benchmark.mjs` already emits the structured
`metrics.json`, and `benchmarks/summary.json` is a first aggregate. Recommended
split, for a decision next session:

- **GPU/VRAM/Ollama runtime view:** adopt `Jamalianpour/ollama-monitor` as-is.
  It is the only candidate covering that axis and duplicates nothing we have.
- **Experiment/QLoRA view:** either emit OTEL from the adapter and let
  `traceroost/core` render it (reuses an existing dashboard, costs an OTEL
  pipeline), or render a single self-contained local HTML from
  `summary.json`. The first honours "prefer existing dashboards" at higher
  install cost; the second is smaller but is the thing you asked not to build
  from scratch.

Install nothing until that choice is made, and do not run two competing stacks.

## Known blockers and risks

- **Concurrent writer.** `codex-OB-SF-Subclass` wrote to the same worktree during
  this session: it committed this session's dev-log entry as `d2c03e4`, switched
  the branch from `codex/sf5-subclass-proof-followup` to
  `feat/sf5-runtime-registry`, and rebuilt the proof JAR at 22:47:20, which
  broke the benchmark's environment freeze. Any future controlled run needs that
  session quiet.
- **BLOCKED from inside the sandbox:** the broker audit. Not fixable without
  weakening the sandbox; do not.
- The research tree carries no automated tests of its own beyond
  `Test-V2Syntax.ps1`. The scripts were validated by execution, not unit tests.
