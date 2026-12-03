#!/bin/bash
# Register the managed launcher for the Linux Codex CLI, same pinned 0.7.6.
# Authorised by the user; the original launcher is saved as
# *.session-handoff-original and verified against the pre-install hash after.
# ROLLBACK: session-handoff uninstall --client codex
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
npx --yes session-handoff@0.7.6 setup --client codex --yes 2>&1 | tail -20
echo "setup exit: $?"
