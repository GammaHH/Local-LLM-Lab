# CLAUDE.md — Local-LLM-Lab

Long-term instructions for this repository. Current state and next actions are in
[HANDOFF.md](HANDOFF.md); artifact locations are in [INDEX.md](INDEX.md).

## What this repository is

Local LLM specialisation and evaluation for the OB-SF V4 multi-agent setup, plus
the agent-environment research under `agent-env/`.

- **Qwen 27.3B** (`awakenedsniper78/qwen3.8-coder:latest`) — Developer agent
- **MiMo 9B** (`mimo-v2.6:9b-q4_K_M`) — QC agent
- Teacher: Claude Code (task design, tests, error analysis)

## Isolation rules

This repository is isolated from OB-SF development, and that isolation is the
point — do not weaken it.

- **Never write to the OB-SF worktrees.** `D:\OB-SF`, `D:\OB-SF-Subclass` and
  `D:\OB-SF-Codex` are Codex's. Do not edit their files, their development log
  (`百科全書開發日誌/`), or their branches. Read-only access for evidence is fine.
- The Codex worktree is being renamed `D:\OB-SF-Subclass` → `D:\OB-SF-Codex` and
  reserved for Codex. Resolve it through `agent-env/config/paths.json`, never as
  a literal.
- Do not change global Codex or Claude Code configuration, Ollama global
  settings, or permissions. `~/.codex/config.toml` and `~/.codex/cloud.config.toml`
  are off limits; `~/.codex/local.config.toml` may be changed only with a
  timestamped backup and its SHA-256 recorded.
- Local-only data. Nothing from a session log, transcript or benchmark run goes
  to an external service.

## Evidence rules

These are the project's acceptance vocabulary. Use them exactly.

- **PASS** — every required signal present and checked.
- **PARTIAL** — some signals verified, others BLOCKED or unverified. Name both sets.
- **FAIL** — a required signal contradicted the claim.
- **BLOCKED** — required evidence could not be read. Report as
  `BLOCKED: <path> - <exact error>`, one per line. A blocked path reported
  honestly is a result; the same path probed six ways is a failure.

Further rules that have already cost real work:

- Exit code 0 is necessary but not sufficient. Also check that the requested
  script ran, the expected artifact was produced *by this run*, and it parses.
- `stderr` alone is not failure.
- Never reuse a fixed output filename. Timestamped directories per round.
- **Never delete a failed or contaminated run.** It is evidence. Mark it invalid
  instead.
- A blocked primary source never excuses an empty answer. Reconcile from
  readable secondary records, name them, and label the result PARTIAL.
- Speed alone never establishes success. An efficiency gain with an accuracy
  regression is PARTIAL.
- Keep benchmark ground truth and prior run transcripts **outside** the working
  root of any agent under test. An agent read the answer key once already.

## Windows execution

The shell is PowerShell 7 (`pwsh`), never `powershell.exe`. Dot-source
`agent-env/lib/Preamble.ps1` first in every automated run: the system code page
is **950 (Big5)**, so `[Console]::OutputEncoding` defaults to `big5` and native
UTF-8 output decodes wrongly. The preamble fixes the current process only — do
not touch the machine code page, the registry or ExecutionPolicy.

Never invoke a `.bat`/`.cmd` launcher through PowerShell's call operator; use
`Invoke-ObsfNativeProcess`, which routes through `cmd.exe`.

Run `agent-env/scripts/Test-V2Syntax.ps1` before executing any script in
`agent-env/`. It catches both parse errors and the `(if …)`-as-operand trap that
the AST parser accepts but PowerShell rejects at runtime.

## Harness conventions

- Python: standard library only.
- Model-generated code runs in the Docker sandbox. `--allow-unsandboxed` is an
  explicit, labelled fallback.
- Holdout tasks stay sealed unless a formal benchmark passes `--holdout-ok`.
- Every run records git commit, harness version, Ollama version, model digest and
  parameters, sandbox image id, seed and prompt hash.
- Credentials are never read. `broker.key`, `~/.codex/auth.json` and
  `~/.codex/.sandbox-secrets\` are off limits; record existence only.

## Operating mode: autonomy with selective oversight

Auto Mode is the default. This section is a durable operating principle, not a
note about one session. It does not relax any rule above it: the isolation
rules, the evidence vocabulary, exclusive worktree ownership and experimental
integrity all still bind, and where this section and one of those seem to
conflict, the other one wins.

### Proceed without asking

Routine engineering decisions are yours to make: implementation detail,
dependency selection and compatible versions, debugging and error recovery,
reversible configuration changes inside the approved scope, choice of
established open-source tools, testing and regression verification,
documentation, and git commits. Resource budgets given in an approval are
estimates, not limits — a technically justified overrun is fine when the
machine can safely accommodate it, the operation is reversible, it costs no
money, and the security boundaries above are untouched. Record the deviation,
why it was necessary, and what it actually consumed.

### Escalate only on a genuine blocker

- The Auto Mode classifier denies a necessary operation.
- System authorization or interactive credentials are required.
- The operation is irreversible or potentially destructive.
- It would cost money.
- It is a security-sensitive change beyond existing authorization.
- Hardware or storage capacity may be exhausted.
- A consequential architectural decision cannot be settled from available
  evidence.

For each one, report the exact operation and command, why it is required, the
exact error or denial text, the expected effects and resource consumption, and
a recommendation or an alternative.

**Never retry a denied operation repeatedly, and never attempt to work around a
permission control.** A decomposition that makes each step separately
reviewable is a legitimate second attempt; a third is not. After that, stop and
report.

### A blocked step is not a blocked mission

Preserve the current state, report the blocker, and carry on with independent
authorized work. Resume the blocked task only once authorized. Do not end a
session while meaningful, approved and unblocked work remains.

### Still separately gated

**Optimizer-driven model training.** Everything up to and including a
reproducible configuration and a measured budget is authorized; the first
optimizer step is not.

## Agent infrastructure: frozen

The quota-aware relay and autonomous resume are **complete and frozen**. Their
purpose is narrow: work must not stop permanently because a model ran out of
quota, and recovery must not need a human at 2am. It is not a general agent
orchestrator, and its scope is not to be extended.

Operational detail — install, thresholds, guards, diagnosis, rollback — is in
[docs/AGENT-RELAY.md](docs/AGENT-RELAY.md). The rules that bind future work:

- **Agent Bridge `usage_limits` is the only source of quota figures.** Do not
  write another quota monitor.
- **Check both windows.** A short-term window and a weekly budget fail
  differently: one is an hour's wait, the other is days. Never decide from a
  single summary figure.
- **Credits are never spent automatically.** `plan limit reached` or `running on
  credits` disqualifies an agent from receiving work and from continuing,
  whatever its percentages say.
- **Recovery is measured, never predicted.** Reset times are display only; the
  actual quota is re-read before anything acts. A reading that is missing,
  undated, stale or future-dated is refused.
- **Exit code 0 is not evidence of resumption** — `codex queue --resume` says so
  itself. Success requires an observed live session.
- **Single writer is project-level**, via `lab/ownership.py`. A unique tmux
  session is not ownership. A **live lease blocks everything, whoever holds
  it** — the tmux check only sees inside WSL, so a native Windows session is
  invisible to it and the lease is what covers that. Freshness decides: a
  heartbeat inside the TTL means somebody is writing; a stale lease must never
  freeze the project permanently. The lease belongs to the agent that will
  **write**, which on a handover is the successor.
- **Liveness is decided before quota.** `checkpoint` and `continue` mean
  "persist state and keep working" and presume a running agent; for a stopped
  one they are not valid outcomes. Deciding from the usage percentage alone let
  the 80–90% band swallow a handover for 40 minutes while a qualified successor
  sat idle — see [reports/20261204-auto-resume-rca.md](reports/20261204-auto-resume-rca.md).
  A successor's eligibility is judged on **its own** quota, never gated on ours.
- **A live session is not continuation.** A client can start and read nothing.
  Continuation requires an artifact the resumed agent wrote itself, in
  `reports/relay-continuation-receipt.jsonl`.
- **The decision modules must stay inert.** `lab/quota_relay.py` and
  `lab/ownership.py` contain no `subprocess`, `Popen` or `os.exec`, and tests
  assert it. Starting an agent stays an ordinary, reviewable action.
- **Simulation is not acceptance.** A rehearsal PASS never substitutes for an
  observed continuation in `reports/relay-watch-evidence.jsonl`.
- **Never force a native session transplant** from Windows into the WSL managed
  launcher. Where a transcript cannot cross, hand over through `HANDOFF.md` and
  say plainly that the transcript did not come with it.
- The **Windows CLIs, sessions and credentials stay untouched** as the fallback.
