"""Generic Stop/SubagentStop gate core. No project specifics live here.

Architecture reused from the OB-SF "Dune" stop hook: a blocking checker on Stop
and SubagentStop speaking Claude Code's hook protocol -- print
{"decision": "block", "reason": ...} to deny, {} to allow, exit 0 either way,
because a non-zero exit means the hook itself broke rather than that the check
found something. That part was already generic, so it is reused rather than
rewritten.

What this core adds is the separation the original did not have: everything
project-specific -- which commands constitute acceptance, what counts as a
blocker -- arrives as an adapter dict. Porting to another project means writing
one JSON file, not editing this module.

Three safety properties, in order of importance:

1. **A gate may delay a stop. It may never cause work to exceed its
   authorization.** A failing test is always fixable without new permission, so
   blocking on one is safe. A check that could not *run* -- a missing tool, a
   permission denial, an exhausted resource -- is a human decision, and
   blocking there would push an agent to keep trying something it is not
   allowed to do. Those cases ALLOW the stop, and say why.

2. **It cannot loop.** `stop_hook_active` is Claude Code's signal that it is
   already continuing because a stop hook blocked; honouring it breaks the
   cycle. A second, independent counter on disk releases after
   `max_consecutive_blocks` even if that flag never arrives or the payload is
   malformed.

3. **It never acts.** It runs the adapter's checks and returns a verdict. It
   does not edit, commit, install or delete.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# Evidence that a check could not run, rather than ran and failed. Matched
# against a check's own output. Deliberately broad: a false "allow" costs a
# missed quality gate, while a false "block" costs an agent pushing against a
# permission boundary, which is the worse failure.
BLOCKER_PATTERNS = [
    r"BLOCKED:",
    r"permission (?:denied|for this action was denied)",
    r"access is denied",
    r"operation not permitted",
    r"a password is required",
    r"requires? (?:administrator|elevation|root)",
    r"no space left on device",
    r"out of memory|cannot allocate memory|CUDA out of memory",
    r"command not found|is not recognized as",
]
BLOCKER_RE = re.compile("|".join(BLOCKER_PATTERNS), re.I)


class Gate:
    def __init__(self, adapter, root):
        self.adapter = adapter
        self.root = Path(root)
        self.name = adapter.get("name", "stop gate")
        self.max_blocks = int(adapter.get("max_consecutive_blocks", 2))
        self.state_path = self._resolve(
            adapter.get("state_file", ".claude/stop-gate-state.json"))
        self.evidence_path = self._resolve(
            adapter.get("evidence_file", "reports/stop-gate-evidence.jsonl"))
        # A marker the agent writes to declare an honest blocker. Advisory by
        # design: an agent that has hit a real wall must be able to stop, and
        # the evidence log records that it used this.
        self.declared_blocker = self._resolve(
            adapter.get("declared_blocker_file", ".claude/stop-gate-blocked"))

    def _resolve(self, value):
        p = Path(value)
        return p if p.is_absolute() else self.root / p

    # -- evidence -------------------------------------------------------
    def record(self, entry):
        try:
            self.evidence_path.parent.mkdir(parents=True, exist_ok=True)
            with self.evidence_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass

    def _read_state(self):
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {"consecutive_blocks": 0}

    def _write_state(self, state):
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(state), encoding="utf-8")
        except OSError:
            pass

    # -- verdicts -------------------------------------------------------
    def allow(self, why, extra=None):
        self._write_state({"consecutive_blocks": 0})
        self.record(dict({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "gate": self.name, "decision": "allow", "why": why},
                         **(extra or {})))
        return {}, 0

    def block(self, reason, n, extra=None):
        self._write_state({"consecutive_blocks": n})
        self.record(dict({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "gate": self.name, "decision": "block",
                          "why": "acceptance checks failed",
                          "consecutive_blocks": n}, **(extra or {})))
        return {"decision": "block", "reason": reason}, 0

    # -- checks ---------------------------------------------------------
    def run_check(self, check):
        argv = list(check.get("argv") or [])
        argv = [a.replace("${PYTHON}", sys.executable)
                 .replace("${ROOT}", str(self.root)) for a in argv]
        name = check.get("name", "?")
        if not argv:
            return {"name": name, "status": "blocked",
                    "detail": "BLOCKED: the adapter supplied no argv"}
        try:
            r = subprocess.run(argv, cwd=str(self.root), capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=check.get("timeout", 300))
        except FileNotFoundError as e:
            return {"name": name, "status": "blocked",
                    "detail": f"BLOCKED: {argv[0]} - {e}"}
        except subprocess.TimeoutExpired:
            # A timeout is not a clean failure: it may be resource exhaustion.
            return {"name": name, "status": "blocked",
                    "detail": f"BLOCKED: {name} timed out after "
                              f"{check.get('timeout', 300)}s"}
        except OSError as e:
            return {"name": name, "status": "blocked",
                    "detail": f"BLOCKED: {name} - {e}"}
        output = ((r.stdout or "") + (r.stderr or "")).strip()
        if r.returncode == 0:
            return {"name": name, "status": "ok", "returncode": 0}
        if BLOCKER_RE.search(output):
            return {"name": name, "status": "blocked",
                    "returncode": r.returncode,
                    "detail": "BLOCKED: " + "\n".join(output.splitlines()[-12:])}
        return {"name": name, "status": "fail", "returncode": r.returncode,
                "detail": "\n".join(output.splitlines()[-15:])}

    # -- the decision ---------------------------------------------------
    def decide(self, payload):
        if not isinstance(payload, dict):
            payload = {}

        # Loop guard 1: the sanctioned signal.
        if payload.get("stop_hook_active"):
            return self.allow("stop_hook_active was set; releasing to avoid a loop")

        # An honestly declared blocker always permits a stop. Human decisions
        # are not something a quality gate should argue with.
        if self.declared_blocker.exists():
            try:
                note = self.declared_blocker.read_text(encoding="utf-8").strip()
            except OSError:
                note = ""
            return self.allow("a blocker was declared; a gate must not push work "
                              "past its authorization",
                              {"declared": note[:500]})

        state = self._read_state()
        n = int(state.get("consecutive_blocks") or 0)

        # Loop guard 2: independent of the flag and of a malformed payload.
        if n >= self.max_blocks:
            return self.allow(f"already blocked {n} times consecutively; "
                              f"releasing rather than looping",
                              {"consecutive_blocks": n})

        results = [self.run_check(c) for c in self.adapter.get("checks", [])]
        blocked = [r for r in results if r["status"] == "blocked"]
        failed = [r for r in results if r["status"] == "fail"]

        # Property 1: a check that could not run is a human decision.
        if blocked and not failed:
            return self.allow(
                "a required check could not run, which is a blocker rather than "
                "a failure; stopping is correct",
                {"checks": results})

        if failed:
            body = "\n\n".join(f"{r['name']}: exit {r.get('returncode')}\n"
                               f"{r.get('detail', '')}" for r in failed)
            extra = ""
            if blocked:
                extra = ("\n\nAlso unable to run:\n" +
                         "\n".join(r.get("detail", "") for r in blocked))
            return self.block(
                f"{self.name}: acceptance checks did not pass, so this work is "
                f"not finished.\n\n{body}{extra}\n\n"
                + self.adapter.get("block_advice", ""),
                n + 1, {"checks": results})

        return self.allow("all acceptance checks passed", {"checks": results})


def run(adapter, root, stdin=None):
    """Read the hook payload, decide, emit the protocol response."""
    stream = stdin if stdin is not None else sys.stdin
    try:
        payload = json.load(stream)
    except Exception:
        payload = {}
    response, code = Gate(adapter, root).decide(payload)
    print(json.dumps(response, ensure_ascii=False))
    return code
