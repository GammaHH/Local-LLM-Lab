"""Command line entry point: python -m lab <command> ..."""

import argparse
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import uuid

from .config import initialize, instance, load_config, student_config
from .evaluator import FAIL, PASS, TIMEOUT, evaluate
from .lock import RunLock
from .ollama_client import OllamaClient, OllamaError
from .runlog import SourceRejected
from .sandbox import SANDBOX_ERROR, docker_image_id, run_tests
from .tasks import load_tasks
from . import training
from . import dataset_builder
from . import benchmark_v3


def _local_instance(args):
    resolve = initialize if args.cmd == "instance-init" else instance
    return resolve(args.home, {"data": args.data_root, "adapters": args.adapter_root})


def cmd_instance(cfg, args):
    from .environment import inspect_instance, public_summary, save_manifest
    current = _local_instance(args)
    report = inspect_instance(cfg, current)
    if args.save:
        save_manifest(current, report)
    print(json.dumps(public_summary(report) if args.public else report, indent=2))
    return 0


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
            if s.get("backend", "ollama") != "ollama":
                continue  # a llama-server is started per run, not part of doctor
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
    source = getattr(args, "from_run", None)
    invocation = getattr(args, "invocation_id", None) or uuid.uuid4().hex
    source_invocation = getattr(args, "source_invocation", None)
    source_run_id = getattr(args, "source_run_id", None)
    paired = None
    if source_invocation is not None or source_run_id is not None:
        if not source or not re.fullmatch(r"[0-9a-f]{32}", source_invocation or "") or not source_run_id:
            print("M1_SOURCE_REJECTED: invalid_pair", file=sys.stderr)
            return 3
        paired = (source_invocation, source_run_id)
    if not re.fullmatch(r"[0-9a-f]{32}", invocation) or k < 1 or not tasks:
        print("BLOCKED: invalid experiment selection", file=sys.stderr)
        return 2
    from .experiments import run_experiment
    try:
        current = _local_instance(args)
        current.require_storage()
    except (OSError, ValueError, RecursionError) as exc:
        print(f"BLOCKED: check instance storage or run instance-init ({type(exc).__name__})", file=sys.stderr)
        return 2
    try:
        with RunLock():
            run, status = run_experiment(cfg, args.student, tasks, k, mode, kind, levels,
                                         current=current, source=source, paired=paired, invocation=invocation)
    except SourceRejected as exc:
        print(f"M1_SOURCE_REJECTED: {exc}", file=sys.stderr)
        return 3
    if status == "COMPLETED" and getattr(args, "print_run_path", False):
        print(json.dumps({"completed_run": str(run.dir), "run_id": run.run_id,
                          "invocation_id": invocation}, ensure_ascii=True))
    return 0 if status == "COMPLETED" else 1


def cmd_m1(cfg, args):
    return _run(cfg, args, "m1", ())


def cmd_m2(cfg, args):
    levels = tuple(args.levels or cfg["self_correction"]["levels"])
    return _run(cfg, args, "m2", levels)


# --- training pipeline (preparation only; nothing here trains) -------------

def _emit(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_dataset_build(cfg, args):
    try:
        r = training.build_dataset(args.name, args.source, eval_pct=args.eval_pct,
                                   dry_run=args.dry_run)
    except training.RecordRejected as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    _emit({"verdict": r.verdict, "dataset": r.name, "version": r.version,
           "dir": str(r.dir), "train": r.train_count, "eval": r.eval_count,
           "frozen_eval_created": r.frozen_created,
           "rejected": r.rejected, "leaks": r.leaks,
           "dry_run": bool(args.dry_run)})
    if r.leaks:
        print("FAIL: train/eval leakage; nothing was written", file=sys.stderr)
    return 0 if r.verdict == "PASS" else 1


def cmd_dataset_verify(cfg, args):
    r = training.verify_dataset(args.name, args.version)
    _emit(r)
    return 0 if r["verdict"] == "PASS" else 1


def cmd_gpu_watch(cfg, args):
    r = training.gpu_watch(args.out, args.seconds, interval=args.interval,
                           wsl_distro=args.wsl_distro)
    _emit(r)
    return 0 if r["verdict"] == "PASS" else 1


def cmd_adapter_register(cfg, args):
    try:
        e = training.register_adapter(
            args.id, base_model=args.base_model, dataset=args.dataset,
            dataset_version=args.dataset_version, dataset_sha256=args.dataset_sha256,
            adapter_path=args.adapter_path, train_log=args.train_log, notes=args.notes)
    except training.RecordRejected as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    _emit(e)
    return 0


def cmd_adapter_eval(cfg, args):
    scores = json.loads(args.scores) if args.scores else json.loads(
        open(args.scores_file, encoding="utf-8").read())
    try:
        e = training.record_eval(args.id, scores, dataset_version=args.dataset_version,
                                 baseline_id=args.baseline, tolerance=args.tolerance)
    except training.RecordRejected as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    _emit(e["eval"])
    return 0 if e["eval"]["gate"]["verdict"] in ("PASS", "PARTIAL") else 1


def cmd_adapter_activate(cfg, args):
    try:
        _emit(training.activate(args.id, force=args.force))
    except training.RecordRejected as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_adapter_rollback(cfg, args):
    try:
        _emit(training.rollback(args.to))
    except training.RecordRejected as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_adapter_status(cfg, args):
    _emit(training.registry_status())
    return 0


def cmd_corpus_build(cfg, args):
    try:
        m = dataset_builder.build_corpus(
            args.out, runs_dir=args.runs_dir, domain_policy=args.domain_policy,
            probe_budget=args.probe_budget, corrections=args.corrections,
            frozen_eval=args.frozen_eval, ground_truth=args.ground_truth,
            derived_answers=args.derived_answers)
    except training.RecordRejected as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    counts = {k: v["count"] for k, v in m["files"].items()}
    _emit({"corpus_sha256": m["corpus_sha256"], "counts": counts,
           "capability_coverage": m["capability_coverage"],
           "runs_seen": m["runs_seen"],
           "rejections": m["rejections"]})
    return 0


def cmd_corpus_rebuild_check(cfg, args):
    """Build twice into separate directories and compare every record hash."""
    import tempfile
    hashes = []
    for _ in range(2):
        with tempfile.TemporaryDirectory() as td:
            m = dataset_builder.build_corpus(
                td, runs_dir=args.runs_dir, domain_policy=args.domain_policy,
                probe_budget=args.probe_budget, corrections=args.corrections,
                frozen_eval=args.frozen_eval, ground_truth=args.ground_truth,
                derived_answers=args.derived_answers)
            hashes.append({k: v["sha256"] for k, v in m["files"].items()})
    same = hashes[0] == hashes[1]
    _emit({"verdict": "PASS" if same else "FAIL",
           "deterministic": same,
           "first": hashes[0], "second": hashes[1] if not same else "identical"})
    return 0 if same else 1


def cmd_bench_v3_fixture(cfg, args):
    dest = Path(args.dest) if args.dest else benchmark_v3.BENCH_DIR / "fixture"
    m = benchmark_v3.build_fixture(dest, seed=args.seed)
    out = Path(args.ground_truth) if args.ground_truth else (
        benchmark_v3.BENCH_DIR / "ground-truth-v3.json")
    gt = benchmark_v3.ground_truth(dest, seed=args.seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(gt, f, indent=2, sort_keys=True)
        f.write("\n")
    prompt_path = benchmark_v3.BENCH_DIR / "task-prompt-v3.md"
    prompt_path.parent.mkdir(parents=True, exist_ok=True)
    with open(prompt_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(benchmark_v3.task_prompt(dest, budget=args.probe_budget))
    _emit({"fixture_sha256": m["fixture_sha256"], "files": len(m["files"]),
           "fixture_dir": str(dest), "ground_truth": str(out),
           "task_prompt": str(prompt_path),
           "prompt_sha256": training.sha256_file(prompt_path)})
    return 0


def cmd_bench_v3_score(cfg, args):
    r = benchmark_v3.score_run(args.events, args.ground_truth,
                               compare_events=args.compare_events,
                               probe_budget=args.probe_budget)
    _emit(r)
    return 0 if r["verdict"] in ("PASS", "PARTIAL") else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m lab")
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)

    def storage_options(parser):
        parser.add_argument("--home", help="absolute local instance home")
        parser.add_argument("--data-root")
        parser.add_argument("--adapter-root")

    for command in ("instance-info", "instance-init"):
        parser = sub.add_parser(command)
        storage_options(parser)
        parser.add_argument("--public", action="store_true", help="print only allowlisted status fields")
        parser.set_defaults(save=False)
        if command == "instance-info":
            parser.add_argument("--save", action="store_true", help="save a private local manifest")

    sub.add_parser("check-env", help="check Docker, sandbox image, Ollama and student models")

    v = sub.add_parser("validate-tasks", help="reference must pass, mutants must fail")
    v.add_argument("--split", default="train")
    v.add_argument("--task", action="append")
    v.add_argument("--sandbox", choices=["docker", "local"])

    for name, help_ in (("m1", "baseline closed loop: Student -> Sandbox -> Evaluator"),
                        ("m2", "self-correction with feedback levels")):
        s = sub.add_parser(name, help=help_)
        storage_options(s)
        s.add_argument("--student", required=True)
        s.add_argument("--k", type=int)
        s.add_argument("--task", action="append")
        s.add_argument("--split", default="train")
        s.add_argument("--holdout-ok", action="store_true")
        s.add_argument("--allow-unsandboxed", action="store_true")
        if name == "m1":
            s.add_argument("--print-run-path", action="store_true", help="emit completed run path as final JSON")
            s.add_argument("--invocation-id", help="32 lowercase hex characters for a paired invocation")
        if name == "m2":
            s.add_argument("--levels", nargs="+", choices=["none", "test_names", "full_trace"])
            s.add_argument("--from-run", help="reuse initial attempts from an earlier m1 run directory")
            s.add_argument("--source-invocation")
            s.add_argument("--source-run-id")

    db = sub.add_parser("dataset-build", help="build the next version of a training dataset")
    db.add_argument("--name", required=True)
    db.add_argument("--source", action="append", required=True, help="a .jsonl of verified trajectories; repeatable")
    db.add_argument("--eval-pct", type=int, default=20, dest="eval_pct")
    db.add_argument("--dry-run", action="store_true")

    dv = sub.add_parser("dataset-verify", help="recompute dataset hashes and the frozen eval set")
    dv.add_argument("--name", required=True)
    dv.add_argument("--version", type=int)

    gw = sub.add_parser("gpu-watch", help="sample GPU memory and utilisation for a bounded period")
    gw.add_argument("--out", required=True)
    gw.add_argument("--seconds", type=int, required=True)
    gw.add_argument("--interval", type=int, default=5)
    gw.add_argument("--wsl-distro", dest="wsl_distro")

    ar = sub.add_parser("adapter-register", help="record an adapter with its data and base model")
    ar.add_argument("--id", required=True)
    ar.add_argument("--base-model", required=True, dest="base_model")
    ar.add_argument("--dataset", required=True)
    ar.add_argument("--dataset-version", type=int, required=True, dest="dataset_version")
    ar.add_argument("--dataset-sha256", required=True, dest="dataset_sha256")
    ar.add_argument("--adapter-path", dest="adapter_path")
    ar.add_argument("--train-log", dest="train_log")
    ar.add_argument("--notes")

    ae = sub.add_parser("adapter-eval", help="attach scores and gate against the active baseline")
    ae.add_argument("--id", required=True)
    g = ae.add_mutually_exclusive_group(required=True)
    g.add_argument("--scores", help='JSON object of capability -> score')
    g.add_argument("--scores-file", dest="scores_file")
    ae.add_argument("--dataset-version", type=int, dest="dataset_version")
    ae.add_argument("--baseline")
    ae.add_argument("--tolerance", type=float, default=0.0)

    aa = sub.add_parser("adapter-activate", help="point the active adapter at an id")
    aa.add_argument("--id", required=True)
    aa.add_argument("--force", action="store_true")

    ab = sub.add_parser("adapter-rollback", help="return the active adapter to an earlier one")
    ab.add_argument("--to")

    sub.add_parser("adapter-status", help="list registered adapters and the active one")

    for nm, hlp in (("corpus-build", "build raw/rejected/corrected/training/holdout records from real runs"),
                    ("corpus-rebuild-check", "build twice and prove the output is byte-identical")):
        c = sub.add_parser(nm, help=hlp)
        if nm == "corpus-build":
            c.add_argument("--out", required=True)
        c.add_argument("--runs-dir", dest="runs_dir")
        c.add_argument("--domain-policy", dest="domain_policy",
                       choices=["reject", "abstract", "allow"], default="reject")
        c.add_argument("--probe-budget", dest="probe_budget", type=int, default=3)
        c.add_argument("--corrections")
        c.add_argument("--frozen-eval", dest="frozen_eval")
        c.add_argument("--ground-truth", dest="ground_truth",
                       help="answer key; records containing its values are refused unless "
                            "--derived-answers allow")
        c.add_argument("--derived-answers", dest="derived_answers",
                       choices=["reject", "allow"], default="reject")

    bf = sub.add_parser("bench-v3-fixture", help="generate the hermetic V3 fixture, answer key and prompt")
    bf.add_argument("--dest")
    bf.add_argument("--ground-truth", dest="ground_truth")
    bf.add_argument("--seed", default="v3-2026-12-03")
    bf.add_argument("--probe-budget", dest="probe_budget", type=int, default=3)

    bs = sub.add_parser("bench-v3-score", help="score a V3 run per capability")
    bs.add_argument("--events", required=True)
    bs.add_argument("--ground-truth", dest="ground_truth", required=True)
    bs.add_argument("--compare-events", dest="compare_events",
                    help="a second run of the same task, so determinism can be measured")
    bs.add_argument("--probe-budget", dest="probe_budget", type=int, default=3)

    args = p.parse_args(argv)
    if args.cmd in ("instance-info", "instance-init"):
        try:
            cfg = load_config(args.config)
            return cmd_instance(cfg, args)
        except (OSError, ValueError, KeyError, RecursionError) as exc:
            print(f"BLOCKED: check local configuration or storage ({type(exc).__name__})", file=sys.stderr)
            return 2
    cfg = load_config(args.config)
    handler = {"check-env": cmd_check_env, "validate-tasks": cmd_validate_tasks,
               "m1": cmd_m1, "m2": cmd_m2,
               "dataset-build": cmd_dataset_build, "dataset-verify": cmd_dataset_verify,
               "gpu-watch": cmd_gpu_watch,
               "adapter-register": cmd_adapter_register, "adapter-eval": cmd_adapter_eval,
               "adapter-activate": cmd_adapter_activate,
               "adapter-rollback": cmd_adapter_rollback,
               "adapter-status": cmd_adapter_status,
               "corpus-build": cmd_corpus_build,
               "corpus-rebuild-check": cmd_corpus_rebuild_check,
               "bench-v3-fixture": cmd_bench_v3_fixture,
               "bench-v3-score": cmd_bench_v3_score}[args.cmd]
    return handler(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
