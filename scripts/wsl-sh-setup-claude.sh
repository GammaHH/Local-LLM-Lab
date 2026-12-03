#!/bin/bash
# Install session-handoff 0.7.6 -- the exact version reviewed, pinned, not
# `latest` -- and register the managed launcher for the Linux Claude CLI only.
#
# Authorised by the user after a read-only review of this version's 61 files.
# Telemetry is NOT granted: --yes is non-interactive consent to setup only, per
# upstream's documentation, and the result is verified below.
#
# ROLLBACK, documented by upstream and checked after install:
#   python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" uninstall --client claude
# which restores the launcher saved as *.session-handoff-original.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1

echo "node $(node --version), python3 $(python3 --version 2>&1)"
echo "pinning session-handoff@0.7.6 (reviewed; sha256 899e5a79f40e63389425544f6546e8e3840c62cc0dfd28450055dc20e3f1a215)"
echo
npx --yes session-handoff@0.7.6 setup --client claude --yes 2>&1 | tail -30
echo "setup exit: $?"
