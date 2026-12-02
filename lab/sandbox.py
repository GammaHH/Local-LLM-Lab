"""Runs a candidate solution against a task's hidden tests.

docker mode (default): node:22-alpine, no network, read-only root, memory/CPU/pid
limits, non-root user, task files mounted read-only. local mode runs node on the
host and is only meant for validating human-written reference/mutant code; the
caller must opt in explicitly."""

import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

SANDBOX_OK = "OK"
SANDBOX_TIMEOUT = "TIMEOUT"
SANDBOX_ERROR = "SANDBOX_ERROR"


@dataclass
class SandboxResult:
    status: str
    mode: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_s: float
    detail: dict = field(default_factory=dict)


def _prepare_workdir(task_dir, test_file, solution_code, solution_name):
    work = Path(tempfile.mkdtemp(prefix="lab-sbx-"))
    work.chmod(0o755)
    sol = work / solution_name
    sol.write_text(solution_code, encoding="utf-8")
    sol.chmod(0o644)
    dst = work / test_file
    shutil.copyfile(Path(task_dir) / test_file, dst)
    dst.chmod(0o644)
    return work


def docker_image_id(image):
    try:
        out = subprocess.run(
            ["docker", "image", "inspect", "-f", "{{.Id}}", image],
            capture_output=True, text=True, timeout=30,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def run_tests(task_dir, test_file, solution_code, sandbox_cfg, mode=None,
              solution_name="solution.js"):
    mode = mode or sandbox_cfg.get("mode", "docker")
    timeout_s = float(sandbox_cfg.get("timeout_s", 60))
    work = _prepare_workdir(task_dir, test_file, solution_code, solution_name)
    node_args = ["node", "--test", "--test-reporter=tap", test_file]
    name = None
    if mode == "docker":
        name = "lab-sbx-" + uuid.uuid4().hex[:12]
        cmd = [
            "docker", "run", "--rm", "--name", name,
            "--network", "none",
            "--memory", str(sandbox_cfg.get("memory", "256m")),
            "--cpus", str(sandbox_cfg.get("cpus", "1")),
            "--pids-limit", str(sandbox_cfg.get("pids_limit", 64)),
            "--read-only", "--tmpfs", "/tmp:rw,size=16m",
            "--security-opt", "no-new-privileges",
            "--user", "node",
            "-v", f"{work}:/work:ro", "-w", "/work",
            sandbox_cfg.get("image", "node:22-alpine"),
            *node_args,
        ]
        cwd = None
        mode_label = "docker"
    elif mode == "local":
        cmd = node_args
        cwd = str(work)
        mode_label = "local-unsandboxed"
    else:
        raise ValueError(f"unknown sandbox mode: {mode}")

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout_s)
        dur = time.perf_counter() - t0
        rc = proc.returncode
        # docker itself failed (daemon down, image missing, bad flags): 125-127
        if mode == "docker" and rc is not None and rc >= 125:
            status = SANDBOX_ERROR
        else:
            status = SANDBOX_OK
        return SandboxResult(status, mode_label, rc, proc.stdout, proc.stderr, round(dur, 3))
    except subprocess.TimeoutExpired as e:
        dur = time.perf_counter() - t0
        if name:
            subprocess.run(["docker", "kill", name], capture_output=True, timeout=30)
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return SandboxResult(SANDBOX_TIMEOUT, mode_label, None, out, "", round(dur, 3),
                             {"timeout_s": timeout_s})
    except FileNotFoundError as e:
        return SandboxResult(SANDBOX_ERROR, mode_label, None, "", str(e), 0.0,
                             {"reason": "executable not found"})
    finally:
        shutil.rmtree(work, ignore_errors=True)
