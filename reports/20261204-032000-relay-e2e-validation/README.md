# End-to-end validation of the corrected relay — 2026-12-04 03:14–03:20

Real Windows Task Scheduler triggers, real quota reads through Agent Bridge,
real tmux sessions in WSL2. Run in an isolated git worktree
(branch `relay-validation`) so the main checkout was never a second writer.

Scheduled task: `LocalLLMLab-RelayValidation`, `LastTaskResult = 0` on all four
runs — recorded here because exit 0 is necessary and not sufficient, which is
the whole point of the files beside it.

## What is PROVEN, and what is not

| Leg | Verdict | Evidence |
| --- | --- | --- |
| The corrected decision path runs outside any agent session, on real quota | **PASS** | record 1 |
| Liveness is established project-wide and carried into the decision | **PASS** | `self_running: false`, `live: {claude: false, codex: false}` |
| Both windows assessed, blockers named per agent and per window | **PASS** | `blockers: {claude: weekly, codex: short}` |
| A receipt written by the launched session confirms continuation | **PASS** | record 2 |
| A live session with no receipt is NOT a pass | **PASS** | record 3 |
| A dead session with no receipt is a recorded failure, lease released | **PASS** | record 4 |
| A real model reads HANDOFF.md and continues the task | **NOT PROVEN** | see below |

The receipt in records 2–4 was written by `stand-in-receipt-writer.sh`, not by a
model. It proves the launch, detection, pane capture and state transitions —
the plumbing — with real processes. It does **not** prove a model's
comprehension, and it is labelled as a stand-in in the receipt line itself so
it can never be mistaken for continuation evidence later.

## Why the last leg is not proven

At 03:14 the scheduler read, live: `claude` short 12% / weekly 85%; `codex`
short 63% / weekly 29%. Codex's short window had crossed the 60% successor
ceiling (59% → 63%) during the preceding half hour, and Claude's weekly budget
is above the 80% ceiling. So **no agent was an eligible successor**, and the
correct action was `WAITING_FOR_RESET`.

The only ways to have forced a handover were to raise a ceiling or to spend
credits. Both are forbidden, and a test now pins both ceilings at their
documented values precisely so a future change cannot make a validation pass by
loosening a gate.

That final leg therefore arrives when quota recovers — Codex's short window
near 07:25, or Claude's weekly on Dec 5 at 4pm — and the registered
`LocalLLMLab-RelayWatch` captures it with no human present, which is the stated
goal. It will appear as `outcome: acted` followed on the next tick by
`outcome: verification, continuation_confirmed: true` in
`reports/relay-watch-evidence.jsonl`.

## The four records

1. `WAITING_FOR_RESET` — correct refusal, both agents blocked, each named
2. `continuation_confirmed: true` — receipt went 0 → 1
3. `continuation_confirmed: false`, `session_still_live: true` — stays pending;
   pane tail reads `started but doing nothing`, which is exactly the failure a
   liveness-only check scores as success
4. `continuation_confirmed: false`, `session_still_live: false` — recorded
   failure, pending cleared so a later tick retries

## Rollback of the fixture

```powershell
Unregister-ScheduledTask -TaskName 'LocalLLMLab-RelayValidation' -Confirm:$false
```
```bash
git worktree remove --force <path>   # then: git branch -D relay-validation
```

The worktree was removed after these files were copied here. Nothing in the
main checkout was modified by it.
