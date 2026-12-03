#!/bin/bash
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
echo "=== codex top-level usage ==="
codex --help 2>&1 | sed -n '1,14p'
echo
echo "=== does it take a positional prompt / have exec? ==="
codex --help 2>&1 | grep -iE '^\s*(exec|resume|queue)\b|\[PROMPT\]|prompt' | head -8
