#!/bin/bash
set -uo pipefail
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh"; nvm use default >/dev/null

echo "=== why optional deps may have been skipped ==="
echo "omit:          $(npm config get omit)"
echo "optional:      $(npm config get optional)"
echo "os/cpu:        $(node -p 'process.platform + \"/\" + process.arch')"
echo "libc:          $(ldd --version 2>&1 | head -1)"

echo
echo "=== is the native package published for this platform? ==="
npm view @anthropic-ai/claude-code-linux-x64 version 2>&1 | tail -2

echo
echo "=== reinstall including optional deps ==="
npm install -g --include=optional @anthropic-ai/claude-code 2>&1 | tail -4

echo
echo "=== result ==="
claude --version 2>&1 | head -2
