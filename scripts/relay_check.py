"""Read the live quota and print the relay decision. Decides; never executes.

Glue only: it shells out to scripts/mcp_probe.py for the measurement (which
reuses Agent Bridge's own MCP server) and to lab.quota_relay for the decision.
Neither of those is reimplemented here.

Exit codes let a supervisor branch without parsing prose:
  0 continue   1 checkpoint   2 relay   3 hold   4 could not measure
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import quota_relay  # noqa: E402

ACTIONS = {"continue": 0, "checkpoint": 1, "relay": 2, "hold": 3}


def main():
    probe = ROOT / "scripts" / "mcp_probe.py"
    env = dict(os.environ)
    if not env.get("BRIDGE_PLUGIN_ROOT"):
        print("BLOCKED: BRIDGE_PLUGIN_ROOT is unset - cannot locate the bridge server")
        return 4

    try:
        r = subprocess.run([sys.executable, "-I", str(probe)], capture_output=True,
                           text=True, timeout=240, env=env, encoding="utf-8",
                           errors="replace")
    except subprocess.TimeoutExpired:
        print("BLOCKED: mcp_probe.py - timed out reading the quota")
        return 4

    usage = quota_relay.parse_usage(r.stdout)
    if not usage:
        print("BLOCKED: usage_limits - no agent percentages could be parsed")
        print((r.stdout or "").strip()[-400:] or "(no output)")
        return 4

    self_agent = env.get("RELAY_SELF_AGENT", "claude")
    relays = int(env.get("RELAY_COUNT_THIS_WINDOW", "0"))
    action, why, successor = quota_relay.decide(usage, self_agent, relays)

    print("quota: " + ", ".join(f"{n}={p}%" for n, p in sorted(usage.items())))
    print(f"action: {action}")
    print(f"reason: {why}")
    if successor:
        print(f"successor: {successor}")
    return ACTIONS[action]


sys.exit(main())
