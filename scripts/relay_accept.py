#!/usr/bin/env python3
"""One real-agent relay acceptance scenario, in an isolated trusted workspace.

Copies the current watcher into the workspace, registers a harmless task whose
answer only this script knows, runs the real watcher twice (launch, then
verification) and judges what the agent wrote. No receipt is ever written here.

    python scripts/relay_accept.py <name> --agent claude|codex
        [--session ID] [--handover]
"""
import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINUX = "/home/lhh/handoff-acceptance"
WORK = Path(r"\\wsl.localhost\Ubuntu-24.04") / LINUX.lstrip("/")


def wsl(script):
    return subprocess.run(["wsl.exe", "-d", "Ubuntu-24.04", "-e", "bash", "-lc", script],
                          capture_output=True, text=True, timeout=120,
                          encoding="utf-8", errors="replace").stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--agent", required=True, choices=["claude", "codex"])
    ap.add_argument("--session")
    ap.add_argument("--handover", action="store_true")
    ap.add_argument("--wait", type=int, default=420)
    args = ap.parse_args()
    target = {"claude": "codex", "codex": "claude"}[args.agent] if args.handover else args.agent

    out = ROOT / "reports" / f"relay-accept-{time.strftime('%Y%m%d-%H%M%S')}-{args.name}"
    out.mkdir(parents=True)
    for folder in ("lab", "scripts"):
        shutil.copytree(ROOT / folder, WORK / folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    (WORK / "reports").mkdir(exist_ok=True)
    (WORK / ".claude").mkdir(exist_ok=True)

    run_id = out.name
    numbers = [random.randint(100, 999) for _ in range(12)]
    task_file, answer_file = f"numbers-{run_id}.txt", f"answer-{run_id}.txt"
    (WORK / task_file).write_text(" ".join(map(str, numbers)) + "\n")
    task = (f"read {task_file} and write the sum of its integers, digits only, "
            f"to {answer_file} in this directory, using file tools only and "
            "running no shell command")
    (WORK / "HANDOFF.md").write_text(
        f"# HANDOFF\n\nIsolated relay acceptance workspace.\n\n## Task\n\n{task}.\n"
        "Touch nothing else.\n")
    state = {"task": task, "agent": args.agent, "workspace": LINUX, "branch": None,
             "session_id": args.session, "task_complete": False,
             "resumes_done": 1 if args.handover else 0}
    (WORK / ".claude" / "relay-watch-state.json").write_text(json.dumps(state, indent=2))
    (WORK / ".claude" / "repo-owner.json").unlink(missing_ok=True)

    evidence = WORK / "reports" / "relay-watch-evidence.jsonl"
    receipts = WORK / "reports" / "relay-continuation-receipt.jsonl"
    count = lambda p: len(p.read_text(encoding="utf-8").splitlines()) if p.exists() else 0
    seen, had = count(evidence), count(receipts)
    env = dict(os.environ, BRIDGE_PLUGIN_ROOT=os.environ.get("BRIDGE_PLUGIN_ROOT") or str(
        Path.home() / ".claude/plugins/cache/agent-bridge/agent-bridge/0.33.1"))

    def tick():
        r = subprocess.run([sys.executable, "-I", str(WORK / "scripts" / "relay_watch.py")],
                           capture_output=True, text=True, timeout=600, env=env)
        print(f"tick exit={r.returncode} {r.stdout.strip()[-400:]} {r.stderr.strip()[-600:]}")

    tick()
    deadline = time.time() + args.wait
    answer = WORK / answer_file
    while time.time() < deadline and not (answer.exists() and count(receipts) > had):
        if not wsl(f"tmux has-session -t llmlab-{target} 2>/dev/null && echo up").strip():
            break
        time.sleep(10)
    time.sleep(10)
    pane = wsl(f"tmux capture-pane -p -t llmlab-{target} 2>/dev/null")
    tick()

    records = [json.loads(l) for l in evidence.read_text(encoding="utf-8").splitlines()[seen:]]
    new = receipts.read_text(encoding="utf-8").splitlines()[had:] if receipts.exists() else []
    got = answer.read_text().strip() if answer.exists() else None
    checks = {
        "launched_target": any(r.get("target_agent") == target and r.get("outcome") == "acted"
                               for r in records),
        "answer_correct": got == str(sum(numbers)),
        "receipt_written_by_target": any(target in l.lower() for l in new),
        "continuation_confirmed": any(r.get("continuation_confirmed") is True for r in records),
    }
    verdict = "PASS" if all(checks.values()) else "FAIL"
    (out / "result.json").write_text(json.dumps(
        {"scenario": args.name, "agent": args.agent, "target": target,
         "session": args.session, "verdict": verdict, "checks": checks,
         "expected": sum(numbers), "answer": got, "receipts": new,
         "watcher_records": records, "pane_tail": pane.strip().splitlines()[-30:]},
        indent=2, ensure_ascii=False), encoding="utf-8")
    # Only the session this scenario started.
    if any(r.get("outcome") == "acted" for r in records):
        wsl(f"tmux kill-session -t llmlab-{target}")
    print(f"VERDICT={verdict} {checks} evidence={out.name}")
    if verdict != "PASS":
        tail = "\n".join(pane.strip().splitlines()[-30:])
        print(tail.encode("ascii", "replace").decode())
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
