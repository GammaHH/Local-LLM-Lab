"""Rehearse every quota threshold against the real mechanism, without firing it.

Required before a real handoff: the plan each reading produces is printed, so
the thresholds can be inspected rather than discovered during a live handover.
Nothing is executed -- lab.quota_relay cannot execute, by test.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import quota_relay  # noqa: E402

WS = "/mnt/d/Local-LLM-Lab"
SESSION = "sim-session-0001"

SCENARIOS = [
    ("fresh start",                 {"claude": 12, "codex": 8},  {}),
    ("interrupted, quota back",     {"claude": 12, "codex": 8},  {"interrupted": True}),
    ("claude mid-window",           {"claude": 55, "codex": 12}, {}),
    ("claude at the checkpoint",    {"claude": 80, "codex": 12}, {}),
    ("claude near exhaustion",      {"claude": 89, "codex": 12}, {}),
    ("claude past the relay line",  {"claude": 92, "codex": 12}, {}),
    ("both near exhaustion",        {"claude": 95, "codex": 91}, {}),
    ("relay limit already reached", {"claude": 95, "codex": 5},
     {"relays_this_window": 3}),
    ("codex exhausted, claude free",{"claude": 10, "codex": 95},
     {"self_agent": "codex"}),
    ("quota reset, task unfinished",{"claude": 9,  "codex": 40}, {"interrupted": True}),
    ("quota reset, task finished",  {"claude": 9,  "codex": 40},
     {"task_complete": True, "interrupted": True}),
    ("already resumed once",        {"claude": 9,  "codex": 40},
     {"resumes_done": 1, "interrupted": True}),
    ("wrong working directory",     {"claude": 9,  "codex": 40},
     {"workdir_ok": False, "interrupted": True}),
    ("another agent owns the repo", {"claude": 95, "codex": 5},
     {"lease_holder": {"agent": "opencode"}}),
    ("credits left but window spent",{"claude": 95, "codex": 5},
     {"detail": {"claude": {"highest_pct": 95, "credits": 2}}}),
    # The 2026-12-04 02:21 failure, as a rehearsal line. Both of these ran
    # as `checkpoint` and did nothing while a qualified successor was idle.
    ("STOPPED, 83% weekly, codex free", {"claude": 83, "codex": 19},
     {"self_running": False, "interrupted": True}),
    ("RUNNING, 83% weekly, codex free", {"claude": 83, "codex": 19},
     {"self_running": True, "interrupted": True}),
    ("STOPPED, nobody has room",     {"claude": 83, "codex": 95},
     {"self_running": False, "interrupted": True}),
    ("STOPPED, task already done",   {"claude": 83, "codex": 19},
     {"self_running": False, "interrupted": True, "task_complete": True}),
]


def main():
    print(f"{'scenario':32s} {'self':7s} {'action':11s} plan")
    print("-" * 110)
    fired = 0
    for label, usage, kwargs in SCENARIOS:
        self_agent = kwargs.pop("self_agent", "claude")
        p = quota_relay.plan(usage, self_agent, session_id=SESSION,
                             workspace=WS, **kwargs)
        ex = p.get("execute")
        if ex is None:
            shape = "(nothing to run)"
        elif ex["kind"] == "argv":
            shape = " ".join(ex["argv"])
            fired += 1
        else:
            call = ex["call"]
            shape = (f"mcp {ex['server']}.{call['name']} "
                     f"{call['arguments']['source_client']}->"
                     f"{call['arguments']['target_client']}")
            fired += 1
        print(f"{label:32s} {self_agent:7s} {p['action']:11s} {shape}")
    print("-" * 110)
    print(f"{len(SCENARIOS)} scenarios, {fired} would act, "
          f"{len(SCENARIOS) - fired} correctly do nothing")
    print("nothing was executed: this is a rehearsal")
    return 0


sys.exit(main())
