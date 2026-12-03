# Milestone (planned, not started) — Quota-aware Agent Relay

Recorded now so the design decisions survive; **implementation waits** until
the current inference-optimisation milestone is finished.

## The goal

When one CLI agent approaches its quota ceiling, another local CLI agent picks
up the same task in the same repository, worktree and branch, without losing
work and without two writers ever running at once.

## Architecture — reuse, not reinvention

Each layer already exists. The only new code is the orchestrator.

| Layer | Component | Status |
| --- | --- | --- |
| Quota data | **Agent Bridge `usage_limits`** | **exists and is proven** — already returned Claude's 5-hour and weekly figures in this project |
| Monitoring, relay decision, ownership | a lightweight orchestrator | the only thing to build |
| Starting or resuming the other agent | the local CLIs themselves | exists |
| Cross-agent context | `HANDOFF.md` + a checkpoint file | exists; the handoff payload format is already in use |
| Completion condition | **the Dune stop gate** | exists, migrated, 27 regression tests |

**Do not reimplement quota monitoring.** `usage_limits` is the source of truth.

**Try direct CLI invocation first.** Peer discovery and cross-agent messaging
are not needed for a relay on one machine, and peer discovery has already been
BLOCKED once in this project. Introduce Bridge messaging only if calling the
CLI directly turns out to have a limitation that cannot be solved.

## Thresholds

- **80%** — write a durable checkpoint. No handover.
- **90%** — evaluate relay conditions; hand over only if all hold.
- **After a reset** — relay again, but only at a safe point.

## Conditions that must all hold before a handover

1. The destination CLI is actually installed and runnable.
2. It has **enough remaining quota** to be worth handing to.
3. Repository, worktree and branch all match.
4. The work is at a safe point: no partial edit, no running build.
5. Write ownership can be transferred **exclusively** — single writer is never
   violated, not even briefly.

## Three failure modes to design against

- **Double start.** A lock whose holder is identified and whose staleness is
  decidable, so a crashed holder does not deadlock the relay.
- **Infinite relay.** A hop count and a cooldown carried in the checkpoint. A
  ping-pong between two exhausted agents is the obvious way this breaks.
- **Lost work.** The checkpoint is written *before* ownership moves, and the
  handover is only acknowledged after the destination confirms it holds it.

## Portability constraints

No hardcoded machine name, project name, absolute path, or assumption about
which agent is primary and which is backup. The relay must work in either
direction and on any checkout. Paths resolve through configuration, the way
`agent-env/config/paths.json` already does.

## Hard limits

It must not bypass permission prompts, security review, or any service's usage
limits. A relay is a way to continue work across quota windows, not a way to
exceed them — if both agents are exhausted, the correct behaviour is to stop
and say so.

## Quota source already confirmed to return both agents

Measured 2026-12-03 during the inference milestone, so step 1 below is already
half-answered — `usage_limits` returns both sides in one call:

```
claude   session 18% used (resets Dec 4 02:10)   week 76% used (resets Dec 5 16:00)
codex    5-hour  18% used                        weekly 7% used, 1 credit
```

Both windows and both reset times for both agents, which is exactly what a
relay decision needs. What remains unverified is whether an **external**
process can read this outside an agent session — that is the real question in
step 1, and it is architectural: if the data is only reachable from inside a
session, a standalone orchestrator cannot make the decision and the design has
to change.

Note also the asymmetry this snapshot shows: Claude at 76% weekly against Codex
at 7% is precisely the situation the relay exists for, and it argues for the
destination being chosen by measured headroom rather than by a configured
notion of which agent is primary.

## First two steps when it starts

1. Verify an **external** orchestrator can read `usage_limits` on its own,
   outside an agent session. If it cannot, the architecture needs rethinking
   before anything else is built.
2. A minimal **bidirectional** relay test: A→B and B→A, each resuming the
   other's task, with permanent regression tests.
