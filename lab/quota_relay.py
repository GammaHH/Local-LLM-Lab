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
           max_relays=MAX_RELAYS_PER_WINDOW):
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

    candidates = sorted(
        ((pct, name) for name, pct in usage.items()
         if name != self_agent and pct <= successor_max_pct),
        key=lambda pair: pair[0],
    )
    if not candidates:
        others = ", ".join(f"{n} {p}%" for n, p in sorted(usage.items())
                           if n != self_agent) or "none known"
        return ("hold", f"{self_agent} at {mine}% but no successor is under "
                        f"{successor_max_pct}% ({others}); a handover would move "
                        "the problem rather than solve it", None)

    pct, name = candidates[0]
    return ("relay", f"{self_agent} at {mine}%, past the {relay_pct}% relay "
                     f"threshold; {name} at {pct}% has room", name)
