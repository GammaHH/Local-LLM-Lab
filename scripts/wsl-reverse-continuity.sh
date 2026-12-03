#!/bin/bash
set -uo pipefail
S=mig-c2x; LAB="$HOME/handoff-acceptance"
snap () { tmux capture-pane -p -t "$S" 2>/dev/null | sed 's/[[:space:]]*$//' | grep -v '^$'; }
echo "=== who is in the pane now ==="
PID=$(tmux list-panes -t "$S" -F '#{pane_pid}' | head -1)
ps -o args --forest -g "$(ps -o sess= -p "$PID" | tr -d ' ')" 2>/dev/null \
  | grep -E 'session-handoff run|resume' | cut -c1-200 | head -5
echo
echo "=== continuity, Codex -> Claude direction ==="
tmux send-keys -t "$S" "Without reading files: from this session's own history, what were the TWO migrations you performed, and in what order? One sentence, then say REVERSE-HISTORY-PRESENT or REVERSE-HISTORY-ABSENT."
sleep 2; tmux send-keys -t "$S" Enter
for i in $(seq 1 14); do
  sleep 15
  snap | grep -qE 'REVERSE-HISTORY-(PRESENT|ABSENT)' && break
done
snap | tail -20
echo
echo "  pane cwd: $(tmux list-panes -t "$S" -F '#{pane_current_path}' | head -1)"
echo "  branch:   $(git -C "$LAB" rev-parse --abbrev-ref HEAD)"
echo "  head:     $(git -C "$LAB" rev-parse --short HEAD)"
