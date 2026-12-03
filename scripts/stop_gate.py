"""Entry point for the Stop/SubagentStop hook.

Thin by design: the generic logic is in lab/stop_gate_core.py and the
project-specific acceptance conditions are in configs/stop-gate.json. Porting
this gate to another project means copying the core and writing one JSON file.

See docs/STOP-GATE.md for installation and migration.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab import stop_gate_core

ADAPTER = Path(os.environ.get("LLMLAB_STOP_GATE_ADAPTER",
                              ROOT / "configs" / "stop-gate.json"))


def load_adapter(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


if __name__ == "__main__":
    try:
        adapter = load_adapter(ADAPTER)
    except Exception as e:
        # A gate that cannot read its own configuration must not block work.
        print(json.dumps({}))
        sys.stderr.write(f"stop gate: adapter unreadable: {e}\n")
        sys.exit(0)
    sys.exit(stop_gate_core.run(adapter, ROOT))
