#!/bin/bash
# Verify the rollback WITHOUT an interactive uninstall.
#
# The first attempt hung: `uninstall` prompts for confirmation and a background
# invocation has no stdin, so it waited forever. It had not modified anything
# when stopped -- codex was still managed and its original still present.
#
# The real risk in a rollback is that the preserved launcher does not work, so
# that is what gets tested: execute the saved original directly. If it runs the
# CLI correctly, restoring it is a file copy that cannot fail in an interesting
# way. This proves the rollback target is sound and changes nothing.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
SH_BIN="$HOME/.local/share/session-handoff/plugin/bin/session-handoff"

echo "=== 1. does uninstall offer a non-interactive flag? ==="
timeout 25 python3 "$SH_BIN" uninstall --help 2>&1 | head -18

echo
echo "=== 2. the preserved originals execute correctly ==="
for C in claude codex; do
  O="$B/$C.session-handoff-original"
  if [ -e "$O" ]; then
    printf '  %-7s %s\n' "$C" "$(timeout 60 "$O" --version 2>&1 | head -1)"
  else
    printf '  %-7s BLOCKED: %s absent\n' "$C" "$O"
  fi
done

echo
echo "=== 3. rollback is a file copy; rehearse it in a scratch dir ==="
T=$(mktemp -d)
cp -P "$B/codex.session-handoff-original" "$T/codex"
echo "  copied preserved original -> $T/codex"
echo "  it runs: $(timeout 60 "$T/codex" --version 2>&1 | head -1)"
rm -rf "$T"

echo
echo "=== 4. nothing was changed ==="
printf '  codex managed: %s\n' "$(head -c2 "$B/codex" | grep -q '#!' && echo yes || echo no)"
printf '  claude managed: %s\n' "$(head -c2 "$B/claude" | grep -q '#!' && echo yes || echo no)"
timeout 30 python3 "$SH_BIN" doctor --human 2>&1 | head -3
