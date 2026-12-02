import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .config import ROOT
from .evaluator import declared_tests

TASKS_DIR = ROOT / "tasks"


@dataclass
class Task:
    task_id: str
    dir: Path
    data: dict

    @property
    def test_file(self):
        return self.data["test_file"]

    @property
    def exports(self):
        return self.data["contract"]["exports"]

    @property
    def solution_name(self):
        return self.data["contract"].get("filename", "solution.js")

    def test_source(self):
        return (self.dir / self.test_file).read_text(encoding="utf-8")

    def expected_tests(self):
        return declared_tests(self.test_source())

    def file_hash(self, rel):
        return hashlib.sha256((self.dir / rel).read_bytes()).hexdigest()[:16]


def load_tasks(split="train", ids=None):
    base = TASKS_DIR / split
    tasks = []
    for tj in sorted(base.glob("*/task.json")):
        data = json.loads(tj.read_text(encoding="utf-8"))
        if data.get("split") != split:
            raise SystemExit(f"{tj}: split field '{data.get('split')}' does not match folder '{split}'")
        if ids and data["task_id"] not in ids:
            continue
        tasks.append(Task(data["task_id"], tj.parent, data))
    if ids:
        missing = set(ids) - {t.task_id for t in tasks}
        if missing:
            raise SystemExit(f"tasks not found in split '{split}': {sorted(missing)}")
    return tasks


SYSTEM_PROMPT = (
    "You are a careful JavaScript developer. Write CommonJS code for Node.js 22 with no "
    "external packages. Reply with exactly one ```javascript code block containing the "
    "complete contents of {filename}, which must export {exports} via module.exports. "
    "Do not include tests or usage examples in the code block."
)


def build_messages(task):
    system = SYSTEM_PROMPT.format(
        filename=task.solution_name,
        exports=", ".join(f"`{e}`" for e in task.exports),
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": task.data["instruction"]},
    ]


def prompt_hash(messages):
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
