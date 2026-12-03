#!/bin/bash
# Codex -> Claude: the reverse direction, from the same live session.
set -uo pipefail
S=mig-c2x; LAB="$HOME/handoff-acceptance"
LOG="$LAB/migration-codex-to-claude.log"
snap () { tmux capture-pane -p -t "$S" 2>/dev/null | sed 's/[[:space:]]*$//' | grep -v '^$'; }

echo "=== asking codex to migrate back to claude ===" | tee "$LOG"
tmux send-keys -t "$S" "Now migrate this session back to Claude Code. Use the session-handoff MCP server: call handoff_migrate with source_client=codex, target_client=claude, workspace=$LAB and this session's own thread id. Proceed without asking me to confirm."
sleep 2; tmux send-keys -t "$S" Enter

for i in $(seq 1 24); do
  sleep 15
  P=$(snap | tail -4 | tr '\n' '|')
  echo "[t+$((i*15))s] ${P:0:220}" | tee -a "$LOG"
  if snap | grep -qiE 'trust this folder|do you trust|Claude Code'; then
    if snap | grep -qiE 'No, exit'; then
      echo "--- claude trust prompt; selecting trust ---" | tee -a "$LOG"
      tmux send-keys -t "$S" Down; sleep 1; tmux send-keys -t "$S" Enter; sleep 12
    fi
  fi
  if snap | grep -qiE 'auto mode on|Welcome to Claude'; then
    echo "ARRIVED: claude is running" | tee -a "$LOG"; break
  fi
  tmux has-session -t "$S" 2>/dev/null || { echo "pane gone" | tee -a "$LOG"; break; }
done

echo | tee -a "$LOG"
echo "=== process tree ===" | tee -a "$LOG"
PID=$(tmux list-panes -t "$S" -F '#{pane_pid}' | head -1)
ps -o pid,ppid,args --forest -g "$(ps -o sess= -p "$PID" | tr -d ' ')" 2>/dev/null \
  | grep -E 'session-handoff run|bin/claude|bin/codex' | head -6 | cut -c1-180 | tee -a "$LOG"
echo | tee -a "$LOG"
echo "  pane cwd: $(tmux list-panes -t "$S" -F '#{pane_current_path}' | head -1)" | tee -a "$LOG"
echo "  branch:   $(git -C "$LAB" rev-parse --abbrev-ref HEAD)" | tee -a "$LOG"
