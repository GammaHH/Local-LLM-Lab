# Cross-agent handoff — Local-LLM-Lab

Standalone persistent handoff, written because delegation could not be
completed. Any agent or human resuming this work can start from this file alone.

Status vocabulary: [../CLAUDE.md](../CLAUDE.md). Current state:
[../HANDOFF.md](../HANDOFF.md). Artifact locations: [../INDEX.md](../INDEX.md).

## Verdict

**Cross-agent continuity: BLOCKED.** The acceptance criteria require a verified
destination peer, and peer verification is denied on this machine. A standalone
handoff was prepared instead, which is the documented fallback.

| Acceptance criterion | Result |
| --- | --- |
| Destination peer is verified | **BLOCKED** — see below |
| Handoff message delivered | **not attempted** — no verified destination |
| Destination acknowledges ownership | **not attempted** |
| Destination resumes an unfinished task | **not attempted** |
| No concurrent writes occur | **FAIL, and not caused by this handoff** — a second unidentified agent wrote to this worktree earlier today |
| All evidence remains traceable | **PASS** — hashes and paths below; nothing deleted |

A sent message would not have counted as delegation, and none was sent.

## Capability discovery

| Probe | Result |
| --- | --- |
| `ListAgents` | `local-llm-lab-23 [88ff2d]` is this session. **No other Claude session running on this machine.** Cloud sessions and other computers not listed because Remote Control is off in this session |
| `bridge health` | **PASS.** Broker pid 20596, version 0.33.1, uptime 2,219 s, `recentErrors: []`, round trip 0.82 ms, event-loop delay p95 0 ms. History phase `verified`, 100 %, paused. `hostingMode: connected_client_unknown_host` |
| `bridge usage_limits` | **PASS** — figures below |
| `bridge peers` | **BLOCKED** |
| `bridge send` / `send_status` / `spawn` | **not attempted** — no verified destination, and no authorized task to delegate |

### The exact blocking error

Recorded verbatim, as required. Two distinct failures, in order:

1. First call returned no verdict because a hook rewrote the input after review:
   `The server-side auto mode classifier gave no verdict for
   mcp__plugin_agent-bridge_bridge__peers: a hook changed this call's input
   after auto mode reviewed it`. The hook's input was
   `{"_bridge_scope":"667dfa0b37f3410a67d9092f8408f0e344db08f8f58bdc4f"}`.
2. Re-issued once with exactly that input, as instructed, and was then denied:
   `Permission for this action was denied by the Claude Code auto mode
   classifier. Reason: [Unsanctioned Communication].`

The same hook-rewrite step happened on `health` and `usage_limits`, and both
**succeeded** on the single permitted re-issue. So the `peers` denial is a
genuine classifier decision about peer enumeration, not the hook mechanism.

Per the governing instructions: permissions were not broadened, the classifier
was not bypassed, no other tool was used to obtain peer information by another
route, and the unchanged request was not retried a third time.

**To unblock:** the user can add a permission rule for
`mcp__plugin_agent-bridge_bridge__peers`, or switch out of auto mode and approve
it interactively. Without it, criterion 1 cannot be met and delegation cannot
legitimately proceed.

## Resource budget

Measured at handoff time, not estimated.

| Account | Highest window | Detail |
| --- | --- | --- |
| claude | **59 % used** | Session 58 %, resets 2026-12-03 03:10 Asia/Taipei. Week, all models, 59 %, resets 2026-12-05 16:00 |
| codex | **31 % used** | Plus plan. 5-hour window 31 %, weekly 20 %, 1 credit available |

Quota **is** reliably measurable here, so the milestone-checkpoint fallback is
not the operative rule. At 59 % neither the 80 % checkpoint threshold nor the
90 % stop-investigating threshold has been reached: this handoff is being
written because delegation is blocked, not because quota is short. Context-window
use was not treated as a proxy for subscription quota.

## Handoff payload

| Field | Value |
| --- | --- |
| Task identifier | `local-llm-lab/2026-12-03/phases-0-6-plus-s21` |
| Source agent | Claude Code, session `local-llm-lab-23 [88ff2d]`, transcript `C:\Users\Owner\.claude\projects\D--Local-LLM-Lab\6d95c20c-7616-45fa-ab48-4898b20f4cec.jsonl` |
| Destination agent | **none assigned** — unresolved, see Verdict |
| Working directory | `D:\Local-LLM-Lab` |
| Git branch | `main` |
| Git commit | `f85a0fd45ac117a43c9538ac7afea222c3c750f1` — the state this payload describes. The commit that adds this file is `80e0671`, so after it HEAD is `80e0671` and `f85a0fd` is its parent |
| Working tree | clean, 0 modified lines, at the time of writing |
| Environment manifest | `agent-env/manifests/latest-env-manifest.json`, 13,483 B, SHA-256 `01BAEC156A9DE785803E41305886D2366C55685396901B3D4922184117C9B2C1` (regenerated 2026-12-03 14:06; the value when this payload was first written was `F06CEC6221A2C05CD11B8E01094362433CCC8081619DF305D6DF8F26E6D6D850` at 12,951 B). 51 probes, 1 failed (`codex.skillRoots`, correct while skills are deactivated). The probe now also reports `invokingUser`, `wslConfDefaultUser`, `inSudoGroup` and `sudoNonInteractive`, and the venv moved to `/home/lhh/.venvs/local-llm-lab` |

### Completed milestones

Phases 0–4 of the current cycle. Full detail in
[../agent-env/FINDINGS.md](../agent-env/FINDINGS.md) §2026-12-03 and
[../TRAINING.md](../TRAINING.md).

- Phase 0 restore state — PASS.
- Phase 1 environment validation — PASS. WSL2 + Ubuntu 24.04.5 + CUDA
  passthrough proven by a successful in-distro `cuInit`, driver API 13050.
  Docker absent **and** proven necessary. WSL cannot reach the Windows Ollama.
- Phase 2 path repair — PARTIAL. Broker migrated out of the OB-SF worktree into
  `agent-env/delegation/`, security controls intact, still inactive. Stale skill
  instructions repaired. Three harness defects fixed, one of which had left five
  scripts dead at runtime behind a passing syntax gate.
- Phase 3 observability — PASS as a decision. `Jamalianpour/ollama-monitor`
  recommended, `traceroost/core` rejected. Nothing installed.
- Phase 4 training feasibility — PASS. Both deployed models proven to be
  quantised GGUF and unusable as training checkpoints. Trainable checkpoints and
  licences identified. 9 B QLoRA fits 16 GB; 27 B does not.
- Section 21 capability discovery — PASS for `health` and `usage_limits`,
  BLOCKED for `peers`.

### Remaining milestones, in priority order

1. **Obtain the human approvals in [../TRAINING.md](../TRAINING.md) §Phase 6.**
   Everything else is gated on this.
2. Decide WSL networking — `networkingMode=mirrored` in `~/.wslconfig`
   recommended; `OLLAMA_HOST=0.0.0.0` is not.
3. Decide Docker. M1/M2 cannot run without it.
4. Confirm the observability choice before installing anything.
5. Phase 5 pipeline code — dataset builder, curation, frozen hashed eval set,
   loss/VRAM tracking, regression evaluation, rollback. Specified, not written.
6. Only if V2's verdict still matters: author `task-prompt-v2.md` against
   `D:\OB-SF-Codex` and run a fresh before/after pair with one writer only.
7. Unblock `bridge peers`, then redo the delegation attempt.

**Nothing on this list is both unblocked and delegable.** Items 1–4 are human
decisions. Items 5–6 depend on them. Item 7 is a permission change only the user
can make. This is why no task was transferred: delegating approval-gated work
would move the gate, not the work.

### Evidence locations

| Path | Contents |
| --- | --- |
| `agent-env/manifests/latest-env-manifest.json` | The machine state. Read this instead of re-probing |
| `agent-env/FINDINGS.md` §2026-12-03 | Phases 1–3, the broker migration diff, defects 11–13 |
| `TRAINING.md` | Phases 4–6, checkpoints, licences, resource estimates, approval gates |
| `agent-env/delegation/README.md` | Every security control the broker must keep |
| `agent-env/runs/*` | Four preserved benchmark runs, including the contaminated and the drifted one. **Never delete** |
| `agent-env/benchmarks/summary.json` | Machine-readable aggregate; the dataset-selection and regression-evaluation input |
| `reports/wsl-20261203-handoff.md` | The concurrent session's WSL install record |
| `scripts/gguf_meta.py` | Reproduces the GGUF provenance findings |

Key hashes: migrated broker source `b76c9638bad570ccf89afdb444ce4fa188355af1a52009755d5cfa4f3924f876`;
frozen task prompt `71E93AB6…37BD17`; pre-V2 `local.config.toml` backup `71AC8672…265C`.

### Active processes and resource locks

| Item | State |
| --- | --- |
| `runs/run.lock` | **absent** — no lab run in progress |
| Ollama, port 11434 | listening; **no model resident** (`ollama ps` empty) |
| Delegation broker, port 11436 | **not listening** — local delegation inactive, as required |
| GPU | 1,691 MiB used of 16,311 MiB, 0 % utilisation, 14,360 MiB free. No training or benchmark workload |
| `codex.exe` | 3 processes. Identity unverified because `peers` is blocked; the 2026-12-02 record attributes such processes to the Codex app's own `app-server`/`exec-server` rather than benchmark runs |
| `claude` / `node` | 13 / 11 processes, this session and its tooling |
| WSL distro `Ubuntu-24.04` | registered, WSL 2, idle between probes |

### Security restrictions carried forward

These bind any agent that resumes, and delegation may not relax them.

- **Never write to `D:\OB-SF`, `D:\OB-SF-Codex`.** Read-only for evidence.
  Both were clean and on their own branches at handoff (`validation`,
  `feat/sf5-runtime-semantics`).
- `~/.codex/config.toml` and `~/.codex/cloud.config.toml` are off limits.
  `local.config.toml` only with a timestamped backup and recorded SHA-256.
- Credentials are never read: `broker.key`, `~/.codex/auth.json`,
  `~/.codex/.sandbox-secrets\` — existence only.
- Nothing from a session log, transcript or benchmark run leaves this machine.
- Model-generated code runs in the Docker sandbox; `--allow-unsandboxed` is an
  explicit, labelled fallback.
- Holdout tasks stay sealed. Benchmark ground truth stays outside any agent's
  working root.
- Failed and contaminated runs are evidence. Mark invalid, never delete.
- Agent Bridge is independent of the `obsf-local` broker. **Do not activate
  local model delegation.**
- **Actual optimizer-driven model training remains unauthorized.**

### Approved operations

- Read-only probing of the machine, the WSL distro and both OB-SF worktrees.
- Running `agent-env/scripts/Test-V2Syntax.ps1` and `New-EnvManifest.ps1`.
- Writing to `D:\Local-LLM-Lab` while holding write ownership.
- Committing reviewed research artifacts.

### Unapproved operations — each one is a stop

- Downloading model checkpoints (~6 GB minimum, ~55 GB for the full pilot).
- Installing PyTorch, CUDA runtime, Unsloth, PEFT, bitsandbytes, Docker, or
  `ollama-monitor`.
- Starting weight-level training, or any optimizer step.
- Editing `~/.wslconfig`, or any administrator-level system change.
- Any paid cloud service.
- Overwriting the existing Ollama tags `mimo-v2.6:9b-q4_K_M` and
  `awakenedsniper78/qwen3.8-coder:latest`.
- Starting the delegation broker or registering it with any client.
- Editing `agent-env/benchmarks/task-prompt.md`.

### Acceptance criteria for the resumed work

- Evidence vocabulary used exactly: PASS, PARTIAL, FAIL, BLOCKED, with
  `BLOCKED: <path> - <exact error>` one per line.
- Exit code 0 is necessary but not sufficient: the requested script must have
  run, the artifact must have been produced *by that run*, and it must parse.
- No fixed output filenames; timestamped directories per round.
- Every run records git commit, harness version, Ollama version, model digest
  and parameters, sandbox image id, seed and prompt hash.
- An efficiency gain with an accuracy regression is PARTIAL, never PASS.
- A benchmark score is not a model-improvement claim.
- Only one agent writes to this worktree at a time.

### Resume instructions

1. Read `HANDOFF.md`, then this file. Do **not** re-probe the environment —
   read `agent-env/manifests/latest-env-manifest.json` and check its SHA-256
   against the value above. If it differs, something changed; find out what.
2. Confirm `git -C D:\Local-LLM-Lab rev-parse HEAD` is `0e66124…`, the latest
   commit as of this revision. If it is anything later, read the log forward
   from `0e66124` to see what changed after that. This file is committed with
   the work it describes, so its own commit is always one ahead of the hash
   recorded here; expect that and do not treat it as drift.
3. Confirm exclusive write ownership before editing anything — see below.
4. Dot-source `agent-env/lib/Preamble.ps1` first in any automated run; the
   system code page is 950.
5. Run `agent-env/scripts/Test-V2Syntax.ps1` before executing any script in
   `agent-env/`. It must print `SYNTAX OK` and exit 0.
6. Take the remaining milestones in the order listed. Do not pass an unapproved
   operation without the user's explicit approval.

## Ownership

Protocol: `PREPARED → RELEASED → ACKNOWLEDGED → ACTIVE → COMPLETED`.

**Current state: `ACTIVE`, held by this session, sole owner.**

Updated after this file was first written. Codex reported its WSL2 installation
task complete and stopped active development, which **clears the contested-
ownership condition described below.** Verified at the time: worktree clean at
`037fdbd`, both OB-SF worktrees clean and on their own branches, two residual
`codex.exe` processes consistent with the app's own servers rather than a
writer. Ownership was never released, so there was no transfer to reclaim.

The paragraphs that follow record why `RELEASED` was not entered at the time.
They remain the standing rule for any future transfer.

**State when first written: `PREPARED`. Ownership was not released.**

Releasing was deliberately not done. There is no verified destination to
acknowledge it, and releasing into a vacuum would be worse than holding it,
because a second unidentified agent was already writing to this worktree earlier
today — it installed the WSL distro at 00:16 and added `scripts/check-wsl-gpu.py`
after this session had already recorded that no distribution existed. Ownership
here is **contested in fact**, whatever the protocol says.

Before any agent resumes writing:

1. Establish that no other agent holds the worktree. `ListAgents` reported no
   other Claude session; that does not cover Codex, whose peer list is blocked.
2. If the user transfers ownership, the receiving agent must state acceptance
   explicitly and confirm exclusive write ownership **before** modifying files.
3. This session does not resume writing after a release unless the then-current
   owner explicitly releases it back.
4. Do not run two checkpoint conversions, two training runs, or any two
   GPU-heavy workloads at once. The GPU is a single exclusive resource here and
   benchmarks must not share it.

## Why nothing was delegated, stated plainly

Three independent reasons, each sufficient on its own:

1. `bridge peers` is denied, so no destination can be verified, and the
   acceptance criteria require verification.
2. No remaining task is both unblocked and delegable — items 1–4 are human
   approvals and item 7 is a user-only permission change.
   **Superseded 14:1x: reason 2 no longer holds.** Phase 5's pipeline is built
   and committed, and the dataset builder over `agent-env/runs/*/events.jsonl`
   is now unblocked work that needs no approval, so it is delegable in
   principle. Reasons 1 and 3 still stand on their own and nothing was
   delegated. This is recorded rather than quietly dropped because a stale
   "nothing was delegable" would read as a stronger justification than the
   facts now support.
3. Spawning an agent anyway would add a second writer to a worktree that has
   already been damaged by exactly that this session, and it could not be given
   authority this session does not hold.

`codex` has 69 % of its quota left and is the natural destination once a peer can
be verified and there is approved work to hand over. Neither condition holds yet.
Local-LLM-Lab implementation tasks must not go to the OB-SF development peer in
any case.
