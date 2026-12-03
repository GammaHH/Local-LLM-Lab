#!/bin/bash
# Close the two idle demo tmux sessions created earlier to exercise the
# duplicate-start guard. They hold no work -- no prompt was ever sent to either.
#
# They must go: the watcher's "an agent is already running" guard reads the
# tmux session as a live agent, so leaving empty demo sessions behind would
# block autonomous resumption indefinitely. Starting them again is one command
# (scripts/wsl-tmux-session.sh <agent> start).
set -uo pipefail
for S in llmlab-claude llmlab-codex; do
  if tmux has-session -t "$S" 2>/dev/null; then
    PANES=$(tmux list-panes -t "$S" -F '#{pane_current_command}' | tr '\n' ',')
    echo "  closing $S (was running: $PANES)"
    tmux kill-session -t "$S"
  else
    echo "  $S: already absent"
  fi
done
echo
echo "remaining tmux sessions:"
tmux list-sessions 2>/dev/null | sed 's/^/  /' || echo "  none"
