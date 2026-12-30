"""Run only reviewed Lab JavaScript tasks locally. This is not a sandbox."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def check(folder):
    task = json.loads((folder / "task.json").read_text(encoding="utf-8"))
    mutants = [m["file"] for m in task["mutants"]]
    for name in [task["reference"], *mutants]:
        with tempfile.TemporaryDirectory() as tmp:
            work = shutil.copytree(folder, Path(tmp) / "task")
            # Keep relative imports anchored at the original module.
            (work / "solution.js").write_text(
                f"module.exports = require({json.dumps('./' + name)});\n", encoding="utf-8")
            run = subprocess.run(["node", "--test", "--test-reporter=tap", task["test_file"]],
                                 cwd=work, text=True, capture_output=True, timeout=60)
            cases = re.findall(r"^(?:not )?ok \d+ - (.+)$", run.stdout, re.M)
            failed = re.findall(r"^not ok \d+ - (.+)$", run.stdout, re.M)
            if name == task["reference"]:
                baseline = cases
                valid = cases and not failed and run.returncode == 0
            else:
                valid = cases == baseline and failed and run.returncode == 1
            if not valid or re.search(r"^# (?:skipped|todo|cancelled) [1-9]", run.stdout, re.M):
                raise RuntimeError(f"{folder.name}/{name}: invalid run or surviving mutant")
            print(folder.name, name, len(cases), "tests,", len(failed), "failed")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "tasks/train"
    for task_id in ("graph.batch-0001", "js.core-0001", "vault.shortfall-0001"):
        check(root / task_id)
