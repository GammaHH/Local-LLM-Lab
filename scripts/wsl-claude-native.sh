#!/bin/bash
# The npm package ships a launcher that fetches a platform-native binary.
# Trigger that fetch and report what happened.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh"; nvm use default >/dev/null

echo "=== launcher help (does it expose an install step?) ==="
claude --help 2>&1 | head -20

echo
echo "=== any native binary cached yet? ==="
for D in "$HOME/.claude/local" "$HOME/.local/share/claude" "$HOME/.cache/claude-code" "$HOME/.claude"; do
  [ -d "$D" ] && echo "  $D: $(ls -1 "$D" 2>/dev/null | head -5 | tr '\n' ' ')"
done
