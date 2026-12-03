#!/bin/sh
# Does the stop gate work inside the distro? It is pure stdlib, so it should.
# The interesting case is pwsh: if it is absent the gate must ALLOW the stop,
# because a missing tool is a blocker, not a failure. Read-only.
cd /mnt/d/Local-LLM-Lab || exit 1
echo "python3: $(python3 --version 2>&1)"
echo "pwsh:    $(command -v pwsh 2>/dev/null || echo ABSENT)"

T=$(mktemp -d)
python3 - "$T" <<'PY'
import json, io, sys
from pathlib import Path
t = Path(sys.argv[1])
a = json.load(io.open('configs/stop-gate.json', encoding='utf-8'))
a['state_file'] = str(t/'s.json')
a['evidence_file'] = str(t/'e.jsonl')
a['declared_blocker_file'] = str(t/'b')
io.open(t/'adapter.json', 'w', encoding='utf-8').write(json.dumps(a))
print("adapter prepared with the REAL checks (tests + pwsh-syntax)")
PY

echo
echo "=== run the gate with the real project checks, inside WSL ==="
LLMLAB_STOP_GATE_ADAPTER="$T/adapter.json" python3 scripts/stop_gate.py <<'JSON'
{"hook_event_name":"Stop","session_id":"wsl-validation"}
JSON
echo "exit=$?"

echo
echo "=== what it decided, and why ==="
cat "$T/e.jsonl" 2>/dev/null | python3 -c "
import json,sys
for line in sys.stdin:
    d=json.loads(line)
    print(' decision:',d['decision'],'|',d['why'])
    for c in d.get('checks',[]):
        print('   ',c['name'],'->',c['status'], c.get('detail','')[:80])
"
rm -rf "$T"
