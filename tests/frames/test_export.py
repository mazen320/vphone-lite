"""Check summary and relative-time export without a phone."""
import unittest

import export


def session():
    p = dict(interval_ms=dict(p50=5, p95=20, p99=50, max=70), calls=90,
             in_present_ms={"max": 1}, outside_present_ms={"max": 69},
             first_ms=5, tail_ms=10, at_least_50ms=2, long_at_turn=1,
             long_inside_ms=2, long_outside_ms=118, gaps_ms=[[470, 50], [610, 70]])
    row = dict(mode="original", scroll=dict(input_events=75, skipped_targets=0, cores=3,
                                            window={"mean_fps": 90}, presents=p))
    return dict(rows=[row], warmup=row, clocked=True, order="0", position="top",
                leg_ms=500, seconds=1, private="unused")


class Export(unittest.TestCase):
    def test_restricted_vcpu_mask_label(self):
        doc = session()
        doc["order"] = "5"
        doc["rows"][0]["mode"] = "vcpu_one_smt"
        row, = export.observations("smttop", doc)
        self.assertEqual(row[export.FIELDS.index("scheduling")], "vcpu_one_smt")

    def test_warmup_excluded_and_round_kept(self):
        doc = session()
        self.assertEqual(list(export.observations("top", doc, True)),
                         [["top", 1, 500, 470, 50], ["top", 1, 500, 610, 70]])
        p = doc["rows"][0]["scroll"]["presents"]
        p.update(at_least_50ms=0, gaps_ms=[])
        self.assertEqual(list(export.observations("top", doc, True)), [])
        row, = export.observations("top", doc)
        self.assertEqual(len(row), len(export.FIELDS))
        self.assertNotIn("unused", row)

    def test_reject_missing_or_invalid_gaps(self):
        for gaps in ([], [[470, 49], [610, 70]], [["private", 50], [610, 70]], [[0, 50], [610, float("nan")]]):
            doc = session()
            doc["rows"][0]["scroll"]["presents"]["gaps_ms"] = gaps
            with self.assertRaises(ValueError):
                list(export.observations("top", doc, True))


if __name__ == "__main__":
    unittest.main()
