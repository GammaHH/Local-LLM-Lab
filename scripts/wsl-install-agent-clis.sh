#!/bin/bash
# Install Linux-native Claude Code and Codex CLIs into the nvm prefix.
#
# No sudo: nvm's prefix is inside $HOME, so a global npm install writes only
# there. The Windows CLIs are left completely alone -- this adds a second,
# independent installation, so the Windows path stays a working fallback and is
# itself the rollback.
#
# ROLLBACK: nvm uninstall, or rm -rf ~/.nvm. Nothing outside $HOME is touched.
set -euo pipefail

export NVM_DIR="$HOME/.nvm"
# shellcheck disable=SC1091
. "$NVM_DIR/nvm.sh"
nvm use default >/dev/null
echo "node $(node --version), npm $(npm --version), prefix $(npm config get prefix)"

for PKG in "@anthropic-ai/claude-code" "@openai/codex"; do
  echo "=== installing $PKG ==="
  npm install -g "$PKG" 2>&1 | tail -3
done

echo
echo "=== installed ==="
for C in claude codex; do
  P=$(command -v "$C" 2>/dev/null || echo MISSING)
  printf '  %-7s %s' "$C" "$P"
  if [ "$P" != "MISSING" ]; then printf '  (%s)' "$("$C" --version 2>&1 | head -1)"; fi
  echo
done
