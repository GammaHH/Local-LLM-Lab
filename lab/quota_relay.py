"""Quota-aware relay: decide when to checkpoint and when to hand over.

Division of labour, chosen to avoid reinventing anything that exists:

  * Agent Bridge owns quota measurement. It already reports both agents' 5-hour
    and weekly windows, and `scripts/mcp_probe.py` proved an external process
    can read that without starting an agent session. This module never asks an
    API for a number.
  * This module owns only the decision -- parse, compare against thresholds,
    and say what should happen. It is pure, so it is testable without network,
    credentials or a running agent.
  * Something else owns execution. Deliberately not here: starting a CLI is the
    part that touches the user's environment, and it stays behind the same
    permission review as any other such action.

The thresholds come from the milestone: checkpoint at 80%, consider relay at
90%.
"""
import re

CHECKPOINT_PCT = 80
RELAY_PCT = 90
# A successor is only worth handing to if it has real room. Handing to an agent
# at 85% would just move the problem and burn a relay.
SUCCESSOR_MAX_PCT = 60
# Hard ceiling on relays per window. Without it, two agents near their limits
# could hand work back and forth indefinitely.
MAX_RELAYS_PER_WINDOW = 3

_AGENT = re.compile(r"^(\w[\w-]*)\s*\(highest:\s*(\d+)%\s*used\)", re.M)


def parse_usage(text):
    """Pull each agent's worst-case percentage out of the bridge's report.

    The per-agent `highest:` figure is used rather than the individual windows
    because it is the binding constraint and the one field whose wording is
    stable across the two agents -- claude reports session/week, codex reports
    5-hour/weekly/credits, but both carry `highest:`.
    """
    out = {}
    for name, pct in _AGENT.findall(text or ""):
        out[name] = int(pct)
    return out


def decide(usage, self_agent, relays_this_window=0,
           checkpoint_pct=CHECKPOINT_PCT, relay_pct=RELAY_PCT,
           successor_max_pct=SUCCESSOR_MAX_PCT,
           max_relays=MAX_RELAYS_PER_WINDOW, detail=None):
    """Return (action, reason, successor).

    action is one of:
      continue   -- nothing to do
      checkpoint -- past the checkpoint threshold; persist state, keep working
      relay      -- past the relay threshold and a successor has room
      hold       -- past the relay threshold but handing over is not safe
    """
    if self_agent not in usage:
        return ("hold", f"no quota reading for {self_agent}; refusing to act on a "
                        "missing measurement rather than assuming either way", None)

    mine = usage[self_agent]

    if mine < checkpoint_pct:
        return ("continue", f"{self_agent} at {mine}%, below the {checkpoint_pct}% "
                            "checkpoint threshold", None)

    if mine < relay_pct:
        return ("checkpoint", f"{self_agent} at {mine}%, at or past the "
                              f"{checkpoint_pct}% checkpoint threshold but below "
                              f"the {relay_pct}% relay threshold", None)

    # Past the relay threshold. Everything from here is a reason not to relay
    # unless it is actually safe.
    if relays_this_window >= max_relays:
        return ("hold", f"already relayed {relays_this_window} times this window "
                        f"(limit {max_relays}); stopping rather than looping", None)

    # Defence in depth on credits. The percentage ceiling below already
    # excludes an exhausted agent, but an agent whose plan limit is reached is
    # refused on its own evidence rather than inferred from a number, because
    # spending credits is a cost and must never happen automatically.
    # Observed live: "codex ... plan limit reached, running on credits (1 left)".
    paying = {name for name, info in (detail or {}).items()
              if isinstance(info, dict) and info.get("on_credits")}

    candidates = sorted(
        ((pct, name) for name, pct in usage.items()
         if name != self_agent and pct <= successor_max_pct
         and name not in paying),
        key=lambda pair: pair[0],
    )
    if not candidates and paying:
        who = ", ".join(sorted(paying))
        return ("hold", f"{self_agent} at {mine}% but {who} has reached its plan "
                        "limit and is running on credits; handing over would "
                        "spend them, which is never automatic", None)
    if not candidates:
        others = ", ".join(f"{n} {p}%" for n, p in sorted(usage.items())
                           if n != self_agent) or "none known"
        return ("hold", f"{self_agent} at {mine}% but no successor is under "
                        f"{successor_max_pct}% ({others}); a handover would move "
                        "the problem rather than solve it", None)

    pct, name = candidates[0]
    return ("relay", f"{self_agent} at {mine}%, past the {relay_pct}% relay "
                     f"threshold; {name} at {pct}% has room", name)


# ---------------------------------------------------------------------------
# Same-agent auto resume
# ---------------------------------------------------------------------------
# Quota exhaustion is usually temporary: the window resets and the original
# agent can finish its own work, with its own session history, which is strictly
# better context than any handover. Cross-agent relay stays the fallback for
# when the wait would be too long.
#
# "Quota has actually recovered" is decided by MEASUREMENT, never by predicting
# a clock. The bridge does report reset times, but they arrive as localised
# prose -- "resets Dec 4, 2:10am (Asia/Taipei)" from Claude and
# "resets 每日上午02:16" from Codex -- and parsing that into a datetime would be
# a fragile guess about formatting in exchange for nothing. The percentage
# dropping is direct evidence; a reset time is a promise. Reset text is captured
# verbatim for display only.

RESUME_MAX_PCT = 60

# Two real wordings, both observed from the bridge:
#   "credits 1 available"                       -- plan quota still fine
#   "plan limit reached, running on credits (1 left)" -- quota spent, PAYING
# The second was missed by a regex written only for the first, which is why
# this is matched from observed output rather than an assumed format.
_CREDITS = re.compile(r"credits?\s+(\d+)\s+available|credits?\s*\((\d+)\s*left\)", re.I)
_ON_CREDITS = re.compile(r"plan limit reached|running on credits", re.I)
_RESETS = re.compile(r"resets?\s+([^,()\n]+)", re.I)


def parse_usage_detail(text):
    """Per-agent percentage plus credits and reset text, for display and guards.

    Credits are singled out because spending them is a cost. An agent whose
    window is exhausted but which still has credits must NOT be treated as
    recovered: resuming there would consume them.
    """
    text = text or ""
    blocks, current = {}, None
    for line in text.splitlines():
        head = _AGENT.match(line.strip())
        if head:
            current = head.group(1)
            blocks[current] = {"highest_pct": int(head.group(2)),
                               "credits": None, "on_credits": False,
                               "resets": [], "lines": []}
            continue
        if current and line.strip():
            blocks[current]["lines"].append(line.strip())
            credits = _CREDITS.search(line)
            if credits:
                blocks[current]["credits"] = int(credits.group(1)
                                                 or credits.group(2))
            if _ON_CREDITS.search(line):
                blocks[current]["on_credits"] = True
            for reset in _RESETS.findall(line):
                reset = reset.strip()
                if reset and reset not in blocks[current]["resets"]:
                    blocks[current]["resets"].append(reset)
    return blocks


def decide_resume(usage, self_agent, task_complete, workdir_ok, lease_holder,
                  resumes_done=0, resume_max_pct=RESUME_MAX_PCT,
                  max_resumes=1, detail=None, interrupted=False):
    """Should the original agent pick its own work back up? (action, reason)

    Returns one of:
      done     -- the task is finished; never re-trigger
      continue -- nothing was interrupted; the agent is simply working
      wait     -- quota has not recovered yet
      hold     -- recovered, but resuming is not safe or not ours to do
      resume   -- every condition is met; continue exactly once

    All four of the user's conditions are required, and each is a separate
    refusal so a log says which one stopped it.
    """
    # 1. Never re-trigger completed work. Checked first: a finished task makes
    #    every other consideration irrelevant.
    if task_complete:
        return ("done", "the task is already complete; resuming would repeat "
                        "finished work")

    # 1b. There must be something to resume. Found by rehearsal: without this,
    #     a healthy agent at 12% with an unfinished task was told to resume
    #     itself, because low usage plus unfinished work looked like a recovered
    #     interruption. `interrupted` defaults to False so the quiet case is
    #     "carry on", never a spurious relaunch.
    if not interrupted:
        return ("continue", "nothing was interrupted; the agent is working and "
                            "has no suspended task to resume")

    if resumes_done >= max_resumes:
        return ("hold", f"already auto-resumed {resumes_done} time(s) "
                        f"(limit {max_resumes}); further continuation is a "
                        "human decision, not an automatic one")

    # 2. Quota must have actually recovered, by measurement.
    if self_agent not in usage:
        return ("hold", f"no quota reading for {self_agent}; refusing to resume "
                        "on a missing measurement")
    mine = usage[self_agent]
    if mine > resume_max_pct:
        return ("wait", f"{self_agent} still at {mine}%, above the "
                        f"{resume_max_pct}% resume ceiling; quota has not "
                        "recovered yet")

    # On credits: a rehearsal showed the guard originally written here was
    # unreachable, because it re-tested a percentage the check above had already
    # rejected. It is removed rather than left as false assurance.
    #
    # The percentage gate is sufficient, and this is why: `highest_pct` reflects
    # the usage WINDOWS only, while credits are extra capacity beyond them. So a
    # figure at or below the ceiling means a window genuinely reset, never that
    # credits are masking an exhausted one. Credits can only add headroom, never
    # substitute for a reset, so resuming under this gate cannot be a decision to
    # spend them. The same ceiling applied to successors (SUCCESSOR_MAX_PCT)
    # stops a relay INTO an agent that would have to spend credits to work.

    # 3. The working directory must be the right one.
    if not workdir_ok:
        return ("hold", "the working directory does not match the task's "
                        "repository; resuming elsewhere would write to the "
                        "wrong checkout")

    # 4. No other agent may be writing.
    if lease_holder and lease_holder.get("agent") != self_agent:
        return ("hold", f"{lease_holder.get('agent')} currently owns this "
                        "repository; single writer forbids a second one")

    return ("resume", f"{self_agent} back to {mine}%, task unfinished, working "
                      "directory correct and no other writer; continuing once")


# Official resume interfaces, confirmed from each CLI's own --help rather than
# assumed:
#   codex queue --thread <uuid|name> --message <text> [--resume]
#   claude --resume <session-id>  |  claude --continue
#
# Neither is invoked from here. This builds the argv a supervisor would run, so
# that starting an agent stays an ordinary, reviewable action and the launchers
# are untouched.
RESUME_EXIT_CODE_IS_NOT_EVIDENCE = (
    "codex queue --resume documents that 'a failed resume produces a warning and "
    "the command still succeeds', so exit 0 does not establish that the thread "
    "resumed. Confirm by observing the session itself."
)


def resume_command(agent, session, message=None, workdir=None):
    """Build the official resume invocation. Returns (argv, caveat).

    Raises ValueError rather than guessing when a session reference is missing:
    resuming the wrong session is worse than not resuming.
    """
    if agent == "codex":
        if not session:
            raise ValueError("codex queue needs --thread; refusing to guess a thread")
        if not message:
            raise ValueError("codex queue needs --message; an empty resume would "
                             "wake a session with no instruction")
        return (["codex", "queue", "--thread", session,
                 "--message", message, "--resume"],
                RESUME_EXIT_CODE_IS_NOT_EVIDENCE)

    if agent == "claude":
        # --resume <id> is preferred over --continue: --continue picks "the most
        # recent conversation", which is not necessarily the task's own session
        # if anything else ran in between.
        if session:
            return (["claude", "--resume", session], None)
        return (["claude", "--continue"],
                "no session id was given, so this continues the most recent "
                "conversation, which may not be the task's session")

    raise ValueError(f"no official resume interface known for {agent!r}")


# ---------------------------------------------------------------------------
# Binding the decision to the supported migration mechanism
# ---------------------------------------------------------------------------
# Cross-agent handover uses session-handoff's own handoff_migrate tool, which
# was verified bidirectionally: the managed launcher stops the source client,
# converts the transcript, and resumes the target through each CLI's official
# interface (`codex ... resume <thread>`, `claude --resume <id>`). Nothing here
# reimplements that, and nothing here executes it -- a plan is returned for a
# supervisor to carry out under ordinary permission review.

MIGRATE_TOOL = "handoff_migrate"


def migrate_request(source_agent, target_agent, session_id, workspace):
    """Build the handoff_migrate arguments. Raises rather than guessing."""
    if not session_id:
        raise ValueError("handoff_migrate needs the source session id; refusing "
                         "to migrate an unidentified session")
    if not workspace or not str(workspace).strip():
        raise ValueError("handoff_migrate needs an absolute workspace")
    if source_agent == target_agent:
        raise ValueError("source and target are the same agent")
    return {
        "name": MIGRATE_TOOL,
        "arguments": {
            "source_client": source_agent,
            "source_session_id": session_id,
            "target_client": target_agent,
            "workspace": str(workspace),
        },
    }


def plan(usage, self_agent, session_id=None, workspace=None, *,
         task_complete=False, workdir_ok=True, lease_holder=None,
         relays_this_window=0, resumes_done=0, detail=None,
         interrupted=False):
    """One entry point: measurement in, a concrete plan out.

    Resume is considered before relay, because the original agent finishing its
    own work with its own history is better than any handover. Relay is the
    fallback for when its quota has not come back.
    """
    if task_complete:
        return {"action": "done", "reason": "the task is complete", "execute": None}

    resume_action, resume_why = decide_resume(
        usage, self_agent, task_complete, workdir_ok, lease_holder,
        resumes_done=resumes_done, detail=detail, interrupted=interrupted)
    if resume_action == "resume":
        argv, caveat = resume_command(self_agent, session_id,
                                      message="Continue the task recorded in the "
                                              "handoff; quota has reset.")
        return {"action": "resume", "reason": resume_why, "agent": self_agent,
                "execute": {"kind": "argv", "argv": argv}, "caveat": caveat}

    relay_action, relay_why, successor = decide(
        usage, self_agent, relays_this_window=relays_this_window, detail=detail)

    if relay_action == "relay" and successor:
        if lease_holder and lease_holder.get("agent") not in (None, self_agent):
            return {"action": "hold",
                    "reason": f"{lease_holder.get('agent')} owns this repository; "
                              "single writer forbids handing over into it",
                    "execute": None}
        try:
            request = migrate_request(self_agent, successor, session_id, workspace)
        except ValueError as exc:
            return {"action": "hold", "reason": f"cannot migrate: {exc}",
                    "execute": None}
        return {"action": "relay", "reason": relay_why, "agent": successor,
                "execute": {"kind": "mcp_tool", "server": "session-handoff",
                            "call": request},
                "handover": {"from": self_agent, "to": successor}}

    # checkpoint / continue / wait / hold all mean "do not hand over now".
    if relay_action == "checkpoint":
        return {"action": "checkpoint", "reason": relay_why, "execute": None}
    if resume_action == "wait" and relay_action == "continue":
        return {"action": "continue", "reason": relay_why, "execute": None}
    return {"action": relay_action if relay_action != "continue" else resume_action,
            "reason": relay_why if relay_action != "continue" else resume_why,
            "execute": None}
