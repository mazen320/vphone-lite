"""Synthetic one-second schedules and private report fixtures."""
import csv
import io
import json
import unittest
from unittest.mock import patch

import pacing as p
from test_export import session


def capture(seconds=1, stamps=(100, 7000)):
    doc = session()
    doc.update(seconds=seconds, warmup={"private": "ignored"})
    scroll = doc["rows"][0]["scroll"]
    scroll.update(input_events=75 * seconds, hid={"begin_ns": 123456789012345})
    scroll["presents"].update(calls=len(stamps), first_ms=stamps[0] / 1000,
                              tail_ms=(seconds * p.SECOND + 2000 - stamps[-1]) / 1000)
    events = {k: list(stamps) if k != "redraw" else [] for k in p.STAGES}
    scroll["pipeline"] = dict(version=3, queue_us=list(stamps), stages_us=events,
                              counts={k: len(v) for k, v in events.items()})
    return doc


def output(doc):
    records = list(p.rows("run-a", doc))
    assert all(len(r) == len(p.FIELDS) for r in records)
    return [dict(zip(p.FIELDS, r)) for r in records]


class Pacing(unittest.TestCase):
    def test_exact_120hz_rounding_and_release_cutoff(self):
        # The release reply and two more queue calls lie outside the nominal drag.
        stamps = [(i * p.SECOND + 60) // 120 for i in range(121)] + [1001000]
        row, = output(capture(stamps=stamps))
        self.assertEqual([row[k] for k in ("signal", "first_encode", "redraw", "committed",
                                           "queue_calls")], [120, 120, 0, 120, 120])
        self.assertEqual(row["first_encode_intervals"], 119)
        self.assertEqual(row["first_encode_gt_8334us"], 0)
        self.assertEqual(row["queue_p95_us"], 8334)
        self.assertEqual(row["queue_tail_us"], 8333)

    def test_budget_thresholds_and_nearest_rank(self):
        stamps = [0]
        for delta in [8333] * 15 + [8334, 8335, 16666, 16667, 50000]:
            stamps.append(stamps[-1] + delta)
        data = dict(zip(p.METRICS, p.bucket(stamps, 0)))
        self.assertEqual(data["gt_8334us"], 4)
        self.assertEqual(data["ge_16667us"], 2)
        self.assertEqual(data["ge_50000us"], 1)
        self.assertEqual(data["p95_us"], 16667)
        self.assertEqual(data["worst_us"], 50000)

    def test_empty_seconds_and_interval_crossing_multiple_boundaries(self):
        records = output(capture(5, [1900000, 3000000]))
        self.assertEqual([r["second"] for r in records], list(range(5)))
        self.assertEqual([r["signal"] for r in records], [0, 1, 0, 1, 0])
        self.assertEqual([r["queue_intervals"] for r in records], [0, 0, 0, 1, 0])
        self.assertEqual(records[3]["queue_worst_us"], 1100000)
        self.assertEqual(records[3]["queue_lead_us"], 0)
        self.assertEqual(records[1]["queue_tail_us"], 100000)
        for i in (0, 2, 4):
            self.assertEqual(records[i]["first_encode_silence_us"], p.SECOND)
            self.assertIsNone(records[i]["first_encode_p95_us"])
            self.assertIsNone(records[i]["signal_worst_us"])

    def test_independent_markers_and_clipped_silence(self):
        doc = capture(2, [975000, 1040000, 1540000])
        trace = doc["rows"][0]["scroll"]["pipeline"]
        trace["stages_us"].update(first_encode=[975000, 1040000], redraw=[1540000], signal=[975000])
        trace["counts"].update(first_encode=2, redraw=1, signal=1)
        a, b = output(doc)
        self.assertEqual(a["first_encode_tail_us"], 25000)
        self.assertEqual(b["first_encode_lead_us"], 40000)
        self.assertEqual(b["first_encode_worst_us"], 65000)
        self.assertEqual(b["first_encode_silence_us"], 960000)
        self.assertEqual([b[k] for k in ("signal", "first_encode", "redraw", "queue_calls")],
                         [0, 1, 1, 2])

    def test_reject_inconsistent_missing_or_untrusted_data(self):
        for mutate in (lambda d, s, t: d.update(clocked=1),
                       lambda d, s, t: d.update(order="1"),
                       lambda d, s, t: d.update(position="secret"),
                       lambda d, s, t: s.update(skipped_targets=1),
                       lambda d, s, t: t.update(version=2),
                       lambda d, s, t: t["counts"].update(first_encode=True),
                       lambda d, s, t: t["stages_us"].pop("redraw"),
                       lambda d, s, t: t["counts"].update(secret=1),
                       lambda d, s, t: t["stages_us"].update(committed=[200, 100]),
                       lambda d, s, t: t["stages_us"].update(signal=[100, "secret"]),
                       lambda d, s, t: t["stages_us"].update(signal=[100, 5000000]),
                       lambda d, s, t: s["presents"].update(calls=3),
                       lambda d, s, t: s["presents"].update(tail_ms=0)):
            doc = capture()
            scroll = doc["rows"][0]["scroll"]
            mutate(doc, scroll, scroll["pipeline"])
            with self.assertRaises(ValueError):
                output(doc)
        for name in ("signal", "first_encode", "queue"):
            doc = capture()
            scroll = doc["rows"][0]["scroll"]
            trace = scroll["pipeline"]
            if name == "queue":
                trace["queue_us"] = []
                scroll["presents"]["calls"] = 0
            else:
                trace["stages_us"][name] = []
                trace["counts"][name] = 0
            with self.subTest(name=name), self.assertRaises(ValueError):
                output(doc)

    def test_cli_numeric_allowlist_and_unique_labels(self):
        with patch("sys.argv", ["pacing.py", "trial-1.json"]), \
             patch.object(p.Path, "read_text", return_value=json.dumps(capture())), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            p.main()
        text = out.getvalue()
        self.assertNotIn("private", text)
        self.assertNotIn("123456789012345", text)
        row, = csv.DictReader(io.StringIO(text))
        self.assertEqual(row["run"], "trial-1")
        self.assertEqual(row["round"], "1")
        for paths in (["first/a.json", "second/A.json"], ["=unsafe.json"]):
            with patch("sys.argv", ["pacing.py", *paths]), patch("sys.stderr", io.StringIO()), \
                 patch.object(p.Path, "read_text", return_value=json.dumps(capture())), \
                 self.assertRaises(SystemExit):
                p.main()


if __name__ == "__main__":
    unittest.main()
