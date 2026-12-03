#!/bin/bash
# Did the CONVERSATION survive, or only the process? Ask Codex something whose
# answer exists solely in the Claude half of the session. Then migrate back, to
# test the other direction.
set -uo pipefail
S=mig-c2x; LAB="$HOME/handoff-acceptance"
LOG="$LAB/continuity.log"
snap () { tmux capture-pane -p -t "$S" 2>/dev/null | sed 's/[[:space:]]*$//' | grep -v '^$'; }

echo "=== continuity question ===" | tee "$LOG"
tmux send-keys -t "$S" "Before this session became Codex it was Claude Code. Without reading any files, state from the conversation history alone: what exactly did I ask that Claude session to do? Answer in one sentence, then say MIGRATED-HISTORY-PRESENT or MIGRATED-HISTORY-ABSENT."
sleep 2; tmux send-keys -t "$S" Enter

for i in $(seq 1 12); do
  sleep 15
  if snap | grep -qE 'MIGRATED-HISTORY-(PRESENT|ABSENT)'; then break; fi
done
echo "--- answer ---" | tee -a "$LOG"
snap | tail -22 | tee -a "$LOG"
