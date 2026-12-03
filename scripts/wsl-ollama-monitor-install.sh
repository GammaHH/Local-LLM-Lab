#!/bin/sh
# Install ollama-monitor, hardened, after source review.
#
# Approved 2026-12-03 "after source and security review". The review found
# three things that change how it is installed:
#
#   1. backend/main.py binds host="0.0.0.0" with no environment override, so
#      the documented launch exposes the dashboard AND its Ollama proxy to the
#      LAN. We never run main.py directly; uvicorn is pointed at main:app with
#      --host 127.0.0.1, which bypasses that __main__ block entirely and needs
#      no edit to third-party source.
#   2. /api/auth/setup is unauthenticated until a password exists, so whoever
#      reaches the port first claims the instance. On loopback that window is
#      local-only, which is the whole reason for (1).
#   3. service/install-windows.ps1 requires Administrator and silently winget-
#      installs NSSM as an auto-start service. Not run: administrator changes
#      are gated, and a monitoring tool does not need to be a system service.
#
# Its own venv, not the training venv: fastapi/uvicorn/bcrypt have no business
# in the environment a QLoRA run depends on.
set -eu
ROOT=/mnt/d/LLM-Tools/ollama-monitor
SRC=$ROOT/src
VENV=$ROOT/venv
REV=${OM_REV:-main}

mkdir -p "$ROOT"
if [ -d "$SRC/.git" ]; then
  echo "src already present; fetching"
  git -C "$SRC" fetch --depth 1 origin "$REV"
  git -C "$SRC" checkout FETCH_HEAD
else
  git clone --depth 1 https://github.com/Jamalianpour/ollama-monitor.git "$SRC"
fi
echo "pinned_commit=$(git -C "$SRC" rev-parse HEAD)"

# The venv lives on /mnt/d deliberately: this is a tool, not the training
# environment, and C: is the fullest drive. DrvFs cannot hold a venv's exec
# bits, so the interpreter is invoked by path rather than through bin/activate.
python3 -m venv --without-pip "$VENV" 2>/dev/null || true
rm -rf "$VENV"
python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$SRC/backend/requirements.txt"
echo "=== installed ==="
"$VENV/bin/python" -m pip list --format=freeze | grep -Ei 'fastapi|uvicorn|httpx|psutil|bcrypt'
echo "=== import check (no server started) ==="
cd "$SRC/backend" && "$VENV/bin/python" -c "
import sys; sys.path.insert(0,'.')
import main
print('app_title=' + main.app.title)
print('routes=' + str(len(main.app.routes)))
import config
print('servers=' + str(config.SERVERS))
print('log_paths=' + str([str(p) for p,_ in config.LOG_PATHS]))
"
