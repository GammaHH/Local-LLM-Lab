# Evidence privacy: what is public, what is local

Decision 2026-12-12: raw runtime data stays on this machine. CLAUDE.md says
nothing from a session log, transcript or benchmark run goes to an external
service, and this repository is public.

## Public (committed)
Source and tests; model and runtime provenance (`configs/q4d-artifacts.json`,
`docs/q4d/REGISTRY.md`); reviewed summaries (`docs/q4d/*.md`, `HANDOFF.md`);
experiment IDs; **digests** in `docs/q4d/evidence/<experiment-id>.json`.

A digest comes from `scripts/q4d_digest.py`. It copies a whitelist of aggregate
numbers (verdict, TTFT, tokens/s, memory/VRAM/paging maxima, guard outcome,
cleanup check) and the SHA-256 of every local file in the run. It copies no
prompt, no generated text, no command line, no path, no log line.

## Local only (gitignored from now on)
`reports/q4d-infer-*`, `reports/q4d-fetch-*`, `reports/relay-accept-*`,
`reports/relay-launch-fix-*`, `reports/relay-repair-*`; server logs,
per-second samples, terminal captures, session transcripts, agent receipts.

## Inventory: raw data already pushed on `feature/qwen4-deployment`
Added by this branch relative to `main` (21 files, 2486 lines):

| Path | Files | Content | Sensitivity found |
|---|---|---|---|
| `reports/q4d-infer-20261212-003359-first-load/` | 3 | result.json, per-second samples, server.log | model output text, local paths |
| `reports/q4d-infer-20261212-004028-ncmoe24/` | 3 | partial run, INVALID | local paths |
| `reports/q4d-fetch-20261212-003318/` | 1 | download verification | local paths, hashes |
| `reports/relay-accept-*` (13 dirs) | 13 | real-agent scenario results with terminal-pane excerpts | agent terminal text |
| `reports/relay-launch-fix-20261211-230747/` | 1 | launch stand-in evidence | local paths |

A pre-commit scan found no account name, e-mail address or key. Local paths
(drive letters, tool directories) and agent terminal text remain. `main` itself
already carries about 70 files under `reports/` from earlier work (WSL install
logs, relay validation, migration acceptance); those predate this branch and
are not reviewed here.

## Cleanup options (nothing done this round)
1. **Leave as is.** Scanned clean; history keeps them.
2. **Untrack going forward.** `git rm --cached` the 21 files in a normal commit.
   Files stay on disk; the branch tip no longer shows them; history still does.
3. **Rewrite the branch.** The branch is unmerged and Draft PR #1 is its only
   consumer, so `git filter-repo` on those paths plus a force-push is feasible
   and removes them from the branch. Needs explicit approval (force-push), and
   GitHub may keep the old commits reachable by SHA for a while.
4. **Pre-existing `main` files.** Reviewing them is a separate decision, since
   removing them from `main` history is a larger rewrite.

Recommendation: 2 now (cheap, reversible), 3 only if the user judges terminal
excerpts sensitive. Local originals are never deleted.
