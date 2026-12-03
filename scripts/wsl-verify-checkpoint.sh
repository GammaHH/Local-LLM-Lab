#!/bin/sh
set -eu
VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
. "$VENV/bin/activate"
export MIMO_REV=1f09ddcc1a0ea45751ae0dfe2af20d533168c46f
export MIMO_DEST="/mnt/d/LLM-Models/checkpoints/MiMo-V2.6-Distill-Qwen-9B@${MIMO_REV}"
python /mnt/d/Local-LLM-Lab/scripts/wsl_verify_checkpoint.py
