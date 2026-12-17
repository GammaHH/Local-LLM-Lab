# Relay self-induced liveness (2026-12-17)

## Finding

Every RelayWatch tick reported `claude already has a live session` although no
developer was running. Cause: **the quota read itself created the transcript
that `native_writers()` then counted as a developer.**

## Causal evidence (controlled probe, not keyword correlation)

`scripts/mcp_probe.py` (the exact quota read) was run twice by hand with the
watcher's environment, changing only the working directory, and the transcript
folders under `~/.claude/projects` were listed before and after:

| probe working directory | new transcripts in project folder | new transcripts elsewhere |
|---|---|---|
| `...\Temp\relay-probe-neutral` | 0 | 1 (neutral folder, 13 KB) |
| `D:\Local-LLM-Lab` | **1** (14 KB) | 0 |

The transcript's own records show `entrypoint: sdk-cli`, the only user turn is
the local command `/usage`, and creation times fall 1-2 s after each :00/:20/:40
tick. So the bridge's `usage_limits` runs `claude /usage` in the caller's working
directory and Claude Code records it under that directory's project folder.
`read_quota()` ran before `native_writers()` and from the repo root, so the
watcher's own monitoring defeated its own liveness check.

## Bridge liveness signals

The `peers` tool lists registered sessions with `cwd`, agent and
`busy | idle | activity unknown`. It does **not** see sessions that never
registered, and some registered ones report `unknown`. It is therefore used as an
additional signal only: a peer in the project can add protection, never remove
it. No heartbeat or approval-wait signal exists in the bridge; none was invented.

## Fix (`scripts/relay_watch.py`)

1. Monitoring runs from a neutral directory outside the repository
   (`<tmp>/llmlab-relay-quota-probe`). Nothing is filtered by size, keyword or age.
2. `read_quota()` snapshots the project transcript folder around the probe; any
   new transcript there means isolation failed and the tick is **BLOCKED**
   (fail-closed), not excluded.
3. `peers` is read from the same neutral directory; peers whose `cwd` is the
   project (busy, idle or unknown) count as live. Sibling paths with the same
   prefix do not.
4. Existing protections unchanged: lease, WSL tmux/process check, Windows/Codex
   transcripts, version allow-list.
5. `mcp_probe.py` output limit is now `MCP_MAX_CHARS` (default 1200). A peer list
   cut at 1200 characters had dropped the real session, found while verifying.

## Negative controls (`tests/test_relay_infra.py`, `MonitoringIsNotDevelopment`)

- Probe cwd is outside the repository.
- A probe that still writes into the project folder is refused.
- An isolated probe leaves the reading usable.
- Monitoring-only transcripts (neutral folder) do not block a handover.
- Real peers are protected whether busy, idle or unknown; a same-prefix sibling
  directory is not the project.
- Existing: a fresh Windows/Codex transcript counts, an old one does not; tmux and
  lease checks.

## Live verification

Manual watcher tick after the fix: 0 new transcripts in the project folder;
`claude` reported live because this very session and a second registered Claude
peer are in the project (`claude-Local-LLM-Lab:busy`,
`claude-Local-LLM-Lab-2:unknown`).

## Not yet verified

The first autonomous handover in the real environment. It needs every Claude and
Codex session on this project to be idle past the lease TTL and the 1800 s
transcript window; with those sessions open it cannot occur and a rehearsal does
not replace it. Watch `reports/relay-watch-evidence.jsonl` (local only).

## Logs untracked

`reports/relay-watch-evidence.jsonl`, `relay-watch-run.log`,
`stop-gate-evidence.jsonl` are removed from the index and ignored; local files
kept, history untouched. SHA-256 at untracking:

- relay-watch-evidence.jsonl `1f9afe996ba8890ef01ba616db4d741014a468c2f04ba9a75ee9af6f27485f67`
- relay-watch-run.log `1217e6ac473ab6ad71343b11b0733b1356f11d6f1564d32be2822361ba097f5a`
- stop-gate-evidence.jsonl `340b6f9afeef36f31046f14f1cde9a3e3cdc31d9ffde11145c063d9e8b13190d`

Earlier commits and `main` still contain older versions of these files.

---

# Part 2 — the idle peer that never goes away (2026-12-17 evening)

## Root cause (Phase 1)

Watcher records from 21:41 to 23:21 show `peers: claude-Local-LLM-Lab:idle`,
`peers_problem: null`, `live.claude: true`, every tick. Facts established:

1. **The peer is a live process, not a stale registration.** Bridge
   `sessions/<id>.json` maps the peer's session to bridge server pid 74148, whose
   parent is the Claude Desktop CLI `claude.exe` pid 49432 (stream-json, started
   14:48). Both were running. `peer_last_seen` advanced with each of that
   session's turns.
2. **Lifecycle:** Claude Desktop keeps the CLI process resident after a turn ends
   and resumes the same process when a person types. The bridge reports `idle`
   while it waits. Nothing exits when work is "finished".
3. **Bridge capabilities (read from its layout and behaviour, not guessed):**
   peers disappear when their server process exits; `idle`/`busy` come from
   hooks; there is no TTL, heartbeat or deregistration call that a session can
   use to say "I am done". `idle` therefore cannot mean "abandoned": a person
   may type at any moment.
4. **Per-signal effect:** native transcript (blocks 1800 s after any write, the
   session's own included), bridge peer (blocks while listed, any state), lease
   (stale since 12-12, not blocking), WSL tmux/process (none). Here the peer and
   the transcript both blocked.
5. **Other blockers:** a second registered peer, `claude-Local-LLM-Lab-2` (a fork
   of this conversation, state unknown, no session in its peer line), also
   blocks, and correctly so. Quota, CLI version allow-list and schedule were fine.
   Whether an unattended Claude then runs is still unobserved.

Verdict: **neither an upstream bug nor a stale-registration bug.** It is a
RelayWatch design gap: there was no way for an agent to hand ownership over, so a
correct fail-closed design had no exit while a resident session existed.
Upstream (Agent Bridge) lacks a deregistration/heartbeat primitive, which is why
the exit is built on the project side.

## Design (Phase 2)

Ownership is released by the **outgoing session itself**, explicitly, and is
honoured only while it stays true:

- `scripts/relay_release.py --agent claude --session <id>` (run after HANDOFF and
  the final commit) writes `.claude/relay-release.json` and releases the lease if
  that agent holds it. It stops no process and touches no other session.
- `lab/session_liveness.py` (inert; no I/O, no clock) classifies each project peer:
  - busy -> live; unknown/no report (includes waiting for approval) -> live;
    no session id -> live; idle without a marker -> live (idle_unreleased);
  - idle + marker naming this exact session and agent + transcript silent for
    300 s + no turn later than 120 s after the release -> **released**;
  - any later turn voids the marker; unreadable transcript, bad/old/future
    marker -> live;
  - process verified gone and transcript quiet -> **stale** (registration only);
    process unknown -> live.
- Watcher: a released/stale session is exempted from the peer check and its own
  transcript from the 1800 s check, by session id only; every other session still
  counts. If the peers read fails the tick is BLOCKED (fail-closed).
- Not done on purpose: no forced kill, no unconditional lease clearing, no
  removal of other projects' peers, no hook that blocks a person typing into the
  old session. That last gap (a person resuming the old session after the
  successor started) is covered only by the lease and a watcher recheck; a
  UserPromptSubmit guard would be project hook config and needs the owner's OK.

## Tests (Phase 3, simulation)

`tests/test_session_liveness.py`, 21 tests, all passing (403 in the suite):
running, idle, waiting/unknown, handed over, voided by a later turn, settling,
wrong session/agent, unusable markers, unreadable transcript, no session id,
dead process (quiet vs recent vs undeterminable), two competing agents (only the
released one freed), other projects untouched, release only drops the caller's
own lease, refusal without a transcript, module inertness. Simulation only; it is
not acceptance.

## Effects of this diagnosis on acceptance

Each bridge probe from the neutral directory registers a short-lived peer
(`claude-llmlab-relay-quota-probe`, cwd outside the project, so not counted) and
leaves a transcript in the neutral directory's folder, never the project's. The
new `claude-Local-LLM-Lab-2` peer belongs to the forked session, not to the
diagnosis. This session's own turns keep its transcript fresh, so it must go
quiet 300 s after release before it is honoured.

## Phase 4 — real-environment acceptance: NOT yet done

Required chain: scheduler tick -> liveness -> release honoured -> agent started
-> receipt -> development -> test -> commit -> push. Needs, in order: the owner
closes `claude-Local-LLM-Lab-2`; this session runs `relay_release.py` and ends
its turn; the next scheduled tick decides. Record the outcome from the local
`reports/relay-watch-evidence.jsonl` (`peer_rows`, `freed`); no tick is triggered
by hand and no receipt is simulated.

---

# Part 3 — a released session blocked again once its peer vanished (2026-12-18)

## P0 root cause (verified)

Watcher ticks: 23:41 freed the released session (`peer_rows` verdict `released`,
`freed` set). 00:01 and 00:21: `peers: {}`, `freed: []`, `live.claude: true`.

1. **Peer gone -> exemption gone.** The exemption existed only while the peer was
   listed. When the Desktop CLI exited the peer vanished, `freed` emptied, and the
   session's own transcript counted again. This was my design error (item 3).
2. **Why the transcript was fresh.** The ten records after the closing turn
   (`last-prompt`, `data-flow-records`, `api-request-route`, `cost-state`,
   `tools-used`, `derived-from`, ...) carry no timestamp and no turn: they are
   written by the CLI as it exits, and again when Desktop re-spawns a CLI with
   `--resume <id>` (new processes 80808 at 00:26 and 80772 at 00:28; the latter
   reopened the old session 6d95c20c, whose mtime then moved to 00:28). So mtime
   moves on process exit and on reopen, with no development activity; it also
   moves on real turns, and only the process can tell which.
3. **Desktop CLI processes name their session**: `claude.exe ... --resume <id>`.
   That is a direct, structural process-to-session map; no record name, size or
   keyword is used anywhere.

## Fix

- `scripts/relay_watch.py`: `claude_processes()` / `parse_claude_processes()`
  read the process table; `project_liveness()` judges every Claude session of this
  project by its id from three independent observations (process, bridge peer,
  release marker), via `lab.session_liveness.classify_session`:
  - no process carries the session (table read, and no CLI of unknown session
    exists) -> **exited**, cannot write, whatever its transcript does;
  - process present -> busy/unknown stay live; idle needs a marker naming this
    exact session, no transcript change after release+120 s, 300 s of silence; a
    vanished peer changes nothing;
  - process table unreadable, an unattributable CLI (`--continue`, fresh session,
    `--fork-session`) running, no session id, unbound peer -> live (fail-closed).
  - A CLI whose session belongs to another project's folder is not ours.
- Every skip record now carries `liveness_sources`: `tmux`, `process`,
  `transcript`, `peer`, `lease`, `release_marker`, plus per-session `peer_rows`.
- Claude transcripts are no longer read by mtime in `native_writers` (Codex
  rollouts still are).

## Ownership (items 8-10)

- `lab/ownership.py`: the lease is now really atomic. Every read-check-write runs
  under an O_EXCL lock file (stale lock >30 s is reclaimed; a lock that never
  frees raises `LeaseBusy`, which callers treat as held). Windows reports lock
  contention as `PermissionError`; it is handled. A lease naming a session
  belongs to that session only: a second session of the same agent is refused,
  release and renew need the owning session, handover can name `from_session`.
  A lease with no session (launched, not yet bound) can be adopted.
- `scripts/ownership_guard.py` + `ownership_guard_launch.mjs`, wired as a project
  `UserPromptSubmit` hook in `.claude/settings.json`: free lease -> claim and drop
  a release marker that named this session; own lease -> heartbeat; another
  session or agent holds it -> the prompt is **blocked** with who holds it; an
  unbound relay successor is adopted only by the relay's seeded prompt
  (`Quota relay:`). A fault inside the guard allows the prompt (as the Stop gate
  does): a broken guard must not lock a person out; the watcher stays primary.
  Limit: the guard cannot stop an agent that is mid-turn, only the next prompt.
- `relay_release.py` releases only the named session's lease.

## Negative controls (`tests/test_ownership_session.py`, 26 tests; suite 429 pass)

Released state survives the peer going away; exited session with a fresh
transcript is no writer; metadata on a released session with a process voids the
release; reawakened (busy) session live; idle unreleased resident live; unreadable
process table, unattributable CLI and unknown record types fail closed / have no
effect; two competing sessions free only the released one; another project's CLI
ignored; command-line parsing (desktop app, Electron helpers, `--fork-session`,
`--continue`); lease: different session refused, same renews, only owner
releases, stale reclaim, exact handover; 24 concurrent acquirers -> exactly one
wins and the lock is gone; handover vs intruder; dead lock file; never-freeing
lock fails closed; guard decisions and marker handling. Simulation, not acceptance.

## What still blocks right now (observed, not fixed by weakening anything)

Processes `--resume` of this session (80808) and of the old dev session
`6d95c20c` (80772, resident, never released) and a registered peer without a
session id (`claude-Local-LLM-Lab-2`). 6d95c20c and -2 need the owner to close
them (or to run `relay_release.py --session 6d95c20c-...` from inside the old
session). Nothing was killed.

## Effects of this diagnosis on acceptance

Reading the process table and transcripts is passive. The bridge probes add a
short-lived neutral-cwd peer/transcript (not counted). The new hook makes this
session claim the lease on each prompt, so it is visible as a live owner until it
releases again; it was released again at the end of this turn.

## Phase 4: still not observed

No scheduler tick has yet started an agent. Evidence to look for in the local
`relay-watch-evidence.jsonl`: `liveness_sources`, `peer_rows`, then an `action`
record, the receipt, a commit.
