# delegation — local model task broker (migrated, inactive)

`delegation.mjs` is the `obsf-local` MCP broker that lets an agent ask a local
Ollama model a bounded question over tracked Git source ranges.

**It is not running and is not registered anywhere. Nothing here starts it.**
Automatic local model delegation stays off until it is deliberately re-enabled.

## Why it is here

It used to live at
`D:\OB-SF-Codex\開發資料\local-task-delegation\delegation.mjs`, inside an OB-SF
development worktree. Model infrastructure must not depend on that worktree, so
it was copied here on 2026-12-03.

| Item | Value |
| --- | --- |
| Source file SHA-256 (unmodified copy) | `b76c9638bad570ccf89afdb444ce4fa188355af1a52009755d5cfa4f3924f876` |
| Original path | `D:\OB-SF-Codex\開發資料\local-task-delegation\delegation.mjs` — left untouched |
| Stale literal it carried | `D:/OB-SF-Subclass`, which no longer exists on this machine |

The original was **copied, not moved**: the OB-SF worktree was not written to.

## What changed, and nothing else

Verified by `diff` against the original. Five edits, all of them path
resolution:

1. Repository roots now come from `../config/paths.json` through
   `../lib/paths.mjs`, not from literals. `obsf` resolves to the current Codex
   worktree (`D:\OB-SF-Codex`); `sf5` to the Slimefun source root.
2. Broker and Ollama URLs come from the same config.
3. The broker state directory comes from the same config. It still resolves to
   `%LOCALAPPDATA%\OBSF-LocalDelegation`, so the existing `broker.key` and
   `audit.jsonl` continue to be used.
4. The `sf5` path prefix restriction reads `sf5PathPrefix` from config instead
   of the literal `core/src/main/java/`. Value unchanged.
5. An unresolvable repository root is now a hard startup failure
   (`unresolved_repo_root`) rather than a silently broken root. `serverInfo`
   version bumped `1.0.0` → `1.1.0`.

## Security controls — unchanged, and to stay that way

None of these were touched. Any future edit must keep all of them.

- 32-byte random bearer key in `broker.key`, created with `wx` so it is never
  overwritten; compared with `timingSafeEqual` against a length check.
- Binds `127.0.0.1:11436` only. `POST /task` only; everything else is 404.
- Request body capped at 12,000 bytes.
- Reads come from `git ls-tree` / `cat-file` on a **tracked blob** at a resolved
  revision — never the working tree. `sf5` is pinned to one commit.
- Path allowlist by extension and character class; no `.`, `..`, empty or
  dot-prefixed segments; denylist on `secret|credential|password|token|auth|開發資料`.
- At most 8 reads, at most 80 lines each, 18,000-byte total evidence budget.
- Queue capped at 12; timeout 10–300 s; at most 2 attempts, retried only for
  transient connection errors.
- Ollama called with `keep_alive: 0`, `temperature: 0`, `num_ctx: 8192`, and a
  fixed JSON output schema. Model output is rejected unless every finding cites
  an excerpt number and a line inside that excerpt's range.
- Every `submit` and `finish` is appended to `audit.jsonl`.
- `broker.key` is never read by anything in this repository other than the
  broker's own client path. Its existence is recorded; its contents are not.

## Running it, if and when that is wanted

Requires approval first — it is off by design.

```powershell
. 'D:\Local-LLM-Lab\agent-env\lib\Preamble.ps1'
$p = & { . 'D:\Local-LLM-Lab\agent-env\lib\Paths.ps1'; Get-ObsfPaths }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmssfff'
& $p.NodeExe (Join-Path $p.DelegationRoot 'delegation.mjs') serve `
  1> (Join-Path $p.DelegationLogDir "$stamp-broker.out") `
  2> (Join-Path $p.DelegationLogDir "$stamp-broker.err")
```

Logs go to `logs/` in this directory, not into an OB-SF worktree — that was the
other worktree dependency the migration removed. Without `serve` the script
speaks MCP over stdio and expects a broker already listening.
