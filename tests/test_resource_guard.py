import unittest

from lab.resource_guard import GIB, Guard, Limits


def sample(avail_gb=20, commit_pct=40, gpu=50, pin=0, pout=0):
    limit = 64 * GIB
    return {"available_bytes": avail_gb * GIB, "committed_bytes": limit * commit_pct / 100,
            "commit_limit_bytes": limit, "gpu_c": gpu,
            "pages_input_per_s": pin, "pages_output_per_s": pout}


def run(guard, rows, start=1000.0):
    for i, row in enumerate(rows):
        reason = guard.evaluate(row, start + i)
        if reason:
            return i, reason
    return None, None


class Thresholds(unittest.TestCase):
    def test_healthy_run_is_left_alone(self):
        self.assertEqual(run(Guard(), [sample()] * 60), (None, None))

    def test_low_ram_stops(self):
        i, why = run(Guard(), [sample(), sample(avail_gb=2.5)])
        self.assertEqual(i, 1)
        self.assertIn("available RAM", why)

    def test_commit_over_ninety_percent_stops(self):
        _, why = run(Guard(), [sample(commit_pct=91)])
        self.assertIn("commit", why)

    def test_commit_exactly_at_limit_is_not_special(self):
        self.assertEqual(run(Guard(), [sample(commit_pct=89)]), (None, None))

    def test_hot_gpu_stops(self):
        _, why = run(Guard(), [sample(gpu=86)])
        self.assertIn("GPU", why)

    def test_sustained_page_file_writes_stop(self):
        i, why = run(Guard(), [sample(pout=5000)] * 15)
        self.assertIsNotNone(i)
        self.assertIn("page-file writes", why)

    def test_single_paging_spike_does_not_stop(self):
        rows = [sample()] * 8 + [sample(pout=50000)] + [sample()] * 8
        self.assertEqual(run(Guard(), rows), (None, None))

    def test_page_ins_while_ram_is_plentiful_are_a_normal_load(self):
        self.assertEqual(run(Guard(), [sample(avail_gb=12, pin=80000)] * 40), (None, None))

    def test_page_ins_with_scarce_ram_stop(self):
        _, why = run(Guard(), [sample(avail_gb=4, pin=80000)] * 40)
        self.assertIn("page-ins", why)

    def test_runtime_cap(self):
        guard = Guard(Limits(max_runtime_s=30))
        _, why = run(guard, [sample()] * 40)
        self.assertIn("exceeded", why)


class MonitoringFailure(unittest.TestCase):
    def test_missing_counters_stop_after_three(self):
        bad = {"gpu_c": 50}
        i, why = run(Guard(), [sample(), bad, bad, bad])
        self.assertEqual(i, 3)
        self.assertIn("monitoring failed", why)

    def test_a_recovered_counter_resets_the_count(self):
        bad = {"gpu_c": 50}
        self.assertEqual(run(Guard(), [bad, bad, sample(), bad, bad, sample()]), (None, None))

    def test_stale_sampler_is_detected(self):
        guard = Guard()
        guard.evaluate(sample(), 1000.0)
        self.assertIsNone(guard.stale(1005.0))
        self.assertIn("no valid sample", guard.stale(1020.0))


class NegativeControls(unittest.TestCase):
    """Each broken reading must end in a stop, never in a silent pass."""

    def broken(self, **change):
        row = sample()
        row.update(change)
        return row

    def stops(self, row):
        i, why = run(Guard(), [row] * 5)
        self.assertEqual(i, 2, why)          # third bad sample trips the guard
        self.assertIn("monitoring failed", why)

    def test_nan_available(self):
        self.stops(self.broken(available_bytes=float("nan")))

    def test_infinite_commit(self):
        self.stops(self.broken(committed_bytes=float("inf")))

    def test_zero_commit_limit(self):
        self.stops(self.broken(commit_limit_bytes=0))

    def test_negative_value(self):
        self.stops(self.broken(available_bytes=-1))

    def test_paging_counter_missing(self):
        row = sample()
        del row["pages_output_per_s"]
        self.stops(row)

    def test_paging_counter_nan(self):
        self.stops(self.broken(pages_input_per_s=float("nan")))

    def test_string_value(self):
        self.stops(self.broken(gpu_c="hot"))

    def test_commit_far_above_limit_is_implausible(self):
        self.stops(self.broken(committed_bytes=200 * GIB))

    def test_nan_gpu_temperature(self):
        self.stops(self.broken(gpu_c=float("nan")))

    def test_preflight_refuses_each_broken_reading(self):
        for change in ({"available_bytes": float("nan")}, {"commit_limit_bytes": 0},
                       {"pages_output_per_s": float("inf")}):
            self.assertIn("monitoring unavailable", Guard().preflight(self.broken(**change)))


class Preflight(unittest.TestCase):
    def test_ok(self):
        self.assertIsNone(Guard().preflight(sample()))

    def test_refuses_low_ram(self):
        self.assertIn("RAM", Guard().preflight(sample(avail_gb=6)))

    def test_refuses_high_commit(self):
        self.assertIn("commit", Guard().preflight(sample(commit_pct=70)))

    def test_refuses_when_counters_are_missing(self):
        self.assertIn("monitoring unavailable", Guard().preflight({"gpu_c": 40}))


class Inert(unittest.TestCase):
    def test_module_starts_and_kills_nothing(self):
        import lab.resource_guard as mod
        text = open(mod.__file__, encoding="utf-8").read()
        for word in ("subprocess", "Popen", "os.exec", "os.kill", "taskkill"):
            self.assertNotIn(word, text.replace("starts and kills nothing", ""))


if __name__ == "__main__":
    unittest.main()
