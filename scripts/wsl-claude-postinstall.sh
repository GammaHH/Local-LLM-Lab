#!/bin/bash
# Run the postinstall the launcher's own error message asks for: the
# platform-native optional dependency was not fetched during npm install.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh"; nvm use default >/dev/null

ROOT="$(npm root -g)/@anthropic-ai/claude-code"
echo "package root: $ROOT"
ls -1 "$ROOT" 2>/dev/null | head -8

echo
echo "=== running install.cjs ==="
node "$ROOT/install.cjs" 2>&1 | tail -8

echo
echo "=== result ==="
echo "claude: $(command -v claude)"
claude --version 2>&1 | head -2
