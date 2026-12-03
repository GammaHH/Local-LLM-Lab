#!/bin/sh
# Resolve the size/hash contradiction by measuring each file directly.
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
PKG=/home/lhh/.nvm/versions/node/v22.23.5/lib/node_modules/@anthropic-ai/claude-code/bin
for F in "$B/claude" "$B/claude.session-handoff-original" "$PKG/claude" "$PKG/claude.exe"; do
  if [ -e "$F" ]; then
    printf '%s\n  type=%s\n  bytes=%s\n  sha256=%s\n' \
      "$F" "$(file -b "$F" | cut -c1-55)" "$(stat -c %s "$F")" "$(sha256sum "$F" | cut -d' ' -f1)"
    printf '  readlink -f = %s\n' "$(readlink -f "$F")"
  else
    printf '%s\n  ABSENT\n' "$F"
  fi
done
echo
echo "=== contents of the 60-byte original (it is a text shim) ==="
sed 's/^/  /' "$B/claude.session-handoff-original" 2>/dev/null
echo
echo "=== first lines of the managed launcher now in place ==="
head -6 "$B/claude" 2>/dev/null | sed 's/^/  /'
