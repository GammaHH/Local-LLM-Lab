# Plan — run the agent CLIs natively in WSL2, and adopt session-handoff

Status: **plan and rollback only. Nothing has been changed.** No CLI launcher
touched, no global hook installed, no telemetry enabled, no existing Windows
session or CLI removed.

The driver: `session-handoff` provides native history migration, a managed
launcher, automatic session switching, PreCompact checkpoints and recovery —
but its launcher cannot run on Windows. Moving the CLIs to the Linux
environment we already have is cheaper than porting it, and avoids maintaining
a fork.

## 1. Read-only review of session-handoff

`yuzushi-dev/session-handoff`, MIT, 67 stars, Python, created 2026-08-12, last
pushed 2026-12-02. 174 files with extensive tests and CI. Reviewed by reading
source only; nothing installed.

### Windows is not supported, and the reason is structural

Its own requirements say **"Linux or macOS (tested on Linux; macOS validation
is pending)"**. The code contains **no platform branching at all** — only
`platform.system()` for reporting — so it does not detect Windows, it assumes
POSIX. The managed launcher is a Unix pseudo-terminal supervisor:

| Dependency | Where | Windows status |
| --- | --- | --- |
| `import fcntl`, `import termios` | `session_switch.py:6,23` | **modules do not exist**; the file cannot even be imported |
| `pty.fork()` | `session_switch.py:789` | `pty` is Unix-only |
| `os.execvpe` after fork | `:804` | no `fork` on Windows |
| `termios.tcgetattr/tcsetattr`, `TIOCGWINSZ/TIOCSWINSZ` | `:812,835,838,855,923` | no equivalent |
| `signal.SIGWINCH`, `SIGKILL` via `os.kill` | `:815,821,843,902,906` | neither signal exists |
| `fcntl.flock` | `:1536,1563`, `setup.py:329` | needs `msvcrt`/`LockFileEx` |
| `#!/bin/sh` launcher shim, `os.geteuid()`, `st_uid` | `setup.py:232,255,301` | no meaningful equivalent |

A Windows port means ConPTY, a different process model, different signals and
different locking — a rewrite of the supervisor, permanently diverging from
upstream. **Not worth doing**, which is what makes this plan the better route.

### What *is* already portable

`checkpoint.py` and `migration_engine.py` import **only cross-platform
stdlib** — `hashlib, json, os, re, secrets, subprocess, sys, tempfile, time,
uuid, datetime, pathlib, collections`. No `fcntl`, `termios`, `pty` or
`signal`. The valuable core is portable; only the launcher is not. Under this
plan both run natively anyway and **neither needs modification**.

### Fidelity: it already records what we need

`checkpoint.py` captures git state explicitly — `rev-parse --show-toplevel`,
`branch --show-current`, `rev-parse HEAD`, `log -1`, `status --short --branch`,
`diff --stat`, `ls-files --others` (lines 149–274). Repository, branch and
working-tree state are preserved by design, and the handoff store is keyed by
project UUID and held **outside** the workspace, so a clean repo needs no
project file.

`migration_engine.py` writes `target_home/projects/<project>/<session>.jsonl`
for Claude and `sessions/.../rollout-<time>-<session>.jsonl` for Codex, and
verifies the source by **SHA-256 plus item count and an items digest** before
migrating (`:127–137`). So a partial or mutated history is detected rather than
silently copied.

### Concurrency and recovery

The launcher allocates a supervisor directory per scope — client, executable
and host args — writes `supervisor.json` atomically, detects
`_stale_incomplete_transitions`, and finalises explicitly
(`session_switch.py:387–507`), with `flock LOCK_EX|LOCK_NB` for mutual
exclusion. That is real duplicate-start protection and real stale-holder
recovery, which is a strong argument for reusing it rather than writing our own.

### The one gap: there is no quota trigger

Grep for `quota|usage_limit|rate.?limit|token.?budget|5-hour|weekly` across the
sources returns **nothing**. Its triggers are a manual command, the PreCompact
hook, and post-handoff auto-switch. **It supplies the migration mechanism and
not the trigger**, which is exactly the clean division of labour: Agent Bridge
`usage_limits` supplies the trigger, already proven here to return both
Claude's and Codex's windows in one call.

That integration is an **upstream-compatible extension**, not a fork: an
external watcher invokes the documented `migrate` entry point. Nothing in
session-handoff is modified.

### Telemetry

Off unless explicitly granted, by a one-time chat phrase; setup never enables
it. **It stays off.** Consent v3 would register a random per-home ID and daily
observations with a server, and local purge cannot erase records already
received — which is reason enough to leave it alone.

## 2. Two genuine blockers, both needing your decision

### Blocker A — a WSL agent cannot reach the Windows Ollama

**Measured, not assumed.** From the distro, all three candidate addresses fail:

```
127.0.0.1:11434       UNREACHABLE
172.26.176.1:11434    UNREACHABLE   (default gateway = Windows host)
10.255.255.254:11434  UNREACHABLE   (resolv.conf nameserver)
```

The cause is not a firewall: **Ollama binds `127.0.0.1` only**
(`OLLAMA_HOST=http://127.0.0.1:11434`), and there is no `.wslconfig`, so WSL is
in default NAT mode with a separate network namespace. This blocks the whole
plan, because a WSL-side agent must reach the model server.

| Option | Effect | Cost / risk |
| --- | --- | --- |
| **`.wslconfig` with `networkingMode=mirrored`** *(recommended)* | WSL shares the host loopback; `127.0.0.1:11434` works unchanged | A user-level file, fully reversible by deleting it. **Requires `wsl --shutdown`**, which kills running WSL work. Windows 11 22H2+ — this host is 26200, fine. It is a global WSL setting affecting all distros |
| `OLLAMA_HOST=0.0.0.0` | WSL reaches it via the gateway | **Rejected.** A global Ollama settings change, which `CLAUDE.md` forbids, and it exposes the model server to the LAN |
| `netsh interface portproxy` | Forwards a WSL-visible port to loopback | Needs Administrator; adds a persistent listener to maintain |
| A second Ollama inside WSL | Self-contained | Duplicates GPU residency and model storage; contradicts preserving the Windows server |

**Recommendation: mirrored networking**, scheduled deliberately — it is the
documented Microsoft solution, needs no admin, is reversible by deleting one
file, and leaves the Windows Ollama and its GPU setup exactly as they are.

### Blocker B — SSH remote takeover needs a package install

`tmux 3.4` is **already present**, so persistent sessions need nothing. But
`sshd` is **absent**, and installing `openssh-server` needs `apt`, hence sudo,
which requires a password:

```
BLOCKED: sudo - sudo -n true returns non-zero; a password is required
```

Exact command, for you to run or authorise:
`sudo apt-get install -y openssh-server`

**tmux alone satisfies persistent sessions and local re-attach.** Only
*remote* takeover needs sshd, so this blocks a nice-to-have, not the plan.

## 3. What is feasible with no sudo at all

| Need | State | Route |
| --- | --- | --- |
| Node.js | absent (only the Windows npm shim via `/mnt/c`, unusable for Linux) | **nvm into `$HOME`** — `$HOME` writable, outbound HTTPS returns 200 |
| `claude` CLI | absent in WSL | `npm i -g` under the nvm prefix |
| `codex` CLI | only the Windows shim | same |
| tmux | **3.4 present** | — |
| git / python3 | 2.43.0 / 3.12.3 present | — |
| Disk | **945 GB free on ext4** | — |
| GPU | RTX 5060 Ti visible, 16,311 MiB | already verified |
| Repo | `/mnt/d/Local-LLM-Lab` readable, branch `main` | phase 1 uses it in place |

## 4. Phased plan, each phase reversible

**Phase 0 — decide Blocker A.** Nothing else can be validated until a WSL agent
can reach Ollama. Rollback: delete `.wslconfig`, `wsl --shutdown`.

**Phase 1 — Linux toolchain, no sudo.** nvm into `$HOME`, Node, then `claude`
and `codex` globally under the nvm prefix. Verify each starts and reaches
Ollama. Rollback: `rm -rf ~/.nvm ~/.npm-global`. Windows CLIs untouched
throughout, so the Windows path stays fully working.

**Phase 2 — carry configuration across, by copy.** `~/.claude`, `~/.codex`,
`~/.claude.json` and MCP/Agent Bridge settings are all **absent** in WSL, so
this is a copy from `/mnt/c/Users/Owner/`, never a move. Rewrite `D:\...` paths
to `/mnt/d/...`; resolve through `agent-env/config/paths.json` rather than
literals, as `CLAUDE.md` already requires. Rollback: delete the copies.

**Phase 3 — the stop gate in WSL.** It is already portable: pure stdlib,
`subprocess`, no POSIX-only call. Two adapter edits only — `pwsh` may be absent
in the distro, and `${PYTHON}` resolves differently. If `pwsh` is missing the
gate **allows the stop** rather than trapping the session, because a missing
tool is classified as a blocker. That behaviour is already covered by
`tests/test_stop_gate.py::AuthorizationBoundary::test_a_missing_tool_allows_the_stop`.

**Phase 4 — session-handoff, unmodified.** Marketplace install for both
clients. Decline telemetry explicitly. Then migrate **existing Windows session
history into Linux**: the transcripts live at
`C:\Users\Owner\.claude\projects\D--Local-LLM-Lab\*.jsonl`, readable from WSL
through `/mnt/c`, and `migration_engine` already verifies them by SHA-256 and
item count before writing. Validate **bidirectional** migration, Claude→Codex
and Codex→Claude, on a scratch task first. Rollback: the plugin uninstall
command, plus deleting `~/.config/session-handoff` and `~/.local/share/session-handoff`.

**Phase 5 — the quota trigger.** An external watcher polls Agent Bridge
`usage_limits`; at 80% it writes a checkpoint, at 90% it evaluates relay and
calls session-handoff's documented `migrate`. Upstream untouched. This is where
`docs/MILESTONE-agent-relay.md`'s guards apply: hop count and cooldown against
infinite relay, checkpoint written **before** ownership moves, and single
writer never violated — session-handoff's own supervisor lock plus our existing
`lab/lock.py`.

**Phase 6 — tmux.** A named session per agent so work survives a dropped
terminal. Add sshd only if you authorise Blocker B.

## 5. Preserved throughout

- **Windows Ollama server and GPU setup unchanged.** No server setting
  modified; the models stay in `C:\Users\Owner\.ollama\models`.
- **D: experiment data untouched** — checkpoints, GGUFs, reports, the 945 GB
  ext4 volume is for the toolchain only.
- **Windows CLIs and sessions kept.** Phase 1 adds; it never removes. The
  Windows path remains a working fallback and is itself the rollback.
- **OB-SF isolation, single writer, and the evidence vocabulary** unchanged.
- **Repository stays at `/mnt/d/Local-LLM-Lab` for phase 1.** Note DrvFs
  carries **no exec bit**, so `.sh` files there must be invoked as `sh script`,
  never `./script` — the convention already used in this repo.

## 6. Open questions worth settling before phase 5

1. ~~Can an **external** process read Agent Bridge `usage_limits`?~~
   **Answered by inspection — yes, and upstream-compatibly.** The bridge CLI
   (`dist/cli.mjs`) has **no** usage, limits or quota subcommand among its 37
   commands, so it is not available that way. But the plugin declares its MCP
   server as a plain stdio process:

   ```json
   "mcpServers": { "bridge": { "command": "node",
     "args": ["${CLAUDE_PLUGIN_ROOT}/dist/server.mjs", "--agent=claude"] } }
   ```

   So a watcher can spawn that exact published command and call `usage_limits`
   over MCP stdio with **no agent session involved** — invoking the shipped
   server, not patching it. A one-shot headless agent is the fallback.

   **Still to prove by execution**, not just inspection: the handshake and a
   real reading from outside a session. Two things it must not do — reimplement
   quota reading (the user's instruction, and `usageProbeFor`'s mechanism is
   unexamined), and read credentials, which `CLAUDE.md` forbids. Calling the
   bridge avoids both.
2. Does Codex's WSL install see the same MCP servers? Phase 2 should verify,
   not assume.
3. DrvFs latency for a long agent session on `/mnt/d` — if it bites, moving the
   repo to ext4 is phase 7, deliberately deferred.
