#!/usr/bin/env python3
"""Resumable, hash-verified downloads for the Q4D workstream.

Reads configs/q4d-artifacts.json. Every artifact is pinned (a Hub revision or a
release tag) and carries the publisher's SHA-256; a file counts as present only
when its own bytes hash to that value. A mismatch is kept, renamed, as evidence.

    python scripts/q4d_fetch.py [group ...]

Exit 0 only when every requested artifact verified.
"""
import hashlib
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "q4d-artifacts.json"
CHUNK = 8 * 1024 * 1024
FREE_FLOOR = 40 * 10**9  # never fill the model drive past this


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url, dest, size, digest, attempts=8):
    """Download url to dest, resuming a partial file. Returns the verdict."""
    dest = Path(dest)
    stamp = dest.with_name(dest.name + ".verified")
    if dest.exists() and stamp.exists() and stamp.read_text().strip() == digest:
        return "present"
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        part = dest
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if have >= size:
            break
        if shutil.disk_usage(dest.parent).free - (size - have) < FREE_FLOOR:
            return "BLOCKED: not enough free disk"
        req = urllib.request.Request(url, headers={"User-Agent": "generic-client"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                # A server that ignores Range would append the file to itself.
                mode = "ab" if have and resp.status == 206 else "wb"
                with open(part, mode) as out:
                    last = time.time()
                    for block in iter(lambda: resp.read(CHUNK), b""):
                        out.write(block)
                        if time.time() - last > 60:
                            last = time.time()
                            print(f"  {dest.name} {out.tell()/size:.0%}", flush=True)
        except (urllib.error.URLError, OSError) as exc:
            print(f"  attempt {attempt} failed: {exc}", flush=True)
            time.sleep(min(60, 5 * attempt))
    if not part.exists() or part.stat().st_size != size:
        return "BLOCKED: incomplete after retries"
    actual = sha256_file(part)
    if actual != digest:
        part.rename(dest.with_name(f"{dest.name}.badhash-{int(time.time())}"))
        return f"FAIL: sha256 {actual} != {digest}"
    if part != dest:
        part.replace(dest)
    stamp.write_text(digest)
    return "verified"


def main(argv):
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    groups = argv or list(config["groups"])
    results = []
    for name in groups:
        for item in config["groups"][name]["files"]:
            print(f"{name}: {item['dest']}", flush=True)
            verdict = fetch(item["url"], item["dest"], item["size"], item["sha256"])
            print(f"  -> {verdict}", flush=True)
            results.append({**item, "group": name, "verdict": verdict})
    out = ROOT / "reports" / f"q4d-fetch-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True)
    (out / "result.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    ok = all(r["verdict"] in ("verified", "present") for r in results)
    print(f"VERDICT={'PASS' if ok else 'FAIL'} evidence={out.name}/result.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
