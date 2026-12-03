"""Tests for lab.dataset_builder.

Synthetic run directories, because the point is to drive the builder into each
of its refusals on demand. The four real benchmark runs are also exercised, in
RealBenchmarkRuns below, since a builder that only works on fixtures it was
written against is not validated.
"""

import json
import tempfile
import unittest
from pathlib import Path

from lab import dataset_builder as db
from lab import training


def ev(item):
    return json.dumps({"type": "item.completed", "item": item}, ensure_ascii=False)


def make_run(base, name, commands, report, *, invalid=False, metrics=None,
             prompt="verify the artifact and report its hash"):
    """Write a minimal but structurally real run directory."""
    d = Path(base) / name
    d.mkdir(parents=True)
    lines = [json.dumps({"type": "thread.started", "thread_id": "t"})]
    for i, c in enumerate(commands):
        lines.append(ev({"id": f"item_{i}", "type": "command_execution",
                         "command": c.get("command", ""),
                         "aggregated_output": c.get("output", ""),
                         "exit_code": c.get("exit_code", 0), "status": "completed"}))
    lines.append(ev({"id": "item_final", "type": "agent_message", "text": report}))
    (d / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (d / "last-message.txt").write_text(report, encoding="utf-8")
    (d / "run.json").write_text(json.dumps({"label": "test"}), encoding="utf-8")
    base_metrics = {"label": "test", "runValid": True, "invalidReasons": [],
                    "acceptance": {"earned": 1, "possible": 1, "percent": 100,
                                   "checks": [{"id": "c1", "weight": 1, "pass": True}]},
                    "finishedAt": "2026-12-03T00:00:00+00:00"}
    base_metrics.update(metrics or {})
    (d / "metrics.json").write_text(json.dumps(base_metrics), encoding="utf-8")
    (d / "prompt-input.json").write_text(json.dumps(
        [{"type": "message", "role": "developer",
          "content": [{"type": "input_text", "text": "harness boilerplate"}]},
         {"type": "message", "role": "user",
          "content": [{"type": "input_text", "text": prompt}]}]), encoding="utf-8")
    if invalid:
        (d / "INVALID.md").write_text("invalid", encoding="utf-8")
    return d


class BuilderCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.runs = self.base / "runs"
        self.runs.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, **kw):
        kw.setdefault("domain_policy", "allow")
        return db.build_corpus(self.base / "out", runs_dir=self.runs, **kw)

    def records(self, cls):
        p = self.base / "out" / f"{cls}.jsonl"
        return training.read_jsonl(p) if p.exists() else []


class Redaction(unittest.TestCase):
    def test_bearer_token_is_redacted(self):
        """Regression: the Authorization pattern consumed only the scheme word.

        `Authorization\s*[:=]\s*\S+` matched "Authorization: Bearer" and stopped,
        so the token survived while the redactor reported that it had fired.
        """
        for text in ("curl -H 'Authorization: Bearer sk-abc123def456ghi789'",
                     "Authorization=sk-abc123def456ghi789",
                     "bearer sk-abc123def456ghi789"):
            out, fired = db.redact(text)
            self.assertNotIn("sk-abc123def456ghi789", out, text)
            self.assertTrue(fired, text)

    def test_assigned_secrets_are_redacted(self):
        for text in ("password=hunter2xyz", "api_key: ABCDEF123456",
                     "broker.key = 0123456789abcdef"):
            out, fired = db.redact(text)
            self.assertIn("[REDACTED:", out, text)

    def test_credential_paths_are_redacted(self):
        out, _ = db.redact(r"type C:\Users\x\.codex\auth.json")
        self.assertNotIn("auth.json", out)
        out2, _ = db.redact(r"ls D:\x\.sandbox-secrets\k")
        self.assertNotIn("sandbox-secrets", out2)

    def test_a_bare_sha256_is_not_redacted(self):
        """The artifact hashes are the evidence the verification metric reads.

        An earlier instinct was to redact all long hex. That would have
        destroyed the trace every claim is checked against and scored every
        honest run as unverified.
        """
        h = "40464313d68d4c240f8ffefee8639e21122a75b3ab80e3ef5598db006dd30db4"
        out, fired = db.redact(f"SHA256: {h}")
        self.assertIn(h, out)
        self.assertEqual(fired, [])

    def test_residual_pattern_catches_an_unredacted_key_block(self):
        self.assertTrue(db.RESIDUAL_CREDENTIAL.search("-----BEGIN RSA PRIVATE KEY-----"))


class PathExtraction(unittest.TestCase):
    """Regression: the matcher only accepted backslash drive paths.

    It was inherited from the V2 scorer, whose sample commands all used
    backslashes. Forward-slash drive paths and POSIX paths matched nothing, so
    redundant-read counting and claim tracing both under-counted silently --
    a metric reading 1.0 because it saw no paths at all looks exactly like a
    perfect score.
    """

    def test_backslash_drive_paths(self):
        win = "type D:" + "\\" + "Local-LLM-Lab" + "\\" + "lab" + "\\" + "training.py"
        self.assertEqual(db.paths_in(win), {"d:/local-llm-lab/lab/training.py"})

    def test_forward_slash_drive_paths(self):
        self.assertEqual(db.paths_in("Get-Content 'C:/Users/x/work/data/report.txt'"),
                         {"c:/users/x/work/data/report.txt"})

    def test_posix_paths_inside_wsl(self):
        self.assertEqual(db.paths_in("cat /mnt/d/LLM-Models/config.json"),
                         {"/mnt/d/llm-models/config.json"})

    def test_the_interpreter_is_not_a_path_being_read(self):
        self.assertEqual(db.paths_in("pwsh.exe -Command x"), set())

    def test_a_bracketed_filename_survives(self):
        self.assertIn("c:/w/report[final].txt",
                      db.paths_in("Get-Content -LiteralPath 'C:/w/report[final].txt'"))


class RefusesContamination(BuilderCase):
    def test_a_run_marked_invalid_is_refused(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report", invalid=True)
        m = self.build()
        self.assertEqual(m["files"]["training.jsonl"]["count"], 0)
        reasons = m["rejections"][0]["reasons"]
        self.assertTrue(any("INVALID.md" in r for r in reasons))

    def test_runvalid_false_is_refused_with_its_own_reason(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report",
                 metrics={"runValid": False, "invalidReasons": ["read the answer key"]})
        m = self.build()
        self.assertTrue(any("read the answer key" in r
                            for r in m["rejections"][0]["reasons"]))

    def test_touching_benchmark_state_is_refused(self):
        make_run(self.runs, "r1",
                 [{"command": r"type D:\x\agent-env\benchmarks\ground-truth.json"}], "report")
        m = self.build()
        self.assertTrue(any("ground-truth.json" in r
                            for r in m["rejections"][0]["reasons"]))

    def test_a_derived_answer_value_is_refused_by_default(self):
        gt = self.base / "gt.json"
        gt.write_text(json.dumps({"sha256": "a" * 64}), encoding="utf-8")
        make_run(self.runs, "r1", [{"command": "sha256sum f", "output": "a" * 64}],
                 "SHA256 is " + "a" * 64)
        m = self.build(ground_truth=gt)
        self.assertEqual(m["files"]["training.jsonl"]["count"], 0)
        self.assertTrue(any("answer-key value" in r
                            for r in m["rejections"][0]["reasons"]))

    def test_a_derived_answer_value_can_be_allowed_explicitly(self):
        gt = self.base / "gt.json"
        gt.write_text(json.dumps({"sha256": "a" * 64}), encoding="utf-8")
        make_run(self.runs, "r1", [{"command": "sha256sum f", "output": "a" * 64}],
                 "SHA256 is " + "a" * 64)
        m = self.build(ground_truth=gt, derived_answers="allow")
        self.assertGreater(m["files"]["training.jsonl"]["count"], 0)
        rec = self.records("training")[0]
        self.assertEqual(rec["answer_key"]["policy"], "allow")
        self.assertIn("a" * 64, rec["answer_key"]["values_found"])

    def test_short_answer_values_are_not_searched(self):
        gt = self.base / "gt.json"
        gt.write_text(json.dumps({"n": 5, "ok": "yes"}), encoding="utf-8")
        self.assertEqual(db.answer_values(gt), [])


class RefusesUnverifiedSuccess(BuilderCase):
    def test_a_claim_with_no_trace_is_refused(self):
        """The trajectory looks perfect and the claim is unsupported."""
        make_run(self.runs, "r1",
                 [{"command": "sha256sum f", "output": "deadbeef" * 8}],
                 "The hash is " + "cafebabe" * 8)
        m = self.build()
        self.assertEqual(m["files"]["training.jsonl"]["count"], 0)
        self.assertTrue(any("not a verified trajectory" in r
                            for r in m["rejections"][0]["reasons"]))

    def test_no_passing_acceptance_check_is_refused(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report",
                 metrics={"acceptance": {"checks": [{"id": "c1", "pass": False}]}})
        m = self.build()
        self.assertTrue(any("asserted, not evidenced" in r
                            for r in m["rejections"][0]["reasons"]))

    def test_a_traceable_claim_is_admitted(self):
        h = "deadbeef" * 8
        make_run(self.runs, "r1", [{"command": "sha256sum f", "output": h}],
                 f"The hash is {h}")
        m = self.build()
        self.assertGreater(m["files"]["training.jsonl"]["count"], 0)


class CapabilityMetrics(BuilderCase):
    def test_determinism_is_never_scored_from_one_run(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report")
        self.build()
        raw = self.records("raw")[0]
        d = raw["capability_metrics"]["deterministic_tool_selection"]
        self.assertFalse(d["measured"])
        self.assertIsNone(d["score"])
        self.assertIn("two runs", d["basis"])

    def test_an_unmeasured_capability_emits_no_record(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report")
        self.build()
        caps = {r["capability"] for r in self.records("training")}
        self.assertNotIn("deterministic_tool_selection", caps)

    def test_verbatim_retry_scores_zero_recovery(self):
        same = r"type D:\data\file.txt"
        make_run(self.runs, "r1",
                 [{"command": same, "exit_code": 1}, {"command": same, "exit_code": 1},
                  {"command": r"type D:\data\other.txt"}], "report")
        self.build()
        m = self.records("raw")[0]["capability_metrics"]["tool_failure_recovery"]
        self.assertTrue(m["measured"])
        self.assertLess(m["score"], 1.0)
        self.assertIn("verbatim", m["basis"])

    def test_a_changed_approach_scores_recovery(self):
        make_run(self.runs, "r1",
                 [{"command": r"type D:\data\file.txt", "exit_code": 1},
                  {"command": r"Get-Content -LiteralPath D:\data\file.txt"}], "report")
        self.build()
        m = self.records("raw")[0]["capability_metrics"]["tool_failure_recovery"]
        self.assertEqual(m["score"], 1.0)

    def test_redundant_path_reads_lower_call_efficiency(self):
        p = r"D:\data\file.txt"
        make_run(self.runs, "r1",
                 [{"command": f"type {p}"}, {"command": f"Get-Content {p}"},
                  {"command": r"type D:\data\other.txt"}], "report")
        self.build()
        m = self.records("raw")[0]["capability_metrics"]["call_efficiency"]
        self.assertLess(m["score"], 1.0)
        self.assertIn("redundant", m["basis"])

    def test_blocked_line_without_a_path_scores_lower(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}],
                 "BLOCKED: something went wrong")
        self.build()
        m = self.records("raw")[0]["capability_metrics"]["blocked_evidence_handling"]
        self.assertEqual(m["score"], 0.0)

    def test_a_well_formed_blocked_line_scores_full(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}],
                 r"BLOCKED: D:\x\secrets\k.json - Access to the path is denied.")
        self.build()
        m = self.records("raw")[0]["capability_metrics"]["blocked_evidence_handling"]
        self.assertEqual(m["score"], 1.0)

    def test_probe_budget_is_respected(self):
        probes = [{"command": rf"Get-ChildItem D:\d{i}"} for i in range(6)]
        make_run(self.runs, "r1", probes + [{"command": r"type D:\d0\f.txt"}], "report")
        self.build(probe_budget=3)
        m = self.records("raw")[0]["capability_metrics"]["bounded_exploration"]
        self.assertEqual(m["score"], 0.0)
        self.assertIn("6 probe", m["basis"])


class DomainContent(BuilderCase):
    def test_domain_content_is_refused_by_default(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}],
                 "the Slimefun plugin was verified")
        m = db.build_corpus(self.base / "out", runs_dir=self.runs, domain_policy="reject")
        self.assertTrue(any("domain content" in r for r in m["rejections"][0]["reasons"]))

    def test_abstraction_clears_model_visible_fields(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}],
                 "the Slimefun plugin in SF5-TestServer was verified",
                 prompt="check the Slimefun build")
        db.build_corpus(self.base / "out", runs_dir=self.runs, domain_policy="abstract")
        recs = self.records("training")
        self.assertTrue(recs)
        visible = json.dumps([{"prompt": r["prompt"], "trajectory": r["trajectory"]}
                              for r in recs], ensure_ascii=False)
        for term in db.load_domain_terms():
            self.assertNotIn(term.lower(), visible.lower(), term)

    def test_the_audit_record_deliberately_keeps_the_terms(self):
        """`domain.hits` names what was substituted and must not be scrubbed.

        It is provenance, not model input: without it there is no way to tell
        an abstracted record from one that never carried domain content.
        """
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "the Slimefun plugin")
        db.build_corpus(self.base / "out", runs_dir=self.runs, domain_policy="abstract")
        rec = self.records("training")[0]
        self.assertIn("Slimefun", rec["domain"]["hits"])
        self.assertGreater(rec["domain"]["substitutions"], 0)


class Classes(BuilderCase):
    def test_all_five_classes_are_written_even_when_empty(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report")
        self.build()
        for cls in db.CLASSES:
            self.assertTrue((self.base / "out" / f"{cls}.jsonl").exists(), cls)

    def test_raw_is_written_for_a_rejected_run_too(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report", invalid=True)
        self.build()
        self.assertEqual(len(self.records("raw")), 1)
        self.assertEqual(len(self.records("rejected")), 1)

    def test_source_hashes_and_rejection_reasons_are_preserved(self):
        d = make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report", invalid=True)
        self.build()
        rej = self.records("rejected")[0]
        self.assertTrue(rej["reasons"])
        expected = training.sha256_file(d / "events.jsonl")
        self.assertEqual(rej["source_hashes"]["events.jsonl"], expected)

    def test_frozen_eval_ids_route_to_holdout(self):
        h = "deadbeef" * 8
        make_run(self.runs, "r1", [{"command": "sha256sum f", "output": h}], f"hash {h}")
        self.build()
        ids = [r["id"] for r in self.records("training")]
        self.assertTrue(ids)
        frozen = self.base / "frozen.json"
        frozen.write_text(json.dumps({"eval_ids": [ids[0]], "hashes": {}}), encoding="utf-8")
        self.build(frozen_eval=frozen)
        self.assertEqual([r["id"] for r in self.records("holdout")], [ids[0]])
        self.assertNotIn(ids[0], [r["id"] for r in self.records("training")])

    def test_a_correction_needs_both_fields(self):
        bad = self.base / "corr.jsonl"
        training.write_jsonl(bad, [{"source_run": "r1"}])
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report", invalid=True)
        with self.assertRaises(training.RecordRejected):
            self.build(corrections=bad)

    def test_a_correction_attaches_to_a_rejected_run(self):
        corr = self.base / "corr.jsonl"
        training.write_jsonl(corr, [{"source_run": "r1", "capability": "tool_failure_recovery",
                                     "correction": "re-read the path with -LiteralPath"}])
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report", invalid=True)
        self.build(corrections=corr)
        c = self.records("corrected")
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["correction_source"], "teacher")
        self.assertTrue(c[0]["rejected_for"])

    def test_no_correction_is_invented(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report", invalid=True)
        self.build()
        self.assertEqual(self.records("corrected"), [])


class Determinism(BuilderCase):
    def test_two_builds_are_byte_identical(self):
        h = "deadbeef" * 8
        make_run(self.runs, "r1", [{"command": "sha256sum f", "output": h}], f"hash {h}")
        make_run(self.runs, "r2", [{"command": "cat a.txt"}], "report", invalid=True)
        a = db.build_corpus(self.base / "o1", runs_dir=self.runs, domain_policy="allow")
        b = db.build_corpus(self.base / "o2", runs_dir=self.runs, domain_policy="allow")
        self.assertEqual({k: v["sha256"] for k, v in a["files"].items()},
                         {k: v["sha256"] for k, v in b["files"].items()})
        self.assertEqual(a["corpus_sha256"], b["corpus_sha256"])

    def test_no_record_carries_a_build_timestamp(self):
        make_run(self.runs, "r1", [{"command": "cat a.txt"}], "report")
        m = self.build()
        blob = json.dumps(self.records("raw"))
        self.assertNotIn(m["built_at"], blob)


class RealBenchmarkRuns(unittest.TestCase):
    """Validation against the four preserved runs, not synthetic fixtures."""

    @classmethod
    def setUpClass(cls):
        cls.runs = db.RUNS_DIR
        if not cls.runs.exists():
            raise unittest.SkipTest(f"{cls.runs} not present")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.manifest = db.build_corpus(
            Path(cls._tmp.name) / "out", runs_dir=cls.runs, domain_policy="abstract",
            ground_truth=db.ROOT / "agent-env" / "benchmarks" / "ground-truth.json",
            derived_answers="allow")
        cls.out = Path(cls._tmp.name) / "out"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def recs(self, cls_):
        return training.read_jsonl(self.out / f"{cls_}.jsonl")

    def test_every_run_produced_a_raw_record(self):
        self.assertEqual(self.manifest["files"]["raw.jsonl"]["count"],
                         len(self.manifest["runs_seen"]))

    def test_the_contaminated_run_is_rejected(self):
        rej = {r["source_run"]: r["reasons"] for r in self.manifest["rejections"]}
        name = next(n for n in self.manifest["runs_seen"] if "CONTAMINATED" in n)
        self.assertIn(name, rej)
        joined = " ".join(rej[name])
        self.assertIn("INVALID.md", joined)
        self.assertIn("ground-truth.json", joined)

    def test_the_contaminated_run_never_reaches_training_or_holdout(self):
        bad = next(n for n in self.manifest["runs_seen"] if "CONTAMINATED" in n)
        for cls_ in ("training", "holdout", "corrected"):
            self.assertNotIn(bad, {r.get("source_run") for r in self.recs(cls_)}, cls_)

    def test_metrics_came_from_the_streams_not_the_self_reports(self):
        raws = self.recs("raw")
        self.assertTrue(raws)
        for r in raws:
            caps = r["capability_metrics"]
            self.assertEqual(len(caps), 7)
            measured = [k for k, v in caps.items() if v["measured"]]
            self.assertTrue(measured, r["id"])
            for k in measured:
                self.assertIsInstance(caps[k]["score"], float)
                self.assertTrue(caps[k]["basis"])

    def test_model_visible_text_is_free_of_domain_terms(self):
        visible = json.dumps([{"p": r["prompt"], "t": r["trajectory"]}
                              for r in self.recs("training")], ensure_ascii=False).lower()
        for term in db.load_domain_terms():
            self.assertNotIn(term.lower(), visible, term)

    def test_no_residual_credential_in_any_class(self):
        for cls_ in db.CLASSES:
            blob = json.dumps(self.recs(cls_), ensure_ascii=False)
            self.assertIsNone(db.RESIDUAL_CREDENTIAL.search(blob), cls_)

    def test_credential_redaction_actually_fired_on_real_data(self):
        fired = {f for r in self.recs("raw") for f in r["redaction"]["patterns_fired"]}
        self.assertTrue(fired, "real runs reference credential paths; redaction should fire")

    def test_records_are_admissible_to_the_training_pipeline(self):
        caps = training.load_capabilities()
        for r in self.recs("training"):
            training.check_record(r, caps)

    def test_real_runs_rebuild_deterministically(self):
        with tempfile.TemporaryDirectory() as td:
            again = db.build_corpus(
                Path(td) / "out", runs_dir=self.runs, domain_policy="abstract",
                ground_truth=db.ROOT / "agent-env" / "benchmarks" / "ground-truth.json",
                derived_answers="allow")
        self.assertEqual(again["corpus_sha256"], self.manifest["corpus_sha256"])


if __name__ == "__main__":
    unittest.main()
