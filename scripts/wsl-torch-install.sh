set -e
VENV="$HOME/.venvs/local-llm-lab"
echo "=== create venv at $VENV (ext4, not /mnt/d: DrvFs breaks exec bits and symlinks, and import latency matters) ==="
python3 -m venv "$VENV"
. "$VENV/bin/activate"
python -m pip install --quiet --upgrade pip
echo "pip=$(python -m pip --version)"
echo "python=$(python --version 2>&1) at $(command -v python)"
echo "=== available torch versions on the cu128 index ==="
python -m pip index versions torch --index-url https://download.pytorch.org/whl/cu128 2>&1 | head -5 || echo "index query unsupported; continuing"
echo "=== install torch (cu128: the first CUDA line with Blackwell sm_120 support) ==="
python -m pip install torch --index-url https://download.pytorch.org/whl/cu128 2>&1 | tail -15
echo "=== installed ==="
python -m pip list 2>/dev/null | grep -Ei 'torch|nvidia-cu|triton' | head -20