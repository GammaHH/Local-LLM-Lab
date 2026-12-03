"""Tests for the training-pipeline guards in lab.training.

These test the refusals, not the happy path. The happy path of a dataset
builder is easy and uninteresting; the reason this module exists is to refuse
an unverified record, refuse a moved eval set, and catch a leak, so that is
what is asserted here.

lab.training resolves DATASETS_DIR and ADAPTERS_DIR at import time from ROOT,
so each test redirects them at the module level into a temporary directory.
Without that the suite would write into the real datasets/ tree.
"""

import json
import tempfile
import unittest
from pathlib import Path

from lab import training


def rec(rid, cap="deterministic_tool_selection", prompt=None, verified=True, checks=("replayed",)):
    r = {
        "id": rid,
        "capability": cap,
        "prompt": prompt if prompt is not None else f"prompt for {rid}",
        "trajectory": [{"role": "assistant", "tool": "read", "args": {"path": "a.txt"}}],
        "answer": f"reference answer {rid}",
        "verified": verified,
    }
    if checks:
        r["verification"] = {"checks": list(checks), "by": "test", "at": "2026-12-03T00:00:00+00:00"}
    return r


class TrainingTempDirs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._saved = (training.DATASETS_DIR, training.ADAPTERS_DIR, training.REGISTRY)
        training.DATASETS_DIR = base / "datasets"
        training.ADAPTERS_DIR = base / "adapters"
        training.REGISTRY = training.ADAPTERS_DIR / "registry.json"
        self.base = base

    def tearDown(self):
        training.DATASETS_DIR, training.ADAPTERS_DIR, training.REGISTRY = self._saved
        self._tmp.cleanup()

    def source(self, records, name="src.jsonl"):
        p = self.base / name
        training.write_jsonl(p, records)
        return str(p)


class RecordAdmission(TrainingTempDirs):
    def test_unverified_record_is_rejected(self):
        with self.assertRaises(training.RecordRejected) as cm:
            training.check_record(rec("a", verified=False), {})
        self.assertIn("unverified trajectories are not admitted", str(cm.exception))

    def test_verification_evidence_is_required(self):
        with self.assertRaises(training.RecordRejected) as cm:
            training.check_record(rec("a", checks=()), {})
        self.assertIn("verification.checks is missing", str(cm.exception))

    def test_all_faults_reported_in_one_pass(self):
        bad = {"id": "a", "capability": "", "prompt": "", "trajectory": "not-a-list",
               "verified": False}
        with self.assertRaises(training.RecordRejected) as cm:
            training.check_record(bad, {})
        msg = str(cm.exception)
        for expected in ("capability", "prompt", "trajectory must be a list", "verified"):
            self.assertIn(expected, msg)

    def test_capability_outside_the_spec_is_rejected(self):
        spec = {"deterministic_tool_selection": {}}
        with self.assertRaises(training.RecordRejected):
            training.check_record(rec("a", cap="slimefun_internals"), spec)

    def test_record_hash_ignores_verification_bookkeeping(self):
        a = rec("a")
        b = rec("a", checks=("replayed", "re-verified later"))
        self.assertEqual(training.record_hash(a), training.record_hash(b))

    def test_record_hash_changes_with_content(self):
        self.assertNotEqual(training.record_hash(rec("a")),
                            training.record_hash(rec("a", prompt="different")))


class AnswerContainment(TrainingTempDirs):
    def test_reference_answers_are_stripped_from_the_model_visible_view(self):
        view = training.eval_prompts_only([rec("a"), rec("b")])
        for r in view:
            for fld in training.ANSWER_FIELDS:
                self.assertNotIn(fld, r)
        self.assertEqual([r["id"] for r in view], ["a", "b"])
        self.assertIn("prompt", view[0])

    def test_original_records_are_not_mutated(self):
        src = [rec("a")]
        training.eval_prompts_only(src)
        self.assertIn("answer", src[0])


class EvalFreezing(TrainingTempDirs):
    def records(self, n=10):
        return [rec(f"r{i:02d}") for i in range(n)]

    def test_frozen_eval_set_survives_added_training_data(self):
        src = self.source(self.records(10))
        first = training.build_dataset("ds", [src], eval_pct=20)
        self.assertTrue(first.frozen_created)
        frozen = json.loads(training.frozen_eval_path("ds").read_text(encoding="utf-8"))
        held_out = sorted(frozen["eval_ids"])
        self.assertEqual(len(held_out), 2)

        bigger = self.source(self.records(10) + [rec(f"new{i}") for i in range(10)], "src2.jsonl")
        second = training.build_dataset("ds", [bigger], eval_pct=20)
        self.assertFalse(second.frozen_created)
        ev = training.read_jsonl(second.dir / "eval.jsonl")
        self.assertEqual(sorted(r["id"] for r in ev), held_out)
        self.assertEqual(second.eval_count, 2)
        self.assertEqual(second.train_count, 18)

    def test_missing_frozen_record_blocks_the_build(self):
        src = self.source(self.records(10))
        training.build_dataset("ds", [src])
        frozen = json.loads(training.frozen_eval_path("ds").read_text(encoding="utf-8"))
        dropped = frozen["eval_ids"][0]
        kept = [r for r in self.records(10) if r["id"] != dropped]
        src2 = self.source(kept, "src2.jsonl")
        with self.assertRaises(training.RecordRejected) as cm:
            training.build_dataset("ds", [src2])
        self.assertIn("frozen eval records are absent", str(cm.exception))
        self.assertIn(dropped, str(cm.exception))

    def test_edited_frozen_record_blocks_the_build(self):
        src = self.source(self.records(10))
        training.build_dataset("ds", [src])
        frozen = json.loads(training.frozen_eval_path("ds").read_text(encoding="utf-8"))
        target = frozen["eval_ids"][0]
        edited = [rec(r["id"], prompt="rewritten" if r["id"] == target else None)
                  for r in self.records(10)]
        src2 = self.source(edited, "src2.jsonl")
        with self.assertRaises(training.RecordRejected) as cm:
            training.build_dataset("ds", [src2])
        self.assertIn("changed content", str(cm.exception))

    def test_selection_is_deterministic(self):
        caps = {"deterministic_tool_selection": {}}
        a = training.choose_eval_ids(self.records(10), 20, caps)
        b = training.choose_eval_ids(list(reversed(self.records(10))), 20, caps)
        self.assertEqual(a, b)

    def test_every_capability_appears_in_the_eval_set(self):
        recs = ([rec(f"x{i}", cap="deterministic_tool_selection") for i in range(9)]
                + [rec("y0", cap="limitation_reporting")])
        ids = training.choose_eval_ids(recs, 20, {})
        caps = {r["capability"] for r in recs if r["id"] in ids}
        self.assertEqual(caps, {"deterministic_tool_selection", "limitation_reporting"})


class TrainEvalIsolation(TrainingTempDirs):
    def test_duplicate_prompt_under_a_new_id_is_caught_as_a_leak(self):
        recs = [rec(f"r{i}") for i in range(10)]
        src = self.source(recs)
        first = training.build_dataset("ds", [src])
        self.assertEqual(first.verdict, "PASS")
        frozen = json.loads(training.frozen_eval_path("ds").read_text(encoding="utf-8"))
        leaked_prompt = next(r["prompt"] for r in recs if r["id"] == frozen["eval_ids"][0])

        # same text, different id, and different case and spacing
        sneak = rec("sneaky", prompt="  " + leaked_prompt.upper() + "\n")
        src2 = self.source(recs + [sneak], "src2.jsonl")
        result = training.build_dataset("ds", [src2])
        self.assertEqual(result.verdict, "FAIL")
        self.assertEqual(result.leaks[0]["train_id"], "sneaky")
        self.assertFalse(result.dir.exists(), "a leaking dataset must not be written")

    def test_duplicate_ids_across_sources_are_rejected_not_merged(self):
        a = self.source([rec("dup"), rec("other")], "a.jsonl")
        b = self.source([rec("dup", prompt="different text")], "b.jsonl")
        r = training.build_dataset("ds", [a, b])
        self.assertTrue(any("duplicate id" in x for x in r.rejected))
        self.assertEqual(r.train_count + r.eval_count, 2)

    def test_empty_source_refuses_to_build(self):
        src = self.source([rec("a", verified=False)])
        with self.assertRaises(training.RecordRejected) as cm:
            training.build_dataset("ds", [src])
        self.assertIn("refusing to build an empty dataset", str(cm.exception))


class DatasetVerification(TrainingTempDirs):
    def test_verify_passes_on_an_untouched_dataset(self):
        src = self.source([rec(f"r{i}") for i in range(10)])
        r = training.build_dataset("ds", [src])
        v = training.verify_dataset("ds", r.version)
        self.assertEqual(v["verdict"], "PASS", v)
        self.assertEqual(v["problems"], [])

    def test_verify_detects_an_edited_train_file(self):
        src = self.source([rec(f"r{i}") for i in range(10)])
        r = training.build_dataset("ds", [src])
        with open(r.dir / "train.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec("smuggled")) + "\n")
        v = training.verify_dataset("ds", r.version)
        self.assertEqual(v["verdict"], "FAIL")
        self.assertTrue(any("train.jsonl" in p for p in v["problems"]))

    def test_verify_detects_an_edited_eval_file(self):
        src = self.source([rec(f"r{i}") for i in range(10)])
        r = training.build_dataset("ds", [src])
        ev = training.read_jsonl(r.dir / "eval.jsonl")
        ev[0]["prompt"] = "tampered"
        training.write_jsonl(r.dir / "eval.jsonl", ev)
        v = training.verify_dataset("ds", r.version)
        self.assertEqual(v["verdict"], "FAIL")

    def test_verify_reports_blocked_when_the_manifest_is_absent(self):
        v = training.verify_dataset("nope", 1)
        self.assertEqual(v["verdict"], "BLOCKED")
        self.assertIn("BLOCKED:", v["detail"])

    def test_versions_increment_and_do_not_overwrite(self):
        src = self.source([rec(f"r{i}") for i in range(10)])
        a = training.build_dataset("ds", [src])
        b = training.build_dataset("ds", [src])
        self.assertEqual((a.version, b.version), (1, 2))
        self.assertTrue((a.dir / "manifest.json").exists())
        self.assertTrue((b.dir / "manifest.json").exists())


class LossTracking(TrainingTempDirs):
    def test_summary_reports_trend_and_passes(self):
        log = training.TrainLog(self.base / "run", provenance={"note": "test"})
        for i, loss in enumerate([2.0, 1.8, 1.5, 1.2, 1.0, 0.9]):
            log.step(i, loss)
        s = log.summarise()
        self.assertEqual(s["steps"], 6)
        self.assertEqual(s["trend"], "down")
        self.assertEqual(s["verdict"], "PASS")
        self.assertAlmostEqual(s["min_loss"], 0.9)
        self.assertTrue((self.base / "run" / "provenance.json").exists())

    def test_a_diverged_run_fails_even_though_nothing_raised(self):
        log = training.TrainLog(self.base / "run2")
        log.step(0, 2.0)
        log.step(1, float("nan"))
        s = log.summarise()
        self.assertEqual(s["non_finite"], 1)
        self.assertEqual(s["verdict"], "FAIL")

    def test_empty_log_summarises_without_raising(self):
        self.assertEqual(training.TrainLog(self.base / "run3").summarise()["steps"], 0)


class GpuMonitoring(TrainingTempDirs):
    def test_an_unreachable_nvidia_smi_is_blocked_not_zero(self):
        saved = training.nvidia_smi_sample
        training.nvidia_smi_sample = lambda wsl_distro=None: None
        try:
            r = training.gpu_watch(self.base / "gpu.jsonl", seconds=0, interval=1)
        finally:
            training.nvidia_smi_sample = saved
        self.assertEqual(r["verdict"], "BLOCKED")
        self.assertIn("BLOCKED: nvidia-smi", r["detail"])
        self.assertEqual(r["samples"], 0)

    def test_a_decimal_temperature_does_not_discard_the_sample(self):
        """Driver 621.24 returns temperature.gpu as "34.13" even with nounits.

        The first version used int() directly, so every real sample raised
        ValueError and gpu_watch reported BLOCKED against a working GPU. The
        unit fixture had passed because it supplied integers.
        """
        class R:
            returncode = 0
            stdout = "2400, 16311, 0, 34.13\n"
            stderr = ""
        saved = training.subprocess.run
        training.subprocess.run = lambda *a, **k: R()
        try:
            s = training.nvidia_smi_sample()
        finally:
            training.subprocess.run = saved
        self.assertIsNotNone(s)
        self.assertEqual((s["vram_used_MiB"], s["vram_total_MiB"]), (2400, 16311))
        self.assertEqual(s["temp_C"], 34)

    def test_an_unreadable_field_is_none_not_a_discarded_sample(self):
        class R:
            returncode = 0
            stdout = "2400, 16311, [N/A], [N/A]\n"
            stderr = ""
        saved = training.subprocess.run
        training.subprocess.run = lambda *a, **k: R()
        try:
            s = training.nvidia_smi_sample()
        finally:
            training.subprocess.run = saved
        self.assertEqual(s["vram_used_MiB"], 2400)
        self.assertIsNone(s["gpu_util_pct"])

    def test_peak_is_reported_not_the_average(self):
        seq = iter([
            {"at": "t0", "vram_used_MiB": 1000, "vram_total_MiB": 16284, "gpu_util_pct": 10, "temp_C": 40},
            {"at": "t1", "vram_used_MiB": 9000, "vram_total_MiB": 16284, "gpu_util_pct": 99, "temp_C": 71},
        ])
        saved = training.nvidia_smi_sample
        training.nvidia_smi_sample = lambda wsl_distro=None: next(seq, None)
        try:
            r = training.gpu_watch(self.base / "gpu2.jsonl", seconds=0, interval=0)
        finally:
            training.nvidia_smi_sample = saved
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["peak_vram_used_MiB"], 1000)


class RegressionGate(unittest.TestCase):
    def test_a_single_capability_drop_fails_despite_a_better_mean(self):
        base = {"a": 0.5, "b": 0.5, "c": 0.5}
        cand = {"a": 0.9, "b": 0.9, "c": 0.2}
        g = training.regression_gate(cand, base)
        self.assertEqual(g["verdict"], "FAIL")
        self.assertEqual([r["capability"] for r in g["regressions"]], ["c"])
        self.assertEqual(sum(cand.values()) > sum(base.values()), True)

    def test_tolerance_absorbs_noise(self):
        g = training.regression_gate({"a": 0.49}, {"a": 0.50}, tolerance=0.02)
        self.assertEqual(g["verdict"], "PASS")
        self.assertEqual(g["regressions"], [])

    def test_a_missing_baseline_is_partial_not_pass(self):
        g = training.regression_gate({"a": 0.9, "b": 0.9}, {"a": 0.5})
        self.assertEqual(g["verdict"], "PARTIAL")
        self.assertEqual(g["unmeasured"], ["b"])

    def test_a_required_capability_never_measured_is_partial(self):
        g = training.regression_gate({"a": 0.9}, {"a": 0.5}, required=["limitation_reporting"])
        self.assertEqual(g["verdict"], "PARTIAL")
        self.assertIn("limitation_reporting", g["unmeasured"])


class AdapterRegistry(TrainingTempDirs):
    def register(self, rid, **kw):
        kw.setdefault("base_model", "Qwen/Qwen3.5-9B")
        kw.setdefault("dataset", "ds")
        kw.setdefault("dataset_version", 1)
        kw.setdefault("dataset_sha256", "abc123")
        return training.register_adapter(rid, **kw)

    def test_a_reused_adapter_id_is_refused(self):
        self.register("v1")
        with self.assertRaises(training.RecordRejected) as cm:
            self.register("v1")
        self.assertIn("never reuse one", str(cm.exception))

    def test_a_good_score_does_not_activate_on_its_own(self):
        self.register("v1")
        training.record_eval("v1", {"a": 0.8})
        self.assertIsNone(training.registry_status()["active"])

    def test_a_regressing_adapter_is_rejected_and_cannot_activate_unforced(self):
        self.register("v1")
        training.record_eval("v1", {"a": 0.8})
        training.activate("v1")
        self.register("v2")
        e = training.record_eval("v2", {"a": 0.4})
        self.assertEqual(e["eval"]["gate"]["verdict"], "FAIL")
        self.assertEqual(e["status"], "rejected")
        with self.assertRaises(training.RecordRejected):
            training.activate("v2")
        self.assertEqual(training.registry_status()["active"], "v1")

    def test_forcing_activation_is_allowed_but_recorded(self):
        self.register("v1")
        training.record_eval("v1", {"a": 0.8})
        training.activate("v1")
        self.register("v2")
        training.record_eval("v2", {"a": 0.4})
        training.activate("v2", force=True)
        reg = json.loads(training.REGISTRY.read_text(encoding="utf-8"))
        v2 = next(a for a in reg["adapters"] if a["id"] == "v2")
        self.assertTrue(any(h.get("forced") for h in v2["history"]))

    def test_rollback_restores_the_previous_adapter_and_deletes_nothing(self):
        self.register("v1")
        training.record_eval("v1", {"a": 0.8})
        training.activate("v1")
        self.register("v2")
        training.record_eval("v2", {"a": 0.9})
        training.activate("v2")
        r = training.rollback("v1")
        self.assertEqual((r["active"], r["previous_active"]), ("v1", "v2"))
        status = training.registry_status()
        self.assertEqual(status["active"], "v1")
        self.assertEqual(status["count"], 2, "a rolled-back adapter stays in the registry")
        ids = {a["id"]: a["status"] for a in status["adapters"]}
        self.assertEqual(ids["v2"], "rolled-back")

    def test_rollback_with_nothing_to_fall_back_to_clears_active(self):
        self.register("v1")
        training.record_eval("v1", {"a": 0.8})
        training.activate("v1")
        r = training.rollback()
        self.assertIsNone(r["active"])
        self.assertIn("base model only", r["note"])

    def test_eval_against_an_unknown_adapter_is_refused(self):
        with self.assertRaises(training.RecordRejected):
            training.record_eval("ghost", {"a": 1.0})


class CapabilitySpec(unittest.TestCase):
    def test_the_shipped_spec_loads_and_covers_the_target_capabilities(self):
        caps = training.load_capabilities()
        self.assertEqual(len(caps), 7)
        for required in ("deterministic_tool_selection", "evidence_based_verification",
                         "bounded_exploration", "blocked_evidence_handling",
                         "tool_failure_recovery", "call_efficiency",
                         "limitation_reporting"):
            self.assertIn(required, caps)

    def test_every_capability_names_a_metric_and_a_counter_signal(self):
        for cid, c in training.load_capabilities().items():
            self.assertTrue(c.get("metric"), cid)
            self.assertTrue(c.get("counter_signal"), cid)


if __name__ == "__main__":
    unittest.main()
