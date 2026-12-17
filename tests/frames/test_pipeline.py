"""Interval analysis uses generated times only."""
import unittest

import pipeline as p
from test_export import session


def make(events=None):
    offsets = {k: [500 + 1000 * i] for i, k in enumerate(p.ORDER)}
    offsets["present"] = [41000]
    for i, k in enumerate(p.ORDER[2:]):
        offsets[k] = [42000 + i * 1000]
    offsets.update(events or {})
    counts = {k: len(ts) for k, ts in offsets.items()}
    gap = dict(start_us=0, duration_us=50000, counts=counts.copy(), at_turn=True)
    return dict(version=1, queue_us=[0, 50000], counts=counts, stages_us=offsets, gaps=[gap])


def record(data):
    item, = p.intervals(data, 2, 1)
    return dict(zip(p.FIELDS[4:], item))


class Pipeline(unittest.TestCase):
    def test_ordered_single_path(self):
        out = record(make())
        self.assertEqual(out["before_request_us"], 40500)
        self.assertEqual(out["display_wait_us"], 1000)
        self.assertEqual(out["first_callback_us"], 44000)
        self.assertEqual(sum(out[k + "_us"] for k in p.SPANS), out["duration_us"])

    def test_multiple_missing_and_overlapping_markers(self):
        for changes in ({"signal": [43000, 43900]}, {"returned": []}, {"acquired": [43333]}):
            out = record(make(changes))
            self.assertEqual(out["first_request_us"], 41000)
            self.assertIsNone(out["before_request_us"])

    def test_rounded_boundary_drops_ambiguous_offset(self):
        data = make({"present": [50000]})
        out = record(data)
        self.assertEqual(out["present_count"], 1)
        self.assertIsNone(out["first_request_us"])
        self.assertIsNone(out["display_wait_us"])

    def test_reject_bad_or_duplicate_intervals(self):
        for bad in ({"duration_us": 51000}, {"start_us": 5}, {"at_turn": "private"}):
            data = make()
            data["gaps"][0].update(bad)
            with self.assertRaises(ValueError):
                record(data)
        data = make()
        data["gaps"] *= 2
        with self.assertRaises(ValueError):
            list(p.intervals(data, 2, 2))

    def test_only_reduced_fields(self):
        doc = session()
        s = doc["rows"][0]["scroll"]
        s["presents"].update(calls=2, at_least_50ms=1)
        s["pipeline"] = make()
        row, = p.rows("a", doc)
        self.assertEqual(len(row), len(p.FIELDS))
        self.assertNotIn("unused", row)
        self.assertEqual(row[:4], ["a", 1, "original", 1])


if __name__ == "__main__":
    unittest.main()
