# Q4D — Qwen4-35B-A3B deployment workstream

Opened 2026-12-11 on `feature/qwen4-deployment`. Independent of M0–M8. Rules are
[CLAUDE.md](../../CLAUDE.md); pinned models, runtime and hardware are in
[REGISTRY.md](REGISTRY.md); the checkpoint is the top of
[HANDOFF.md](../../HANDOFF.md).

## Task queue

| Id | Task | State |
| --- | --- | --- |
| Q4D-00 | Environment and preflight | DONE |
| Q4D-01 | llama.cpp CUDA runtime, pinned | DONE: CUDA0 detected |
| Q4D-02 | UD-Q4_K_XL download with hash verification | DONE: 5/5 files verified |
| Q4D-03 | Reproducible inference: load, CUDA, zh-TW, JSON, tool calls, template, OpenAI API | PASS for load, CUDA, zh-TW, JSON, one tool call, API (8K context); performance not acceptable |
| Q4D-04 | Engram placement, lazy loading, offload, KV quantisation, MTP, batch, threads, context | PARTIAL: placement + `--cache-ram 0` + trim solved for Q2/Q3/IQ3; MTP +31-39% tok/s on Q2; KV quantisation, batch/ubatch, threads untested |
| Q4D-05 | Backend adapter in the harness; Ollama stays supported | PARTIAL: `lab/llamacpp_client.py`, not yet run against a real server |
| Q4D-06 | Alternative runtimes with credible Qwen4 support | TODO, only after Q4D-04 |
| Q4D-07 | Quantisation comparison, Pareto set | PARTIAL: E021-E022 (39-item set, one run per quant); needs repeats and a harder set |
| Q4D-08 | Long context 8K/32K/64K/128K, actually filled | PARTIAL: Q2_K_XL filled to 16K, 32K, 64K, 128K, needle found (E023); other quants and quality at length untested |
| Q4D-09 | Agent capability vs Qwen3.8-Coder, ground truth isolated | TODO |
| Q4D-10 | Migration recommendation | TODO, evidence-gated |
| RELAY | Repair and prove real continuation | Isolated acceptance PASS; schedule ENABLED 2026-12-12 12:01 with limits (Option A permissions, version allow-list, no GPU/inference work for relay) |

## Decision log

- 2026-12-11 — Runtime is the official prebuilt llama.cpp `b13171`, CUDA 13.5,
  not a source build: it postdates the Qwen4 merge (PR #33626, 2026-12-03), and
  the publisher's SHA-256 can be checked. The existing converter clone is untouched.
- 2026-12-11 — First quant is `UD-Q4_K_XL` (24.7 GB weights plus 11.5 GB engram).
  It is a candidate; Q4D-04 decides whether it fits this machine usefully.
- 2026-12-11 — Engram stays on CPU/SSD
  (`--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU`), the
  publisher's documented setting, to be verified from the startup log.
- 2026-12-11 — DUNE is not configured in this repository (no `.dune-hook.json`).
  The project stop gate remains the governance check. Nothing was installed.

- 2026-12-12 — The engram `-ot` override makes llama.cpp's automatic fit abort,
  so every layer goes to the GPU. Measured result is rejected as a deployment:
  about 4 tok/s, commit 61–63 GB against a 63–65 GB limit, no RAM available.
  Next candidate is explicit expert offload with `--n-cpu-moe`.

- 2026-12-12 (user decision): Option A permissions; relay may be enabled with limits; relay must not run Windows GPU stress or llama-server runs until the guard and permission boundary are accepted; raw evidence stays local, digests only (`EVIDENCE-PRIVACY.md`); no history rewrite or force-push this round; if UD-Q4_K_XL is unworkable, propose lower quants.
- 2026-12-12: relay enabled after checks: branch and workspace in state file, CLI allow-list (`configs/relay-accepted-versions.json`: claude 2.1.341, codex 0.177.1) with unit tests, a real tick that skipped because two live sessions exist, budgets and breaker proven earlier.

## Known issues

- **Q4D, open:** the placement sweep was stopped for critically low memory.
  Free memory before rerunning (the WSL VM and other applications compete);
  rerun only when the user asks.

- **Relay, fixed:** `wsl.exe --` expanded `$HOME`/`$NVM_DIR` early, so `codex`
  resolved to the Windows shim and died while tmux exited 0.
  Evidence: `reports/relay-launch-fix-20261211-230747/`.
- **Relay, fixed:** failed launches were not counted. Three consecutive failures
  now open a circuit, with 20/40/80-minute backoff.
- **Relay P0, fixed:** the window budget never refilled. It now refills when
  measured short-window usage falls or after 5 hours, separately from the
  consecutive-failure circuit.
- **Relay, fixed:** resume commands for both CLIs left no usable session
  (`codex queue` exits; `claude --resume` had no prompt).
- **Relay, fixed:** a Codex app-server daemon is not counted as a writer.
- **Relay, fixed:** interactive Windows sessions are now seen from their own
  transcript activity; before, only a hand-renewed lease protected them.
- **Relay, cleared 2026-12-12:** the user's WSL Codex now trusts the repository.
  Codex auto-updated to 0.177.1; start, resume and handover re-accepted.
- **Relay, open decision:** unattended Claude stalls at shell commands; Codex
  runs them in its sandbox. See [ALLOWLIST-PROPOSAL.md](ALLOWLIST-PROPOSAL.md).
- **Relay, open:** CLIs update themselves, so an accepted version can change
  under the schedule.
- **Relay, PARTIAL:** "wait when quota is insufficient" rests on unit tests and
  the 2026-12-04 observation, not on this acceptance round.

## Evidence index

| Evidence | What it shows |
| --- | --- |
| `reports/relay-accept-*/` | Real-agent runs, including the three early FAILs |
| `reports/relay-launch-fix-20261211-230747/` | Real WSL launch with a stand-in, after the fix |
| `configs/q4d-artifacts.json` | Pinned URLs, revisions, sizes and SHA-256 |
| `reports/q4d-fetch-*/result.json` | Per-file download verification |
