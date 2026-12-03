#!/bin/sh
D=/home/lhh/.local/state/session-handoff
echo "=== permissions and ownership ==="
ls -ld "$D" 2>&1
echo
ls -la "$D" 2>&1 | head -12
echo
echo "=== can the user actually write there? ==="
if touch "$D/.writetest" 2>/dev/null; then echo "  write: OK"; rm -f "$D/.writetest"; else echo "  write: DENIED"; fi
echo
echo "=== whoami / umask ==="
echo "  user: $(id -un) uid=$(id -u) groups=$(id -Gn)"
echo "  umask: $(umask)"
echo
echo "=== anything odd in the tree? ==="
find "$D" -maxdepth 2 \( ! -user lhh -o ! -perm -u+w \) 2>/dev/null | head -10
echo "  (paths above are not owned by lhh or not user-writable)"
echo
echo "=== parent chain ==="
for P in /home/lhh/.local /home/lhh/.local/state "$D"; do ls -ld "$P" 2>&1 | sed 's/^/  /'; done
