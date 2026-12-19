"""Synthetic provenance controls. No model, real task, or dataset is accessed."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import config, experiments, runlog, tasks
from lab.__main__ import main

INVOCATION = "a" * 32
DIGEST = "b" * 64


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="handoff (資料) ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, LLMLAB_HOME=str(self.root / "instance"))
        env.start()
        self.addCleanup(env.stop)
        for key in ("LLMLAB_DATA_ROOT", "LLMLAB_ADAPTER_ROOT"):
            os.environ.pop(key, None)
        self.current = config.initialize()
        self.cfg = config.load_config()
        self.model = self.cfg["students"]["qwen"]["model"]
        (self.root / "synthetic.cjs").write_text("// fixture\n")
        self.task = tasks.Task("fixture", self.root, {
            "test_file": "synthetic.cjs", "skill_id": "fixture", "difficulty": "fixture",
            "instruction": "synthetic prompt", "split": "train", "contract": {"exports": ["fixture"]},
        })
        for name, value in (("load_tasks", [self.task]), ("load_config", self.cfg)):
            patcher = patch("lab.__main__." + name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        lock = patch("lab.__main__.RunLock")
        lock.start()
        self.addCleanup(lock.stop)
        factory = patch.object(experiments, "make_client")
        self.factory = factory.start()
        self.addCleanup(factory.stop)
        self.client = self.factory.return_value
        self.client.version.return_value = "stub"
        self.client.model_digest.return_value = DIGEST
        self.client.show.return_value = {}
        self.client.chat.return_value = dict(content="fixture", thinking="", done_reason="stop",
                                             metrics=dict(wall_s=1, eval_count=1, prompt_eval_count=1))
        with (patch.object(experiments, "docker_image_id", return_value="stub"),
              patch.object(experiments, "score_reply", return_value=(None, {"status": "PASS"}, None))):
            rc, output = self.cli("m1", "--student", "qwen", "--k", "3", "--invocation-id",
                                  INVOCATION, "--print-run-path")
        self.assertEqual(rc, 0, output)
        self.receipt = json.loads(output.splitlines()[-1])
        self.source = Path(self.receipt["completed_run"])
        self.logs = self.source.parent
        self.baseline = self.snapshot()
        self.factory.reset_mock()

    def cli(self, *args):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            rc = main(list(args))
        return rc, stream.getvalue()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.source.iterdir()}

    def update(self, file, obj):
        (self.source / file).write_text(json.dumps(obj) + "\n", encoding="utf-8")

    def rebind(self):
        receipt = json.loads((self.source / "completion.json").read_bytes())
        receipt["sha256"] = {f: runlog._digest((self.source / f).read_bytes()) for f in runlog.M1_ARTIFACTS}
        self.update("completion.json", receipt)

    def patch_file(self, file, **fields):
        self.update(file, {**json.loads((self.source / file).read_bytes()), **fields})
        self.rebind()

    def replay(self, paired=True, nonce=INVOCATION, run_id=None, k="3"):
        options = ("--source-invocation", nonce, "--source-run-id", run_id or self.source.name) if paired else ()
        return self.cli("m2", "--student", "qwen", "--k", k, "--from-run", str(self.source), *options)

    def reject(self, reason, *, metadata_calls=0, **kwargs):
        before, dirs = self.snapshot(), list(self.logs.iterdir())
        rc, output = self.replay(**kwargs)
        self.assertEqual(rc, 3)
        self.assertIn("M1_SOURCE_REJECTED: " + reason, output)
        self.assertNotIn(str(self.root), output)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.logs.iterdir()), dirs)
        self.assertEqual(self.factory.call_count, metadata_calls)
        self.assertEqual(self.client.model_digest.call_count, metadata_calls)
        self.client.chat.assert_not_called()
        self.client.unload.assert_not_called()

    def test_nc01_and_nc17_completed_and_historical(self):
        for paired in (True, False):
            rc, output = self.replay(paired)
            self.assertEqual(rc, 0, output)
        self.assertEqual(self.snapshot(), self.baseline)
        self.client.chat.assert_not_called()
        self.assertEqual(self.client.model_digest.call_count, 2)
        modes = set()
        for folder in self.logs.iterdir():
            if folder == self.source:
                continue
            meta = json.loads((folder / "meta.json").read_bytes())
            modes.add(meta["m1_source"]["mode"])
            self.assertEqual(meta["m1_source"]["run_id"], self.source.name)
            self.assertEqual(len(runlog.load_attempts(folder)), 3)
        self.assertEqual(modes, {"paired", "historical"})

    def test_nc02_history_as_current(self):
        self.reject("invocation_mismatch", nonce="c" * 32)

    def test_nc03_incomplete(self):
        self.patch_file("summary.json", status="INCOMPLETE")
        self.reject("source_identity_or_status")

    def test_nc05_wrong_receipt_id(self):
        self.reject("invocation_mismatch", run_id="other")

    def test_nc06_nc07_nc08_identity_and_settings(self):
        for fields in ({"instance_id": "other"}, {"student": "other"}, {"model": "other"},
                       {"configuration_sha256": "other"}, {"config": {}}, {"model_digest": "unverified"}):
            with self.subTest(fields=fields):
                for name, data in self.baseline.items():
                    (self.source / name).write_bytes(data)
                self.patch_file("meta.json", **fields)
                self.reject("incompatible_source")

    def test_nc08_installed_digest_changed(self):
        self.client.model_digest.return_value = "c" * 64
        with patch.object(experiments, "docker_image_id", return_value="stub"):
            self.reject("model_digest_changed", metadata_calls=1)

    def test_nc09_nc10_task_and_k(self):
        self.reject("incompatible_tasks_or_k", k="2")
        self.patch_file("meta.json", tasks=["other"])
        self.reject("incompatible_tasks_or_k")

    def test_nc11_nc12_coverage(self):
        data = self.baseline["attempts.jsonl"].splitlines(keepends=True)
        for rows, reason in ((data[:1], "attempt_count"), (data[1:], "attempt_count"),
                             (data + data[:1], "attempt_count"),
                             (data[:2] + data[:1], "unexpected_attempt")):
            with self.subTest(expected=reason):
                (self.source / "attempts.jsonl").write_bytes(b"".join(rows))
                self.rebind()
                self.reject(reason)

    def test_nc13_integrity_and_jsonl(self):
        (self.source / "attempts.jsonl").write_bytes(b"{")
        self.reject("artifact_integrity")
        self.rebind()
        self.reject("attempt_format")
        (self.source / "attempts.jsonl").write_bytes(b"{\n")
        self.rebind()
        self.reject("unverifiable_source")

    def test_nc14_wrong_meta_path(self):
        self.patch_file("meta.json", run_id="other")
        self.reject("source_identity_or_status")

    def test_nc15_partial_completion_artifacts(self):
        (self.source / "completion.json").write_bytes(b"{")
        self.reject("unverifiable_source")
        (self.source / "completion.json").unlink()
        self.reject("unverifiable_source")


@unittest.skipUnless(os.name == "nt" and shutil.which("pwsh.exe"), "native PowerShell 7")
class Wrapper(unittest.TestCase):
    def test_nc02_nc04_nc05_no_m2_process(self):
        for mode in ("old_nonce", "failed", "wrong_id"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                root = Path(td).resolve()
                (root / "scripts").mkdir()
                script = root / "scripts/run-m1-m2.ps1"
                shutil.copyfile(config.ROOT / "scripts" / script.name, script)
                (root / "lab.py").write_text("""
import json, os, sys
from pathlib import Path
p = Path.cwd() / 'old successful (資料)'
if sys.argv[1] == 'm1':
    nonce = sys.argv[sys.argv.index('--invocation-id') + 1]
    mode = os.environ['LLI_STUB_MODE']
    print(json.dumps(dict(completed_run=str(p), run_id='wrong' if mode == 'wrong_id' else p.name,
                          invocation_id='a'*32 if mode == 'old_nonce' else nonce)))
    if mode == 'failed':
        sys.exit(17)
if sys.argv[1] == 'm2':
    Path('m2-called').touch()
""", encoding="utf-8")
                historical = root / "old successful (資料)"
                historical.mkdir()
                (historical / "attempts.jsonl").write_bytes(b"synthetic\n")
                result = subprocess.run([shutil.which("pwsh.exe"), "-NoProfile", "-File", str(script),
                                         "-Students", "stub"], cwd=root, capture_output=True, timeout=30,
                                        env={**os.environ, "PYTHONPATH": str(root), "LLI_STUB_MODE": mode})
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((root / "m2-called").exists())
                self.assertEqual((historical / "attempts.jsonl").read_bytes(), b"synthetic\n")


class Porcelain(unittest.TestCase):
    def test_status_grammar(self):
        valid = ["?? 中文 (a)\n.json\0".encode(), b"R  dst\0source\0", b"UU a\0", b"AM a\0"]
        invalid = [b"garbage", b"garbage\0", b"M  \0", b"R  dst\0", b"?? a\0\0", b"ZX a\0"]
        for value in valid:
            self.assertIs(runlog.porcelain_dirty(value), True)
        for value in invalid:
            self.assertIsNone(runlog.porcelain_dirty(value))

    def test_native_unusual_filename(self):
        git = shutil.which("git.exe" if os.name == "nt" else "git")
        if not git:
            self.skipTest("Git not installed")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            def command(*args):
                # Preserve empty Git config values after Windows test env restoration.
                result = subprocess.run([git, *args], cwd=root, capture_output=True, timeout=10,
                                        env=dict(os.environ))
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            command("init")
            (root / "origin (資料).txt").write_bytes(b"fixture")
            status = command("status", "--porcelain=v1", "-z")
            self.assertIn("origin (資料).txt".encode(), status)
            self.assertIs(runlog.porcelain_dirty(status), True)
