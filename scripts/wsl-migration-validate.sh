#!/bin/bash
# Validate Claude -> Codex and Codex -> Claude migration in an ISOLATED repo.
#
# Isolated deliberately: a migration test that runs in Local-LLM-Lab could
# write handoff records or session state into the real project, and the point
# is to learn whether migration works, not to contaminate the thing being
# developed. A throwaway git repo under $HOME gives correct branch/worktree
# semantics without that risk.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1

LAB="$HOME/handoff-acceptance"
rm -rf "$LAB"; mkdir -p "$LAB"; cd "$LAB" || exit 1
git init -q -b main .
git config user.email "acceptance@localhost"; git config user.name "Acceptance"
echo "ACCEPTANCE_MARKER_7781" > marker.txt
mkdir -p subdir && echo "nested" > subdir/nested.txt
git add -A && git commit -q -m "acceptance fixture"
git checkout -q -b feature/migration-test
echo "branch-specific content" >> marker.txt
git add -A && git commit -q -m "work on the feature branch"

echo "=== isolated fixture ==="
echo "  repo:   $LAB"
echo "  branch: $(git rev-parse --abbrev-ref HEAD)"
echo "  head:   $(git rev-parse --short HEAD)"
echo

echo "=== the migration tools the plugin exposes ==="
python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" --help 2>&1 | head -25
