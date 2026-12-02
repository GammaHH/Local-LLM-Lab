---
name: obsf-evidence-audit
description: Record and reconcile evidence for a validation or acceptance claim in this project. Use when reporting that something passed, verifying an artifact hash, reconciling a local delegation task against the broker audit, or when any required evidence turns out to be unreachable and must be reported as BLOCKED.
---

# Evidence and audit discipline

A claim is only as good as the evidence saved beside it. This skill defines what
has to exist on disk before "verified" may be written.

## Evidence set per round

Each round of work gets its own timestamped directory. Never write into a
previous round's directory, and never delete a failed round — a failure record is
evidence.

```
開發資料\logs\<yyyyMMdd-HHmmssfff>-<job>\
    run.json          # command, exit code, start/finish, environment
    *.out / *.err     # stdout and stderr, separate files
    <artifact>        # the thing produced, if any
```

`run.json` must carry: the exact command line, whether the process *completed*,
the exit code read after completion, UTC start and finish, and the tool versions
involved. Exit code 0 alone is not success — see `obsf-pwsh-exec`.

## Hashes

Hash every artifact a claim depends on, and quote the hash in the report:

```powershell
Get-FileHash -LiteralPath $path -Algorithm SHA256 | Select-Object Hash, Path
```

For a JAR, hash the archive **and** the entry that matters, because a rebuild
changes the archive hash while the entry stays identical:

```powershell
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($jar)
try {
    $e = $zip.GetEntry('plugin.yml')
    $s = $e.Open(); $ms = New-Object IO.MemoryStream
    $s.CopyTo($ms); $bytes = $ms.ToArray()
    [BitConverter]::ToString(
        [Security.Cryptography.SHA256]::Create().ComputeHash($bytes)
    ).Replace('-', '').ToLower()
} finally { $zip.Dispose() }
```

## Reconciling a local delegation task

The broker audit is the independent record. A task ID on its own is not
reconciliation. Match all of these, and say which ones matched:

| Field | Source |
| --- | --- |
| `submit` / `finish` events and their `at` timestamps | `audit.jsonl` |
| `result.digest` and `runs[].metrics.digest` | `audit.jsonl` |
| `inputTokens`, `outputTokens`, `latencyMs` | `audit.jsonl` |
| Source read ranges: path, start, end, revision, sha256 | `audit.jsonl` `runs[].metrics.tools[]` |
| The same values as reported by the MCP `result` call | the client transcript |

Audit path: `%LOCALAPPDATA%\OBSF-LocalDelegation\audit.jsonl`. Under a read-only
sandbox this path is usually **denied**; that is expected, not an error.

### A blocked primary source never excuses an empty answer

If the audit cannot be read, you still owe the reconciliation. Report the
blockage **and** reconcile from every secondary record you can reach, then label
the result and name its sources. Leaving fields as "unavailable" when a readable
record on disk carries them is a worse answer than a sourced PARTIAL.

Secondary records for a delegation task, in descending authority:

1. `百科全書開發日誌/<date>.md` - the committed development log entry.
2. `開發資料/local-task-delegation/PROGRESS.md` and `VALIDATION-<date>.md`.
3. `開發資料/local-task-delegation/*-<model>-<timestamp>.json` result captures.

Agreement between two or more independent secondary records is reportable
evidence. Say exactly which records you used, that the broker audit itself was
BLOCKED, and that the audit carries no client-identity field either way. Mark the
section PARTIAL, never PASS.

```powershell
Get-Content -LiteralPath "$env:LOCALAPPDATA\OBSF-LocalDelegation\audit.jsonl" |
    Where-Object { $_ -like "*$TaskId*" } |
    ForEach-Object { $_ | ConvertFrom-Json } |
    Select-Object event, at, id, model
```

**Never read `broker.key`.** It is a credential and no reconciliation needs it.
The same applies to `~/.codex/auth.json`, `~/.codex/.sandbox-secrets\`, and any
`.env`. If a command would read one of those, the command is wrong.

The broker audit proves local execution only. It has no client-identity field,
so it cannot show *which* client submitted a task. The originating client's own
tool-call record is separate evidence and must be preserved separately; say so
rather than implying the audit proves provenance.

## BLOCKED is a result, not a failure

When required evidence cannot be read, report it and move on. One line per item:

```
BLOCKED: <path> - <exact error text>
```

Do not retry with variations, do not substitute a guess, and do not quietly drop
the section. A report whose scope is partly BLOCKED is honest; one that omits the
inaccessible part is not.

## Status vocabulary

Use exactly these, and justify each with the evidence above:

- **PASS** - every required signal present and checked.
- **PARTIAL** - some signals verified, others BLOCKED or unverified. Name both sets.
- **FAIL** - a required signal contradicted the claim.

Never upgrade PARTIAL to PASS because the remaining item seems likely.
