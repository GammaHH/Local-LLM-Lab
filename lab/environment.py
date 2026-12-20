"""Local diagnostics. No service probes, model enumeration or implicit writes."""
import hashlib
import json
import os
import platform
import shutil
import sys
import uuid
from pathlib import Path

from . import __version__
from .config import local_path, local_search_path
from .runlog import git_state, now_iso

TOOLS = ("git", "node", "docker", "wsl", "nvidia-smi", "ollama", "llama-server")
STATES = {"PRESENT", "AVAILABLE", "UNAVAILABLE", "UNVERIFIED", "BLOCKED"}


def configuration_digest(cfg, current):
    # Placement and instance UUID are local provenance, independent of experiment settings.
    settings = {k: v for k, v in cfg.items() if not k.startswith("_")}
    doc = {"schema": 1, "profile": current.profile, "harness": settings}
    payload = json.dumps(doc, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _hardware():
    cpu = {"logical": os.cpu_count(), "architecture": platform.machine()}
    memory = None
    gpu = {"status": "UNVERIFIED"}
    if sys.platform == "win32":
        import ctypes
        import winreg
        # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("rest", ctypes.c_uint64 * 6)]

        sample = Memory()
        sample.length = ctypes.sizeof(sample)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(sample)):
            memory = sample.total
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                cpu["name"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
        # Display driver registrations are inventory only, never proof of CUDA readiness.
        devices = []
        try:
            display = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display) as key:
                for i in range(min(winreg.QueryInfoKey(key)[0], 256)):
                    name = winreg.EnumKey(key, i)
                    if name.isdecimal():
                        with winreg.OpenKey(key, name) as sub:
                            try:
                                devices.append(winreg.QueryValueEx(sub, "DriverDesc")[0])
                            except FileNotFoundError:
                                continue
            if devices:
                gpu = {"status": "PRESENT", "display_drivers": sorted(set(devices))}
        except OSError:
            gpu = {"status": "BLOCKED"}
    else:
        try:
            size, count = os.sysconf("SC_PAGE_SIZE"), os.sysconf("SC_PHYS_PAGES")
            if min(size, count) > 0:
                memory = size * count
        except (ValueError, OSError, AttributeError):
            pass
    return {"cpu": cpu, "ram_bytes": memory, "gpu": gpu}


def _tool(name):
    try:
        found = shutil.which(name + ".exe" if os.name == "nt" else name, path=local_search_path())
        if not found:
            return {"status": "UNAVAILABLE"}
        path = Path(found).resolve(strict=True)
        if not path.is_file():
            return {"status": "BLOCKED"}
        return {"status": "PRESENT", "executable": str(path), "readiness": "UNVERIFIED"}
    except (OSError, ValueError, RuntimeError):
        return {"status": "BLOCKED"}


def provenance(cfg, current):
    return {"harness_version": __version__, "configuration_sha256": configuration_digest(cfg, current),
            "platform": sys.platform, "python": platform.python_version(), "hardware": _hardware(),
            "captured_at": now_iso()}


def inspect_instance(cfg, current):
    tools = {name: _tool(name) for name in TOOLS}
    tools["python"] = {"status": "AVAILABLE", "executable": str(Path(sys.executable).resolve()),
                       "version": platform.python_version()}
    return {**provenance(cfg, current), "schema_version": 1, "git": git_state(),
            "instance": "INITIALIZED" if current.instance_id else "UNINITIALIZED",
            "profile": current.profile, "tools": tools,
            "storage": {k: {"path": str(p), "status": "PRESENT" if p.is_dir() else "UNAVAILABLE",
                            "writable": "UNVERIFIED"} for k, p in current.roots.items()}}


def public_summary(report):
    """Rebuild from fixed keys and closed enums. Never copy an arbitrary subtree."""
    def status(entry):
        value = entry.get("status") if isinstance(entry, dict) else None
        return value if type(value) is str and value in STATES else "BLOCKED"

    return {"schema_version": 1, "initialized": report["instance"] == "INITIALIZED",
            "tools": {name: status(report["tools"].get(name)) for name in (*TOOLS, "python")},
            "gpu": status(report["hardware"].get("gpu"))}


def save_manifest(current, report):
    current.require_storage()
    root = local_path(current.roots["manifests"])
    target = root / (now_iso().replace(":", "-") + "-" + uuid.uuid4().hex + ".json")
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    return target
