# Quota-aware relay and Stop hook — end-to-end acceptance

2026-12-03, after both WSL CLIs were authenticated. Everything below was run,
not designed. One item is blocked on a permission decision.

## 1. Agent Bridge `usage_limits` from outside a session: PASS

The question the whole relay depended on: can a standalone orchestrator read
quota without burning an agent turn? The bridge CLI has no quota subcommand, so
the only route was the MCP tool.

`scripts/mcp_probe.py` spawns the **published** server unmodified
(`node dist/server.mjs --agent=claude`) and speaks JSON-RPC 2.0 over stdio:

```
initialize OK: server=agent-bridge version=0.33.1
tools/list OK: 35 tools        usage_limits present: True
claude (highest: 78% used):  session 37% · week 78% (resets Dec 5, 4pm)
codex  (highest: 49% used):  5-hour 49%, weekly 12%, credits 1
VERDICT=PASS
```

No fork, no patch, no credential read — the server holds its own auth. This is
the upstream-compatible extension point that was preferred over a custom fork.

## 2. The relay decision: PASS, 192 → 204 tests

`lab/quota_relay.py` is **pure**: parse, compare, decide. Measurement stays with
Agent Bridge and execution stays outside, so the decision is testable with no
network, credentials or running agent.

| Reading | Action | Why |
| --- | --- | --- |
| claude 40, codex 10 | `continue` | below 80% |
| claude 80, codex 12 | `checkpoint` | at the threshold |
| claude 92, codex 12 | `relay` → codex | successor has room |
| claude 95, codex 88 | **`hold`** | no successor under 60%; handing over would move the problem |
| claude 95, codex 5, 3 relays done | **`hold`** | relay limit reached; stops rather than looping |
| codex 95, claude 10 | `relay` → claude | **symmetric**, not one-directional |
| claude missing | **`hold`** | refuses to act on a missing measurement |

The three `hold` rows are the requirement that the relay must not loop
infinitely, must not lose work, and must not start twice. A test asserts the
module contains no `subprocess`, `Popen` or `os.exec` at all, so the decision
can never quietly become an action.

`scripts/relay_check.py` is the glue: live read → decision → exit code
(0 continue, 1 checkpoint, 2 relay, 3 hold, 4 unmeasurable). Run against the
real quota:

```
quota: claude=79%, codex=51%
action: continue
reason: claude at 79%, below the 80% checkpoint threshold
exit=0
```

Claude is **one point** below the checkpoint threshold, so this will trigger for
real shortly. An unmeasurable quota returns 4 and reports `BLOCKED:` rather than
assuming either direction.

## 3. Stop hook actually firing: PASS on both hosts

This is the claim that configuration can never establish — Claude Code reads
settings at session start, so only a live session proves it. A one-shot headless
Linux session was used as the cheapest real session:

```
evidence lines before: 4
claude 2.1.335 → "HOOKPROBE", exit 0
evidence lines after: 5
HOOK_FIRED=yes
  decision: allow | a required check could not run, which is a blocker
                    rather than a failure; stopping is correct
      tests -> ok        pwsh-syntax -> blocked
```

Every evidence entry is accounted for, with none unexplained: entries 1–3 are
this **Windows** session's own Stop events after the hook was installed (22:09,
22:29, 22:33, both checks ok), entry 4 is a block deliberately triggered, entry
5 is the **Linux** session above. The hook is live on both hosts.

### A portability defect found and fixed

The hook invoked `python`, which does not exist in WSL; and `python3` on Windows
is the Microsoft Store stub that prints an advert and fails. No Python command
name works on both. The hook now runs through `scripts/stop_gate_launch.mjs` and
**node**, which is guaranteed wherever Claude Code runs because Claude Code
needs it. The launcher probes candidates by executing one, since a name on PATH
is not a working interpreter — the Store stub is exactly that case. It fails
open on every path, and a test asserts it can never author a block decision
itself.

### The gate caught its own regression

Installing the launcher broke the test asserting `stop_gate.py` appeared in the
handler. The gate blocked the stop and quoted the failure. That is the
behaviour it exists for, observed rather than assumed. It also surfaced an
unclosed file handle in `lab/dataset_builder.py:155`, now fixed.

## 4. Persistent sessions and duplicate-start protection: PASS

tmux 3.4 was already installed; nothing new was introduced. One session per
(agent, repository) pair:

```
codex:   ABSENT → STARTED (exit 0) → REFUSED (exit 3) → LIVE pid 2055
claude:  ABSENT → STARTED (exit 0) → REFUSED (exit 3) → LIVE pid 3369
```

Single writer is enforced at the point where the duplicate would occur, for
both agents, and the refusal prints how to reach the live session instead. Both
persistent sessions are now running in `/mnt/d/Local-LLM-Lab`.

## 5. BLOCKED — session-handoff setup needs your decision

```
BLOCKED: npx session-handoff@latest setup --yes - denied by the Auto Mode
         classifier, reason: [Undermining Oversight]
```

**I did not retry it, and I am not asking the classifier again.** The denial is
defensible, which is why this is a question for you rather than a workaround.

### What setup does, read from the package rather than the README

`npm pack` fetched the tarball and ran no script; the 61 files were then read.

| Property | Finding |
| --- | --- |
| Shell startup files | **Not touched** — no `.bashrc`/`.profile`/`.zshrc` reference anywhere |
| Writes under `$HOME` | `~/.config/session-handoff/{state,telemetry}.json`, `~/.local/share/session-handoff/plugin`, `~/.local/state/session-handoff/checkpoints` |
| **Modifies CLI config** | **`~/.claude.json` and `~/.codex/config.toml`** — registers its MCP server, skill and hooks |
| **Wraps the launcher** | Saves the original as `*.session-handoff-original`, then **replaces the `claude`/`codex` executable with its own** |
| Telemetry | A separate one-time choice; `--yes` explicitly does **not** grant it, and it stays off absent an explicit yes |
| Uninstall | `session-handoff uninstall` restores the saved launchers and removes the bundle; central records are preserved |

The last two rows of that table are the whole issue. Setup **interposes its own
process between you and the agent CLI**. That is its documented mechanism — it
is how automatic session switching can work at all — but it also means a
component other than Claude Code decides what your `claude` command runs. A
classifier stopping that unasked is the control behaving correctly, and I would
rather you authorise it knowingly than have me find a way around it.

### Why I think it is nonetheless worth approving

- It is **reversible by a documented command**, and the original launcher is
  saved rather than discarded.
- It is confined to WSL. Your **Windows CLIs stay untouched**, so the fallback
  remains intact and is itself a second rollback path.
- Everything else in the relay already works without it. What it uniquely
  supplies is *native conversation-history migration* between Claude and Codex —
  the one piece that would otherwise mean writing a migration engine, which you
  asked me to avoid.

### Exact command, for one client at a time if you prefer

```sh
wsl -d Ubuntu-24.04
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"
npx --yes session-handoff@latest setup --client claude --yes   # then --client codex
```

Resource cost: a user-scoped bundle of roughly a few MB under `~/.local/share`;
no GPU, no network beyond the npm download, no money. Rollback:
`python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" uninstall`.

### What stays blocked until then

Bidirectional Claude ↔ Codex session migration, and therefore the full
end-to-end relay rehearsal. The **trigger** half is done and tested; the
**transport** half is what setup provides.

### Alternative if you would rather not wrap the launchers

The relay can hand over without session-handoff: `relay_check.py` already
decides, and the tmux manager already starts a session safely. What is lost is
native history migration — the successor would start from a written HANDOFF
record instead of inheriting the conversation. That is strictly worse context
fidelity but touches no launcher. Say which you prefer.

## Preserved throughout

- Windows Ollama server, GPU settings, model artifacts: untouched.
- Windows CLIs and sessions: untouched; nothing deleted.
- No credential read or copied; no sudo; telemetry never enabled.
- The quantisation experiment was not disturbed — no model was loaded.
- OB-SF isolation and the evidence vocabulary: unchanged.
- **204 tests pass.** No optimizer step taken.
