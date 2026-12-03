#!/bin/sh
# Install Node into $HOME via nvm. No sudo: apt needs a password, and this
# project does not request or store one.
#
# Version choice: session-handoff accepts >=22.23.4 <23, >=24.22.1 <25, or
# >=26.12.1 <27 -- its floors reject two published certificate-chain canaries.
# The 22.x line is the conservative pick that also satisfies Claude Code and
# Codex.
set -eu

NVM_DIR="$HOME/.nvm"
WANT_MAJOR=22

if [ -s "$NVM_DIR/nvm.sh" ]; then
  echo "nvm already present at $NVM_DIR"
else
  echo "=== installing nvm into $NVM_DIR ==="
  if command -v git >/dev/null 2>&1; then
    git clone --depth 1 https://github.com/nvm-sh/nvm.git "$NVM_DIR" 2>&1 | tail -2
  else
    echo "BLOCKED: git - not available to clone nvm"
    exit 1
  fi
fi

# shellcheck disable=SC1091
. "$NVM_DIR/nvm.sh"
echo "nvm version: $(nvm --version 2>/dev/null || echo UNAVAILABLE)"

echo "=== installing node ${WANT_MAJOR}.x ==="
nvm install "$WANT_MAJOR" 2>&1 | tail -4
nvm alias default "$WANT_MAJOR" 2>&1 | tail -1

echo
echo "=== result ==="
echo "node: $(command -v node) $(node --version 2>/dev/null)"
echo "npm:  $(command -v npm) $(npm --version 2>/dev/null)"

# session-handoff's floor, checked rather than assumed.
node -e 'const [a,b,c]=process.versions.node.split(".").map(Number);
const ok=(a===22&&(b>23||(b===23&&c>=4)))||(a===24&&(b>22||(b===22&&c>=1)))||(a===26&&(b>12||(b===12&&c>=1)));
console.log("session_handoff_node_floor_ok="+ok+" (node "+process.versions.node+")");'
