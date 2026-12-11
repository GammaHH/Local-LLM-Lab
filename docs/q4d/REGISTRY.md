# Q4D registries

## Hardware profiles

| Id | GPU | VRAM | RAM | CPU | Model disk | Status |
| --- | --- | --- | --- | --- | --- | --- |
| desktop-5060ti | RTX 5060 Ti, driver 621.24 | 16311 MiB | 31.7 GB | i7-14700 | NVMe ADATA LEGEND 900, 376 GB free | measured 2026-12-11 |
| laptop-4050 | RTX 4050 Laptop | 6 GB | 48 GB | — | — | stated by the user, not measured |

At preflight the desktop had 8.7 GB RAM free and 2.2 GB VRAM in use by other
programs, so measurements must record both.

## Model registry

| Id | Source | Revision | Licence | Role |
| --- | --- | --- | --- | --- |
| Qwen4-35B-A3B UD-Q4_K_XL | `unsloth/Qwen4-35B-A3B-GGUF` | `3260a77d` | apache-2.0 | primary research candidate |
| Qwen4 MTP Q8_0 | same | same | apache-2.0 | speculative decoding trial |
| `awakenedsniper78/qwen3.8-coder` | Ollama | `7b0f9578a2b0` | see TRAINING.md | current Developer, comparison and fallback |
| `mimo-v2.6:9b-q4_K_M` | Ollama | `cc58eacf0e3e` | see TRAINING.md | current QC |

Files live under `D:\LLM-Models\gguf\Qwen4-35B-A3B@3260a77d\`.

## Runtime registry

| Id | Version | Path | Role |
| --- | --- | --- | --- |
| llama.cpp CUDA 13.5 | `b13171` | `D:\LLM-Tools\llama.cpp-bin\` | Q4D primary |
| Ollama | 0.40.21 | system | existing models, fallback; unchanged |

## Experiment registry

| Id | Date | Question | Verdict |
| --- | --- | --- | --- |
| Q4D-E001 | 2026-12-11 | Does the relay launch leave a live session? | PASS with a stand-in; real-agent continuation unproven |
| Q4D-E002 | 2026-12-11 | Do real agents start, resume and hand over (isolated workspace)? | PASS 6/6 after two permission stalls were fixed |
| Q4D-E003 | 2026-12-11 | Failed launches and completed task | PASS: backoff, circuit open, no restart; backoff clock skipped by the test |
| Q4D-E004 | 2026-12-12 | Is Codex 0.177.1 still compatible? | PASS: start, resume, handover |
| Q4D-E005 | 2026-12-12 | Does UD-Q4_K_XL run on the desktop with all layers on GPU? | PARTIAL: behaviour PASS, 3.9–4.4 tok/s with heavy paging |
| Q4D-E006 | 2026-12-12 | Which `--n-cpu-moe` (24/28/41) avoids paging? | BLOCKED: stopped for low memory; ncmoe24 run marked INVALID |
