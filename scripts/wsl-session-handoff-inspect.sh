#!/bin/bash
# Fetch the npm tarball and READ it. Runs no install script and no setup.
# `npm pack` downloads only; it does not execute lifecycle scripts.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1

WORK=/tmp/sh-inspect
rm -rf "$WORK"; mkdir -p "$WORK"
cd "$WORK" || exit 1

echo "=== fetching tarball (no scripts run) ==="
npm pack session-handoff@latest 2>&1 | tail -2
TGZ=$(ls -1 ./*.tgz 2>/dev/null | head -1)
echo "tarball: $TGZ"
[ -z "$TGZ" ] && { echo "BLOCKED: npm pack produced no tarball"; exit 1; }

mkdir -p extracted && tar -xzf "$TGZ" -C extracted
echo
echo "=== package metadata ==="
python3 - <<'PY'
import json,glob
p=glob.glob('/tmp/sh-inspect/extracted/package/package.json')[0]
d=json.load(open(p,encoding='utf-8'))
for k in ('name','version','license','bin','main'):
    print(f"  {k}: {d.get(k)}")
print("  scripts:", json.dumps(d.get('scripts') or {}))
print("  dependencies:", json.dumps(d.get('dependencies') or {}))
PY

echo
echo "=== what setup would WRITE (paths it targets) ==="
grep -rhoE '"?(\.config|\.local/(share|state|bin)|\.claude|\.codex)[A-Za-z0-9._/-]*' \
  extracted/package --include=*.js --include=*.cjs --include=*.mjs --include=*.py 2>/dev/null \
  | tr -d '"' | sort -u | head -25

echo
echo "=== does it touch shell startup files or PATH? ==="
grep -rlnE 'bashrc|zshrc|\.profile|fish/config' extracted/package 2>/dev/null | head -5
echo "(empty above = no shell startup modification)"

echo
echo "=== telemetry: default state in code ==="
grep -rhoE '(telemetry[A-Za-z]*\s*[:=]\s*(false|true|null))|(consent[A-Za-z]*\s*[:=]\s*(false|true|null))' \
  extracted/package 2>/dev/null | sort -u | head -10

echo
echo "=== files in the package ==="
find extracted/package -type f | sed 's|.*/extracted/package/||' | sort | head -30
echo "total files: $(find extracted/package -type f | wc -l)"
