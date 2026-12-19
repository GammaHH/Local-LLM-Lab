"""Resource safety guard for local GPU/CPU inference experiments.

A pure decision module: it looks at samples and says whether to stop. It starts
and kills nothing itself, so it can be tested without any load. The caller
(scripts/q4d_probe.py) owns the process and acts on the verdict.

Why it exists: a llama-server run with every layer on the GPU pushed Windows
commit to its limit and the harness stopped the run for low memory. The
sampler recorded RAM, commit and paging but only GPU temperature could stop a
run. Every threshold here is a stop condition with a recorded reason.
"""
from dataclasses import dataclass, field

import math

GIB = 1024 ** 3


@dataclass
class Limits:
    min_available_gb: float = 3.0       # stop below this much free RAM
    max_commit_pct: float = 90.0        # stop above this share of the commit limit
    max_gpu_c: float = 85.0
    # sustained paging: writes to the page file mean real memory pressure
    page_out_per_s: float = 1000.0
    page_out_window_s: int = 10
    # heavy page-ins only count while RAM is also scarce (mmap load reads files)
    page_in_per_s: float = 20000.0
    page_in_window_s: int = 20
    page_in_low_ram_gb: float = 5.0
    # monitoring must keep working
    max_missing_samples: int = 3
    max_sample_age_s: float = 10.0
    max_runtime_s: float = 1800.0       # whole run, server included
    preflight_min_available_gb: float = 8.0
    preflight_max_commit_pct: float = 60.0

    def as_dict(self):
        return dict(self.__dict__)


REQUIRED = ("available_bytes", "committed_bytes", "commit_limit_bytes", "gpu_c",
            "pages_input_per_s", "pages_output_per_s")


def sample_problem(sample):
    """Why a sample cannot be trusted, or None.

    NaN compares False with everything, so an unchecked NaN would silently pass
    every threshold. A missing paging counter, a non-number, a negative value or
    a zero commit limit counts as lost monitoring, not as a healthy reading.
    """
    for key in REQUIRED:
        if key not in sample:
            return f"{key} missing"
        value = sample[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{key} is not a number ({value!r})"
        if not math.isfinite(value):
            return f"{key} is {value}"
        if value < 0:
            return f"{key} is negative ({value})"
    if sample["commit_limit_bytes"] <= 0:
        return "commit limit is zero"
    if sample["committed_bytes"] > sample["commit_limit_bytes"] * 1.5:
        return "committed bytes exceed the commit limit by an implausible margin"
    return None


@dataclass
class Guard:
    limits: Limits = field(default_factory=Limits)
    started: float = 0.0
    history: list = field(default_factory=list)
    missing: int = 0
    last_ok: float = 0.0

    def preflight(self, sample):
        """Reason not to start at all, or None."""
        bad = sample_problem(sample)
        if bad:
            return f"monitoring unavailable before start: {bad}"
        avail = sample["available_bytes"] / GIB
        if avail < self.limits.preflight_min_available_gb:
            return (f"only {avail:.1f} GiB RAM available before start "
                    f"(need {self.limits.preflight_min_available_gb})")
        pct = 100 * sample["committed_bytes"] / sample["commit_limit_bytes"]
        if pct > self.limits.preflight_max_commit_pct:
            return (f"commit already {pct:.0f}% before start "
                    f"(limit {self.limits.preflight_max_commit_pct:.0f}%)")
        return None

    def evaluate(self, sample, now):
        """Reason to stop now, or None. `sample` is one sampler row."""
        lim = self.limits
        if not self.started:
            self.started = now
        if now - self.started > lim.max_runtime_s:
            return f"run exceeded {lim.max_runtime_s:.0f}s"
        bad = sample_problem(sample)
        if bad:
            self.missing += 1
            if self.missing >= lim.max_missing_samples:
                return f"monitoring failed: {self.missing} bad samples (last: {bad})"
            return None
        self.missing = 0
        self.last_ok = now
        self.history.append((now, sample))
        horizon = max(lim.page_out_window_s, lim.page_in_window_s) + 1
        self.history = [(t, s) for t, s in self.history if now - t <= horizon]

        avail = sample["available_bytes"] / GIB
        if avail < lim.min_available_gb:
            return f"available RAM {avail:.2f} GiB below {lim.min_available_gb}"
        pct = 100 * sample["committed_bytes"] / sample["commit_limit_bytes"]
        if pct > lim.max_commit_pct:
            return f"commit {pct:.1f}% above {lim.max_commit_pct}%"
        if sample["gpu_c"] > lim.max_gpu_c:
            return f"GPU {sample['gpu_c']} C above {lim.max_gpu_c}"
        out = self._sustained("pages_output_per_s", lim.page_out_per_s,
                              lim.page_out_window_s, now)
        if out is not None:
            return f"page-file writes median {out:.0f}/s for {lim.page_out_window_s}s"
        if avail < lim.page_in_low_ram_gb:
            pin = self._sustained("pages_input_per_s", lim.page_in_per_s,
                                  lim.page_in_window_s, now)
            if pin is not None:
                return (f"page-ins median {pin:.0f}/s for {lim.page_in_window_s}s "
                        f"with {avail:.1f} GiB RAM free")
        return None

    def stale(self, now):
        """Watchdog: the sampler itself stopped producing good samples."""
        ref = self.last_ok or self.started
        if ref and now - ref > self.limits.max_sample_age_s:
            return f"no valid sample for {now - ref:.0f}s"
        return None

    def _sustained(self, key, threshold, window, now):
        rows = [s.get(key) for t, s in self.history if now - t <= window]
        # need most of the window observed, or a short spike would qualify
        if len(rows) < max(3, int(window * 0.8)) or any(v is None for v in rows):
            return None
        # median, not mean: one huge spike must not look like sustained paging
        mid = sorted(rows)[len(rows) // 2]
        return mid if mid > threshold else None
