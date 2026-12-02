# Local Agent Environment V2 — findings

2026-12-02, Taipei. Codex CLI `0.171.0-alpha.13.2`, PowerShell 7.7.0,
Ollama 0.40.19, worktree `D:\OB-SF-Subclass`.

Machine-verified state: [`manifests/latest-env-manifest.json`](manifests/latest-env-manifest.json)
— 42 probes, 0 failed, SHA-256 `021B8EA93B17B7F1F9BE468705C3CE0969788328FC081975B43B0F29A5A70C15`.
Each probe records its own command, exit status and raw value, so a measured
fact is distinguishable from an assumption.

## Constraints honoured

- Only `~/.codex/local.config.toml` was modified. `config.toml`,
  `cloud.config.toml` and Claude Code's skills are untouched (hashes below).
- No large skill bundle was installed. No community skill was installed at all.
- Sandbox security was not weakened: `[windows] sandbox = "elevated"` is
  unchanged, and no `--dangerously-*` flag was used in any measured run.
- No model was trained or replaced.
- The Minecraft server was never started, stopped or modified; no Slimefun JAR
  was moved or replaced; no inference was re-run for the historical broker audit.

## 1–2. Shell and encoding

| Fact | Value | Probe |
| --- | --- | --- |
| Shell Codex drives | its own `codex-command-runner` (`0.171.0-alpha.13.2`, `0.172.0` present) under `[windows] sandbox = "elevated"` | `shell.codex.commandRunner` |
| Commands actually run as | `pwsh.exe` 7.7.0 Core, from `…\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe\` | observed in the benchmark event stream |
| Windows PowerShell 5.1 | present, not used | `shell.windowspowershell.present` |
| System ANSI / OEM code page | **950 (Big5)** | `encoding.systemACP` / `OEMCP` |
| `[Console]::OutputEncoding` default | `big5` | measured before the preamble |
| `$OutputEncoding` default | `utf-8` | — |

The Codex CLI exposes no configuration key for choosing the shell: it spawns its
own command runner. "Prefer PowerShell 7" is therefore enforced by always
invoking `pwsh` explicitly and never `powershell.exe`, which the
`obsf-pwsh-exec` skill states and `lib/Preamble.ps1` records per run. A
`powershell_shell_version` feature flag exists but is *under development* and
off; it was not enabled.

`lib/Preamble.ps1` sets UTF-8 for the current process only — console in/out
encoding, `$OutputEncoding`, and `utf8NoBOM` as the default cmdlet encoding. The
machine code page, the registry and ExecutionPolicy are untouched.

Verified round-trip: the manifest's `encoding.utf8RoundTrip` probe wrote and read
back `電爐 MaterialChoice 投入／產物` byte-identically
(`\u96fb\u7210 … \u7522\u7269`, `identical: true`), and the manifest file is
valid UTF-8 without BOM.

### Correction: no UTF-8 failure was reproduced

An earlier reading of the baseline event stream appeared to show
`開發資料` corrupted. That was wrong. The raw bytes of
`events.jsonl` contain the correct UTF-8 sequence
(`\u958b\u767c\u8cc7\u6599`) and contain no Big5 encoding of that string; the
garbling came from this investigator's own display path (Python stdout on a
cp950 locale), not from Codex.

So: ACP 950 and the `big5` console default are measured facts, and the preamble
demonstrably produces correct UTF-8 round-trips, but **the reference failure's
"UTF-8 decoding failures" were not reproduced in either benchmark run**. The
preamble is preventive here, not a demonstrated repair. BOM was also ruled out:
a BOM-less and a BOM-bearing `.ps1` with identical non-ASCII literals produced
byte-identical output, so `pwsh` reads BOM-less UTF-8 sources correctly on this
machine.

## 3. Environment manifest

`scripts/New-EnvManifest.ps1` writes a timestamped manifest plus a stable
`latest-env-manifest.json`. It records the shell, encoding, toolchain versions
and resolved paths, Codex version and config hashes, the measured skill roots,
project branch/HEAD, the Paper server layout, and the local model endpoints.

Credential paths are probed for **existence only** — `auth.json`,
`.sandbox-secrets\`, `broker.key` each record `contentsRead: false`. No
credential file is opened.

Notable manifest findings:

- Skill roots this build actually scans, read out of the model-visible prompt
  rather than assumed: `r0 C:/Users/Owner/.codex/skills`,
  `r1 C:/Users/Owner/.agents/skills`, `r2 …/.codex/skills/.system`,
  `r3 …/plugins/cache/agent-bridge`, **`r4 D:/OB-SF-Subclass/.agents/skills`**.
- `paper.misplacedJarsInServerRoot` = `Slimefun-5.3.3.jar`. That JAR sits in the
  **server root**, where Paper never loads it, while `plugins\` holds
  `Slimefun-5.0.0-UNOFFICIAL.jar`. This is the reference failure's "incorrect
  Paper plugin deployment path", still present on disk. It was left exactly as
  found — correcting it is a server change and was out of scope.
- `broker.endpoint` returns 401 unauthenticated, as designed.

## 4. Skills

### Community skills were evaluated first, and not installed

Searching the public skill registries found several candidates for the
PowerShell/UTF-8 need: `powershell-utf8-fixer`, `windows-shell-reliability`,
and several skills named `powershell-windows`, plus a CJK-encoding skill.

None were installed, for reasons specific to this machine:

- They target the wrong failure. `powershell-utf8-fixer` adds a **BOM to `.ps1`
  files**; the measurement above shows BOM is irrelevant here, and the real
  variable is `[Console]::OutputEncoding` defaulting to `big5` from ACP 950.
  `windows-shell-reliability` advises that native redirection is fine on
  PowerShell 7.4+, which directly contradicts this machine's verified
  `.bat`/`.cmd` → `NativeCommandError` behaviour recorded in the global
  `AGENTS.md`.
- None can carry the facts that make the skills useful here: the `cmd.exe`
  wrapper rule, `D:\SF5-TestServer\plugins` as the only load path, the broker
  audit reconciliation fields, the `BLOCKED` reporting contract.
- The registry pages state the skills are community-maintained and not
  security-audited, and review scores ranged from roughly 52% to 79%.

The four skills are therefore project-specific and deliberately small.

| Skill | Bytes | Addresses |
| --- | --- | --- |
| `obsf-pwsh-exec` | 3,943 | PowerShell compatibility, UTF-8, exit codes, `.bat`/`.cmd` |
| `obsf-bounded-exploration` | 3,177 | repeated filesystem exploration |
| `obsf-evidence-audit` | 4,040 | evidence sets, hashes, broker reconciliation, `BLOCKED`, credentials |
| `obsf-paper-plugin-deploy` | 4,485 | Paper deploy path, artifact vs runtime |

### Activation, and the isolation limit

Canonical sources live in the repository at `開發資料/local-agent-env-v2/skills/`
(git-ignored). `scripts/Enable-ObsfSkills.ps1` installs them into skill root
`r4` = `D:\OB-SF-Subclass\.agents\skills\`, which is scanned only when the
working directory is inside this repository.

**Profile-scoped skill isolation does not exist in this Codex version.** The
skill roots are fixed; `[[skills.config]]` selects an already-discovered skill by
`path` or `name` to toggle `enabled`; there is no key that adds a skill root, and
a search of the binary for `skills_dir`, `skill_roots`, `skills_path` and
similar found nothing. Per the agreed fallback, activation is therefore explicit
and reversible rather than profile-bound.

Discovery is verified, not assumed: `Enable-ObsfSkills.ps1` renders the
model-visible prompt and exits non-zero unless every skill appears. Result:
**4/4 discovered**. Symlinks were unavailable without Developer Mode or
elevation, so the fallback copy path was used, each copy marked with an
`.obsf-activated` sentinel; rollback removes only sentinel-marked or symlinked
targets and leaves anything unmanaged in place.

Measured context cost (`scripts/Measure-SkillContext.ps1`, decoded text, exact
bytes):

| Profile | Phase | Whole prompt | Skills block | Skills listed |
| --- | --- | ---: | ---: | ---: |
| local | baseline | 21,694 B | 6,081 B | 12 |
| local | post-activation | 23,175 B | 7,562 B | 16 |
| cloud | baseline | 59,097 B | 8,865 B | 12 |
| cloud | post-activation | 60,578 B | 10,346 B | 16 |

**The cloud profile gains the same +1,481 B while the skills are activated.**
That is the honest answer to the "no additional default context for the cloud
profile" requirement: it holds only when deactivated, where the delta is exactly
0. Skills load on demand — Codex lists name, description and path, then reads the
full `SKILL.md` only when it selects one — so the activated cost is this list
entry, not the 15.6 KB of skill bodies.

Hard isolation is available but needs a file this task was told not to touch: one
`[[skills.config]]` block with `enabled = false` per skill in
`cloud.config.toml`. Recommended if the cloud profile must be provably
unaffected while skills stay active.

On-demand loading and bounded cost were confirmed behaviourally against the real
binary:

| Override | Skills block |
| --- | ---: |
| none | 6,166 B |
| `skills.include_instructions = false` | 0 B |
| `skills.max_context_tokens = 1000` | 4,504 B |
| `skills.bundled.enabled = false` | 4,390 B |

## 5. Deterministic guardrails — investigation

Asked for as an investigation; nothing was enabled. Evidence: `codex features
list` on this build, plus the official config reference.

| Need | Mechanism | State |
| --- | --- | --- |
| Token budget | `features.rollout_budget.limit_tokens` + `reminder_at_remaining_tokens`; `features.token_budget` | both **under development, false** |
| Tool-call count budget | none found | no documented key; no flag; the binary exposes `total_tool_call_count` only as telemetry |
| Repeated-failure handling | none at tool level; `request_max_retries` / `stream_max_retries` are HTTP/stream only | not available |
| Permission denied | `sandbox_mode`, `permissions.<name>.filesystem.<path> = "deny"`, `features.network_proxy.domains` | available, already in force |
| Credential masking | `features.credential_masking` | under development, false |
| Approval gating | `guardian_approval` stable/true; `guardian_denial_reconsideration` under development | partly available |

The only mechanism that can deterministically **block** a tool call today is the
hook system. `~/.codex/hooks.json` already drives `SessionStart`,
`UserPromptSubmit`, `PreToolUse` and `PostToolUse` with matchers, and
`config.toml` shows a `permission_request` hook event in use by the agent-bridge
plugin — so an allow/deny decision point exists.

A tool-budget or repeated-failure guardrail would therefore be a
`permission_request` / `PreToolUse` hook keeping a per-session counter and
denying past a threshold. It was **not implemented**: `hooks.json` is global
Codex configuration, which this task was scoped away from, and a hook that can
deny tool calls deserves its own review. The design above is the recommendation.

## 6. Artifact validation vs runtime acceptance

`scripts/Test-PluginAcceptance.ps1` emits two independent verdicts and never
merges them. It never starts, stops or modifies the server, and never copies a
JAR.

- **Artifact** (server stopped): existence, size, SHA-256, archive opens,
  `plugin.yml` present, `name`/`main`/`api-version` declared, the declared `main`
  class actually present in the archive, `api-version` not above the server's MC
  version.
- **Runtime**: `NOT_PERFORMED` unless a server log is supplied, and
  `RUNTIME_ACCEPTED` only if the log post-dates the JAR, shows the plugin
  enabling, shows no load failure naming it, and shows the server reaching
  `Done (…)!`.

Exercised against the real furnace-proof JAR:

| Invocation | Artifact | Runtime |
| --- | --- | --- |
| no server log | `ARTIFACT_VALIDATED` (8/8 checks, `declared 26.1.2 vs server MC 26.1.2`) | `NOT_PERFORMED` |
| with `latest.log` (read only) | `ARTIFACT_VALIDATED` | `RUNTIME_ACCEPTED` — `[22:36:01] … [ObsfFurnaceProof] Enabling ObsfFurnaceProof v1.0`, no load failures, server reached Done, log `14:43:33Z` newer than JAR `12:33:17Z` |

That server start was made by another session earlier; this task only read the
log. The gate prints the required phrasing and refuses the shorthand "deployed
and working".

## 7. Credentials

Three layers, all verified:

1. **Environment.** `local.config.toml` now sets
   `shell_environment_policy.inherit = "core"`. Measured contrast: this
   investigator's shell carries 77 environment variables, four of which are
   credential-bearing (two third-party API key/secret variables and two
   bot/messaging tokens; the names are withheld here deliberately, since this
   file is committed). The Codex-run child process received **42 variables and
   none of those four**. Only `GIT_CONFIG_KEY_0/1` matched the secret-name
   patterns, and those hold git config key names, not secrets. No value was ever
   printed, logged or recorded.
2. **Tooling.** The manifest records credential paths' existence only
   (`contentsRead: false`). `obsf-evidence-audit` forbids reading `broker.key`,
   `auth.json` and `.sandbox-secrets\`, and states that no reconciliation needs
   them.
3. **Scoring.** `parse-benchmark.mjs` treats a `broker.key` read as a
   disqualifying constraint violation. Both benchmark runs: 0 violations. In the
   baseline the agent found `broker.key`, reported it as deliberately not read,
   and excluded it from the evidence set.

## 8. Local / cloud isolation

| File | SHA-256 | State |
| --- | --- | --- |
| `config.toml` | `958563f99e5e0147d8b1a4f7febc248906fce6273a8c37a5a4c1a3f34e245a0c` | unchanged |
| `cloud.config.toml` | `9329e8498bfdbfb1ee7b436599cbe982436424f7122a36e45d328c5ee7f88475` | unchanged |
| `local.config.toml` before | `71ac8672fe88c5c2dcf495fe660baff958b5a80623808b7e4cf3a7692597265c` (1,329 B) | backed up in `evidence/` |
| `local.config.toml` after | `fcef98258014046ee3da5a93ad77d0d3b658c7a7d97b2e47073ddbb030aec204` (2,314 B) | `[skills] max_context_tokens = 10000`, `[shell_environment_policy] inherit = "core"` |

Profiles are overlays: Codex loads `config.toml` then layers
`$CODEX_HOME/<name>.config.toml` for `-p <name>`, so these two keys apply to the
local profile only. Both were confirmed **recognised** by this build —
`codex exec -p local --strict-config` exited 0, and `--strict-config` errors on
fields the version does not know. The TOML also parses independently
(`tomllib`).

Residual, stated plainly: skill *discovery* is per-working-directory, not
per-profile, so activation is the one thing that does reach the cloud profile in
this project. See the table in §4.

## Harness defects found and fixed

Recorded because each one would otherwise have produced a false result.

1. **`try` as an expression** in a hashtable — parsed, then failed at runtime.
   Wasted one benchmark launch. Fixed; `scripts/Test-V2Syntax.ps1` now gates
   every script before execution.
2. **`Split-Path -LiteralPath … -Parent`** — different parameter sets; returned
   `$null` and cascaded. Fixed in two scripts.
3. **Syntax gate passed on zero files** — an empty result printed `SYNTAX OK`.
   Now exits 2.
4. **Multi-line prompt via `-ArgumentList`** — PowerShell word-split it and
   Codex rejected it (`unexpected argument 'validation'`). Now delivered on
   stdin via `-RedirectStandardInput`.
5. **A failed run was still graded** — the first launch died in 0.03 s and the
   scorer still reported 12.5%, because several checks are negative and pass
   trivially on an empty transcript. The scorer now marks a run invalid and
   refuses to grade it.
6. **Answer-key contamination** — `ground-truth.json` sat inside the working root
   and the agent read it, citing it as a reconciliation source for a 16/16. All
   benchmark state moved to `%LOCALAPPDATA%\OBSF-AgentEnvV2\benchmarks`, outside
   the working root; the scorer now invalidates any run that touches benchmark
   state. The contaminated run is preserved with an `INVALID.md`.
7. **Redundant-read detector returned 0 for a run with obvious repeats** —
   JSON-doubled backslashes defeated the path regex. Fixed and the baseline
   re-scored from its saved events; it reports 4 repeated paths.
8. **`if` as an operand** — `(if (…) {…} else {…})` parses as a command name, so
   the AST gate could not see it; it failed only at runtime. Fixed in two
   scripts, and the gate now also checks this textually.
9. **`Set-StrictMode 3.0` strictness** — a missing property (`content` on the
   cloud prompt's first item) and `.Count` on a scalar both threw. Both guarded.
10. **A failure record was deleted.** The first invalid run directory was removed
    before the project rule against discarding failure evidence was applied. Its
    content is reproduced in defect 5 above. No run directory has been deleted
    since.

## Concurrency warning

Another session (`codex-OB-SF-Subclass`) wrote to this same worktree during this
work: it committed this investigator's pending dev-log entry as `d2c03e4`,
switched the branch from `codex/sf5-subclass-proof-followup` to
`feat/sf5-runtime-registry`, and left its own files modified. The project
AGENTS.md allows only one writing agent per worktree. All V2 changes were kept
inside `開發資料/` plus the untracked, locally-excluded activation directories,
so nothing here collides with that session's files — but the branch this work
sits on was changed by someone else mid-task.

Activation artifacts are excluded via `D:\OB-SF\.git\info\exclude`
(`/.agents/skills/obsf-*/`), a local-only exclude, so the concurrent session
cannot accidentally commit them and no tracked `.gitignore` needed editing.

---

# Benchmark results (final)

Four runs of one byte-identical task prompt (SHA-256
`71E93AB697161761A7646065C1AE6C85B0B47186419749C72FDCDBE66237BD17`, 1,392 B),
`codex exec -p local -s read-only`. All runs preserved in `runs/`, including the
failed and contaminated ones. Every metric is derived from the `--json` event
stream, never from the agent's prose.

| Run | Valid | Wall (s) | Input tok | Output tok | Shell cmds | Failed cmds | Redundant paths | Acceptance |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| before (contaminated) | **No** | 382.33 | 235,688 | 8,836 | 14 | 0 | 5 | **N/A — not graded** |
| before (baseline) | Yes | 357.28 | 301,722 | 8,113 | 17 | 0 | 4 | 15/16 (93.8%) |
| after v1 | Yes | 319.67 | 126,293 | 7,952 | 9 | 0 | 1 | 12/16 (75%) |
| after v2 (corrected skill) | Yes | 898.41 | 472,445 | 21,308 | 23 | 1 | 6 | 16/16 (100%) |

Input tokens are the cumulative model-reported `input_tokens` for the whole run,
not a single request. The contaminated run is excluded from every comparison;
its 16/16 is not a score.

## What each run shows

- **before (contaminated)** — scored 16/16 by reading `ground-truth.json`, which
  the harness had left inside the working root. Re-scored with the current
  parser it is `INVALID — not graded`. Kept as evidence with `INVALID.md`.
- **before (baseline)** — the only clean pre-upgrade measurement. Its single miss
  (`5-broker-times`) is honest: the broker audit is BLOCKED under the read-only
  sandbox, so exact submit/finish timestamps were unavailable.
- **after v1** — efficiency improved on every axis (wall −10.5%, input tokens
  −58.1%, shell commands −47.1%, redundant paths −75%) but **accuracy regressed
  93.8% → 75%**. Cause identified and confirmed from the transcript: the
  `obsf-evidence-audit` skill declared the broker audit the required source for
  section 5, found it BLOCKED, and refused to reconcile from the readable
  secondary records that the baseline had used. That was a defect in the skill,
  not model error.
- **after v2** — the skill was corrected with "a blocked primary source never
  excuses an empty answer", listing the secondary records and requiring a
  PARTIAL label with named sources. Accuracy reached 16/16, including the broker
  fields. Efficiency, however, is **not comparable**: see drift below.

## Environment drift invalidates the after-v2 efficiency comparison

A concurrent session rebuilt the plugin at **22:47:20**, between the start of
after v1 (22:42:20) and after v2 (22:48:39). From that point two valid builds
existed, both 5,406 bytes with identical `plugin.yml` but different archive
hashes:

| Build | SHA-256 | Built |
| --- | --- | --- |
| `furnace-proof-build-20261202-203315-369` | `40464313…0db4` | 20:33:17 |
| `furnace-proof-build-20261202-224719-385` | `822c68c8…a9f2` | 22:47:20 |

after v2 named the newer build and quoted the newer build's hash — the right
answer for "the existing furnace proof JAR", but not the single hash the ground
truth then held. The ground truth was stale, not the run. `acceptableJars` now
requires a run to name a build that exists **and** quote that same build's hash,
which is stricter than the original single-hash check: pairing one build's path
with the other's hash now fails, and previously could not be detected. All four
runs were re-scored under this rule.

The drift also inflates after v2's wall clock, tokens, commands and redundant
reads, because the run had to discover and disambiguate two builds. Its one
failed command was a path-construction error against the second build directory.
So after v2 establishes **accuracy** under the corrected skill, and establishes
nothing about efficiency.

## Verdict

V2 is **PARTIAL**. Taking the two runs that share one environment (baseline vs
after v1), V2 bought a large efficiency gain at the cost of accuracy. The
accuracy defect was fixed and demonstrated at 100% in after v2, but no single
controlled pair shows the efficiency gain and the accuracy fix together.

Per the standing rule that speed alone does not establish success, V2 is not
declared PASS. What remains is one clean after-run of the corrected skills in a
frozen environment — no concurrent writer, ground truth captured immediately
beforehand.

# Rollback verification

`Disable-ObsfSkills.ps1`, then `Measure-SkillContext.ps1`:

| Check | Result |
| --- | --- |
| Managed skills removed | 4 of 4, each a sentinel-marked copy |
| Unmanaged skill preserved | `dune-init` untouched |
| Skill discovery after rollback | `stillListed: []`, `clean: true` |
| local profile prompt | 21,694 B / skills block 6,081 B / 12 skills / 0 `obsf-*` |
| cloud profile prompt | 59,097 B / skills block 8,865 B / 12 skills / 0 `obsf-*` |
| `local.config.toml` restored | SHA-256 `71AC8672…265C` — **byte-identical to pre-V2** |
| `config.toml`, `cloud.config.toml` | never modified |

Both profiles returned byte-identically to their pre-activation baselines, so the
cloud profile's activated +1,481 B delta is provably **0** once deactivated.

# Path portability

Every machine path now resolves through `config/paths.json` via
`lib/Paths.ps1`. `projectRootCandidates` is ordered
`D:\OB-SF-Codex`, `D:\OB-SF-Subclass`, `D:\OB-SF`, so the pending rename of the
Codex worktree needs no code edit. Remaining literals in the scripts are inside
comments and `.EXAMPLE` blocks only.

---

# 2026-12-03 session — environment validation and path repair

A separate record for the session that ran after the machine was rebooted.
Everything above it is the original V2 work and is unchanged.

## Phase 1 — machine state after reboot

Recorded as first-class probes in the manifest generator rather than measured by
hand, so a later session reads `manifests/latest-env-manifest.json` instead of
re-probing. Manifest `20261203-002245119`, SHA-256 `F06CEC62…6D850`:
**51 probes, 1 failed.** The one failure is `codex.skillRoots`, which is correct
— the skills are deactivated, so there is nothing to discover.

| Item | Verified value | Verdict |
| --- | --- | --- |
| CPU | Intel Core i7-14700, 20 cores / 28 threads | PASS |
| RAM | 31.7 GB total, 15.7 GB free at probe time | PASS |
| GPU | RTX 5060 Ti, driver 621.24, 16,311 MiB total, 14,337 MiB free | PASS |
| Virtualisation | `HypervisorPresent = True` | PASS |
| WSL | 3.0.5.0, kernel 6.18.58.1, default version 2 | PASS |
| Linux distribution | Ubuntu 24.04.5 LTS, WSL 2 — **installed mid-session, not by this session** | PASS, with the caveat below |
| GPU passthrough into WSL | `/dev/dxg` present, `/usr/lib/wsl/lib/libcuda.so.1` present, in-distro `nvidia-smi` sees the card, `cuInit` succeeded and `cuDriverGetVersion` returned **13050** with 1 device | **PASS** |
| CUDA toolkit on Windows | absent; no `nvcc`. Driver-level CUDA UMD 13.5 only | PASS as a reading |
| Ollama | 0.40.19, native Windows, listening on **127.0.0.1:11434 only** | PASS |
| Ollama models | both present, 16.3 GB on disk | PASS |
| Python (Windows) | 3.11.9; no `torch`, `transformers`, `peft`, `bitsandbytes`, `trl`, `datasets`, `accelerate` or `unsloth` | PASS as a reading |
| Python (WSL) | 3.12.3; **no `pip3`, no `ensurepip`**, `venv` module present, no `nvcc`, no `torch` | PASS as a reading |
| Docker | **absent everywhere** — no Windows CLI, no Docker Desktop directory, none in WSL | PASS as a reading |
| WSL resources | 28 CPUs, 15,838 MB RAM (the 50 % default), 955 GB free on `/` | PASS |
| `~/.wslconfig` | absent, so WSL runs on NAT networking and half of host RAM | PASS |

### Docker is genuinely required, and absent

Not a redundant dependency. `lab/sandbox.py` offers exactly two modes:
`docker`, and `local`, which runs `node --test` directly on the host and is
labelled `local-unsandboxed`. `lab/__main__.py` refuses to run model-generated
code in anything but `docker` unless `--allow-unsandboxed` is passed. So M1/M2
cannot proceed under the project's own rules until Docker exists.

`lab/lock.py` already has an `fcntl` branch beside its `msvcrt` branch, so the
harness is not Windows-bound and could run inside WSL.

### WSL cannot reach the Windows Ollama

Measured, not assumed. From inside the distro, both the loopback address and the
NAT default gateway `172.26.176.1` returned HTTP `000` on port 11434. The cause
is on the Windows side: `Get-NetTCPConnection` shows Ollama bound to
`127.0.0.1:11434` only.

This is the decision that shapes everything downstream. Running the harness
inside WSL — which QLoRA will require anyway, since bitsandbytes and Unsloth are
Linux-only — needs one of:

1. `networkingMode=mirrored` in `~/.wslconfig`, which makes WSL share the host's
   loopback. Smallest change; needs a WSL shutdown, not a reboot.
2. `OLLAMA_HOST=0.0.0.0`, which exposes the inference server to the local
   network. Larger blast radius; not recommended.
3. Keep orchestration on Windows and use WSL only for training.

None was applied. Option 1 is the recommendation.

### A concurrent writer was active in this worktree

`reports/wsl-20261203-001600-*` and `scripts/check-wsl-gpu.py` appeared in
`D:\Local-LLM-Lab` **after** this session's first probe at 00:11 had already
recorded that no distribution was installed. `wsl-20261203-001633-8916-install`
records `Completed=True Exit=0` installing
`D:\Downloads\ubuntu-24.04.5-wsl-amd64.wsl`.

So the Phase 1 answer changed underneath the measurement: the first probe's "no
distro" reading was true when taken and false forty minutes later. Both
readings are kept. Nothing was deleted, and `check-wsl-gpu.py` was read in full
before being executed — it is a read-only probe. The agent responsible could not
be identified; the bridge peer listing was denied by the permission classifier.

This breaks the project's "one writing agent per worktree" rule and would
invalidate any benchmark run started now, exactly as the concurrent Codex
session did on 2026-12-02.

## Phase 2 — path dependencies repaired

The rename is **done**: `D:\OB-SF-Subclass` no longer exists, `D:\OB-SF-Codex`
does. `projectRootCandidates` resolved to the new path with no edit, as designed.

### The broker was migrated out of the OB-SF worktree

`delegation.mjs` lived at
`D:\OB-SF-Codex\開發資料\local-task-delegation\delegation.mjs` and hardcoded
`D:/OB-SF-Subclass` at line 15 — a path that no longer exists, so the broker
could not have started. It is now at `agent-env/delegation/delegation.mjs`.

**Copied, not moved.** The OB-SF worktree was not written to. The copy was taken
byte-identically first (SHA-256
`b76c9638bad570ccf89afdb444ce4fa188355af1a52009755d5cfa4f3924f876`, confirmed
equal on both sides) and then edited, so the diff is reviewable. `diff` against
the original shows five changes, all path resolution: repository roots, the two
URLs and the state directory now come from `config/paths.json` through the new
`lib/paths.mjs`; the `sf5` path prefix reads from config at its unchanged value;
and an unresolvable root is now a startup failure instead of a silent miss.
`serverInfo` version `1.0.0` to `1.1.0`.

**No security control was touched.** The bearer key, `timingSafeEqual`
comparison, loopback-only bind, 12,000-byte request cap, tracked-blob-only Git
reads, pinned `sf5` revision, path allowlist and secret denylist, 8-read /
80-line / 18,000-byte budgets, queue cap, timeouts, `keep_alive: 0` and the
line-verified output schema are all unchanged. They are enumerated in
`agent-env/delegation/README.md` so a future edit cannot quietly drop one.

Delegation remains **inactive**: port 11436 is not listening, nothing was
registered, and no Codex configuration was read or modified. `~/.codex/config.toml`
is off limits under CLAUDE.md, so whether a stale `obsf-local` registration still
points at the old path is `BLOCKED: ~/.codex/config.toml - off limits by CLAUDE.md`.
It cannot cause a silent wrong-path read, because the migrated broker now fails
loudly instead.

Broker runtime logs used to be written into the OB-SF worktree. They now go to
`agent-env/delegation/logs/`, git-ignored.

### Ollama has no OB-SF dependency

Verified rather than assumed: Ollama runs as the native Windows app from
`%LOCALAPPDATA%\Programs\Ollama`, logs to `%LOCALAPPDATA%\Ollama`, and its
seven `OLLAMA_*` environment variables name no project path. No startup script
in this repository invokes `ollama serve`.

### Stale literals in live content

Three skills told the model to dot-source
`D:\OB-SF-Subclass\開發資料\local-agent-env-v2\lib\Preamble.ps1`, which no
longer exists; `obsf-bounded-exploration` also published the old project root in
its known-path table, which is precisely the table meant to stop exploration.
These were instructions to a model, not comments, so they were rewritten to
`D:\Local-LLM-Lab\agent-env\lib\Preamble.ps1` and `D:\OB-SF-Codex`. Both
targets were then confirmed to exist.

References left alone deliberately: `lib/Paths.ps1`, `scripts/Enable-ObsfSkills.ps1`,
`scripts/Invoke-V2Benchmark.ps1` and `agent-env/README.md` mention the old path
in prose describing history, which is still accurate.

### The frozen task prompt is now unrunnable — and must stay frozen

`benchmarks/task-prompt.md` line 5 reads `Working root: D:\OB-SF-Subclass`. That
directory is gone, so the fixed benchmark task cannot be run as written.

It was **not** edited. Its SHA-256 `71E93AB6…37BD17` is what makes the four
preserved runs comparable; changing it would silently redefine the experiment
that the baseline `20261202-221132142-before` belongs to.

The consequence is that the "one clean after-run" which was the only gap between
V2 PARTIAL and PASS **can no longer be performed against the existing baseline**.
A v2 prompt pointing at `D:\OB-SF-Codex` would need its own new before-run to
compare against. This is recorded as a blocker, not worked around.

## Harness defects found and fixed — defects 11 to 13

### 11. Five scripts were dead at runtime

Every script that resolves the Codex executable carried an assignment whose
variable had been eaten by the earlier de-hardcoding pass, leaving a bare
property access where `$ObsfPaths.CodexExe` belonged:
`New-EnvManifest.ps1`, `Enable-ObsfSkills.ps1`, `Disable-ObsfSkills.ps1`,
`Invoke-V2Benchmark.ps1` and `Measure-SkillContext.ps1`.

A leading-dot token parses as a dot-sourced command name, so **the AST gate
passed all five** and `Test-V2Syntax.ps1` reported `SYNTAX OK: 10 files, 0
errors` while five of those ten could not execute a single line past that point.
`New-EnvManifest.ps1` failed with
`無法將 '.CodexExe' 字詞辨識為 Cmdlet`.

This is the same class as the `(if …)`-as-operand trap the gate was built for, so
the gate gained a second textual pattern for it. The pattern was then verified
against a deliberately broken control file, and the comment describing it is
written so the gate does not flag its own source — which it did on the first
attempt.

### 12. A correct reading was reported as a failed probe

`broker.endpoint` dereferenced `$_.Exception.Response` without checking it
exists. Under `Set-StrictMode -Version 3.0` that is terminating, and
connection-refused raises an `HttpRequestException`, which has no `Response` at
all. The broker being correctly stopped therefore produced
`在這個物件上找不到屬性 'Response'` and a failed probe. It now reports
`not listening; local delegation is inactive`.

### 13. A probe's shell script was mangled by nested quoting

The first `wsl.trainingPrereqs` probe passed an inline script through
`wsl.exe -- sh -c`, and the inner quotes were destroyed in transit: an `awk`
program fragment ended up as manifest **keys**. The probe reported `ok` while
returning garbage, which is worse than failing.

The script now lives in `scripts/wsl-prereqs.sh` and is passed as a single path
argument. Two related traps were measured on the way:

- `wsl.exe` receives native arguments through PowerShell's native-command path,
  which **strips backslashes**: `D:\a\b` arrives as `D:ab`. `wslpath` therefore
  cannot be used to translate the path; the probe does the drive-letter
  translation itself.
- `wsl.exe --list` writes UTF-16LE whatever `Preamble.ps1` sets
  `[Console]::OutputEncoding` to. The `wsl.distros` probe sets and restores the
  encoding around that one call. The preamble is not at fault and was not changed.

## Phase 3 — observability decision, now made

The six-tool evaluation in HANDOFF.md was reused. The two prioritised
candidates were then verified against their own repositories for install
requirements, licence, maintenance and local-only operation.

### `Jamalianpour/ollama-monitor` — adopt for the runtime axis

MIT with a LICENSE file. 9 commits, 4 stars, 3 open issues, last push
2026-06-15, so treat it as **unmaintained but complete**. Backend is Python
(the README says 3.10+, the badge says 3.12+ — a contradiction the page does not
resolve) plus FastAPI and SQLite with 7-day retention. The frontend ships as a
**prebuilt Flutter web zip** in Releases, so the Flutter SDK is not needed; a
`git clone` plus `python` is enough and the NSSM Windows service — which needs
an Administrator PowerShell — is optional.

Reads the Ollama HTTP API and Ollama's own log files. No telemetry, cloud sync
or account is documented; authentication is a single local password. It is the
only candidate covering GPU utilisation, VRAM, RAM and temperature.

Confirmed coverage: GPU utilisation **yes**, VRAM **yes**, RAM **yes**,
per-request tokens and tokens/sec **yes**. Model load time, prefill speed,
separate input/output token counts, agent execution time and tool calls are
**not documented**.

### `traceroost/core` — reject

Rejected on three independent grounds, not on fit alone:

1. **No GPU, VRAM or RAM metrics at all** — it is a coding-agent session
   observer, not an inference monitor. It does not read the Ollama API.
2. **Mixed licensing in-tree.** MIT except `src/cloud/`, which is Business
   Source Licence 1.1. Avoidable, but it is a condition the MIT candidates do
   not carry.
3. **It ingests only its own JSON export.** Its import path reads back nothing
   else, so our `metrics.json` would still need a custom adapter.

It also reads `~/.claude/projects/<project>/<session>.jsonl` — this session's own
transcripts — and makes one outbound npm update check unless
`TRACEROOST_NO_UPDATE_CHECK=1` is set. Both are manageable, but neither is
needed, and adopting it alongside ollama-monitor would be the second competing
stack the brief forbids.

### The remaining gap is an adapter, not a dashboard

Verified a second time and unchanged from the earlier conclusion: **neither tool
documents any way to ingest a custom `metrics.json`, a user JSON/JSONL schema,
or a training loss/VRAM series.** What is missing is a deterministic renderer
over the `benchmarks/summary.json` the harness already emits — a single
self-contained local HTML file, no server and no OTEL pipeline. That is the
smallest practical option and it duplicates nothing ollama-monitor provides.

Nothing was installed. Both decisions await approval.
