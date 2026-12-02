"""Harness self-tests. These check the plumbing with a FAKE Ollama server and the
local node runner; they produce no model results and must never be reported as
M1/M2 outcomes. Run: python -m unittest discover -s tests -v"""

import json
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from lab import runlog
from lab.config import load_config
from lab.evaluator import ERROR, FAIL, PASS, evaluate, parse_tap
from lab.experiments import run_experiment
from lab.extract import extract_code
from lab.sandbox import SANDBOX_ERROR, SANDBOX_OK, SandboxResult, run_tests
from lab.tasks import load_tasks

HAS_NODE = shutil.which("node") is not None
TASK_DIR = Path(__file__).resolve().parent.parent / "tasks" / "train" / "js.core-0001"
REF = (TASK_DIR / "reference.js").read_text(encoding="utf-8")
WRONG = (TASK_DIR / "mutants" / "no_dedupe.js").read_text(encoding="utf-8")


class ExtractTests(unittest.TestCase):
    def test_prefers_block_with_exports(self):
        text = "x\n```js\nconsole.log(1)\n```\nthen\n```javascript\nfunction f(){}\nmodule.exports = { f };\n```"
        self.assertIn("module.exports", extract_code(text, ["f"]))

    def test_none_without_block(self):
        self.assertIsNone(extract_code("no code here", ["f"]))

    def test_ignores_non_js_block(self):
        self.assertIsNone(extract_code("```python\nprint(1)\n```", ["f"]))


class EvaluatorTests(unittest.TestCase):
    TAP_FAIL = ("TAP version 13\nok 1 - a\n  ---\n  duration_ms: 1\n  ...\n"
                "not ok 2 - b\n  ---\n  duration_ms: 1\n  error: |-\n    Expected 1 got 2\n  code: 'ERR_ASSERTION'\n  ...\n"
                "1..2\n# tests 2\n# pass 1\n# fail 1\n")

    def test_parse_and_fail(self):
        results, summary = parse_tap(self.TAP_FAIL)
        self.assertEqual(summary["tests"], 2)
        v = evaluate(SandboxResult(SANDBOX_OK, "local", 1, self.TAP_FAIL, "", 0.1), ["a", "b"])
        self.assertEqual(v["status"], FAIL)
        self.assertEqual(v["failed_tests"][0]["name"], "b")
        self.assertIn("Expected 1 got 2", v["failed_tests"][0]["excerpt"])

    def test_sandbox_error_is_never_pass(self):
        v = evaluate(SandboxResult(SANDBOX_ERROR, "docker", 125, "", "daemon down", 0.0), ["a"])
        self.assertEqual(v["status"], ERROR)

    def test_missing_summary_is_error(self):
        v = evaluate(SandboxResult(SANDBOX_OK, "local", 0, "garbage", "", 0.0), ["a"])
        self.assertEqual(v["status"], ERROR)

    def test_fewer_tests_than_declared_is_not_pass(self):
        tap = "ok 1 - a\n1..1\n# tests 1\n# pass 1\n# fail 0\n"
        v = evaluate(SandboxResult(SANDBOX_OK, "local", 0, tap, "", 0.0), ["a", "b"])
        self.assertEqual(v["status"], FAIL)
        self.assertEqual(v["reason"], "test_count_mismatch")

    def test_missing_docker_is_sandbox_error(self):
        with mock.patch("lab.sandbox.subprocess.run", side_effect=FileNotFoundError("docker")):
            r = run_tests(TASK_DIR, "test.cjs", REF, {"mode": "docker"})
        self.assertEqual(r.status, SANDBOX_ERROR)


@unittest.skipUnless(HAS_NODE, "node not installed")
class LocalRunnerTests(unittest.TestCase):
    def test_reference_passes_and_mutant_fails(self):
        task = load_tasks("train", ["js.core-0001"])[0]
        ok = evaluate(run_tests(task.dir, task.test_file, REF, {"timeout_s": 60}, mode="local"), task.expected_tests())
        bad = evaluate(run_tests(task.dir, task.test_file, WRONG, {"timeout_s": 60}, mode="local"), task.expected_tests())
        self.assertEqual(ok["status"], PASS)
        self.assertEqual(bad["status"], FAIL)


def _fake_ollama(script, models):
    """script(messages, seed) -> reply text"""
    calls = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, obj):
            body = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/version":
                return self._send({"version": "fake-0"})
            if self.path == "/api/tags":
                return self._send({"models": [{"name": m, "model": m, "digest": "sha-fake"} for m in models]})
            self.send_error(404)

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n) or b"{}")
            calls.append((self.path, payload))
            if self.path == "/api/show":
                return self._send({"parameters": "temperature 1", "details": {"family": "fake"}})
            if self.path == "/api/generate":
                return self._send({"done": True})
            if self.path == "/api/chat":
                text = script(payload["messages"], payload.get("options", {}).get("seed"))
                return self._send({"message": {"role": "assistant", "content": text}, "done_reason": "stop",
                                   "total_duration": 1, "load_duration": 0, "prompt_eval_count": 10,
                                   "prompt_eval_duration": 1, "eval_count": 20, "eval_duration": 1})
            self.send_error(404)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


@unittest.skipUnless(HAS_NODE, "node not installed")
class FakeEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.patch = mock.patch.object(runlog, "RUNS_DIR", self.tmp)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cfg(self, port):
        cfg = load_config()
        cfg["ollama_url"] = f"http://127.0.0.1:{port}"
        return cfg

    def test_m2_flow_with_fake_model(self):
        def script(messages, seed):
            if len(messages) > 2:  # revision turn
                return "fixed:\n```javascript\n" + REF + "```"
            return "```javascript\n" + (WRONG if seed == 1000 else REF) + "```"

        cfg = load_config()
        srv, calls = _fake_ollama(script, [cfg["students"]["qwen"]["model"]])
        try:
            cfg = self._cfg(srv.server_address[1])
            tasks = load_tasks("train", ["js.core-0001"])
            run, status = run_experiment(cfg, "qwen", tasks, 2, "local", "m2", ("none", "test_names", "full_trace"))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(status, "COMPLETED")
        recs = runlog.load_attempts(run.dir)
        init = [r for r in recs if r["phase"] == "initial"]
        revs = [r for r in recs if r["phase"] == "revision"]
        self.assertEqual([r["status"] for r in init], [FAIL, PASS])
        self.assertEqual(len(revs), 3)
        self.assertTrue(all(r["status"] == PASS for r in revs))
        self.assertTrue(all(r["sandbox"]["mode"] == "local-unsandboxed" for r in recs))
        # hidden test source must never reach the model
        test_src = (TASK_DIR / "test.cjs").read_text(encoding="utf-8")
        for path, payload in calls:
            if path == "/api/chat":
                self.assertNotIn(test_src[:200], json.dumps(payload))
        # feedback levels differ in content
        fb = {r["feedback_level"]: r["messages"][-1]["content"] for r in revs}
        self.assertNotIn("Failing tests", fb["none"])
        self.assertIn("all equal values return null", fb["test_names"])
        self.assertIn("Failing tests and errors", fb["full_trace"])
        summary = json.loads((run.dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["summary"]["js.core-0001"]["pass@1"], 0.5)
        self.assertTrue((run.dir / "report.md").exists())
        self.assertTrue(any(p == "/api/generate" and pl.get("keep_alive") == 0 for p, pl in calls))

    def test_missing_model_is_infra_error(self):
        srv, _ = _fake_ollama(lambda m, s: "", ["some-other-model"])
        try:
            cfg = self._cfg(srv.server_address[1])
            tasks = load_tasks("train", ["js.core-0001"])
            run, status = run_experiment(cfg, "qwen", tasks, 1, "local", "m1")
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(status, "INFRA_ERROR")
        self.assertFalse((run.dir / "attempts.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
