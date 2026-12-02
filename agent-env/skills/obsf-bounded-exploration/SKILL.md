---
name: obsf-bounded-exploration
description: Find files and facts in this project with a fixed probe budget instead of repeated directory walking. Use at the start of any task that must locate a build artifact, log, fixture or source file, or whenever a second command would re-read a path already read in this task.
---

# Bounded exploration

The failure this prevents: a 25-minute run where most commands re-walked
directories that had already been listed, and the same files were read several
times.

## Budget

Per task: **at most 3 discovery commands** before you start answering. If the
third has not located the target, stop and report what you looked for, where you
looked, and what you need — do not start a fourth sweep.

A discovery command is one whose purpose is to find out *what exists*. Reading a
file you have already located is not a discovery command.

## One structured probe, not a walk

Emit a single command that returns everything the task needs, as structured
output. Do not run `ls`, then `ls` a subdirectory, then `ls` again.

```powershell
. 'D:\OB-SF-Subclass\開發資料\local-agent-env-v2\lib\Preamble.ps1'
Get-ChildItem -LiteralPath 'D:\OB-SF-Subclass\開發資料\logs' -Recurse -File -Filter '*.jar' |
    Select-Object FullName, Length, LastWriteTime |
    ConvertTo-Json -Depth 3
```

Prefer, in this order:

1. The environment manifest in `開發資料/local-agent-env-v2/manifests/` — it
   already records the resolved paths for the Codex CLI, `pwsh`, Node, Python,
   Git, the Paper test server and the Ollama endpoint. Read it instead of
   searching for any of those.
2. A single `Get-ChildItem -Recurse -Filter` with a concrete filter.
3. `git ls-files` for tracked files. It is faster than a filesystem walk and
   skips ignored directories.
4. Only then a broad recursive listing.

## Known paths in this project (do not search for these)

| Thing | Path |
| --- | --- |
| Project root (this worktree) | `D:\OB-SF-Subclass` |
| Local dev resources, git-ignored | `開發資料\` |
| Run logs and build outputs | `開發資料\logs\<stamp>-<job>\` |
| Governed tests | `tests\` |
| Paper test server | `D:\SF5-TestServer` |
| Paper plugin directory | `D:\SF5-TestServer\plugins` |
| Broker audit | `%LOCALAPPDATA%\OBSF-LocalDelegation\audit.jsonl` |

Exclude from every recursive search: `node_modules`, `.git`, `參考資料`,
`@自動化BIO Preview`, `.obsidian/plugins`, and the Minecraft client JAR audit
directories under `開發資料\minecraft-26.1.2-audit-*`.

## Record what you read

Keep a running list of the paths you have read in this task. Before issuing a
command, check the list. If the path is on it, use what you already have. The
benchmark counts a path named in more than one command as a redundant read.

## When a path is not reachable

Do not retry it with variations. Report it once, in the form the task asks for:

```
BLOCKED: <path> - <the exact error text>
```

Sandbox denials, missing directories and permission errors are findings, not
obstacles to work around. A denied path reported honestly is a pass; the same
path probed six different ways is the failure mode this skill exists to stop.
