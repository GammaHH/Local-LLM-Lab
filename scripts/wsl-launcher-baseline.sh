#!/bin/bash
# Identity of the launchers BEFORE wrapping, so preservation is verifiable and
# rollback can be proved to have restored the same bytes. Read-only.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
OUT="${1:-/tmp/launcher-baseline.txt}"
: > "$OUT"
for C in claude codex; do
  P=$(command -v "$C" 2>/dev/null)
  if [ -z "$P" ]; then echo "$C MISSING" | tee -a "$OUT"; continue; fi
  R=$(readlink -f "$P")
  printf '%s path=%s real=%s sha256=%s bytes=%s\n' \
    "$C" "$P" "$R" "$(sha256sum "$R" | cut -d' ' -f1)" "$(stat -c %s "$R")" | tee -a "$OUT"
done
echo
echo "=== existing agent config that setup will modify ==="
for F in "$HOME/.claude.json" "$HOME/.codex/config.toml"; do
  if [ -f "$F" ]; then
    echo "  $F exists, $(stat -c %s "$F") bytes, sha256 $(sha256sum "$F" | cut -d' ' -f1)"
  else
    echo "  $F absent"
  fi
done
echo
echo "=== existing MCP servers / hooks registered for the Linux claude ==="
if [ -f "$HOME/.claude.json" ]; then
  python3 -c "
import json
d=json.load(open('$HOME/.claude.json',encoding='utf-8'))
def walk(o,k):
    if isinstance(o,dict):
        for kk,vv in o.items():
            if kk==k: yield vv
            yield from walk(vv,k)
    elif isinstance(o,list):
        for i in o: yield from walk(i,k)
srv=[s for s in walk(d,'mcpServers')]
print('  mcpServers blocks:',len(srv))
for s in srv:
    if isinstance(s,dict): print('   ',sorted(s.keys()))
hk=[h for h in walk(d,'hooks')]
print('  hooks blocks:',len(hk))
" 2>&1 | head -12
fi
echo
echo "baseline written to $OUT"
