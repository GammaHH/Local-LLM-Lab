# RCA — Auto Resume did nothing while a qualified successor was idle

**Date:** 2026-12-04
**Severity:** the mechanism's whole purpose failed silently. Exit code 0, task
scheduler green, two clean evidence records, and no work continued.
**Verdict:** FAIL (fixed), with the fix verified against the real figures.

## What was observed

Four consecutive scheduler ticks, from `reports/relay-watch-evidence.jsonl`:

| time  | claude short | claude weekly | codex short | codex weekly | on credits | action     | outcome   |
| ----- | -----------: | ------------: | ----------: | -----------: | ---------- | ---------- | --------- |
| 02:01 |          77% |           83% |        100% |          19% | codex yes  | checkpoint | no-action |
| 02:21 |           0% |           83% |          0% |          19% | **no**     | checkpoint | no-action |
| 02:41 |           0% |           83% |         21% |          23% | **no**     | checkpoint | no-action |
| 03:01 |           0% |           83% |         50% |          27% | **no**     | checkpoint | no-action |

Meanwhile:

```
$ wsl -d Ubuntu-24.04 -- tmux ls
no server running on /tmp/tmux-1000/default
```

So from 02:21 onward: **no agent was running**, the task was **unfinished**,
Codex was on **plan quota with both windows nearly empty** — and the watcher
recorded `checkpoint`, meaning "persist state and keep working", three times.

The 02:01 record was correct: Codex really was on credits then and really was
disqualified. The failure begins at 02:21, when that stopped being true.

## Root cause

Reproduced exactly from the 02:21 figures:

```
assess(claude)        -> (False, 'claude weekly budget at 83%, above 80%', 'weekly')
assess(codex)         -> (True,  'codex has room (short 0%, weekly 19%)', None)   <-- knew
can_continue(claude)  -> (True,  'binding window at 83%, below 90%', None)        <-- wrong
waiting_state         -> (None,  'claude can continue its own work')              <-- wrong
decide                -> ('checkpoint', '...80% ... below ... 90% relay threshold', None)
decide_resume         -> ('wait', 'claude still at 83%, above the 60% resume ceiling')
```

**One sentence: the decision was made from the usage percentage alone, and
liveness never entered it.**

The system had already computed `codex has room`, and then threw that finding
away. Three distinct defects produced that:

1. **Liveness was not an input to the decision.** `relay_watch.py` called
   `agent_is_running()` only to decide whether to *skip*; when the answer was
   "nothing is running" it passed nothing on, and `plan()` had no parameter to
   receive it. So `checkpoint` — an action that only makes sense for a running
   agent — competed with `relay` and `resume` on a single axis, usage percent,
   which cannot distinguish them.

2. **The checkpoint band swallowed the handover.** `decide()` returns
   `checkpoint` for any self-usage in 80–90% and returns `successor=None`, and
   `plan()` returned on that immediately. Successor search only ever ran *past*
   the 90% relay threshold. Claude's 83% weekly sat in the dead band, so
   `assess(codex)` was never consulted by the code path that mattered.

3. **`can_continue()` was asked about an agent that did not exist.** The
   predicate is sound — "may a running agent keep going?" — but applied to a
   stopped agent it returns a confident, meaningless yes, which short-circuited
   `waiting_state()` before it reached its own successor check.

A fourth defect was found while fixing it, and it is why the Windows session was
invisible: the liveness check only looks at tmux **inside WSL**. A native
Windows Claude or Codex session — the documented fallback — could not be seen at
all. One was in fact editing this repository while those records were written.

## The fix

Liveness is decided first, quota second.

- `plan(..., self_running=True)`. The default preserves every existing caller's
  behaviour, because that is what they implicitly assumed; the watcher now
  passes `self_running=False`, which is the truth when it has just established
  that nothing is running.
- When the agent is **stopped** with unfinished work, `checkpoint` and
  `continue` are not available outcomes — there is nothing to checkpoint and
  nothing continuing. The order becomes: resume self if eligible → hand over to
  an eligible successor → `WAITING_FOR_RESET`.
- New `successor_for()`: eligibility judged on the *successor's own* quota via
  `assess()`, independent of our own percentage. The roomiest eligible agent
  wins. Credits are refused first, as before.
- `waiting_state(..., self_running=)`: `can_continue()` is consulted only for a
  running agent. A stopped agent whose own quota is fit is a resume, not a wait.
- `_handover()` extracted so the running and stopped paths cannot drift apart on
  fidelity or on the single-writer check.
- The watcher's liveness check is now **project-level over every known agent**,
  not just its own, and a **live lease blocks everything whoever holds it** —
  judged on heartbeat freshness, which is what makes a native Windows session
  visible. A stale lease still does not freeze the project.
- The lease is acquired for the agent that will actually **write** (the successor
  on a handover), not for the agent that happened to run the watcher.

### Behaviour change, stated as a pair

Same numbers, same everything, opposite actions — which is the point:

```
self_running=True  -> checkpoint   (unchanged: a working agent at 83% is fine)
self_running=False -> relay to codex, handoff-seeded
   "claude is stopped with unfinished work and cannot resume (claude still at
    83%, above the 60% resume ceiling); codex is eligible to take it over:
    codex has room (short 0%, weekly 19%)"
```

The fix works at the **default** 60% ceiling. Nothing was relaxed: no ceiling
raised, no credits spendable, no permission check bypassed. A regression test
asserts the ceiling is still 60 so that a future "fix" cannot pass by loosening
it.

## Continuation is now distinguished from liveness

The old success condition was `agent_running_after: true`. That is not evidence
that work continued — a client can start, read nothing and sit there. Acceptance
is now two-phase:

- **At launch:** `outcome: acted`, `continuation_confirmed: null`, with the
  reason stating plainly that continuation is *not* yet established.
- **On the next tick:** confirmed only if the resumed agent has appended a line
  to `reports/relay-continuation-receipt.jsonl` — an artifact only it could have
  produced, naming the task in its own words. The pane tail is recorded
  alongside. A dead session with no receipt is a recorded failure, not silence.

An unreachable liveness check counts as alive, so an unverifiable session never
causes the lease to be released from under a writer.

## Answers to the three questions asked

- **Actual agent state:** no agent session was alive. The only Codex processes
  in WSL were `codex app-server --managed-daemon` and its pid-update loop —
  background daemons, not working sessions.
- **Task state:** unfinished. `.claude/relay-watch-state.json` held
  `task_complete: false`, `resumes_done: 0`, `session_id: null` (deliberately:
  the Windows session is not transplanted natively into WSL).
- **Decision priority, corrected:**
  1. completed task → `done`, always first; a finished task never starts a cycle
  2. stale/undated/future-dated reading → refuse
  3. any live agent, or any live lease → do nothing
  4. self eligible to resume → resume once
  5. self stopped and ineligible, successor eligible → hand over
  6. nobody eligible → `WAITING_FOR_RESET`, checkpoint preserved
  7. `checkpoint`/`continue` only ever apply to an agent that is **running**

## Regression tests

Added to the existing `tests/test_relay_acceptance.py` — no parallel harness.
Scenarios 11–17, using the verbatim 02:21 figures: the stopped-agent handover,
the running-agent control case, the liveness/quota divergence, `successor_for`
selection and its credits refusal, every guard retested on the stopped path
(completed task, foreign lease, stale reading, relay limit, default ceiling),
continuation-versus-liveness, and the live-lease block.

Suite: **322 tests, all passing** (was 291).

One of these tests caught a bug in the fix itself before it shipped: uncertain
liveness fell through to the "dead session" branch, which would have released
the lease while an agent might still have been writing.
