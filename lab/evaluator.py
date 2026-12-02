"""Turns sandbox output into a verdict. PASS is only possible when the tests
actually ran: exit code 0, zero failures, and the number of executed tests equals
the number declared in the task's test file."""

import re

from .sandbox import SANDBOX_ERROR, SANDBOX_OK, SANDBOX_TIMEOUT

PASS = "PASS"
FAIL = "FAIL"
NO_CODE = "NO_CODE"
TIMEOUT = "TIMEOUT"
ERROR = "ERROR"  # infrastructure problem: never counted as a model result

_TOP = re.compile(r"^(ok|not ok) (\d+) - (.*?)(?: # (SKIP|TODO).*)?$")
_SUMMARY = re.compile(r"^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$")
_DECL = re.compile(r"^test\(\s*['\"`](.+?)['\"`]", re.MULTILINE)


def declared_tests(test_source):
    return _DECL.findall(test_source)


def parse_tap(text):
    results, summary = [], {}
    current = None
    for line in text.splitlines():
        m = _TOP.match(line)
        if m:
            current = {"ok": m.group(1) == "ok", "name": m.group(3).strip(), "detail": []}
            results.append(current)
            continue
        s = _SUMMARY.match(line)
        if s:
            summary[s.group(1)] = int(s.group(2))
            current = None
            continue
        if current is not None and not current["ok"] and line.startswith("  "):
            current["detail"].append(line[2:])
    for r in results:
        r["detail"] = "\n".join(r["detail"]).strip()
    return results, summary


def failure_excerpt(detail, limit=600):
    """Keep the error part of a node:test YAML block, drop durations/locations."""
    keep, grab = [], False
    for line in detail.splitlines():
        if line.startswith(("error:", "expected:", "actual:", "code:", "operator:")):
            grab = True
        elif line and not line.startswith(" ") and grab and not line.startswith(("expected", "actual", "code", "operator")):
            grab = False
        if grab:
            keep.append(line)
    text = "\n".join(keep) if keep else detail
    return text[:limit]


def evaluate(sandbox_result, expected_tests):
    """Return a verdict dict. expected_tests: list of declared test names."""
    if sandbox_result.status == SANDBOX_ERROR:
        return {"status": ERROR, "reason": "sandbox_error", "stderr": sandbox_result.stderr[-2000:]}
    if sandbox_result.status == SANDBOX_TIMEOUT:
        return {"status": TIMEOUT, "reason": "sandbox_timeout"}
    assert sandbox_result.status == SANDBOX_OK
    results, summary = parse_tap(sandbox_result.stdout)
    n_tests = summary.get("tests")
    n_pass = summary.get("pass", 0)
    n_fail = summary.get("fail", 0)
    failed = [{"name": r["name"], "excerpt": failure_excerpt(r["detail"])} for r in results if not r["ok"]]
    verdict = {
        "tests": n_tests,
        "pass": n_pass,
        "fail": n_fail,
        "expected_tests": len(expected_tests),
        "exit_code": sandbox_result.exit_code,
        "failed_tests": failed,
    }
    if n_tests is None:
        verdict.update(status=ERROR, reason="no_tap_summary", stderr=sandbox_result.stderr[-2000:])
    elif (sandbox_result.exit_code == 0 and n_fail == 0 and n_tests == len(expected_tests)
          and n_pass == n_tests and n_tests > 0):
        verdict["status"] = PASS
    else:
        verdict["status"] = FAIL
        if n_tests != len(expected_tests) and n_fail == 0:
            verdict["reason"] = "test_count_mismatch"
    return verdict
