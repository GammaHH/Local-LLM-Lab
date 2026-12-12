#!/usr/bin/env python3
"""Reduce a local q4d-infer-* run to a publishable digest.

The raw run (server log, per-second samples, model text) stays on this machine.
The digest keeps only a whitelist of aggregate numbers plus the SHA-256 of every
local file, so the raw evidence can be matched to the public claim later.

    python scripts/q4d_digest.py reports/q4d-infer-<ts>-<name> [more dirs]

Writes docs/q4d/evidence/<experiment-id>.json. Nothing is copied that is not in
the whitelist below: no prompts, no generated text, no paths, no command lines.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "q4d" / "evidence"
TOP = ("verdict", "ctx", "load_s", "trim_load", "git", "model_sha256", "guard_abort", "error", "limits")
TIMED = ("cold", "warm", "warm_new", "long_prompt", "fill")
TIMING_KEYS = ("prompt_n", "prompt_per_second", "predicted_n", "predicted_per_second")
RES_KEYS = ("seconds", "vram_mib", "gpu_c", "committed_bytes", "commit_limit_bytes",
            "available_bytes", "pages_input_per_s_mean", "pages_output_per_s_mean",
            "pages_input_per_s", "pages_output_per_s", "pagefile_used_pct",
            "disk_read_bytes_per_s")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def digest(run):
    run = Path(run)
    result = run / "result.json"
    data = json.loads(result.read_text(encoding="utf-8")) if result.exists() else {}
    out = {"experiment": run.name, **{k: data[k] for k in TOP if k in data}}
    if not data:
        out["verdict"] = "INVALID" if (run / "INVALID.txt").exists() else "NO_RESULT"
    flags = [a for a in data.get("command", [])[1:] if a.startswith("-") or a.isdigit()]
    out["server_flags"] = flags
    out["build"] = (data.get("build_info") or "")
    for label in TIMED:
        if label in data:
            t = data[label].get("timings") or {}
            out[label] = {"ttft_s": data[label].get("ttft_s"),
                          **{k: t.get(k) for k in TIMING_KEYS}}
    if "fill" in data:
        out["fill"]["needle_found"] = data["fill"].get("needle_found")
    if "behaviour" in data:
        out["behaviour"] = {k: v.get("pass") for k, v in data["behaviour"].items()}
    if "quality" in data:  # counts only; answers stay local
        out["quality"] = {"total": data["quality"]["total"],
                          "by_category": data["quality"]["by_category"]}
    out["resources"] = {phase: {k: v for k, v in vals.items() if k in RES_KEYS}
                        for phase, vals in (data.get("resources") or {}).items()}
    if "cleanup" in data:
        c = data["cleanup"]
        out["cleanup"] = {"server_gone": not c.get("server_pid_alive"),
                          "port_free": not c.get("port_in_use"),
                          "no_server_left": not c.get("llama_servers_left")}
    out["local_files_sha256"] = {p.name: sha256(p) for p in sorted(run.iterdir()) if p.is_file()}
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for arg in sys.argv[1:]:
        d = digest(arg)
        target = OUT / f"{d['experiment']}.json"
        target.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(target.relative_to(ROOT))
