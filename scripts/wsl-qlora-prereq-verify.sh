#!/bin/sh
set -eu
VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
. "$VENV/bin/activate"
export HF_HOME="${HF_HOME:-/mnt/d/LLM-Models/hf}"
export MIMO_REPO=XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B
export MIMO_REV=1f09ddcc1a0ea45751ae0dfe2af20d533168c46f
python /mnt/d/Local-LLM-Lab/scripts/wsl_qlora_prereq_verify.py
