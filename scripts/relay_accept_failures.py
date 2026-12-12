#!/usr/bin/env python3
"""Real broken launches and the completed-task guard, in the isolated workspace.

Run after a relay_accept.py scenario that finished its task. The launches fail
for real (a session id that does not exist); only the backoff clock is skipped,
and each skip is recorded.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from relay_accept import ROOT, WORK, wsl

STATE = WORK / ".claude" / "relay-watch-state.json"
EVIDENCE = WORK / "reports" / "relay-watch-evidence.jsonl"
ENV = dict(os.environ, BRIDGE_PLUGIN_ROOT=str(
    Path.home() / ".claude/plugins/cache/agent-bridge/agent-bridge/0.33.1"))


def tick():
    subprocess.run([sys.executable, "-I", str(WORK / "scripts" / "relay_watch.py")],
                   capture_output=True, timeout=600, env=ENV)
    record = json.loads(EVIDENCE.read_text(encoding="utf-8").splitlines()[-1])
    state = json.loads(STATE.read_text())
    print(record["outcome"], "|", record.get("reason", "")[:110],
          "| failures", state.get("launch_failures", 0))
    return record, state


def main():
    steps = []
    record, state = tick()
    done_guard = "finished work is never restarted" in record.get("reason", "")
    steps.append({"step": "completed task", "record": record})

    state.update(task_complete=False, session_id="00000000-0000-0000-0000-000000000000",
                 actions_this_window=0, resumes_done=0)
    state.pop("window_opened", None)
    STATE.write_text(json.dumps(state))
    (WORK / ".claude" / "repo-owner.json").unlink(missing_ok=True)
    for attempt in range(1, 12):
        record, state = tick()
        steps.append({"step": f"tick {attempt}", "record": record,
                      "launch_failures": state.get("launch_failures", 0)})
        if "circuit open" in record.get("reason", ""):
            break
        if record["outcome"] == "acted":
            time.sleep(15)
            continue
        if "backing off" in record.get("reason", ""):
            state["retry_not_before"] = 0
            state.update(actions_this_window=0, resumes_done=0)
            state.pop("window_opened", None)
            STATE.write_text(json.dumps(state))
            steps.append({"step": "backoff clock skipped by the test"})
    wsl("tmux kill-session -t llmlab-claude 2>/dev/null; true")

    checks = {"completed_task_not_restarted": done_guard,
              "failures_counted": state.get("launch_failures") == 3,
              "backoff_seen": any("backing off" in s.get("record", {}).get("reason", "") for s in steps),
              "circuit_opened": "circuit open" in record.get("reason", "")}
    verdict = "PASS" if all(checks.values()) else "FAIL"
    out = ROOT / "reports" / f"relay-accept-{time.strftime('%Y%m%d-%H%M%S')}-failures"
    out.mkdir(parents=True)
    (out / "result.json").write_text(json.dumps(
        {"verdict": verdict, "checks": checks, "steps": steps}, indent=2), encoding="utf-8")
    print(f"VERDICT={verdict} {checks} evidence={out.name}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
