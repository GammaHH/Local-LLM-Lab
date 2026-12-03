#!/bin/sh
# Record the EXISTENCE of credential stores only. CLAUDE.md forbids reading
# credentials, so nothing here opens or copies a secret -- it reports presence
# so the remaining manual step can be named precisely.
echo "=== Linux-side agent state ==="
for P in "$HOME/.claude" "$HOME/.claude.json" "$HOME/.codex" "$HOME/.codex/auth.json"; do
  if [ -e "$P" ]; then
    echo "  present: $P ($(stat -c %s "$P" 2>/dev/null) bytes)"
  else
    echo "  absent:  $P"
  fi
done
echo
echo "=== Windows-side equivalents, visible but NOT to be copied ==="
for P in /mnt/c/Users/Owner/.claude.json /mnt/c/Users/Owner/.codex/auth.json; do
  if [ -e "$P" ]; then echo "  present: $P (existence only; not read)"; else echo "  absent:  $P"; fi
done
echo
echo "=== CLI versions, Linux-native ==="
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
echo "  claude: $(claude --version 2>&1 | head -1)"
echo "  codex:  $(codex --version 2>&1 | head -1)"
echo "  node:   $(node --version 2>&1)"
