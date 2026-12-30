"""Read committed Lab assets, without executing them or emitting question text."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def inventory(revision):
    sha = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    paths = git("ls-tree", "-r", "--name-only", sha, "--", "tasks", "datasets",
                "agent-env/benchmarks").decode().splitlines()
    files = {}
    tasks = []
    prompts = {}

    def read(path):
        if path not in paths:
            raise ValueError(f"Missing tracked asset: {path}")
        raw = git("show", f"{sha}:{path}")
        files[path] = hashlib.sha256(raw).hexdigest()
        return raw

    for path in paths:
        if not path.endswith("/task.json") or not path.startswith("tasks/"):
            continue
        folder = PurePosixPath(path).parent
        task = json.loads(read(path))
        if (folder.name != task["task_id"] or folder.parent.name != task["split"]
                or any(t["task_id"] == task["task_id"] for t in tasks)):
            raise ValueError(f"Inconsistent or duplicate identity: {path}")
        for name in [task["reference"], task["test_file"], *(m["file"] for m in task["mutants"])]:
            read(str(folder / name))
        key = " ".join(task["instruction"].split()).casefold()
        if not key:
            raise ValueError(f"Empty instruction: {path}")
        prompts.setdefault(key, []).append(task["task_id"])
        tasks.append(dict(path=path, mutants=len(task["mutants"]),
                          **{k: task[k] for k in ("task_id", "split", "difficulty", "roles", "skill_id")}))

    for path in paths:
        if path.startswith("agent-env/benchmarks/") and path != "agent-env/benchmarks/summary.json":
            read(path)
    return {
        "source_commit": sha,
        "dataset_files": [p for p in paths if p.startswith("datasets/") and not p.endswith("/.gitkeep")],
        "lab_tasks": tasks,
        "duplicate_lab_instructions": [ids for ids in prompts.values() if len(ids) > 1],
        "benchmark_prompts": [p for p in files if PurePosixPath(p).match("task-prompt*.md")],
        "sha256": files,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="Local-LLM-Lab commit or ref")
    print(json.dumps(inventory(parser.parse_args().revision), indent=2, sort_keys=True))
