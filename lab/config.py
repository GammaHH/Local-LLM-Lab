import json
import os
import stat
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "configs" / "lab.json"


def load_config(path=None):
    p = Path(path) if path else DEFAULT_CONFIG
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict):
        raise ValueError("expected harness configuration object")
    cfg["_path"] = str(p)
    return cfg


def student_config(cfg, name):
    try:
        return cfg["students"][name]
    except KeyError:
        raise SystemExit(f"unknown student '{name}'; known: {', '.join(cfg['students'])}")


DEFAULT_ROOTS = {
    "models": "models", "data": "data", "artifacts": "artifacts",
    "experiments": "experiments", "logs": "logs", "manifests": "environment/manifests",
    "adapters": "adapters",
}


def default_home():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Local-LLM-Lab"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Local-LLM-Lab"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "local-llm-lab"


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def local_search_path():
    """Ignore relative and network PATH entries for offline executable discovery."""
    entries = []
    for raw in os.get_exec_path():
        path = Path(raw)
        if not path.is_absolute() or raw.startswith(("//", "\\\\")):
            continue
        if os.name == "nt":
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
                continue
        entries.append(raw)
    return os.pathsep.join(entries)


def local_path(value, *, file=False):
    """Reject redirects before resolving. Never create anything during validation."""
    if isinstance(value, str) and value.startswith(("//", "\\\\")):
        raise ValueError("network paths are unsupported")
    path = Path(value)
    if (not path.is_absolute() or ".." in path.parts or str(path).startswith(("//", "\\\\"))
            or path.is_reserved() or path == Path(path.anchor)):
        raise ValueError("expected an absolute local path below a volume root")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
            raise ValueError("unavailable or non-local drive")
        if any(any(c in s for c in ':*?"<>|') or not s.isprintable()
               or s.endswith((" ", ".")) or Path(s).is_reserved()
               for s in path.parts[1:]):
            raise ValueError("invalid storage component")
    for part in [*reversed(path.parents), path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("redirected storage")
        if file and part == path:
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("unsafe local file")
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError("expected directory")
        elif (part / ".git").exists():
            raise ValueError("storage inside a checkout")
    resolved = path.resolve()
    if overlaps(resolved, ROOT):
        raise ValueError("storage overlaps repository")
    return resolved


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate configuration field")
    return obj


@dataclass(frozen=True)
class Instance:
    home: Path
    instance_id: str | None
    profile: str
    roots: dict

    def require_storage(self):
        if not self.instance_id:
            raise ValueError("instance-init required")
        for path in self.roots.values():
            if not local_path(path).is_dir():
                raise ValueError("missing storage, rerun instance-init")


def instance(home=None, overrides=None):
    if home is None:
        home = os.environ.get("LLMLAB_HOME")
    home = local_path(default_home() if home is None else home)
    config = local_path(home / "instance.json", file=True)
    identity = None
    profile = "cpu-first"
    roots = DEFAULT_ROOTS.copy()
    if config.exists():
        with config.open("rb") as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError("configuration too large")
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        if (not isinstance(doc, dict) or set(doc) != {"schema_version", "instance_id", "profile", "roots"}
                or type(doc["schema_version"]) is not int or doc["schema_version"] != 1
                or doc["profile"] != profile or not isinstance(doc["roots"], dict)
                or set(doc["roots"]) - roots.keys()):
            raise ValueError("unsupported instance configuration")
        identity = doc["instance_id"]
        if not isinstance(identity, str) or uuid.UUID(identity).version != 4 or str(uuid.UUID(identity)) != identity:
            raise ValueError("invalid instance identity")
        roots.update(doc["roots"])
    locations = {"config": config}
    for key, raw in roots.items():
        if (not isinstance(raw, str) or not raw.strip() or ".." in Path(raw).parts
                or (Path(raw).anchor and not Path(raw).is_absolute())):
            raise ValueError("invalid storage root")
        value = (overrides or {}).get(key)
        if value is None and key in ("data", "adapters"):
            value = os.environ.get("LLMLAB_DATA_ROOT" if key == "data" else "LLMLAB_ADAPTER_ROOT")
        configured = raw if Path(raw).is_absolute() else home / raw
        path = local_path(configured if value is None else value)
        if any(overlaps(path, other) for other in locations.values()):
            raise ValueError("overlapping storage roots")
        locations[key] = path
    del locations["config"]
    return Instance(home, identity, profile, locations)


def initialize(home=None, overrides=None):
    current = instance(home, overrides)
    current.home.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in current.roots.values():
        local_path(path).mkdir(mode=0o700, parents=True, exist_ok=True)
    if not current.instance_id:
        # Publish a fully flushed document without replacing a concurrent winner.
        doc = dict(schema_version=1, instance_id=str(uuid.uuid4()),
                   profile=current.profile, roots=DEFAULT_ROOTS)
        with tempfile.NamedTemporaryFile(dir=current.home, delete=False, prefix=".initializing-") as tmp:
            tmp.write((json.dumps(doc, indent=2) + "\n").encode())
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, current.home / "instance.json")
        finally:
            Path(tmp.name).unlink()
    result = instance(current.home, overrides)
    result.require_storage()
    return result
