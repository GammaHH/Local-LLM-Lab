"""Training-pipeline preparation: versioned datasets, frozen eval sets, loss and
GPU logging, adapter versioning, regression gating and rollback.

This module prepares and guards a training run. It does not train. Nothing here
loads model weights, allocates VRAM or steps an optimizer: weight-level training
is a separate, separately authorised step. What it provides is the machinery
that has to exist *before* that step is worth taking, so that a finished run can
be believed and an unfinished one can be undone.

Design decisions worth knowing before changing anything:

- The eval set is frozen per dataset *name*, not per version. The frozen file
  records ids and content hashes once; every later version must reproduce them
  exactly. Adding training data therefore cannot silently move the goalposts,
  which is the usual way a training loop starts scoring its own homework.
- A record enters a dataset only if it carries its own verification evidence.
  An unverified trajectory is a plausible-looking guess, and training on those
  teaches the shape of an answer rather than the substance of one.
- Train/eval isolation is checked on normalised text, not ids. Two records with
  different ids and the same prompt are a leak.
- Nothing is ever deleted. A rejected adapter and a rolled-back one stay in the
  registry with their verdicts; rollback moves a pointer.
- `eval_prompts_only` exists because the reference answers must never reach a
  model under test. Load eval data through it unless you are scoring.

Standard library only, per CLAUDE.md.
"""

import hashlib
import json
import math
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

# Overridable so that eval data and reference answers can be kept outside the
# working root of any agent under test, which CLAUDE.md requires: an agent read
# a benchmark answer key off its own disk once already.
DATASETS_DIR = Path(os.environ.get("LLMLAB_DATA_ROOT") or (ROOT / "datasets"))
ADAPTERS_DIR = Path(os.environ.get("LLMLAB_ADAPTER_ROOT") or (ROOT / "adapters"))
CAPABILITY_SPEC = ROOT / "configs" / "capabilities.json"

# Fields that carry a reference answer. Stripped from any model-visible view.
ANSWER_FIELDS = ("answer", "expected", "reference", "solution", "rubric")

_WS = re.compile(r"\s+")


def rel_to_root(path):
    """Repo-relative when the path is inside the repo, absolute otherwise.

    Manifests are committed, so a repo-relative path is the portable form. But
    DATASETS_DIR is reassignable (tests, and any future out-of-tree data root),
    and relative_to raises for anything outside ROOT, so fall back rather than
    crash the build over a bookkeeping field.
    """
    path = Path(path)
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def resolve_from_root(path):
    """Inverse of rel_to_root."""
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def normalise(text):
    """Whitespace- and case-insensitive form, used only for leak detection.

    Deliberately crude. A leak check that is too clever starts excusing near
    duplicates; this one treats "same words" as "same record".
    """
    return _WS.sub(" ", str(text)).strip().lower()


def record_hash(record):
    """Content hash over the record's substance only.

    Everything the pipeline itself adds is excluded, by the underscore prefix
    rather than by a list of names: the first version listed names, and adding
    one more bookkeeping field silently changed every hash, which made a frozen
    eval set look tampered with. `verification` is excluded too, so
    re-verifying a record does not change its identity.
    """
    payload = {k: v for k, v in record.items()
               if k != "verification" and not k.startswith("_")}
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


# --------------------------------------------------------------------------
# records and verification
# --------------------------------------------------------------------------

REQUIRED_FIELDS = ("id", "capability", "prompt", "trajectory")


class RecordRejected(Exception):
    """A record was refused admission to a dataset. The message names why."""


def check_record(record, capabilities):
    """Return the record, or raise RecordRejected naming every fault found.

    Faults are collected rather than raised one at a time: fixing a dataset is
    far cheaper when one pass tells you everything wrong with a record.
    """
    faults = []
    for fld in REQUIRED_FIELDS:
        if not record.get(fld):
            faults.append(f"missing or empty field '{fld}'")

    cap = record.get("capability")
    if cap and capabilities and cap not in capabilities:
        faults.append(f"capability '{cap}' is not in the capability spec")

    if record.get("verified") is not True:
        faults.append("verified is not true; unverified trajectories are not admitted")

    ver = record.get("verification")
    if not isinstance(ver, dict) or not ver.get("checks"):
        faults.append("verification.checks is missing; evidence of verification is required")

    traj = record.get("trajectory")
    if traj is not None and not isinstance(traj, list):
        faults.append("trajectory must be a list of steps")
    elif isinstance(traj, list):
        for i, step in enumerate(traj):
            if not isinstance(step, dict):
                faults.append(f"trajectory[{i}] is not an object")

    if faults:
        raise RecordRejected(f"{record.get('id', '<no id>')}: " + "; ".join(faults))
    return record


def eval_prompts_only(records):
    """Model-visible view of eval records: reference answers removed.

    Use this for anything a student model sees. Scoring code reads the full
    records directly and must not pass them onward.
    """
    out = []
    for r in records:
        out.append({k: v for k, v in r.items() if k not in ANSWER_FIELDS})
    return out


# --------------------------------------------------------------------------
# capability spec
# --------------------------------------------------------------------------

def load_capabilities(path=None):
    p = Path(path) if path else CAPABILITY_SPEC
    if not p.exists():
        return {}
    spec = json.loads(p.read_text(encoding="utf-8"))
    return {c["id"]: c for c in spec.get("capabilities", [])}


# --------------------------------------------------------------------------
# dataset building
# --------------------------------------------------------------------------

def read_jsonl(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise RecordRejected(f"{path}:{lineno} - not valid JSON: {e}")
    return out


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def frozen_eval_path(name):
    return DATASETS_DIR / name / "eval-frozen.json"


def choose_eval_ids(records, eval_pct, capabilities):
    """Deterministic, capability-stratified eval selection.

    Stratified so that every capability is represented in the eval set even
    when the data is lopsided: an eval set that happens to omit a capability
    silently stops measuring it.
    """
    by_cap = {}
    for r in records:
        by_cap.setdefault(r["capability"], []).append(r)

    chosen = []
    for cap in sorted(by_cap):
        rs = sorted(by_cap[cap], key=lambda r: record_hash(r))
        k = max(1, math.ceil(len(rs) * eval_pct / 100.0)) if rs else 0
        if len(rs) < 2:
            # One example cannot be both trained on and held out. Hold it out:
            # a measurable capability with no training data is a known gap,
            # whereas an unmeasurable one is an unknown.
            k = len(rs)
        chosen.extend(r["id"] for r in rs[:k])
    return sorted(chosen)


def next_version(name):
    base = DATASETS_DIR / name
    if not base.exists():
        return 1
    versions = [int(m.group(1)) for d in base.iterdir()
                if d.is_dir() and (m := re.fullmatch(r"v(\d+)", d.name))]
    return max(versions, default=0) + 1


@dataclass
class DatasetResult:
    name: str
    version: int
    dir: Path
    train_count: int
    eval_count: int
    rejected: list = field(default_factory=list)
    leaks: list = field(default_factory=list)
    frozen_created: bool = False
    verdict: str = "PASS"


def build_dataset(name, sources, eval_pct=20, capability_spec=None, dry_run=False):
    """Build the next version of a dataset from one or more .jsonl sources.

    Raises RecordRejected if the frozen eval set cannot be honoured, and
    reports a FAIL verdict on train/eval leakage. Both are refusals rather
    than warnings: a dataset that quietly violates either is worse than none,
    because every number measured from it afterwards looks valid.
    """
    capabilities = load_capabilities(capability_spec)

    records, rejected, seen = [], [], {}
    for src in sources:
        for r in read_jsonl(Path(src)):
            try:
                check_record(r, capabilities)
            except RecordRejected as e:
                rejected.append(str(e))
                continue
            rid = r["id"]
            if rid in seen:
                rejected.append(f"{rid}: duplicate id, first seen in {seen[rid]}")
                continue
            seen[rid] = str(src)
            r = dict(r)
            r["_hash"] = record_hash(r)
            r["_source"] = rel_to_root(src)
            records.append(r)

    if not records:
        raise RecordRejected("no admissible records; refusing to build an empty dataset")

    by_id = {r["id"]: r for r in records}

    # Frozen eval set: created once, honoured forever after.
    fpath = frozen_eval_path(name)
    frozen_created = False
    if fpath.exists():
        frozen = json.loads(fpath.read_text(encoding="utf-8"))
        eval_ids = list(frozen["eval_ids"])
        missing = [i for i in eval_ids if i not in by_id]
        if missing:
            raise RecordRejected(
                "frozen eval records are absent from the sources: " + ", ".join(sorted(missing))
                + f" (frozen set: {fpath})")
        drifted = [i for i in eval_ids
                   if frozen["hashes"].get(i) and frozen["hashes"][i] != by_id[i]["_hash"]]
        if drifted:
            raise RecordRejected(
                "frozen eval records changed content: " + ", ".join(sorted(drifted))
                + "; the eval set is frozen, so edit the record's id instead")
    else:
        eval_ids = choose_eval_ids(records, eval_pct, capabilities)
        frozen_created = True

    eval_set = set(eval_ids)
    train = [r for r in records if r["id"] not in eval_set]
    ev = [by_id[i] for i in eval_ids]

    # Train/eval isolation on normalised prompt text, not ids.
    eval_prompts = {}
    for r in ev:
        eval_prompts.setdefault(normalise(r["prompt"]), []).append(r["id"])
    leaks = []
    for r in train:
        key = normalise(r["prompt"])
        if key in eval_prompts:
            leaks.append({"train_id": r["id"], "eval_ids": eval_prompts[key]})

    verdict = "FAIL" if leaks else "PASS"

    version = next_version(name)
    ddir = DATASETS_DIR / name / f"v{version}"
    result = DatasetResult(name=name, version=version, dir=ddir,
                           train_count=len(train), eval_count=len(ev),
                           rejected=rejected, leaks=leaks,
                           frozen_created=frozen_created, verdict=verdict)
    if dry_run or leaks:
        return result

    for r in train:
        r["_split"] = "train"
    for r in ev:
        r["_split"] = "eval"

    write_jsonl(ddir / "train.jsonl", train)
    write_jsonl(ddir / "eval.jsonl", ev)

    if frozen_created:
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(json.dumps({
            "dataset": name,
            "frozen_at": now_iso(),
            "frozen_in_version": version,
            "selection": {"eval_pct": eval_pct, "stratified_by": "capability",
                          "rule": "lowest record_hash within each capability"},
            "eval_ids": eval_ids,
            "hashes": {r["id"]: r["_hash"] for r in ev},
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "dataset": name,
        "version": version,
        "built_at": now_iso(),
        "sources": [{"path": rel_to_root(s), "sha256": sha256_file(s)} for s in map(Path, sources)],
        "eval_frozen_file": rel_to_root(fpath),
        "eval_frozen_in_version": json.loads(fpath.read_text(encoding="utf-8"))["frozen_in_version"],
        "counts": {"train": len(train), "eval": len(ev), "rejected": len(rejected)},
        "capabilities": sorted({r["capability"] for r in records}),
        "capability_counts": {
            cap: {"train": sum(1 for r in train if r["capability"] == cap),
                  "eval": sum(1 for r in ev if r["capability"] == cap)}
            for cap in sorted({r["capability"] for r in records})},
        "files": {"train.jsonl": sha256_file(ddir / "train.jsonl"),
                  "eval.jsonl": sha256_file(ddir / "eval.jsonl")},
        "rejected": rejected,
        "isolation": {"checked_on": "normalised prompt text", "leaks": leaks, "verdict": verdict},
    }
    manifest["dataset_sha256"] = sha256_text(json.dumps(
        {"files": manifest["files"], "counts": manifest["counts"]}, sort_keys=True))
    (ddir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def verify_dataset(name, version=None):
    """Recompute every hash in a built dataset version and report drift.

    Call this before a training run and again before believing its scores. A
    dataset edited between those two points invalidates the run, and the only
    cheap way to notice is to check.
    """
    base = DATASETS_DIR / name
    if version is None:
        version = next_version(name) - 1
    ddir = base / f"v{version}"
    mpath = ddir / "manifest.json"
    if not mpath.exists():
        return {"verdict": "BLOCKED", "detail": f"BLOCKED: {mpath} - manifest not found"}

    m = json.loads(mpath.read_text(encoding="utf-8"))
    problems = []
    for fname, expected in m["files"].items():
        fp = ddir / fname
        if not fp.exists():
            problems.append(f"{fname}: missing")
            continue
        actual = sha256_file(fp)
        if actual != expected:
            problems.append(f"{fname}: sha256 {actual[:16]} != manifest {expected[:16]}")

    fpath = resolve_from_root(m["eval_frozen_file"])
    if not fpath.exists():
        problems.append(f"{m['eval_frozen_file']}: frozen eval file missing")
    else:
        frozen = json.loads(fpath.read_text(encoding="utf-8"))
        ev = read_jsonl(ddir / "eval.jsonl") if (ddir / "eval.jsonl").exists() else []
        ids = sorted(r["id"] for r in ev)
        if ids != sorted(frozen["eval_ids"]):
            problems.append("eval.jsonl ids do not match the frozen eval set")
        for r in ev:
            exp = frozen["hashes"].get(r["id"])
            if exp and record_hash(r) != exp:
                problems.append(f"eval record {r['id']} content changed since freezing")

    for src in m.get("sources", []):
        p = resolve_from_root(src["path"])
        if p.exists() and sha256_file(p) != src["sha256"]:
            problems.append(f"source {src['path']} changed since the build")

    return {"verdict": "PASS" if not problems else "FAIL",
            "dataset": name, "version": version,
            "dataset_sha256": m.get("dataset_sha256"), "problems": problems}


# --------------------------------------------------------------------------
# loss and GPU logging
# --------------------------------------------------------------------------

class TrainLog:
    """Append-only, fsynced loss log plus a provenance header.

    fsync on every step because the interesting runs are the ones that die, and
    a buffered tail is exactly the part you wanted.
    """

    def __init__(self, run_dir, provenance=None):
        self.dir = Path(run_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "loss.jsonl"
        if provenance is not None:
            (self.dir / "provenance.json").write_text(
                json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def step(self, step, loss, **extra):
        rec = {"step": int(step), "loss": float(loss), "at": now_iso(), **extra}
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return rec

    def summarise(self):
        if not self.path.exists():
            return {"steps": 0}
        rows = read_jsonl(self.path)
        losses = [r["loss"] for r in rows if isinstance(r.get("loss"), (int, float))]
        finite = [x for x in losses if math.isfinite(x)]
        out = {"steps": len(rows), "first_loss": losses[0] if losses else None,
               "last_loss": losses[-1] if losses else None,
               "min_loss": min(finite) if finite else None,
               "non_finite": len(losses) - len(finite)}
        if len(finite) >= 4:
            half = len(finite) // 2
            a = sum(finite[:half]) / half
            b = sum(finite[half:]) / (len(finite) - half)
            out["trend"] = "down" if b < a else ("flat" if abs(b - a) < 1e-6 else "up")
        # A diverged run is a failed run even when the process exits 0.
        out["verdict"] = "FAIL" if out["non_finite"] else "PASS"
        return out


def nvidia_smi_sample(wsl_distro=None):
    """One GPU sample. Returns None if nvidia-smi is unreachable, rather than
    inventing zeros: a missing measurement and an idle GPU are different facts.
    """
    query = "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu"
    cmd = ["nvidia-smi", query, "--format=csv,noheader,nounits"]
    if wsl_distro:
        cmd = ["wsl.exe", "-d", wsl_distro, "--", *cmd]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
    if len(parts) < 4:
        return None

    def num(text):
        # nounits still returns a decimal for temperature on this driver
        # (621.24 reports "34.13"), and "[N/A]" for a field it cannot read.
        # int(text) raised on the first real sample and the whole reading was
        # thrown away, so parse through float and let N/A be absent.
        try:
            return int(round(float(text)))
        except (TypeError, ValueError):
            return None

    vals = [num(p) for p in parts[:4]]
    if vals[0] is None or vals[1] is None:
        return None  # a sample without a memory figure is not worth keeping
    return {"at": now_iso(), "vram_used_MiB": vals[0], "vram_total_MiB": vals[1],
            "gpu_util_pct": vals[2], "temp_C": vals[3]}


def gpu_watch(out_path, seconds, interval=5, wsl_distro=None):
    """Sample the GPU for a bounded period and report the peak.

    Peak VRAM is the number that decides whether a configuration fits in 16 GB,
    and it is not visible in an average.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    samples, deadline = [], time.monotonic() + seconds
    with open(out_path, "a", encoding="utf-8", newline="\n") as f:
        while True:
            s = nvidia_smi_sample(wsl_distro)
            if s is not None:
                samples.append(s)
                f.write(json.dumps(s) + "\n")
                f.flush()
                os.fsync(f.fileno())
            if time.monotonic() >= deadline:
                break
            time.sleep(min(interval, max(0.0, deadline - time.monotonic())))
    if not samples:
        return {"verdict": "BLOCKED",
                "detail": f"BLOCKED: nvidia-smi{' via ' + wsl_distro if wsl_distro else ''} - no sample returned",
                "samples": 0}
    def peak(key):
        vals = [s[key] for s in samples if s.get(key) is not None]
        return max(vals) if vals else None

    return {"verdict": "PASS", "samples": len(samples),
            "peak_vram_used_MiB": peak("vram_used_MiB"),
            "vram_total_MiB": samples[-1]["vram_total_MiB"],
            "peak_gpu_util_pct": peak("gpu_util_pct"),
            "peak_temp_C": peak("temp_C"),
            "log": str(out_path)}


# --------------------------------------------------------------------------
# adapter registry, regression gate, rollback
# --------------------------------------------------------------------------

REGISTRY = ADAPTERS_DIR / "registry.json"


def _load_registry():
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    return {"schema": 1, "active": None, "adapters": []}


def _save_registry(reg):
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def register_adapter(adapter_id, base_model, dataset, dataset_version, dataset_sha256,
                     adapter_path=None, train_log=None, notes=None, status="candidate"):
    """Record an adapter. Refuses a duplicate id; an adapter's identity has to
    stay attached to the exact data and base model that produced it."""
    reg = _load_registry()
    if any(a["id"] == adapter_id for a in reg["adapters"]):
        raise RecordRejected(f"{adapter_id}: already registered; use a new id, never reuse one")
    entry = {
        "id": adapter_id, "registered_at": now_iso(), "status": status,
        "base_model": base_model,
        "dataset": {"name": dataset, "version": dataset_version, "sha256": dataset_sha256},
        "adapter_path": str(adapter_path) if adapter_path else None,
        "adapter_sha256": (sha256_file(adapter_path)
                           if adapter_path and Path(adapter_path).is_file() else None),
        "train_log_sha256": (sha256_file(train_log)
                             if train_log and Path(train_log).is_file() else None),
        "eval": None, "notes": notes, "history": [{"at": now_iso(), "event": "registered"}],
    }
    reg["adapters"].append(entry)
    _save_registry(reg)
    return entry


def _entry(reg, adapter_id):
    for a in reg["adapters"]:
        if a["id"] == adapter_id:
            return a
    raise RecordRejected(f"{adapter_id}: not in the registry")


def regression_gate(candidate_scores, baseline_scores, tolerance=0.0, required=None):
    """Compare per-capability scores and return the project's verdict.

    A drop beyond tolerance on any capability is a regression even when the
    mean improves: the point of per-capability scoring is that an average hides
    exactly the trade the gate exists to catch. Missing baselines are reported
    as unmeasured rather than passed.
    """
    regressions, improvements, unmeasured = [], [], []
    for cap in sorted(set(candidate_scores) | set(baseline_scores) | set(required or [])):
        new = candidate_scores.get(cap)
        old = baseline_scores.get(cap)
        if new is None or old is None:
            unmeasured.append(cap)
            continue
        delta = new - old
        if delta < -abs(tolerance):
            regressions.append({"capability": cap, "baseline": old, "candidate": new,
                                "delta": round(delta, 6)})
        elif delta > abs(tolerance):
            improvements.append({"capability": cap, "baseline": old, "candidate": new,
                                 "delta": round(delta, 6)})
    if regressions:
        verdict = "FAIL"
    elif unmeasured:
        verdict = "PARTIAL"
    else:
        verdict = "PASS"
    return {"verdict": verdict, "regressions": regressions,
            "improvements": improvements, "unmeasured": unmeasured,
            "tolerance": tolerance}


def record_eval(adapter_id, scores, dataset_version=None, baseline_id=None, tolerance=0.0):
    """Attach eval scores to an adapter and gate it against the active baseline.

    Accepting an adapter does not activate it. Activation is `activate`, a
    separate deliberate step, so that a good score never moves production on
    its own.
    """
    reg = _load_registry()
    entry = _entry(reg, adapter_id)
    baseline_id = baseline_id or reg.get("active")
    baseline = {}
    if baseline_id:
        b = _entry(reg, baseline_id)
        baseline = (b.get("eval") or {}).get("scores") or {}

    gate = regression_gate(scores, baseline, tolerance=tolerance)
    entry["eval"] = {"at": now_iso(), "scores": scores, "dataset_version": dataset_version,
                     "baseline": baseline_id, "gate": gate}
    entry["status"] = {"PASS": "accepted", "PARTIAL": "accepted-partial",
                       "FAIL": "rejected"}[gate["verdict"]]
    entry["history"].append({"at": now_iso(), "event": "evaluated",
                             "verdict": gate["verdict"], "status": entry["status"]})
    _save_registry(reg)
    return entry


def activate(adapter_id, force=False):
    """Point `active` at an adapter. Refuses a rejected one unless forced, and
    records the force in its history so the decision stays visible."""
    reg = _load_registry()
    entry = _entry(reg, adapter_id)
    if entry["status"] == "rejected" and not force:
        raise RecordRejected(
            f"{adapter_id}: status is 'rejected' ({(entry.get('eval') or {}).get('gate', {}).get('regressions')});"
            " pass force=True to activate anyway")
    previous = reg.get("active")
    reg["active"] = adapter_id
    entry["history"].append({"at": now_iso(), "event": "activated",
                             "previous_active": previous, "forced": bool(force)})
    _save_registry(reg)
    return {"active": adapter_id, "previous_active": previous, "forced": bool(force)}


def rollback(to_adapter_id=None):
    """Return `active` to an earlier adapter, or to none at all.

    Nothing is deleted: the adapter being rolled away from keeps its files and
    its verdict, because a failed experiment is evidence.
    """
    reg = _load_registry()
    previous = reg.get("active")
    if to_adapter_id is None:
        candidates = [a for a in reg["adapters"]
                      if a["status"].startswith("accepted") and a["id"] != previous]
        if not candidates:
            reg["active"] = None
            _save_registry(reg)
            return {"active": None, "previous_active": previous,
                    "note": "no accepted adapter to fall back to; active cleared, base model only"}
        to_adapter_id = candidates[-1]["id"]
    entry = _entry(reg, to_adapter_id)
    reg["active"] = to_adapter_id
    entry["history"].append({"at": now_iso(), "event": "rolled-back-to",
                             "from_active": previous})
    if previous:
        prev = _entry(reg, previous)
        prev["status"] = "rolled-back"
        prev["history"].append({"at": now_iso(), "event": "rolled-back-from",
                                "to": to_adapter_id})
    _save_registry(reg)
    return {"active": to_adapter_id, "previous_active": previous}


def registry_status():
    reg = _load_registry()
    return {"active": reg.get("active"),
            "count": len(reg["adapters"]),
            "adapters": [{"id": a["id"], "status": a["status"],
                          "dataset": f"{a['dataset']['name']}@v{a['dataset']['version']}",
                          "gate": (a.get("eval") or {}).get("gate", {}).get("verdict")}
                         for a in reg["adapters"]]}
