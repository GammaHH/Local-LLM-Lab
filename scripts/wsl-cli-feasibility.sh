#!/bin/sh
# Read-only: can Linux-native CLIs be installed WITHOUT sudo?
# Changes nothing.
echo "=== sudo availability (expected: needs a password, i.e. BLOCKED) ==="
sudo -n true 2>/dev/null && echo "sudo_noninteractive=yes" || echo "sudo_noninteractive=no"

echo
echo "=== node: is there a no-sudo route? ==="
echo "apt node:        $(command -v nodejs 2>/dev/null || echo absent)"
echo "nvm present:     $([ -s "$HOME/.nvm/nvm.sh" ] && echo yes || echo no)"
echo "~/.local/bin on PATH: $(echo "$PATH" | tr ':' '\n' | grep -qx "$HOME/.local/bin" && echo yes || echo no)"
echo "writable \$HOME:  $([ -w "$HOME" ] && echo yes || echo no)"
echo "outbound https:  $(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://nodejs.org/dist/index.json 2>/dev/null || echo FAILED)"

echo
echo "=== disk for a Linux-side toolchain ==="
df -h "$HOME" | tail -1
echo "ext4 free: $(df -BG "$HOME" | awk 'NR==2{print $4}')"

echo
echo "=== tmux + ssh server state (for persistent sessions / remote takeover) ==="
echo "tmux:            $(tmux -V 2>/dev/null || echo absent)"
echo "sshd binary:     $(command -v sshd 2>/dev/null || ls /usr/sbin/sshd 2>/dev/null || echo absent)"
echo "sshd listening:  $(ss -ltn 2>/dev/null | awk '$4 ~ /:22$/ {print "yes"; found=1} END{if(!found) print "no"}')"

echo
echo "=== what a WSL agent would need from Windows Ollama ==="
GW=$(ip route show default | awk '{print $3; exit}')
echo "gateway=$GW"
printf 'gateway:11434 -> '
curl -sS --max-time 4 "http://$GW:11434/api/version" 2>/dev/null || echo UNREACHABLE
echo "NOTE: Windows Ollama binds 127.0.0.1 only, so NAT-mode WSL cannot reach it."
