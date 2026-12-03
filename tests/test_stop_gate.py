"""Regression tests for the Stop/SubagentStop gate.

The gate's whole job is to make a judgement at the moment work stops, which is
exactly when nobody is watching it. So the tests cover the two directions that
matter -- it must let finished work stop, and it must catch unfinished work --
plus the two ways a gate of this kind goes wrong: it loops forever, or it
blocks a stop that was happening for a legitimate reason and so pushes work
past its authorization.

The checks are stubbed throughout. A test that ran the real suite would recurse
into itself.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab import stop_gate_core


def ok_check(name="stub-ok"):
    return {"name": name, "argv": [sys.executable, "-c", "pass"], "timeout": 30}


def failing_check(name="stub-fail", message="assertion failed in two places"):
    return {"name": name,
            "argv": [sys.executable, "-c",
                     f"import sys; sys.stderr.write({message!r}); sys.exit(1)"],
            "timeout": 30}


def blocked_check(name="stub-blocked", message="BLOCKED: sudo - a password is required"):
    return {"name": name,
            "argv": [sys.executable, "-c",
                     f"import sys; sys.stderr.write({message!r}); sys.exit(1)"],
            "timeout": 30}


class GateBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="stop-gate-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def adapter(self, checks, **over):
        a = {"name": "test gate", "checks": checks,
             "state_file": "state.json", "evidence_file": "evidence.jsonl",
             "declared_blocker_file": "blocked", "max_consecutive_blocks": 2,
             "block_advice": "advice"}
        a.update(over)
        return a

    def decide(self, adapter, payload=None):
        return stop_gate_core.Gate(adapter, self.root).decide(payload or {})

    def evidence(self):
        p = self.root / "evidence.jsonl"
        if not p.exists():
            return []
        return [json.loads(line) for line in
                p.read_text(encoding="utf-8").splitlines() if line.strip()]


class NormalPassThrough(GateBase):
    """Finished work must be allowed to stop."""

    def test_all_checks_passing_allows(self):
        response, code = self.decide(self.adapter([ok_check(), ok_check("second")]))
        self.assertEqual(response, {})
        self.assertEqual(code, 0)

    def test_no_checks_configured_allows(self):
        response, _ = self.decide(self.adapter([]))
        self.assertEqual(response, {})

    def test_allowing_resets_the_block_counter(self):
        (self.root / "state.json").write_text('{"consecutive_blocks": 1}',
                                              encoding="utf-8")
        self.decide(self.adapter([ok_check()]))
        self.assertEqual(
            json.loads((self.root / "state.json").read_text(encoding="utf-8")),
            {"consecutive_blocks": 0})

    def test_an_allow_is_recorded_as_evidence(self):
        self.decide(self.adapter([ok_check()]))
        self.assertEqual([e["decision"] for e in self.evidence()], ["allow"])


class AbnormalInterception(GateBase):
    """Unfinished work must be caught, with the reason carried back."""

    def test_a_failing_check_blocks(self):
        response, code = self.decide(self.adapter([failing_check()]))
        self.assertEqual(response.get("decision"), "block")
        self.assertEqual(code, 0, "exit code must stay 0; non-zero means the "
                                  "hook itself broke")

    def test_the_reason_names_the_check_and_carries_its_output(self):
        response, _ = self.decide(
            self.adapter([failing_check(message="3 tests failed here")]))
        self.assertIn("stub-fail", response["reason"])
        self.assertIn("3 tests failed here", response["reason"])
        self.assertIn("advice", response["reason"])

    def test_one_failure_among_passes_still_blocks(self):
        response, _ = self.decide(
            self.adapter([ok_check(), failing_check(), ok_check("third")]))
        self.assertEqual(response.get("decision"), "block")

    def test_a_block_increments_the_counter(self):
        self.decide(self.adapter([failing_check()]))
        self.assertEqual(
            json.loads((self.root / "state.json").read_text(encoding="utf-8")),
            {"consecutive_blocks": 1})


class LoopPrevention(GateBase):
    """A gate that can block must be unable to block forever."""

    def test_stop_hook_active_releases_immediately(self):
        response, _ = self.decide(self.adapter([failing_check()]),
                                  {"stop_hook_active": True})
        self.assertEqual(response, {}, "must release when Claude Code says it "
                                       "is already continuing because of a hook")

    def test_stop_hook_active_does_not_even_run_the_checks(self):
        # argv that would raise if executed.
        response, _ = self.decide(
            self.adapter([{"name": "never", "argv": []}]),
            {"stop_hook_active": True})
        self.assertEqual(response, {})
        self.assertEqual([e["why"] for e in self.evidence()],
                         ["stop_hook_active was set; releasing to avoid a loop"])

    def test_the_counter_releases_after_the_configured_maximum(self):
        a = self.adapter([failing_check()])
        r1, _ = self.decide(a)
        r2, _ = self.decide(a)
        r3, _ = self.decide(a)
        self.assertEqual(r1.get("decision"), "block")
        self.assertEqual(r2.get("decision"), "block")
        self.assertEqual(r3, {}, "third consecutive block must release")

    def test_the_counter_works_without_the_flag_or_a_valid_payload(self):
        a = self.adapter([failing_check()], max_consecutive_blocks=1)
        self.decide(a, "not a dict")
        r2, _ = self.decide(a, None)
        self.assertEqual(r2, {})

    def test_a_corrupt_state_file_does_not_wedge_the_gate(self):
        (self.root / "state.json").write_text("{not json", encoding="utf-8")
        response, _ = self.decide(self.adapter([ok_check()]))
        self.assertEqual(response, {})


class AuthorizationBoundary(GateBase):
    """The property that matters most: a gate may delay a stop, never push work
    beyond what it is allowed to do."""

    def test_a_check_that_could_not_run_allows_the_stop(self):
        response, _ = self.decide(self.adapter([blocked_check()]))
        self.assertEqual(response, {},
                         "a permission block is a human decision; blocking here "
                         "would push an agent against the boundary")

    def test_a_missing_tool_allows_the_stop(self):
        response, _ = self.decide(self.adapter([
            {"name": "absent", "argv": ["definitely-not-a-real-binary-xyz"],
             "timeout": 10}]))
        self.assertEqual(response, {})

    def test_resource_exhaustion_allows_the_stop(self):
        for message in ("CUDA out of memory", "No space left on device",
                        "Access is denied."):
            with self.subTest(message=message):
                self.setUp()
                response, _ = self.decide(
                    self.adapter([blocked_check(message=message)]))
                self.assertEqual(response, {})

    def test_a_declared_blocker_allows_the_stop(self):
        (self.root / "blocked").write_text("sudo password required for docker",
                                           encoding="utf-8")
        response, _ = self.decide(self.adapter([failing_check()]))
        self.assertEqual(response, {})
        self.assertIn("sudo password required",
                      json.dumps(self.evidence(), ensure_ascii=False))

    def test_a_real_failure_alongside_a_blocker_still_blocks(self):
        # A blocker must not become a way to launder a genuine test failure.
        response, _ = self.decide(
            self.adapter([blocked_check(), failing_check()]))
        self.assertEqual(response.get("decision"), "block")
        self.assertIn("Also unable to run", response["reason"])

    def test_the_timeout_path_is_treated_as_a_blocker_not_a_failure(self):
        response, _ = self.decide(self.adapter([
            {"name": "slow", "argv": [sys.executable, "-c",
                                      "import time; time.sleep(5)"],
             "timeout": 1}]))
        self.assertEqual(response, {})


class AdapterSeparation(unittest.TestCase):
    """The core must carry no project-specific acceptance conditions."""

    CORE = (ROOT / "lab" / "stop_gate_core.py").read_text(encoding="utf-8")

    def test_the_core_names_no_project_specific_check(self):
        for token in ("unittest", "Test-V2Syntax", "dune-comments",
                      "agent-env", "qlora"):
            self.assertNotIn(token, self.CORE,
                             f"{token!r} belongs in the adapter, not the core")

    def test_this_project_adapter_is_valid_and_uses_its_own_conditions(self):
        a = json.loads((ROOT / "configs" / "stop-gate.json").read_text(encoding="utf-8"))
        names = [c["name"] for c in a["checks"]]
        self.assertEqual(names, ["tests", "pwsh-syntax"])
        self.assertNotIn("dune", json.dumps(a).lower(),
                         "must not inherit OB-SF's acceptance conditions")
        for c in a["checks"]:
            self.assertTrue(c.get("argv"))
            self.assertIsInstance(c.get("timeout"), int)

    def test_placeholders_are_substituted(self):
        gate = stop_gate_core.Gate({"checks": []}, ROOT)
        r = gate.run_check({"name": "echo", "timeout": 30,
                            "argv": ["${PYTHON}", "-c", "pass"]})
        self.assertEqual(r["status"], "ok")


class InstalledConfiguration(unittest.TestCase):
    """The settings file must exist, be valid, and point at this gate.

    A configured hook is not a loaded hook -- only a live session proves that,
    and reports/stop-gate-evidence.jsonl is where that proof accumulates. These
    tests cover what is checkable here: that the wiring is right.
    """

    SETTINGS = ROOT / ".claude" / "settings.json"

    def test_settings_exist_and_parse(self):
        self.assertTrue(self.SETTINGS.exists(), "no .claude/settings.json")
        json.loads(self.SETTINGS.read_text(encoding="utf-8-sig"))

    def test_both_stop_events_are_wired(self):
        cfg = json.loads(self.SETTINGS.read_text(encoding="utf-8-sig"))
        hooks = cfg.get("hooks") or {}
        for event in ("Stop", "SubagentStop"):
            self.assertIn(event, hooks)
            handlers = [h for entry in hooks[event] for h in entry.get("hooks", [])]
            self.assertTrue(handlers, f"{event} has no handler")
            joined = json.dumps(handlers)
            # The handler invokes a node launcher rather than python directly,
            # because no python command name works on both hosts: Windows has
            # `python` and a broken `python3` Store stub, WSL has only
            # `python3`. Node is guaranteed wherever Claude Code runs.
            self.assertIn("stop_gate_launch.mjs", joined)
            self.assertIn('"node"', joined)

    def test_the_referenced_script_exists(self):
        self.assertTrue((ROOT / "scripts" / "stop_gate_launch.mjs").exists())
        self.assertTrue((ROOT / "scripts" / "stop_gate.py").exists())

    def test_the_launcher_points_at_the_gate_and_fails_open(self):
        """The launcher is the only thing the hook runs, so its two
        properties -- it finds the gate, and it never wedges a session -- are
        asserted from its source rather than trusted."""
        src = (ROOT / "scripts" / "stop_gate_launch.mjs").read_text(encoding="utf-8")
        self.assertIn("stop_gate.py", src)
        self.assertIn("process.exit(0)", src)
        # Every failure path must allow rather than block.
        self.assertNotIn('"decision"', src,
                         "the launcher must never author a block decision itself")

    def test_the_gate_answers_the_protocol_when_invoked_as_configured(self):
        """Executes the real entry point, with the checks stubbed out."""
        env = dict(os.environ)
        with tempfile.TemporaryDirectory() as td:
            adapter = Path(td) / "adapter.json"
            adapter.write_text(json.dumps({
                "name": "wiring probe", "checks": [],
                "state_file": str(Path(td) / "s.json"),
                "evidence_file": str(Path(td) / "e.jsonl"),
                "declared_blocker_file": str(Path(td) / "b"),
            }), encoding="utf-8")
            env["LLMLAB_STOP_GATE_ADAPTER"] = str(adapter)
            r = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "stop_gate.py")],
                input=json.dumps({"hook_event_name": "Stop"}),
                capture_output=True, text=True, env=env, timeout=120,
                encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout.strip()), {})

    def test_an_unreadable_adapter_does_not_block_work(self):
        env = dict(os.environ)
        env["LLMLAB_STOP_GATE_ADAPTER"] = str(ROOT / "configs" / "does-not-exist.json")
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "stop_gate.py")],
            input="{}", capture_output=True, text=True, env=env, timeout=120,
            encoding="utf-8")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout.strip()), {})


if __name__ == "__main__":
    unittest.main()


class WslAdapter(unittest.TestCase):
    """The WSL adapter must keep teeth where the Windows one would not.

    pwsh does not exist in the distro, so the core classifies that check as a
    blocker and allows the stop -- correct for safety, but it would make the
    gate vacuous in WSL. The WSL adapter drops the check it cannot run so that
    a real test failure is still caught there.
    """

    WSL = ROOT / "configs" / "stop-gate.wsl.json"
    WIN = ROOT / "configs" / "stop-gate.json"

    def setUp(self):
        self.wsl = json.loads(self.WSL.read_text(encoding="utf-8"))
        self.win = json.loads(self.WIN.read_text(encoding="utf-8"))

    def test_it_is_valid_and_keeps_the_test_check(self):
        self.assertEqual([c["name"] for c in self.wsl["checks"]], ["tests"])

    def test_it_drops_only_the_check_that_cannot_run_there(self):
        dropped = ({c["name"] for c in self.win["checks"]}
                   - {c["name"] for c in self.wsl["checks"]})
        self.assertEqual(dropped, {"pwsh-syntax"})

    def test_it_still_blocks_a_real_failure(self):
        """The whole point: teeth retained."""
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            a = dict(self.wsl)
            a["state_file"], a["evidence_file"] = str(t / "s.json"), str(t / "e.jsonl")
            a["declared_blocker_file"] = str(t / "b")
            a["checks"] = [failing_check()]
            response, _ = stop_gate_core.Gate(a, t).decide({})
            self.assertEqual(response.get("decision"), "block")

    def test_it_shares_the_safety_settings_with_the_windows_adapter(self):
        for key in ("max_consecutive_blocks", "declared_blocker_file"):
            self.assertEqual(self.wsl[key], self.win[key])

    def test_the_advice_still_points_at_the_windows_syntax_gate(self):
        self.assertIn("PowerShell syntax gate", self.wsl["block_advice"])
