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
