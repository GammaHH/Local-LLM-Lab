"""The ten acceptance conditions for the quota relay, as one table of cases.

Added to the existing suite rather than as a parallel harness. These are
SIMULATED: they prove the decision logic refuses and permits in the right
places. They are explicitly NOT evidence that a resume actually happened --
that requires observed continuation and is recorded separately in
reports/relay-watch-evidence.jsonl.
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import ownership, quota_relay  # noqa: E402


def win(agent, short=None, weekly=None, on_credits=False, credits=None,
        resets=(), highest=None):
    vals = [v for v in (short, weekly) if v is not None]
    return {"agent": agent, "short": short, "weekly": weekly,
            "on_credits": on_credits, "credits": credits,
            "resets": list(resets),
            "highest": highest if highest is not None else (max(vals) if vals else None)}


class ShortExhaustedWeeklyHealthy(unittest.TestCase):
    """1. Short-term window spent, weekly budget fine -> a SHORT wait."""

    def setUp(self):
        self.w = {"claude": win("claude", short=100, weekly=20),
                  "codex": win("codex", short=98, weekly=15)}

    def test_it_is_not_eligible_now(self):
        ok, why, blocker = quota_relay.assess(self.w["claude"])
        self.assertFalse(ok)
        self.assertEqual(blocker, "short")
        self.assertIn("short cycle", why)

    def test_it_waits_and_names_the_wait_as_short(self):
        state, why, blockers = quota_relay.waiting_state(self.w, "claude")
        self.assertEqual(state, "WAITING_FOR_RESET")
        self.assertIn("short cycle", why)
        self.assertEqual({k: v["blocker"] for k, v in blockers.items()},
                         {"claude": "short", "codex": "short"})

    def test_the_weekly_figure_alone_would_have_said_go(self):
        """The point of checking both: weekly at 20% looks perfectly healthy."""
        self.assertEqual(self.w["claude"]["weekly"], 20)
        self.assertFalse(quota_relay.assess(self.w["claude"])[0])


class WeeklyExhaustedShortHealthy(unittest.TestCase):
    """2. Weekly budget spent, short window fresh -> a LONG wait."""

    def setUp(self):
        self.w = {"claude": win("claude", short=5, weekly=99),
                  "codex": win("codex", short=2, weekly=97)}

    def test_a_fresh_short_window_does_not_make_it_eligible(self):
        ok, why, blocker = quota_relay.assess(self.w["claude"])
        self.assertFalse(ok)
        self.assertEqual(blocker, "weekly")
        self.assertIn("short-term reset will not help", why)

    def test_the_wait_is_reported_as_days(self):
        state, why, _ = quota_relay.waiting_state(self.w, "claude")
        self.assertEqual(state, "WAITING_FOR_RESET")
        self.assertIn("wait of days", why)

    def test_the_short_figure_alone_would_have_said_go(self):
        self.assertEqual(self.w["claude"]["short"], 5)
        self.assertFalse(quota_relay.assess(self.w["claude"])[0])


class CreditsRefused(unittest.TestCase):
    """3. Running on credits is refused explicitly, whatever the percentages."""

    def test_refused_even_when_both_windows_look_fine(self):
        info = win("codex", short=5, weekly=5, on_credits=True, credits=2)
        ok, why, blocker = quota_relay.assess(info)
        self.assertFalse(ok)
        self.assertEqual(blocker, "credits")
        self.assertIn("never automatic", why)

    def test_it_is_not_chosen_as_a_successor(self):
        windows = {"claude": win("claude", short=95, weekly=95),
                   "codex": win("codex", short=5, weekly=5, on_credits=True,
                                credits=1)}
        p = quota_relay.plan({"claude": 95, "codex": 5}, "claude",
                             session_id="s", workspace="/repo",
                             windows=windows, detail=windows, interrupted=True)
        self.assertNotIn(p["action"], ("relay",))
        self.assertIsNone(p["execute"])

    def test_an_agent_on_credits_may_not_even_continue(self):
        ok, why, blocker = quota_relay.can_continue(
            win("codex", short=5, weekly=5, on_credits=True, credits=1))
        self.assertFalse(ok)
        self.assertEqual(blocker, "credits")


class BothInsufficient(unittest.TestCase):
    """4. Nobody can work -> WAITING_FOR_RESET, checkpoint preserved."""

    def test_it_enters_the_waiting_state(self):
        windows = {"claude": win("claude", short=99, weekly=99),
                   "codex": win("codex", short=100, weekly=19, on_credits=True,
                                credits=1)}
        p = quota_relay.plan({"claude": 99, "codex": 100}, "claude",
                             session_id="s", workspace="/repo",
                             windows=windows, detail=windows, interrupted=True)
        self.assertEqual(p["action"], "WAITING_FOR_RESET")
        self.assertIsNone(p["execute"])
        self.assertEqual({k: v["blocker"] for k, v in p["blockers"].items()},
                         {"claude": "weekly", "codex": "credits"})

    def test_it_promises_to_re_read_rather_than_trust_the_clock(self):
        windows = {"claude": win("claude", short=99, weekly=99)}
        _, why, _ = quota_relay.waiting_state(windows, "claude")
        self.assertIn("ACTUAL quota will be re-read", why)
        self.assertIn("never taken as proof", why)


class RecoveredResumes(unittest.TestCase):
    """5. Quota back and work unfinished -> resume, once."""

    def test_it_resumes_through_the_official_interface(self):
        windows = {"claude": win("claude", short=4, weekly=12)}
        p = quota_relay.plan({"claude": 12}, "claude", session_id="sess-9",
                             workspace="/repo", windows=windows, detail=windows,
                             interrupted=True)
        self.assertEqual(p["action"], "resume")
        self.assertEqual(p["execute"]["argv"], ["claude", "--resume", "sess-9"])

    def test_it_will_not_resume_twice(self):
        windows = {"claude": win("claude", short=4, weekly=12)}
        p = quota_relay.plan({"claude": 12}, "claude", session_id="sess-9",
                             workspace="/repo", windows=windows, detail=windows,
                             interrupted=True, resumes_done=1)
        self.assertEqual(p["action"], "hold")
        self.assertIsNone(p["execute"])


class EligibleSuccessorHandsOver(unittest.TestCase):
    """6. A successor with real room gets a supervised migration."""

    def test_it_plans_the_verified_migration(self):
        windows = {"claude": win("claude", short=95, weekly=95),
                   "codex": win("codex", short=10, weekly=19)}
        p = quota_relay.plan({"claude": 95, "codex": 10}, "claude",
                             session_id="sess-1", workspace="/repo",
                             windows=windows, detail=windows)
        self.assertEqual(p["action"], "relay")
        self.assertEqual(p["agent"], "codex")
        self.assertEqual(p["execute"]["call"]["name"], "handoff_migrate")

    def test_a_successor_past_its_weekly_ceiling_is_refused(self):
        """A fresh short window does not qualify a successor whose weekly
        budget is nearly gone -- it would stall almost immediately.

        The outcome is WAITING_FOR_RESET rather than a bare hold, and that is
        correct: the current agent is past its own relay threshold and cannot
        continue either, so nobody can work and waiting is the honest answer.
        This expectation was corrected after the first version of the test
        asserted `hold` and the code turned out to be righter than the test.
        """
        windows = {"claude": win("claude", short=95, weekly=95),
                   "codex": win("codex", short=10, weekly=85)}
        p = quota_relay.plan({"claude": 95, "codex": 10}, "claude",
                             session_id="sess-1", workspace="/repo",
                             windows=windows, detail=windows)
        self.assertEqual(p["action"], "WAITING_FOR_RESET")
        self.assertIsNone(p["execute"])
        self.assertEqual(p["blockers"]["codex"]["blocker"], "weekly")

    def test_an_ineligible_successor_is_never_migrated_into(self):
        """Isolated from the waiting logic: assess alone must refuse it."""
        ok, why, blocker = quota_relay.assess(win("codex", short=10, weekly=85))
        self.assertFalse(ok)
        self.assertEqual(blocker, "weekly")
        self.assertIn("will not help", why)


class MissingOrStaleQuota(unittest.TestCase):
    """7. Absent or out-of-date readings are refused, not guessed at."""

    def test_a_missing_reading_holds(self):
        p = quota_relay.plan({}, "claude", session_id="s", workspace="/repo",
                             interrupted=True)
        self.assertEqual(p["action"], "hold")

    def test_a_stale_reading_is_refused(self):
        now = 10_000.0
        p = quota_relay.plan({"claude": 5}, "claude", session_id="s",
                             workspace="/repo", interrupted=True,
                             read_at=now - (quota_relay.MAX_READING_AGE_SECONDS + 60),
                             now=now)
        self.assertEqual(p["action"], "hold")
        self.assertIn("old", p["reason"])

    def test_an_undated_reading_is_refused(self):
        p = quota_relay.plan({"claude": 5}, "claude", session_id="s",
                             workspace="/repo", interrupted=True,
                             read_at=None, now=10_000.0)
        self.assertEqual(p["action"], "hold")
        self.assertIn("no timestamp", p["reason"])

    def test_a_reading_from_the_future_is_refused(self):
        fresh, why = quota_relay.reading_is_fresh(10_500.0, 10_000.0)
        self.assertFalse(fresh)
        self.assertIn("future", why)

    def test_a_fresh_reading_is_accepted(self):
        now = 10_000.0
        p = quota_relay.plan({"claude": 5}, "claude", session_id="s",
                             workspace="/repo", interrupted=True,
                             read_at=now - 30, now=now)
        self.assertEqual(p["action"], "resume")


class HealthyAgentNotDisturbed(unittest.TestCase):
    """8. A working agent is never 'recovered'."""

    def test_an_uninterrupted_agent_is_left_alone(self):
        windows = {"claude": win("claude", short=20, weekly=30)}
        p = quota_relay.plan({"claude": 30}, "claude", session_id="s",
                             workspace="/repo", windows=windows, detail=windows)
        self.assertNotEqual(p["action"], "resume")
        self.assertIsNone(p["execute"])

    def test_an_agent_that_can_continue_triggers_no_wait(self):
        windows = {"claude": win("claude", short=58, weekly=81),
                   "codex": win("codex", short=100, weekly=19, on_credits=True,
                                credits=1)}
        state, why, _ = quota_relay.waiting_state(windows, "claude")
        self.assertIsNone(state)
        self.assertIn("can continue", why)


class CompletedTaskNotRestarted(unittest.TestCase):
    """9. Finished work is never started again."""

    def test_the_plan_refuses(self):
        windows = {"claude": win("claude", short=1, weekly=1)}
        p = quota_relay.plan({"claude": 1}, "claude", session_id="s",
                             workspace="/repo", task_complete=True,
                             windows=windows, detail=windows, interrupted=True)
        self.assertEqual(p["action"], "done")
        self.assertIsNone(p["execute"])

    def test_completion_outranks_a_fully_recovered_quota(self):
        action, why = quota_relay.decide_resume(
            {"claude": 0}, "claude", task_complete=True, workdir_ok=True,
            lease_holder=None, interrupted=True)
        self.assertEqual(action, "done")


class FailurePreservesProgress(unittest.TestCase):
    """10. A failed handover or resume loses nothing."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.lease = ownership.Lease(Path(self.td.name) / "owner.json")

    def tearDown(self):
        self.td.cleanup()

    def test_a_refusal_never_returns_something_to_run(self):
        for kwargs in ({"task_complete": True},
                       {"resumes_done": 5, "interrupted": True},
                       {"workdir_ok": False, "interrupted": True},
                       {"lease_holder": {"agent": "other"}, "interrupted": True}):
            p = quota_relay.plan({"claude": 2, "codex": 99}, "claude",
                                 session_id="s", workspace="/repo", **kwargs)
            self.assertIsNone(p["execute"], f"for {kwargs}")

    def test_a_released_lease_leaves_the_repository_claimable(self):
        """After a failed attempt the watcher releases, so a retry can proceed
        rather than the repository staying locked by a dead attempt."""
        self.lease.acquire("claude", "/repo")
        self.lease.release("claude")
        self.assertIsNone(self.lease.read())
        self.assertEqual(self.lease.acquire("codex", "/repo")["agent"], "codex")

    def test_an_abandoned_lease_does_not_wedge_the_repository_forever(self):
        clock = [1000.0]
        lease = ownership.Lease(Path(self.td.name) / "l2.json",
                                now=lambda: clock[0])
        lease.acquire("claude", "/repo")
        clock[0] += ownership.DEFAULT_TTL + 1
        self.assertEqual(lease.acquire("codex", "/repo")["agent"], "codex")

    def test_the_watcher_treats_an_unprovable_resume_as_not_done(self):
        """Exit 0 must not be recorded as success."""
        spec = importlib.util.spec_from_file_location(
            "relay_watch", ROOT / "scripts" / "relay_watch.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        src = (ROOT / "scripts" / "relay_watch.py").read_text(encoding="utf-8")
        self.assertIn("unproven", src)
        self.assertIn("RESUME_EXIT_CODE_IS_NOT_EVIDENCE", src)
        self.assertIn("progress is preserved", src)
        self.assertEqual(mod.MAX_ACTIONS_PER_WINDOW, 1)


class SimulationIsNotAcceptance(unittest.TestCase):
    """The distinction the user insisted on, asserted so it cannot be lost."""

    def test_the_evidence_file_is_separate_from_these_tests(self):
        src = (ROOT / "scripts" / "relay_watch.py").read_text(encoding="utf-8")
        self.assertIn("relay-watch-evidence.jsonl", src)

    def test_this_module_says_it_proves_logic_not_continuation(self):
        doc = sys.modules[__name__].__doc__
        self.assertIn("SIMULATED", doc)
        self.assertIn("NOT evidence", doc)


if __name__ == "__main__":
    unittest.main()


class HandoverWithoutALiveSession(unittest.TestCase):
    """The autonomous case: by the time a watcher runs, the source agent has
    usually stopped, so there is no session to migrate natively."""

    def setUp(self):
        self.windows = {"claude": win("claude", short=95, weekly=95),
                        "codex": win("codex", short=5, weekly=19)}
        self.usage = {"claude": 95, "codex": 5}

    def test_with_a_session_id_it_migrates_natively(self):
        p = quota_relay.plan(self.usage, "claude", session_id="sess-7",
                             workspace="/repo", windows=self.windows,
                             detail=self.windows)
        self.assertEqual(p["action"], "relay")
        self.assertEqual(p["execute"]["kind"], "mcp_tool")
        self.assertIn("transcript carried", p["fidelity"])

    def test_without_one_it_seeds_the_successor_instead_of_refusing(self):
        p = quota_relay.plan(self.usage, "claude", session_id=None,
                             workspace="/repo", windows=self.windows,
                             detail=self.windows,
                             resume_message="Read HANDOFF.md and continue")
        self.assertEqual(p["action"], "relay")
        self.assertEqual(p["agent"], "codex")
        self.assertEqual(p["execute"]["kind"], "argv")
        self.assertEqual(p["execute"]["argv"],
                         ["codex", "Read HANDOFF.md and continue"])
        self.assertIn("transcript not", p["fidelity"])
        self.assertIn("native migration unavailable", p["why_not_native"])

    def test_the_fidelity_difference_is_always_stated(self):
        """A handoff-seeded handover loses the transcript. That must never be
        reported as though it were a native migration."""
        for session in ("sess-7", None):
            p = quota_relay.plan(self.usage, "claude", session_id=session,
                                 workspace="/repo", windows=self.windows,
                                 detail=self.windows,
                                 resume_message="continue")
            self.assertIn("fidelity", p)

    def test_it_still_refuses_an_ineligible_successor(self):
        windows = dict(self.windows)
        windows["codex"] = win("codex", short=5, weekly=19, on_credits=True,
                               credits=1)
        p = quota_relay.plan(self.usage, "claude", session_id=None,
                             workspace="/repo", windows=windows, detail=windows,
                             resume_message="continue")
        self.assertNotEqual(p["action"], "relay")
        self.assertIsNone(p["execute"])

    def test_a_seeded_start_refuses_an_empty_instruction(self):
        with self.assertRaises(ValueError):
            quota_relay.start_command("codex", "")
        with self.assertRaises(ValueError):
            quota_relay.start_command("nonesuch", "do the thing")
