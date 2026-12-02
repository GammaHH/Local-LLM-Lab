import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "configs" / "lab.json"


def load_config(path=None):
    p = Path(path) if path else DEFAULT_CONFIG
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["_path"] = str(p)
    return cfg


def student_config(cfg, name):
    try:
        return cfg["students"][name]
    except KeyError:
        raise SystemExit(f"unknown student '{name}'; known: {', '.join(cfg['students'])}")
