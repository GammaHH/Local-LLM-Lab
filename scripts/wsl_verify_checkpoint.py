"""Verify a downloaded checkpoint against the Hub's recorded hashes.

A snapshot_download that exits 0 says the transfer finished, not that the bytes
are right. The Hub records an LFS sha256 for each large file; this compares
against it. Where a file has no LFS oid recorded, that is reported as
unverified rather than quietly treated as a pass.
"""
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

REPO = os.environ.get("MIMO_REPO", "XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B")
REV = os.environ["MIMO_REV"]
DEST = Path(os.environ["MIMO_DEST"])


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


url = f"https://huggingface.co/api/models/{REPO}/revision/{REV}?blobs=true"
with urllib.request.urlopen(url, timeout=60) as r:
    meta = json.load(r)

print(f"repo={meta['id']}")
print(f"sha={meta['sha']}")
if meta["sha"] != REV:
    print(f"FAIL: hub returned revision {meta['sha']}, expected {REV}")
    sys.exit(1)

checked = mismatched = unverified = missing = 0
total_bytes = 0
for s in sorted(meta.get("siblings", []), key=lambda x: x["rfilename"]):
    rel = s["rfilename"]
    p = DEST / rel
    if not p.exists():
        print(f"MISSING {rel}")
        missing += 1
        continue
    size = p.stat().st_size
    total_bytes += size
    expected_size = s.get("size")
    if expected_size is not None and size != expected_size:
        print(f"SIZE-MISMATCH {rel}: {size} on disk vs {expected_size} recorded")
        mismatched += 1
        continue
    oid = ((s.get("lfs") or {}) or {}).get("oid") or (s.get("lfs") or {}).get("sha256")
    if not oid:
        unverified += 1
        continue
    got = sha256(p)
    if got == oid:
        checked += 1
        print(f"OK   {rel}  {size/1e9:.3f} GB")
    else:
        mismatched += 1
        print(f"HASH-MISMATCH {rel}: {got} != {oid}")

print(f"hash_verified={checked}")
print(f"no_recorded_hash={unverified}")
print(f"mismatched={mismatched}")
print(f"missing={missing}")
print(f"total_on_disk_GB={total_bytes/1e9:.3f}")
verdict = "PASS" if (mismatched == 0 and missing == 0 and checked > 0) else "FAIL"
print(f"VERDICT={verdict}")
sys.exit(0 if verdict == "PASS" else 1)
