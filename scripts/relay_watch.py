"""Autonomous quota watcher: resume unfinished work without a human in the loop.

Runs from Windows Task Scheduler, outside any agent session, so it keeps working
when every model is out of quota -- which is the entire point. Nothing here
monitors quota itself: Agent Bridge already does that, and scripts/mcp_probe.py
proved an external process can read it.

What it does, in order, refusing at the first failed condition:

  1. Read the ACTUAL quota. A scheduled reset time is never taken as proof of
     recovery; the reading must be fresh or it is refused.
  2. Check the task is still unfinished, from the state file.
  3. Check the working directory and branch are the expected ones.
  4. Take the project-level lease, so two watchers or an agent and a watcher
     cannot both act.
  5. Ask lab.quota_relay what to do, with BOTH windows.
  6. Carry it out -- and record evidence of what actually happened, because
     `codex queue --resume` exits 0 even when the resume failed.

It will not start work that is finished, will not resume an agent that is
already running, will not spend credits, and will not act twice on one
checkpoint.

Standard library only.
"""
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import ownership, quota_relay  # noqa: E402

STATE = ROOT / ".claude" / "relay-watch-state.json"
EVIDENCE = ROOT / "reports" / "relay-watch-evidence.jsonl"
LEASE = ROOT / ".claude" / "repo-owner.json"
MAX_ACTIONS_PER_WINDOW = 1


def log(record):
    record["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    with open(EVIDENCE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"{record['outcome']}: {record.get('reason', '')}")


def read_state():
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError):
        return {}


def write_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    os.replace(tmp, STATE)


def read_quota():
    """Live quota through the bridge's own MCP server. (text, read_at) or None."""
    probe = ROOT / "scripts" / "mcp_probe.py"
    env = dict(os.environ)
    if not env.get("BRIDGE_PLUGIN_ROOT"):
        return (None, None, "BRIDGE_PLUGIN_ROOT is unset")
    try:
        r = subprocess.run([sys.executable, "-I", str(probe)], capture_output=True,
                           text=True, timeout=240, env=env, encoding="utf-8",
                           errors="replace")
    except subprocess.TimeoutExpired:
        return (None, None, "the quota probe timed out")
    if "VERDICT=PASS" not in (r.stdout or ""):
        return (None, None, "the quota probe did not report PASS")
    return (r.stdout, time.time(), None)


def git(*args):
    try:
        r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True,
                           text=True, timeout=60, encoding="utf-8", errors="replace")
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def agent_is_running(agent):
    """Is this agent already working? Resuming a live agent must never happen.

    Checked via its tmux session inside WSL, which is where the managed
    launcher runs it. An inability to check counts as "might be running": the
    safe answer, since a false "no" would start a second writer.
    """
    try:
        r = subprocess.run(
            ["wsl.exe", "-d", os.environ.get("WSL_DISTRO", "Ubuntu-24.04"), "--",
             "tmux", "has-session", "-t", f"llmlab-{agent}"],
            capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return True


def resume_ceiling():
    """The usage ceiling below which a resume is allowed.

    Overridable ONLY so the resume path can be exercised end to end for real,
    rather than acceptance resting on simulation. It is a test affordance and is
    recorded in the evidence whenever it differs from the default, so an
    override can never pass unnoticed as normal operation. The credit guard and
    the single-writer guard are NOT affected by it and cannot be relaxed here.
    """
    raw = os.environ.get("RELAY_RESUME_MAX_PCT")
    if not raw:
        return quota_relay.RESUME_MAX_PCT
    try:
        return max(0, min(100, int(raw)))
    except ValueError:
        return quota_relay.RESUME_MAX_PCT


def main():
    state = read_state()

    # 2. Finished work is never restarted.
    if state.get("task_complete"):
        log({"outcome": "skip", "reason": "the task is recorded complete; "
             "finished work is never restarted"})
        return 0

    if not state.get("task"):
        log({"outcome": "skip", "reason": "no task is registered for resumption; "
             "nothing to do"})
        return 0

    if state.get("actions_this_window", 0) >= MAX_ACTIONS_PER_WINDOW:
        log({"outcome": "skip", "reason": f"already acted "
             f"{state['actions_this_window']} time(s) since the last reset; "
             "further continuation is a human decision"})
        return 0

    # 1. Actual quota, freshly read.
    text, read_at, problem = read_quota()
    if problem:
        log({"outcome": "blocked", "reason": f"BLOCKED: usage_limits - {problem}"})
        return 4

    usage = quota_relay.parse_usage(text)
    windows = quota_relay.parse_windows(text)
    if not usage:
        log({"outcome": "blocked",
             "reason": "BLOCKED: usage_limits - no percentages could be parsed"})
        return 4

    self_agent = state.get("agent", "claude")

    # 3. Right repository, right branch.
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    expected_branch = state.get("branch")
    workdir_ok = (expected_branch is None or branch == expected_branch)

    # 9. Never resume an agent that is already working.
    if agent_is_running(self_agent):
        log({"outcome": "skip", "reason": f"{self_agent} already has a live "
             f"session; a running agent is never resumed",
             "quota": usage})
        return 0

    # 4. Project-level single writer.
    lease = ownership.Lease(LEASE)
    holder = lease.holder()

    # 5. Decide, with both windows and a timestamped reading.
    decision = quota_relay.plan(
        usage, self_agent,
        session_id=state.get("session_id"),
        workspace=state.get("workspace", str(ROOT)),
        task_complete=False, workdir_ok=workdir_ok,
        lease_holder=holder, interrupted=True,
        resumes_done=state.get("resumes_done", 0),
        relays_this_window=state.get("relays_this_window", 0),
        detail=windows, windows=windows, read_at=read_at,
        resume_max_pct=resume_ceiling(),
        resume_message=(
            "Quota has reset and this work was interrupted. Read HANDOFF.md in "
            "this repository for the checkpoint, then continue the registered "
            f"task: {state.get('task', '(none recorded)')}"))

    ceiling = resume_ceiling()
    base = {"quota": usage,
            "resume_ceiling": ceiling,
            "ceiling_overridden": ceiling != quota_relay.RESUME_MAX_PCT,
            "windows": {k: {"short": v["short"], "weekly": v["weekly"],
                            "on_credits": v["on_credits"]}
                        for k, v in windows.items()},
            "branch": branch, "action": decision["action"],
            "reason": decision["reason"]}

    if decision["action"] in ("WAITING_FOR_RESET", "hold", "wait", "continue",
                              "checkpoint", "done"):
        base["outcome"] = "no-action"
        if decision.get("blockers"):
            base["blockers"] = {k: v["blocker"]
                                for k, v in decision["blockers"].items()}
        log(base)
        return 0

    # 6. Act, then prove it worked.
    if not workdir_ok:
        base["outcome"] = "blocked"
        base["reason"] = f"branch is {branch}, expected {expected_branch}"
        log(base)
        return 3

    try:
        lease.acquire(self_agent, str(ROOT), branch=branch,
                      session=state.get("session_id"))
    except ownership.LeaseHeld as exc:
        base["outcome"] = "no-action"
        base["reason"] = f"{exc.holder.get('agent')} owns the repository"
        log(base)
        return 0

    execute = decision.get("execute") or {}
    if execute.get("kind") != "argv":
        base["outcome"] = "no-action"
        base["reason"] = ("the plan needs a supervised migration, which this "
                          "watcher does not perform; the checkpoint stands")
        log(base)
        return 0

    argv = list(execute["argv"])
    workspace = state.get("workspace", "/mnt/d/Local-LLM-Lab")

    # Launched INSIDE tmux, not as a direct child. Found while trying to obtain
    # real continuation evidence: running the CLI directly made the resumed
    # session die with this subprocess, and made the verification below
    # impossible in principle, since there would never be a live session to
    # see. tmux also gives the resumed agent somewhere to keep living after the
    # watcher exits, which is the entire point of resuming it.
    #
    # The session name is the same one the tmux manager uses, so the duplicate
    # guard and this watcher agree on what "already running" means.
    # The agent being launched may be the successor, not this one: a handover
    # starts the other agent's session, and its lease and tmux name must be the
    # successor's or the duplicate guard would protect the wrong agent.
    target_agent = decision.get("agent", self_agent)
    session_name = f"llmlab-{target_agent}"
    # nvm must be sourced INSIDE the tmux command, not only around it: tmux
    # gives a new session the server's environment, not the calling client's,
    # so a PATH set outside is not reliably visible to the command it runs.
    quoted = " ".join(shlex.quote(a) for a in argv)
    inner = ("export NVM_DIR=\"$HOME/.nvm\"; "
             ". \"$NVM_DIR/nvm.sh\" >/dev/null 2>&1; "
             f"exec {quoted}")
    remote = (f"tmux new-session -d -s {session_name} -c {shlex.quote(workspace)} "
              + shlex.quote(f"bash -lc {shlex.quote(inner)}"))
    wsl_argv = ["wsl.exe", "-d", os.environ.get("WSL_DISTRO", "Ubuntu-24.04"),
                "--", "bash", "-lc", remote]
    base["command"] = " ".join(argv)
    base["launched_in"] = session_name
    base["target_agent"] = target_agent
    if decision.get("fidelity"):
        base["fidelity"] = decision["fidelity"]

    try:
        r = subprocess.run(wsl_argv, capture_output=True, text=True, timeout=300,
                           encoding="utf-8", errors="replace")
        base["exit_code"] = r.returncode
        base["stdout_tail"] = (r.stdout or "")[-400:]
    except subprocess.TimeoutExpired:
        base["outcome"] = "blocked"
        base["reason"] = "the resume command timed out; progress is preserved"
        log(base)
        lease.release(self_agent)
        return 3

    # The caveat that matters: exit 0 is not evidence of resumption. Both
    # `codex queue --resume` and `tmux new-session -d` exit successfully without
    # proving a model is doing anything, so the check below looks for a live
    # session instead of trusting the return code.
    base["exit_code_caveat"] = quota_relay.RESUME_EXIT_CODE_IS_NOT_EVIDENCE
    time.sleep(8)  # give the client a moment to come up before judging it
    running = agent_is_running(target_agent)
    base["agent_running_after"] = running
    base["outcome"] = "acted" if running else "unproven"
    if not running:
        base["reason"] = ("the command exited but no live session is visible, so "
                          "resumption is NOT established; progress is preserved "
                          "and the lease released for a retry")
        log(base)
        lease.release(self_agent)
        return 3

    state["resumes_done"] = state.get("resumes_done", 0) + 1
    state["actions_this_window"] = state.get("actions_this_window", 0) + 1
    state["last_action"] = base["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    write_state(state)
    log(base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
