import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

RUNS_DIR = ROOT / "runs"


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git_state():
    def git(*args):
        try:
            r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10)
            return r.stdout.strip() if r.returncode == 0 else None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}


class RunLog:
    def __init__(self, kind, student):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.run_id = f"{stamp}-{kind}-{student}"
        self.dir = RUNS_DIR / self.run_id
        self.dir.mkdir(parents=True, exist_ok=False)
        self.attempts_path = self.dir / "attempts.jsonl"

    def write_json(self, name, obj):
        with open(self.dir / name, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    def append(self, record):
        with open(self.attempts_path, "a", encoding="utf-8") as f:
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
