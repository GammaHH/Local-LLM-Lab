"""Process-wide run lock so only one model run executes at a time (sequential
execution; avoids two models competing for VRAM). The OS releases the lock if
the process dies, so a crash never leaves a stale lock behind."""

import sys
from pathlib import Path

from .config import local_path


def resource_lock():
    # Deliberately independent of LLMLAB_HOME, checkout and experiment settings.
    if sys.platform == "win32":
        base = Path.home() / "AppData/Local"
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path.home() / ".local/state"
    return base / "local-llm-lab-locks" / "model.run.lock"


class RunLock:
    def __init__(self, path=None):
        self.path = resource_lock() if path is None else Path(path)
        self.fh = None

    def __enter__(self):
        try:
            self.path = local_path(self.path, file=True)
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.fh = open(self.path, "a+b")
            if sys.platform == "win32":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, ValueError) as exc:
            if self.fh:
                self.fh.close()
            raise SystemExit("local run lock held or unavailable; refusing to run") from exc
        return self

    def __exit__(self, *exc):
        try:
            if sys.platform == "win32":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        finally:
            self.fh.close()
        return False
