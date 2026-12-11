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
        self.assertEqual(p["execute"]["argv"], ["claude", "--resume", "sess-9"]) if len(p["execute"]["argv"]) == 3 else \
            self.assertEqual(p["execute"]["argv"][:3], ["claude", "--resume", "sess-9"])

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


# ---------------------------------------------------------------------------
# The 2026-12-04 02:21 failure, kept as a permanent regression
# ---------------------------------------------------------------------------
# These are not hypothetical. The figures below are copied from the two
# evidence records the scheduler actually wrote at 02:21 and 02:41, when
# `tmux ls` reported "no server running" and the watcher logged `checkpoint`
# twice while a qualified successor sat idle.

STOPPED_AT_0221 = {"claude": win("claude", short=0, weekly=83),
                   "codex": win("codex", short=0, weekly=19)}
USAGE_AT_0221 = {"claude": 83, "codex": 19}


def plan_at_0221(**kw):
    kw.setdefault("workspace", "/mnt/d/Local-LLM-Lab")
    kw.setdefault("task_complete", False)
    kw.setdefault("interrupted", True)
    kw.setdefault("resume_message", "Continue the task in HANDOFF.md")
    return quota_relay.plan(USAGE_AT_0221, "claude",
                            windows=STOPPED_AT_0221, detail=STOPPED_AT_0221,
                            **kw)


class StoppedAgentIsNotCheckpointed(unittest.TestCase):
    """11. A stopped agent in the checkpoint band must not be left to rot.

    The original defect, exactly as it happened: Claude's weekly budget at 83%
    put it in the 80-90% checkpoint band, decide() returned `checkpoint` and
    never looked for a successor, and Codex -- short 0%, weekly 19%, on plan
    quota -- was never assessed. Forty minutes, two ticks, nothing done.
    """

    def test_a_running_agent_in_the_band_still_checkpoints(self):
        # The old behaviour is CORRECT when an agent is actually working, so
        # the fix must not change it. This is the control case.
        decision = plan_at_0221(self_running=True)
        self.assertEqual(decision["action"], "checkpoint")

    def test_a_stopped_agent_hands_over_instead(self):
        decision = plan_at_0221(self_running=False)
        self.assertEqual(decision["action"], "relay")
        self.assertEqual(decision["agent"], "codex")
        self.assertIsNotNone(decision["execute"])

    def test_the_handover_says_the_transcript_did_not_come_with_it(self):
        decision = plan_at_0221(self_running=False)
        self.assertIn("handoff-seeded", decision["fidelity"])
        self.assertNotIn("native", decision["fidelity"].split(":")[0])

    def test_the_reason_names_both_why_self_cannot_and_who_can(self):
        reason = plan_at_0221(self_running=False)["reason"]
        self.assertIn("stopped", reason)
        # Must name WHICH window blocks the self-resume, not just that some
        # ceiling was breached: one is an hour's wait and the other is days.
        self.assertIn("weekly", reason)
        self.assertIn("codex", reason)

    def test_liveness_decides_before_quota(self):
        # The same numbers, the same everything, two opposite actions. If this
        # ever collapses to one answer again, the defect is back.
        self.assertNotEqual(plan_at_0221(self_running=True)["action"],
                            plan_at_0221(self_running=False)["action"])


class StoppedAgentWaitingState(unittest.TestCase):
    """12. can_continue() must not be asked about an agent that is not running."""

    def test_a_stopped_agent_is_never_said_to_be_continuing(self):
        state, why, _ = quota_relay.waiting_state(STOPPED_AT_0221, "claude",
                                                  self_running=False)
        self.assertNotIn("can continue its own work", why)

    def test_a_running_agent_still_reports_that_it_can_continue(self):
        state, why, _ = quota_relay.waiting_state(STOPPED_AT_0221, "claude",
                                                  self_running=True)
        self.assertIsNone(state)
        self.assertIn("can continue its own work", why)

    def test_a_stopped_but_eligible_agent_is_a_resume_not_a_wait(self):
        w = {"claude": win("claude", short=0, weekly=19)}
        state, why, _ = quota_relay.waiting_state(w, "claude", self_running=False)
        self.assertIsNone(state)
        self.assertIn("resume, not a wait", why)


class StoppedAgentSuccessorSearch(unittest.TestCase):
    """13. successor_for(): eligibility judged on the successor's own quota."""

    def test_it_finds_the_eligible_agent_regardless_of_our_own_usage(self):
        name, why, blockers = quota_relay.successor_for(STOPPED_AT_0221, "claude")
        self.assertEqual(name, "codex")
        self.assertIn("eligible", why)

    def test_an_agent_on_credits_is_never_the_successor(self):
        w = {"claude": win("claude", short=0, weekly=83),
             "codex": win("codex", short=0, weekly=19, on_credits=True,
                          credits=1)}
        name, why, blockers = quota_relay.successor_for(w, "claude")
        self.assertIsNone(name)
        self.assertEqual(blockers["codex"]["blocker"], "credits")

    def test_the_roomiest_eligible_agent_wins(self):
        w = {"a": win("a", short=100, weekly=99),
             "b": win("b", short=50, weekly=50),
             "c": win("c", short=5, weekly=5)}
        name, _, _ = quota_relay.successor_for(w, "a")
        self.assertEqual(name, "c")

    def test_no_eligible_successor_means_waiting_not_acting(self):
        w = {"claude": win("claude", short=0, weekly=83),
             "codex": win("codex", short=0, weekly=95)}
        decision = quota_relay.plan({"claude": 83, "codex": 95}, "claude",
                                    windows=w, detail=w, interrupted=True,
                                    self_running=False,
                                    workspace="/mnt/d/Local-LLM-Lab")
        self.assertEqual(decision["action"], "WAITING_FOR_RESET")
        self.assertIsNone(decision["execute"])


class StoppedAgentGuardsStillHold(unittest.TestCase):
    """14. The stopped path relaxes nothing. Every guard is retested on it."""

    def test_a_completed_task_is_not_relayed_to_a_fresh_agent(self):
        # Requirement 4: a finished task must never start a new cycle, and
        # being stopped with a willing successor must not change that.
        decision = plan_at_0221(self_running=False, task_complete=True)
        self.assertEqual(decision["action"], "done")
        self.assertIsNone(decision["execute"])

    def test_another_agents_lease_blocks_the_handover(self):
        decision = plan_at_0221(self_running=False,
                                lease_holder={"agent": "someone-else"})
        self.assertEqual(decision["action"], "hold")
        self.assertIn("single writer", decision["reason"])

    def test_a_stale_reading_is_still_refused(self):
        decision = plan_at_0221(self_running=False, read_at=1000.0, now=99999.0)
        self.assertEqual(decision["action"], "hold")
        self.assertIn("refusing to act", decision["reason"])

    def test_the_relay_limit_still_stops_a_loop(self):
        decision = plan_at_0221(self_running=False,
                                relays_this_window=quota_relay.MAX_RELAYS_PER_WINDOW)
        self.assertEqual(decision["action"], "hold")
        self.assertIn("rather than looping", decision["reason"])

    def test_the_resume_ceiling_is_not_quietly_raised(self):
        # The fix must work at the DEFAULT ceiling. If this only passes with a
        # raised ceiling, the fix is a safety relaxation wearing a fix's name.
        decision = plan_at_0221(self_running=False)
        self.assertEqual(quota_relay.RESUME_MAX_PCT, 60)
        self.assertEqual(decision["action"], "relay")


class ContinuationIsNotLiveness(unittest.TestCase):
    """15. A live session is not proof the work resumed.

    Requirement 8. The watcher's own launch verdict may not claim continuation,
    because a client that started and read nothing looks identical at that
    moment. Continuation is judged later, from an artifact the resumed agent
    wrote itself.
    """

    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "relay_watch_rca", ROOT / "scripts" / "relay_watch.py")
        self.watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.watch)

    def test_nothing_pending_means_no_verdict(self):
        self.assertIsNone(self.watch.verify_pending({}))

    def test_the_seeded_message_asks_for_a_receipt(self):
        msg = self.watch.continuation_message("finish the thing")
        self.assertIn("relay-continuation-receipt.jsonl", msg)
        self.assertIn("HANDOFF.md", msg)
        self.assertIn("finish the thing", msg)

    def test_the_seeded_message_forbids_starting_a_new_cycle(self):
        msg = self.watch.continuation_message("x")
        self.assertIn("not start a new development cycle", msg)
        self.assertIn("optimizer-driven", msg)

    def test_a_live_session_without_a_receipt_is_not_confirmed(self):
        self.watch.running_agents = lambda names: ({"codex": True}, [])
        self.watch.pane_tail = lambda agent, lines=40: "working..."
        self.watch.receipt_count = lambda: 7
        verdict = self.watch.verify_pending(
            {"pending_verification": {"agent": "codex",
                                      "receipt_count_before": 7}})
        self.assertFalse(verdict["continuation_confirmed"])
        self.assertTrue(verdict["session_still_live"])
        self.assertIn("NOT yet established", verdict["reason"])

    def test_a_receipt_written_by_the_agent_confirms_it(self):
        self.watch.running_agents = lambda names: ({"codex": True}, [])
        self.watch.pane_tail = lambda agent, lines=40: "working..."
        self.watch.receipt_count = lambda: 8
        verdict = self.watch.verify_pending(
            {"pending_verification": {"agent": "codex",
                                      "receipt_count_before": 7}})
        self.assertTrue(verdict["continuation_confirmed"])

    def test_a_dead_session_with_no_receipt_is_a_failure(self):
        self.watch.running_agents = lambda names: ({"codex": False}, [])
        self.watch.pane_tail = lambda agent, lines=40: None
        self.watch.receipt_count = lambda: 7
        verdict = self.watch.verify_pending(
            {"pending_verification": {"agent": "codex",
                                      "receipt_count_before": 7}})
        self.assertFalse(verdict["continuation_confirmed"])
        self.assertIn("did not result in continued work", verdict["reason"])

    def test_uncertain_liveness_does_not_count_as_a_dead_session(self):
        # An inability to check must never be read as "it failed", which would
        # release the lease while an agent might still be writing.
        self.watch.running_agents = lambda names: ({"codex": True}, ["codex"])
        self.watch.pane_tail = lambda agent, lines=40: None
        self.watch.receipt_count = lambda: 7
        verdict = self.watch.verify_pending(
            {"pending_verification": {"agent": "codex",
                                      "receipt_count_before": 7}})
        self.assertTrue(verdict["liveness_uncertain"])
        self.assertNotIn("no longer running", verdict["reason"])


class ProjectLevelLivenessCheck(unittest.TestCase):
    """16. Requirement 1 and 6: any live agent in the project stops everything."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "relay_watch_live", ROOT / "scripts" / "relay_watch.py")
        self.watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.watch)

    def test_it_checks_every_known_agent_not_just_our_own(self):
        self.assertIn("claude", self.watch.KNOWN_AGENTS)
        self.assertIn("codex", self.watch.KNOWN_AGENTS)

    def test_an_unreachable_check_counts_as_running(self):
        src = (ROOT / "scripts" / "relay_watch.py").read_text(encoding="utf-8")
        self.assertIn("live[name] = True", src)
        self.assertIn("unsure.append(name)", src)

    def test_the_lease_is_taken_for_the_agent_that_will_write(self):
        src = (ROOT / "scripts" / "relay_watch.py").read_text(encoding="utf-8")
        self.assertIn("lease.acquire(target_agent", src)
        self.assertNotIn("lease.acquire(self_agent", src)

    def test_a_live_lease_stops_the_watcher_whoever_holds_it(self):
        # The tmux check only sees WSL. A native Windows session -- the
        # documented fallback -- is invisible to it, and one was in fact
        # editing this repository while the 02:21 records were written. The
        # lease is what covers that, judged on its freshness.
        src = (ROOT / "scripts" / "relay_watch.py").read_text(encoding="utf-8")
        self.assertIn("not lease.is_stale(record)", src)
        self.assertIn("single writer is project-level", src)


class LiveLeaseBlocksEverything(unittest.TestCase):
    """17. A fresh lease means somebody is writing, even if no tmux shows it."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "repo-owner.json"
        self.clock = [1000.0]

    def tearDown(self):
        self.dir.cleanup()

    def lease(self):
        return ownership.Lease(self.path, ttl=1800, now=lambda: self.clock[0])

    def test_a_fresh_lease_is_not_stale(self):
        self.lease().acquire("claude-windows", "/mnt/d/Local-LLM-Lab",
                             branch="main")
        self.clock[0] += 60
        record = self.lease().read()
        self.assertFalse(self.lease().is_stale(record))
        self.assertEqual(record["agent"], "claude-windows")

    def test_it_goes_stale_once_the_heartbeat_stops(self):
        self.lease().acquire("claude-windows", "/mnt/d/Local-LLM-Lab")
        self.clock[0] += 1801
        self.assertTrue(self.lease().is_stale())

    def test_a_stale_lease_does_not_block_a_later_handover(self):
        # Otherwise one abandoned lease would freeze the project permanently,
        # which is the failure mode this whole mechanism exists to avoid.
        self.lease().acquire("claude", "/mnt/d/Local-LLM-Lab")
        self.clock[0] += 1801
        self.lease().acquire("codex", "/mnt/d/Local-LLM-Lab")
        self.assertEqual(self.lease().read()["agent"], "codex")


class ResumeChecksBothWindows(unittest.TestCase):
    """18. The resume gate must not decide from one summary figure either.

    Found while running the real end-to-end validation. decide_resume compared
    the SUMMARY figure to a single ceiling, which is the single-figure decision
    this project's rules forbid, and it is wrong in both directions. The two
    documented ceilings are now applied to the two windows. NO CEILING IS
    RAISED -- the tests below pin that, because a "fix" that quietly loosened a
    gate to make a validation pass would be worse than the bug.
    """

    def resume(self, window, **kw):
        usage = {"claude": window.get("highest")}
        return quota_relay.decide_resume(usage, "claude", False, True, None,
                                         interrupted=True, window=window, **kw)

    def test_a_spent_weekly_budget_still_refuses_even_with_a_fresh_short_window(self):
        # The live case on 2026-12-04 03:14: short 12%, weekly 85%.
        action, why = self.resume(win("claude", short=12, weekly=85))
        self.assertEqual(action, "wait")
        self.assertIn("weekly", why)
        self.assertIn("short-term reset will not help", why)

    def test_a_spent_short_window_refuses_even_with_a_healthy_weekly(self):
        # The summary figure would be 100 here, so the old gate also refused --
        # but it called it a generic ceiling breach. The wait must be named.
        action, why = self.resume(win("claude", short=100, weekly=10))
        self.assertEqual(action, "wait")
        self.assertIn("short-term window", why)

    def test_both_windows_clear_resumes(self):
        action, why = self.resume(win("claude", short=12, weekly=19))
        self.assertEqual(action, "resume")

    def test_credits_still_refuse_before_any_percentage(self):
        action, why = self.resume(win("claude", short=0, weekly=0,
                                      on_credits=True, credits=1))
        self.assertEqual(action, "wait")
        self.assertIn("credits", why)

    def test_the_ceilings_are_unchanged(self):
        self.assertEqual(quota_relay.RESUME_MAX_PCT, 60)
        self.assertEqual(quota_relay.SUCCESSOR_WEEKLY_MAX_PCT, 80)

    def test_the_fix_does_not_make_todays_refusal_pass(self):
        # Proof that this correction was not a loophole cut to order: the agent
        # that prompted it is still refused, for the right reason.
        action, _ = self.resume(win("claude", short=12, weekly=85))
        self.assertEqual(action, "wait")

    def test_a_summary_only_reading_still_works_and_says_so(self):
        action, why = quota_relay.decide_resume(
            {"claude": 85}, "claude", False, True, None, interrupted=True)
        self.assertEqual(action, "wait")
        self.assertIn("summary figure only", why)
