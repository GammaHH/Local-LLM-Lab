#!/bin/sh
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
for F in claude claude.session-handoff-original codex; do
  P="$B/$F"
  if [ -e "$P" ]; then
    printf '%-34s bytes=%-11s sha256=%s\n' "$F" "$(stat -c %s "$P")" "$(sha256sum "$P" | cut -d' ' -f1)"
    printf '%-34s islink=%s target=%s\n' "" "$([ -L "$P" ] && echo yes || echo no)" "$(readlink "$P" 2>/dev/null || echo -)"
  else
    printf '%-34s ABSENT\n' "$F"
  fi
done
