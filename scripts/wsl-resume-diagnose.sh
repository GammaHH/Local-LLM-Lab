#!/bin/bash
# Why did `claude --continue` exit immediately? And can a session be started
# seeded from HANDOFF instead, which is the sanctioned fallback when a native
# session cannot be carried across?
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
cd /mnt/d/Local-LLM-Lab || exit 1

echo "=== what does --continue actually say? ==="
timeout 60 claude --continue --print 'hello' 2>&1 | head -6
echo "  exit=$?"

echo
echo "=== does claude accept a positional prompt (for a seeded session)? ==="
claude --help 2>&1 | sed -n '1,12p'

echo
echo "=== resumable sessions claude knows about in this directory ==="
timeout 40 claude --resume 2>&1 | head -8 || true
