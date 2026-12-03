#!/bin/sh
set -eu
VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
. "$VENV/bin/activate"
export HF_HOME=/mnt/d/LLM-Models/hf
export MIMO_REV=1f09ddcc1a0ea45751ae0dfe2af20d533168c46f
export MIMO_DEST="/mnt/d/LLM-Models/checkpoints/MiMo-V2.6-Distill-Qwen-9B@${MIMO_REV}"
export ROUNDTRIP_OUT=/mnt/d/LLM-Models/roundtrip/hf-side.json
python /mnt/d/Local-LLM-Lab/scripts/wsl_mimo_load_probe.py
