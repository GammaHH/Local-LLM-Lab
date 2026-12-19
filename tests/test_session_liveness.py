"""Session liveness: every way a registered session can look, and what frees it."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from lab import session_liveness as sl  # noqa: E402
import relay_release  # noqa: E402
import relay_watch  # noqa: E402

NOW = 1_000_000.0
SESSION = "cfcf87e7-772f-40c3-99f7-c8ff7f0c5910"


def peer(state="idle", session=SESSION, agent="claude"):
    return {"agent": agent, "state": state, "session": session}


def marker(**kw):
    base = {"agent": "claude", "session": SESSION, "released_at": NOW - 900}
    base.update(kw)
    return base


class Classify(unittest.TestCase):
    def verdict(self, p, m=None, mtime=NOW - 800, alive=True):
        return sl.classify(p, m, mtime, alive, NOW)[0]

    def test_a_running_agent_is_live_even_with_a_marker(self):
        self.assertEqual(self.verdict(peer("busy"), marker()), "live")

    def test_a_temporarily_idle_agent_is_live(self):
        self.assertEqual(self.verdict(peer("idle")), "live")

    def test_an_agent_waiting_for_approval_or_reporting_nothing_is_live(self):
        self.assertEqual(self.verdict(peer("unknown"), marker()), "live")

    def test_a_properly_handed_over_agent_is_released(self):
        self.assertEqual(self.verdict(peer("idle"), marker()), "released")

    def test_any_turn_after_the_release_voids_it(self):
        self.assertEqual(self.verdict(peer("idle"), marker(), mtime=NOW - 400), "live")

    def test_the_handovers_own_closing_turn_is_tolerated(self):
        self.assertEqual(self.verdict(peer("idle"), marker(), mtime=NOW - 900 + 60), "released")

    def test_a_transcript_still_settling_is_live(self):
        self.assertEqual(self.verdict(peer("idle"), marker(released_at=NOW - 100), mtime=NOW - 60), "live")

    def test_a_marker_for_another_session_does_not_free_this_one(self):
        self.assertEqual(self.verdict(peer("idle"), marker(session="other")), "live")
        self.assertEqual(self.verdict(peer("idle"), marker(agent="codex")), "live")

    def test_unusable_markers_never_free_anything(self):
        for bad in (marker(released_at=None), marker(released_at=NOW + 50),
                    marker(released_at=NOW - 10 * 86400), "x", []):
            self.assertEqual(self.verdict(peer("idle"), bad), "live", bad)

    def test_an_unreadable_transcript_cannot_prove_silence(self):
        self.assertEqual(self.verdict(peer("idle"), marker(), mtime=None), "live")

    def test_a_peer_with_no_session_is_live(self):
        self.assertEqual(self.verdict(peer("idle", session=None), marker()), "live")

    def test_a_dead_process_with_a_quiet_transcript_is_a_stale_registration(self):
        self.assertEqual(self.verdict(peer("idle"), None, alive=False), "stale")

    def test_a_dead_process_with_a_recent_transcript_is_still_live(self):
        self.assertEqual(self.verdict(peer("idle"), None, mtime=NOW - 10, alive=False), "live")

    def test_an_undeterminable_process_is_not_treated_as_dead(self):
        self.assertEqual(self.verdict(peer("idle"), None, alive=None), "live")

    def test_the_module_is_inert(self):
        src = (ROOT / "lab" / "session_liveness.py").read_text(encoding="utf-8")
        self.assertNotIn("\nimport ", src)
        self.assertNotIn("\nfrom ", src)
        for word in ("Popen(", "os.exec", "open(", "time.time("):
            self.assertNotIn(word, src)


PEERS = ("2 other peer(s) online:\n"
         f"- claude-Local-LLM-Lab (claude, v1, idle, up 1h) cwd=D:\\Local-LLM-Lab session={SESSION}\n"
         "- claude-Local-LLM-Lab-2 (claude, v1, activity unknown (no busy/idle report), up 4m) "
         "cwd=D:\\Local-LLM-Lab session=bbbbbbbb-0000\n"
         "- claude-Dune (claude, v1, busy, up 1h) cwd=D:\\Dune-Agent-Hooks session=cccccccc-1111\n")


class PeerLiveness(unittest.TestCase):
    def run_it(self, m, mtimes, alive=True):
        with tempfile.TemporaryDirectory() as home:
            d = relay_watch.project_transcript_dir(Path(r"D:\Local-LLM-Lab"), home)
            d.mkdir(parents=True)
            for session, age in mtimes.items():
                f = d / f"{session}.jsonl"
                f.write_text("{}")
                os.utime(f, (NOW - age, NOW - age))
            return relay_watch.peer_liveness(PEERS, Path(r"D:\Local-LLM-Lab"), m, NOW,
                                             home=home, alive=lambda s: alive)

    def test_two_agents_competing_only_the_released_one_is_freed(self):
        live, free, rows = self.run_it(marker(), {SESSION: 800, "bbbbbbbb-0000": 5})
        self.assertEqual(free, {SESSION})
        self.assertEqual(live, {"claude": ["claude-Local-LLM-Lab-2:unknown"]})

    def test_other_projects_are_never_touched(self):
        live, free, rows = self.run_it(None, {})
        self.assertNotIn("cccccccc-1111", free)
        self.assertEqual(len(rows), 2)

    def test_without_a_marker_everything_in_the_project_stays_live(self):
        live, free, rows = self.run_it(None, {SESSION: 800, "bbbbbbbb-0000": 800})
        self.assertEqual(free, set())
        self.assertEqual(len(live["claude"]), 2)

    def test_a_freed_session_transcript_no_longer_blocks_but_others_do(self):
        with tempfile.TemporaryDirectory() as home:
            d = relay_watch.project_transcript_dir(Path(r"D:\x-y"), home)
            d.mkdir(parents=True)
            (d / "a.jsonl").write_text("{}")
            (d / "b.jsonl").write_text("{}")
            self.assertEqual(relay_watch.native_writers(r"D:\x-y", home, exempt={"a"}), {"claude"})
            os.remove(d / "b.jsonl")
            self.assertEqual(relay_watch.native_writers(r"D:\x-y", home, exempt={"a"}), set())


class Release(unittest.TestCase):
    def test_it_writes_a_marker_and_releases_only_its_own_lease(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            t = relay_release.transcript_for(SESSION, tmp)
            t.parent.mkdir(parents=True)
            t.write_text("{}")
            lease = tmp / "lease.json"
            relay_release.ownership.Lease(lease).acquire("claude", str(ROOT))
            rec = relay_release.release("claude", SESSION, now=NOW, home=tmp,
                                         marker=tmp / "m.json", lease_path=lease)
            self.assertTrue(rec["lease_released"])
            self.assertEqual(json.loads((tmp / "m.json").read_text())["session"], SESSION)
            relay_release.ownership.Lease(lease).acquire("codex", str(ROOT))
            rec = relay_release.release("claude", SESSION, now=NOW, home=tmp,
                                         marker=tmp / "m.json", lease_path=lease)
            self.assertFalse(rec["lease_released"])
            self.assertEqual(relay_release.ownership.Lease(lease).read()["agent"], "codex")

    def test_it_refuses_a_session_with_no_transcript_or_a_bad_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                relay_release.release("claude", SESSION, home=tmp, marker=Path(tmp) / "m")
            with self.assertRaises(SystemExit):
                relay_release.release("claude", "../x", home=tmp, marker=Path(tmp) / "m")


if __name__ == "__main__":
    unittest.main()
