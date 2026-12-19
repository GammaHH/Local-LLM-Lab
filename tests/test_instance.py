"""Native, temporary infrastructure fixtures only. No model or dataset required."""
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from lab import config, environment, experiments, lock, runlog
from lab.__main__ import main


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "home"
        self.file = self.home / "instance.json"
        env = patch.dict(os.environ, LLMLAB_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        for key in ("LLMLAB_DATA_ROOT", "LLMLAB_ADAPTER_ROOT"):
            os.environ.pop(key, None)

    def cli(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(main(list(args)), code)
        return json.loads(out.getvalue()) if not code else out.getvalue()

    def change(self, **fields):
        doc = json.loads(self.file.read_bytes())
        self.file.write_text(json.dumps({**doc, **fields}), encoding="utf-8")


class Configuration(Local):
    def test_init_idempotent(self):
        current = config.initialize()
        self.assertEqual(uuid.UUID(current.instance_id).version, 4)
        before = self.file.read_bytes(), self.file.stat().st_mtime_ns
        self.assertEqual(config.initialize(), current)
        self.assertEqual(before, (self.file.read_bytes(), self.file.stat().st_mtime_ns))

    def test_documented_temporary_override_recovery(self):
        external = self.base / "temporary-data"
        original = config.initialize(overrides={"data": str(external)})
        self.assertTrue(external.is_dir())
        self.assertFalse((self.home / "data").exists())
        with self.assertRaises(ValueError):
            config.instance().require_storage()
        recovered = config.initialize()
        self.assertEqual(recovered.instance_id, original.instance_id)
        self.assertTrue(external.is_dir())
        self.assertTrue(recovered.roots["data"].is_dir())

    def test_invalid_config_never_overwritten(self):
        self.home.mkdir()
        for invalid in (b"{", b'{"a":0,"a":1}', b"[]", b"\xff", b"x" * 65537):
            self.file.write_bytes(invalid)
            with self.assertRaises(ValueError):
                config.initialize()
            self.assertEqual(self.file.read_bytes(), invalid)

    def test_contract(self):
        config.initialize()
        original = self.file.read_bytes()
        for bad in ({"schema_version": 2}, {"schema_version": True}, {"profile": "unsafe"},
                    {"instance_id": "not-uuid"}, {"instance_id": str(uuid.UUID(int=0))},
                    {"unknown": True}, {"roots": {"extra": "logs"}}):
            with self.subTest(bad=bad):
                self.file.write_bytes(original)
                self.change(**bad)
                with self.assertRaises(ValueError):
                    config.initialize()

    def test_precedence(self):
        config.initialize()
        self.change(roots={"data": "mine"})
        self.assertEqual(config.instance().roots["data"], self.home / "mine")
        os.environ["LLMLAB_DATA_ROOT"] = str(self.base / "env")
        os.environ["LLMLAB_ADAPTER_ROOT"] = str(self.base / "adapters")
        self.assertEqual(config.instance().roots["data"], self.base / "env")
        self.assertEqual(config.instance().roots["adapters"], self.base / "adapters")
        report = self.cli("--config", str(config.DEFAULT_CONFIG), "instance-info",
                          "--data-root", str(self.base / "cli"))
        self.assertEqual(Path(report["storage"]["data"]["path"]), self.base / "cli")
        self.assertEqual(config.instance(self.base / "other").home, self.base / "other")

    def test_invalid_override_and_repository(self):
        for key in ("LLMLAB_DATA_ROOT", "LLMLAB_HOME", "LLMLAB_ADAPTER_ROOT"):
            for value in ("", "relative", str(config.ROOT / "runs"), str(self.base / ".." / "x")):
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                    with self.assertRaises(ValueError):
                        config.initialize()
        self.assertFalse(self.home.exists())

    def test_collisions_and_traversal(self):
        config.initialize()
        for bad in ("logs", "logs/sub", "environment", "../private", "instance.json", ".", ""):
            self.change(roots={"models": bad})
            with self.assertRaises(ValueError):
                config.initialize()

    def test_interrupted_init_and_missing_storage(self):
        with patch("os.link", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            config.initialize()
        self.assertFalse(self.file.exists())
        current = config.initialize()
        current.roots["logs"].rmdir()
        with self.assertRaises(ValueError):
            current.require_storage()
        self.assertEqual(config.initialize(), current)

    def test_readonly_storage_fault(self):
        with patch.object(Path, "mkdir", side_effect=PermissionError):
            self.assertIn("BLOCKED", self.cli("instance-init", code=2))
        self.assertFalse(self.file.exists())

    def test_symlink(self):
        try:
            self.home.symlink_to(config.ROOT, target_is_directory=True)
        except OSError:
            self.skipTest("OS did not grant symbolic link creation")
        with self.assertRaises(ValueError):
            config.instance()

    def test_symlink_attribute_fault(self):
        original = Path.lstat

        def fake(path):
            if path == self.home:
                return os.stat_result((stat.S_IFLNK,) + (0,) * 9)
            return original(path)

        with patch.object(Path, "lstat", fake), self.assertRaises(ValueError):
            config.instance()

    def test_other_checkout_is_not_storage(self):
        checkout = self.base / "other"
        (checkout / ".git").mkdir(parents=True)
        with self.assertRaises(ValueError):
            config.initialize(checkout / "artifacts")

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_junction(self):
        import _winapi
        target = self.base / "target"
        target.mkdir()
        _winapi.CreateJunction(str(target), str(self.home))
        with self.assertRaises(ValueError):
            config.initialize()
        self.assertEqual(list(target.iterdir()), [])


class Discovery(Local):
    def test_network_and_relative_search_entries(self):
        with patch.dict(os.environ, PATH=os.pathsep.join([".", "//remote/share", str(self.base)])):
            self.assertEqual(config.local_search_path(), str(self.base))

    def test_real_cli_offline_fresh_home(self):
        for cmd in ("instance-info", "instance-init", "instance-init", "instance-info"):
            p = subprocess.run([sys.executable, "-B", "-m", "lab", cmd, "--public"],
                               cwd=config.ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["initialized"], self.file.exists())
            if cmd == "instance-init":
                self.assertTrue(self.file.is_file())
        self.assertEqual(list(config.instance().roots["manifests"].iterdir()), [])

    def test_offline_cpu_only(self):
        with (patch("socket.socket", side_effect=AssertionError),
              patch("subprocess.run", side_effect=FileNotFoundError),
              patch("shutil.which", return_value=None),
              patch.object(environment, "_hardware", return_value={"gpu": {"status": "UNVERIFIED"}})):
            report = self.cli("instance-info")
        self.assertFalse(self.home.exists())
        self.assertEqual(report["instance"], "UNINITIALIZED")
        self.assertEqual(report["git"]["state"], "unknown")
        self.assertEqual(report["tools"]["python"]["status"], "AVAILABLE")
        for name in environment.TOOLS:
            self.assertEqual(report["tools"][name]["status"], "UNAVAILABLE")

    def test_timeout_and_invalid_response(self):
        for failure in (subprocess.TimeoutExpired("git", 10), PermissionError()):
            with patch("subprocess.run", side_effect=failure):
                self.assertIsNone(self.cli("instance-info")["git"]["dirty"])
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"garbage")):
            self.assertEqual(runlog.git_state()["state"], "unknown")

    @patch("shutil.which", return_value="git")
    def test_status_failure_and_dirty(self, _which):
        for rc, output, state in ((1, b"", "unknown"), (0, b" M file\0", "dirty"), (0, b"", "clean")):
            with patch("subprocess.run", side_effect=[subprocess.CompletedProcess([], 0, b"a"*40+b"\n"),
                                                      subprocess.CompletedProcess([], rc, output)]):
                self.assertEqual(runlog.git_state()["state"], state)

    def test_private_and_public(self):
        self.cli("instance-info", "--save", code=2)
        self.cli("instance-init")
        current = config.instance()
        report = self.cli("instance-info", "--save")
        manifests = list(current.roots["manifests"].glob("*.json"))
        self.assertEqual(len(manifests), 1)
        self.assertEqual(report, json.loads(manifests[0].read_bytes()))
        secret = "synthetic-private-marker"
        report["tools"]["node"] = {"status": {"nested": secret}}
        report["hardware"]["gpu"]["status"] = secret
        report["tools"]["git"]["raw"] = {"path": secret}
        report["instance_id"] = current.instance_id
        public = json.dumps(environment.public_summary(report))
        for private in (secret, current.instance_id, self.base.name, "executable", "raw"):
            self.assertNotIn(private, public)
        self.assertTrue(self.cli("instance-info", "--public")["initialized"])

    def test_digest(self):
        a = config.initialize()
        b = config.initialize(self.base / "other")
        digest = environment.configuration_digest
        self.assertNotEqual(a.instance_id, b.instance_id)
        self.assertEqual(digest({"s": 0, "k": 2, "_path": "x"}, a), digest({"k": 2, "s": 0}, b))
        self.assertNotEqual(digest({"k": 1}, a), digest({"k": 2}, a))


class Logs(Local):
    @unittest.skipUnless(os.name == "nt" and shutil.which("pwsh.exe"), "PowerShell 7 on Windows")
    def test_powershell_wrapper_with_isolated_stub(self):
        scripts = self.base / "scripts"
        scripts.mkdir()
        wrapper = scripts / "run-m1-m2.ps1"
        shutil.copyfile(config.ROOT / "scripts" / wrapper.name, wrapper)
        # A stand-alone fake module in a temporary root, with no lab imports.
        (self.base / "lab.py").write_text("""
import json, sys
from pathlib import Path
target = Path.cwd() / "fresh [run] (資料)"
if sys.argv[1] == "m1":
    assert "--print-run-path" in sys.argv
    target.mkdir()
    (target / "attempts.jsonl").touch()
    print("progress")
    nonce = sys.argv[sys.argv.index("--invocation-id") + 1]
    print(json.dumps({"completed_run": str(target), "run_id": target.name, "invocation_id": nonce}))
elif sys.argv[1] == "m2":
    assert sys.argv[sys.argv.index("--from-run") + 1] == str(target)
    assert sys.argv[sys.argv.index("--k") + 1] == "5"
    Path("verified").touch()
elif sys.argv[1] not in ("check-env", "validate-tasks"):
    raise SystemExit(2)
""", encoding="utf-8")
        result = subprocess.run([shutil.which("pwsh.exe"), "-NoProfile", "-File", str(wrapper),
                                 "-Students", "stub"], cwd=self.base, capture_output=True, timeout=30,
                                env={**os.environ, "PYTHONPATH": str(self.base)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.base / "verified").is_file())

    def test_wrapper_path_is_from_this_completed_run(self):
        current = config.initialize()
        run = runlog.RunLog("m1", "dummy")
        with (patch("lab.__main__.load_tasks", return_value=[object()]),
              patch("lab.__main__.RunLock"),
              patch.object(experiments, "run_experiment") as execute):
            execute.return_value = (run, "COMPLETED")
            args = ("m1", "--student", "qwen", "--print-run-path")
            self.assertEqual(self.cli(*args)["completed_run"], str(run.dir))
            self.assertEqual(execute.call_args.kwargs["current"], current)
            execute.return_value = (run, "INFRA_ERROR")
            self.assertNotIn("completed_run", self.cli(*args, code=1))

    def test_log_collision_and_history(self):
        current = config.initialize()
        with patch.object(runlog, "run_identity", return_value="fixed"):
            log = runlog.RunLog("m1", "dummy")
            self.assertEqual(log.dir.parent, current.roots["experiments"])
            log.append({"event": 1})
            log.write_json("meta.json", {"test": True})
            with self.assertRaises(FileExistsError):
                runlog.RunLog("m1", "dummy")
            with self.assertRaises(FileExistsError):
                log.write_json("meta.json", {})
            self.assertEqual(runlog.load_attempts(log.dir), [{"event": 1}])

    def test_log_traversal_and_no_fallback(self):
        with self.assertRaises(ValueError):
            runlog.RunLog("m1", "dummy")
        config.initialize()
        with self.assertRaises(ValueError):
            runlog.RunLog("m1", "../outside")
        with self.assertRaises(ValueError):
            runlog.RunLog("m1", "dummy").write_json("../outside.json", {})

    def test_experiment_metadata_no_tasks(self):
        cfg = config.load_config()
        current = config.initialize()
        with (patch.object(experiments, "make_client") as factory,
              patch.object(experiments, "collect_env", return_value=runlog.base_env()),
              contextlib.redirect_stdout(io.StringIO())):
            run, _ = experiments.run_experiment(cfg, "qwen", [], 1, "docker", "fixture", current=current)
            factory.return_value.chat.assert_not_called()
        meta = json.loads((run.dir / "meta.json").read_bytes())
        self.assertEqual(meta["instance_id"], current.instance_id)
        self.assertEqual(meta["configuration_sha256"], environment.configuration_digest(cfg, current))
        self.assertTrue((run.dir / "report.md").is_file())


class Locking(Local):
    def test_two_module_copies_share_default_lock(self):
        # Use the real OS lock with an isolated user profile and two source roots.
        profile = self.base / "user"
        profile.mkdir()
        for name in ("first", "second"):
            folder = self.base / name / "lab"
            folder.mkdir(parents=True)
            for source in ("__init__.py", "lock.py", "config.py"):
                shutil.copyfile(config.ROOT / "lab" / source, folder / source)
        code = ("import sys,subprocess,os; from lab.lock import RunLock; "
                "held=RunLock(); held.__enter__(); "
                "os.environ['LLMLAB_HOME']=sys.argv[2]; "
                "p=subprocess.run([sys.executable,'-B','-c',"
                "'from lab.lock import RunLock; RunLock().__enter__()'],cwd=sys.argv[1],timeout=10); "
                "sys.exit(p.returncode)")
        p = subprocess.run([sys.executable, "-B", "-c", code, str(self.base / "second"),
                            str(self.base / "other")], cwd=self.base / "first",
                           env={**os.environ, "HOME": str(profile), "USERPROFILE": str(profile)},
                           capture_output=True, text=True, timeout=20)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("lock held or unavailable", p.stderr)
        self.assertEqual(len(list(profile.rglob("model.run.lock"))), 1)

    def test_namespace(self):
        initial = lock.resource_lock()
        with patch.dict(os.environ, LLMLAB_HOME=str(self.base / "other")):
            self.assertEqual(initial, lock.resource_lock())
        self.assertFalse(config.overlaps(initial, config.ROOT))

    def child(self, crash=False):
        code = ("from lab.lock import RunLock; import os,sys; "
                "held=RunLock(sys.argv[1]); held.__enter__(); print('acquired',flush=True); "
                + ("os._exit(17)" if crash else "held.__exit__()"))
        return subprocess.run([sys.executable, "-B", "-c", code, str(self.base / "shared.lock")],
                              cwd=config.ROOT, capture_output=True, text=True, timeout=15,
                              env={**os.environ, "LLMLAB_HOME": str(self.base / "different")})

    def test_real_process_exclusion_and_crash(self):
        with lock.RunLock(self.base / "shared.lock"):
            blocked = self.child()
            self.assertIn("lock held or unavailable", blocked.stderr)
            self.assertNotEqual(blocked.returncode, 0)
        crashed = self.child(crash=True)
        self.assertEqual(crashed.returncode, 17, crashed.stderr)
        self.assertIn("acquired", crashed.stdout)
        self.assertEqual(self.child().returncode, 0)

    def test_legacy_mismatch(self):
        with lock.RunLock(self.base / "runs/run.lock"):
            self.assertEqual(self.child().returncode, 0)

    def test_unavailable_lock(self):
        with self.assertRaises(SystemExit), lock.RunLock(self.base):
            self.fail("entered with invalid lock")
