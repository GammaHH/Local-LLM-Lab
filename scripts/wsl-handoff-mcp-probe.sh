#!/bin/bash
# Probe the session-handoff MCP server's tool surface from outside any session.
# Costs no model quota: it is the same stdio client used for the bridge.
set -uo pipefail
cd /mnt/d/Local-LLM-Lab || exit 1
S="$HOME/.local/share/session-handoff/plugin/server/handoff_mcp.py"
[ -f "$S" ] || { echo "BLOCKED: $S - not found"; exit 1; }
export MCP_COMMAND="[\"python3\", \"$S\"]"
export MCP_LIST_ONLY=1
python3 -I scripts/mcp_probe.py 2>&1 | head -30
