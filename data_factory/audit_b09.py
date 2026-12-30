"""Read the frozen archive in memory. Only aggregate metadata goes to stdout."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

EXPECTED = dict(train=797, validation=118, test=116, benchmark=111, quarantine=96, rejected=9)
FIELDS = set("""id project domain category difficulty instruction input reference_answer
explanation source_references verification_method verification_status expected_behavior
failure_modes evaluation_criteria dataset_split concept_group case_family verification_log""".split())
BENCH = {"v1/test.jsonl": 88, "additions/b03.jsonl": 19, "additions/b04.jsonl": 4}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_files(path):
    with ZipFile(path) as z:
        require(len(z.infolist()) == 40 and sum(i.file_size for i in z.infolist()) < 32 << 20,
                "Unexpected b09 archive size")
        files = {n.removeprefix("b09-dataset/"): z.read(n) for n in z.namelist()}
    sums = files.pop("SHA256SUMS").decode().splitlines()
    actual = {n: sha256(data).hexdigest() for n, data in files.items()}
    require(len(sums) == len(files) == 39 and
            {n: h for h, n in (line.split("  ", 1) for line in sums)} == actual,
            "Checksum inventory mismatch")
    return files, actual


def audit(path):
    files, hashes = read_files(path)
    summary = json.loads(files["datasets/build-summary.json"])
    require(summary["batches"] == [f"b{i:02}" for i in range(1, 10)], "Unexpected batches")
    bench = json.loads(files["datasets/benchmark/manifest.json"])
    expected_files = {"datasets/rejected/rejected.jsonl": ("rejected", None)}
    for name, count in BENCH.items():
        key = "datasets/benchmark/" + name
        meta = bench["v1"] if name.startswith("v1/") else bench["additions"][Path(name).stem]
        require(meta["sha256"] == hashes[key] and len(files[key].splitlines()) == count == meta["items"], key)
        expected_files[key] = ("benchmark", None)
    for domain in summary["domains"]:
        base = f"datasets/{domain}/"
        manifest = json.loads(files[base + "manifest.json"])
        for name, digest in manifest["files_sha256"].items():
            require(hashes[base + name] == digest, "Domain manifest mismatch")
            split = "quarantine" if name == "isolation_unverified.jsonl" else Path(name).stem
            require(split in ("train", "validation", "test", "quarantine"), "Unknown split")
            expected_files[base + name] = (split, domain)
    require(set(expected_files) == {n for n in files if n.endswith(".jsonl")}, "Unclassified files")
    counts, quarantine, ids = Counter(), Counter(), set()
    domains, categories, verification, answers = (defaultdict(Counter) for _ in range(4))
    groups, prompts, families = (defaultdict(set) for _ in range(3))
    for name, (split, domain) in expected_files.items():
        for line in files[name].splitlines():
            row = json.loads(line)
            counts[split] += 1
            if split == "rejected":
                continue
            require(FIELDS <= row.keys() and row["id"] and row["id"] not in ids, "Schema or ID error")
            require(row["source_references"] and row["concept_group"], "Incomplete provenance")
            ids.add(row["id"])
            require(row["domain"] in summary["domains"] and domain in (None, row["domain"]), "Domain mismatch")
            domains[row["domain"]][split] += 1
            raw = row["dataset_split"]
            isolated = row.get("evaluation_status") == "ISOLATION_UNVERIFIED"
            if split == "quarantine":
                require(isolated and raw in ("validation", "test"), "Invalid quarantine")
                quarantine[raw] += 1
            else:
                require(not isolated and raw == split, "Invalid formal split")
            categories[row["category"]][split] += 1
            verification[row["verification_status"]][split] += 1
            answers[row["answer_type"]][split] += 1
            groups[row["concept_group"]].add(split)
            families[row["domain"], row["case_family"]].add(split)
            prompts[row["instruction"].strip(), row["input"].strip()].add(split)
    require(counts == EXPECTED, "Split count mismatch")
    for domain, data in summary["domains"].items():
        require(domains[domain]["quarantine"] == data.get("isolation_unverified", 0), "Quarantine mismatch")
        for split, count in data["splits"].items():
            original = sum(json.loads(line)["dataset_split"] == split for line in
                           files.get(f"datasets/{domain}/isolation_unverified.jsonl", b"").splitlines())
            require(domains[domain][split] + original == count, "Summary mismatch")

    def overlaps(index):
        return Counter("+".join(sorted(parts)) for parts in index.values() if len(parts) > 1)

    return dict(archive_sha256=sha256(path.read_bytes()).hexdigest(), checked_files=len(files),
                batches=summary["batches"], counts=counts, domains=domains, unique_ids=len(ids),
                benchmark=BENCH, quarantine_original=quarantine, categories=categories,
                verification_labels=verification, answer_types=answers, concept_groups=len(groups),
                cross_split_families=overlaps(families), cross_split_groups=overlaps(groups), cross_split_prompts=overlaps(prompts),
                duplicate_prompt_excess=len(ids) - len(prompts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    result = audit(parser.parse_args().archive)
    print(json.dumps(result, indent=2, sort_keys=True))
    if result["cross_split_groups"] or result["cross_split_prompts"]:
        raise SystemExit(1)
