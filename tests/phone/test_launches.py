import unittest
from decimal import Decimal

import launches as l


def sample():
    for boot, value in (("first", "1.2"), ("second", "0.8")):
        for app in l.APPS:
            for index, action in enumerate(("1.5", ""), 1):
                for step, t in (("change", ".5"), ("content", value),
                                ("scroll" if app == "settings" else "button", action)):
                    yield dict(run=boot+"-"+app, scheduling="original", round=str(index),
                               phase=step, from_press_s=t)


class LaunchesTest(unittest.TestCase):
    pairs = [("first", "second")]
    placements = ("original", "original")

    def test_aggregate_counts_actions_separately(self):
        results, ratios = l.compare(l.arms(sample()), self.pairs, self.placements)
        self.assertEqual(ratios, [Decimal(2) / 3] * 3)
        self.assertEqual(results[0][2:5], (2, 2, 1))
        self.assertEqual(results[0][5:8], (Decimal("1.2"), Decimal("1.2"), Decimal("1.5")))

    def test_exclude_incomplete_content_from_ratios(self):
        rows = list(sample())
        rows[4]["from_press_s"] = ""
        results, ratios = l.compare(l.arms(rows), self.pairs, self.placements)
        self.assertEqual(results[0][2:5], (2, 1, 1))
        self.assertIsNone(results[0][-1])
        self.assertEqual(len(ratios), 2)

    def test_missing_and_mismatched_data(self):
        rows = list(sample())
        for altered in (rows[1:], rows[:-1], rows + rows, rows[:2]+rows[3:]):
            with self.assertRaises(ValueError):
                l.arms(altered)
        for value in ("0", "NaN", "Infinity", ".2", ""):
            rows[1]["from_press_s"] = value
            with self.assertRaises(ValueError):
                l.arms(rows)
        for data, pairs, modes in ((list(sample())[:-6], self.pairs, self.placements),
                                   (list(sample())[:-3], self.pairs, self.placements),
                                   (sample(), self.pairs * 2, self.placements),
                                   (sample(), self.pairs, ("original", "large_l3"))):
            with self.assertRaises(ValueError):
                l.compare(l.arms(data), pairs, modes)

    def test_target_requires_every_action_on_both_arms(self):
        rows = list(sample())
        result, _ = l.compare(l.arms(rows), self.pairs, self.placements)
        self.assertEqual(l.target_counts(result, 30), (0, 0))
        for row in rows:
            if row["phase"] in ("button", "scroll"):
                row["from_press_s"] = "1.5"
        result, _ = l.compare(l.arms(rows), self.pairs, self.placements)
        self.assertEqual(l.target_counts(result, 30), (3, 3))
        self.assertEqual(l.target_counts(result, 34), (0, 3))
        rows[2]["from_press_s"] = rows[-1]["from_press_s"] = ""
        result, _ = l.compare(l.arms(rows), self.pairs, self.placements)
        self.assertEqual(l.target_counts(result, 30), (1, 1))

    def test_target_counts_exact_threshold_and_excludes_missed_content(self):
        rows = list(sample())
        for row in rows:
            if row["phase"] == "content":
                row["from_press_s"] = "1.0" if row["run"].startswith("first") else ".7"
            if row["phase"] in ("button", "scroll"):
                row["from_press_s"] = "1.5"
        rows[-2]["from_press_s"] = rows[-1]["from_press_s"] = ""
        result, _ = l.compare(l.arms(rows), self.pairs, self.placements)
        self.assertEqual(l.target_counts(result, 30), (2, 2))
        self.assertEqual(l.target_counts(result, 31), (0, 2))

    def test_one_boot_two_placements(self):
        rows = list(sample())
        for row in rows:
            if row["run"].startswith("second"):
                row["run"] = row["run"].replace("second", "first")
                row["round"] = str(int(row["round"]) + 2)
        for mode in ("large_l3", "vcpu_one_smt"):
            for row in rows:
                if int(row["round"]) > 2:
                    row["scheduling"] = mode
            _, ratios = l.compare(l.arms(rows), [("first", "first")], ("original", mode))
            self.assertEqual(len(ratios), 3)


if __name__ == "__main__":
    unittest.main()
