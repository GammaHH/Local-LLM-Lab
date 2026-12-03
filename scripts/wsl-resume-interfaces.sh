#!/bin/bash
# Confirm the official resume interfaces exist, and with which flags.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1

echo "=== codex queue --help ==="
codex queue --help 2>&1 | head -30
echo
echo "=== codex resume (top-level) ==="
codex --help 2>&1 | grep -iE 'resume|queue|thread' | head -12
echo
echo "=== claude: continue / resume flags ==="
claude --help 2>&1 | grep -iE '^\s*-(c|r)\b|--continue|--resume|--session' | head -12
