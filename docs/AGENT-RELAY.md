# Quota-aware Agent Relay — install, use, diagnose, roll back

The goal is narrow and worth stating, because it bounds everything below: **work
must not stop permanently because a model ran out of quota, and recovery must
not need a human at 2am.** This is not a general agent orchestrator, and the
scope is frozen.

## What exists, and what was reused

Nothing here re-implements quota monitoring, session migration, process
supervision or scheduling. Each was already available and verified:

| Concern | Provided by | Role |
| --- | --- | --- |
| Quota measurement | **Agent Bridge** `usage_limits` | the only source of quota figures |
| Session migration | **session-handoff 0.7.6** managed launcher | native Claude ↔ Codex transfer |
| Persistence | **tmux** | somewhere a resumed agent can keep living |
| Scheduling | **Windows Task Scheduler** | runs when no agent session exists |
| Resume interfaces | each CLI's own | `claude --resume`, `codex queue --resume` |
| Completion | **Dune Stop Hook** (`configs/stop-gate*.json`) | what "finished" means |

What this project adds is only the part nothing else supplied:

| File | Role |
| --- | --- |
| `lab/quota_relay.py` | the decision: parse, assess, decide. **Pure — it cannot act.** |
| `lab/ownership.py` | project-level single writer |
| `scripts/mcp_probe.py` | a stdlib MCP client, so quota is readable with no agent session |
| `scripts/relay_check.py` | one-shot: live read → decision → exit code |
| `scripts/relay_watch.py` | the autonomous watcher |
| `scripts/relay_simulate.py` | threshold rehearsal; **simulation, not acceptance** |
| `scripts/Register-RelayWatch.ps1` | Task Scheduler registration |

## Install

```powershell
# 1. Register the watcher (user task, no elevation)
pwsh -NoProfile -File scripts/Register-RelayWatch.ps1 -WhatIfOnly   # inspect
pwsh -NoProfile -File scripts/Register-RelayWatch.ps1               # register

# 2. Register what should be resumed
#    .claude/relay-watch-state.json  -- task, agent, workspace, branch
```

The watcher does nothing until a task is registered, and it only ever continues
work this project asked it to continue.

## How it decides

Both windows are checked, never one alone. The distinction matters: a spent
short window means *wait about an hour*; a spent weekly budget means *wait
days*, and no amount of short-term patience helps.

**Liveness is decided before quota.** `continue` and `checkpoint` mean
"persist state and keep working" and presume an agent that *is* working. For a
stopped agent they are not valid outcomes, and treating them as though they were
is exactly how a handover was lost for 40 minutes on 2026-12-04 — see
[the RCA](../reports/20261204-auto-resume-rca.md).

### A RUNNING agent

| Reading | Outcome |
| --- | --- |
| below 80% | `continue` |
| 80–89% | `checkpoint` — persist state, keep working |
| 90%+, eligible successor | `relay` |
| 90%+, no eligible successor | **`WAITING_FOR_RESET`** |

### A STOPPED agent with unfinished work

Its own percentage decides only whether it can resume *itself*. Whether somebody
else can pick the work up is judged on that other agent's quota alone.

| Situation | Outcome |
| --- | --- |
| own quota back under the resume ceiling | `resume` — once |
| own quota still spent, another agent eligible | `relay`, at any own percentage |
| own quota still spent, nobody eligible | **`WAITING_FOR_RESET`** |
| task recorded complete | `done` — a finished task never starts a cycle |

### Both

| Reading | Outcome |
| --- | --- |
| short spent, weekly fine | wait, reported as the **short** cycle |
| weekly spent, short fine | wait, reported as **days** |
| `plan limit reached` / `running on credits` | **refused** — credits are never spent automatically |
| reading missing, undated, stale (>15 min) or from the future | **refused** |

Eligibility to *receive* work uses conservative ceilings (short ≤ 60%, weekly
≤ 80%) so a successor is not handed a task it will immediately stall on. An
agent already working needs no such margin and may continue to its own relay
threshold — these are deliberately different questions.

### Recovery is measured, never predicted

Reset times are reported as localised prose (`resets Dec 5, 4pm`, `resets
每日上午02:16`). They are captured for display only. A percentage that has
dropped is evidence; a reset time is a promise. The actual quota is always
re-read before anything acts.

## Guards

- **Finished work is never restarted** — checked before anything else.
- **No agent is disturbed while it works** — checked over *every* known agent,
  not only the one the watcher is acting for, because starting a second writer
  is as bad as resuming a live one. An inability to check counts as "might be
  running".
- **One action per window**, then it is a human decision.
- **Project-level single writer** — a lease keyed by repository, not by agent or
  terminal, because tmux uniqueness says nothing about two *different* agents
  editing one checkout. **A live lease stops everything, whoever holds it.**
  This is also the only thing that sees a native **Windows** session: the tmux
  check looks inside WSL and a Windows CLI is invisible to it. Freshness
  decides, and the lease is taken for the agent that will *write* — the
  successor, on a handover.
- **Stale leases are reclaimable**, so a killed agent cannot wedge the
  repository forever.
- **Exit code 0 proves nothing.** `codex queue --resume` documents that a failed
  resume still exits successfully, and `tmux new-session -d` exits fine whether
  or not a model does anything. A live session is required before the launch is
  even called `acted`; otherwise the outcome is `unproven` and progress is
  preserved. And a live session is still not continuation — see below.

## Migration fidelity, stated honestly

| Route | Carries | When |
| --- | --- | --- |
| **native** `handoff_migrate` | the transcript | a live source session exists |
| **handoff-seeded** `claude <prompt>` / `codex <prompt>` | the task, via `HANDOFF.md` | no live source session — the usual autonomous case |

The second loses the transcript. Every plan states which route it is, so a
seeded handover is never reported as though it were native. Forcing a native
session transplant from Windows into the WSL managed launcher is deliberately
*not* attempted.

## Diagnose

```powershell
# What would happen right now, against the live quota
$env:BRIDGE_PLUGIN_ROOT='C:\Users\Owner\.claude\plugins\cache\agent-bridge\agent-bridge\0.33.1'
python -I scripts/relay_check.py      # 0 continue 1 checkpoint 2 relay 3 hold 4 unreadable

python -I scripts/relay_simulate.py   # every threshold, nothing executed

Get-ScheduledTaskInfo -TaskName 'LocalLLMLab-RelayWatch'
Get-Content reports/relay-watch-run.log -Tail 20
Get-Content reports/relay-watch-evidence.jsonl -Tail 5   # what it actually did
```

Inside WSL:

```sh
python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" doctor --human
bash scripts/wsl-tmux-session.sh claude status
```

`doctor` reporting the store **"unsafe (not writable)"** usually means *too
permissive*, not unwritable — the wording misleads. Fix with
`chmod 700 ~/.local/state/session-handoff`.

## Roll back

Each layer reverses independently, smallest first:

```powershell
# the watcher only
Unregister-ScheduledTask -TaskName 'LocalLLMLab-RelayWatch' -Confirm:$false
```

```sh
# the managed launcher, per client; restores the saved original exactly
python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" uninstall --client codex -y
#   -y matters: without it the command waits for input that a background
#   invocation can never supply.

# the Linux CLIs entirely
rm -rf ~/.nvm

# mirrored networking
del C:\Users\Owner\.wslconfig   &&   wsl --shutdown
```

Backups and hashes are in `reports/wsl-config-backup/`. The **Windows CLIs are
untouched throughout** and are themselves the fallback.

## A live session is not continuation

`agent_running_after: true` proves a client started. It does not prove the work
resumed: a client can start, read nothing and sit there. Acceptance is therefore
two-phase, and the first phase never claims the second.

| Phase | When | Signal | Records |
| --- | --- | --- | --- |
| launch | immediately | a live tmux session | `outcome: acted`, `continuation_confirmed: null` |
| continuation | next tick | a line in `reports/relay-continuation-receipt.jsonl`, written by the resumed agent itself | `outcome: verification`, `continuation_confirmed: true` |

The seeded message asks the successor to append that line — agent, timestamp,
the task in its own words, and its next step — as its first act. It is an
artifact only the successor could produce. The pane tail is recorded beside it.

A session that is alive without a receipt stays **pending**, not passed. A dead
session with no receipt is a recorded failure. An unreachable liveness check
counts as *alive*, so an unverifiable session never causes the lease to be
released from under a writer.

## Diagnosing a watcher that does nothing

`no-action` is often correct. These tell a correct refusal from the 2026-12-04
defect, where it was not:

| In the evidence record | Means |
| --- | --- |
| `self_running: false` + `action: checkpoint` | **the bug is back.** A stopped agent must never be checkpointed |
| `live: {claude: false, codex: false}` + `WAITING_FOR_RESET` + `blockers` | correct: nobody running, nobody eligible |
| `outcome: skip` naming a live lease | correct: somebody is writing, possibly on Windows where tmux cannot see them |
| `outcome: acted` + `continuation_confirmed: null` | a session came up; continuation still unproven |
| `continuation_confirmed: false` + `session_still_live: true` | still pending, not a pass |
| `ceiling_overridden: true` | a ceiling was raised for a test; this is never normal operation |

```bash
wsl -d Ubuntu-24.04 -- tmux ls                    # is anything actually alive?
cat .claude/repo-owner.json                       # who holds the lease, how stale?
python -I scripts/relay_simulate.py               # rehearse the table, run nothing
tail -3 reports/relay-continuation-receipt.jsonl  # did a successor write anything?
```

## Simulation is not acceptance

`relay_simulate.py` and `tests/test_relay_acceptance.py` prove the logic refuses
and permits in the right places. They are **not** evidence that a resume
happened. That evidence only comes from `reports/relay-watch-evidence.jsonl`,
where an entry must show `outcome: acted` with `agent_running_after: true`.

## Frozen

This milestone is closed. The relay is not to be extended into a general
orchestrator; further work belongs to the model research the relay exists to
protect.
