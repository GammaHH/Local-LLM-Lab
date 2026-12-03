#!/bin/bash
# Did it preserve the original, and is telemetry off? Verified by hash against
# the pre-install baseline, not by the presence of a filename.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
BASE_CLAUDE=bddfd8542422b9ffa26d9d21e5cad439fa825a211ec471cbe36b79ba51fbd848

echo "=== the claude command now ==="
P=$(command -v claude); echo "  path: $P"
echo "  type: $(file -b "$P" 2>/dev/null | cut -c1-60)"
echo "  sha256: $(sha256sum "$(readlink -f "$P")" | cut -d' ' -f1)"

echo
echo "=== saved originals ==="
find "$HOME/.nvm" -name '*.session-handoff-original' 2>/dev/null | while read -r F; do
  H=$(sha256sum "$F" | cut -d' ' -f1)
  printf '  %s\n    sha256 %s\n    bytes  %s\n' "$F" "$H" "$(stat -c %s "$F")"
  if [ "$H" = "$BASE_CLAUDE" ]; then
    echo "    MATCHES the pre-install baseline: yes"
  else
    echo "    MATCHES the pre-install baseline: NO"
  fi
done

echo
echo "=== telemetry state (must be off) ==="
for F in "$HOME/.config/session-handoff/telemetry.json" "$HOME/.config/session-handoff/state.json"; do
  if [ -f "$F" ]; then
    echo "  $F:"; sed 's/^/    /' "$F" | head -12
  else
    echo "  $F: absent"
  fi
done

echo
echo "=== doctor (no model session spent) ==="
python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" doctor --human 2>&1 | head -25
