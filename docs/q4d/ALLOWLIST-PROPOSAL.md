# Unattended permissions — proposal, not applied

Nothing here is wired up. `configs/relay-claude-permissions.proposed.json` is
read by no process until the user approves it.

## What happens today

| Agent | Unattended behaviour |
| --- | --- |
| Claude (`acceptEdits`) | Edits files in the workspace. A shell command waits for approval, so the session stalls. |
| Codex (trusted project, `workspace-write`) | Edits files and runs commands inside its sandbox. Anything leaving the sandbox waits. |

## What a command list can and cannot do

An agent that may edit files and run the tests can run any code, by editing a
test. The list below limits accidents and prompt stalls. It is **not** a security
boundary. The `deny` entries match command text only and can be bypassed the
same way.

## Options

| Option | Unattended capability | Boundary | Cost |
| --- | --- | --- | --- |
| A. Keep as is | Claude documents and edits only; Codex also runs tests | Claude's prompts, Codex's sandbox | none |
| B. Command list | Claude also runs the tests and reads git state | accidents only | approve the JSON file |
| C. Claude Code sandbox | Commands run confined, without prompts | OS-level (bubblewrap) | `sudo apt install bubblewrap socat` in WSL, by the user |

**Recommendation: A for enabling the schedule now, then C.** Codex already
covers test execution inside a real sandbox. B buys little and reads as safer
than it is.

## If B is approved

The watcher would pass `--settings <file>` on its own Claude launches only, so
interactive sessions are unaffected. It needs one more acceptance run showing
that the allowed command runs and a denied one does not.

## Not covered by any option

`llama-server` and GPU measurements run on Windows, outside the WSL sandbox.
Unattended Q4D inference work stays unavailable; a relayed agent can prepare
scripts and documents for it.
