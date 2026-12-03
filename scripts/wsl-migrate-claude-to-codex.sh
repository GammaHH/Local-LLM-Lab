#!/bin/bash
# Claude -> Codex migration, in the isolated acceptance repo.
#
# handoff_migrate needs a live session the managed launcher supervises, so this
# drives a real session in tmux rather than calling the MCP server directly.
# tmux is also what makes the relaunch observable: the launcher stops claude and
# starts codex in the same pane, so the pane's own output is the evidence.
set -uo pipefail
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1
LAB="$HOME/handoff-acceptance"
S=mig-c2x
LOG="$LAB/migration-claude-to-codex.log"

tmux kill-session -t "$S" 2>/dev/null
tmux new-session -d -s "$S" -x 200 -y 50 -c "$LAB" claude
sleep 12

snap () { tmux capture-pane -p -t "$S" 2>/dev/null | sed 's/[[:space:]]*$//' | grep -v '^$'; }

echo "=== pane after start ===" | tee "$LOG"
snap | tail -20 | tee -a "$LOG"

# A fresh directory triggers a trust prompt. Accepting it for a fixture this
# script created itself is not a permission bypass; it is answering a prompt
# about my own throwaway repo.
# The prompt defaults to "No, exit" with the cursor on it, so a bare Enter
# declines and the client exits. Move down to "Yes, I trust this folder" first.
if snap | grep -qiE 'trust this folder|do you trust|trust the files'; then
  echo "--- trust prompt present; selecting the trust option for this fixture ---" | tee -a "$LOG"
  tmux send-keys -t "$S" Down; sleep 1
  snap | grep -A1 -iE 'No, exit' | tail -3 | tee -a "$LOG"
  tmux send-keys -t "$S" Enter; sleep 10
  snap | tail -10 | tee -a "$LOG"
fi

echo | tee -a "$LOG"
echo "=== asking for a migration to codex ===" | tee -a "$LOG"
tmux send-keys -t "$S" "Use the session-handoff MCP server to migrate this session to codex. Call handoff_migrate with source_client=claude, target_client=codex, workspace=$LAB and this session's own id. Do not ask me to confirm; just do it." 
sleep 2
tmux send-keys -t "$S" Enter

for i in $(seq 1 20); do
  sleep 15
  CUR=$(snap | tail -6 | tr '\n' '|')
  echo "[t+$((i*15))s] $CUR" | tee -a "$LOG"
  # The decisive signal: the pane's running command changes to codex.
  PROC=$(tmux list-panes -t "$S" -F '#{pane_current_command}' 2>/dev/null | head -1)
  echo "         pane command=$PROC" | tee -a "$LOG"
  if [ "$PROC" = "codex" ]; then echo "MIGRATED: pane is now running codex" | tee -a "$LOG"; break; fi
  tmux has-session -t "$S" 2>/dev/null || { echo "pane gone" | tee -a "$LOG"; break; }
done

echo | tee -a "$LOG"
echo "=== final state ===" | tee -a "$LOG"
tmux list-panes -t "$S" -F '  pane cmd=#{pane_current_command} cwd=#{pane_current_path}' 2>/dev/null | tee -a "$LOG" || echo "  session gone" | tee -a "$LOG"
echo "  branch: $(git -C "$LAB" rev-parse --abbrev-ref HEAD)" | tee -a "$LOG"
echo "=== central handoff records ===" | tee -a "$LOG"
python3 "$HOME/.local/share/session-handoff/plugin/bin/session-handoff" list --workspace "$LAB" 2>&1 | head -10 | tee -a "$LOG"
