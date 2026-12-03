#!/bin/bash
# Verify the documented rollback, then restore. Codex only, to keep exposure
# small: if uninstall misbehaves, claude stays managed and the originals are
# known by path and hash anyway.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
BASE_CODEX=0e0c66f50074965a40cbd12f625b0a35963baf41bbd8c201a93e32fddbe2e073
SH_BIN="$HOME/.local/share/session-handoff/plugin/bin/session-handoff"

state () {
  printf '  codex: bytes=%s managed=%s sha256=%s\n' \
    "$(stat -c %s "$B/codex")" \
    "$(head -c2 "$B/codex" | grep -q '#!' && echo yes || echo no)" \
    "$(sha256sum "$B/codex" | cut -d' ' -f1)"
  printf '  original present: %s\n' "$([ -e "$B/codex.session-handoff-original" ] && echo yes || echo no)"
}

echo "=== before rollback ==="; state

echo
echo "=== running the documented uninstall for codex ==="
python3 "$SH_BIN" uninstall --client codex 2>&1 | tail -12

echo
echo "=== after rollback ==="; state
GOT=$(sha256sum "$B/codex" | cut -d' ' -f1)
if [ "$GOT" = "$BASE_CODEX" ]; then
  echo "  RESTORED to the pre-install launcher, byte-identical: YES"
else
  echo "  RESTORED byte-identical: NO (got $GOT)"
fi
echo "  codex still runs: $(codex --version 2>&1 | head -1)"

echo
echo "=== handoff data preserved through uninstall? ==="
for D in "$HOME/.local/share/session-handoff" "$HOME/.local/state/session-handoff"; do
  echo "  $D: $([ -d "$D" ] && echo present || echo GONE)"
done

echo
echo "=== reinstalling codex to restore the accepted configuration ==="
npx --yes session-handoff@0.7.6 setup --client codex --yes 2>&1 | tail -6
echo
echo "=== final ==="; state
python3 "$SH_BIN" doctor --human 2>&1 | head -4
