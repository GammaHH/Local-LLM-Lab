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
| Q4D-E007 | 2026-12-12 | Does the resource guard stop a run and clean up? | PASS: RAM trip and commit trip (98.5% within 4 s of start) both ABORTED, server pid gone, port free, none left |
| Q4D-E008 | 2026-12-12 | `--cpu-moe --fit off`, ctx 2048 | ABORTED by guard (page-file writes). Before that: load 6.6 s, 12.6 tok/s, VRAM 4.9 GB, commit 74%. Available RAM fell 15.8 to 3.1 GB as mapped experts were read |
| Q4D-E009 | 2026-12-12 | `--n-cpu-moe 22 --fit off`, ctx 2048 | ABORTED: available RAM 2.2 GiB. VRAM 14.4 GB, commit 49 GB; RAM fell 17.6 to 2.2 GB during load |
| Q4D-E010 | 2026-12-12 | `--n-cpu-moe 19`, ctx 1024, ub/b 128 | ABORTED: available RAM 2.6 GiB. VRAM 15.4 GB. Same pattern; page-outs stayed low |

| Q4D-E011 | 2026-12-12 | UD-Q2_K_XL, `--n-cpu-moe 6` | ABORTED: Available RAM 2.98 GiB at load (no trim) |
| Q4D-E012 | 2026-12-12 | same with `--trim-load` | ABORTED: commit 92.3% (VRAM 14.3 GB counts as commit). Trim kept Available RAM at 14-15 GB |
| Q4D-E013 | 2026-12-12 | Q2_K_XL `--n-cpu-moe 14`, ctx 4096 | FAIL (harness): 5217-token prompt exceeds ctx 4096. Short runs 37-42 tok/s |
| Q4D-E014 | 2026-12-12 | Q2_K_XL `--n-cpu-moe 14`, ctx 8192 | ABORTED: commit 90.3% during behaviour checks (not a sustained figure) |
| Q4D-E015 | 2026-12-12 | **Q2_K_XL `--n-cpu-moe 18`, ctx 8192** | **PASS**: 33-35 tok/s, TTFT 0.41-0.81 s, 5217-token prompt 8.2 s, zh-TW/JSON/tool call pass, commit max 88.4%, page-outs 0 |
| Q4D-E016 | 2026-12-12 | **Q3_K_XL `--n-cpu-moe 22`, ctx 8192** | **PASS**: 25-28 tok/s, TTFT 0.50-1.2 s, long prompt 11.6 s, behaviour pass, commit max 89.8% (tight) |
| Q4D-E017 | 2026-12-12 | Q4_K_XL `--n-cpu-moe 28`, ctx 8192 | ABORTED at the long prompt: page-ins with 4.9 GiB RAM free. Short-prompt 17-21 tok/s is not sustainable performance |

| Q4D-E018 | 2026-12-12 | Q2_K_XL `--n-cpu-moe 18 --cache-ram 0`, ctx 8192, quality set | **PASS**: 24/24 (arithmetic 6/6, reading 4/4, logic 3/3, extraction 3/3, zh-TW 4/4, tool call 4/4); 35.5 tok/s, long prompt 6.6 s, commit steady at 86.6% |
| Q4D-E019 | 2026-12-12 | Q3_K_XL `--n-cpu-moe 22 --cache-ram 0` | ABORTED at load: commit 90.1% in a transient with VRAM only 1.5 GB (margin is about 1 point) |
| Q4D-E020 | 2026-12-12 | **Q3_K_XL `--n-cpu-moe 24 --cache-ram 0`, quality set** | **PASS**: 24/24; 25-28 tok/s, long prompt 11.8 s, commit max 86.4% |
| (note) | | Prompt cache | llama-server's default `--cache-ram 8192` made commit creep from 85% to 90% over about 40 requests (E014, run before the fix); `--cache-ram 0` holds it flat. Used from E018 on |

| Q4D-E021 | 2026-12-12 | Quality set v2 (39 items: easy 24 + 13 hard multi-step + 2), temp 0, no thinking, ctx 8192 (Q4 at 4096, short prompts only) | Q4_K_XL (ncmoe 28) 36/39, hard 12/13; Q3_K_XL (24) 36/39, hard 10/13; IQ3_XXS (23) 34/39, hard 9/13; Q2_K_XL (18) 34/39, hard 8/13. One run each, so single-item differences are noise; the ordering of the hard set is the signal |
| Q4D-E022 | 2026-12-12 | Speed, same probe, `--cache-ram 0`: Q2 33-35 tok/s, Q3 25-28, IQ3 22-30 (28-30 short), Q4 13-18 tok/s short prompts and cannot hold the 5217-token prompt inside the guard (E017) | |
| Q4D-E023 | 2026-12-12 | Context actually filled, Q2_K_XL, needle at the middle | 16K (16361 tok): TTFT 19 s, found; 32K (34599 tok, ncmoe 26): 72.9 s, found, commit 85.4%; 64K (71378 tok, ncmoe 30): 171 s, found, commit 87.9%; 128K (144938 tok, ncmoe 34): 423 s, found, commit 89.1% (at the limit). ncmoe 18 aborted at 32K/64K on commit (E-fill32000-b). Prefill runs about 340-860 tok/s, falling with length |
| Q4D-E024 | 2026-12-12 | MTP A/B, Q2_K_XL, ncmoe 27, `--spec-type draft-mtp --spec-draft-n-max 2`, Q8_0 draft | A (off): 27.8-28.2 tok/s, quality 34/39. B (on): 36.4-39.1 tok/s (+31-39%), draft acceptance 65-100%, quality 35/39, commit 85% vs 81%. At ncmoe 22 MTP aborted on commit (draft adds about 2 GB VRAM). The probe's zh-TW check flagged B because its list held 存, which is valid Traditional: checker bug, fixed; B's text has no simplified-only characters |

The first 24-item quality set saturated (both quants 24/24), so it shows no gross damage but cannot rank them. A harder set is needed before a quant is recommended.

Same runtime (b13171), prompts, temperature 0, ctx 8192 and probe for E015-E017; `--n-cpu-moe` differs only to keep VRAM near 11 GB, which the commit limit forces (VRAM allocations count toward Windows commit; baseline commit is 66% of a 55.7 GB limit with nothing of ours running). `--trim-load` empties the server's working set while loading so uploaded weights do not look like RAM pressure; clean file pages cost nothing to drop.

Reading of E008-E010: the 24.7 GB main shard needs about 25 GB between VRAM (about 14.5 GB usable) and RAM, and this machine offers about 16 GB RAM free with its other load. Mapped file pages stay in the working set, so Available RAM falls even though pages are clean. The engram shard (11.5 GB) is not the cause: reads are lazy. Not a fit for the guard's 3 GiB floor; the quant is too large for this machine at its current background load.
