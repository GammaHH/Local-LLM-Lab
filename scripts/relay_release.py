"""Hand over cleanly: the outgoing session releases its own write ownership.

Run by the agent that is finishing, AFTER HANDOFF.md is written and everything is
committed, then end the turn. It writes `.claude/relay-release.json` naming this
exact session and releases the project lease if this agent holds it. It does not
stop any process and does not touch another session. The watcher honours the
marker only while that session's transcript stays silent (lab/session_liveness).

    python scripts/relay_release.py --agent claude --session <session id>

Standard library only.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import ownership  # noqa: E402

MARKER = ROOT / ".claude" / "relay-release.json"
LEASE = ROOT / ".claude" / "repo-owner.json"


def transcript_for(session, home=None):
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))
    return Path(home or Path.home()) / ".claude" / "projects" / slug / f"{session}.jsonl"


def release(agent, session, now=None, home=None, marker=MARKER, lease_path=LEASE):
    now = time.time() if now is None else now
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session or ""):
        raise SystemExit("BLOCKED: --session - not a session id")
    path = transcript_for(session, home)
    if not path.is_file():
        raise SystemExit(f"BLOCKED: {path} - no transcript for that session; "
                         "nothing can show it went quiet")
    lease = ownership.Lease(lease_path)
    held = lease.read()
    released_lease = False
    if held and held.get("agent") == agent:
        try:
            lease.release(agent, session)      # only this session's own lease
            released_lease = True
        except ownership.LeaseHeld:
            released_lease = False             # another session owns it: not ours to drop
    record = {"agent": agent, "session": session, "released_at": now,
              "workdir": str(ROOT), "lease_released": released_lease}
    marker.parent.mkdir(parents=True, exist_ok=True)
    tmp = marker.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, marker)
    return record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", required=True, choices=("claude", "codex"))
    ap.add_argument("--session", required=True)
    a = ap.parse_args()
    print(json.dumps(release(a.agent, a.session), indent=2))
    print("released: end this turn now; any further turn voids the release.")


if __name__ == "__main__":
    main()
