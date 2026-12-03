"""Project-level single writer, and the same-agent resume decision."""
import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import ownership, quota_relay  # noqa: E402


class Clock:
    """A hand-cranked clock; stale-lease behaviour must not need real waiting."""

    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class OwnershipLease(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = Path(self.td.name) / "owner.json"
        self.clock = Clock()

    def tearDown(self):
        self.td.cleanup()

    def lease(self, ttl=ownership.DEFAULT_TTL):
        return ownership.Lease(self.path, ttl=ttl, now=self.clock)

    def test_a_free_repository_can_be_claimed(self):
        rec = self.lease().acquire("claude", "/repo", branch="main", session="s1")
        self.assertEqual(rec["agent"], "claude")
        self.assertEqual(rec["branch"], "main")

    def test_a_second_agent_is_refused(self):
        self.lease().acquire("claude", "/repo")
        with self.assertRaises(ownership.LeaseHeld) as ctx:
            self.lease().acquire("codex", "/repo")
        self.assertEqual(ctx.exception.holder["agent"], "claude")

    def test_this_is_stronger_than_tmux_uniqueness(self):
        """The failure tmux cannot prevent: two different agents, one checkout."""
        self.lease().acquire("claude", "/repo")
        for other in ("codex", "opencode"):
            with self.assertRaises(ownership.LeaseHeld):
                self.lease().acquire(other, "/repo")

    def test_an_agent_may_reacquire_its_own_lease(self):
        """Resuming your own interrupted work must not lock you out."""
        self.lease().acquire("claude", "/repo", session="s1")
        self.clock.advance(60)
        rec = self.lease().acquire("claude", "/repo", session="s1")
        self.assertEqual(rec["agent"], "claude")

    def test_a_stale_lease_is_reclaimable(self):
        self.lease().acquire("claude", "/repo")
        self.clock.advance(ownership.DEFAULT_TTL + 1)
        rec = self.lease().acquire("codex", "/repo")
        self.assertEqual(rec["agent"], "codex")
        self.assertTrue(rec["reclaimed_stale"])
        self.assertEqual(rec["previous"]["agent"], "claude")

    def test_a_fresh_lease_is_not_stale(self):
        self.lease().acquire("claude", "/repo")
        self.clock.advance(ownership.DEFAULT_TTL - 1)
        self.assertFalse(self.lease().is_stale())
        self.assertEqual(self.lease().holder()["agent"], "claude")
        self.clock.advance(2)
        self.assertTrue(self.lease().is_stale())
        self.assertIsNone(self.lease().holder(),
                          "a stale lease must report no holder")

    def test_reclaiming_can_be_refused_when_the_caller_insists(self):
        self.lease().acquire("claude", "/repo")
        self.clock.advance(ownership.DEFAULT_TTL + 1)
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().acquire("codex", "/repo", force_stale=False)

    def test_only_the_holder_may_release(self):
        self.lease().acquire("claude", "/repo")
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().release("codex")
        self.assertTrue(self.lease().release("claude"))
        self.assertIsNone(self.lease().read())

    def test_a_heartbeat_keeps_a_lease_alive(self):
        self.lease().acquire("claude", "/repo")
        for _ in range(5):
            self.clock.advance(ownership.DEFAULT_TTL - 10)
            self.lease().renew("claude", "/repo")
        self.assertFalse(self.lease().is_stale())

    def test_handover_never_leaves_the_repository_unowned(self):
        self.lease().acquire("claude", "/repo", session="s1")
        rec = self.lease().handover("claude", "codex", "/repo", session="s2")
        self.assertEqual(rec["agent"], "codex")
        self.assertEqual(rec["handover_from"], "claude")
        self.assertEqual(self.lease().holder()["agent"], "codex")

    def test_handover_from_a_non_holder_is_refused(self):
        self.lease().acquire("claude", "/repo")
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().handover("codex", "opencode", "/repo")

    def test_a_corrupt_lease_reads_as_absent_rather_than_crashing(self):
        self.path.write_text("not json at all", encoding="utf-8")
        self.assertIsNone(self.lease().read())
        self.assertEqual(self.lease().acquire("claude", "/repo")["agent"], "claude")

    def test_the_lease_records_enough_to_identify_the_work(self):
        rec = self.lease().acquire("claude", "/repo", branch="main", session="s1")
        for key in ("agent", "workdir", "branch", "session", "pid", "acquired"):
            self.assertIn(key, rec)
        json.loads(self.path.read_text(encoding="utf-8"))  # must stay valid JSON


class SameAgentResume(unittest.TestCase):
    # interrupted=True throughout: these cases are about an agent whose work was
    # suspended. The uninterrupted case has its own tests below.
    OK = dict(task_complete=False, workdir_ok=True, lease_holder=None,
              interrupted=True)

    def test_it_resumes_when_every_condition_is_met(self):
        action, why = quota_relay.decide_resume({"claude": 5}, "claude", **self.OK)
        self.assertEqual(action, "resume")
        self.assertIn("continuing once", why)

    def test_a_finished_task_is_never_retriggered(self):
        action, why = quota_relay.decide_resume(
            {"claude": 5}, "claude", task_complete=True, workdir_ok=True,
            lease_holder=None, interrupted=True)
        self.assertEqual(action, "done")
        self.assertIn("repeat finished work", why)

    def test_it_waits_while_quota_has_not_recovered(self):
        action, why = quota_relay.decide_resume({"claude": 95}, "claude", **self.OK)
        self.assertEqual(action, "wait")
        self.assertIn("has not recovered", why)

    def test_it_resumes_only_once(self):
        action, why = quota_relay.decide_resume(
            {"claude": 5}, "claude", resumes_done=1, **self.OK)
        self.assertEqual(action, "hold")
        self.assertIn("human decision", why)

    def test_the_wrong_working_directory_blocks_it(self):
        action, why = quota_relay.decide_resume(
            {"claude": 5}, "claude", task_complete=False, workdir_ok=False,
            lease_holder=None, interrupted=True)
        self.assertEqual(action, "hold")
        self.assertIn("wrong checkout", why)

    def test_another_writer_blocks_it(self):
        action, why = quota_relay.decide_resume(
            {"claude": 5}, "claude", task_complete=False, workdir_ok=True,
            lease_holder={"agent": "codex"}, interrupted=True)
        self.assertEqual(action, "hold")
        self.assertIn("single writer", why)

    def test_its_own_lease_does_not_block_it(self):
        action, _ = quota_relay.decide_resume(
            {"claude": 5}, "claude", task_complete=False, workdir_ok=True,
            lease_holder={"agent": "claude"}, interrupted=True)
        self.assertEqual(action, "resume")

    def test_a_missing_measurement_blocks_it(self):
        action, why = quota_relay.decide_resume({"codex": 5}, "claude", **self.OK)
        self.assertEqual(action, "hold")
        self.assertIn("missing measurement", why)

    def test_credits_are_never_spent_automatically(self):
        """An exhausted window is not recovered, whatever credits remain.

        Asserts the REASON, not just the action: the first version of this test
        passed on the percentage branch while the credits branch it meant to
        exercise was unreachable dead code.
        """
        detail = {"claude": {"highest_pct": 95, "credits": 3}}
        action, why = quota_relay.decide_resume(
            {"claude": 95}, "claude", detail=detail, **self.OK)
        self.assertEqual(action, "wait")
        self.assertIn("has not recovered", why)

    def test_credits_cannot_make_an_exhausted_agent_a_successor(self):
        """The other half: never relay INTO an agent that would spend credits."""
        action, _, successor = quota_relay.decide({"claude": 95, "codex": 97}, "claude")
        self.assertEqual(action, "hold")
        self.assertIsNone(successor)


class NothingToResume(unittest.TestCase):
    """Found by rehearsal: a healthy agent must not be told to resume itself."""

    def test_an_uninterrupted_agent_is_told_to_carry_on(self):
        for pct in (5, 12, 55):
            action, why = quota_relay.decide_resume(
                {"claude": pct}, "claude", task_complete=False, workdir_ok=True,
                lease_holder=None)
            self.assertEqual(action, "continue", f"at {pct}%")
            self.assertIn("nothing was interrupted", why)

    def test_interrupted_is_opt_in(self):
        """The default must be the safe one, so a caller that does not know
        whether work was suspended never triggers a relaunch."""
        action, _ = quota_relay.decide_resume(
            {"claude": 5}, "claude", False, True, None)
        self.assertEqual(action, "continue")

    def test_a_plan_for_a_healthy_agent_runs_nothing(self):
        p = quota_relay.plan({"claude": 12, "codex": 8}, "claude",
                             session_id="s", workspace="/repo")
        self.assertIsNone(p["execute"])
        self.assertNotEqual(p["action"], "resume")


class ResumeCommands(unittest.TestCase):
    def test_codex_uses_its_official_queue_interface(self):
        argv, caveat = quota_relay.resume_command(
            "codex", "abc-123", message="continue the migration")
        self.assertEqual(argv[:2], ["codex", "queue"])
        self.assertIn("--thread", argv)
        self.assertIn("--resume", argv)
        self.assertIn("abc-123", argv)
        self.assertIn("still succeeds", caveat)

    def test_codex_refuses_to_guess_a_thread_or_message(self):
        with self.assertRaises(ValueError):
            quota_relay.resume_command("codex", None, message="x")
        with self.assertRaises(ValueError):
            quota_relay.resume_command("codex", "abc", message=None)

    def test_claude_prefers_an_explicit_session_over_continue(self):
        argv, caveat = quota_relay.resume_command("claude", "sess-1")
        self.assertEqual(argv, ["claude", "--resume", "sess-1"])
        self.assertIsNone(caveat)

    def test_claude_without_a_session_is_seeded_from_the_handoff(self):
        """--continue was tried and rejected: it resumes whatever ran last,
        and a Windows session cannot be carried natively into WSL anyway, so
        the handoff record is the sanctioned route across."""
        argv, caveat = quota_relay.resume_command(
            "claude", None, message="read HANDOFF.md and continue")
        self.assertEqual(argv, ["claude", "read HANDOFF.md and continue"])
        self.assertNotIn("--continue", argv)
        self.assertIn("seeded from the handoff", caveat)

    def test_a_seeded_resume_refuses_an_empty_instruction(self):
        with self.assertRaises(ValueError):
            quota_relay.resume_command("claude", None, message=None)

    def test_an_unknown_agent_raises(self):
        with self.assertRaises(ValueError):
            quota_relay.resume_command("nonesuch", "s")

    def test_building_a_command_does_not_run_it(self):
        src = Path(quota_relay.__file__).read_text(encoding="utf-8")
        for forbidden in ("subprocess", "Popen", "os.system", "os.exec"):
            self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main()
