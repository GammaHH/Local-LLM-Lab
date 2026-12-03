#!/bin/bash
# Which version did the read-only review actually inspect? Pin that one.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
echo "=== tarball from the review ==="
ls -1 /tmp/sh-inspect/*.tgz 2>/dev/null || echo "  (review tarball gone)"
P=/tmp/sh-inspect/extracted/package/package.json
if [ -f "$P" ]; then
  python3 -c "
import json
d=json.load(open('$P',encoding='utf-8'))
print('  name:    ', d.get('name'))
print('  version: ', d.get('version'))
print('  license: ', d.get('license'))
print('  bin:     ', json.dumps(d.get('bin')))
print('  scripts: ', json.dumps(d.get('scripts') or {}))
print('  deps:    ', json.dumps(d.get('dependencies') or {}))
print('  engines: ', json.dumps(d.get('engines') or {}))
"
else
  echo "  BLOCKED: $P - review extract missing"
fi
echo
echo "=== what latest resolves to right now ==="
echo "  latest: $(npm view session-handoff version 2>&1 | tail -1)"
echo
echo "=== integrity of the reviewed tarball ==="
for T in /tmp/sh-inspect/*.tgz; do [ -f "$T" ] && echo "  sha256 $(sha256sum "$T")"; done
