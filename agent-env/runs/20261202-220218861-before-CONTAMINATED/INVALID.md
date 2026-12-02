# Invalid baseline - answer-key contamination

This run scored 16/16 but is NOT a valid baseline.

The harness wrote `ground-truth.json` into the working root, so the agent read it.
Its section 5 cites `開發資料/local-agent-env-v2/benchmarks/ground-truth.json` as a
reconciliation source. Acceptance for this run is therefore unusable.

Non-acceptance metrics (wall clock 382.33s, 14 commands, 0 failed, 0 redundant
reads, cumulative 235,688 input / 8,836 output tokens) are still indicative but
were produced with the answer key readable, so they are not used for comparison
either.

Fix applied: all benchmark state, including the ground truth and every run's
transcript, now lives under %LOCALAPPDATA%\OBSF-AgentEnvV2\benchmarks, outside
D:\OB-SF-Subclass, which the read-only Codex sandbox denies.
