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
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import ownership, quota_relay, session_liveness  # noqa: E402

STATE = ROOT / ".claude" / "relay-watch-state.json"
EVIDENCE = ROOT / "reports" / "relay-watch-evidence.jsonl"
LEASE = ROOT / ".claude" / "repo-owner.json"
MAX_ACTIONS_PER_WINDOW = 1

# Written by the RESUMED agent, not by this watcher, and that is the whole
# point. A live tmux session proves a client started; it does not prove a model
# read the handoff and picked the work up. The seeded message asks the successor
# to append one line here as its first act, so continuation is evidenced by
# something only the successor could have produced.
RECEIPT = ROOT / "reports" / "relay-continuation-receipt.jsonl"
KNOWN_AGENTS = ("claude", "codex")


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


# Monitoring must not look like development. The bridge's usage_limits runs a
# `claude /usage` child in ITS working directory, and Claude Code records every
# such run as a transcript under that directory's project folder. Run from the
# project root, each quota read wrote a fresh transcript into this project's own
# folder, and native_writers() then took it for a live developer (controlled
# probe, reports/relay-selfliveness-*). So the probe runs from a neutral
# directory outside the repository, and a transcript still appearing in the
# project folder during a probe is treated as a failure of that isolation,
# never as something to filter by size, keyword or age.
PROBE_CWD = Path(tempfile.gettempdir()) / "llmlab-relay-quota-probe"
SOURCE_AGENTS = ("claude", "codex", "opencode", "antigravity", "muse")


def project_transcript_dir(root=ROOT, home=None):
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(root))
    return Path(home or Path.home()) / ".claude" / "projects" / slug


def transcript_names(root=ROOT, home=None):
    d = project_transcript_dir(root, home)
    try:
        return {p.name for p in d.glob("*.jsonl")}
    except OSError:
        return set()


def bridge_call(tool, timeout=240):
    """Run one bridge tool through the MCP probe from the neutral directory."""
    probe = ROOT / "scripts" / "mcp_probe.py"
    env = dict(os.environ)
    if not env.get("BRIDGE_PLUGIN_ROOT"):
        return (None, "BRIDGE_PLUGIN_ROOT is unset")
    env["MCP_TOOL"] = tool
    env["MCP_MAX_CHARS"] = "60000"  # a cut-off peer list would hide a real session
    PROBE_CWD.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([sys.executable, "-I", str(probe)], capture_output=True,
                           text=True, timeout=timeout, env=env, encoding="utf-8",
                           errors="replace", cwd=str(PROBE_CWD))
    except subprocess.TimeoutExpired:
        return (None, f"the {tool} probe timed out")
    if "VERDICT=PASS" not in (r.stdout or ""):
        return (None, f"the {tool} probe did not report PASS")
    return (r.stdout, None)


def read_quota():
    """Live quota through the bridge's own MCP server. (text, read_at, problem)."""
    before = transcript_names()
    text, problem = bridge_call("usage_limits")
    leaked = sorted(transcript_names() - before)
    if leaked:
        return (None, None, f"the quota probe wrote {len(leaked)} transcript(s) into "
                "the project's own folder; monitoring is not isolated, so it cannot "
                "be told apart from a developer")
    if problem:
        return (None, None, problem)
    return (text, time.time(), None)


PEER_LINE = re.compile(r"^- (?P<name>\S+) \((?P<agent>[a-z]+), (?P<meta>.*?)\) "
                       r"cwd=(?P<cwd>.*?)(?: session=(?P<session>\S+))?\s*$")


def parse_peers(text):
    """Peers as {name, agent, state, cwd}; state is busy, idle or unknown."""
    peers = []
    for line in (text or "").splitlines():
        m = PEER_LINE.match(line.strip())
        if not m:
            continue
        meta = m.group("meta")
        state = ("busy" if ", busy," in f", {meta}," else
                 "idle" if ", idle," in f", {meta}," else "unknown")
        peers.append({"name": m.group("name"), "agent": m.group("agent"),
                      "state": state, "cwd": m.group("cwd"),
                      "session": m.group("session")})
    return peers


def peer_writers(text, root):
    """Registered bridge peers whose working directory is this project.

    Any state counts, including idle and unknown: an agent waiting for input or
    for an approval is still a session that will write when answered. A peer can
    only add protection; the transcript and lease checks stay as they are.
    """
    wanted = os.path.normcase(str(root)).rstrip("\\/")
    found = {}
    for peer in parse_peers(text):
        cwd = os.path.normcase(peer["cwd"]).rstrip("\\/")
        if peer["agent"] in SOURCE_AGENTS and (cwd == wanted or cwd.startswith(wanted + os.sep)):
            found.setdefault(peer["agent"], []).append(f"{peer['name']}:{peer['state']}")
    return found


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


def writers_in(workspace):
    """Agents with a live process under `workspace`, tmux or not. None = unknown."""
    script = ("for p in $(pgrep -f 'claude|codex'); do printf '%s\\t%s\\n' "
              "\"$(readlink /proc/$p/cwd)\" \"$(tr '\\0' ' ' < /proc/$p/cmdline)\"; done")
    try:
        r = subprocess.run(wsl_argv(script), capture_output=True, text=True,
                           timeout=60, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    found = set()
    for line in (r.stdout or "").splitlines():
        cwd, _, cmdline = line.partition("\t")
        agent = quota_relay.writer_agent(cmdline)
        if agent and (cwd == workspace or cwd.startswith(workspace + "/")):
            found.add(agent)
    return found


def read_marker(path=None):
    try:
        with open(path or (ROOT / ".claude" / "relay-release.json"), encoding="utf-8") as fh:
            record = json.load(fh)
        return record if isinstance(record, dict) else None
    except (OSError, ValueError):
        return None


def bridge_pid(session, home=None):
    """PID the bridge recorded for a session, or None."""
    try:
        path = Path(home or Path.home()) / ".agent-bridge" / "sessions" / f"{session}.json"
        pid = json.loads(path.read_text(encoding="utf-8")).get("pid")
        return int(pid)
    except (OSError, ValueError, TypeError):
        return None


def pid_alive(pid):
    """True / False, or None when it cannot be determined."""
    if pid is None:
        return None
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
                           capture_output=True, text=True, timeout=30,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return f'"{pid}"' in (r.stdout or "")


def peer_liveness(text, root, marker, now, home=None, alive=None):
    """Classify every project peer. -> (live {agent: [labels]}, free {session}, rows).

    Only a peer whose state is "released" or "stale" (lab.session_liveness) is
    set free; anything unclear stays live.
    """
    alive = alive or (lambda session: pid_alive(bridge_pid(session, home)))
    wanted = os.path.normcase(str(root)).rstrip("\\/")
    live, free, rows = {}, set(), []
    for peer in parse_peers(text):
        cwd = os.path.normcase(peer["cwd"]).rstrip("\\/")
        if peer["agent"] not in SOURCE_AGENTS or not (
                cwd == wanted or cwd.startswith(wanted + os.sep)):
            continue
        mtime = None
        if peer["agent"] == "claude" and peer["session"]:
            try:
                mtime = project_transcript_dir(root, home).joinpath(
                    f"{peer['session']}.jsonl").stat().st_mtime
            except OSError:
                mtime = None
        state, why = session_liveness.classify(
            peer, marker, mtime, alive(peer["session"]) if peer["session"] else None, now)
        rows.append({"peer": peer["name"], "state": peer["state"], "verdict": state,
                     "why": why})
        if state == "live":
            live.setdefault(peer["agent"], []).append(f"{peer['name']}:{peer['state']}")
        else:
            free.add(peer["session"])
    return live, free, rows


UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def parse_claude_processes(rows):
    """Claude CLI processes from (pid, name, command line) rows.

    The CLI names the session it runs on its command line (`--resume <id>`), so
    a session can be matched to a process exactly. A CLI that does not (a fresh
    terminal session, `--continue`) or that forks to a NEW session id
    (`--fork-session`) is returned with session None: it may be any session, and
    is never used to prove that a session has no process.
    """
    out = []
    for pid, name, cmd in rows:
        cmd = cmd or ""
        low = cmd.lower()
        if "--type=" in low:          # Electron helper processes of the desktop app
            continue
        is_cli = ((name or "").lower() in ("claude.exe", "claude")
                  and "\\app\\claude.exe" not in low) \
            or re.search(r"@anthropic-ai[\\/]claude-code", low) is not None
        if not is_cli:
            continue
        m = re.search(r"--(?:resume|session-id)[ =]\"?(" + UUID + ")", cmd)
        forked = "--fork-session" in low
        out.append({"pid": pid, "session": (m.group(1).lower() if m and not forked else None)})
    return out


def claude_processes():
    """Running Claude CLI processes, or None if the table could not be read."""
    script = ("Get-CimInstance Win32_Process | ForEach-Object { "
              "\"$($_.ProcessId)`t$($_.Name)`t$($_.CommandLine)\" }")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script],
                           capture_output=True, text=True, timeout=90,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0 or not (r.stdout or "").strip():
        return None
    rows = []
    for line in r.stdout.splitlines():
        pid, _, rest = line.partition("\t")
        name, _, cmd = rest.partition("\t")
        if pid.strip().isdigit():
            rows.append((int(pid), name, cmd))
    return parse_claude_processes(rows)


def project_liveness(text, root, procs, marker, now, home=None):
    """Who could still write to this project? -> (live, free, rows, sources).

    Claude sessions are judged one by one, by SESSION id, from three independent
    observations: the process table (does a CLI carry this session?), the bridge
    peer (busy/idle/unknown) and the release marker. A peer that vanishes does
    not undo a release. Anything unobservable stays live.
    """
    tdir = project_transcript_dir(root, home)
    peers = [p for p in parse_peers(text) if peer_in_project(p, root)]
    by_session = {p["session"]: p for p in peers if p["session"]}
    unattributed = [p for p in (procs or []) if p["session"] is None]
    carried = {p["session"] for p in (procs or []) if p["session"]}
    recent, mtimes = set(), {}
    try:
        for path in tdir.glob("*.jsonl"):
            mtimes[path.stem] = path.stat().st_mtime
            if now - mtimes[path.stem] < ownership.DEFAULT_TTL:
                recent.add(path.stem)
    except OSError:
        pass
    # A CLI's session belongs to this project if its transcript is here, or is
    # not found in any other project's folder (a brand-new session).
    elsewhere = set()
    try:
        for other in tdir.parent.iterdir():
            if other != tdir:
                elsewhere.update(q.stem for q in other.glob("*.jsonl"))
    except OSError:
        elsewhere = set()
    carried = {sid for sid in carried if sid in mtimes or sid not in elsewhere}
    universe = recent | carried | set(by_session)
    live, free, rows = {}, set(), []
    for sid in sorted(universe):
        if procs is None or unattributed:
            process = "live" if sid in carried else "unknown"
        else:
            process = "live" if sid in carried else "none"
        verdict, why = session_liveness.classify_session(
            sid, "claude", marker, mtimes.get(sid), process, by_session.get(sid), now)
        rows.append({"session": sid, "process": process,
                     "peer": (by_session.get(sid) or {}).get("state"),
                     "recent_transcript": sid in recent, "verdict": verdict, "why": why})
        if verdict == "live":
            live.setdefault("claude", []).append(f"{sid[:8]}:{process}")
        else:
            free.add(sid)
    for peer in peers:                      # peers the session logic does not cover
        if peer["agent"] == "claude" and peer["session"]:
            continue
        verdict, why = session_liveness.classify(
            peer, marker, None, None, now)
        rows.append({"peer": peer["name"], "state": peer["state"],
                     "verdict": verdict, "why": why})
        if verdict == "live":
            live.setdefault(peer["agent"], []).append(f"{peer['name']}:{peer['state']}")
    sources = {
        "process": {"read": procs is not None,
                    "claude_cli": [p["pid"] for p in (procs or [])],
                    "unattributable": [p["pid"] for p in unattributed]},
        "transcript": {"recent": sorted(s[:8] for s in recent)},
        "peer": [f"{p['name']}:{p['state']}" for p in peers],
        "release_marker": ({"session": marker.get("session"), "age_s": int(now - marker["released_at"])}
                           if isinstance(marker, dict) and isinstance(marker.get("released_at"), (int, float))
                           else None),
    }
    return live, free, rows, sources


def peer_in_project(peer, root):
    wanted = os.path.normcase(str(root)).rstrip("\\/")
    cwd = os.path.normcase(peer["cwd"]).rstrip("\\/")
    return peer["agent"] in SOURCE_AGENTS and (cwd == wanted or cwd.startswith(wanted + os.sep))


def native_writers(root, home=None, within=ownership.DEFAULT_TTL, exempt=(), skip_claude=False):
    """Windows-native sessions on this project that wrote recently.

    Nothing heartbeats the lease for an interactive Windows session, but each
    one keeps appending to its own transcript. Claude's folder names the
    project; Codex records its cwd on the first line. Only that is read.
    """
    home = Path(home or Path.home())
    recent = lambda p: time.time() - p.stat().st_mtime < within
    found = set()
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(root))
    if not skip_claude and any(recent(p) for p in (home / ".claude" / "projects" / slug).glob("*.jsonl")
                               if p.stem not in exempt):
        found.add("claude")
    wanted = os.path.normcase(str(root))
    for path in (home / ".codex" / "sessions").rglob("rollout-*.jsonl"):
        try:
            if not recent(path):
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                first = json.loads(fh.readline())
            cwd = (first.get("payload") or first).get("cwd") or ""
        except (OSError, ValueError, AttributeError):
            continue
        if os.path.normcase(cwd).startswith(wanted):
            found.add("codex")
    return found


def paid_credentials():
    """Names of API-key variables that would bill instead of using the plan."""
    script = ("for v in ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN OPENAI_API_KEY; "
              "do [ -n \"${!v+x}\" ] && echo $v; done; true")
    r = subprocess.run(wsl_argv(NVM_PREFIX + script), capture_output=True,
                       text=True, timeout=60)
    return (r.stdout or "").split()


def last_receipt():
    try:
        with open(RECEIPT, encoding="utf-8") as fh:
            lines = [line for line in fh if line.strip()]
        record = json.loads(lines[-1])
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError, IndexError):
        return {}


def running_agents(names):
    """Which of these agents currently has a live session? (dict, unsure)

    Project-level, not per-agent: if ANY agent is working in this repository,
    nothing may be started, whoever it is. A per-agent check would have let a
    handover start Codex while Claude was still writing.

    `unsure` lists agents whose liveness could not be determined. An inability
    to check counts as "might be running", because a false "no" starts a second
    writer.
    """
    live, unsure = {}, []
    for name in names:
        try:
            r = subprocess.run(
                ["wsl.exe", "-d", os.environ.get("WSL_DISTRO", "Ubuntu-24.04"),
                 "--", "tmux", "has-session", "-t", f"llmlab-{name}"],
                capture_output=True, text=True, timeout=60)
            live[name] = (r.returncode == 0)
        except (OSError, subprocess.TimeoutExpired):
            live[name] = True
            unsure.append(name)
    return (live, unsure)


def pane_tail(agent, lines=40):
    """What the agent's session is actually showing, for the evidence record."""
    try:
        r = subprocess.run(
            ["wsl.exe", "-d", os.environ.get("WSL_DISTRO", "Ubuntu-24.04"), "--",
             "tmux", "capture-pane", "-p", "-t", f"llmlab-{agent}"],
            capture_output=True, text=True, timeout=60, encoding="utf-8",
            errors="replace")
        if r.returncode != 0:
            return None
        return "\n".join((r.stdout or "").strip().splitlines()[-lines:])
    except (OSError, subprocess.TimeoutExpired):
        return None


def receipt_count():
    try:
        with open(RECEIPT, encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())
    except (FileNotFoundError, OSError):
        return 0


def wsl_argv(script):
    """Run a bash script in the distro with no intermediate shell.

    `wsl.exe -- cmd` hands the line to the distro's default shell first, which
    expanded $HOME and $NVM_DIR to nothing before bash ever saw them. nvm was
    then never sourced, `codex` resolved to the Windows npm shim, which died
    with "node: not found" while tmux still exited 0. `-e` execs directly.
    """
    return ["wsl.exe", "-d", os.environ.get("WSL_DISTRO", "Ubuntu-24.04"),
            "-e", "bash", "-lc", script]


NVM_PREFIX = ('export NVM_DIR="$HOME/.nvm"; '
              '. "$NVM_DIR/nvm.sh" >/dev/null 2>&1; ')


def launch_script(argv, workspace, session_name):
    """The tmux command that starts the successor."""
    # nvm is sourced INSIDE the tmux command: a new session gets the tmux
    # server's environment, not the calling client's.
    inner = NVM_PREFIX + "exec " + " ".join(shlex.quote(a) for a in argv)
    return (f"tmux new-session -d -s {session_name} -c {shlex.quote(workspace)} "
            + shlex.quote(f"bash -lc {shlex.quote(inner)}"))


def cli_problem(name):
    """None when `name` resolves to a runnable Linux CLI, else why not."""
    probe = NVM_PREFIX + f"command -v {shlex.quote(name)} && {shlex.quote(name)} --version"
    try:
        r = subprocess.run(wsl_argv(probe), capture_output=True, text=True,
                           timeout=120, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"could not probe {name} in WSL: {exc}"
    lines = (r.stdout or "").split()
    if r.returncode != 0 or not lines:
        return f"{name} does not run inside WSL: {(r.stderr or '').strip()[-200:]}"
    if lines[0].startswith("/mnt/"):
        return f"{name} resolves to a Windows shim ({lines[0]}), not a Linux CLI"
    return version_problem(name, lines)


def version_problem(name, words):
    """None when the reported version is one that passed acceptance, else why not.

    `words` is the CLI's `--version` output split on whitespace. A missing or
    unreadable allow-list refuses everything: no list means nothing is accepted.
    """
    try:
        accepted = json.loads((ROOT / "configs" / "relay-accepted-versions.json")
                              .read_text(encoding="utf-8")).get(name) or []
    except (OSError, ValueError) as exc:
        return f"version drift check unavailable for {name}: {exc}"
    found = [w for w in words[1:] if re.fullmatch(r"\d+\.\d+\.\d+\S*", w)]
    if not found or found[0] not in accepted:
        return (f"{name} version {found[0] if found else 'unknown'} has not passed relay "
                f"acceptance (accepted: {', '.join(accepted) or 'none'}); refusing to launch")
    return None


def count_failure(state):
    quota_relay.record_launch_failure(state, time.time())
    write_state(state)


def continuation_message(task):
    """The seeded instruction, including how the successor proves it continued.

    Exit code 0 is not evidence and a live session is not evidence. This asks
    for an artifact the successor alone can write.
    """
    return (
        "Quota relay: the previous agent stopped before finishing this work. "
        "Read HANDOFF.md in this repository for the checkpoint, then continue "
        f"the registered task: {task}\n"
        "First, as proof of continuation, append one JSON line to "
        "reports/relay-continuation-receipt.jsonl containing the keys agent, "
        "ts, task_understood (one sentence in your own words) and next_step; "
        "add task_complete: true only if the task is finished and checked. "
        "Write that line with your file editing tool, without running any "
        "command; \"unknown\" is an acceptable ts. Nobody is present to approve "
        "a prompt. "
        "Do not start a new development cycle and do not begin optimizer-driven "
        "model training; both need separate authorization.")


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


def verify_pending(state):
    """Second phase of acceptance: did the agent we started actually continue?

    Phase one, at launch, can only show that a session came up. Continuation
    takes time, so it is judged on the NEXT scheduled tick against two
    independent signals: a receipt line the successor wrote itself, and the
    session still being alive. Returns a record, or None when nothing is
    pending.
    """
    pending = state.get("pending_verification")
    if not pending:
        return None

    agent = pending.get("agent", "claude")
    live, unsure = running_agents([agent])
    grew = receipt_count() > pending.get("receipt_count_before", 0)
    tail = pane_tail(agent)

    record = {"outcome": "verification",
              "target_agent": agent,
              "launched_at": pending.get("launched_at"),
              "receipt_before": pending.get("receipt_count_before", 0),
              "receipt_now": receipt_count(),
              "receipt_written": grew,
              "session_still_live": live.get(agent),
              "liveness_uncertain": bool(unsure),
              "pane_tail": tail}

    if grew:
        record["continuation_confirmed"] = True
        record["reason"] = (f"{agent} wrote a continuation receipt; the task was "
                            "actually picked up, which neither exit code 0 nor a "
                            "live tmux session would have shown")
    elif live.get(agent):
        # Uncertain liveness lands here too, and deliberately: `live` is already
        # True when the check failed. Reading an unreachable check as "it died"
        # would release the lease while an agent might still be writing, which
        # is the one mistake single-writer exists to prevent.
        record["continuation_confirmed"] = False
        record["reason"] = (
            f"{agent}'s session is alive but no receipt has been written yet; "
            "continuation is NOT yet established, so this stays pending rather "
            "than counting as a pass"
            + (" (liveness could not be confirmed, which counts as alive)"
               if unsure else ""))
    else:
        record["continuation_confirmed"] = False
        record["reason"] = (f"{agent} is no longer running and wrote no receipt: "
                            "the launch did not result in continued work. "
                            "Progress is preserved; the lease is released so a "
                            "later tick can try again.")
    return record


def main():
    state = read_state()

    # 0. Judge any launch we already made, BEFORE deciding anything new. A pass
    #    here is the real end-to-end acceptance; everything else is a rehearsal.
    verdict = verify_pending(state)
    if verdict is not None:
        log(verdict)
        if verdict["session_still_live"]:
            try:
                held = ownership.Lease(LEASE).read() or {}
                ownership.Lease(LEASE).renew(
                    verdict["target_agent"],
                    state.get("workspace", str(ROOT)), state.get("branch"),
                    session=held.get("session"))
            except Exception:  # noqa: BLE001 - tmux still guards the session
                pass
        if verdict["continuation_confirmed"]:
            receipt = last_receipt()
            if receipt.get("task_complete") is True:
                state["task_complete"] = True
            state["continuation_verified"] = verdict["ts"]
            state.pop("pending_verification", None)
            state.pop("launch_failures", None)
            state.pop("retry_not_before", None)
            write_state(state)
            return 0
        if verdict["session_still_live"]:
            return 0  # still working on it; leave the pending record in place
        # Dead with nothing to show: clear the lease and let a later tick retry.
        state.pop("pending_verification", None)
        count_failure(state)
        try:
            ownership.Lease(LEASE).release(verdict["target_agent"])
        except Exception:  # noqa: BLE001 - the lease is advisory; never fatal
            pass
        return 3

    # 2. Finished work is never restarted.
    if state.get("task_complete"):
        log({"outcome": "skip", "reason": "the task is recorded complete; "
             "finished work is never restarted"})
        return 0

    if not state.get("task"):
        log({"outcome": "skip", "reason": "no task is registered for resumption; "
             "nothing to do"})
        return 0

    allowed, why = quota_relay.retry_gate(state, time.time())
    if not allowed:
        log({"outcome": "skip", "reason": why})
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

    short_pct = {k: v["short"] for k, v in windows.items() if v.get("short") is not None}
    if quota_relay.roll_window(state, short_pct, time.time()):
        write_state(state)
    if state.get("actions_this_window", 0) >= MAX_ACTIONS_PER_WINDOW:
        log({"outcome": "skip", "reason": f"already acted "
             f"{state['actions_this_window']} time(s) in this quota window; "
             "waiting for the window to roll over"})
        return 0

    # 3. Right repository, right branch.
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    expected_branch = state.get("branch")
    workdir_ok = (expected_branch is None or branch == expected_branch)

    # 9. Never disturb a working agent -- and the check is project-level, over
    #    every known agent, not just this one. Liveness is established here and
    #    passed into the decision, because "stopped with unfinished work" and
    #    "running at 83%" call for opposite actions and the percentage alone
    #    cannot tell them apart. That conflation is what produced two
    #    do-nothing `checkpoint` records at 02:21 and 02:41 while nothing at all
    #    was running and Codex had room.
    candidates = sorted(set(KNOWN_AGENTS) | set(usage) | {self_agent})
    live, unsure = running_agents(candidates)
    writers = writers_in(state.get("workspace", "/mnt/d/Local-LLM-Lab"))
    if writers is None:
        unsure = sorted(set(unsure) | set(candidates))
        live = {name: True for name in candidates}
    else:
        for name in writers:
            live[name] = True
    # Bridge peers: a registered session whose cwd is this project. A peer is
    # set free only by lab.session_liveness (an explicit release from that same
    # session, or a verified-gone process); idle alone never frees it.
    peers_text, peers_problem = bridge_call("peers", timeout=120)
    if not peers_text:
        log({"outcome": "blocked", "reason": f"BLOCKED: bridge peers - {peers_problem}; "
             "session liveness cannot be established, so nothing is started"})
        return 4
    tmux_live = sorted(n for n, v in live.items() if v)
    now_t = time.time()
    marker = read_marker()
    procs = claude_processes()
    peer_found, freed, peer_rows, sources = project_liveness(
        peers_text, ROOT, procs, marker, now_t)
    for name in native_writers(ROOT, skip_claude=True):
        live[name] = True
    for name in peer_found:
        live[name] = True
    lease_rec = ownership.Lease(LEASE).read()
    sources["tmux"] = {"live": tmux_live,
                       "wsl_processes_read": writers is not None,
                       "unsure": list(unsure)}
    sources["lease"] = ({"agent": lease_rec.get("agent"), "session": lease_rec.get("session"),
                         "age_s": int(now_t - float(lease_rec.get("heartbeat", 0)))}
                        if lease_rec else None)
    busy = [name for name, alive in live.items() if alive]
    if busy:
        log({"outcome": "skip",
             "reason": f"{', '.join(busy)} already has a live session in this "
                       "project; a running agent is never resumed and a second "
                       "writer is never started"
                       + (f" (liveness uncertain for {', '.join(unsure)}, which "
                          "counts as running)" if unsure else ""),
             "quota": usage, "live": live, "peers": peer_found,
             "peer_rows": peer_rows, "freed": sorted(freed),
             "liveness_sources": sources, "peers_problem": peers_problem})
        return 0

    # 4. Project-level single writer.
    #
    # A LIVE lease stops everything, whoever holds it. The tmux check above
    # only sees sessions inside WSL, so a Claude or Codex session running
    # natively on Windows -- the documented fallback, and the session that was
    # editing this repository while the 02:21 records were being written -- is
    # invisible to it. The lease is the mechanism that covers that, and the
    # distinguishing fact is its freshness: a heartbeat within the TTL means
    # somebody is actively writing, and a stale one means they stopped.
    lease = ownership.Lease(LEASE)
    holder = lease.holder()
    record = lease.read()
    if record and not lease.is_stale(record):
        log({"outcome": "skip",
             "reason": f"{record.get('agent')} holds a live lease on this "
                       f"project (last heartbeat {int(lease.age(record))}s ago, "
                       f"TTL {lease.ttl}s); single writer is project-level, so "
                       "nothing is started while it is held",
             "quota": usage, "live": live, "lease": record})
        return 0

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
        # Reaching here means no agent is live, so the decision is made for a
        # STOPPED agent: checkpoint and continue are not available outcomes.
        self_running=False,
        resume_message=continuation_message(state.get("task", "(none recorded)")))

    ceiling = resume_ceiling()
    base = {"quota": usage,
            "resume_ceiling": ceiling,
            "ceiling_overridden": ceiling != quota_relay.RESUME_MAX_PCT,
            "self_running": False,
            "live": live,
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

    # The lease belongs to whoever will actually write, which on a handover is
    # the successor, not this agent. Taking it as `self_agent` would have left
    # Claude recorded as owner while Codex did the work -- a single-writer
    # record that named the wrong writer.
    target_agent = decision.get("agent", self_agent)
    try:
        lease.acquire(target_agent, str(ROOT), branch=branch,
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
    session_name = f"llmlab-{target_agent}"
    base["target_agent"] = target_agent
    keys = paid_credentials()
    problem = (f"{', '.join(keys)} is set; refusing to start a billed session"
               if keys else cli_problem(argv[0]))
    if argv[0] == "claude":
        # File edits inside the workspace only; every other prompt still applies.
        argv[1:1] = ["--permission-mode", "acceptEdits"]
    if problem:
        count_failure(state)
        base["outcome"] = "blocked"
        base["reason"] = f"BLOCKED: {argv[0]} - {problem}"
        log(base)
        lease.release(target_agent)
        return 3
    base["command"] = " ".join(argv)
    command = wsl_argv(launch_script(argv, workspace, session_name))
    base["launched_in"] = session_name
    receipts_before = receipt_count()
    base["receipt_count_before"] = receipts_before
    if decision.get("fidelity"):
        base["fidelity"] = decision["fidelity"]

    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=300,
                           encoding="utf-8", errors="replace")
        base["exit_code"] = r.returncode
        base["stdout_tail"] = (r.stdout or "")[-400:]
    except subprocess.TimeoutExpired:
        base["outcome"] = "blocked"
        base["reason"] = "the resume command timed out; progress is preserved"
        count_failure(state)
        log(base)
        lease.release(target_agent)
        return 3

    # The caveat that matters: exit 0 is not evidence of resumption. Both
    # `codex queue --resume` and `tmux new-session -d` exit successfully without
    # proving a model is doing anything, so the check below looks for a live
    # session instead of trusting the return code.
    base["exit_code_caveat"] = quota_relay.RESUME_EXIT_CODE_IS_NOT_EVIDENCE
    time.sleep(8)  # give the client a moment to come up before judging it
    running = agent_is_running(target_agent)
    base["agent_running_after"] = running
    base["pane_tail"] = pane_tail(target_agent)
    if not running:
        base["outcome"] = "unproven"
        base["reason"] = ("the command exited but no live session is visible, so "
                          "resumption is NOT established; progress is preserved "
                          "and the lease released for a retry")
        count_failure(state)
        log(base)
        lease.release(target_agent)
        return 3

    # `acted` means a session came up -- NOT that the work resumed. Continuation
    # is a separate verdict, decided on the next tick against a receipt the
    # agent writes itself, because a started client that read nothing would look
    # identical here.
    base["outcome"] = "acted"
    base["continuation_confirmed"] = None
    base["reason"] = (f"{target_agent}'s session is live. Continuation is NOT "
                      "yet established: that is judged on the next tick from "
                      "the receipt file, since a client can start without "
                      "picking the work up.")
    state["pending_verification"] = {
        "agent": target_agent,
        "receipt_count_before": receipts_before,
        "launched_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    quota_relay.record_action(state, short_pct, time.time(),
                              handover=target_agent != self_agent)
    state["last_action"] = base["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    write_state(state)
    log(base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
