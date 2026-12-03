#!/bin/bash
# End-to-end: does the Stop hook actually fire in a live Linux session?
#
# This is the one claim that cannot be made from configuration -- Claude Code
# reads settings at session start, so only a real session proves it loaded.
# A one-shot headless prompt is the cheapest real session.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
cd /mnt/d/Local-LLM-Lab || exit 1

EV=reports/stop-gate-evidence.jsonl
BEFORE=0; [ -f "$EV" ] && BEFORE=$(wc -l < "$EV")
echo "evidence lines before: $BEFORE"
echo "claude: $(claude --version 2>&1 | head -1)"

echo
echo "=== one-shot headless session (trivial prompt; the point is the Stop event) ==="
timeout 420 claude -p 'Reply with exactly: HOOKPROBE' 2>&1 | tail -5
echo "claude exit: $?"

AFTER=0; [ -f "$EV" ] && AFTER=$(wc -l < "$EV")
echo
echo "evidence lines after: $AFTER"
if [ "$AFTER" -gt "$BEFORE" ]; then
  echo "HOOK_FIRED=yes"
  echo "--- new entries ---"
  tail -n $((AFTER - BEFORE)) "$EV" | python3 -c "
import json,sys
for line in sys.stdin:
    d=json.loads(line)
    print('  decision:',d['decision'],'|',d['why'])
    for c in d.get('checks',[]):
        print('     ',c['name'],'->',c['status'])
"
else
  echo "HOOK_FIRED=no (configured but not loaded, or the session did not reach Stop)"
fi
