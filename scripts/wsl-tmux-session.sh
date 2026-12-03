#!/bin/bash
# Persistent agent session in tmux, with duplicate-start protection.
#
# Why tmux: a CLI started from a transient wsl.exe invocation dies with it,
# which makes a quota handover pointless -- the successor needs somewhere to
# live. tmux 3.4 is already installed, so nothing new is introduced.
#
# Single writer: exactly one session per (agent, repository) pair. If one is
# already live this ATTACHES or reports it rather than starting a second, which
# is the "prevent duplicate start" requirement enforced at the point where the
# duplicate would actually happen.
#
# Usage: wsl-tmux-session.sh <claude|codex> [start|status|attach-cmd|kill]
set -uo pipefail
AGENT="${1:-claude}"
CMD="${2:-status}"
REPO=/mnt/d/Local-LLM-Lab
SESSION="llmlab-${AGENT}"

case "$AGENT" in claude|codex) ;; *) echo "unknown agent: $AGENT"; exit 2;; esac

export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh" >/dev/null 2>&1; nvm use default >/dev/null 2>&1

exists () { tmux has-session -t "$SESSION" 2>/dev/null; }

case "$CMD" in
  status)
    if exists; then
      echo "LIVE: $SESSION"
      tmux list-panes -t "$SESSION" -F '  pane #{pane_index} pid=#{pane_pid} cmd=#{pane_current_command} cwd=#{pane_current_path}'
    else
      echo "ABSENT: $SESSION"
    fi
    ;;
  start)
    if exists; then
      # The duplicate-start guard. Refuse, and say how to reach the live one.
      echo "REFUSED: $SESSION already exists; single writer per agent and repo"
      echo "attach with: tmux attach -t $SESSION"
      exit 3
    fi
    command -v "$AGENT" >/dev/null 2>&1 || { echo "BLOCKED: $AGENT - not on PATH"; exit 1; }
    tmux new-session -d -s "$SESSION" -c "$REPO" "$AGENT"
    sleep 2
    if exists; then echo "STARTED: $SESSION in $REPO"; else echo "FAILED: $SESSION did not come up"; exit 1; fi
    ;;
  attach-cmd)
    echo "tmux attach -t $SESSION"
    ;;
  kill)
    if exists; then tmux kill-session -t "$SESSION"; echo "KILLED: $SESSION"; else echo "ABSENT: $SESSION"; fi
    ;;
  *) echo "unknown command: $CMD"; exit 2;;
esac
