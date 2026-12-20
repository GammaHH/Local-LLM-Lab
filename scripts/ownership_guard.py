"""UserPromptSubmit guard: a session that does not own the project may not write.

Claude Code runs this before every prompt in this project. It enforces the
project lease at SESSION level, which the watcher alone cannot: a Desktop session
that was handed over keeps its process and wakes the moment a person types, and
nothing else stands between that prompt and a second writer.

  * lease free or stale        -> allow, and claim it for this session (and drop a
                                  release marker that named this session)
  * lease held by this session -> allow, heartbeat
  * lease held by another
    session or agent           -> BLOCK, say who holds it
  * lease held with no session
    (a relay-launched successor not yet bound) -> adopted only by the relay's own
                                  seeded prompt; any other prompt is BLOCKED

An error inside the guard allows the prompt (the launcher does too): a broken
guard must never lock a person out of their own project. The watcher's own
checks are unchanged and remain the primary protection.

Standard library only; `decide` is pure and tested.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import ownership  # noqa: E402

LEASE = ROOT / ".claude" / "repo-owner.json"
MARKER = ROOT / ".claude" / "relay-release.json"
RELAY_PREFIX = "Quota relay:"


def decide(payload, record, now, ttl=ownership.DEFAULT_TTL):
    """-> (action, reason); action is "claim", "heartbeat", "adopt" or "block"."""
    session = (payload or {}).get("session_id")
    prompt = (payload or {}).get("prompt") or ""
    if not session:
        return "block", "this prompt names no session, so ownership cannot be checked"
    live = bool(record) and now - float(record.get("heartbeat", 0)) <= ttl
    if not live:
        return "claim", "the project lease is free"
    holder = (record.get("agent"), record.get("session"))
    if holder == ("claude", session):
        return "heartbeat", "this session holds the lease"
    if record.get("agent") == "claude" and record.get("session") is None:
        if prompt.startswith(RELAY_PREFIX):
            return "adopt", "the relay's successor binds its own session"
        return "block", ("a relay-launched Claude holds the lease and has not bound a "
                         "session yet; this prompt is not the relay's seeded one")
    who = f"{record.get('agent')} session {str(record.get('session'))[:8]}"
    return "block", (f"{who} holds the write lease on this project (last heartbeat "
                     f"{int(now - float(record.get('heartbeat', 0)))}s ago). A second "
                     "writer is not started. Wait for it to finish, or have it run "
                     "scripts/relay_release.py; this session stays read-only until then.")


def apply(action, session, lease, marker_path=MARKER):
    if action in ("claim", "adopt", "heartbeat"):
        lease.acquire("claude", str(ROOT), session=session)
    if action == "claim":
        try:
            held = json.loads(Path(marker_path).read_text(encoding="utf-8"))
            if held.get("session") == session:
                os.remove(marker_path)       # woken after a release: no longer released
        except (OSError, ValueError, AttributeError):
            pass


def main():
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    out = {}
    try:
        lease = ownership.Lease(LEASE)
        action, reason = decide(payload, lease.read(), time.time())
        if action == "block":
            out = {"decision": "block", "reason": f"Ownership guard: {reason}"}
        else:
            apply(action, payload.get("session_id"), lease)
    except ownership.LeaseHeld as exc:
        out = {"decision": "block",
               "reason": f"Ownership guard: {exc} took the lease first."}
    except Exception as exc:  # noqa: BLE001 - a broken guard must not lock anyone out
        sys.stderr.write(f"ownership guard: {exc}\n")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
