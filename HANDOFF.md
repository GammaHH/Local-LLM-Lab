# HANDOFF

## 2026-12-03 本地訓練環境

Ubuntu 24.04.5 LTS 已由官方 SHA-256 驗證的本機映像離線安裝，發行版名稱 `Ubuntu-24.04`，WSL 版本 2。客體成功列舉 RTX 5060 Ti（16,311 MiB），CUDA Driver API 13.5 回報一張卡。Python 3.12.3 已可用，PyTorch 與 `python3-venv` 所需的 `ensurepip` 仍待安裝。預設 Linux 使用者確認因無人值守沙箱拒絕 WSL 存取而 BLOCKED。

Claude 接續時可直接依 [WSL2 交接與實測紀錄](reports/wsl-20261203-handoff.md) 完成一般使用者確認、建立隔離環境並執行 CUDA 張量測試。該報告包含原始紀錄位置、套件指令與目前驗收範圍。

## 2026-12-03 14:0x — user initialisation, venv relocation, Phase 5 pipeline: PASS

Sole write ownership retained throughout: state `ACTIVE`. Evidence:
[TRAINING.md](TRAINING.md) §User initialisation and §Phase 5.

| Item | Verdict |
| --- | --- |
| Default Linux user, re-validated | **PASS** — now `lhh` (uid 1000), `default=lhh` in `/etc/wsl.conf`, member of `sudo`, 28 passwd entries. Supersedes the `root` reading below, which was true when taken |
| sudo availability | **PARTIAL** — `lhh` holds sudo rights but `sudo -n true` fails with `sudo: a password is required`. No password was requested, supplied or stored, so root-level steps are BLOCKED from automated runs. Costs nothing now: the only root step in the pipeline (`apt-get install python3-venv python3-pip`) is already done and every remaining step is unprivileged |
| venv relocation | **PASS** — `/root/.venvs/…` was unreachable to `lhh` (`/root` is mode 700). Moved rather than rebuilt, saving ~6.8 GB and a ~3 GB re-download. Required rewriting **10 shebangs _and_** `VIRTUAL_ENV` in three activate scripts plus `pyvenv.cfg`; the first attempt missed the second set and failed with `python: Permission denied`. Residual `/root/.venvs` references: **0** |
| CUDA tensor execution as `lhh` | **PASS** — exit 0, every figure identical to the root run: `capability=12.0`, `sm_120` present, `matmul_512_max_abs_err=4.768e-05`, `int_sumsq=5`, `bf16_supported=True`. The move cost no capability |
| Phase 5 pipeline | **PASS** — `lab/training.py` + `configs/capabilities.json` + 8 new CLI subcommands. **52 tests pass** (11 pre-existing, 41 new), stdlib only. Trains nothing: no weights, no VRAM, no optimizer |
| `gpu-watch` on real hardware | **PASS** — 4 samples each via Windows and via the distro, peak 2,392 / 2,403 MiB of 16,311 |

**The regression gate, on real numbers:** a candidate better on six of seven
capabilities, mean rising 0.500 → 0.771, was **rejected** for a single drop
(`blocked_evidence_handling` 0.45 → 0.20) and then refused the active pointer
(`exit=2`). A mean would have called that a 54 % improvement.

**Two defects caught, both worth keeping in mind:**

- `record_hash` excluded bookkeeping keys *by name*, and `_source` is attached
  after hashing — so verification reported a correctly frozen eval set as
  tampered with. Now excluded by `_` prefix.
- `nvidia-smi --format=csv,noheader,nounits` still returns `temperature.gpu` as
  a decimal (`34.13`) on driver 621.24, so `int()` raised and **every** real
  sample was discarded: `gpu_watch` said `BLOCKED` against a working GPU. The
  unit fixture had passed because it supplied integers. This is the argument for
  running new code against the hardware and not only against its own tests.

**Cost:** C: free 123.6 → **121.5 GB**; `ext4.vhdx` **unchanged at 12.44 GB**,
which is the evidence the venv was not duplicated. D: untouched at 437.1 GB.

**Still gated, unchanged:** no checkpoint, no `transformers`/`peft`/`bitsandbytes`,
no GGUF conversion, **no training**. Stage 2 and stage 3 need approval; stage 4
onwards remains unauthorized. Docker and `networkingMode=mirrored` are still
unapplied administrator-level changes, and Docker still blocks M1/M2.

**Next unblocked work, needing no approval:** the dataset builder over
`agent-env/runs/*/events.jsonl` that computes the seven capability metrics. The
pipeline that consumes it is built and tested.

## 2026-12-03 — pilot stages 0 and 1 executed: PASS

Codex reported its WSL2 installation task complete and stopped. **The concurrent
writer blocker is therefore cleared** and this session holds sole write
ownership: state `ACTIVE`. Verified before starting — worktree clean at
`037fdbd`, `D:\OB-SF` and `D:\OB-SF-Codex` both clean and on their own branches.

Detail and evidence: [TRAINING.md](TRAINING.md) §Executed.

| Item | Verdict |
| --- | --- |
| Default Linux user | **RESOLVED, later superseded** — see the section above: the default user is now `lhh`. As at 00:53 the earlier `BLOCKED` was a true reading and the default user was `root` and **no normal user exists**: no uid 1000–65533 account, no `default=` in `/etc/wsl.conf`, group `sudo` empty. The distro was registered `--no-launch`, so first-run setup never ran. No account was created; that is an interactive change nobody asked for |
| Stage 0 — venv prerequisites | **PASS** — `python3-venv` and `python3-pip` installed; `ensurepip` and `pip3` now present; venv at `~/.venvs/local-llm-lab`, Python 3.12.3, pip 26.3 |
| Stage 1 — PyTorch | **PASS** — `torch 2.11.0+cu128` (the cu128 index was queried, not assumed; it offers up to 2.11.0), `triton 3.6.0`, `numpy 2.5.5`, CUDA 12.8 runtime wheels. No system CUDA toolkit; `nvcc` still absent, correctly |
| Stage 1 — CUDA tensor execution | **PASS** — capability **12.0**, arch list carries **`sm_120`**, fp32 512×512 matmul within **4.768e-05** of the CPU reference, integer kernel returns **5**, bf16 matmul clean and `is_bf16_supported()` true. `is_available()` alone was not accepted as evidence |

**Cost:** C: free fell 134.7 → **123.6 GB**; the WSL disk grew 1.54 → **12.44 GB**
(venv 6.8 GB). Nothing was written to D:; it still has 437.1 GB. The GPU returned
to idle, nothing resident.

**Still not done, and still gated:** no checkpoint downloaded, no
`transformers`/`peft`/`bitsandbytes` installed, no GGUF conversion, **no
training**. Stage 2 (~6 GB to D:) and stage 3 (the GGUF round-trip of the
*untrained* checkpoint) need approval; stage 4 onwards remains unauthorized.

The main technical risk in the feasibility question — whether this machine can
run Blackwell CUDA kernels at all — is now retired. Nothing yet says the 9 B
model will load, quantise, train or convert back.

## 2026-12-03 — cross-agent continuity: BLOCKED

Full payload and resume instructions:
[reports/20261203-cross-agent-handoff.md](reports/20261203-cross-agent-handoff.md).

Agent Bridge capability discovery ran. `health` **PASS** (broker 0.33.1, no
recent errors) and `usage_limits` **PASS** — claude **59 %** used, codex **31 %**
used, so quota is reliably measurable and neither the 80 % nor the 90 % threshold
is reached.

`bridge peers` is **BLOCKED**:
`BLOCKED: mcp__plugin_agent-bridge_bridge__peers - Permission for this action was denied by the Claude Code auto mode classifier. Reason: [Unsanctioned Communication].`
The same hook-rewrite step preceded `health` and `usage_limits` and both
succeeded on the permitted re-issue, so this is a genuine decision about peer
enumeration, not the hook. Permissions were not broadened, the classifier was
not bypassed, no alternative tool was used to obtain peer data, and the request
was not retried again.

Nothing was delegated, for three reasons that each stand alone: no destination
can be **verified** while `peers` is blocked, and the acceptance criteria require
verification; **no remaining task is both unblocked and delegable** — everything
left is a human approval or depends on one; and spawning would add a second
writer to a worktree already harmed by exactly that today.

Write ownership is **`PREPARED`, not released** — there is no verified
destination to acknowledge it. To unblock, add a permission rule for
`mcp__plugin_agent-bridge_bridge__peers` or approve it outside auto mode.

## 2026-12-03 — path repair, observability decision, training feasibility

A second session ran concurrently with the WSL work above and reached the same
environment readings independently. Full evidence:
[agent-env/FINDINGS.md](agent-env/FINDINGS.md) §2026-12-03 and
[TRAINING.md](TRAINING.md).

| Phase | Verdict |
| --- | --- |
| 0 Restore research state | **PASS** — all six state documents read; no completed work repeated |
| 1 Environment validation | **PASS** — 51 manifest probes, 1 failed and that failure is correct. Corroborates the WSL section above; adds that Docker is absent **and** genuinely required, and that WSL cannot reach the Windows Ollama |
| 2 Path dependency repair | **PARTIAL** — rename absorbed with no code edit, broker migrated into this repo with its security controls intact and still inactive, stale skill instructions fixed. One item BLOCKED, one deliberately not fixed |
| 3 Observability | **PASS as a decision** — `Jamalianpour/ollama-monitor` recommended, `traceroost/core` rejected on three grounds. Nothing installed |
| 4 Training feasibility | **PASS** — both deployed models proven to be untrainable quantised GGUF; trainable checkpoints and licences identified; 9 B fits 16 GB, 27 B does not |
| 5 Pipeline preparation | **PARTIAL** — requirements specified, and the existing scorer shown to already measure every target capability. No code written |
| 6 Pilot readiness | **PARTIAL by design** — six-stage plan costed; blocked on the approvals the brief requires |

### What changed on disk

- `agent-env/delegation/` — the broker migrated out of the OB-SF worktree, a
  README enumerating every preserved security control, and a git-ignored `logs/`.
- `agent-env/lib/paths.mjs` — Node-side path resolver, same contract as
  `lib/Paths.ps1`.
- `agent-env/config/paths.json`, `agent-env/lib/Paths.ps1` — `sf5SourceRoot`,
  `sf5PinnedRef`, `delegationRoot`, `delegationLogDir`.
- `agent-env/scripts/New-EnvManifest.ps1` — nine new host/GPU/WSL/Docker probes;
  two defects fixed. `agent-env/scripts/wsl-prereqs.sh` — read-only in-distro probe.
- `agent-env/scripts/Test-V2Syntax.ps1` — a second runtime-trap pattern; four
  more scripts un-broken; three `SKILL.md` files repaired.
- `TRAINING.md`, `scripts/gguf_meta.py`.

### Blockers, exactly

- `BLOCKED: ~/.codex/config.toml - off limits by CLAUDE.md` — so whether a stale
  `obsf-local` MCP registration still points at the old worktree is unknown. It
  cannot cause a silent wrong-path read: the migrated broker now fails loudly on
  an unresolvable root.
- **The V2 after-run can no longer be compared against its baseline.**
  `agent-env/benchmarks/task-prompt.md` names `D:\OB-SF-Subclass` as the working
  root and that directory no longer exists. The prompt was **not** edited,
  because its SHA-256 is what makes the four preserved runs one experiment.
  Settling V2 now needs a v2 prompt *and* a new before-run of its own.
- **Two writing agents were active in this worktree at once**, against the
  project's own rule. The first probe here recorded "no distribution installed"
  at 00:11 and that became false at 00:16. Both readings are kept; nothing was
  deleted. No benchmark run should start until only one writer remains.
- The default Linux user is still BLOCKED, as the WSL section above records.
  Everything measured here ran as root in the distro.

### Next actions, in order

1. **Grant or refuse the approvals in [TRAINING.md](TRAINING.md) §Phase 6.**
   Everything downstream waits on this. The cheapest useful slice is stages 0–3:
   `python3-pip` and `python3-venv` in WSL, PyTorch on CUDA 12.8+, the 4-bit 9 B
   download, and the GGUF round-trip test **before** any training.
2. **Decide WSL networking.** `networkingMode=mirrored` in `~/.wslconfig` is the
   recommendation. The alternative, `OLLAMA_HOST=0.0.0.0`, exposes inference to
   the local network and is not recommended.
3. **Decide Docker.** M1/M2 cannot run without it. Docker Engine inside WSL
   avoids Docker Desktop entirely, but then the harness runs inside WSL too,
   which needs action 2 first; `lab/lock.py` already supports it.
4. **Confirm the observability choice** before anything is installed.
5. Only if V2's verdict still matters: author `task-prompt-v2.md` against
   `D:\OB-SF-Codex` and run a fresh before/after pair with no other writer active.

### Resource position

14.3 GB of 16.3 GB VRAM free; 15.7 GB of 31.7 GB host RAM free; 437 GB free on
D:. **C: has only 134.7 GB free and the WSL virtual disk lives there** — the
955 GB that WSL reports available on `/` is sparse-file illusion. The Hugging
Face cache belongs on D:.

## 2026-12-02 Local Agent Environment V2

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
