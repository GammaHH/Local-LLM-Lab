#!/bin/sh
# Download the pinned MiMo 9B training checkpoint to D:.
#
# Stage 2, approved 2026-12-03. The revision is pinned to the same commit the
# deployed Ollama model records, so the trainable checkpoint and the inference
# model are provably the same weights. No Ollama model is touched.
#
# 18.85 GB, not the ~6 GB estimated: the model is multimodal and no trainable
# 4-bit repo of it exists. Substituting the Qwen base would have hit 6 GB and is
# forbidden, so the real artifact is downloaded and the overrun is reported.
set -eu
VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
. "$VENV/bin/activate"

REPO=XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B
REV=1f09ddcc1a0ea45751ae0dfe2af20d533168c46f
DEST=/mnt/d/LLM-Models/checkpoints/MiMo-V2.6-Distill-Qwen-9B@${REV}

export HF_HOME=/mnt/d/LLM-Models/hf
export HF_HUB_ENABLE_HF_TRANSFER=1
mkdir -p "$DEST"
echo "dest=$DEST"
df -BG /mnt/d | tail -1

python - <<PY
import os
from huggingface_hub import snapshot_download
p = snapshot_download(
    repo_id="$REPO",
    revision="$REV",
    local_dir="$DEST",
    max_workers=4,
)
print("downloaded_to=" + p)
PY
echo "=== on-disk size ==="
du -sh "$DEST"
find "$DEST" -maxdepth 1 -type f -printf '%10s  %p\n' | sort -rn | head -20
