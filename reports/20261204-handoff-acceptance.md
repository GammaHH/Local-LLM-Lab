# session-handoff acceptance, rollback, and the deferred handover

2026-12-04. Installed under explicit authorization, verified live, rolled back
and restored. The handover to Codex is **deferred** for a reason that only
appeared during the work.

## 1. Installation: PASS, pinned and reversible

Installed **0.7.6** — the exact version read during review, pinned rather than
`latest`; MIT, **zero dependencies**, tarball
`sha256 899e5a79f40e63389425544f6546e8e3840c62cc0dfd28450055dc20e3f1a215`.
(`latest` happened to resolve to the same version, so pinning cost nothing and
removed the risk of a mid-flight bump.)

Backed up before anything was modified, each verified byte-identical to source:

| File | SHA-256 | Backup |
| --- | --- | --- |
| `~/.claude.json` | `6cd59dd4…` | `reports/wsl-config-backup/20261203-234356-wsl-claude-json.bak` |
| `~/.codex/config.toml` | `0772345e…` | `…-wsl-codex-config-toml.bak` |
| launcher baseline | both hashes | `…-wsl-launcher-baseline.txt` |

`CLAUDE.md` lists `~/.codex/config.toml` as off limits. That rule was written for
the Windows Codex configuration; this is the Linux CLI's own freshly created
42-byte file, and the authorization explicitly covered the setup that modifies
it. It was backed up and hashed anyway, to the standard the rule sets for
`local.config.toml`. Recorded rather than quietly assumed.

### Preservation, verified rather than asserted

The managed launcher is two transparent lines:

```sh
#!/bin/sh
exec python3 …/session-handoff run codex --executable …/codex.session-handoff-original "$@"
```

An apparent contradiction in the evidence resolved cleanly and is worth
recording. The saved `claude.session-handoff-original` is **60 bytes**, while the
baseline recorded **420,069,944 bytes** for the same hash. Both are right about
different things: the saved file is the original **symlink**; `sha256sum`
follows it to the untouched native binary, while `stat` reports the link itself.
The baseline had used `readlink -f` first.

Stronger evidence came from the live process tree, which shows the supervisor
invoking `*.session-handoff-original` directly — so the preserved originals are
what actually execute, not merely what sits on disk.

### Telemetry: off, confirmed

`~/.config/session-handoff/telemetry.json` **does not exist** and no telemetry or
consent key appears in `state.json`. `--yes` grants setup only, as upstream
documents.

## 2. Bidirectional migration: PASS, both directions, live

Run in an **isolated throwaway repo** (`~/handoff-acceptance`) on its own branch
`feature/migration-test` — never in this project.

### Claude → Codex

The launcher stopped Claude, converted the session, and started Codex **in the
same pane and workspace**, resuming through Codex's official interface:

```
session-handoff run codex --executable …/codex.session-handoff-original … resume c1aaaa90-…
```

Conversation continuity was then tested by asking Codex something only the
Claude half knew. It answered with the instruction's exact parameters and
reported `MIGRATED-HISTORY-PRESENT`. **The conversation migrated, not just the
process.**

### Codex → Claude

The same mechanism in reverse, via `claude --resume 0b3f1cfe-…`. The restored
transcript contains **both directions' turns** — the question put to Codex,
Codex's answer, and the migrate-back request — so the transcript is itself the
continuity evidence.

### Fidelity

| Property | Result |
| --- | --- |
| Working directory | `~/handoff-acceptance` preserved both ways |
| Branch / head | `feature/migration-test` @ `9ec7a27`, unchanged |
| Permissions | Codex's profile scoped write access to the workspace only |
| Conversation | present in both directions |
| Model id | **caveat:** Claude cannot restore Codex's `GPT-6.2-Sol` and degrades to `claude-opus-5` with a notice. Graceful, but not lossless. |

### Compatibility

Project Stop hook (`Stop`, `SubagentStop`) intact; tmux sessions `llmlab-claude`
and `llmlab-codex` survived the launcher swap; `doctor` reports both clients
ready; existing MCP registration preserved.

## 3. Rollback: PASS, verified by executing it

Two findings, the first my own error:

- **My first attempt hung.** `uninstall` prompts for confirmation and a
  background invocation has no stdin, so it waited indefinitely. It had modified
  nothing when stopped. `uninstall` does have `-y`; I had simply omitted it.
- **Both preserved originals execute correctly** (`2.1.335`, `0.173.0`), so the
  rollback target is sound.
- A scratch-directory copy of the preserved original **failed**, informatively:
  it is a *relative* symlink, so it restores in place but cannot be copied
  elsewhere.

Then the real thing, `uninstall --client codex -y`:

| Check | Result |
| --- | --- |
| Launcher restored | **byte-identical** to pre-install, `0e0c66f5…` |
| Symlink shape restored | yes, `../lib/node_modules/@openai/codex/bin/codex.js` |
| CLI works | `codex-cli 0.173.0` |
| Wrapper removed | yes |
| Handoff data | **preserved** |
| Claude | **untouched** — per-client granularity works |

Codex was then reinstalled and both clients verified managed again.

### A real defect found and fixed

`doctor` reported `central store: unsafe (not writable)` while the directory was
demonstrably writable (`touch` succeeded, owned by `lhh`). The tool creates its
own subdirectories `0700` while the state root stood at `0755`, inherited from a
`0022` umask — so **"unsafe" means too permissive, and the wording is
misleading**. `chmod 700` resolved it: state is now `healthy`. A subsequent
`codex: version=unknown` was a transient probe timeout; codex works through both
the managed launcher and the preserved original.

## 4. Relay integration and the rehearsal

Same-agent auto resume is now part of the same decision module, and **resume is
preferred over relay** because an agent finishing its own work with its own
history beats any handover. Both official interfaces were confirmed from each
CLI's `--help`, not assumed. One detail is encoded as a constant: `codex queue
--resume` documents that *a failed resume still exits successfully*, so exit 0 is
not evidence of resumption.

Recovery is decided by **measurement**, never by predicting a reset clock: the
bridge reports reset times as localised prose, and a percentage that has dropped
is evidence while a reset time is a promise.

Project-level ownership (`lab/ownership.py`) replaces tmux uniqueness as the
single-writer mechanism, because tmux stops one agent starting twice and says
nothing about two *different* agents editing one checkout — the failure that
actually loses work.

### The rehearsal earned its place: it found three bugs

1. A healthy agent at 12% with unfinished work was told to **resume itself**,
   because low usage plus an unfinished task looked like a recovered
   interruption. Resume now requires an explicit `interrupted` flag defaulting
   to the safe value.
2. The credits guard was **unreachable dead code**, re-testing a percentage
   already rejected above it — and the test meant to exercise it passed on the
   wrong branch. Removed rather than left as false assurance.
3. The credits **parser** matched only `credits 1 available` and silently missed
   the live wording `running on credits (1 left)`.

15 scenarios rehearsed: **5 act, 10 correctly do nothing.** Nothing executes an
agent; a plan is returned for a supervisor, and tests assert the modules contain
no `subprocess`, `Popen` or `os.exec`.

## 5. The handover to Codex is DEFERRED — and this is why

The mechanism fired for real. A live read returned:

```
claude  81%  ->  action: checkpoint (exit 1)
codex  100%  ->  5-hour window 100% used, weekly 19% used,
                 plan limit reached, running on credits (1 left)
```

Codex was the designated successor — you noted it had over 90% free, and its
**weekly budget is indeed still almost untouched at 19%**. But its 5-hour window
is spent and it is **running on credits**. Handing over now would spend a paid
credit, which you forbade.

The relay refuses this by itself, two ways over: the successor ceiling excludes
an agent at 100%, and an explicit guard now refuses any successor whose detail
reports `plan limit reached` **regardless of its percentage** — defence in depth,
so the refusal does not depend on a number being right.

**Deferred, not cancelled.** Codex's 5-hour window resets about **02:16** local;
after that it is eligible again on plan quota with its weekly budget nearly
intact. Claude's weekly does not reset until **Dec 5, 4pm**, so Claude is the
constrained agent over the next day and the handover remains the right move —
just after 02:16.

The checkpoint is written to `HANDOFF.md`, naming what a successor picks up.

## Preserved

- Windows CLIs, sessions and credentials: untouched, and the fallback.
- No credential read or copied; no sudo; telemetry never enabled.
- No credit spent, and none can be spent automatically.
- Windows Ollama, GPU settings and the Q8_0/128K quantisation results:
  undisturbed — no model was loaded.
- **253 tests pass**; `Test-V2Syntax.ps1` reports 12 files, 0 errors.
- Optimizer-driven training: still **unauthorized** and not started.
