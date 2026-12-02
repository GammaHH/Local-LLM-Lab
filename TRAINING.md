# TRAINING — QLoRA feasibility, pipeline and pilot plan

Written 2026-12-03. Covers phases 4–6 of the current cycle: whether weight-level
training is possible on this machine, what the pipeline must look like, and the
smallest pilot worth running.

**Nothing in this document has been executed.** No checkpoint was downloaded, no
framework installed, no training started. Everything below is a verified finding
or a costed proposal awaiting approval. Status vocabulary is in
[CLAUDE.md](CLAUDE.md); machine state is in
[agent-env/manifests/latest-env-manifest.json](agent-env/manifests/latest-env-manifest.json).

## Phase 4 — feasibility

### The two deployed models are not trainable artifacts

Read from the GGUF headers with `scripts/gguf_meta.py`, which parses the
metadata block only and never loads tensor data. Both are quantised GGUF
inference files. **Neither can serve as a training checkpoint** — this was
checked rather than assumed, and it is the single most important finding here.

| | QC model | Developer model |
| --- | --- | --- |
| Ollama tag | `mimo-v2.6:9b-q4_K_M` | `awakenedsniper78/qwen3.8-coder:latest` |
| GGUF `general.name` | MiMo V2.6 Distill Qwen 9B | Qwen3.8-27B |
| Parameters | 9.0 B | 27.3 B |
| Quantisation | `Q4_K_M` | **`IQ3_XXS`** — roughly 3-bit |
| Architecture | `qwen35` | `qwen35` |
| Blocks | 32 | 65 |
| Embedding length | 4,096 | 5,120 |
| Heads (Q / KV) | 16 / 4 | 24 / 4 |
| Key / value length | 256 | 256 |
| `full_attention_interval` | 4 | 4 |
| `recurrent_layers` | present, 32 entries | absent |
| Context length | 262,144 | 262,144 |
| Declared licence | **MIT** | **Apache-2.0** |
| Tensor count | 427 | 866 |
| Vision projector | CLIP, 456.01 M params | none in the GGUF |

Two things worth noting beyond the table. The developer model is a **community
re-upload** that declares no licence through `ollama show`; the Apache-2.0 above
comes from the GGUF header, where `general.quantized_by` is `Unsloth` and the
base model is recorded as `Qwen/Qwen3.8-27B`. And `IQ3_XXS` is an aggressive
i-quant, so the deployed developer model is already a lossy artifact — any
measured "improvement" against it must not be confused with improvement of the
underlying weights.

### Original trainable checkpoints

| Target | Hugging Face repo | Licence | Relation |
| --- | --- | --- | --- |
| QC model, as deployed | `XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B` | MIT | SFT of Qwen3.5-9B. Ollama pins revision `1f09ddcc1a0ea45751ae0dfe2af20d533168c46f` |
| QC model, clean base | `Qwen/Qwen3.5-9B` | Qwen licence — **unverified, check before use** | Parent of the above |
| Developer model | `Qwen/Qwen3.8-27B` | Apache-2.0 | Official; released 2026-08-14 |

Both official cards load through Transformers with `AutoModelForMultimodalLM`
and `AutoProcessor`, pipeline tag `image-text-to-text`. **Both targets are
multimodal, not text-only.** The MiMo card states no minimum Transformers
version, no `trust_remote_code` requirement and no maximum context length, and
links no training code; it offers the checkpoint "as a starting point for open
research in agentic reinforcement learning". The Hub lists 8 adapters and 37
finetunes derived from it, so LoRA on this checkpoint is demonstrably done, but
**no official or Unsloth fine-tuning recipe exists for it.**

### 16 GB settles the model choice

| | 9 B QLoRA | 27 B QLoRA |
| --- | ---: | ---: |
| 4-bit NF4 weights | ~4.5 GB | ~13.7 GB |
| Quantisation metadata | ~0.6 GB | ~1.6 GB |
| Vision tower, frozen, 4-bit | ~0.3 GB | n/a |
| LoRA params + grads + AdamW state (r=16) | ~0.6 GB | ~1.4 GB |
| Activations, grad-checkpointed, seq 2048, batch 1 | ~1.5 GB | ~3.5 GB |
| CUDA context and fragmentation | ~1.0 GB | ~1.0 GB |
| **Estimated peak** | **~8.5 GB** | **~21 GB** |
| Fits 14.3 GB free VRAM | **yes, with headroom** | **no** |

These are first-principles estimates, not measurements, and are to be replaced
by a measured figure from the pilot. They agree with the published guidance:
third-party sources put 27 B QLoRA at a 22–24 GB floor and call 48 GB the
comfortable single-card zone, and Unsloth has published no official training
figure for the 27 B at all. Its ~17–19 GB number is **inference**, not training.

**Conclusion: the 9 B is the pilot. The 27 B is out of reach for weight-level
training on this GPU and should not be attempted here.** Improving the developer
agent stays a prompt-and-skill problem, or moves to rented hardware, which needs
its own approval.

### Frameworks

Everything in the training stack is Linux-only in practice, so training runs in
WSL. The distro is ready — `/dev/dxg`, `libcuda.so.1`, `cuInit` succeeded,
CUDA driver API 13050 — but carries **no `pip3` and no `ensurepip`**, so
`python3-pip` and `python3-venv` must be installed before anything else.

| Option | Assessment |
| --- | --- |
| **PEFT + Transformers + bitsandbytes + TRL** | The conservative choice. Supports arbitrary architectures through Transformers, so a `qwen35` hybrid-attention multimodal model is most likely to load. Recommended for the pilot. |
| **Unsloth** | Faster and lower-memory, and it already packages this model family — it quantised the deployed 27 B. But its speedups come from per-architecture patches, and no Unsloth path for `mimo_v2` / `qwen35` recurrent layers was found. Worth trying second, after a PEFT baseline exists. |
| Axolotl / LLaMA-Factory | Config-driven wrappers over the same libraries. More moving parts, no capability the pilot needs. |
| Direct `torch` training loop | Rejected — reimplements what PEFT does correctly. |

**Blackwell constraint:** the RTX 5060 Ti is `sm_120`. It needs a PyTorch build
on CUDA 12.8 or newer; older wheels will install and then fail at the first
kernel launch. The wheel index must be chosen deliberately, and the first
checkpoint of the pilot is a one-tensor matmul proving the GPU is usable.

### Disk, and a trap in the numbers

WSL reports 955 GB available on `/`, and that figure is misleading. The distro
lives in a sparse virtual disk at
`C:\Users\Owner\AppData\Local\wsl\{541a65c1-…}\ext4.vhdx`, currently 1.54 GB,
and **C: has only 134.7 GB free.** That is the real ceiling. D: has 437.1 GB.

So the Hugging Face cache must live on D: via `HF_HOME=/mnt/d/Local-LLM-Lab/models/hf`
rather than filling C:. Budget for the pilot: ~19 GB for the BF16 9 B
checkpoint, ~6 GB if a pre-quantised 4-bit repo is used instead, a few hundred
MB per adapter, ~19 GB for a merged BF16 export and ~6 GB for its GGUF
quantisation. Call it **55 GB on D:** to do the pilot end to end.

Host RAM is 31.7 GB, of which WSL takes half by default — 15,838 MB measured.
Loading a BF16 9 B checkpoint to quantise it on the fly peaks above that, so
either raise the WSL allocation to ~24 GB in `~/.wslconfig` or download a
pre-quantised 4-bit repo. The second is cheaper and is the recommendation.

### Adapter export back to Ollama

The path is: PEFT adapter → merge to BF16 → `convert_hf_to_gguf.py` from
llama.cpp → quantise → `ollama create` with a new tag.

Two risks, both unverified:

1. Ollama 0.40.19 runs `qwen35` GGUF today, so llama.cpp understands the
   architecture. Whether its converter handles the **multimodal projector and
   the 32 `recurrent_layers`** is unknown and must be tested on the unmodified
   checkpoint *before* any training, so a conversion failure is never mistaken
   for a training failure.
2. The deployed model carries Ollama-side `renderer mimo-v2.6` and
   `parser qwen3.5` metadata. A self-converted GGUF will not have them, so the
   chat template may not match and evaluation could regress for reasons that
   have nothing to do with the adapter. The Modelfile must reproduce the
   template explicitly, and a **no-op control** — convert and re-import the
   untrained checkpoint, then re-run evaluation — is required to separate
   conversion loss from training effect.

Nothing overwrites the existing tags. Exports take a new name such as
`mimo-v2.6-agent:9b-pilot-<run-id>`.

## Phase 5 — pipeline requirements

### The capability targets are already measured

The brief's targets map onto fields `scripts/parse-benchmark.mjs` already emits,
which is why trajectory scoring does not need to be invented:

| Target capability | Existing signal in `metrics.json` |
| --- | --- |
| Reduced redundant tool calls | `toolCalls.shellCommandsUnique` vs `toolCalls.shellCommandEvents` |
| Bounded filesystem exploration | `redundantReads.pathsReadMoreThanOnce`, with per-path detail |
| Tool failure recovery | `failedCommands.count` and `failedCommands.detail` |
| Evidence-based verification | `acceptance.checks`, and `jarIdentity` — credit only when the hash quoted belongs to the build named |
| Deterministic tool selection | `constraintViolations`, `eventTypeHistogram` |
| Accurate reporting of limitations | `acceptance.checks` entries covering BLOCKED handling |
| Answer-key contamination | `runValid`, `invalidReasons` |

`benchmarks/summary.json` already aggregates these per run and marks invalid runs
distinctly. It is the training-data selection filter and the regression-evaluation
input, not just a report.

### What must be built

Not yet built. Listed so the work is costed, in dependency order.

1. **Dataset builder** — walks `agent-env/runs/*/events.jsonl`, emits one JSONL
   record per trajectory with the metrics above attached. Refuses any run with
   `runValid: false`, by construction rather than by convention.
2. **Trajectory curation** — successful trajectories kept as-is; failures kept
   **with a correction**, since a failure plus its repair is the signal for
   recovery behaviour. Teacher-authored corrections are labelled as such and
   never silently mixed with model-generated ones.
3. **Train/eval isolation** — the evaluation set is frozen and hashed before any
   training, and lives **outside the working root of any agent under test**. This
   project has already had one answer-key contamination; the scorer's
   invalidation check stays the backstop.
4. **Versioning and hashes** — SHA-256 for every dataset file, the eval set, each
   adapter checkpoint and the base checkpoint, recorded in the run record
   alongside git commit, framework versions, CUDA version, seed, LoRA config and
   prompt hash, exactly as the benchmark harness already does.
5. **Loss and resource tracking** — step loss, learning rate, grad norm, and
   `nvidia-smi` VRAM sampled on a fixed interval, to a per-run JSONL. No
   external tracker: nothing leaves the machine.
6. **Regression evaluation** — the frozen eval set run against base and adapter
   under identical decoding parameters and seeds. An efficiency gain with an
   accuracy regression is PARTIAL, never PASS.
7. **Rollback** — adapters are additive, so rollback is "do not load the
   adapter". The Ollama tags of the deployed models are never overwritten; the
   rollback instruction is to delete the new tag. To be written down and
   verified, like the V2 skill rollback was.

### Scope discipline

General agent capability only. No Slimefun or OB-SF domain knowledge is to be
trained in — which means the existing benchmark, whose task is a Slimefun
furnace proof, is a source of *behavioural* trajectories only, and its
domain content must be stripped or abstracted during dataset construction. This
is a real tension in reusing the existing runs and is flagged rather than
resolved: four trajectories from one domain task is in any case far too little
data, so new general-purpose tasks are needed regardless.

## Phase 6 — the smallest meaningful pilot

Proposed, not started. Each stage produces evidence and can be abandoned without
affecting the next.

| Stage | What it proves | Cost |
| --- | --- | --- |
| 0 | `python3-pip`, `python3-venv` in WSL; a venv on D: | minutes, ~100 MB |
| 1 | PyTorch on CUDA 12.8+ runs a matmul on `sm_120` | ~3 GB download |
| 2 | The unmodified 4-bit checkpoint loads and generates in WSL | ~6 GB download |
| 3 | GGUF round-trip of the **untrained** checkpoint and re-import to a new Ollama tag — the conversion control | ~25 GB disk |
| 4 | A LoRA attaches and 20 steps run on a toy set, with measured peak VRAM | under an hour |
| 5 | A real adapter on the curated set, with the frozen eval run before and after | to be estimated after stage 4 |

Stage 3 before stage 4 is deliberate: it is cheaper to discover that this
architecture will not round-trip to GGUF than to discover it after training.

### Approvals needed before anything runs

Per the brief, each of these is a stop:

- **Downloading large checkpoints** — stage 2 onwards, ~6 GB minimum, ~55 GB for
  the full pilot, on D:.
- **Starting weight-level training** — stage 4 onwards.
- **Installing heavyweight infrastructure** — PyTorch and the CUDA runtime in
  WSL, around 3–5 GB; and separately Docker, which M1/M2 need and which does not
  exist on this machine.
- **Administrator-level changes** — the `~/.wslconfig` edit for mirrored
  networking or a larger memory allocation, and the optional NSSM service for
  ollama-monitor. Neither has been made.
- **Paid cloud services** — none proposed. The only thing that would need them is
  27 B training, which is recommended against.

### Standing constraints

Existing inference models are never overwritten. Training and benchmarking never
share the GPU with another workload. Failed and contaminated runs are preserved
and marked invalid, never deleted. Benchmark ground truth stays outside any
agent's working root. A benchmark score is not an improvement claim.
