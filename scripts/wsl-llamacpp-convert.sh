#!/bin/sh
# Convert the untrained checkpoint to GGUF, for the stage 3 round-trip control.
#
# F16, not a quantised format, and that choice is the whole point. Stage 3 asks
# whether *conversion* preserves behaviour; converting straight to Q4 would mix
# conversion loss with quantisation loss and a mismatch would be unattributable.
# Quantisation is a separate question for a separate run.
#
# llama.cpp's converter registers Qwen3_5ForConditionalGeneration in
# conversion/qwen.py, which was checked before anything was downloaded.
#
# Nothing here touches an existing Ollama model. The import, if it happens, uses
# its own experimental tag.
set -eu

VENV="${LLMLAB_VENV:-$HOME/.venvs/local-llm-lab}"
TOOLS=/mnt/d/LLM-Tools
LCPP=$TOOLS/llama.cpp
REV=1f09ddcc1a0ea45751ae0dfe2af20d533168c46f
SRC="/mnt/d/LLM-Models/checkpoints/MiMo-V2.6-Distill-Qwen-9B@${REV}"
OUTDIR=/mnt/d/LLM-Models/gguf
OUT="$OUTDIR/MiMo-V2.6-Distill-Qwen-9B-untrained-f16.gguf"

mkdir -p "$TOOLS" "$OUTDIR"

# A shallow clone: only the conversion scripts are needed, not the git history
# and not the C++ build. Pinned to a commit so a later re-run converts with the
# same code.
if [ -d "$LCPP/.git" ]; then
  echo "llama.cpp already present"
else
  git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "$LCPP"
fi
echo "llamacpp_commit=$(git -C "$LCPP" rev-parse HEAD)"

. "$VENV/bin/activate"
# gguf-py is vendored in the repo; install its requirements only.
python -m pip install --quiet --upgrade "gguf" "mistral-common" 2>/dev/null || \
  python -m pip install --quiet --upgrade "gguf"

echo "=== free space before ==="
df -BG /mnt/d | tail -1

if [ -f "$OUT" ]; then
  echo "output already exists: $OUT"
else
  cd "$LCPP"
  # NO_LOCAL_GGUF unset so the vendored gguf-py is used, matching the repo commit.
  python convert_hf_to_gguf.py "$SRC" \
    --outfile "$OUT" \
    --outtype f16
fi

echo "=== result ==="
ls -l "$OUT"
du -sh "$OUT"
df -BG /mnt/d | tail -1
