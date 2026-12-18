"""Window change counters without a real desktop or phone."""
import unittest

import window_changes as wc


def samples(*rows):
    return "\n".join(f"sample {when} {changes} 2000" for when, changes in rows)


class WindowChanges(unittest.TestCase):
    def test_timebase_start_end_and_thresholds(self):
        trace = samples((1, -1), (1000000, 1), (2000000, 4), (2200000, 0),
                        (2500000, 16), (3000000, 5), (3500000, 0), (4000000, 9))
        result = wc.summarize(trace, 2000000, 8000000, 20000000)
        self.assertEqual(result["samples"], 6)
        self.assertEqual(result["sample_max_ms"], 100)
        self.assertEqual(result["changed_1"], 4)
        self.assertEqual(result["changed_4"], 3)
        self.assertEqual(result["changed_16"], 1)
        self.assertEqual(result["changes_per_s"], 10)
        self.assertEqual(result["first_ms"], 100)
        self.assertEqual(result["tail_ms"], 100)
        self.assertEqual(result["longest_ms"], 50)
        self.assertEqual(result["p99_ms"], 50)
        self.assertEqual(result["gaps_50"], 2)
        self.assertEqual(result["gaps_ms"], [[100, 50], [150, 50]])

    def test_repeated_images_and_capture_pauses_are_distinct(self):
        trace = samples((3, -1), (11, 20), (300011, 0), (600011, 20))
        result = wc.summarize(trace, 10, 700010, wc.SECOND)
        self.assertEqual(result["sample_max_ms"], 30)
        self.assertEqual(result["longest_ms"], 60)
        self.assertEqual(result["gaps_ms"], [[0, 60]])

    def test_one_sample_cannot_estimate_an_interval(self):
        result = wc.summarize(samples((1, -1), (10, 24)), 10, 30, wc.SECOND)
        self.assertEqual(result["changed_4"], 1)
        self.assertIsNone(result["sample_max_ms"])
        self.assertIsNone(result["p50_ms"])

    def test_no_smooth_result_from_a_static_window(self):
        result = wc.summarize(samples((1, -1), (10, 0), (25, 2)), 10, 40, 10000000)
        self.assertEqual(result["changed_4"], 0)
        self.assertIsNone(result["first_ms"])
        self.assertIsNone(result["p99_ms"])
        self.assertIsNone(result["longest_ms"])

    def test_reject_missing_round_even_with_samples_outside(self):
        for trace in (samples((1, -1)), samples((1, -1), (9, 5), (30, 8))):
            with self.subTest(trace=trace), self.assertRaisesRegex(ValueError, "inside the round"):
                wc.summarize(trace, 10, 30, wc.SECOND)

    def test_reject_crossed_clocks_missing_baseline_and_invalid_deltas(self):
        for trace in ("", samples((1, 0), (2, 5)), samples((1, -1), (11, -1)),
                      samples((11, -1), (12, 2)), samples((1, -1), (14, 3), (13, 2)),
                      samples((1, -1), (12, 3000)), "sample 1 -1 2000\nsample 12 10 2001",
                      "sample 1 -1 2000\nother 11 1 2000"):
            with self.subTest(trace=trace), self.assertRaises(ValueError):
                wc.summarize(trace, 10, 30, 10000000)


if __name__ == "__main__":
    unittest.main()
