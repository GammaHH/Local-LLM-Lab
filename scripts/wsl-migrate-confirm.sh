#!/bin/bash
# Answer Codex's trust prompt and verify what arrived: conversation history,
# working directory and branch.
set -uo pipefail
S=mig-c2x; LAB="$HOME/handoff-acceptance"
snap () { tmux capture-pane -p -t "$S" 2>/dev/null | sed 's/[[:space:]]*$//' | grep -v '^$'; }
tmux has-session -t "$S" 2>/dev/null || { echo "BLOCKED: tmux session $S gone"; exit 1; }

if snap | grep -qi 'Trust this folder'; then
  echo "--- answering Codex trust prompt (option 1) ---"
  tmux send-keys -t "$S" "1"; sleep 1; tmux send-keys -t "$S" Enter; sleep 15
fi
echo "=== pane now ==="
snap | tail -25
echo
echo "=== process tree in the pane (shows the supervision shape) ==="
PID=$(tmux list-panes -t "$S" -F '#{pane_pid}' | head -1)
ps -o pid,ppid,comm,args --forest -g "$(ps -o sess= -p "$PID" | tr -d ' ')" 2>/dev/null | head -12 \
  || pstree -p "$PID" 2>/dev/null | head -8
echo
echo "=== workspace fidelity ==="
echo "  pane cwd: $(tmux list-panes -t "$S" -F '#{pane_current_path}' | head -1)"
echo "  branch:   $(git -C "$LAB" rev-parse --abbrev-ref HEAD)"
echo "  head:     $(git -C "$LAB" rev-parse --short HEAD)"
echo "  dirty:    $(git -C "$LAB" status --porcelain | wc -l) file(s)"
