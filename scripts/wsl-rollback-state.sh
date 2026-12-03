#!/bin/sh
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
printf 'codex: bytes=%s managed=%s sha256=%s\n' \
  "$(stat -c %s "$B/codex" 2>/dev/null)" \
  "$(head -c2 "$B/codex" 2>/dev/null | grep -q '#!' && echo yes || echo no)" \
  "$(sha256sum "$B/codex" 2>/dev/null | cut -d' ' -f1)"
printf 'original present: %s\n' "$([ -e "$B/codex.session-handoff-original" ] && echo yes || echo no)"
printf 'claude managed: %s\n' "$(head -c2 "$B/claude" 2>/dev/null | grep -q '#!' && echo yes || echo no)"
echo "--- is anything still running? ---"
ps -eo args | grep -E 'session-handoff|npx|npm' | grep -v grep | cut -c1-110 | head -6 || echo "  nothing"
