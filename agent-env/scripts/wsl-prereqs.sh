#!/bin/sh
# Read-only probe of the WSL distro's training prerequisites, for
# New-EnvManifest.ps1. Installs nothing and writes nothing.
#
# This lives in a file rather than inline in the PowerShell probe because
# passing a quoted shell script through wsl.exe mangled the inner quotes: the
# awk program came back as manifest keys on 2026-12-03. One path argument has
# no quoting hazard.

set -u

for tool in python3 pip3 docker nvcc git curl; do
  path=$(command -v "$tool" 2>/dev/null) || path=ABSENT
  [ -n "$path" ] || path=ABSENT
  printf '%s=%s\n' "$tool" "$path"
done

# Identity matters to every path below: the venv lives under the invoking
# user's home. The distro was first registered with --no-launch, so for part of
# 2026-12-03 there was no human user at all and everything ran as root.
printf 'invokingUser=%s
' "$(id -un)"
printf 'invokingUid=%s
' "$(id -u)"
printf 'wslConfDefaultUser=%s
' "$(sed -n 's/^[[:space:]]*default[[:space:]]*=[[:space:]]*//p' /etc/wsl.conf 2>/dev/null | head -1)"
printf 'inSudoGroup=%s
' "$(id -Gn | tr ' ' '
' | grep -qx sudo && echo yes || echo no)"
printf 'sudoNonInteractive=%s
' "$(sudo -n true 2>/dev/null && echo yes || echo no)"

printf 'osRelease=%s\n' "$(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME")"
printf 'kernel=%s\n' "$(uname -r)"
printf 'nproc=%s\n' "$(nproc)"
printf 'memTotalMB=%s\n' "$(sed -n 's/^MemTotal:[[:space:]]*\([0-9]*\) kB/\1/p' /proc/meminfo | { read -r kb; echo $((kb / 1024)); })"
printf 'rootAvailGB=%s\n' "$(df -BG --output=avail / | tail -1 | tr -dc '0-9')"
printf 'dxg=%s\n' "$([ -e /dev/dxg ] && echo yes || echo no)"
printf 'libcuda=%s\n' "$([ -e /usr/lib/wsl/lib/libcuda.so.1 ] && echo yes || echo no)"
printf 'ensurepip=%s\n' "$(python3 -c 'import importlib.util as u; print(u.find_spec("ensurepip") is not None)' 2>/dev/null || echo unknown)"
printf 'venv=%s\n' "$(python3 -c 'import importlib.util as u; print(u.find_spec("venv") is not None)' 2>/dev/null || echo unknown)"
printf 'torch=%s\n' "$(python3 -c 'import importlib.util as u; print(u.find_spec("torch") is not None)' 2>/dev/null || echo unknown)"

# The training stack lives in a venv on the distro's ext4 disk, not in the
# system interpreter, so it is reported separately. /mnt/d is deliberately not
# used for the venv: DrvFs does not carry exec bits or symlinks faithfully.
VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
printf 'venvPath=%s\n' "$VENV"
printf 'venvPresent=%s\n' "$([ -x "$VENV/bin/python" ] && echo yes || echo no)"
if [ -x "$VENV/bin/python" ]; then
  printf 'venvPython=%s\n' "$("$VENV/bin/python" --version 2>&1 | cut -d' ' -f2)"
  printf 'venvTorch=%s\n' "$("$VENV/bin/python" -c 'import torch; print(torch.__version__)' 2>/dev/null || echo ABSENT)"
  printf 'venvTorchCuda=%s\n' "$("$VENV/bin/python" -c 'import torch; print(torch.version.cuda)' 2>/dev/null || echo ABSENT)"
  printf 'venvCudaAvailable=%s\n' "$("$VENV/bin/python" -c 'import torch; print(torch.cuda.is_available())' 2>/dev/null || echo unknown)"
  printf 'venvArchList=%s\n' "$("$VENV/bin/python" -c 'import torch; print(",".join(torch.cuda.get_arch_list()))' 2>/dev/null || echo unknown)"
  printf 'venvNumpy=%s\n' "$("$VENV/bin/python" -c 'import numpy; print(numpy.__version__)' 2>/dev/null || echo ABSENT)"
  printf 'venvSizeMB=%s\n' "$(du -sm "$VENV" 2>/dev/null | cut -f1)"
fi
