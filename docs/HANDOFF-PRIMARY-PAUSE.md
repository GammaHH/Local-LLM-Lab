# Primary computer pause and ownership handoff (2026-12-19)

Controlled maintenance pause chosen by the owner (Option B). It is not a
cancellation of Q4D, not a removal of the relay, not a merge, and not a claim
that autonomous handover works.

## Q4D checkpoint

- Branch `feature/qwen4-quant-tests`, Draft PR #2 (open, draft). `main` is
  `cc70398`; nothing was merged.
- Done: resource guard + negative controls; Q2_K_XL / IQ3_XXS / Q3_K_XL / Q4_K_XL
  placement and quality runs; filled context to 128K (Q2); MTP A/B; evidence
  digests under `docs/q4d/evidence/`; relay self-liveness fixes
  (`docs/RELAY-SELFLIVENESS.md` parts 1-3). Last verified: 429 unit tests pass.
- Remaining (ROADMAP): quality scorer improvements + negative controls (next
  action), repeats for variance, KV-cache quantisation / batch / threads, long
  context quality, Q3/IQ3 long context, Q4D-05/06/09/10 (migration
  recommendation is the owner's decision).
- Raw evidence stays local (`reports/q4d-*`, receipts, transcripts); digests only.

## RelayWatch checkpoint

- Scheduled task `LocalLLMLab-RelayWatch`: before the pause Ready/enabled, every
  20 min, `MultipleInstances=IgnoreNew`, `StartWhenAvailable`, wrapper
  `scripts/relay_watch_run.cmd`. Now **Disabled** (still registered; scripts,
  thresholds and state untouched).
- Local backup (gitignored, SHA-256 manifest inside):
  `reports/relay-handoff-20261219-192245/` -- task XML export, state, lease,
  evidence, run log, accepted versions (claude 2.1.341, codex 0.177.1 in WSL).
- State: branch `feature/qwen4-quant-tests`, `task_complete: false`,
  `launch_failures: 3` (circuit open; a human clears it), `last_action`
  2026-12-18T07:01:48.
- **Observed on 2026-12-18 (real scheduler ticks):** the release was honoured and
  the watcher launched a Claude (`acted`, 07:01); at 07:21 it was no longer running
  and had written **no receipt**; two later launches were BLOCKED (`claude does not
  run inside WSL`), opening the circuit. So tick -> liveness -> release -> agent
  start was seen; **continuation, receipt, development, commit were not.
  Autonomous acceptance is NOT achieved.** Open: why the launched Claude exited
  without a receipt, and why the WSL check failed afterwards.
- No continuation receipt exists; none was created.

## Ownership

Single-writer is a local lease plus session liveness; it is not a cross-machine
lock. The transfer to the secondary computer is an explicit owner action.

## Resuming later (needs HH's explicit authorization and a new transfer)

1. Secondary computer confirms it holds no write authority; clone/pull the branch
   at the recorded SHA.
2. On the primary: confirm no Claude/Codex session of this project is running
   (process table, bridge peers, lease), take a new ownership transfer.
3. Fix and re-test the two open launch issues; clear `launch_failures`.
4. Compare the live task with the XML backup; `Enable-ScheduledTask` only then.
5. Acceptance requires an observed tick -> agent start -> self-written receipt ->
   a development task -> tests -> commit -> push. No manual trigger, no simulated
   receipt.
