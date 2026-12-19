import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, _unique, instance, local_path, local_search_path

# Optional injection for isolated harness tests. Never default to the source tree.
RUNS_DIR = None


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git_state():
    executable = shutil.which("git.exe" if os.name == "nt" else "git", path=local_search_path())

    def git(*args):
        if not executable:
            return None
        try:
            r = subprocess.run([executable, "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                               cwd=ROOT, capture_output=True, timeout=10,
                               env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"})
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    head = re.fullmatch(rb"([a-f0-9]{40}(?:[a-f0-9]{24})?)\r?\n", git("rev-parse", "HEAD") or b"")
    commit = head[1].decode("ascii") if head else None
    dirty = porcelain_dirty(git("status", "--porcelain=v1", "-z")) if commit else None
    return {"commit": commit, "dirty": dirty,
            "state": "unknown" if dirty is None else "dirty" if dirty else "clean"}


def porcelain_dirty(output):
    if output == b"":
        return False
    if not output or not output.endswith(b"\0"):
        return None
    entries = iter(output[:-1].split(b"\0"))
    conflicts = {b"DD", b"AU", b"UD", b"UA", b"DU", b"AA", b"UU"}
    for entry in entries:
        xy = entry[:2]
        if len(entry) < 4 or entry[2:3] != b" ":
            return None
        if xy in conflicts or xy in (b"??", b"!!"):
            continue
        if xy == b"  " or xy[:1] not in b" MTADRC" or xy[1:] not in b" MTADRC":
            return None
        if (b"R" in xy or b"C" in xy) and not next(entries, b""):
            return None
    return True


M1_ARTIFACTS = ("meta.json", "attempts.jsonl", "summary.json", "report.md")


class SourceRejected(ValueError):
    """A private M1 source failed verification. Messages contain reason codes only."""


def _artifact(folder, name):
    with local_path(folder / name, file=True).open("rb") as stream:
        payload = stream.read(64 * 1024 * 1024 + 1)
    if not payload or len(payload) > 64 * 1024 * 1024:
        raise SourceRejected("artifact_size")
    return payload


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _json(payload):
    def invalid_constant(_value):
        raise ValueError("non-finite JSON")
    return json.loads(payload.decode("utf-8"), object_pairs_hook=_unique, parse_constant=invalid_constant)


def complete_m1(run, invocation):
    hashes = {name: _digest(_artifact(run.dir, name)) for name in M1_ARTIFACTS}
    run.write_json("completion.json", {"version": 1, "run_id": run.run_id,
                                      "invocation_id": invocation, "sha256": hashes})


def read_m1(path, experiment_root, paired):
    try:
        folder = local_path(path)
        if folder.parent != experiment_root:
            raise SourceRejected("source_location")
        completion = _json(_artifact(folder, "completion.json"))
        if (type(completion["version"]) is not int or completion["version"] != 1
                or completion["run_id"] != folder.name
                or not re.fullmatch(r"[0-9a-f]{32}", completion["invocation_id"])):
            raise SourceRejected("completion_identity")
        if paired and paired != (completion["invocation_id"], completion["run_id"]):
            raise SourceRejected("invocation_mismatch")
        payloads = {name: _artifact(folder, name) for name in M1_ARTIFACTS}
        if completion["sha256"] != {name: _digest(data) for name, data in payloads.items()}:
            raise SourceRejected("artifact_integrity")
        meta = _json(payloads["meta.json"])
        summary = _json(payloads["summary.json"])
        if (meta["run_id"] != folder.name or summary["run_id"] != folder.name
                or meta["invocation_id"] != completion["invocation_id"] or meta["kind"] != "m1"
                or summary["status"] != "COMPLETED"):
            raise SourceRejected("source_identity_or_status")
        attempts = payloads["attempts.jsonl"]
        if not attempts.endswith(b"\n"):
            raise SourceRejected("attempt_format")
        records = [_json(line) for line in attempts[:-1].split(b"\n")]
        reference = {"mode": "paired" if paired else "historical", "run_id": folder.name,
                     "invocation_id": completion["invocation_id"],
                     "attempts_sha256": completion["sha256"]["attempts.jsonl"],
                     "model_digest": meta["model_digest"]}
        return meta, records, reference
    except SourceRejected:
        raise
    except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError) as exc:
        raise SourceRejected("unverifiable_source") from exc


def run_identity(kind, student):
    if not all(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}", s) for s in (kind, student)):
        raise ValueError("invalid run component")
    return f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{student}-{uuid.uuid4().hex[:12]}"


class RunLog:
    def __init__(self, kind, student, root=None):
        if root is None:
            root = RUNS_DIR
        if root is None:
            current = instance()
            current.require_storage()
            root = current.roots["experiments"]
        self.run_id = run_identity(kind, student)
        self.dir = local_path(root) / self.run_id
        self.dir.mkdir(mode=0o700, exist_ok=False)
        self.attempts_path = self.dir / "attempts.jsonl"

    def write_json(self, name, obj):
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.json", name):
            raise ValueError("invalid log filename")
        with open(self.dir / name, "x", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())

    def append(self, record):
        with open(local_path(self.attempts_path, file=True), "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())


def load_attempts(run_dir):
    path = Path(run_dir) / "attempts.jsonl"
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def base_env():
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "git": git_state(),
        "started_at": now_iso(),
    }
