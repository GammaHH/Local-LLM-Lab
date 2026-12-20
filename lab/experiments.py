"""M1 (baseline closed loop) and M2 (self-correction) experiments.

Rules enforced here:
- A sandbox/infrastructure error aborts the run; it is never scored.
- Hidden tests are never shown to the student. Feedback depends on the level.
- One student per process; the model is unloaded when the run ends."""

import hashlib
import json
import math
import re
import time
import uuid

from . import __version__
from .environment import configuration_digest, provenance
from .evaluator import ERROR, FAIL, NO_CODE, PASS, TIMEOUT, evaluate
from .extract import extract_code
from .llamacpp_client import LlamaCppClient
from .ollama_client import OllamaClient, OllamaError
from .runlog import RunLog, SourceRejected, base_env, complete_m1, now_iso, read_m1
from .sandbox import docker_image_id, run_tests
from .tasks import build_messages, prompt_hash

FEEDBACK_LEVELS = ("none", "test_names", "full_trace")


class InfraError(RuntimeError):
    pass


def _sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def make_client(cfg, student_cfg):
    """The backend a student names. Ollama unless it says otherwise."""
    backend = student_cfg.get("backend", "ollama")
    timeout = cfg.get("request_timeout_s", 1800)
    if backend == "ollama":
        return OllamaClient(cfg["ollama_url"], timeout)
    if backend == "llamacpp":
        return LlamaCppClient(student_cfg["base_url"], timeout)
    raise InfraError(f"unknown backend '{backend}'")


def collect_env(cfg, client, student_cfg, sandbox_mode):
    env = base_env()
    env["harness_version"] = __version__
    env["config"] = {k: v for k, v in cfg.items() if not k.startswith("_")}
    env["sandbox_mode"] = sandbox_mode
    if sandbox_mode == "docker":
        env["sandbox_image_id"] = docker_image_id(cfg["sandbox"]["image"])
    model = student_cfg["model"]
    backend = student_cfg.get("backend", "ollama")
    env["backend"] = backend
    env["runtime_version"] = client.version()
    env["ollama_version"] = env["runtime_version"] if backend == "ollama" else None
    env["model"] = model
    env["model_digest"] = client.model_digest(model)
    if env["model_digest"] is None:
        where = "installed in Ollama" if backend == "ollama" else "a verified file loaded by llama-server"
        raise InfraError(f"model '{model}' is not {where}")
    show = client.show(model)
    env["model_parameters"] = show.get("parameters")
    env["model_details"] = show.get("details")
    return env


def score_reply(task, content, sandbox_cfg, sandbox_mode):
    code = extract_code(content, task.exports)
    if code is None:
        return code, {"status": NO_CODE}, None
    sbx = run_tests(task.dir, task.test_file, code, sandbox_cfg, mode=sandbox_mode,
                    solution_name=task.solution_name)
    verdict = evaluate(sbx, task.expected_tests())
    if verdict["status"] == ERROR:
        raise InfraError(f"sandbox error on {task.task_id}: {verdict.get('reason')} {verdict.get('stderr', '')[:500]}")
    return code, verdict, {"mode": sbx.mode, "duration_s": sbx.duration_s, "exit_code": sbx.exit_code}


def _attempt(client, student_name, student_cfg, task, messages, seed, sandbox_cfg,
             sandbox_mode, phase, attempt_index, extra=None):
    options = dict(student_cfg.get("options") or {})
    options["seed"] = seed
    started = now_iso()
    try:
        reply = client.chat(student_cfg["model"], messages, options=options,
                            think=student_cfg.get("think"))
    except OllamaError as e:
        raise InfraError(str(e)) from e
    code, verdict, sbx = score_reply(task, reply["content"], sandbox_cfg, sandbox_mode)
    rec = {
        "attempt_id": f"{task.task_id}#{phase}#{attempt_index}" + (f"#{extra['feedback_level']}" if extra and "feedback_level" in extra else ""),
        "task_id": task.task_id,
        "skill_id": task.data["skill_id"],
        "difficulty": task.data["difficulty"],
        "split": task.data["split"],
        "student": student_name,
        "model": student_cfg["model"],
        "phase": phase,
        "attempt_index": attempt_index,
        "seed": seed,
        "options": options,
        "prompt_hash": prompt_hash(messages),
        "test_file_hash": task.file_hash(task.test_file),
        "messages": messages,
        "response": reply["content"],
        "thinking": reply["thinking"],
        "done_reason": reply["done_reason"],
        "code": code,
        "code_hash": _sha(code) if code else None,
        "verdict": verdict,
        "status": verdict["status"],
        "sandbox": sbx,
        "inference_metrics": reply["metrics"],
        "started_at": started,
        "finished_at": now_iso(),
        "result_kind": "measured",
    }
    if extra:
        rec.update(extra)
    return rec


def _feedback_message(level, parent, max_chars):
    if parent["status"] == NO_CODE:
        return ("Your reply did not contain a ```javascript code block with the solution. "
                "Reply with the complete solution file in exactly one ```javascript code block.")
    head = "Your solution did not pass the hidden tests."
    if parent["status"] == TIMEOUT:
        head = "Your solution exceeded the time limit while the hidden tests ran."
    tail = " Review the contract carefully and reply with the complete corrected solution in exactly one ```javascript code block."
    failed = parent["verdict"].get("failed_tests", [])
    if level == "none" or not failed:
        return head + tail
    if level == "test_names":
        names = "\n".join(f"- {f['name']}" for f in failed)
        return f"{head}\nFailing tests:\n{names}\n{tail.strip()}"
    if level == "full_trace":
        parts = []
        for f in failed:
            parts.append(f"- {f['name']}\n{f['excerpt']}")
        body = "\n".join(parts)[:max_chars]
        return f"{head}\nFailing tests and errors:\n{body}\n{tail.strip()}"
    raise ValueError(level)


def summarize(records, k):
    by_task = {}
    for r in records:
        t = by_task.setdefault(r["task_id"], {"initial": [], "revisions": {}})
        if r["phase"] == "initial":
            t["initial"].append(r)
        else:
            t["revisions"].setdefault(r["feedback_level"], []).append(r)

    def mean(xs):
        xs = [x for x in xs if x is not None]
        return round(sum(xs) / len(xs), 3) if xs else None

    out = {}
    for task_id, t in sorted(by_task.items()):
        init = t["initial"]
        c = sum(1 for r in init if r["status"] == PASS)
        n = len(init)
        entry = {
            "n": n,
            "pass": c,
            "status_counts": {s: sum(1 for r in init if r["status"] == s) for s in (PASS, FAIL, NO_CODE, TIMEOUT)},
            "pass@1": round(c / n, 3) if n else None,
            f"pass@{n}": (1.0 if c > 0 else 0.0) if n else None,
            "mean_wall_s": mean([r["inference_metrics"]["wall_s"] for r in init]),
            "mean_eval_count": mean([r["inference_metrics"]["eval_count"] for r in init]),
            "mean_prompt_eval_count": mean([r["inference_metrics"]["prompt_eval_count"] for r in init]),
            "latency_per_success_s": round(sum(r["inference_metrics"]["wall_s"] for r in init) / c, 3) if c else None,
        }
        if t["revisions"]:
            entry["self_correction"] = {}
            for level, revs in t["revisions"].items():
                fixed = sum(1 for r in revs if r["status"] == PASS)
                entry["self_correction"][level] = {
                    "attempted": len(revs),
                    "fixed": fixed,
                    "fix_rate": round(fixed / len(revs), 3) if revs else None,
                    "mean_wall_s": mean([r["inference_metrics"]["wall_s"] for r in revs]),
                }
        out[task_id] = entry
    return out


def write_report(run, env, summary, status, note=""):
    lines = [
        f"# Run {run.run_id}",
        "",
        f"- status: **{status}**",
        "- result kind: measured (every verdict comes from an executed test run)",
        f"- model: `{env.get('model')}` digest `{env.get('model_digest')}`",
        f"- ollama: {env.get('ollama_version')} | sandbox: {env.get('sandbox_mode')} {env.get('sandbox_image_id') or ''}",
        f"- harness: {env.get('harness_version')} | git: {env['git']['commit']} (dirty={env['git']['dirty']})",
    ]
    if note:
        lines += ["", note]
    lines += ["", "| task | n | pass | pass@1 | pass@n | mean wall s | mean output tokens | latency/success s |",
              "|---|---|---|---|---|---|---|---|"]
    for task_id, e in summary.items():
        pn = next((v for k, v in e.items() if k.startswith("pass@") and k != "pass@1"), None)
        lines.append(f"| {task_id} | {e['n']} | {e['pass']} | {e['pass@1']} | {pn} | {e['mean_wall_s']} | "
                     f"{e['mean_eval_count']} | {e['latency_per_success_s']} |")
    sc_rows = [(t, lvl, v) for t, e in summary.items() for lvl, v in e.get("self_correction", {}).items()]
    if sc_rows:
        lines += ["", "## Self-correction (paired: same failed initial attempts, one revision each)", "",
                  "| task | feedback level | attempted | fixed | fix rate | mean wall s |", "|---|---|---|---|---|---|"]
        for t, lvl, v in sc_rows:
            lines.append(f"| {t} | {lvl} | {v['attempted']} | {v['fixed']} | {v['fix_rate']} | {v['mean_wall_s']} |")
    with (run.dir / "report.md").open("x", encoding="utf-8") as report:
        report.write("\n".join(lines) + "\n")


def _source_records(cfg, student, tasks, k, mode, current, path, paired):
    meta, records, reference = read_m1(path, current.roots["experiments"], paired)
    model = cfg["students"][student]
    digest = meta.get("model_digest")
    if (meta.get("instance_id") != current.instance_id or meta.get("student") != student
            or meta.get("model") != model["model"] or meta.get("backend") != model.get("backend", "ollama")
            or not isinstance(digest, str) or not re.fullmatch(r"(?:sha256:)?[a-fA-F0-9]{64}", digest)
            or meta.get("configuration_sha256") != configuration_digest(cfg, current)
            or meta.get("config") != {key: value for key, value in cfg.items() if not key.startswith("_")}
            or meta.get("sandbox_mode") != mode):
        raise SourceRejected("incompatible_source")
    by_id = {task.task_id: task for task in tasks}
    if (not tasks or len(by_id) != len(tasks) or meta.get("tasks") != list(by_id)
            or type(meta.get("k")) is not int or meta["k"] != k or k < 1):
        raise SourceRejected("incompatible_tasks_or_k")
    if len(records) != len(by_id) * k:
        raise SourceRejected("attempt_count")
    expected = {f"{tid}#initial#{index}": (task, index)
                for tid, task in by_id.items() for index in range(k)}
    for row in records:
        aid = row.get("attempt_id") if isinstance(row, dict) else None
        if not isinstance(aid, str) or aid not in expected:
            raise SourceRejected("unexpected_attempt")
        task, index = expected.pop(aid)
        messages = build_messages(task)
        seed = cfg["sampling"]["seed_base"] + index
        options = {**(model.get("options") or {}), "seed": seed}
        expected_fields = dict(task_id=task.task_id, phase="initial", student=student, model=model["model"],
                               attempt_index=index, seed=seed, options=options, messages=messages,
                               prompt_hash=prompt_hash(messages), test_file_hash=task.file_hash(task.test_file))
        verdict, metrics = row.get("verdict"), row.get("inference_metrics")
        if (any(row.get(key) != value for key, value in expected_fields.items())
                or type(row.get("attempt_index")) is not int or type(row.get("seed")) is not int
                or row.get("status") not in (PASS, FAIL, NO_CODE, TIMEOUT)
                or not isinstance(row.get("response"), str) or "reused_from" in row
                or not isinstance(verdict, dict) or verdict.get("status") != row["status"]
                or not isinstance(metrics, dict)):
            raise SourceRejected("attempt_content")
        failed = verdict.get("failed_tests", [])
        if not isinstance(failed, list) or any(
                not isinstance(item, dict) or not isinstance(item.get("name"), str)
                or not isinstance(item.get("excerpt"), str) for item in failed):
            raise SourceRejected("attempt_verdict")
        for key in ("wall_s", "eval_count", "prompt_eval_count"):
            value = metrics.get(key)
            if key not in metrics or (value is None and key == "wall_s") or (
                    value is not None and (type(value) not in (int, float) or not 0 <= value < math.inf)):
                raise SourceRejected("attempt_metrics")
    return records, reference


def run_experiment(cfg, student_name, tasks, k, sandbox_mode, kind, levels=(), *,
                   current=None, source=None, paired=None, invocation=None):
    student_cfg = cfg["students"][student_name]
    from_records, reference = None, None
    if source is not None:
        if not current or kind != "m2":
            raise SourceRejected("source_mode")
        from_records, reference = _source_records(cfg, student_name, tasks, k, sandbox_mode, current, source, paired)
    client = make_client(cfg, student_cfg)
    verified_env = None
    if reference:
        # Compare the currently installed weights before any chat or M2 output.
        try:
            verified_env = collect_env(cfg, client, student_cfg, sandbox_mode)
        except (InfraError, OllamaError, OSError, ValueError) as exc:
            raise SourceRejected("model_unverifiable") from exc
        if verified_env.get("model_digest") != reference["model_digest"]:
            raise SourceRejected("model_digest_changed")
    run = RunLog(kind, student_name, current.roots["experiments"] if current else None)
    invocation = invocation or uuid.uuid4().hex
    env = {"harness_version": __version__, "git": {"commit": None, "dirty": None}}
    records, status, note = [], "INCOMPLETE", ""
    t0 = time.perf_counter()
    try:
        env = verified_env or collect_env(cfg, client, student_cfg, sandbox_mode)
        if current:
            env.update(provenance(cfg, current))
            env["instance_id"] = current.instance_id
        env["kind"] = kind
        env.update(run_id=run.run_id, invocation_id=invocation, student=student_name)
        if reference:
            env["m1_source"] = reference
        env["k"] = k
        env["tasks"] = [t.task_id for t in tasks]
        env["feedback_levels"] = list(levels)
        run.write_json("meta.json", env)
        seed_base = cfg["sampling"]["seed_base"]
        max_chars = cfg.get("self_correction", {}).get("max_feedback_chars", 2000)
        task_by_id = {t.task_id: t for t in tasks}

        if from_records is not None:
            for r in from_records:
                r = dict(r, reused_from=r.get("attempt_id"))
                run.append(r)
                records.append(r)
        else:
            for task in tasks:
                for i in range(k):
                    msgs = build_messages(task)
                    rec = _attempt(client, student_name, student_cfg, task, msgs, seed_base + i,
                                   cfg["sandbox"], sandbox_mode, "initial", i)
                    run.append(rec)
                    records.append(rec)
                    print(f"[{student_name}] {task.task_id} initial#{i}: {rec['status']} "
                          f"({rec['inference_metrics']['wall_s']}s)", flush=True)

        for li, level in enumerate(levels):
            for parent in [r for r in records if r["phase"] == "initial" and r["status"] in (FAIL, NO_CODE, TIMEOUT)]:
                task = task_by_id[parent["task_id"]]
                msgs = list(parent["messages"]) + [
                    {"role": "assistant", "content": parent["response"]},
                    {"role": "user", "content": _feedback_message(level, parent, max_chars)},
                ]
                rec = _attempt(client, student_name, student_cfg, task, msgs,
                               parent["seed"] + 100 * (li + 1), cfg["sandbox"], sandbox_mode,
                               "revision", parent["attempt_index"],
                               extra={"feedback_level": level, "parent_attempt_id": parent["attempt_id"],
                                      "parent_status": parent["status"]})
                run.append(rec)
                records.append(rec)
                print(f"[{student_name}] {task.task_id} revision#{parent['attempt_index']} [{level}]: "
                      f"{rec['status']} ({rec['inference_metrics']['wall_s']}s)", flush=True)
        if levels and not any(r["phase"] == "revision" for r in records):
            note = "No initial attempt failed, so self-correction had nothing to revise. Add harder tasks before drawing M2 conclusions."
        status = "COMPLETED"
    except InfraError as e:
        status = "INFRA_ERROR"
        note = f"Run aborted by an infrastructure error (not a model result): {e}"
        print("INFRA_ERROR:", e, flush=True)
    except KeyboardInterrupt:
        status = "INTERRUPTED"
        note = "Run interrupted by the user; attempts recorded so far are kept."
    finally:
        if cfg.get("unload_after_run", True):
            try:
                client.unload(student_cfg["model"])
            except OllamaError:
                pass
        summary = summarize(records, k)
        result = {"run_id": run.run_id, "status": status, "note": note,
                  "wall_s": round(time.perf_counter() - t0, 1), "summary": summary}
        run.write_json("summary.json", result)
        write_report(run, env, summary, status, note)
        print(f"run {run.run_id}: {status} -> {run.dir}", flush=True)
    if kind == "m1" and current and status == "COMPLETED":
        complete_m1(run, invocation)
    return run, status
