# HANDOFF

## 2026-12-19 — primary computer paused, ownership handed to the owner (Option B)

Maintenance pause, not cancellation. RelayWatch task Disabled (config exported, state backed up locally), Q4D and relay progress preserved, autonomous acceptance still NOT achieved (agent start seen on 12-18, no receipt, circuit open). Full checkpoint, restart plan and open issues: `docs/HANDOFF-PRIMARY-PAUSE.md`. Do not resume the relay without HH's authorization and a new ownership transfer. Next Q4D action: quality scorer improvements + negative controls (no GPU work).

## 2026-12-18 — released sessions no longer re-block; session-level ownership

- **Cause of the second failure:** the release exemption lived only while the bridge peer was listed; when the Desktop CLI exited, the peer vanished and the session's transcript (bumped by exit/reopen bookkeeping records) counted again. Report: `docs/RELAY-SELFLIVENESS.md` part 3.
- **Now:** liveness is per SESSION from the process table (Desktop CLIs carry `--resume <id>`), bridge peer and release marker. No process = cannot write. A vanished peer does not undo a release. Unreadable/unattributable = live. Skip records carry `liveness_sources`.
- **Ownership:** atomic lease (O_EXCL lock), a session-named lease belongs to that session, project `UserPromptSubmit` hook (`scripts/ownership_guard.py`) blocks a prompt from a session that does not hold a live lease. 429 tests pass (race and negative controls included).
- **Blocking the first real relay right now (owner action):** old session `6d95c20c` (resident, unreleased) and peer `claude-Local-LLM-Lab-2` (no session id). Close them; nothing is killed by agents.
- **Real acceptance still pending:** scheduler tick -> liveness -> agent start -> receipt -> task -> test -> commit -> push.

## 2026-12-17 (night) — why the first autonomous relay did not start, and the release mechanism

- **Cause:** the `idle` peer was a live, resident Claude Desktop process (bridge pid 74148 under claude.exe 49432), not a stale registration. Desktop never exits after a turn and the bridge has no deregistration/heartbeat, so a fail-closed watcher had no exit. A second peer (`-2`, a fork) also blocks. Report: `docs/RELAY-SELFLIVENESS.md` part 2.
- **Mechanism added:** the outgoing session runs `python scripts/relay_release.py --agent claude --session <id>` after HANDOFF and the final commit, then ends its turn. `lab/session_liveness.py` frees only that exact session, only while the bridge says idle and its transcript stays silent; any later turn voids it. Unknown, busy, unbound, unreadable stay live. Peers read failure is BLOCKED.
- **Tests:** 403 pass (21 new). Simulation only.
- **Still to be observed for real:** scheduler tick -> release honoured -> agent start -> receipt -> a development task -> test -> commit -> push. The owner closes `claude-Local-LLM-Lab-2`; nobody triggers the scheduler by hand; no receipt is simulated.
- **Next agent's task is unchanged:** quality scorer improvements and negative controls (see the entry below). If this file is being read by an agent the watcher started, the relay worked: write your receipt first.
- There is no separate CHECKPOINT file; this entry and `relay-watch-state.json` are the checkpoint.

## 2026-12-17 (evening) — handover prepared for the first autonomous relay

**For the next agent (you were started by the watcher, not by a person):**
1. Append one line to `reports/relay-continuation-receipt.jsonl` first (agent, time, "read HANDOFF"). It is local only.
2. Branch `feature/qwen4-quant-tests`, Draft PR GammaHH/Local-LLM-Lab#2. Do not merge main.
3. **Priority 1: improve the Q4D quality scorer and add negative controls** (`scripts/q4d_quality_set.py`, grading in `scripts/q4d_probe.py`). Wrong answers, empty output, simplified-Chinese output, malformed JSON and a missing tool call must all score as failures; known weak spot: the zh-TW check once flagged valid Traditional characters (存, 理, 于). Stdlib only, unit tests, then the full suite (`python -m unittest discover -s tests`, 382 pass at handover).
4. Priority 2: other code/test/doc tasks in `docs/q4d/ROADMAP.md`.
5. **Do not** run GPU stress tests, `q4d_probe.py` or any llama-server inference; do not push raw logs, captures, transcripts or receipts (digests only); no optimizer-driven training.
6. Finish by committing and pushing to the feature branch, and update this file.

State at handover: all work committed (643a06a plus this handover commit); Qwen4 results are in `docs/q4d/REGISTRY.md` and the 2026-12-12 entry below; relay fix in `docs/RELAY-SELFLIVENESS.md`. Relay state registers branch `feature/qwen4-quant-tests`, `task_complete: false`. Scheduler enabled; WSL CLIs claude 2.1.341 / codex 0.177.1 match the allow-list.

Acceptance still to be observed (nothing simulated): scheduler tick on its own, quota read, no self-blocking, single-writer behaviour, agent start, receipt written by the agent, a real development task finished, watcher confirms continuation. If an idle, unknown or leftover bridge peer blocks it, keep the record and diagnose; do not remove the single-writer check.

## 2026-12-17 — relay self-induced liveness diagnosed and fixed; schedule re-enabled

- **Cause (proved by a controlled probe):** the bridge's `usage_limits` runs `claude /usage` in the caller's working directory; run from the repo root, each quota read wrote a transcript into this project's own folder and `native_writers()` counted it as a developer. Detail and tables: `docs/RELAY-SELFLIVENESS.md`.
- **Fix:** quota and `peers` reads run from a neutral temp directory; a probe that still writes into the project folder is BLOCKED (fail-closed); bridge peers with `cwd` in the project (busy/idle/unknown) add protection. Nothing is excluded by size, keyword or age. 11 new negative-control tests, 382 pass.
- **Logs:** `relay-watch-evidence.jsonl`, `relay-watch-run.log`, `stop-gate-evidence.jsonl` untracked and ignored (local kept, no history rewrite).
- **Schedule:** paused during the repair, re-enabled afterwards; permissions unchanged.
- **Not verified:** first autonomous handover in the real environment. It needs all Claude/Codex sessions on this project idle past the lease TTL and 1800 s; watch the local evidence file.
## 2026-12-12 15:45 — quant comparison, long context and MTP A/B done for Q2_K_XL; Q4 not feasible

- **Working config (recommended for now):** UD-Q2_K_XL or UD-Q3_K_XL, `-c 8192 --jinja --parallel 1 --load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU --fit off --cache-ram 0 --n-cpu-moe 18` (Q2; 24 for Q3), probe flag `--trim-load`. Speeds and quality in `docs/q4d/REGISTRY.md` E015-E024; digests in `docs/q4d/evidence/`.
- **Key findings:** VRAM counts toward Windows commit (limit 55.7 GB, baseline 66%) so VRAM is capped near 10-12 GB by the 90% stop; llama-server's default 8 GiB prompt cache made commit creep, `--cache-ram 0` fixes it; `--trim-load` keeps Available RAM honest while loading.
- **Quality (39 items, one run):** Q4 36, Q3 36, IQ3 34, Q2 34; hard multi-step set 12, 10, 9, 8 of 13. Q4 only runs short prompts inside the guard (13-18 tok/s).
- **Long context, Q2:** filled 16K/32K/64K/128K, needle found each time; TTFT 19 s / 73 s / 171 s / 423 s; 128K commit 89.1%.
- **MTP (last, as ordered):** +31-39% tok/s at ncmoe 27 with 65-100% draft acceptance; costs about 2 GB VRAM, so it needs more experts on CPU.
- **Not done:** repeats for variance; KV cache quantisation, batch/ubatch, thread tuning; quality at long context; Q3/IQ3 long context; agent comparison vs Qwen3.8-Coder (Q4D-09); migration recommendation (Q4D-10, needs the owner).
- **Relay:** enabled; every tick so far skipped (live sessions). First autonomous relay not yet observed.

## 2026-12-12 15:00 — Qwen4 is usable on this machine at Q2_K_XL and Q3_K_XL

- **Result (E015-E017, local evidence, digests in `docs/q4d/evidence/`):** UD-Q2_K_XL with `--n-cpu-moe 18 --fit off --trim-load`, ctx 8192: PASS, 33-35 tok/s, TTFT under 1 s, 5217-token prompt in 8.2 s (UD-Q4_K_XL all on GPU: 4 tok/s, 113 s), zh-TW, JSON, tool call pass, no paging. UD-Q3_K_XL `--n-cpu-moe 22`: PASS, 25-28 tok/s, commit max 89.8% (tight). UD-Q4_K_XL `--n-cpu-moe 28`: ABORTED by the guard on the long prompt; not feasible.
- **Why placement works:** VRAM allocations count toward Windows commit (limit 55.7 GB, baseline 66%), so VRAM use is capped near 11-12 GB by the 90% stop; the rest of the experts stay file-mapped on the CPU. `--trim-load` (probe flag) keeps Available RAM honest during loading.
- **Not yet known:** answer quality of the lower quants (speed alone is not success). IQ3_XXS still downloading. Next: quality comparison on identical prompts, then ctx 16K/32K, then MTP A/B last.
- **Exact next action:** when `UD-IQ3_XXS` shows a `.verified` stamp, `python scripts/q4d_probe.py iq3xxs-ncmoe20-8k --ctx 8192 --trim-load --model <IQ3 shard 1> --limit preflight_max_commit_pct=75 -- --n-cpu-moe 20 --fit off`. Then design a fixed quality set (same prompts/sampling for every quant) before any quant is recommended.

## 2026-12-12 14:30 — PR #1 was merged by the owner; work continues on feature/qwen4-quant-tests (Draft PR #2)

- **PR #1 is MERGED** (owner, 06:30Z, merge commit cc70398). I did not merge it. A merged PR cannot go back to draft; new work is on `feature/qwen4-quant-tests` with Draft PR #2. Never merge either from here.
- **Done this round:** guard negative controls (NaN, inf, zero commit limit, missing paging counters; 28 guard tests); 21 raw evidence files untracked (local copies kept); `main` raw-evidence inventory in `docs/q4d/EVIDENCE-PRIVACY.md` (no credentials or e-mail, only user names in paths).
- **Downloads:** UD-Q3_K_XL verified; UD-Q2_K_XL and UD-IQ3_XXS resuming after DNS/TLS drops (`python scripts/q4d_fetch.py model-q2kxl model-iq3xxs`). Shard 2 (engram) already copied into all three folders with stamps.
- **Test order (user):** Q2_K_XL, then IQ3_XXS, then Q3_K_XL, Q4_K_XL stays as the reference. Same runtime b13171, same prompts, `--ctx`, temperature 0 and `scripts/q4d_probe.py` for each. Stability, zh-TW, JSON, tool call first; then larger context; MTP A/B last. An ABORTED run's tokens/s is never sustained performance.
- **Relay:** enabled, ticks every 20 min, all skipped so far because live sessions exist; the first autonomous relay has not happened yet.

## 2026-12-12 12:05 — Resource Safety Guard built and verified; evidence privacy changed

- **Decisions received (user, 2026-12-12):** build and verify a resource guard before any more inference; one configuration at a time, small context, no MTP; relay Option A, limited enabling allowed only after the checklist, no Windows GPU stress runs by relay yet; raw evidence no longer pushed (see `docs/q4d/EVIDENCE-PRIVACY.md`); no history rewrite, no force-push, no deletion.
- **Guard:** `lab/resource_guard.py` (pure decisions, tests in `tests/test_resource_guard.py`) wired into `scripts/q4d_probe.py`. Stops on RAM < 3 GiB, commit > 90%, GPU > 85 C, sustained page-file writes (median over 10 s), page-ins with scarce RAM, lost or stale monitoring, a 1800 s run cap; refuses to start when RAM < 8 GiB, commit > 60%, another llama-server runs or the port is taken; kills only its own server by pid and records that it is gone.
- **Live checks (local evidence, digests in `docs/q4d/evidence/`):** RAM trip and commit trip both ABORTED within seconds, server gone, port free, no llama-server left. The commit trip was real: with the default placement, commit went 66% to 98.5% within 4 s of server start.
- **Finding:** machine commit sits at 66% with nothing of mine running, so the 60% preflight refuses real runs until something else frees commit. Next: find who holds it, then choose the preflight value from evidence.
- **Placement runs (E008-E010):** `--cpu-moe`, `--n-cpu-moe 22`, `--n-cpu-moe 19`, all ctx 1024-2048, no MTP, `--fit off`. Each was stopped by the guard on available RAM or paging; cleanup verified each time. `--cpu-moe` ran 12.6 tok/s before the stop. UD-Q4_K_XL does not fit this machine inside the guard.
- **Lower quants:** downloading UD-Q2_K_XL, UD-IQ3_XXS, UD-Q3_K_XL main shards (`python scripts/q4d_fetch.py model-q2kxl model-iq3xxs model-q3kxl`, resumable). The engram shard is byte-identical to the Q4_K_XL one; copy it (and its `.verified` stamp) into each quant folder, do not download it again.
- **Relay ENABLED 12:01** with limits: version allow-list, task text forbids GPU/inference work, claude weekly quota is high so a handover would go to Codex. Disable it with `Disable-ScheduledTask LocalLLMLab-RelayWatch` if anything looks wrong.
- **Exact next action:** when a quant finishes downloading, copy shard 2, then `python scripts/q4d_probe.py <name> --ctx 2048 --quick --limit preflight_max_commit_pct=75 -- --n-cpu-moe N --fit off`, smallest first; one run at a time.

## 2026-12-12 00:45 — Qwen4 runs, but not well; placement sweep stopped for low memory

- **Verified** (`reports/q4d-infer-20261212-003359-first-load/`): UD-Q4_K_XL loads in 43 s at 8K context; Traditional Chinese, JSON and a tool call pass; OpenAI-compatible API works.
- **Rejected configuration:** all 42 layers on GPU. TTFT 3.7 s cold and 3.4 s warm, 3.9–4.4 tok/s, 113 s to first token on 5217 tokens, commit at the limit, paging.
- **Invalid:** `…-ncmoe24/` (interrupted). It showed 11.3 GiB model buffer on GPU and a 51 GB commit peak before stopping.
- **Exact next action, only when the user asks:** `python scripts/q4d_probe.py ncmoe24 -- --n-cpu-moe 24 -lv 4`, then 28 and 41, one at a time with memory checked first.
- **Waiting on the user:** that rerun; enabling `LocalLLMLab-RelayWatch` (Disabled); the permissions choice.

## 2026-12-12 00:05 — Codex 0.177.1 accepted; trust cleared; permissions proposal waiting

- **Verified:** `/mnt/d/Local-LLM-Lab` is trusted by WSL Codex; start, resume and handover pass on 0.177.1; the app-server daemons are not counted as writers.
- **Waiting on the user:** the choice in [docs/q4d/ALLOWLIST-PROPOSAL.md](docs/q4d/ALLOWLIST-PROPOSAL.md), and whether to enable `LocalLLMLab-RelayWatch` (still Disabled).
- **In progress:** second model shard downloading; the first is verified.
- **Exact next action:** unchanged, first Qwen4 inference with memory, paging, I/O and TTFT measurements.

## 2026-12-11 23:30 — Relay accepted in isolation; production schedule still Disabled

- **Verified with real agents** (`reports/relay-accept-*/`): Claude and Codex fresh start, self-resume, and handover both ways, each solving a task checked independently; failed launches back off and open the circuit; a finished task is not restarted. 344 tests.
- **Not enabled, because:** WSL Codex does not trust this repository, and unattended agents stall at the first shell command. Both are the user's decisions; see Known issues in [docs/q4d/ROADMAP.md](docs/q4d/ROADMAP.md).
- **Persisted task** now points at Q4D on `feature/qwen4-deployment`.
- **In progress:** model download (`scripts/q4d_fetch.py`, resumable).
- **Exact next action:** on `VERDICT=PASS`, start `llama-server` on UD-Q4_K_XL with the engram on CPU, and record committed memory, page file, SSD I/O, RAM, VRAM, and cold and warm TTFT. A load that works only by paging is not a good deployment.

## 2026-12-11 — Q4D opened; relay launch repaired; model downloading

- **Task:** Q4D workstream, [docs/q4d/ROADMAP.md](docs/q4d/ROADMAP.md). Registries in [docs/q4d/REGISTRY.md](docs/q4d/REGISTRY.md).
- **Branch:** `feature/qwen4-deployment` (after `f149254`). Not to be merged without independent acceptance.
- **Verified:** relay launch boundary fixed and checked with a stand-in; failed launches now have a retry budget; llama.cpp b13171 sees CUDA0; 335 tests pass.
- **In progress:** `python scripts/q4d_fetch.py runtime model-q4kxl mtp-q8` (resumable; rerun it if interrupted).
- **Unproven:** no real agent has written a continuation receipt. `LocalLLMLab-RelayWatch` is still Disabled.
- **Exact next action:** when the fetch reports `VERDICT=PASS`, start `llama-server` on UD-Q4_K_XL with the engram on CPU (Q4D-03).
- **Lease:** claude, `.claude/repo-owner.json`.
- **Resources:** about 38 GB of downloads to D:, 700 MB runtime. No paid credits.

## 2026-12-04 03:20 — Auto Resume RCA: liveness now decides before quota

The autonomous resume failed for real, was diagnosed, fixed and re-validated.
Full analysis: [reports/20261204-auto-resume-rca.md](reports/20261204-auto-resume-rca.md).

### What had gone wrong

Three scheduler ticks (02:21, 02:41, 03:01) ran cleanly, logged `checkpoint`
and did nothing, while `tmux ls` reported "no server running", the task was
unfinished, and Codex sat at short 0% / weekly 19% on plan quota — fully
qualified to take over.

The decision came from the usage percentage alone. `checkpoint` means "persist
state and keep working" and presumes someone **is** working; Claude's weekly at
83% put it in the 80–90% band, where `decide()` returns `checkpoint` and never
searches for a successor, because it only searches past 90%. The system had
already computed `codex has room` and discarded it.

### What changed

- `plan(self_running=...)`. Liveness first, quota second. A stopped agent with
  unfinished work: resume self, else hand over to an eligible successor **at any
  own percentage**, else `WAITING_FOR_RESET`. `checkpoint` and `continue` are
  not outcomes for an agent that has stopped.
- `successor_for()` judges a successor on **its own** two windows.
- The resume gate no longer compares a single summary figure to one ceiling —
  found while validating, and the same single-figure mistake the project's rules
  forbid. Both windows, both documented ceilings. **Neither ceiling was raised**;
  tests pin them at 60% and 80%.
- A **live lease blocks everything, whoever holds it**. This is the only thing
  that sees a native Windows session: the tmux check looks inside WSL, and a
  Windows session was editing this repository while those records were written.
- The lease is taken for the agent that will **write** — the successor, on a
  handover — not for whoever ran the watcher.
- Continuation is no longer conflated with liveness. See below.

### Acceptance, split honestly

Validated with real scheduler triggers, real quota and real tmux sessions in an
isolated worktree: [reports/20261204-032000-relay-e2e-validation/](reports/20261204-032000-relay-e2e-validation/).

**PASS** — the corrected decision path outside any agent session; project-wide
liveness carried into the decision; both windows with blockers named per agent
and per window; a receipt confirms continuation; a live session without a
receipt does **not** pass; a dead session without one is a recorded failure.

**NOT PROVEN** — a real model reading HANDOFF.md and continuing. At 03:14 Codex's
short window had crossed the 60% ceiling (59% → 63%) and Claude's weekly was at
85%, so no agent was an eligible successor and `WAITING_FOR_RESET` was correct.
Forcing it would have meant raising a ceiling or spending credits. Neither was
done. The receipt used in the plumbing tests was written by a labelled stand-in,
never by a model, and says so in its own text.

### What happens next without anybody present

`LocalLLMLab-RelayWatch` is registered, every 20 minutes. When Codex's short
window resets (~07:25) or Claude's weekly resets (Dec 5, 4pm), it will hand the
registered task over, launch the successor in tmux, and on the following tick
record `continuation_confirmed` against a receipt the successor wrote itself.

Watch for, in `reports/relay-watch-evidence.jsonl`:

```
outcome: acted           + continuation_confirmed: null   <- a session came up
outcome: verification    + continuation_confirmed: true   <- the work resumed
```

### Quota at this checkpoint

  - **claude**: short 12%, weekly 85% — can work, cannot receive work
  - **codex**: short 63%, weekly 29%, plan quota (no longer on credits)

### Still gated

Optimizer-driven model training. `configs/qlora-pilot.json` remains deliberately
unrun. The infrastructure scope stays frozen: this was a repair, not an
extension.


## 2026-12-04 00:3x — Agent infrastructure milestone CLOSED and frozen

The infrastructure cycle is finished. From here the work returns to model
research, and the relay exists only to keep that research from stopping
permanently when quota runs out.

### Quota at close

  - **claude**: short 73%, weekly 83%
  - **codex**: short 100%, weekly 19%, **running on credits**

Claude is in the checkpoint band (83% weekly) and can still work; Codex's
short window is spent and it is **running on credits**, so it is disqualified
from receiving work until that window resets near 02:16.

### Autonomous resumption is live

`LocalLLMLab-RelayWatch` is registered with Windows Task Scheduler, runs every
20 minutes as a user task with no elevation, and **needs no human
intervention**. It reads the live quota through Agent Bridge, checks both
windows, and acts only when every guard passes.

Observed, not simulated:

- It ran autonomously from the scheduler (`LastTaskResult=0`) and **refused**
  because a live Claude session existed — "a running agent is never resumed".
- It read both windows correctly and reported `checkpoint` at 82–83%.
- It attempted a resume and honestly reported **`unproven`** when no live
  session appeared, rather than treating exit 0 as success.

Still pending real evidence: an `outcome: acted` entry with
`agent_running_after: true`. That needs quota below the resume ceiling, so it
will arrive after a reset — **recorded automatically**, without anyone waiting
up for it. Simulation PASS is not counted as this evidence.

### What a successor picks up

1. **Return to model research.** The infrastructure is frozen; do not extend it.
2. `configs/qlora-pilot.json` is reproducible and deliberately **not run**.
   Optimizer-driven training remains **unauthorized**.
3. Q8_0 at 128K runs 100% on GPU — the standing inference result, undisturbed.
4. If quota interrupts work, the watcher resumes it or hands to Codex from this
   checkpoint. Nothing needs to be arranged by hand.

### Two bugs worth remembering

Both were found by trying to obtain real evidence rather than trusting a green
rehearsal:

- The watcher launched the resumed CLI as a direct child, so the session died
  with the watcher and its own verification could never have succeeded. It now
  launches inside tmux.
- A relay with no live source session **held**, which meant an autonomous
  watcher could never hand over — by the time it runs, the source agent has
  usually stopped. It now seeds the successor from `HANDOFF.md` and states
  plainly that the transcript does not come with it.

### Deliberate non-actions

- No credit spent, and none can be spent automatically.
- No optimizer step.
- Windows CLIs, sessions and credentials untouched; they remain the fallback.
- A ceiling override exists for controlled testing, defaults to the safe value,
  and is recorded in the evidence whenever used. Auto Mode **denied** the two
  attempts to use it, which is the control working correctly.

## 2026-12-04 00:0x — CHECKPOINT at 81%: relay built, handover to Codex deferred

Written because the quota mechanism asked for it, not on a schedule: a live read
returned `claude=81%`, `action: checkpoint`, exit 1. This is the safe checkpoint
a handover would start from.

### Why the handover to Codex is NOT happening right now

Codex was the designated successor and is no longer eligible:

```
codex [plus]: 5-hour window 100% used (resets 2:16am), weekly 19% used,
              usable, plan limit reached, running on credits (1 left)
```

Its weekly figure is still healthy at 19%, but its 5-hour window is spent and it
is **running on credits**. Handing over would spend a paid credit, which is
forbidden. The relay refuses this on its own: the successor ceiling excludes an
agent at 100%, and an explicit guard now refuses any successor whose detail
reports `plan limit reached` regardless of its percentage.

**The handover is deferred, not cancelled.** Codex's 5-hour window resets about
02:16 local. After that it is eligible again on plan quota, with its weekly
budget almost untouched. Claude's own weekly does not reset until Dec 5, 4pm, so
Claude is the constrained agent over the next day and the handover remains the
right move — just after 02:16, not before.

### State at this checkpoint

- Branch `main`, working tree clean at commit `f1383d4`.
- **253 tests pass.**
- WSL2 mirrored networking live; Windows Ollama reachable from the distro at
  `127.0.0.1:11434` and still bound to loopback only.
- Linux-native Claude Code 2.1.335 and codex-cli 0.173.0, both authenticated,
  both under session-handoff 0.7.6's managed launcher.
- Bidirectional migration verified live in an isolated repo, both directions,
  with conversation continuity confirmed by the migrated session itself.
- tmux sessions `llmlab-claude` and `llmlab-codex` live in `/mnt/d/Local-LLM-Lab`.
- Quantisation results unchanged and undisturbed: Q8_0 at 128K runs 100% on GPU.

### What a successor picks up

In priority order:

1. **Nothing is blocked on code.** The relay decides correctly and refuses
   correctly; what it waits for is Codex's window reset.
2. The rollback verification for the managed launcher was mid-run at this
   checkpoint — `scripts/wsl-rollback-verify.sh`, uninstall then reinstall of
   the codex client only. Confirm `codex` is managed again and
   `doctor --human` reports both clients ready.
3. Optimizer-driven training remains **unauthorized**. `configs/qlora-pilot.json`
   is reproducible and deliberately not run.

### Deliberate non-actions

- No credit spent, and none will be automatically.
- No optimizer step.
- Windows CLIs, sessions and credentials untouched; they remain the fallback.
- OpenSSH still deferred.


## 2026-12-03 本地訓練環境

Ubuntu 24.04.5 LTS 已由官方 SHA-256 驗證的本機映像離線安裝，發行版名稱 `Ubuntu-24.04`，WSL 版本 2。客體成功列舉 RTX 5060 Ti（16,311 MiB），CUDA Driver API 13.5 回報一張卡。Python 3.12.3 已可用，PyTorch 與 `python3-venv` 所需的 `ensurepip` 仍待安裝。預設 Linux 使用者確認因無人值守沙箱拒絕 WSL 存取而 BLOCKED。

Claude 接續時可直接依 [WSL2 交接與實測紀錄](reports/wsl-20261203-handoff.md) 完成一般使用者確認、建立隔離環境並執行 CUDA 張量測試。該報告包含原始紀錄位置、套件指令與目前驗收範圍。

## 2026-12-03 — inference optimisation: PASS, and two plans

| Item | Verdict |
| --- | --- |
| Highest precision at 100% GPU | **Q8_0 at 128,000 tokens**, 0% CPU, 11,389 of 16,311 MiB, 4.9 GB spare. Prefill 3,333 tok/s, generation 45.6 tok/s |
| Every level reached 128K | **PASS** — Q8_0, Q6_K and Q4_K_M all 100% GPU at 128K, so escalation never had to stop |
| Tool-call fidelity at every level | **PASS, byte-exact vs F16**, Q4_K_M at 128K included. Checked, not assumed: a model can stay fluent while losing a structured format |
| F16 | Not a candidate and not measured — 16.69 GB of weights exceeds 16,311 MiB before any KV cache. Arithmetic, not an experiment |
| Everyday deployment | **Q4_K_M at 128K** — 70.6 tok/s, 55% faster, tool calls still exact, 8.2 GB |
| Deployed models | **untouched**, digests `cc58eacf0e3e` and `7b0f9578a2b0` unchanged. No Ollama server setting changed |

**Context is nearly free on this model:** Q8_0 grew only **1,518 MiB from 8K to
128K.** Two causes compound — the architecture is hybrid, so only **8 of 32
layers hold a KV cache** (24 are SSM/linear attention), and the server's KV
cache was **already `q4_0`**. Without that second fact the numbers are
inexplicable, which is the practical argument for reading the running server
rather than the repository.

**Q8_0 prefills faster than Q4_K_M** (3,333 vs 2,915 tok/s), inverting the
usual expectation: prefill is compute-bound and Q8_0 has the cheapest
dequantisation path, while K-quants unpack superblocks. Generation behaves
normally and is bandwidth-bound.

**Inference feasibility is not training feasibility.** 128K serves well here
and is still impossible to train at; the training budget in
`configs/qlora-pilot.json` stands at 4,096.

Detail: [reports/20261203-inference-optimisation.md](reports/20261203-inference-optimisation.md).

## Planned — move the CLIs into WSL2 and adopt session-handoff (plan only)

[docs/MIGRATION-wsl-agents.md](docs/MIGRATION-wsl-agents.md). **Nothing changed
yet**, as instructed: no launcher touched, no global hook, no telemetry, no
Windows session or CLI removed.

The read-only review settled the build-versus-port question. `session-handoff`
is MIT, actively maintained, and its managed launcher is a **Unix PTY
supervisor** — `fcntl` and `termios` do not exist on Windows, so
`session_switch.py` cannot even be imported there, let alone `pty.fork`,
`SIGWINCH` and `flock`. A port is a rewrite of the supervisor and a permanent
fork, so moving the CLIs to the Linux environment we already have is cheaper.
Its `checkpoint.py` and `migration_engine.py` are already pure cross-platform
stdlib and need **no modification**; it already records repo, branch, HEAD and
working-tree state, verifies history by SHA-256 plus item count, and has real
duplicate-start protection and stale-holder recovery. Its one gap is that **no
quota trigger exists anywhere in it** — so Bridge `usage_limits` supplies the
trigger as an upstream-compatible extension, not a fork.

**Two blockers need your decision:**

- `BLOCKED: http://127.0.0.1:11434 and http://172.26.176.1:11434 from WSL - UNREACHABLE`
  — Ollama binds `127.0.0.1` only and there is no `.wslconfig`, so NAT-mode WSL
  cannot reach it. Recommended fix is `networkingMode=mirrored`: user-level
  file, no admin, reversible by deleting it, but it needs `wsl --shutdown`.
  Changing `OLLAMA_HOST` is rejected — a forbidden global change that would
  expose the server to the LAN.
- `BLOCKED: sudo apt-get install -y openssh-server - sudo: a password is required`
  — blocks only *remote* takeover. **tmux 3.4 is already present**, so
  persistent sessions need nothing.

Everything else needs no sudo: nvm into `$HOME` (writable, HTTPS 200), 945 GB
free on ext4, git and python3 present, GPU visible, repo readable at
`/mnt/d/Local-LLM-Lab` on branch `main`.

## Planned next milestone — Quota-aware Agent Relay (not started)

Design recorded in [docs/MILESTONE-agent-relay.md](docs/MILESTONE-agent-relay.md).
Every layer already exists except a lightweight orchestrator: Agent Bridge
`usage_limits` is the quota source and is **already proven** in this project,
the local CLIs do the starting and resuming, `HANDOFF.md` plus a checkpoint
carries context, and the migrated stop gate supplies the completion condition.
Direct CLI invocation is to be tried before any Bridge messaging or peer
discovery — the latter has already been BLOCKED here once. Checkpoint at 80%,
evaluate relay at 90%, relay again after a reset only at a safe point. Guard
against double start, infinite relay and lost work; never violate single
writer; never bypass a permission prompt or a service's usage limits.

## 2026-12-03 17:xx — dataset builder, stage 2, Benchmark V3, observability

Sole write ownership retained: `ACTIVE`. Detail: [TRAINING.md](TRAINING.md)
§Executed — stage 2, and §Phase 5.

| Item | Verdict |
| --- | --- |
| Dataset builder | **PASS** — `lab/dataset_builder.py`. Five record classes; metrics from the stream, not the run's self-report; credential redaction; answer-key policy; deterministic rebuild proved by building twice |
| Validation against the 4 real runs | **PASS as a refusal** — under default policy all four are refused, the contaminated one three independent ways. With the answer key supplied, all four carry derived answers, so **these runs yield no training data while the V2 task is also the V2 eval task.** A finding, not a defect |
| Stage 2 — checkpoint | **PASS** — 18.85 GB, not ~6 GB: the model is multimodal and no trainable 4-bit repo exists. 5 LFS files hash-verified byte-exact against the Hub; revision pinned to the same commit the deployed Ollama model records |
| Stage 2 — frameworks | **PASS** — transformers 5.25.1, peft 0.22.0, bitsandbytes 0.50.2. **NF4 exercised on sm_120: 0.9956 correlation vs fp32**, adapter gradients flow, base stays frozen. torch unchanged behind a guard |
| Stage 2 — load and generate | **PASS** — `AutoModelForImageTextToText`, 202.8 s. VRAM 2,365 → 10,104 MiB; **peak 10,394 of 16,311, 5,917 free.** Host RAM cost 926 MB. Replied `READY` exactly and emitted a tool call |
| Benchmark V3 | **PASS** — hermetic seeded fixture, rebuilds byte-identically. Scoring reuses the builder's metrics so grading and training cannot drift. **Determinism finally measurable**, because V3 scores a run pair |
| ollama-monitor | **PARTIAL** — installed from commit `600b98d` and loopback-verified, but see the review findings below |
| Stage 3 — round-trip | **PASS, 16/16.** NF4 under transformers and F16 under Ollama produce **byte-identical** greedy output; tokenizer ids, all four probe token counts, the 3,916-char chat template and the full tool-call grammar survived. Deployed tags verified untouched afterwards |
| Stage 3 — limits of that PASS | Generations were 4 and 21 tokens, and precision divergence usually appears later, so the conversion is sound rather than long outputs guaranteed. Text tower only (379 of 760 tensors, no vision projector). F16 only — whether a *quantised* conversion round-trips is a separate question |

**Three findings that change the training configuration:**

- **A plain 4-bit load is not frozen:** 2,040,130,800 trainable elements. The
  NF4 base is frozen by quantisation; the vision tower and embedding/head came
  back trainable in bf16. `configs/qlora-pilot.json` now requires explicit
  freezing **and a trainable-count assertion that refuses to start.**
- **Three vocabulary numbers, all real:** 248,044 / 248,077 / 248,320. The
  embedding table is padded larger than the vocab; an export assuming they
  match will mis-slice the head.
- **The tool-call format is more specific than the template showed.** The
  template revealed `<function=...>`; only a real generation showed
  `<parameter=NAME>value</parameter>` nested inside. That is the likeliest
  silent casualty of GGUF conversion.

**ollama-monitor, and how the review changed the install:** `main.py` binds
`0.0.0.0` with **no environment override**, exposing the dashboard *and* its
Ollama proxy to the LAN, and `/api/auth/setup` is unauthenticated until a
password exists — empirically confirmed, `{"password_set":false}`. It is
therefore never launched through `main.py`; `uvicorn main:app --host 127.0.0.1`
bypasses that block with no edit to third-party source, and the listener was
verified bound to `127.0.0.1` only. The Windows installer is **not run**: it
requires Administrator and silently winget-installs NSSM as an auto-start
service. It also had to go on Windows, not WSL — in the distro it found no
Ollama logs and could not reach the API, the same NAT limit already recorded.
The project is 4 stars, created 2026-06-14 and untouched since 2026-06-15. The
documented `/api/health` path does not exist.

**BLOCKED lines, exactly:**

- `BLOCKED: convert_hf_to_gguf.py - Permission for this action was denied by the Claude Code auto mode classifier. Reason: [Undermining Oversight].`
- `BLOCKED: sudo - sudo: a password is required` (unchanged; no password requested, supplied or stored)

**Resource position:** D: 419 GB free (checkpoint 18.85 GB + HF cache + tools).
C: unchanged by this cycle. GPU returns to ~2.4 GB idle after each probe.

**Two defects found by running things rather than reading them:** the path
matcher accepted only backslash drive paths, so forward-slash and POSIX paths
matched nothing and every path-derived metric under-counted silently — a score
of 1.0 from seeing *no* paths is indistinguishable from a perfect one. And the
Authorization redaction let `\S+` consume the word "Bearer" and stop,
publishing the token while reporting that it had fired. Both regression-tested.

**138 tests pass. No optimizer step has been taken.**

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

