# Verification — Stop hook migration, and Ollama's effective inference settings

2026-12-03. Both items verified by reading the running system, not the
repository.

## 1. The Dune Stop Hook had not been migrated

**FAIL at the outset, now PASS.** Before this cycle Local-LLM-Lab had no hooks
at all:

- `D:\Local-LLM-Lab\.claude\settings.json` — did not exist.
- `D:\Local-LLM-Lab\.claude\settings.local.json` — existed, but held only the
  permission grants this session accumulated (created 17:32 today).
- `C:\Users\Owner\.claude\settings.json` — no `hooks` key.

OB-SF's own configuration was read but **not modified**: its
`.claude/settings.json` is still dated Dec 1 16:35, and `git status` in that
worktree reports nothing under `.claude/`.

### What was reused, and what was added

The OB-SF architecture was already generic where it counted — the hook
protocol, the blocking decision, both stop events wired the same way — so it was
reused rather than reinvented. The one thing it lacked was a seam between the
generic part and the project's acceptance conditions, which were welded into
the same script. The split follows that seam and goes no further:
`lab/stop_gate_core.py` is generic, `configs/stop-gate.json` is this project's.

Two things were added deliberately:

- **Loop prevention.** The OB-SF hook does not handle `stop_hook_active`, so a
  violation it could not fix would block forever. Both that flag and an
  independent on-disk counter are now honoured.
- **An authorization boundary.** A check that *could not run* — permission
  denied, missing tool, exhausted disk, CUDA OOM, timeout — now **allows** the
  stop, because blocking there would push an agent to keep attempting something
  it is not permitted to do. Only a clean failure can block. A real failure
  alongside a blocker still blocks, so a blocker cannot launder one.

OB-SF's acceptance condition (comment governance) was **not** copied. This
project's gates are its own: the full test suite and `Test-V2Syntax.ps1`, the
two that `CLAUDE.md` already requires. Training is deliberately not a check.

### Verified by execution, not by inspection

| Behaviour | Result |
| --- | --- |
| Normal pass-through, against the **real** 172 tests + syntax gate | **PASS** — emitted `{}`, exit 0 |
| Abnormal interception | **PASS** — `{"decision":"block","reason":...}` carrying the failing check's name and output |
| Loop prevention via `stop_hook_active` | **PASS** — released without running any check |
| Loop prevention via the counter | **PASS** — block, block, then **allow** on the third |
| A blocker allows the stop | **PASS** — permission denial, missing binary, OOM, disk-full and timeout each release |
| A failure beside a blocker still blocks | **PASS** |
| Corrupt state file, malformed payload, unreadable adapter | **PASS** — none wedges the session |

27 permanent regression tests in `tests/test_stop_gate.py`, inside the normal
suite: **172 tests pass**.

### Is it live in *this* session? Not yet — and that is not a failure

**PARTIAL, by construction.** Claude Code reads settings when a session
*starts*. `.claude/settings.json` was written mid-session, so this session is
still running without it. `reports/stop-gate-evidence.jsonl` **does not exist**,
which is the honest confirmation: no hook has fired.

That file is the only real proof, and it can only be collected afterwards. The
first entry not attributable to a manual run means a live session loaded the
gate. The manual verification above deliberately wrote its evidence to a
temporary file so this signal stays clean.

## 2. Ollama's Flash Attention and KV cache — previously configured

**I was wrong about this and the correction matters.** I reported that no Flash
Attention or KV-cache verification existed, having searched the repository. The
repository's silence was not evidence about the machine. Read from the running
server's own startup log:

| Setting | Effective value |
| --- | --- |
| `OLLAMA_FLASH_ATTENTION` | **true** |
| `OLLAMA_KV_CACHE_TYPE` | **q4_0** |
| `OLLAMA_CONTEXT_LENGTH` | **125000** |
| `OLLAMA_GPU_OVERHEAD` | 536870912 (512 MB reserved) |
| `OLLAMA_MAX_LOADED_MODELS` | 1 |
| `OLLAMA_KEEP_ALIVE` | 10m |
| `OLLAMA_VULKAN` | true |
| `OLLAMA_MODELS` | `C:\Users\Owner\.ollama\models` |

Four are persisted as **User** environment variables, so they survive a
restart: `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q4_0`,
`OLLAMA_CONTEXT_LENGTH=125000`, `OLLAMA_GPU_OVERHEAD=536870912`. The server
(pid 18548, `ollama serve`) started 2026-12-02 23:58, after they were set.

Evidence: `reports/20261203-ollama-server.log` and
`reports/20261203-ollama-effective-config.txt`.

### Two consequences

**It corrects an earlier explanation of mine.** I attributed the 125,000-token
context that spilled 27% of the F16 model onto CPU to Ollama "auto-selecting"
it. It did not: `OLLAMA_CONTEXT_LENGTH=125000` set it explicitly. The
observation was right and my explanation of it was wrong.

**It changes the inference sweep's arithmetic.** The KV cache is already
`q4_0`, roughly a quarter of `f16`, and this is a hybrid-attention model where
only 8 of 32 layers hold a KV cache at all. Long contexts are therefore far
cheaper here than a uniform 32-layer transformer would suggest. The sweep must
measure against this configuration rather than assume `f16` KV.

No Ollama setting was changed. They are global server settings, which
`CLAUDE.md` places off limits, and they are already favourable.
