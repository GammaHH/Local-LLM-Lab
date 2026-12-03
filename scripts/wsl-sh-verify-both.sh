#!/bin/bash
# Both clients managed? Originals preserved by hash? Telemetry still off?
# Existing config survived? tmux sessions unaffected?
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
B=/home/lhh/.nvm/versions/node/v22.23.5/bin
BASE_CLAUDE=bddfd8542422b9ffa26d9d21e5cad439fa825a211ec471cbe36b79ba51fbd848
BASE_CODEX=0e0c66f50074965a40cbd12f625b0a35963baf41bbd8c201a93e32fddbe2e073

echo "=== launchers ==="
for F in claude codex; do
  printf '  %-7s managed=%s bytes=%s\n' "$F" \
    "$(head -c2 "$B/$F" 2>/dev/null | grep -q '#!' && echo yes || echo no)" "$(stat -c %s "$B/$F")"
done

echo
echo "=== originals preserved, by hash against the pre-install baseline ==="
for SPEC in "claude:$BASE_CLAUDE" "codex:$BASE_CODEX"; do
  N="${SPEC%%:*}"; H="${SPEC##*:}"; O="$B/$N.session-handoff-original"
  if [ -e "$O" ]; then
    GOT=$(sha256sum "$O" | cut -d' ' -f1)
    printf '  %-7s saved=yes resolves-to-baseline=%s\n' "$N" "$([ "$GOT" = "$H" ] && echo YES || echo NO)"
  else
    printf '  %-7s saved=NO\n' "$N"
  fi
done

echo
echo "=== telemetry (must be off) ==="
T="$HOME/.config/session-handoff/telemetry.json"
if [ -f "$T" ]; then python3 -c "
import json; d=json.load(open('$T',encoding='utf-8'))
print('  ', json.dumps(d)[:300])
en=[k for k,v in d.items() if v is True and ('enab' in k.lower() or 'consent' in k.lower())]
print('   enabled flags:', en or 'NONE')
"; else echo "  telemetry.json absent -> never consented"; fi
python3 -c "
import json; d=json.load(open('$HOME/.config/session-handoff/state.json',encoding='utf-8'))
print('   clients managed:', d.get('clients'))
print('   backups recorded:', json.dumps(d.get('backups')))
print('   telemetry key in state:', {k:v for k,v in d.items() if 'telem' in k.lower()} or 'none')
"

echo
echo "=== existing project hook and MCP survived? ==="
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
for s in walk(d,'mcpServers'):
    if isinstance(s,dict) and s: print('   global mcpServers:', sorted(s.keys()))
"
echo "   project hook file intact: $(python3 -c "
import json;d=json.load(open('/mnt/d/Local-LLM-Lab/.claude/settings.json',encoding='utf-8'))
print(sorted(d.get('hooks',{}).keys()))")"

echo
echo "=== tmux sessions unaffected by the launcher swap? ==="
tmux list-sessions 2>/dev/null | sed 's/^/   /' || echo "   none"

echo
echo "=== doctor ==="
python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" doctor --human 2>&1 | head -8
