"""Command line entry point: python -m lab <command> ..."""

import argparse
import json
import shutil
import subprocess
import sys

from .config import load_config, student_config
from .evaluator import FAIL, PASS, TIMEOUT, evaluate
from .lock import RunLock
from .ollama_client import OllamaClient, OllamaError
from .runlog import load_attempts
from .sandbox import SANDBOX_ERROR, docker_image_id, run_tests
from .tasks import load_tasks


def cmd_check_env(cfg, args):
    report, ok = {}, True
    report["python"] = sys.version.split()[0]
    report["git"] = shutil.which("git") is not None
    docker = shutil.which("docker")
    report["docker_cli"] = docker is not None
    if docker:
        r = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                           capture_output=True, text=True, timeout=30)
        report["docker_server"] = r.stdout.strip() if r.returncode == 0 else None
        report["sandbox_image_id"] = docker_image_id(cfg["sandbox"]["image"])
    if not report.get("docker_server"):
        ok = False
        report["docker_hint"] = "Start Docker Desktop (WSL2 backend)."
    elif not report.get("sandbox_image_id"):
        ok = False
        report["docker_hint"] = f"Run once: docker pull {cfg['sandbox']['image']}"
    client = OllamaClient(cfg["ollama_url"])
    try:
        report["ollama_version"] = client.version()
        models = {}
        for name, s in cfg["students"].items():
            models[name] = {"model": s["model"], "digest": client.model_digest(s["model"])}
            if models[name]["digest"] is None:
                ok = False
        report["students"] = models
    except OllamaError as e:
        ok = False
        report["ollama_error"] = str(e)
    report["ready"] = ok
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def cmd_validate_tasks(cfg, args):
    """Reference must PASS and every mutant must FAIL/TIMEOUT. Human-written code
    only, so local mode is acceptable here (flagged in the output)."""
    mode = args.sandbox or cfg["sandbox"]["mode"]
    tasks = load_tasks(args.split, args.task)
    all_ok = True
    for task in tasks:
        expected = task.expected_tests()
        ref = (task.dir / task.data["reference"]).read_text(encoding="utf-8")
        sbx = run_tests(task.dir, task.test_file, ref, cfg["sandbox"], mode=mode, solution_name=task.solution_name)
        if sbx.status == SANDBOX_ERROR:
            print(f"{task.task_id}: SANDBOX_ERROR {sbx.stderr.strip()[:300]}")
            return 2
        v = evaluate(sbx, expected)
        ref_ok = v["status"] == PASS
        print(f"{task.task_id}: reference {v['status']} ({v.get('pass')}/{v.get('tests')} tests, mode={sbx.mode})")
        task_ok = ref_ok
        for m in task.data.get("mutants", []):
            code = (task.dir / m["file"]).read_text(encoding="utf-8")
            sm = run_tests(task.dir, task.test_file, code, cfg["sandbox"], mode=mode, solution_name=task.solution_name)
            vm = evaluate(sm, expected)
            killed = vm["status"] in (FAIL, TIMEOUT)
            task_ok &= killed
            caught = ", ".join(f["name"] for f in vm.get("failed_tests", [])[:3])
            print(f"  mutant {m['file']}: {vm['status']} -> {'killed' if killed else 'SURVIVED'}"
                  + (f" [{caught}]" if caught else ""))
        print(f"  => {'VALID' if task_ok else 'INVALID'}")
        all_ok &= task_ok
    return 0 if all_ok else 1


def _run(cfg, args, kind, levels):
    student_config(cfg, args.student)
    mode = cfg["sandbox"]["mode"]
    if args.allow_unsandboxed:
        mode = "local"
        print("WARNING: running model-generated code WITHOUT a sandbox (local-unsandboxed). "
              "Results are marked as such.", flush=True)
    elif mode != "docker":
        raise SystemExit("model-generated code requires the docker sandbox; pass --allow-unsandboxed to override")
    tasks = load_tasks(args.split, args.task)
    if args.split == "holdout" and not args.holdout_ok:
        raise SystemExit("holdout split is sealed; pass --holdout-ok only for an official benchmark run")
    k = args.k or cfg["sampling"]["k"]
    from_records = load_attempts(args.from_run) if getattr(args, "from_run", None) else None
    from .experiments import run_experiment
    with RunLock():
        _, status = run_experiment(cfg, args.student, tasks, k, mode, kind, levels, from_records)
    return 0 if status == "COMPLETED" else 1


def cmd_m1(cfg, args):
    return _run(cfg, args, "m1", ())


def cmd_m2(cfg, args):
    levels = tuple(args.levels or cfg["self_correction"]["levels"])
    return _run(cfg, args, "m2", levels)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m lab")
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check-env", help="check Docker, sandbox image, Ollama and student models")

    v = sub.add_parser("validate-tasks", help="reference must pass, mutants must fail")
    v.add_argument("--split", default="train")
    v.add_argument("--task", action="append")
    v.add_argument("--sandbox", choices=["docker", "local"])

    for name, help_ in (("m1", "baseline closed loop: Student -> Sandbox -> Evaluator"),
                        ("m2", "self-correction with feedback levels")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("--student", required=True)
        s.add_argument("--k", type=int)
        s.add_argument("--task", action="append")
        s.add_argument("--split", default="train")
        s.add_argument("--holdout-ok", action="store_true")
        s.add_argument("--allow-unsandboxed", action="store_true")
        if name == "m2":
            s.add_argument("--levels", nargs="+", choices=["none", "test_names", "full_trace"])
            s.add_argument("--from-run", help="reuse initial attempts from an earlier m1 run directory")

    args = p.parse_args(argv)
    cfg = load_config(args.config)
    handler = {"check-env": cmd_check_env, "validate-tasks": cmd_validate_tasks,
               "m1": cmd_m1, "m2": cmd_m2}[args.cmd]
    return handler(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
