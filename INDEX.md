# INDEX — research artifact locations

Where everything from the Local Agent Environment V2 work lives. Rules are in
[CLAUDE.md](CLAUDE.md); state and next actions in [HANDOFF.md](HANDOFF.md).

## Documents

| Path | What it holds |
| --- | --- |
| [Local Lab Instance](docs/local-instance/CHECKPOINT.md) | Local setup, storage and lock boundaries, evidence for independent review |
| `CLAUDE.md` | Standing instructions: isolation rules, evidence vocabulary, Windows execution, harness conventions |
| `HANDOFF.md` | Originating session, V2 PASS/PARTIAL/FAIL/BLOCKED table, current state, next actions, dashboard evaluation, blockers |
| `INDEX.md` | This file |
| `PROGRESS.md` (root) | The lab's own M0–M8 milestones. **Not** part of the V2 work and untouched by it |
| `agent-env/PROGRESS.md` | V2 workstream: completed, pending, deliberately-not-done, harness defects |
| `agent-env/FINDINGS.md` | The full technical record — measurements, benchmark results, corrections, rollback verification, guardrail investigation |
| `agent-env/README.md` | What V2 is and how to run it |
| `TRAINING.md` | **QLoRA feasibility, pipeline requirements and the pilot plan.** Trainable checkpoints, licences, VRAM/disk/RAM estimates, export route, and the approval gates. Nothing in it has been executed |
| `agent-env/delegation/README.md` | The migrated delegation broker: why it moved, exactly what changed, and the full list of security controls that must stay |
| `reports/wsl-20261203-handoff.md` | The concurrent session's WSL2 install record: image SHA-256 against Canonical, offline install, GPU passthrough, and the BLOCKED default-user item |
| `reports/20261203-0053*-wsl-torch-install.log`, `reports/20261203-0104*-wsl-cuda-verify*.log` | Stage 0/1 execution evidence: the full pip resolution, and the CUDA verification before and after NumPy |
| `reports/20261203-1403*-wsl-cuda-verify-as-lhh.log` | Re-verification after the venv moved out of `/root`. **Two logs: the failure first.** `…140351161` is the `python: Permission denied` run, before `VIRTUAL_ENV` was rewritten; `…140437162` is the PASS |
| `reports/20261203-141423694-gpu-watch.jsonl` | Real `gpu-watch` samples, the run that proved the `nvidia-smi` decimal-temperature defect was fixed |
| `reports/20261203-cross-agent-handoff.md` | **The standalone cross-agent handoff payload.** Agent Bridge capability discovery, the exact `peers` denial, measured quota, full task/evidence/ownership payload, security restrictions, approved and unapproved operations, and resume instructions. Start here when resuming in any session |

## Code

| Path | Purpose |
| --- | --- |
| `configs/capabilities.json` | **The seven capability targets**, each with its metric, what failure looks like, and the counter-signal that stops the metric being gamed. General agent behaviour only — no project domain knowledge, by design |
| `agent-env/config/paths.json` | **Every machine path lives here.** `projectRootCandidates` is ordered `D:\OB-SF-Codex`, `D:\OB-SF-Subclass`, `D:\OB-SF`, so the pending worktree rename needs no edit |
| `agent-env/lib/Paths.ps1` | Resolver; returns `$null` plus `.Unresolved` rather than guessing |
| `agent-env/lib/paths.mjs` | Node-side reader of the same `paths.json`, same contract. Used by the delegation broker |
| `agent-env/delegation/delegation.mjs` | The `obsf-local` task broker, migrated here from the OB-SF worktree 2026-12-03. **Inactive**: nothing starts it and nothing registers it |
| `agent-env/scripts/wsl-prereqs.sh` | Read-only probe of the WSL distro's training prerequisites, called by `New-EnvManifest.ps1`. Lives in a file because inline quoting through `wsl.exe` corrupts it |
| `scripts/gguf_meta.py` | Reads a GGUF metadata header only — provenance, licence and architecture without loading tensors. Standard library |
| `scripts/wsl_cuda_verify.py` | **The CUDA acceptance test.** Checks the wheel's compiled arch list for `sm_120` *and* verifies fp32, integer and bf16 arithmetic against a CPU reference. `is_available()` alone is not evidence. Exit 0 only on `VERDICT=PASS` |
| `scripts/wsl-default-user.sh` | Read-only check of the distro's user configuration; resolves the earlier BLOCKED default-user item |
| `lab/training.py` | **The Phase 5 training pipeline.** Versioned datasets, eval sets frozen per dataset *name*, verified-trajectory admission, leak detection on normalised text, hashes, loss and GPU logging, adapter registry, regression gate and rollback. **Trains nothing** — no weights, no VRAM, no optimizer. `LLMLAB_DATA_ROOT` moves eval data outside any agent's working root |
| `lab/dataset_builder.py` | **The dataset builder over real event streams.** Five record classes kept apart; capability metrics computed from the stream, not the run's self-report; credential redaction; answer-key policy; deterministic rebuild. Refuses more than it admits, on purpose |
| `lab/benchmark_v3.py` | **Benchmark V3: hermetic fixture and per-capability scorer.** Generated from a seed so it rebuilds byte-identically — V2's fixture pointed at a worktree that was renamed, which is why its runs can never be re-run. Scoring reuses the builder's metrics so grading and training cannot drift |
| `lab/roundtrip.py` | **The stage 3 verdict.** Compares tokenizer ids, special token ids, chat template, greedy generations and tool-call shape before and after GGUF conversion. No partial credit: one difference is FAIL, because each of them changes answers |
| `configs/capabilities.json` | *(see above)* |
| `configs/domain-terms.json` | Project terms that must not be trained in, with neutral placeholders. `--domain-policy reject` refuses records containing them; `abstract` substitutes |
| `lab/stop_gate_core.py` | **The Stop/SubagentStop gate's generic core.** Protocol, two independent loop guards, and the classification that decides whether a failed check may block. Carries no project-specific condition — asserted by test |
| `configs/stop-gate.json` | The project adapter: *this* project's acceptance conditions (the test suite, the syntax gate), not OB-SF's. The only file another project rewrites |
| `scripts/stop_gate.py` | Hook entry point. Thin on purpose |
| `docs/MIGRATION-wsl-agents.md` | **Plan + rollback** for running both CLIs natively in WSL2 and adopting `session-handoff` unmodified. Includes the read-only source review that killed the Windows-port option, and the two blockers needing a decision |
| `docs/MILESTONE-agent-relay.md` | The quota-aware relay design. Superseded in part by the migration plan: session-handoff supplies the mechanism, so only the trigger remains to build |
| `reports/20261203-inference-optimisation.md` | **Q8_0 at 128K, 100% GPU.** The sweep, with the three results that needed explaining rather than reporting |
| `scripts/infer_sweep.py` | The sweep harness. Loads at each context and reads the CPU/GPU split, because Ollama allocates the whole KV cache at load — so no context needs filling to know whether it fits |
| `scripts/wsl-quantize.sh` | Q8_0/Q6_K/Q4_K_M from the **verified F16**, so each inherits a checked provenance |
| `docs/STOP-GATE.md` | How to install it and port it elsewhere, and how to tell a *configured* hook from a *loaded* one |
| `tests/test_stop_gate.py` | 27 tests: pass-through, interception, both loop guards, and the authorization boundary — a check that could not run must let the session stop |
| `configs/qlora-pilot.json` | **The reproducible configuration for the first QLoRA run.** Pinned base revision, NF4 settings verified on this GPU, LoRA targets with the vision tower deliberately excluded, acceptance gates and rollback. **Not run:** training is unauthorized |
| `scripts/wsl_qlora_prereq_verify.py` | Proves the QLoRA stack works rather than imports: NF4 quantised matmul correlated against fp32, adapter-only gradients, frozen base |
| `scripts/wsl_verify_checkpoint.py` | Verifies a downloaded checkpoint against the Hub's LFS hashes. Files with no recorded hash are reported unverified, not passed |
| `scripts/wsl_mimo_load_probe.py` | Stage 2 acceptance and the round-trip "before" side in one pass, so the measurements and the behaviour describe the same load |
| `scripts/wsl_gguf_side.py` | Reads the converted GGUF's own metadata. Three of stage 3's four comparisons need no inference, because the file carries them — and reading them first localises a failure |
| `scripts/ollama_side.py` | The deployed-engine half: token counts from `prompt_eval_count`, greedy generations in **raw mode** so the renderer is a separate variable, and the renderer path checked on its own |
| `scripts/roundtrip_compare.py` | Assembles the verdict from all three captures. The rendered prompts are deliberately **excluded** from scoring: they are identical by construction, so counting them would pad the score with a check that cannot fail |
| `configs/Modelfile.exp-roundtrip` | The experimental Ollama tag, `mimo-untrained-f16:exp-roundtrip`. Mirrors the deployed `RENDERER`/`PARSER` so the deployment path is configured the same; `temperature 0` overrides the deployed `0.6`, since otherwise the differences would just be sampling |
| `scripts/wsl-llamacpp-convert.sh` | GGUF conversion at **F16, not quantised** — stage 3 asks about conversion, and a quantised target would make a mismatch unattributable |
| `tests/test_dataset_builder.py` | 48 tests, including validation against the four real preserved runs rather than fixtures alone |
| `tests/test_benchmark_v3.py` | 16 tests: fixture reproducibility, and runs that got the right answers the wrong way |
| `tests/test_roundtrip.py` | 16 tests built around dropped templates, renumbered EOS and a lost tool-call format — each produces a valid GGUF, which is why a file existing is not the verdict |
| `tests/test_training.py` | 41 tests, and they test the **refusals**: unverified records, moved eval sets, leaks under a new id, a NaN loss, an unreachable `nvidia-smi`, a regression hidden by a rising mean, a reused adapter id |
| `scripts/wsl-venv-prereqs.sh`, `scripts/wsl-torch-install.sh`, `scripts/wsl-numpy-install.sh`, `scripts/wsl-cuda-verify.sh` | The exact stage 0/1 steps as executed, re-runnable |
| `scripts/check-wsl-gpu.py` | The concurrent session's driver diagnostic: `/dev/dxg`, `libcuda.so.1`, `cuInit`, device count |
| `agent-env/lib/Preamble.ps1` | Process-only UTF-8, `Invoke-ObsfNativeProcess` (`cmd.exe` wrapper), `Get-ObsfPreambleState` |
| `agent-env/scripts/Test-V2Syntax.ps1` | **Run first.** Parses every script and catches the `(if …)`-as-operand runtime trap |
| `agent-env/scripts/New-EnvManifest.ps1` | Writes a machine-verified manifest; credential paths by existence only |
| `agent-env/scripts/Enable-ObsfSkills.ps1` | Activates skills into the project's `.agents\skills`; exits non-zero unless discovery is verified |
| `agent-env/scripts/Disable-ObsfSkills.ps1` | Rollback; removes only sentinel-marked or symlinked targets |
| `agent-env/scripts/Measure-SkillContext.ps1` | Skill context cost per profile; `-Phase baseline\|post-activation` |
| `agent-env/scripts/Test-PluginAcceptance.ps1` | Artifact validation vs runtime acceptance, as two separate verdicts |
| `agent-env/scripts/Invoke-V2Benchmark.ps1` | The before/after benchmark; `-Label before\|after` |
| `agent-env/scripts/parse-benchmark.mjs` | Deterministic scorer: metrics from the event stream, acceptance, invalidation, contamination detection |

## Skills (canonical sources — currently deactivated)

`agent-env/skills/<name>/SKILL.md`

| Skill | Bytes | Covers |
| --- | ---: | --- |
| `obsf-pwsh-exec` | 3,943 | PowerShell 7, UTF-8 under code page 950, `.bat`/`.cmd` via `cmd.exe`, exit codes, timestamped logs |
| `obsf-bounded-exploration` | 3,177 | 3-probe discovery budget, known-path table, structured single-shot probes |
| `obsf-evidence-audit` | 5,074 | Evidence sets, hashes, broker reconciliation, `BLOCKED`, credential prohibition, blocked-primary-source rule |
| `obsf-paper-plugin-deploy` | 4,485 | `D:\SF5-TestServer\plugins` as the only load path, artifact vs runtime |

Activate with `Enable-ObsfSkills.ps1`; they copy into the project's
`.agents\skills\` and are excluded from git via `D:\OB-SF\.git\info\exclude`.

## Experiment data

| Path | Contents |
| --- | --- |
| `agent-env/benchmarks/task-prompt.md` | The fixed task, SHA-256 `71E93AB6…37BD17`, identical across all runs |
| `agent-env/benchmarks/ground-truth.json` | Answer key with `acceptableJars` (two valid builds after mid-experiment drift) |
| `agent-env/benchmarks/summary.json` | **Machine-readable aggregate of all four runs — the intended dashboard/QLoRA ingestion point** |
| `agent-env/runs/20261202-221132142-before/` | The clean baseline: 357.28 s, 15/16 |
| `agent-env/runs/20261202-224219677-after/` | After v1: 319.67 s, 12/16 (accuracy regression) |
| `agent-env/runs/20261202-224838274-after/` | After v2, corrected skill: 898.41 s, 16/16, environment-drifted |
| `agent-env/runs/20261202-220218861-before-CONTAMINATED/` | Invalid — read the answer key. Retained with `INVALID.md`. **Never counted** |

Each run directory holds `events.jsonl`, `last-message.txt`, `metrics.json`,
`run.json`, `cli.stderr.log` and the run's own `prompt-input.json`.

| Path | Contents |
| --- | --- |
| `datasets/<name>/v<N>/` | Built dataset versions: `train.jsonl`, `eval.jsonl`, `manifest.json` with every hash. Never overwritten |
| `datasets/<name>/eval-frozen.json` | **The frozen eval set, per dataset name.** Ids and content hashes, written once. A later version that drops or edits one of these records is refused |
| `adapters/registry.json` | Adapter versions, each bound to its base model and dataset hash, with eval verdicts, the active pointer and full history. Weights themselves are gitignored |
| `agent-env/manifests/latest-env-manifest.json` | Newest manifest — read this instead of re-probing the environment. As of 2026-12-03 it carries 51 probes including host, GPU, WSL distro, WSL CUDA passthrough, WSL training prerequisites and Docker presence |
| `agent-env/evidence/*-skill-context-*.json` | Context measurements: 3 baseline, 1 post-activation, plus the post-rollback baseline |
| `agent-env/evidence/*-prompt-input-*.json` | Raw model-visible prompts per profile and phase |
| `agent-env/evidence/20261202-223843-local.config.toml.backup` | Pre-V2 `local.config.toml`, SHA-256 `71AC8672…265C` — the restore source |
| `agent-env/evidence/20261202-231651999-skill-rollback.json` | Rollback record: 4 removed, 0 kept, `clean: true` |
| `agent-env/evidence/20261202-env-policy-check.txt` | Credential containment check output |
| `agent-env/evidence/*-skill-activation-state.HISTORICAL.json` | Activation state from when skills were active. Stale by design — skills are now deactivated |

| `D:\LLM-Models\checkpoints\MiMo-V2.6-Distill-Qwen-9B@1f09ddcc…` | **The trainable checkpoint**, 18.85 GB, pinned to the same revision the deployed Ollama model records. 5 LFS-hashed files verified byte-exact |
| `D:\LLM-Models\hf` | `HF_HOME`. On D: deliberately — the WSL disk is on C:, the fullest drive |
| `D:\LLM-Tools\ollama-monitor` | Installed from commit `600b98d`, own venv, **launched via `uvicorn main:app --host 127.0.0.1`, never through `main.py`**, which binds `0.0.0.0`. Windows-side venv is the working one: inside WSL it found no Ollama logs and could not reach the API |
| `D:\LLM-Tools\llama.cpp` | Conversion scripts only; no C++ build |

## External references (read-only; not ours to modify)

| Path | Note |
| --- | --- |
| `D:\OB-SF-Codex` (was `D:\OB-SF-Subclass`) | Codex's worktree. Resolve via `paths.json`, never a literal |
| `D:\OB-SF-Subclass\開發資料\local-agent-env-v2\` | The original pre-migration copy. Superseded by `agent-env/`; it will disappear with the rename |
| `%LOCALAPPDATA%\OBSF-LocalDelegation\audit.jsonl` | Broker audit. Readable from a normal shell, **BLOCKED** inside the Codex read-only sandbox |
| `%LOCALAPPDATA%\OBSF-AgentEnvV2\benchmarks\` | Where runs were originally written. Mirrored into `agent-env/runs/`; safe to delete |
| `D:\SF5-TestServer` | Paper 26.1.2-74 test server. Read-only for evidence; never start, stop or modify it |
| `C:\Users\Owner\.claude\projects\D--OB-SF-Subclass\51dffaba-….jsonl` | This work's full transcript |
| `C:\Users\Owner\.claude\projects\D--OB-SF\memory\` | Auto-memory directory — empty; nothing was migrated from it |
