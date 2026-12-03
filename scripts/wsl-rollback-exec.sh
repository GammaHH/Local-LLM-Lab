#!/bin/bash
# The documented rollback, run non-interactively with -y, then verified against
# the pre-install hash. Codex only.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
BASE_CODEX=0e0c66f50074965a40cbd12f625b0a35963baf41bbd8c201a93e32fddbe2e073
SH_BIN="$HOME/.local/share/session-handoff/plugin/bin/session-handoff"

echo "=== uninstall --client codex -y ==="
timeout 90 python3 "$SH_BIN" uninstall --client codex -y 2>&1 | tail -10

echo
echo "=== did it restore the pre-install launcher exactly? ==="
GOT=$(sha256sum "$B/codex" | cut -d' ' -f1)
printf '  codex sha256: %s\n' "$GOT"
printf '  byte-identical to pre-install: %s\n' "$([ "$GOT" = "$BASE_CODEX" ] && echo YES || echo NO)"
printf '  is a symlink again: %s -> %s\n' "$([ -L "$B/codex" ] && echo yes || echo no)" "$(readlink "$B/codex" 2>/dev/null)"
printf '  codex runs: %s\n' "$(timeout 60 codex --version 2>&1 | head -1)"
printf '  wrapper file gone: %s\n' "$([ -e "$B/codex.session-handoff-original" ] && echo 'no, still present' || echo yes)"

echo
echo "=== handoff data preserved through uninstall ==="
for D in "$HOME/.local/share/session-handoff" "$HOME/.local/state/session-handoff"; do
  printf '  %s: %s\n' "$D" "$([ -d "$D" ] && echo present || echo GONE)"
done

echo
echo "=== claude untouched by a codex-only rollback ==="
printf '  claude managed: %s\n' "$(head -c2 "$B/claude" | grep -q '#!' && echo yes || echo no)"
printf '  claude runs: %s\n' "$(timeout 60 claude --version 2>&1 | head -1)"
