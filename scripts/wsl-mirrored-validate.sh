#!/bin/sh
# Validate mirrored networking and Ollama reachability. Read-only.
echo "=== networking mode evidence ==="
echo "interfaces:"
ip -o -4 addr show | while read -r _ dev _ cidr _; do echo "  $dev $cidr"; done
echo "default route: $(ip route show default | head -1)"
echo "loopback present: $(ip -o -4 addr show lo >/dev/null 2>&1 && echo yes || echo no)"
# In mirrored mode the distro shares the host's interfaces, so a Windows-side
# adapter address appears here rather than a private 172.x NAT address.
echo "hostname -I: $(hostname -I 2>/dev/null)"

echo
echo "=== Ollama reachability from inside WSL ==="
printf '  127.0.0.1:11434   -> '
if curl -sS --max-time 6 http://127.0.0.1:11434/api/version 2>/dev/null; then echo; else echo UNREACHABLE; fi
printf '  localhost:11434   -> '
if curl -sS --max-time 6 http://localhost:11434/api/version 2>/dev/null; then echo; else echo UNREACHABLE; fi

echo
echo "=== can the WSL agent actually list the models? ==="
curl -sS --max-time 10 http://127.0.0.1:11434/api/tags 2>/dev/null \
  | tr ',' '\n' | grep -o '"name":"[^"]*"' | sed 's/"name":"/  /; s/"$//' || echo "  FAILED"

echo
echo "=== GPU still visible (mirrored networking must not affect passthrough) ==="
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo "  nvidia-smi unavailable"

echo
echo "=== repo still reachable ==="
echo "  /mnt/d readable: $([ -r /mnt/d/Local-LLM-Lab/CLAUDE.md ] && echo yes || echo no)"
echo "  branch: $(git -C /mnt/d/Local-LLM-Lab branch --show-current 2>&1 | head -1)"
