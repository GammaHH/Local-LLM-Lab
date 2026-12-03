#!/bin/bash
# doctor reports the state store "unsafe (not writable)" while the directory is
# demonstrably writable. The tool creates its own subdirectories 0700 while the
# state root stood at 0755, inherited from a 0022 umask -- so "unsafe" means too
# permissive, and the wording is misleading. Tighten to match the tool's own
# convention. Confined to $HOME, reversible with chmod 755.
set -uo pipefail
D=/home/lhh/.local/state/session-handoff
SH_BIN="$HOME/.local/share/session-handoff/plugin/bin/session-handoff"
echo "before: $(stat -c '%a %n' "$D")"
chmod 700 "$D"
echo "after:  $(stat -c '%a %n' "$D")"
echo
timeout 40 python3 "$SH_BIN" doctor --human 2>&1 | head -10
