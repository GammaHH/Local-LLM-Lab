# The Stop gate — installing it, and porting it to another project

A `Stop` / `SubagentStop` hook that refuses to let a session end quietly while
the project's own acceptance checks are failing. Adapted from the OB-SF "Dune"
stop hook.

## Why it is split in two

The OB-SF implementation was already generic in the part that matters — the
hook protocol, the blocking decision, the wiring of both stop events — and that
part is reused unchanged in spirit. What it did not have was a seam: its
acceptance condition (comment governance over a plugin codebase) was welded
into the same script. So the split is along that seam and no further:

| Piece | Generic? | File |
| --- | --- | --- |
| Protocol, loop guards, failure classification, evidence | **yes** | `lab/stop_gate_core.py` |
| Which commands constitute acceptance | no | `configs/stop-gate.json` |
| Entry point binding the two | trivial | `scripts/stop_gate.py` |
| Hook registration | per project | `.claude/settings.json` |

No further refactoring was done, because none was needed. Porting means copying
two files and writing one JSON file.

## The protocol, exactly

Claude Code reads the hook's **stdout**, not its exit code:

- `{}` → allow the stop.
- `{"decision": "block", "reason": "..."}` → block it, and the reason is fed
  back to the model.
- **Exit 0 in both cases.** A non-zero exit means the hook itself broke.

This is why the registration here omits `onFailure: block`, which OB-SF sets: a
gate that crashes should get out of the way, not wedge the session.

## Three safety properties

### 1. A gate may delay a stop. It may never push work past its authorization

This is the property to get right, and the easiest to get wrong. A **failing
test** is always fixable without new permission, so blocking on one is safe. A
check that could not *run* is a different thing entirely — a missing tool, a
permission denial, an exhausted disk, a CUDA OOM — and blocking there would
press an agent to keep trying something it is not allowed to do.

So the core **classifies** rather than counting exit codes:

- exit 0 → `ok`
- non-zero, output matching `BLOCKED:`, a permission denial, an exhausted
  resource, a missing binary, or a timeout → `blocked` → **allow the stop**
- non-zero otherwise → `fail` → may block

A genuine failure alongside a blocker still blocks, so a blocker cannot be used
to launder a real test failure.

An agent that has hit a wall can also write the reason into
`.claude/stop-gate-blocked`, which always permits the stop and records the note
as evidence. That is advisory on purpose: a human decision is not something a
quality gate should argue with.

### 2. It cannot loop

Two independent guards, because one is not enough:

- **`stop_hook_active`.** Claude Code sets it when it is already continuing
  *because* a stop hook blocked. Honouring it is the sanctioned way to break
  the cycle, and it short-circuits before any check runs. The OB-SF version
  does not handle this flag.
- **A counter on disk.** Releases after `max_consecutive_blocks` (default 2)
  even if the flag never arrives, the payload is malformed, or the state file
  is corrupt. Verified by test for each of those cases.

### 3. It never acts

It runs commands and returns a verdict. It does not edit, commit, install or
delete.

## Installing it in this project

Already installed. `.claude/settings.json` registers both events; the checks are
the project's own: the full `unittest` suite and `Test-V2Syntax.ps1`, which are
the two gates `CLAUDE.md` already requires. Training is deliberately **not** a
check — an unfinished experiment is not a defect, and nagging about one would
press against an authorization boundary rather than a quality bar.

## Porting it to a new project

1. Copy `lab/stop_gate_core.py` and `scripts/stop_gate.py`.
2. Write `configs/stop-gate.json`:

   ```json
   {
     "name": "<project> stop gate",
     "max_consecutive_blocks": 2,
     "state_file": ".claude/stop-gate-state.json",
     "evidence_file": "reports/stop-gate-evidence.jsonl",
     "declared_blocker_file": ".claude/stop-gate-blocked",
     "checks": [
       {"name": "tests", "argv": ["${PYTHON}", "-m", "pytest", "-q"], "timeout": 600}
     ],
     "block_advice": "<what the model should do about a failure>"
   }
   ```

   `${PYTHON}` becomes the running interpreter and `${ROOT}` the project root.

3. Register both `Stop` and `SubagentStop` in `.claude/settings.json`, pointing
   at `${CLAUDE_PROJECT_DIR}/scripts/stop_gate.py`.
4. Copy `tests/test_stop_gate.py`. Its `AdapterSeparation` tests assert the core
   stayed generic; adjust only the project-adapter expectations.

Pick checks that are **fast, deterministic, and fixable without permission**.
A check needing the network, a GPU or credentials belongs in CI, not here —
though if you add one anyway, the blocker classification will let the stop
through rather than trap the session.

## Verifying it is actually in effect

A configured hook is not a loaded hook. Claude Code reads settings when a
session **starts**, so a file written mid-session does not take effect until
the next one. Distinguish three things:

| Claim | How it is checked |
| --- | --- |
| Config is valid and wired | `tests/test_stop_gate.py::InstalledConfiguration` |
| The gate behaves correctly | the other test classes, and invoking the entry point by hand |
| **A live session loaded it** | an entry appears in `reports/stop-gate-evidence.jsonl` that no manual run accounts for |

That last one is why the gate writes append-only evidence: it is the only
honest proof, and it can only be collected after the fact.
