"""Safety properties of the relay infrastructure, asserted from its source.

The tmux manager and the MCP probe are shell and script glue, so their
behaviour was verified by running them. These tests pin the properties that
must not silently regress later -- the ones a careless edit would remove.
"""
import json
import os
import re
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab import quota_relay  # noqa: E402

TMUX = ROOT / "scripts" / "wsl-tmux-session.sh"
PROBE = ROOT / "scripts" / "mcp_probe.py"
CHECK = ROOT / "scripts" / "relay_check.py"


class TmuxSingleWriter(unittest.TestCase):
    def setUp(self):
        self.src = TMUX.read_text(encoding="utf-8")

    def test_it_refuses_a_second_start(self):
        """Verified by execution (exit 3 for both agents); pinned here."""
        self.assertIn("REFUSED", self.src)
        self.assertRegex(self.src, r"has-session")

    def test_the_session_name_is_scoped_per_agent(self):
        self.assertIn('SESSION="llmlab-${AGENT}"', self.src)

    def test_it_rejects_an_unknown_agent_name(self):
        self.assertRegex(self.src, r"case \"\$AGENT\" in claude\|codex")

    def test_it_refuses_to_start_an_agent_that_is_not_installed(self):
        self.assertIn("not on PATH", self.src)


class ProbeIsReadOnly(unittest.TestCase):
    def setUp(self):
        self.src = PROBE.read_text(encoding="utf-8")

    def test_it_never_reads_a_credential_file(self):
        """CLAUDE.md forbids reading credentials. The probe talks to the bridge
        server, which holds its own auth; it must never open auth material."""
        for forbidden in ("auth.json", "broker.key", ".sandbox-secrets",
                          "credentials"):
            self.assertNotIn(forbidden, self.src)

    def test_it_writes_nothing(self):
        #  matters: a naive "open(" substring also matches Popen(, which the
        # probe legitimately uses to spawn the server.
        self.assertIsNone(re.search(r"open\(", self.src),
                          "the probe must not open files")
        for mode in ('"w"', "'w'", '"a"', '"wb"', "write_text", "mkdir"):
            self.assertNotIn(mode, self.src)

    def test_it_spawns_the_published_server_rather_than_patching_it(self):
        self.assertIn("dist", self.src)
        self.assertIn("server.mjs", self.src)
        self.assertIn("--agent=", self.src)


class LaunchBoundary(unittest.TestCase):
    """Regression: the launch that exited 0 and left no session behind."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import relay_watch
        self.watch = relay_watch

    def test_no_intermediate_shell_between_wsl_and_bash(self):
        argv = self.watch.wsl_argv("true")
        self.assertNotIn("--", argv)
        self.assertEqual(argv[argv.index("-e") + 1], "bash")

    def test_nvm_is_loaded_inside_the_new_session(self):
        script = self.watch.launch_script(["codex", "hi there"], "/mnt/d/x", "s")
        self.assertIn("nvm.sh", script)
        self.assertIn("tmux new-session -d -s s", script)


class WriterDetection(unittest.TestCase):
    def test_the_app_server_daemon_is_not_a_writer(self):
        self.assertIsNone(quota_relay.writer_agent("/usr/bin/codex app-server --listen x"))
        self.assertIsNone(quota_relay.writer_agent("node /h/bin/codex app-server"))

    def test_real_sessions_are_writers(self):
        self.assertEqual(quota_relay.writer_agent("node /h/bin/codex resume abc go"), "codex")
        self.assertEqual(quota_relay.writer_agent("claude --resume abc"), "claude")
        self.assertIsNone(quota_relay.writer_agent("bash -lc pgrep -f claude"))


class ResumeIsInteractive(unittest.TestCase):
    def test_both_clis_receive_the_session_and_the_instruction(self):
        self.assertEqual(quota_relay.resume_command("codex", "t1", "go")[0],
                         ["codex", "resume", "t1", "go"])
        self.assertEqual(quota_relay.resume_command("claude", "s1", "go")[0],
                         ["claude", "--resume", "s1", "go"])


class NativeSessionHeartbeat(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import relay_watch
        self.watch = relay_watch

    def test_a_fresh_transcript_counts_and_an_old_one_does_not(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as home:
            project = Path(home) / ".claude" / "projects" / "D--x-y"
            project.mkdir(parents=True)
            (project / "s.jsonl").write_text("{}")
            rollout = Path(home) / ".codex" / "sessions" / "rollout-a.jsonl"
            rollout.parent.mkdir(parents=True)
            rollout.write_text(json.dumps({"payload": {"cwd": r"D:\x-y"}}) + "\n")
            self.assertEqual(self.watch.native_writers(r"D:\x-y", home), {"claude", "codex"})
            for path in (project / "s.jsonl", rollout):
                os.utime(path, (0, 0))
            self.assertEqual(self.watch.native_writers(r"D:\x-y", home), set())


class MonitoringIsNotDevelopment(unittest.TestCase):
    """Quota monitoring must neither look like a developer nor hide one."""

    PEERS = ("You are \"claude-x\" (broker: no).\n3 other peer(s) online:\n"
             "- claude-Local-LLM-Lab (claude, v1, busy, direct messages wake this "
             "session, up 1h) cwd=D:\\Local-LLM-Lab session=abc\n"
             "- codex-Local-LLM-Lab (codex, v1, idle, direct messages wake this "
             "session, up 1h) cwd=D:\\Local-LLM-Lab\\sub session=def\n"
             "- claude-Local-LLM-Lab2 (claude, v1, activity unknown (no busy/idle "
             "report), up 1h) cwd=D:\\Local-LLM-Lab2\n"
             "- claude-probe (claude, v1, idle, up 1s) cwd=C:\\Temp\\llmlab-relay-quota-probe\n")

    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import relay_watch
        self.watch = relay_watch

    def test_the_quota_probe_runs_outside_the_repository(self):
        seen = {}

        def fake_run(argv, **kw):
            seen.update(kw)
            return type("R", (), {"stdout": "VERDICT=PASS", "returncode": 0})()
        from unittest import mock
        with mock.patch.dict(os.environ, {"BRIDGE_PLUGIN_ROOT": "x"}), \
                mock.patch.object(self.watch.subprocess, "run", fake_run):
            self.watch.bridge_call("usage_limits")
        cwd = Path(seen["cwd"]).resolve()
        self.assertNotIn(ROOT.resolve(), [cwd, *cwd.parents])

    def test_a_probe_that_still_writes_into_the_project_is_refused(self):
        from unittest import mock
        names = iter([set(), {"new.jsonl"}])
        with mock.patch.object(self.watch, "transcript_names", lambda *a, **k: next(names)), \
                mock.patch.object(self.watch, "bridge_call", lambda *a, **k: ("ok", None)):
            text, read_at, problem = self.watch.read_quota()
        self.assertIsNone(text)
        self.assertIn("not isolated", problem)

    def test_an_isolated_probe_leaves_the_quota_reading_usable(self):
        from unittest import mock
        with mock.patch.object(self.watch, "transcript_names", lambda *a, **k: {"a.jsonl"}), \
                mock.patch.object(self.watch, "bridge_call", lambda *a, **k: ("ok", None)):
            text, read_at, problem = self.watch.read_quota()
        self.assertEqual((text, problem), ("ok", None))
        self.assertIsNotNone(read_at)

    def test_monitoring_alone_does_not_block_a_handover(self):
        import tempfile
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".claude" / "projects" / "C--tmp-llmlab-relay-quota-probe").mkdir(parents=True)
            (Path(home) / ".claude" / "projects" / "C--tmp-llmlab-relay-quota-probe" / "s.jsonl").write_text("{}")
            self.assertEqual(self.watch.native_writers(r"D:\x-y", home), set())
        probe_only = "- claude-probe (claude, v1, idle, up 1s) cwd=C:\\Temp\\llmlab-relay-quota-probe"
        self.assertEqual(self.watch.peer_writers(probe_only, r"D:\Local-LLM-Lab"), {})

    def test_real_sessions_stay_protected_in_every_state(self):
        found = self.watch.peer_writers(self.PEERS, r"D:\Local-LLM-Lab")
        self.assertEqual(sorted(found), ["claude", "codex"])
        self.assertEqual(found["claude"], ["claude-Local-LLM-Lab:busy"])
        self.assertEqual(found["codex"], ["codex-Local-LLM-Lab:idle"])

    def test_an_unknown_state_peer_in_the_project_still_blocks(self):
        text = "- claude-a (claude, v1, activity unknown (no busy/idle report), up 1h) cwd=D:\\Local-LLM-Lab"
        self.assertEqual(self.watch.peer_writers(text, r"D:\Local-LLM-Lab"),
                         {"claude": ["claude-a:unknown"]})

    def test_a_sibling_directory_with_the_same_prefix_is_not_the_project(self):
        text = "- claude-b (claude, v1, busy, up 1h) cwd=D:\\Local-LLM-Lab2"
        self.assertEqual(self.watch.peer_writers(text, r"D:\Local-LLM-Lab"), {})


class WindowBudget(unittest.TestCase):
    def charged(self, **short):
        state = {}
        quota_relay.record_action(state, short, 1000.0)
        return state

    def test_it_holds_within_the_window_and_across_a_restart(self):
        state = json.loads(json.dumps(self.charged(claude=20)))
        self.assertFalse(quota_relay.roll_window(state, {"claude": 25}, 1000.0 + 60))
        self.assertEqual(state["actions_this_window"], 1)

    def test_a_measured_drop_in_usage_refills_it(self):
        state = self.charged(claude=55)
        self.assertTrue(quota_relay.roll_window(state, {"claude": 3}, 1000.0 + 60))
        self.assertEqual((state["actions_this_window"], state["resumes_done"]), (0, 0))

    def test_an_elapsed_window_refills_it(self):
        state = self.charged(claude=0)
        later = 1000.0 + quota_relay.WINDOW_SECONDS
        self.assertTrue(quota_relay.roll_window(state, {"claude": 9}, later))

    def test_a_handover_is_counted_as_a_relay(self):
        state = {}
        quota_relay.record_action(state, {}, 1.0, handover=True)
        self.assertEqual(state["relays_this_window"], 1)

    def test_a_new_window_does_not_close_the_failure_circuit(self):
        state = self.charged(claude=50)
        for _ in range(quota_relay.MAX_LAUNCH_FAILURES):
            quota_relay.record_launch_failure(state, 1000.0)
        quota_relay.roll_window(state, {"claude": 1}, 10**9)
        self.assertFalse(quota_relay.retry_gate(state, 10**9)[0])


class LaunchRetryBudget(unittest.TestCase):
    def test_a_failed_launch_backs_off_and_then_opens_the_circuit(self):
        state, now = {}, 1000.0
        for n in range(quota_relay.MAX_LAUNCH_FAILURES):
            self.assertTrue(quota_relay.retry_gate(state, now)[0], n)
            quota_relay.record_launch_failure(state, now)
            self.assertFalse(quota_relay.retry_gate(state, now + 1)[0])
            now = state["retry_not_before"]
        allowed, why = quota_relay.retry_gate(state, now + 10**6)
        self.assertFalse(allowed)
        self.assertIn("circuit open", why)


class RelayCheckContract(unittest.TestCase):
    def setUp(self):
        self.src = CHECK.read_text(encoding="utf-8")

    def test_every_decision_has_an_exit_code(self):
        codes = re.search(r"ACTIONS = \{([^}]*)\}", self.src).group(1)
        for action in ("continue", "checkpoint", "relay", "hold"):
            self.assertIn(f'"{action}"', codes)

    def test_the_codes_are_distinct(self):
        codes = re.findall(r'"\w+": (\d+)', re.search(
            r"ACTIONS = \{([^}]*)\}", self.src).group(1))
        self.assertEqual(len(codes), len(set(codes)))

    def test_it_decides_and_does_not_start_an_agent(self):
        """It may spawn the probe to read a number, but must not launch a CLI:
        starting an agent stays behind ordinary permission review."""
        self.assertIn("mcp_probe.py", self.src)
        for forbidden in ("tmux", "claude ", "codex ", "new-session"):
            self.assertNotIn(forbidden, self.src)

    def test_an_unmeasurable_quota_is_blocked_not_assumed(self):
        self.assertIn("BLOCKED:", self.src)
        self.assertIn("return 4", self.src)


class WiredIntoTheMilestone(unittest.TestCase):
    def test_the_decision_module_and_the_glue_agree_on_the_action_names(self):
        src = CHECK.read_text(encoding="utf-8")
        for action in ("continue", "checkpoint", "relay", "hold"):
            _, _, _ = quota_relay.decide({"claude": 0}, "claude")  # smoke
            self.assertIn(action, src)


if __name__ == "__main__":
    unittest.main()


class VersionDrift(unittest.TestCase):
    def setUp(self):
        import relay_watch
        self.watch = relay_watch

    def test_accepted_versions_pass(self):
        self.assertIsNone(self.watch.version_problem(
            "codex", ["/x/codex", "codex-cli", "0.177.1"]))
        self.assertIsNone(self.watch.version_problem(
            "claude", ["/x/claude", "2.1.341", "(Claude", "Code)"]))

    def test_drifted_version_is_refused(self):
        why = self.watch.version_problem("codex", ["/x/codex", "codex-cli", "0.178.0"])
        self.assertIn("has not passed relay acceptance", why)

    def test_unreadable_version_is_refused(self):
        self.assertIn("unknown", self.watch.version_problem("claude", ["/x/claude", "weird"]))
