"""The relay decision is pure, so every branch is tested without a network."""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import quota_relay  # noqa: E402

# The exact text the bridge produced, kept verbatim so a wording change upstream
# breaks a test instead of silently breaking the parser in production.
REAL = """claude (highest: 78% used):
  Current session: 37% used · resets Dec 4, 2:10am (Asia/Taipei)
  Current week (all models): 78% used · resets Dec 5, 4pm (Asia/Taipei)

codex (highest: 49% used):
  codex [plus]: 5-hour window 49% used (resets ...), weekly 12% used (resets ...), credits 1 available
"""


class Parsing(unittest.TestCase):
    def test_it_reads_both_agents_from_the_real_output(self):
        self.assertEqual(quota_relay.parse_usage(REAL), {"claude": 78, "codex": 49})

    def test_empty_and_garbage_yield_nothing_rather_than_raising(self):
        for bad in ("", None, "no quota here", "claude (highest: ?% used)"):
            self.assertEqual(quota_relay.parse_usage(bad), {})


class Decisions(unittest.TestCase):
    def test_below_the_checkpoint_threshold_it_continues(self):
        action, _, _ = quota_relay.decide({"claude": 40, "codex": 10}, "claude")
        self.assertEqual(action, "continue")

    def test_the_real_reading_asks_for_a_checkpoint_not_a_relay(self):
        """78% is past 80? No -- it is below, so this must NOT checkpoint yet."""
        action, _, _ = quota_relay.decide(quota_relay.parse_usage(REAL), "claude")
        self.assertEqual(action, "continue")

    def test_at_eighty_it_checkpoints(self):
        action, why, succ = quota_relay.decide({"claude": 80, "codex": 12}, "claude")
        self.assertEqual(action, "checkpoint")
        self.assertIsNone(succ)
        self.assertIn("80%", why)

    def test_at_ninety_with_a_fresh_successor_it_relays(self):
        action, why, succ = quota_relay.decide({"claude": 92, "codex": 12}, "claude")
        self.assertEqual(action, "relay")
        self.assertEqual(succ, "codex")
        self.assertIn("12%", why)

    def test_it_picks_the_least_used_successor(self):
        _, _, succ = quota_relay.decide(
            {"claude": 95, "codex": 50, "opencode": 5}, "claude")
        self.assertEqual(succ, "opencode")

    def test_it_holds_when_no_successor_has_room(self):
        action, why, succ = quota_relay.decide({"claude": 95, "codex": 88}, "claude")
        self.assertEqual(action, "hold")
        self.assertIsNone(succ)
        self.assertIn("codex 88%", why)

    def test_it_holds_rather_than_relaying_forever(self):
        action, why, _ = quota_relay.decide(
            {"claude": 95, "codex": 5}, "claude", relays_this_window=3)
        self.assertEqual(action, "hold")
        self.assertIn("limit 3", why)

    def test_it_holds_on_a_missing_measurement_instead_of_guessing(self):
        action, why, _ = quota_relay.decide({"codex": 5}, "claude")
        self.assertEqual(action, "hold")
        self.assertIn("missing measurement", why)

    def test_it_never_relays_to_itself(self):
        action, _, succ = quota_relay.decide({"claude": 95}, "claude")
        self.assertEqual(action, "hold")
        self.assertIsNone(succ)

    def test_the_direction_is_symmetric(self):
        """Codex must be able to hand back to Claude, not only the reverse."""
        action, _, succ = quota_relay.decide({"claude": 10, "codex": 95}, "codex")
        self.assertEqual(action, "relay")
        self.assertEqual(succ, "claude")


class Thresholds(unittest.TestCase):
    def test_the_milestone_thresholds_are_what_the_module_uses(self):
        self.assertEqual(quota_relay.CHECKPOINT_PCT, 80)
        self.assertEqual(quota_relay.RELAY_PCT, 90)

    def test_it_decides_only_and_never_executes(self):
        """Starting a CLI must stay behind ordinary permission review, so this
        module must contain no process-spawning machinery at all."""
        src = (Path(quota_relay.__file__)).read_text(encoding="utf-8")
        for forbidden in ("subprocess", "os.system", "Popen", "os.exec"):
            self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main()


class MigrationBinding(unittest.TestCase):
    """The decision must bind to session-handoff's verified mechanism."""

    WS = "/home/lhh/handoff-acceptance"

    def test_it_builds_the_verified_tool_call(self):
        req = quota_relay.migrate_request("claude", "codex", "sess-1", self.WS)
        self.assertEqual(req["name"], "handoff_migrate")
        self.assertEqual(req["arguments"], {
            "source_client": "claude", "source_session_id": "sess-1",
            "target_client": "codex", "workspace": self.WS})

    def test_it_refuses_an_unidentified_session_or_workspace(self):
        for bad in (None, ""):
            with self.assertRaises(ValueError):
                quota_relay.migrate_request("claude", "codex", bad, self.WS)
            with self.assertRaises(ValueError):
                quota_relay.migrate_request("claude", "codex", "s", bad)

    def test_it_refuses_a_migration_to_the_same_agent(self):
        with self.assertRaises(ValueError):
            quota_relay.migrate_request("claude", "claude", "s", self.WS)


class Plans(unittest.TestCase):
    WS = "/repo"

    def plan(self, usage, **kw):
        kw.setdefault("session_id", "sess-1")
        kw.setdefault("workspace", self.WS)
        return quota_relay.plan(usage, kw.pop("self_agent", "claude"), **kw)

    def test_a_completed_task_plans_nothing(self):
        p = self.plan({"claude": 95}, task_complete=True)
        self.assertEqual(p["action"], "done")
        self.assertIsNone(p["execute"])

    def test_recovered_quota_prefers_resuming_the_same_agent(self):
        p = self.plan({"claude": 10, "codex": 5}, interrupted=True)
        self.assertEqual(p["action"], "resume")
        self.assertEqual(p["agent"], "claude")
        self.assertEqual(p["execute"]["argv"][:3], ["claude", "--resume", "sess-1"])

    def test_exhausted_quota_relays_through_handoff_migrate(self):
        p = self.plan({"claude": 95, "codex": 10})
        self.assertEqual(p["action"], "relay")
        self.assertEqual(p["agent"], "codex")
        self.assertEqual(p["execute"]["kind"], "mcp_tool")
        self.assertEqual(p["execute"]["call"]["name"], "handoff_migrate")
        self.assertEqual(p["handover"], {"from": "claude", "to": "codex"})

    def test_a_relay_without_a_session_id_holds_rather_than_guessing(self):
        p = self.plan({"claude": 95, "codex": 10}, session_id=None)
        self.assertEqual(p["action"], "hold")
        self.assertIn("cannot migrate", p["reason"])

    def test_another_owner_blocks_the_handover(self):
        p = self.plan({"claude": 95, "codex": 10},
                      lease_holder={"agent": "opencode"})
        self.assertEqual(p["action"], "hold")
        self.assertIn("single writer", p["reason"])

    def test_the_checkpoint_band_plans_a_checkpoint_only(self):
        p = self.plan({"claude": 85, "codex": 10})
        self.assertEqual(p["action"], "checkpoint")
        self.assertIsNone(p["execute"])

    def test_no_successor_with_room_holds(self):
        p = self.plan({"claude": 95, "codex": 92})
        self.assertEqual(p["action"], "hold")

    def test_every_plan_is_inert(self):
        """A plan may describe an action but must never perform one."""
        for usage in ({"claude": 5}, {"claude": 85}, {"claude": 95, "codex": 5},
                      {"claude": 95, "codex": 95}):
            p = self.plan(usage)
            self.assertIn(p["action"],
                          ("resume", "relay", "checkpoint", "continue", "hold", "done"))
            if p["execute"]:
                self.assertIn(p["execute"]["kind"], ("argv", "mcp_tool"))
