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

from .config import ROOT, instance, local_path, local_search_path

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
                               cwd=ROOT, capture_output=True, text=True, timeout=10, errors="replace",
                               env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"})
            return r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    commit = git("rev-parse", "HEAD")
    if not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", commit or ""):
        commit = None
    changes = git("status", "--porcelain")
    dirty = bool(changes) if commit and changes is not None else None
    return {"commit": commit, "dirty": dirty,
            "state": "unknown" if dirty is None else "dirty" if dirty else "clean"}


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
