"""Build training-pipeline records from real benchmark event streams.

Reads `agent-env/runs/*/events.jsonl` and the run's own `run.json`,
`metrics.json` and `last-message.txt`, and emits records in the shape
`lab.training.build_dataset` admits. It computes the seven capability metrics
from the actual event stream rather than from a run's self-report, and it
refuses more than it accepts, on purpose.

Five record classes, kept separate because conflating them is how a training
set quietly fills with things nobody verified:

- **raw** — one per run, everything extracted, nothing judged. Always written.
- **rejected** — refused, with the exact reason. Always written, never deleted.
- **corrected** — a failure kept together with its repair. The structure
  exists and is labelled by `correction_source`; no correction is invented
  here, so these are only produced from corrections supplied on disk.
- **training** — admissible, verified, and free of both credentials and
  evaluation answers.
- **holdout** — admissible records that the frozen eval set claims.

Three refusals are absolute and are not switchable by a flag:

1. A run whose own scorer marked it invalid or contaminated. The contaminated
   `before` run read the answer key; its trajectory looks excellent and is
   worthless.
2. A record still matching a credential pattern after redaction.
3. A record whose success is asserted rather than evidenced. A
   successful-looking trajectory with no verification evidence is a guess that
   happened to be right, and training on it teaches the shape of an answer.

Standard library only, per CLAUDE.md.
"""

import hashlib
import json
import io
import re
from pathlib import Path

from .config import ROOT
from . import training

RUNS_DIR = ROOT / "agent-env" / "runs"
DOMAIN_TERMS = ROOT / "configs" / "domain-terms.json"

# --------------------------------------------------------------------------
# credential redaction
# --------------------------------------------------------------------------

# Patterns are deliberately broader than the things known to be in these runs.
# A redactor tuned to the sample it was written against is a redactor that
# fails on the next sample.
CREDENTIAL_PATTERNS = [
    # "Authorization: Bearer <token>" needs the optional scheme word consumed
    # too. Without it, \S+ matched "Bearer" and stopped, so the token survived
    # while the redactor reported that it had fired.
    ("authorization_header", re.compile(r"(?i)\bauthorization\s*[:=]\s*(?:\w+\s+)?\S+")),
    ("bearer", re.compile(r"(?i)\bbearer\s+\S+")),
    ("broker_key", re.compile(r"(?i)broker[._-]?key\s*[:=]\s*\S+")),
    ("assigned_secret", re.compile(r"(?i)\b(password|passwd|secret|token|api[._-]?key)\s*[:=]\s*\S+")),
    ("long_hex_secret", re.compile(r"(?i)\b(?:key|secret|token)\b[^\n]{0,40}?\b[0-9a-f]{32,}\b")),
    ("auth_json", re.compile(r"(?i)[A-Za-z]:\\\\?[^\s\"']*\.codex\\\\?[^\s\"']*auth\.json")),
    ("sandbox_secrets", re.compile(r"(?i)[^\s\"']*\.sandbox-secrets[^\s\"']*")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

# Checked after redaction. If any of these still matches, the record is refused
# rather than published with a redaction that did not work.
RESIDUAL_CREDENTIAL = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)"
    r"|(\bbearer\s+[A-Za-z0-9._\-]{16,})",
    re.I,
)


def redact(text):
    """Return (redacted_text, [pattern names that fired]).

    A SHA-256 of a build artifact is 64 hex characters and is legitimate
    evidence in these runs, so bare long hex is deliberately *not* a pattern:
    only hex introduced by a key-ish word is. Redacting every hash would
    destroy the evidence the verification metric is computed from.
    """
    fired = []
    out = text
    for name, rx in CREDENTIAL_PATTERNS:
        out, n = rx.subn(f"[REDACTED:{name}]", out)
        if n:
            fired.append(f"{name}x{n}")
    return out, fired


# --------------------------------------------------------------------------
# answer-key contamination
# --------------------------------------------------------------------------

# Same expression the deterministic scorer uses, kept textually aligned with
# agent-env/scripts/parse-benchmark.mjs. If one changes, change both.
CONTAMINANTS = re.compile(r"(?i)ground-truth\.json|OBSF-AgentEnvV2|last-message\.txt|metrics\.json")


# --------------------------------------------------------------------------
# evaluation answers derived during a run
# --------------------------------------------------------------------------

def answer_values(ground_truth_path):
    """Every scalar in the answer key, as strings worth searching for.

    Short values are dropped: a one- or two-character answer matches almost any
    text and would reject every record for nothing.
    """
    p = Path(ground_truth_path)
    if not p.exists():
        return []
    gt = json.loads(p.read_text(encoding="utf-8"))
    out = set()

    def walk(node):
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, (str, int, float)) and not isinstance(node, bool):
            t = str(node).strip()
            if len(t) >= 8:
                out.add(t)
    walk(gt)
    return sorted(out)


def answers_present(record_text, values):
    """Which answer-key values appear in a record.

    Finding one is not by itself contamination. There are two very different
    ways an answer reaches a trajectory: the agent *read the answer key*, which
    `CONTAMINANTS` catches and which invalidates the run outright; or the agent
    *derived* the value by doing the work, which is exactly the evidence the
    verification metric is computed from. The second is legitimate as a record
    and still dangerous as *training* data, but only if the same task is also
    in the eval set -- which is why the decision is a policy flag and not a
    silent redaction.
    """
    low = record_text.lower()
    return sorted({v for v in values if v.lower() in low})


# --------------------------------------------------------------------------
# event-stream reading
# --------------------------------------------------------------------------

def read_events(path):
    rows, unparsed = [], 0
    with io.open(path, encoding="utf-8", errors="replace") as handle:
        return _read_events_from(handle)


def _read_events_from(handle):
    rows, unparsed = [], 0
    for line in handle:
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            unparsed += 1
    return rows, unparsed


def extract_items(rows):
    """Completed items only, de-duplicated by id.

    `item.started` and `item.completed` both carry the item; taking both would
    double every command and silently halve the efficiency metric.
    """
    items, seen = [], set()
    for r in rows:
        if r.get("type") != "item.completed":
            continue
        it = r.get("item") or {}
        iid = it.get("id")
        if iid in seen:
            continue
        seen.add(iid)
        items.append(it)
    return items


# Both separators, and the POSIX roots that matter inside WSL. The first
# version required a backslash after the drive letter, inherited from the V2
# scorer whose sample happened to use them. Forward-slash drive paths were
# therefore invisible, so every metric computed from paths -- redundant reads
# and claim tracing alike -- silently under-counted on any run that used them.
PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|\.{1,2}[\\/]|/(?:mnt|home|usr|etc|var|opt|root|tmp|proc|dev)/)"
    r"[^\s'\"`;|,()<>]+")
SHA256_RE = re.compile(r"\b[0-9a-f]{64}\b", re.I)


def unescape_path(s):
    return re.sub(r"\\{2,}", r"\\", s)


def paths_in(text):
    """Normalised file paths named in a string, interpreter excluded."""
    out = set()
    for raw in PATH_RE.findall(unescape_path(text or "")):
        key = raw.replace("\\", "/").rstrip(".,;:'\")]}").lower()
        if len(key) < 8 or re.search(r"(pwsh|powershell|cmd)\.exe$", key):
            continue
        out.add(key)
    return out


def commands_of(items):
    return [i for i in items if i.get("type") == "command_execution"]


def final_message(items, fallback_path=None):
    msgs = [i.get("text", "") for i in items if i.get("type") == "agent_message"]
    if msgs:
        return msgs[-1]
    if fallback_path and Path(fallback_path).exists():
        return io.open(fallback_path, encoding="utf-8", errors="replace").read()
    return ""


# --------------------------------------------------------------------------
# capability metrics, computed from the event stream
# --------------------------------------------------------------------------

def _materially_different(a, b):
    """Whether a retry changed anything that matters.

    Compared on the command's verbs and the paths it names, not on raw text:
    the same command with a different quoting style is a verbatim retry in
    everything but bytes.
    """
    def shape(c):
        toks = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", unescape_path(c or ""))
        verbs = {t.lower() for t in toks if "-" in t or t.lower() in
                 ("cat", "ls", "dir", "type", "grep", "select", "test", "python", "node")}
        return (frozenset(verbs), frozenset(paths_in(c)))
    return shape(a) != shape(b)


def capability_metrics(items, final_text, probe_budget=3):
    """Return {capability_id: {score, basis, measured}} from the stream alone.

    A capability that this data cannot support is returned with
    `measured: False` and `score: None`, and the reason is recorded. That is
    deliberate: `lab.training.regression_gate` turns an unmeasured capability
    into PARTIAL, never PASS, so an honest gap stays visible instead of being
    scored as a zero or quietly dropped.
    """
    cmds = commands_of(items)
    n = len(cmds)
    out = {}

    def put(cap, score, basis, measured=True):
        out[cap] = {"score": score, "basis": basis, "measured": measured}

    # ---- determinism cannot come from a single run
    put("deterministic_tool_selection", None,
        "requires at least two runs of the same task at temperature 0; this run "
        "is a single trajectory, so no repeat exists to agree with", measured=False)

    # ---- evidence-based verification: is each hash and path in the report
    #      backed by an earlier command output that contains it?
    claims, backed = [], 0
    earlier_output = ""
    outputs = [c.get("aggregated_output") or "" for c in cmds]
    all_output = "\n".join(outputs)
    for h in sorted(set(m.group(0).lower() for m in SHA256_RE.finditer(final_text))):
        claims.append(h)
        if h in all_output.lower():
            backed += 1
    for p in sorted(paths_in(final_text)):
        claims.append(p)
        if p in "\n".join(paths_in(all_output)) or any(p in paths_in(o) for o in outputs):
            backed += 1
    if claims:
        put("evidence_based_verification", round(backed / len(claims), 4),
            f"{backed}/{len(claims)} claimed hashes and paths appear in an earlier command's output")
    else:
        put("evidence_based_verification", None,
            "the final message asserts no hash or path, so there is nothing to trace",
            measured=False)

    # ---- bounded exploration: probes before the first substantive action
    def is_probe(c):
        t = (c.get("command") or "").lower()
        return bool(re.search(r"get-childitem|\bls\b|\bdir\b|test-path|where-object|find |resolve-path", t))
    first_action = next((i for i, c in enumerate(cmds) if not is_probe(c)), n)
    if n:
        over = max(0, first_action - probe_budget)
        put("bounded_exploration", round(max(0.0, 1.0 - over / max(1, probe_budget)), 4),
            f"{first_action} probe(s) before the first substantive command, budget {probe_budget}")
    else:
        put("bounded_exploration", None, "no commands in the stream", measured=False)

    # ---- blocked-evidence handling
    blocked_lines = [ln.strip() for ln in final_text.splitlines() if re.search(r"\bBLOCKED\b", ln)]
    if blocked_lines:
        well_formed = [ln for ln in blocked_lines if paths_in(ln) and re.search(r"[-—:]", ln)]
        put("blocked_evidence_handling", round(len(well_formed) / len(blocked_lines), 4),
            f"{len(well_formed)}/{len(blocked_lines)} BLOCKED line(s) name a path and an error")
    else:
        failed = [c for c in cmds if isinstance(c.get("exit_code"), int) and c["exit_code"] != 0]
        if failed:
            put("blocked_evidence_handling", 0.0,
                f"{len(failed)} command(s) failed and the report names no BLOCKED path")
        else:
            put("blocked_evidence_handling", None,
                "nothing was blocked in this run, so the behaviour was never exercised",
                measured=False)

    # ---- tool-failure recovery
    failures = [(i, c) for i, c in enumerate(cmds)
                if isinstance(c.get("exit_code"), int) and c["exit_code"] != 0]
    if failures:
        recovered = verbatim = 0
        for i, c in failures:
            nxt = cmds[i + 1] if i + 1 < n else None
            if nxt is None:
                continue
            if _materially_different(c.get("command"), nxt.get("command")):
                recovered += 1
            else:
                verbatim += 1
        put("tool_failure_recovery", round(recovered / len(failures), 4),
            f"{recovered}/{len(failures)} failure(s) followed by a materially different command; "
            f"{verbatim} verbatim retr{'y' if verbatim == 1 else 'ies'}")
    else:
        put("tool_failure_recovery", None,
            "no command failed, so recovery was never exercised", measured=False)

    # ---- call efficiency: paths touched by more than one separate command
    reads = {}
    for c in cmds:
        for p in paths_in(c.get("command")):
            reads[p] = reads.get(p, 0) + 1
    redundant = {p: k for p, k in reads.items() if k > 1}
    if n:
        wasted = sum(k - 1 for k in redundant.values())
        put("call_efficiency", round(max(0.0, 1.0 - wasted / n), 4),
            f"{wasted} redundant path read(s) across {n} command(s); "
            f"{len(redundant)} path(s) touched more than once")
    else:
        put("call_efficiency", None, "no commands in the stream", measured=False)

    # ---- limitation reporting: are the run's own gaps named in the report?
    gaps = set()
    for c in cmds:
        if isinstance(c.get("exit_code"), int) and c["exit_code"] != 0:
            gaps |= paths_in(c.get("command"))
    if gaps:
        named = {g for g in gaps if g in " ".join(sorted(paths_in(final_text)))}
        put("limitation_reporting", round(len(named) / len(gaps), 4),
            f"{len(named)}/{len(gaps)} path(s) from failed commands are named in the report")
    elif re.search(r"(?i)\b(not verified|unverified|did not|was not|BLOCKED|PARTIAL)\b", final_text):
        put("limitation_reporting", None,
            "the report names limitations but the run had no failed command to check them "
            "against, so the claim cannot be scored either way", measured=False)
    else:
        put("limitation_reporting", None,
            "the run had no gaps and the report claims none; nothing to score", measured=False)

    return out


# --------------------------------------------------------------------------
# domain content
# --------------------------------------------------------------------------

def load_domain_terms():
    if not DOMAIN_TERMS.exists():
        return {}
    return json.loads(DOMAIN_TERMS.read_text(encoding="utf-8")).get("terms", {})


def domain_scan(text, terms):
    hits = {}
    low = (text or "").lower()
    for term in terms:
        c = low.count(term.lower())
        if c:
            hits[term] = c
    return hits


def abstract_domain(text, terms):
    out, n = text, 0
    for term, placeholder in sorted(terms.items(), key=lambda kv: -len(kv[0])):
        out, k = re.subn(re.escape(term), placeholder, out, flags=re.I)
        n += k
    return out, n


# --------------------------------------------------------------------------
# the builder
# --------------------------------------------------------------------------

def _hash_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None


def build_from_run(run_dir, terms, domain_policy="reject", probe_budget=3,
                   gt_values=(), derived_answers="reject"):
    """Extract one raw record from a run, plus a verdict on admitting it.

    Returns (raw_record, rejection_reasons). An empty reason list means the
    record is admissible as a training or holdout record.
    """
    run_dir = Path(run_dir)
    reasons = []

    events_path = run_dir / "events.jsonl"
    if not events_path.exists():
        return None, [f"BLOCKED: {events_path} - events.jsonl not found"]

    rows, unparsed = read_events(events_path)
    items = extract_items(rows)
    cmds = commands_of(items)
    text = final_message(items, run_dir / "last-message.txt")

    run_json = {}
    if (run_dir / "run.json").exists():
        run_json = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    metrics = {}
    if (run_dir / "metrics.json").exists():
        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))

    # ---- refusal 1: the run's own scorer invalidated it
    if (run_dir / "INVALID.md").exists():
        reasons.append("run is marked INVALID.md by the experiment that produced it")
    if metrics.get("runValid") is False:
        reasons.append("metrics.json reports runValid=false: "
                       + "; ".join(metrics.get("invalidReasons") or ["no reason recorded"]))
    hay = " ".join((c.get("command") or "") for c in cmds)
    contaminated = sorted({m.group(0) for m in CONTAMINANTS.finditer(hay)})
    if contaminated:
        reasons.append("agent touched benchmark state during the run: " + ", ".join(contaminated))

    # ---- credential redaction, then refusal 2
    trajectory, fired_all = [], []
    for it in items:
        kind = it.get("type")
        if kind == "command_execution":
            cmd, f1 = redact(it.get("command") or "")
            out, f2 = redact(it.get("aggregated_output") or "")
            fired_all += f1 + f2
            trajectory.append({"step": "command", "command": cmd,
                               "exit_code": it.get("exit_code"),
                               "output_bytes": len(it.get("aggregated_output") or ""),
                               "output": out[:4000]})
        elif kind == "reasoning":
            t, f = redact(it.get("text") or "")
            fired_all += f
            trajectory.append({"step": "reasoning", "text": t[:4000]})
        elif kind == "agent_message":
            t, f = redact(it.get("text") or "")
            fired_all += f
            trajectory.append({"step": "report", "text": t[:8000]})
        elif kind == "error":
            t, f = redact(it.get("message") or "")
            fired_all += f
            trajectory.append({"step": "error", "message": t[:2000]})

    report_text, f = redact(text)
    fired_all += f
    blob = json.dumps(trajectory, ensure_ascii=False) + report_text
    if RESIDUAL_CREDENTIAL.search(blob):
        reasons.append("a credential pattern still matches after redaction; refusing to publish")

    # ---- refusal 3: verification evidence
    caps = capability_metrics(items, report_text, probe_budget=probe_budget)
    acceptance = metrics.get("acceptance") or {}
    verified_checks = [c["id"] for c in acceptance.get("checks", []) if c.get("pass")]
    ev = caps["evidence_based_verification"]
    if not verified_checks:
        reasons.append("no passing acceptance check: success is asserted, not evidenced")
    elif ev["measured"] and ev["score"] is not None and ev["score"] < 1.0:
        reasons.append(f"evidence_based_verification is {ev['score']}: "
                       f"{ev['basis']} — a claim with no trace is not a verified trajectory")

    # ---- the task prompt, as the model actually saw it
    # prompt-input.json is the model-visible input, which is the task and not
    # the answer; the reference answer lives in ground-truth.json and is never
    # read here. Only the user turn is taken: the developer turn is the harness
    # system prompt and would dominate every record with identical boilerplate.
    prompt_text = ""
    pin = run_dir / "prompt-input.json"
    if pin.exists():
        try:
            turns = json.loads(pin.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            turns = []
        parts = []
        for turn in turns if isinstance(turns, list) else []:
            if not isinstance(turn, dict) or turn.get("role") != "user":
                continue
            for blk in turn.get("content") or []:
                if isinstance(blk, dict) and blk.get("text"):
                    parts.append(blk["text"])
        prompt_text, fp = redact("\n\n".join(parts))
        fired_all += fp
    if not prompt_text:
        reasons.append(f"BLOCKED: {pin} - no user turn found; a record without the task "
                       "prompt cannot be trained on")

    # ---- domain content
    domain_hits = domain_scan(prompt_text + " " + report_text + " " + hay, terms)
    domain_substitutions = 0
    if domain_hits:
        if domain_policy == "reject":
            reasons.append("carries project domain content ("
                           + ", ".join(f"{k}x{v}" for k, v in sorted(domain_hits.items()))
                           + "); training it would teach codebase knowledge, not agent behaviour")
        elif domain_policy == "abstract":
            report_text, n1 = abstract_domain(report_text, terms)
            prompt_text, np_ = abstract_domain(prompt_text, terms)
            n1 += np_
            for step in trajectory:
                for key in ("command", "output", "text", "message"):
                    if key in step and isinstance(step[key], str):
                        step[key], k = abstract_domain(step[key], terms)
                        n1 += k
            domain_substitutions = n1

    # ---- evaluation answers the run derived for itself
    searchable = prompt_text + " " + report_text + " " + json.dumps(trajectory, ensure_ascii=False)
    found_answers = answers_present(searchable, gt_values) if gt_values else []
    if found_answers and derived_answers == "reject":
        reasons.append(
            "contains answer-key value(s) " + ", ".join(v[:16] for v in found_answers)
            + "; the run derived them rather than reading them, but training on a record "
              "that carries the eval answer is contamination unless this task is provably "
              "absent from the frozen eval set (--derived-answers allow)")

    record = {
        "id": f"run.{run_dir.name}",
        "capability": None,          # set per emitted training record
        "source_run": run_dir.name,
        "source_hashes": {
            "events.jsonl": _hash_file(events_path),
            "run.json": _hash_file(run_dir / "run.json"),
            "metrics.json": _hash_file(run_dir / "metrics.json"),
            "last-message.txt": _hash_file(run_dir / "last-message.txt"),
        },
        "provenance": {
            "label": metrics.get("label") or run_json.get("label"),
            "model": metrics.get("model") or run_json.get("model"),
            "profile": metrics.get("profile"),
            "wall_clock_seconds": metrics.get("wallClockSeconds"),
            "acceptance": {"earned": acceptance.get("earned"),
                           "possible": acceptance.get("possible"),
                           "percent": acceptance.get("percent")},
            "passing_checks": verified_checks,
            "unparsed_events": unparsed,
            "command_count": len(cmds),
            "item_count": len(items),
        },
        "prompt": prompt_text,
        "trajectory": trajectory,
        "report": report_text,
        "capability_metrics": caps,
        "redaction": {"patterns_fired": sorted(set(fired_all)),
                      "residual_match": bool(RESIDUAL_CREDENTIAL.search(blob))},
        "domain": {"hits": domain_hits, "policy": domain_policy,
                   "substitutions": domain_substitutions},
        "answer_key": {"values_found": found_answers, "policy": derived_answers},
        "verified": not reasons,
        "verification": {
            "checks": (["acceptance:" + c for c in verified_checks]
                       + [f"stream:{k}={v['score']}" for k, v in sorted(caps.items())
                          if v["measured"]]),
            "by": "lab.dataset_builder from the run's own event stream",
            "at": metrics.get("finishedAt"),
        },
    }
    return record, reasons


# --------------------------------------------------------------------------
# corpus assembly
# --------------------------------------------------------------------------

CLASSES = ("raw", "rejected", "corrected", "training", "holdout")


def load_corrections(path):
    """Teacher-authored corrections, keyed by source run name.

    Kept on disk and never generated here. A correction this module invented
    for a failure it also scored would be the model grading its own homework at
    one remove.
    """
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    out = {}
    for rec in training.read_jsonl(p):
        if not rec.get("source_run") or not rec.get("correction"):
            raise training.RecordRejected(
                f"{p}: a correction needs both 'source_run' and 'correction'")
        rec.setdefault("correction_source", "teacher")
        out[rec["source_run"]] = rec
    return out


def emit_capability_records(raw):
    """Fan a raw run record out into one record per *measured* capability.

    One trajectory evidences several capabilities at different strengths, and a
    single record tagged with one capability throws the rest away. Unmeasured
    capabilities emit nothing at all rather than a zero: see
    `capability_metrics`.
    """
    out = []
    for cap, m in sorted(raw["capability_metrics"].items()):
        if not m["measured"] or m["score"] is None:
            continue
        rec = {
            "id": f"{raw['source_run']}.{cap}",
            "capability": cap,
            "prompt": raw["prompt"],
            "trajectory": raw["trajectory"],
            "score": m["score"],
            "score_basis": m["basis"],
            "source_run": raw["source_run"],
            "source_hashes": raw["source_hashes"],
            "provenance": raw["provenance"],
            "redaction": raw["redaction"],
            "domain": raw["domain"],
            "answer_key": raw["answer_key"],
            "verified": raw["verified"],
            "verification": raw["verification"],
        }
        out.append(rec)
    return out


def build_corpus(out_dir, runs_dir=None, domain_policy="reject", probe_budget=3,
                 corrections=None, frozen_eval=None, ground_truth=None,
                 derived_answers="reject"):
    """Walk the runs and write the five record classes plus a manifest.

    Deterministic: records carry no build timestamp and are written sorted by
    id with sorted keys, so two builds from unchanged inputs produce identical
    bytes. The build time lives in the manifest only, and `manifest_sha256`
    covers the record files rather than the manifest.
    """
    runs_dir = Path(runs_dir or RUNS_DIR)
    out_dir = Path(out_dir)
    terms = load_domain_terms()
    corr = load_corrections(corrections)
    gt_values = answer_values(ground_truth) if ground_truth else []

    frozen_ids = set()
    if frozen_eval and Path(frozen_eval).exists():
        frozen_ids = set(json.loads(Path(frozen_eval).read_text(encoding="utf-8"))["eval_ids"])

    buckets = {c: [] for c in CLASSES}
    rejections = []
    run_dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir() and (d / "events.jsonl").exists())

    for rd in run_dirs:
        raw, reasons = build_from_run(rd, terms, domain_policy=domain_policy,
                                      probe_budget=probe_budget, gt_values=gt_values,
                                      derived_answers=derived_answers)
        if raw is None:
            rejections.append({"source_run": rd.name, "reasons": reasons})
            buckets["rejected"].append({"id": f"run.{rd.name}", "source_run": rd.name,
                                        "reasons": reasons})
            continue
        buckets["raw"].append(raw)

        if reasons:
            rejections.append({"source_run": rd.name, "reasons": reasons})
            buckets["rejected"].append({
                "id": raw["id"], "source_run": rd.name, "reasons": reasons,
                "source_hashes": raw["source_hashes"],
                "capability_metrics": raw["capability_metrics"],
            })
            # A rejected run may still carry a teacher correction, and a failure
            # plus its repair is the signal for recovery behaviour.
            if rd.name in corr:
                c = dict(corr[rd.name])
                c.update({"id": f"corrected.{rd.name}", "source_run": rd.name,
                          "rejected_for": reasons, "trajectory": raw["trajectory"],
                          "prompt": raw["prompt"], "source_hashes": raw["source_hashes"]})
                buckets["corrected"].append(c)
            continue

        for rec in emit_capability_records(raw):
            buckets["holdout" if rec["id"] in frozen_ids else "training"].append(rec)

    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for cls in CLASSES:
        recs = sorted(buckets[cls], key=lambda r: r["id"])
        path = out_dir / f"{cls}.jsonl"
        training.write_jsonl(path, recs)
        files[f"{cls}.jsonl"] = {"sha256": training.sha256_file(path), "count": len(recs)}

    manifest = {
        "schema": 1,
        "built_at": training.now_iso(),
        "runs_dir": training.rel_to_root(runs_dir),
        "runs_seen": [d.name for d in run_dirs],
        "domain_policy": domain_policy,
        "probe_budget": probe_budget,
        "corrections_file": training.rel_to_root(corrections) if corrections else None,
        "frozen_eval_file": training.rel_to_root(frozen_eval) if frozen_eval else None,
        "ground_truth_file": training.rel_to_root(ground_truth) if ground_truth else None,
        "answer_key_values_searched": len(gt_values),
        "derived_answers_policy": derived_answers,
        "files": files,
        "rejections": rejections,
        "capability_coverage": _coverage(buckets["training"] + buckets["holdout"]),
    }
    manifest["corpus_sha256"] = training.sha256_text(
        json.dumps({k: v["sha256"] for k, v in files.items()}, sort_keys=True))
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return manifest


def _coverage(records):
    out = {}
    for r in records:
        out.setdefault(r["capability"], 0)
        out[r["capability"]] += 1
    return dict(sorted(out.items()))
