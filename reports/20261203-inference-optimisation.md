# Inference optimisation — RTX 5060 Ti 16 GB

2026-12-03. Measured on the untrained checkpoint, quantised from the F16 GGUF
that stage 3 proved round-trips, so every level here inherits a verified
provenance. Nothing was re-downloaded and nothing was re-converted.

## The answer

**Q8_0 at a 128,000-token context runs entirely on the GPU** — 0% CPU, 100%
GPU, 11,389 MiB of 16,311, leaving **4.9 GB spare**. That is the
highest-precision configuration capable of sustained full-GPU inference on this
card.

F16 is not a candidate and did not need measuring: at 16.69 GB the weights
alone exceed the card's 16,311 MiB before any KV cache. That is arithmetic, not
an experiment.

## Measured

Flash attention on, KV cache `q4_0` — the machine's pre-existing settings, not
changes made here. Greedy decoding, `seed 20261203`, identical prompts.

| Level | ctx | Placement | VRAM MiB | Prefill tok/s | Gen tok/s | Tool call vs F16 |
| --- | --- | --- | --- | --- | --- | --- |
| **Q8_0** | 8,192 | 100% GPU | 9,871 | 3,304 | 45.7 | **exact** |
| **Q8_0** | 32,768 | 100% GPU | 10,087 | 3,362 | 45.8 | **exact** |
| **Q8_0** | **128,000** | **100% GPU** | **11,389** | **3,333** | **45.6** | **exact** |
| Q6_K | 128,000 | 100% GPU | 9,557 | 2,678 | 57.9 | exact |
| Q4_K_M | 8,192 | 100% GPU | 6,687 | 2,954 | 71.1 | exact |
| Q4_K_M | **128,000** | **100% GPU** | **8,205** | 2,915 | 70.6 | **exact** |

Every level reached 128K without spilling, so escalation never had to stop.

## Three things worth explaining

**Context is almost free on this model.** Q8_0 grew by only **1,518 MiB going
from 8K to 128K** — 120,000 extra tokens for 1.5 GB. Two reasons compound:
the architecture is hybrid, so only **8 of 32 layers hold a KV cache at all**
(the other 24 are SSM/linear attention with constant state), and the server's
KV cache is already `q4_0`. Without knowing that second fact these numbers
would be inexplicable, which is why reading the running server's configuration
mattered more than reading the repository.

**Q8_0 prefills *faster* than Q4_K_M** (3,333 vs 2,915 tok/s), which inverts
the usual expectation. Prefill is compute-bound, and Q8_0 has the cheapest
dequantisation path — a flat 8-bit scale — while K-quants unpack superblocks.
Q6_K is slowest of the three at 2,678. Generation behaves normally and is
bandwidth-bound: 70.6 > 57.9 > 45.6 as the weights shrink.

**Quantisation did not damage the tool-call format at any level.** Q4_K_M at
128K still emits byte-identical
`<tool_call><function=read_file><parameter=path>/tmp/a.txt</parameter></function></tool_call>`.
That was checked rather than assumed, because a model can stay fluent while
losing a structured output format, and that loss is invisible in a perplexity
number.

## Recommended configurations

| Purpose | Choice | Why |
| --- | --- | --- |
| **Research evaluation** | **Q8_0, 128K** | Highest precision that stays on the GPU. 45.6 tok/s is ample for scored benchmark runs, and fidelity is the point |
| **Everyday agent deployment** | **Q4_K_M, 128K** | **55% faster generation** at 70.6 tok/s with tool calls still byte-exact, and 8.2 GB leaves the card free for other work |
| Middle ground | Q6_K, 128K | 57.9 tok/s, 9.6 GB. Choose only if Q4_K_M ever shows an accuracy regression — its prefill is the slowest of the three |

## Inference feasibility is not training feasibility

These must not be conflated. Inference holds weights plus a KV cache. Training
additionally holds activations, gradients and optimizer state, and the KV-cache
economy above does not apply to a training forward/backward pass.

| | Inference | QLoRA training |
| --- | --- | --- |
| Weights | Q8_0, 9.0 GB | NF4, 7.7 GB measured |
| Peak measured | 11.4 GB at 128K | 10.4 GB at *inference* peak |
| Usable sequence length | **128,000** | **4,096 planned** |

A 128K context serves beautifully here and remains impossible to train at. The
training budget stays as recorded in `configs/qlora-pilot.json`.

## Preserved

`mimo-v2.6:9b-q4_K_M` (`cc58eacf0e3e`) and
`awakenedsniper78/qwen3.8-coder:latest` (`7b0f9578a2b0`) untouched, digests and
timestamps unchanged. The F16 reference is kept as
`mimo-untrained-f16:exp-roundtrip`. No Ollama server setting was changed. New
tags are all `mimo-untrained:exp-*` and removing them is the entire rollback.

Disk: the three quantised GGUFs cost 20.4 GB on D: (402 GB free) and their
Ollama blobs 22.6 GB on C: (89.4 GB free).
