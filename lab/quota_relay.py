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
                  max_resumes=1, detail=None, interrupted=False, window=None):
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
    #    Both windows when they are known, and the SUMMARY figure only as a
    #    labelled fallback. Comparing the summary figure to one ceiling is the
    #    single-figure decision this project's own rules forbid, and it is
    #    wrong in both directions: a spent short window hides behind a healthy
    #    weekly average, and a spent weekly budget is reported as though an
    #    hour's patience would fix it. The two documented ceilings are applied
    #    to the two windows -- short <= resume_max_pct, weekly <=
    #    SUCCESSOR_WEEKLY_MAX_PCT. NEITHER CEILING IS RAISED by this: it only
    #    stops them being collapsed into one number.
    mine = usage[self_agent]
    if window:
        ok, why, blocker = assess(window, short_max=resume_max_pct,
                                  weekly_max=SUCCESSOR_WEEKLY_MAX_PCT)
        if not ok:
            return ("wait", f"quota has not recovered enough to resume: {why}")
    elif mine > resume_max_pct:
        return ("wait", f"{self_agent} still at {mine}% (summary figure only, "
                        f"windows not reported), above the {resume_max_pct}% "
                        "resume ceiling; quota has not recovered yet")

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
        # `queue --resume` only enqueues and exits, leaving no live session;
        # `resume <id> <prompt>` is the interactive form (codex-cli 0.173.0).
        return (["codex", "resume", session, message],
                RESUME_EXIT_CODE_IS_NOT_EVIDENCE)

    if agent == "claude":
        # --resume <id> is preferred when a session id is known: --continue
        # picks "the most recent conversation", which is not necessarily the
        # task's own session if anything else ran in between.
        if session:
            # Without a prompt the resumed session sits idle and reads nothing.
            argv = ["claude", "--resume", session]
            return (argv + [message] if message else argv, None)
        # With no session id, a session is started SEEDED FROM THE HANDOFF
        # rather than with --continue. Two reasons, the second learned by
        # trying it: --continue resumes whatever ran last, which is not
        # necessarily this task; and a Windows session cannot be carried
        # natively into the WSL managed launcher anyway, so the handoff record
        # is the sanctioned way across. A seeded session also produces visible
        # model output, which is what makes continuation provable.
        if not message:
            raise ValueError("a resume without a session id needs a message "
                             "pointing at the handoff; refusing to start a "
                             "session with no instruction")
        return (["claude", message],
                "no session id was available, so this starts a fresh session "
                "seeded from the handoff record rather than resuming a native "
                "session; context comes from HANDOFF.md, not the transcript")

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


def start_command(agent, message, workspace=None):
    """Start a FRESH session of an agent, seeded from the handoff record.

    The fallback for a cross-agent handover when no live source session exists
    to migrate -- which is the normal case for an autonomous watcher, since by
    then the source agent has usually already stopped. Native migration keeps
    the transcript and is preferred whenever a session id is available; this
    keeps the task, via HANDOFF.md, and is the sanctioned way across rather
    than forcing a native session transplant.

    Both CLIs accept a positional prompt, confirmed from their own --help:
      claude [options] [prompt]
      codex  [OPTIONS] [PROMPT]
    """
    if agent not in ("claude", "codex"):
        raise ValueError(f"no known way to seed a session for {agent!r}")
    if not message or not str(message).strip():
        raise ValueError("refusing to start a session with no instruction")
    return ([agent, str(message)],
            "a fresh session seeded from the handoff record, not a native "
            "resume: the task carries over through HANDOFF.md while the "
            "previous transcript does not")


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


def _handover(self_agent, successor, session_id, workspace, resume_message,
              reason, lease_holder):
    """Build a handover: native migration when possible, handoff-seeded when not.

    One implementation, shared by the running-agent relay path and the
    stopped-agent path, so the two can never drift apart on fidelity or on the
    single-writer check.
    """
    if lease_holder and lease_holder.get("agent") not in (None, self_agent,
                                                          successor):
        return {"action": "hold",
                "reason": f"{lease_holder.get('agent')} owns this repository; "
                          "single writer forbids handing over into it",
                "execute": None}
    # Native migration first: it carries the transcript. It needs a live source
    # session, so when there is none -- the normal case for an autonomous
    # watcher, because by then the source agent has stopped -- fall back to
    # seeding the successor from the handoff rather than refusing to hand over
    # at all. Refusing was the earlier behaviour and it meant nothing happened
    # autonomously, which defeated the point.
    try:
        request = migrate_request(self_agent, successor, session_id, workspace)
        return {"action": "relay", "reason": reason, "agent": successor,
                "execute": {"kind": "mcp_tool", "server": "session-handoff",
                            "call": request},
                "fidelity": "native: transcript carried across",
                "handover": {"from": self_agent, "to": successor}}
    except ValueError as exc:
        try:
            argv, caveat = start_command(
                successor,
                resume_message or ("Continue the task recorded in HANDOFF.md; "
                                   "the previous agent ran out of quota."),
                workspace)
        except ValueError as inner:
            return {"action": "hold",
                    "reason": f"cannot hand over: {inner}", "execute": None}
        return {"action": "relay", "reason": reason, "agent": successor,
                "execute": {"kind": "argv", "argv": argv},
                "fidelity": "handoff-seeded: task carried, transcript not",
                "caveat": caveat,
                "why_not_native": f"native migration unavailable ({exc})",
                "handover": {"from": self_agent, "to": successor}}


def plan(usage, self_agent, session_id=None, workspace=None, *,
         task_complete=False, workdir_ok=True, lease_holder=None,
         relays_this_window=0, resumes_done=0, detail=None,
         interrupted=False, windows=None, read_at=None, now=None,
         resume_max_pct=RESUME_MAX_PCT, resume_message=None,
         self_running=True):
    """One entry point: measurement in, a concrete plan out.

    LIVENESS IS DECIDED BEFORE QUOTA. `self_running` says whether this agent is
    actually working. It defaults to True, which is what every caller before it
    existed implicitly assumed -- and that assumption was the defect: see the
    stopped-agent branch below for the real failure it caused.

    Resume is considered before relay, because the original agent finishing its
    own work with its own history is better than any handover. Relay is the
    fallback for when its quota has not come back.
    """
    if task_complete:
        return {"action": "done", "reason": "the task is complete", "execute": None}

    # A stale or undated reading is refused before anything else is considered,
    # because every branch below trusts these numbers. Only checked when a
    # timestamp is supplied, so existing callers that pass none are unaffected.
    if read_at is not None or now is not None:
        import time as _time
        fresh, why = reading_is_fresh(read_at, now if now is not None else _time.time())
        if not fresh:
            return {"action": "hold", "reason": f"refusing to act: {why}",
                    "execute": None}

    # Both windows, when available. This is the check that distinguishes "wait
    # an hour" from "wait days", and a single summary figure cannot.
    if windows:
        state, why, blockers = waiting_state(windows, self_agent,
                                             self_running=self_running)
        if state == "WAITING_FOR_RESET":
            return {"action": "WAITING_FOR_RESET", "reason": why,
                    "blockers": blockers, "execute": None}

    resume_action, resume_why = decide_resume(
        usage, self_agent, task_complete, workdir_ok, lease_holder,
        resumes_done=resumes_done, detail=detail, interrupted=interrupted,
        resume_max_pct=resume_max_pct,
        window=(windows or {}).get(self_agent))
    if resume_action == "resume":
        message = resume_message or ("Continue the task recorded in the "
                                     "handoff; quota has reset.")
        if session_id:
            argv, caveat = resume_command(self_agent, session_id, message=message)
        else:
            # No thread to resume is not a reason to guess one, or to give up.
            argv, caveat = start_command(self_agent, message, workspace)
        return {"action": "resume", "reason": resume_why, "agent": self_agent,
                "execute": {"kind": "argv", "argv": argv}, "caveat": caveat}

    # ---- A STOPPED agent with unfinished work is a different question ----
    #
    # Found by a real failure, not by rehearsal. On 2026-12-04 at 02:21 and
    # again at 02:41 nothing was running at all -- `tmux ls` reported "no server
    # running" -- Claude's weekly budget sat at 83%, and Codex was at short 0% /
    # weekly 19% on plan quota, a fully qualified successor. The watcher logged
    # `checkpoint` both times and did nothing, for 40 minutes, with a willing
    # successor sitting there.
    #
    # `checkpoint` means "persist state and keep working". It PRESUMES someone
    # is working. Because the choice was made from the usage percentage alone,
    # the 80-90% band swallowed the handover: decide() returns `checkpoint`
    # there and never looks for a successor, since it only searches for one past
    # the relay threshold. The same presumption sat in can_continue(), which
    # cheerfully reported that Claude "can continue its own work" when Claude
    # was not running.
    #
    # So liveness is now decided first and quota second. When nobody is working,
    # neither `checkpoint` nor `continue` is a legitimate outcome: there is
    # nothing to checkpoint and nothing continuing, and returning either throws
    # away the window in which a successor was available. The successor's
    # eligibility is judged on its own quota by assess(); this agent's own
    # percentage is irrelevant to whether somebody else can pick the work up.
    if not self_running:
        if relays_this_window >= MAX_RELAYS_PER_WINDOW:
            return {"action": "hold",
                    "reason": f"already relayed {relays_this_window} times this "
                              f"window (limit {MAX_RELAYS_PER_WINDOW}); stopping "
                              "rather than looping",
                    "execute": None}
        successor, why, blockers = successor_for(windows or {}, self_agent,
                                                 usage=usage, detail=detail)
        if successor:
            return _handover(
                self_agent, successor, session_id, workspace, resume_message,
                f"{self_agent} is stopped with unfinished work and cannot "
                f"resume ({resume_why}); {why}", lease_holder)
        return {"action": "WAITING_FOR_RESET",
                "reason": f"{self_agent} is stopped and cannot resume "
                          f"({resume_why}), and {why}. The checkpoint is "
                          "preserved, and the ACTUAL quota is re-read before "
                          "anything acts -- a scheduled reset time is never "
                          "taken as proof of recovery.",
                "blockers": blockers, "execute": None}

    relay_action, relay_why, successor = decide(
        usage, self_agent, relays_this_window=relays_this_window, detail=detail)

    if relay_action == "relay" and successor and windows:
        ok, why, blocker = assess(windows.get(successor))
        if not ok:
            return {"action": "hold",
                    "reason": f"{successor} is not an eligible successor: {why}",
                    "blocker": blocker, "execute": None}

    if relay_action == "relay" and successor:
        return _handover(self_agent, successor, session_id, workspace,
                         resume_message, relay_why, lease_holder)

    # checkpoint / continue / wait / hold all mean "do not hand over now".
    if relay_action == "checkpoint":
        return {"action": "checkpoint", "reason": relay_why, "execute": None}
    if resume_action == "wait" and relay_action == "continue":
        return {"action": "continue", "reason": relay_why, "execute": None}
    return {"action": relay_action if relay_action != "continue" else resume_action,
            "reason": relay_why if relay_action != "continue" else resume_why,
            "execute": None}


# ---------------------------------------------------------------------------
# Per-window assessment: short-term AND weekly, never one alone
# ---------------------------------------------------------------------------
# Deciding on a single `highest` figure conflates two very different
# situations. A spent 5-hour window with a healthy weekly budget means "wait
# about an hour"; a spent weekly budget with a fresh short window means "wait
# days, and no amount of short-term patience helps". Collapsing them to one
# number loses exactly the information needed to choose between waiting and
# handing over, so both are now parsed and both must pass.
#
# Observed wordings, which is why these are matched from real output:
#   claude: "Current session: 58% used" / "Current week (all models): 81% used"
#   codex:  "5-hour window 100% used" ... "weekly 19% used"

SUCCESSOR_WEEKLY_MAX_PCT = 80

_SHORT = re.compile(r"(?:current session|5-hour(?:\s+window)?|session)\s*:?\s*"
                    r"(\d+)%\s*used", re.I)
_WEEKLY = re.compile(r"(?:current week[^:]*|weekly)\s*:?\s*(\d+)%\s*used", re.I)

# A reading older than this is not evidence any more. Quota moves; a stale
# number is worse than none because it looks authoritative.
MAX_READING_AGE_SECONDS = 900


def parse_windows(text):
    """Both windows per agent, plus credit state. Missing stays None.

    None means "not reported", never 0: treating an absent figure as zero usage
    would invent headroom that may not exist.
    """
    out = {}
    current = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        head = _AGENT.match(line)
        if head:
            current = head.group(1)
            out[current] = {"agent": current, "highest": int(head.group(2)),
                            "short": None, "weekly": None, "credits": None,
                            "on_credits": False, "resets": []}
            continue
        if not current or not line:
            continue
        info = out[current]
        short = _SHORT.search(line)
        if short and info["short"] is None:
            info["short"] = int(short.group(1))
        weekly = _WEEKLY.search(line)
        if weekly and info["weekly"] is None:
            info["weekly"] = int(weekly.group(1))
        credits = _CREDITS.search(line)
        if credits:
            info["credits"] = int(credits.group(1) or credits.group(2))
        if _ON_CREDITS.search(line):
            info["on_credits"] = True
        for reset in _RESETS.findall(line):
            reset = reset.strip()
            if reset and reset not in info["resets"]:
                info["resets"].append(reset)
    return out


def assess(info, short_max=SUCCESSOR_MAX_PCT, weekly_max=SUCCESSOR_WEEKLY_MAX_PCT):
    """Is this agent fit to be given work? (eligible, reason, blocker).

    blocker names which constraint failed, so a caller can tell a short wait
    from a long one:
      credits  -- paying per request; never automatic
      short    -- short-term window spent; resets in roughly an hour
      weekly   -- weekly budget spent; resets in days
      unknown  -- not enough information to say
    """
    if not info:
        return (False, "no quota reading for this agent", "unknown")

    name = info.get("agent", "agent")

    # Credits first: it is a cost question, not a capacity question, and it must
    # not be overridden by a healthy-looking percentage.
    if info.get("on_credits"):
        left = info.get("credits")
        return (False, f"{name} has reached its plan limit and is running on "
                       f"credits ({left} left); spending them is never automatic",
                "credits")

    short, weekly = info.get("short"), info.get("weekly")
    if short is None and weekly is None:
        # Fall back to the summary figure rather than refusing outright, but say
        # so, because a single number cannot distinguish the two waits.
        highest = info.get("highest")
        if highest is None:
            return (False, f"{name} reported no usable figures", "unknown")
        if highest > short_max:
            return (False, f"{name} at {highest}% (summary figure only, windows "
                           f"not reported) exceeds {short_max}%", "unknown")
        return (True, f"{name} at {highest}% by summary figure only", None)

    if weekly is not None and weekly > weekly_max:
        return (False, f"{name} weekly budget at {weekly}%, above {weekly_max}%; "
                       "a short-term reset will not help", "weekly")
    if short is not None and short > short_max:
        return (False, f"{name} short-term window at {short}%, above {short_max}%; "
                       "this recovers on the short cycle", "short")

    parts = []
    if short is not None:
        parts.append(f"short {short}%")
    if weekly is not None:
        parts.append(f"weekly {weekly}%")
    return (True, f"{name} has room ({', '.join(parts)})", None)


def binding_pct(info):
    """The window that will stop this agent first."""
    if not info:
        return None
    vals = [v for v in (info.get("short"), info.get("weekly")) if v is not None]
    if not vals:
        return info.get("highest")
    return max(vals)


def can_continue(info, relay_pct=RELAY_PCT):
    """Can this agent keep doing its OWN work right now?

    Deliberately a different question from assess(). assess() asks whether an
    agent is fit to be GIVEN work, and uses conservative ceilings so a
    successor is not handed a task it will immediately stall on. An agent
    already working needs no such margin: it may continue until its own relay
    threshold. Conflating the two would have declared a wait while Claude sat at
    81% weekly and was working perfectly well -- which is exactly what an
    earlier version of this file did.
    """
    if info and info.get("on_credits"):
        return (False, f"{info.get('agent', 'agent')} is running on credits; "
                       "continuing would spend them", "credits")
    pct = binding_pct(info)
    if pct is None:
        return (False, "no quota reading", "unknown")
    if pct >= relay_pct:
        _, _, blocker = assess(info)
        return (False, f"binding window at {pct}%, at or past the {relay_pct}% "
                       "relay threshold", blocker or "short")
    return (True, f"binding window at {pct}%, below {relay_pct}%", None)


def successor_for(windows, self_agent, usage=None, detail=None, exclude=()):
    """Who is fit to take this work over? (name, reason, blockers).

    Used when the current agent is STOPPED. Successor choice then has nothing to
    do with the current agent's own percentage -- the only question is who can
    pick the work up -- which is precisely what the relay-threshold search in
    decide() cannot express, because it never runs below 90%.

    Eligibility is assess(): both windows, with the credits refusal first, so an
    agent that would have to spend credits is never named a successor. Of the
    eligible, the one with the most room wins.
    """
    windows = dict(windows or {})
    # An agent that appears in the summary reading but has no window block would
    # otherwise be invisible here. Fall back to its summary figure, which
    # assess() labels as such rather than treating as a full reading.
    for name, pct in (usage or {}).items():
        if name not in windows:
            info = dict((detail or {}).get(name) or {})
            info.setdefault("agent", name)
            info.setdefault("highest", pct)
            windows[name] = info

    blockers, candidates = {}, []
    for name, info in windows.items():
        if name == self_agent or name in exclude:
            continue
        ok, why, blocker = assess(info)
        if ok:
            candidates.append((binding_pct(info) or 0, name, why))
        else:
            blockers[name] = {"blocker": blocker, "reason": why,
                              "resets": (info or {}).get("resets", [])}

    if not candidates:
        detail_text = "; ".join(f"{n}: {b['reason']}"
                                for n, b in sorted(blockers.items()))
        return (None, "no other agent is eligible to take the work"
                      + (f" ({detail_text})" if detail_text else ""), blockers)

    candidates.sort()
    _, name, why = candidates[0]
    return (name, f"{name} is eligible to take it over: {why}", blockers)


def waiting_state(windows, self_agent, relay_pct=RELAY_PCT, self_running=True):
    """Should everything stop and wait? (state, reason, blockers)

    WAITING_FOR_RESET only when the current agent cannot continue AND no other
    agent is eligible to take over. If the current agent can still work, there
    is nothing to wait for.
    """
    windows = windows or {}
    blockers = {}
    for name, info in windows.items():
        ok, why, blocker = assess(info)
        if not ok:
            blockers[name] = {"blocker": blocker, "reason": why,
                              "resets": info.get("resets", [])}

    mine = windows.get(self_agent)
    if self_running:
        keep_going, why_continue, _ = can_continue(mine, relay_pct=relay_pct)
        if keep_going:
            return (None,
                    f"{self_agent} can continue its own work ({why_continue})",
                    blockers)
    elif self_agent not in blockers:
        # Stopped, but its own quota is fit to receive work again: that is a
        # resume, not a wait. can_continue() is deliberately NOT consulted on
        # this branch -- it asks whether a RUNNING agent may keep going, and
        # there is no running agent to ask about. Asking it anyway is what
        # reported "claude can continue its own work" about an agent that had
        # already stopped.
        return (None, f"{self_agent} is stopped but its own quota is eligible; "
                      "this is a resume, not a wait", blockers)

    eligible = [n for n in windows if n != self_agent and n not in blockers]
    if eligible:
        return (None, f"{', '.join(sorted(eligible))} could take over", blockers)

    kinds = {b["blocker"] for b in blockers.values()} or {"unknown"}
    if kinds == {"credits"}:
        horizon = "every agent is running on credits"
    elif "weekly" in kinds:
        horizon = "a weekly budget is exhausted, so this is a wait of days"
    elif "unknown" in kinds:
        horizon = "quota could not be read, so the wait is of unknown length"
    else:
        horizon = "short-term windows only, so this recovers on the short cycle"
    return ("WAITING_FOR_RESET",
            f"{self_agent} cannot continue and no agent can take the work: "
            f"{horizon}. The checkpoint is preserved, and the ACTUAL quota will "
            "be re-read before anything resumes -- a scheduled reset time is "
            "never taken as proof of recovery.",
            blockers)


# Two budgets, deliberately separate. The WINDOW budget limits successful
# launches per quota window and refills when the window rolls over. The FAILURE
# budget (retry_gate) counts consecutive broken launches and never refills on
# its own, because a new quota window does not repair a broken launcher.
WINDOW_SECONDS = 5 * 3600
_WINDOW_COUNTERS = ("actions_this_window", "resumes_done", "relays_this_window")


def roll_window(state, short_pct, now):
    """Refill the window budget once the window has measurably rolled over.

    `short_pct` is {agent: short-window percentage} from this reading. Usage
    only falls when a window resets, so a drop is a measured recovery. Mutates
    state and returns whether it refilled.
    """
    if not any(state.get(k, 0) for k in _WINDOW_COUNTERS):
        return False
    opened = state.get("window_opened")
    if opened is None:
        # Counters from before windows were tracked: start the clock now.
        state["window_opened"], state["window_short"] = now, dict(short_pct)
        return False
    before = state.get("window_short", {})
    dropped = any(pct < before[a] for a, pct in short_pct.items() if a in before)
    if not dropped and now - opened < WINDOW_SECONDS:
        return False
    for key in _WINDOW_COUNTERS:
        state[key] = 0
    state.pop("window_opened", None)
    state.pop("window_short", None)
    return True


def record_action(state, short_pct, now, handover=False):
    """Charge one successful launch to the window budget. Mutates state."""
    if state.get("window_opened") is None:
        state["window_opened"], state["window_short"] = now, dict(short_pct)
    state["actions_this_window"] = state.get("actions_this_window", 0) + 1
    key = "relays_this_window" if handover else "resumes_done"
    state[key] = state.get(key, 0) + 1
    return state


_NOT_WRITERS = ("app-server", "exec-server", "mcp-server", "remote-control")


def writer_agent(cmdline):
    """Which agent this process line is writing as, or None.

    A Codex app-server daemon is plumbing that outlives every session; counting
    it as a writer blocked all recovery.
    """
    tokens = str(cmdline).split()
    for index, token in enumerate(tokens[:2]):
        name = token.rsplit("/", 1)[-1]
        if name in ("claude", "codex"):
            rest = tokens[index + 1:index + 4]
            return None if any(t in _NOT_WRITERS for t in rest) else name
    return None


# A launch that fails costs budget exactly like one that succeeds. Without this,
# the `unproven` path retried on every tick for as long as quota allowed.
MAX_LAUNCH_FAILURES = 3
BACKOFF_BASE_SECONDS = 20 * 60


def retry_gate(state, now):
    """(allowed, reason) for another launch, given the failures recorded so far."""
    failures = state.get("launch_failures", 0)
    if failures >= MAX_LAUNCH_FAILURES:
        return False, (f"circuit open: {failures} consecutive failed launches; "
                       "a human must clear launch_failures after fixing the cause")
    wait = state.get("retry_not_before", 0) - now
    if wait > 0:
        return False, f"backing off after a failed launch; {int(wait)}s remaining"
    return True, "within the retry budget"


def record_launch_failure(state, now):
    """Count a failed launch and push the next attempt further out. Mutates state."""
    failures = state.get("launch_failures", 0) + 1
    state["launch_failures"] = failures
    state["retry_not_before"] = now + BACKOFF_BASE_SECONDS * 2 ** (failures - 1)
    return state


def reading_is_fresh(read_at, now, max_age=MAX_READING_AGE_SECONDS):
    """A stale reading is refused rather than trusted.

    Returns (fresh, reason). A missing timestamp is not fresh: an undated
    number cannot be shown to describe the present.
    """
    if read_at is None:
        return (False, "the quota reading carries no timestamp, so it cannot be "
                       "shown to describe the present")
    age = now - float(read_at)
    if age < 0:
        return (False, f"the quota reading is timestamped {-age:.0f}s in the "
                       "future; refusing to trust a clock that disagrees")
    if age > max_age:
        return (False, f"the quota reading is {age:.0f}s old, past the "
                       f"{max_age}s limit; re-read before acting")
    return (True, f"reading is {age:.0f}s old")
