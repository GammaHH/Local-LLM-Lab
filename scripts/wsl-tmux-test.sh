#!/bin/bash
# Exercise the duplicate-start guard end to end, for both agents.
S=/mnt/d/Local-LLM-Lab/scripts/wsl-tmux-session.sh
for AGENT in codex claude; do
  echo "########## $AGENT ##########"
  echo "--- status before ---";      bash "$S" "$AGENT" status
  echo "--- first start ---";        bash "$S" "$AGENT" start;  echo "  exit=$?"
  echo "--- second start (must REFUSE) ---"; bash "$S" "$AGENT" start; echo "  exit=$?"
  echo "--- status after ---";       bash "$S" "$AGENT" status
  echo
done
echo "########## live sessions ##########"
tmux list-sessions 2>/dev/null || echo "none"
