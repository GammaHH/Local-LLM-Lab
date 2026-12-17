"""Session-level ownership: atomic lease, per-session identity, the prompt guard,
and process-based liveness with its negative controls."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from lab import ownership, session_liveness as sl  # noqa: E402
import ownership_guard  # noqa: E402
import relay_watch  # noqa: E402

S1, S2 = "11111111-aaaa-bbbb-cccc-000000000001", "22222222-aaaa-bbbb-cccc-000000000002"


class LeaseSessions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "lease.json"

    def tearDown(self):
        self.tmp.cleanup()

    def lease(self, now=None):
        return ownership.Lease(self.path, now=now or time.time)

    def test_a_second_session_of_the_same_agent_is_refused(self):
        self.lease().acquire("claude", "/r", session=S1)
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().acquire("claude", "/r", session=S2)
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().acquire("claude", "/r")           # no session is not "the same"

    def test_the_same_session_renews_and_a_legacy_lease_is_adopted(self):
        self.lease().acquire("claude", "/r", session=S1)
        self.assertEqual(self.lease().acquire("claude", "/r", session=S1)["session"], S1)
        self.path.unlink()
        self.lease().acquire("claude", "/r")                 # launched, not yet bound
        self.assertEqual(self.lease().acquire("claude", "/r", session=S2)["session"], S2)

    def test_only_the_owning_session_releases(self):
        self.lease().acquire("claude", "/r", session=S1)
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().release("claude", S2)
        self.assertTrue(self.path.exists())
        self.assertTrue(self.lease().release("claude", S1))

    def test_a_stale_lease_is_reclaimable_by_another_session(self):
        t = [1000.0]
        self.lease(lambda: t[0]).acquire("claude", "/r", session=S1)
        t[0] += ownership.DEFAULT_TTL + 5
        self.assertEqual(self.lease(lambda: t[0]).acquire("claude", "/r", session=S2)["session"], S2)

    def test_a_named_session_handover_is_exact(self):
        self.lease().acquire("claude", "/r", session=S1)
        with self.assertRaises(ownership.LeaseHeld):
            self.lease().handover("claude", "codex", "/r", from_session=S2)
        rec = self.lease().handover("claude", "codex", "/r", session="x", from_session=S1)
        self.assertEqual(rec["agent"], "codex")


class LeaseRaces(unittest.TestCase):
    def test_many_acquirers_exactly_one_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lease.json"
            wins, refused, errors = [], [], []

            def run(i):
                try:
                    ownership.Lease(path).acquire("claude", "/r", session=f"s{i}")
                    wins.append(i)
                except ownership.LeaseHeld:
                    refused.append(i)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=run, args=(i,)) for i in range(24)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual((len(wins), len(refused), errors), (1, 23, []))
            self.assertEqual(json.loads(path.read_text())["session"], f"s{wins[0]}")
            self.assertFalse(Path(str(path) + ".lock").exists())

    def test_a_handover_races_a_competing_acquire_without_two_owners(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lease.json"
            ownership.Lease(path).acquire("claude", "/r", session="old")
            out = {}

            def hand():
                try:
                    out["h"] = ownership.Lease(path).handover(
                        "claude", "codex", "/r", session="new", from_session="old")
                except ownership.LeaseHeld:
                    out["h"] = None

            def grab():
                try:
                    out["g"] = ownership.Lease(path).acquire("claude", "/r", session="intruder")
                except ownership.LeaseHeld:
                    out["g"] = None

            ts = [threading.Thread(target=hand), threading.Thread(target=grab)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            final = json.loads(path.read_text())
            self.assertIn(final["session"], ("new", "old"))   # never the intruder after "old"
            self.assertEqual(out["g"] is None, True)

    def test_a_dead_lock_file_does_not_wedge_the_lease(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lease.json"
            lock = Path(str(path) + ".lock")
            lock.write_text("")
            os.utime(lock, (0, 0))
            ownership.Lease(path).acquire("claude", "/r", session="s")
            self.assertTrue(path.exists())

    def test_a_lock_that_never_frees_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lease.json"
            Path(str(path) + ".lock").write_text("")
            old = ownership.LOCK_WAIT
            ownership.LOCK_WAIT = 0.1
            try:
                with self.assertRaises(ownership.LeaseBusy):
                    ownership.Lease(path).acquire("claude", "/r", session="s")
            finally:
                ownership.LOCK_WAIT = old


NOW = 2_000_000.0


def rec(agent="claude", session=S1, age=10):
    return {"agent": agent, "session": session, "heartbeat": NOW - age}


class Guard(unittest.TestCase):
    def d(self, session, record, prompt="hi"):
        return ownership_guard.decide({"session_id": session, "prompt": prompt}, record, NOW)[0]

    def test_a_free_lease_is_claimed_and_the_owner_heartbeats(self):
        self.assertEqual(self.d(S1, None), "claim")
        self.assertEqual(self.d(S1, rec(age=ownership.DEFAULT_TTL + 1)), "claim")
        self.assertEqual(self.d(S1, rec()), "heartbeat")

    def test_a_handed_over_session_cannot_write_while_the_successor_holds(self):
        self.assertEqual(self.d(S1, rec(session=S2)), "block")
        self.assertEqual(self.d(S1, rec(agent="codex", session=None)), "block")

    def test_an_unbound_successor_is_adopted_only_by_the_relays_own_prompt(self):
        pending = rec(session=None)
        self.assertEqual(self.d(S2, pending, "Quota relay: the previous agent stopped"), "adopt")
        self.assertEqual(self.d(S1, pending, "please also do this"), "block")

    def test_unidentified_prompts_are_blocked(self):
        self.assertEqual(self.d(None, None), "block")

    def test_a_woken_session_drops_its_stale_release_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "m.json"
            marker.write_text(json.dumps({"session": S1}))
            lease = ownership.Lease(Path(tmp) / "l.json")
            ownership_guard.apply("claim", S1, lease, marker)
            self.assertFalse(marker.exists())
            self.assertEqual(lease.read()["session"], S1)

    def test_another_sessions_marker_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "m.json"
            marker.write_text(json.dumps({"session": S2}))
            ownership_guard.apply("claim", S1, ownership.Lease(Path(tmp) / "l.json"), marker)
            self.assertTrue(marker.exists())


class ProcessLiveness(unittest.TestCase):
    def peers(self, sid=S1, state="idle"):
        return (f"- claude-x (claude, v1, {state}, up 1h) cwd=D:\\Local-LLM-Lab session={sid}\n")

    def run_it(self, text, procs, marker, mtimes, now=NOW):
        with tempfile.TemporaryDirectory() as home:
            d = relay_watch.project_transcript_dir(Path(r"D:\Local-LLM-Lab"), home)
            d.mkdir(parents=True)
            for sid, age in mtimes.items():
                f = d / f"{sid}.jsonl"
                f.write_text("{}")
                os.utime(f, (now - age, now - age))
            return relay_watch.project_liveness(text, Path(r"D:\Local-LLM-Lab"),
                                                procs, marker, now, home=home)

    def marker(self, sid=S1, ago=900):
        return {"agent": "claude", "session": sid, "released_at": NOW - ago}

    def test_the_released_state_survives_the_peer_going_away(self):
        procs = [{"pid": 1, "session": S1}]
        live, free, rows, _ = self.run_it("", procs, self.marker(), {S1: 800})
        self.assertEqual((live, free), ({}, {S1}))

    def test_a_session_with_no_process_is_no_writer_even_with_a_fresh_transcript(self):
        live, free, rows, _ = self.run_it("", [], None, {S1: 5})
        self.assertEqual((live, free), ({}, {S1}))

    def test_background_metadata_on_a_released_session_with_a_process_voids_it(self):
        live, free, rows, _ = self.run_it("", [{"pid": 1, "session": S1}], self.marker(), {S1: 30})
        self.assertIn("claude", live)

    def test_a_reawakened_released_session_is_live_again(self):
        procs = [{"pid": 2, "session": S1}]
        live, _, rows, _ = self.run_it(self.peers(state="busy"), procs, self.marker(), {S1: 3})
        self.assertIn("claude", live)

    def test_an_unreleased_idle_resident_session_stays_live(self):
        live, _, _, _ = self.run_it(self.peers(), [{"pid": 1, "session": S1}], None, {S1: 4000})
        self.assertIn("claude", live)

    def test_an_unreadable_process_table_fails_closed(self):
        live, _, _, src = self.run_it("", None, self.marker(), {S1: 10})
        self.assertIn("claude", live)
        self.assertFalse(src["process"]["read"])

    def test_an_unattributable_cli_blocks_the_no_process_conclusion(self):
        live, _, _, src = self.run_it("", [{"pid": 9, "session": None}], None, {S1: 5})
        self.assertIn("claude", live)
        self.assertEqual(src["process"]["unattributable"], [9])

    def test_two_sessions_compete_only_the_released_one_is_freed(self):
        procs = [{"pid": 1, "session": S1}, {"pid": 2, "session": S2}]
        live, free, _, _ = self.run_it("", procs, self.marker(S1), {S1: 800, S2: 5})
        self.assertEqual(free, {S1})
        self.assertEqual(live["claude"], [f"{S2[:8]}:live"])

    def test_unknown_record_types_cannot_free_or_block_anything(self):
        with tempfile.TemporaryDirectory() as home:
            d = relay_watch.project_transcript_dir(Path(r"D:\Local-LLM-Lab"), home)
            d.mkdir(parents=True)
            (d / f"{S1}.jsonl").write_text(json.dumps({"type": "never-seen-before"}) + "\n")
            live, free, _, _ = relay_watch.project_liveness(
                "", Path(r"D:\Local-LLM-Lab"), [], None, time.time(), home=home)
            self.assertEqual((live, free), ({}, {S1}))                 # no process: not a writer
            live, _, _, _ = relay_watch.project_liveness(
                "", Path(r"D:\Local-LLM-Lab"), [{"pid": 1, "session": S1}], None,
                time.time(), home=home)
            self.assertIn("claude", live)                              # process: still live

    def test_another_projects_cli_is_not_ours(self):
        procs = [{"pid": 1, "session": "99999999-aaaa-bbbb-cccc-000000000009"}]
        with tempfile.TemporaryDirectory() as home:
            other = Path(home) / ".claude" / "projects" / "D--Other"
            other.mkdir(parents=True)
            (other / "99999999-aaaa-bbbb-cccc-000000000009.jsonl").write_text("{}")
            live, _, _, _ = relay_watch.project_liveness(
                "", Path(r"D:\Local-LLM-Lab"), procs, None, time.time(), home=home)
            self.assertEqual(live, {})

    def test_cli_command_lines_map_to_sessions(self):
        rows = [(1, "claude.exe", r"C:\x\claude-code\2\claude.exe --output-format stream-json --resume " + S1),
                (2, "claude.exe", r'"C:\Program Files\WindowsApps\A\app\Claude.exe"'),
                (3, "claude.exe", r"C:\x\app\Claude.exe --type=renderer"),
                (4, "claude.exe", r"C:\x\claude.exe --resume " + S2 + " --fork-session"),
                (5, "claude.exe", r"C:\x\claude.exe --continue"),
                (6, "node.exe", "node server.mjs")]
        out = relay_watch.parse_claude_processes(rows)
        self.assertEqual([(p["pid"], p["session"]) for p in out], [(1, S1), (4, None), (5, None)])


if __name__ == "__main__":
    unittest.main()
