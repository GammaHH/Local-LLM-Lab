#!/bin/bash
set -uo pipefail
cd /mnt/d/Local-LLM-Lab || exit 1
S="$HOME/.local/share/session-handoff/plugin/server/handoff_mcp.py"
export MCP_COMMAND="[\"python3\", \"$S\"]"
export MCP_LIST_ONLY=1
export MCP_SCHEMAS="handoff_migrate,handoff_create,handoff_validate,handoff_project"
python3 -I scripts/mcp_probe.py 2>&1 | sed -n '4,80p'
