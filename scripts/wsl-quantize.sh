#!/bin/sh
# Quantise the verified F16 GGUF down the precision ladder.
#
# From the F16, not from the checkpoint: it is the artifact stage 3 proved
# round-trips, so every quantisation here inherits a verified provenance, and
# nothing is re-downloaded or re-converted.
#
# F16 itself is preserved as the reference. Q8_0 first because it is the
# highest precision likely to fit entirely in 16 GB; Q6_K and Q4_K_M follow for
# the longer contexts.
#
# llama-quantize is built CPU-only -- quantisation needs no CUDA -- with the
# build tree on ext4 rather than DrvFs.
set -eu

IN=/mnt/d/LLM-Models/gguf/MiMo-V2.6-Distill-Qwen-9B-untrained-f16.gguf
BIN=/home/lhh/llama-build/bin/llama-quantize
OUTDIR=/mnt/d/LLM-Models/gguf
THREADS=$(nproc)

export LD_LIBRARY_PATH=/home/lhh/llama-build/bin

for Q in Q8_0 Q6_K Q4_K_M; do
  OUT="$OUTDIR/MiMo-9B-untrained-$Q.gguf"
  if [ -f "$OUT" ]; then
    echo "exists, skipping: $OUT"
    continue
  fi
  echo "=== quantising to $Q ==="
  "$BIN" "$IN" "$OUT" "$Q" "$THREADS" 2>&1 | tail -4
  SIZE=$(stat -c %s "$OUT")
  echo "$Q done: $(awk "BEGIN{printf \"%.2f\", $SIZE/1073741824}") GB"
done

echo "=== all outputs ==="
ls -l "$OUTDIR"/*.gguf | awk '{printf "%8.2f GB  %s\n", $5/1073741824, $9}'
df -BG /mnt/d | tail -1
