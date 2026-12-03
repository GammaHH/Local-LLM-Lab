#!/bin/bash
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
echo "=== codex through the managed launcher ==="
timeout 90 codex --version 2>&1 | head -3; echo "  exit=$?"
echo
echo "=== codex via the preserved original ==="
timeout 90 "$B/codex.session-handoff-original" --version 2>&1 | head -3; echo "  exit=$?"
echo
echo "=== launcher head ==="
head -8 "$B/codex" | sed 's/^/  /'
echo
echo "=== doctor again (was version=unknown a transient probe timeout?) ==="
timeout 60 python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" doctor --human 2>&1 | sed -n '1,4p'
