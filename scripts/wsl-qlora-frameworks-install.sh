#!/bin/sh
# Install the QLoRA framework stack into the existing venv.
#
# Approved 2026-12-03. Installs into the venv already built and verified at
# $HOME/.venvs/local-llm-lab; does not touch torch, which is pinned at
# 2.11.0+cu128 and already proven to execute Blackwell kernels. --no-deps is
# deliberately NOT used, but torch is pre-listed so a resolver cannot decide to
# replace it with a different build.
set -eu
VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
. "$VENV/bin/activate"

echo "=== torch before ==="
python -c 'import torch; print(torch.__version__, torch.version.cuda)'
TORCH_BEFORE=$(python -c 'import torch; print(torch.__version__)')

# HF caches go to D:. The WSL disk sits on C:, which is the fullest drive, and
# a 19 GB checkpoint plus its conversion artifacts would not fit comfortably.
export HF_HOME="${HF_HOME:-/mnt/d/LLM-Models/hf}"
mkdir -p "$HF_HOME"
echo "HF_HOME=$HF_HOME"

python -m pip install --upgrade \
  "transformers" "accelerate" "peft" "bitsandbytes" "datasets" "safetensors" \
  "sentencepiece" "protobuf" "huggingface_hub[hf_transfer]"

echo "=== versions ==="
python - <<'PY'
import importlib
for m in ("torch","transformers","accelerate","peft","bitsandbytes","datasets",
          "safetensors","huggingface_hub","numpy"):
    try:
        mod=importlib.import_module(m)
        print(f"{m}={getattr(mod,'__version__','?')}")
    except Exception as e:
        print(f"{m}=IMPORT_FAILED {type(e).__name__}: {e}")
PY

TORCH_AFTER=$(python -c 'import torch; print(torch.__version__)')
if [ "$TORCH_BEFORE" != "$TORCH_AFTER" ]; then
  echo "FAIL: torch changed from $TORCH_BEFORE to $TORCH_AFTER"
  exit 1
fi
echo "torch unchanged: $TORCH_AFTER"
