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
