#!/bin/sh
# Read-only survey for the "move the CLIs into WSL" evaluation.
# Changes nothing. Answers the questions the plan depends on.
echo "=== identity and distro ==="
echo "user=$(id -un) uid=$(id -u)"
. /etc/os-release 2>/dev/null && echo "distro=$PRETTY_NAME"
echo "kernel=$(uname -r)"

echo
echo "=== Windows host address, as WSL sees it ==="
GW=$(ip route show default | awk '{print $3; exit}')
echo "default_gateway=$GW"
echo "resolv_nameserver=$(awk '/^nameserver/{print $2; exit}' /etc/resolv.conf)"
echo "wsl_ip=$(hostname -I 2>/dev/null | awk '{print $1}')"

echo
echo "=== can WSL reach the Windows Ollama? ==="
for T in 127.0.0.1 "$GW" "$(awk '/^nameserver/{print $2; exit}' /etc/resolv.conf)"; do
  [ -z "$T" ] && continue
  printf '  %-18s ' "$T:11434"
  OUT=$(curl -sS --max-time 4 "http://$T:11434/api/version" 2>&1)
  if [ $? -eq 0 ] && [ -n "$OUT" ]; then echo "OK $OUT"; else echo "UNREACHABLE"; fi
done

echo
echo "=== agent CLIs inside WSL ==="
for T in node npm claude codex tmux git python3 ssh; do
  V=$(command -v "$T" 2>/dev/null)
  if [ -n "$V" ]; then
    printf '  %-8s %s' "$T" "$V"
    case "$T" in
      node|npm) printf '  (%s)' "$($T --version 2>/dev/null)" ;;
      tmux) printf '  (%s)' "$(tmux -V 2>/dev/null)" ;;
      git) printf '  (%s)' "$(git --version 2>/dev/null)" ;;
      python3) printf '  (%s)' "$(python3 --version 2>&1)" ;;
    esac
    echo
  else
    printf '  %-8s MISSING\n' "$T"
  fi
done

echo
echo "=== existing agent config inside WSL (would need migrating) ==="
for P in "$HOME/.claude" "$HOME/.codex" "$HOME/.claude.json" "$HOME/.config/session-handoff"; do
  if [ -e "$P" ]; then echo "  present: $P"; else echo "  absent:  $P"; fi
done

echo
echo "=== repo access from WSL ==="
echo "  /mnt/d/Local-LLM-Lab readable=$([ -r /mnt/d/Local-LLM-Lab/CLAUDE.md ] && echo yes || echo no)"
echo "  git toplevel: $(git -C /mnt/d/Local-LLM-Lab rev-parse --show-toplevel 2>&1 | head -1)"
echo "  git branch:   $(git -C /mnt/d/Local-LLM-Lab branch --show-current 2>&1 | head -1)"
echo "  exec bit on a repo script: $([ -x /mnt/d/Local-LLM-Lab/scripts/wsl-prereqs.sh ] && echo yes || echo 'no (DrvFs)')"

echo
echo "=== GPU visibility from WSL (already verified; confirming only) ==="
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo "  nvidia-smi unavailable"
