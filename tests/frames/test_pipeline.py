"""Interval analysis uses generated times only."""
import csv
import io
import json
import unittest
from unittest.mock import patch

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


def activity_session():
    doc = session()
    scroll = doc["rows"][0]["scroll"]
    scroll["pipeline"] = make()
    scroll["pipeline"]["queue_us"].extend([80000, 110000])
    scroll["presents"].update(calls=4, at_least_50ms=1, gaps_ms=[[0, 50]])
    scroll["input_events"] = 9
    scroll["activity"] = dict(
        threads=2, moves=9, excluded_pairs=3, longest_ack_us=520, longest_read_us=40,
        inside=dict(pairs=3, covered_us=40000, cycles_per_us=3.2, max_thread_cycles_per_us=2,
                    median_ack_us=100, p95_ack_us=250, private="unused"),
        outside=dict(pairs=2, covered_us=25000, cycles_per_us=2.5, max_thread_cycles_per_us=1.3,
                     median_ack_us=250.5, p95_ack_us=450), private="unused")
    return doc


class Pipeline(unittest.TestCase):
    def test_ordered_single_path(self):
        out = record(make())
        self.assertEqual(out["before_request_us"], 40500)
        self.assertEqual(out["display_wait_us"], 1000)
        self.assertEqual(out["first_callback_us"], 44000)
        self.assertEqual(sum(out[k + "_us"] for k in p.SPANS), out["duration_us"])

    def test_fifo_requires_ordered_unambiguous_markers(self):
        for cmd, ready, complete in (([39000], [39500], True), ([39000], [39000], True),
                                     ([], [39500], False), ([39000], [38500], False),
                                     ([39000, 39001], [39500], False)):
            data = make(dict(command=cmd, dependencies=ready, enqueued=[40000]))
            data["version"] = 2
            item, = p.intervals(data, 2, 1, fifo=True)
            self.assertEqual(len(item), len(p.FIFO_FIELDS) - 4)
            out = dict(zip(p.FIFO_FIELDS[4:], item))
            self.assertEqual(out["command_count"], len(cmd))
            self.assertEqual(out["first_command_us"], cmd[0] if cmd else None)
            self.assertNotIn("before_request_us", out)
            if complete:
                self.assertEqual(out["before_command_us"], 38500)
                self.assertEqual(out["dependency_wait_us"], ready[0] - cmd[0])
                self.assertEqual(out["before_present_us"], 1000)
                self.assertEqual(sum(out[k + "_us"] for k in p.FIFO_SPANS), 50000)
            else:
                self.assertTrue(all(out[k + "_us"] is None for k in p.FIFO_SPANS))

    def test_version_three_keeps_fifo_and_activity_columns(self):
        doc = activity_session()
        scroll = doc["rows"][0]["scroll"]
        for version in (2, 3):
            events = dict(command=[39000], dependencies=[39500], enqueued=[40000])
            if version == 3:
                events.update(first_encode=[45000], redraw=[])
            report = make(events)
            report.update(version=version, queue_us=[0, 50000, 80000, 110000])
            scroll["pipeline"] = report
            values = (list(p.rows("a", doc, fifo=True)),
                      list(p.rows("a", doc, fifo=True, activity=True)))
            if version == 2:
                expected = values
            else:
                self.assertEqual(values, expected)
                self.assertEqual(dict(zip(p.FIFO_FIELDS, values[0][0]))["before_command_us"], 38500)

    def test_reject_mixed_trace_versions(self):
        docs = []
        for version in (2, 3):
            doc = activity_session()
            extra = dict(first_encode=[], redraw=[]) if version == 3 else {}
            report = make(dict(command=[], dependencies=[], enqueued=[], **extra))
            report.update(version=version, queue_us=[0, 50000, 80000, 110000])
            doc["rows"][0]["scroll"]["pipeline"] = report
            docs.append(json.dumps(doc))
        with patch("sys.argv", ["pipeline.py", "--fifo", "a.json", "b.json"]), \
             patch.object(p.Path, "read_text", side_effect=docs), \
             patch("sys.stdout", new_callable=io.StringIO), \
             self.assertRaisesRegex(ValueError, "single renderer"):
            p.main()

    def test_version_three_checks_extra_counters(self):
        for bad in ("missing", "timestamp", "gap"):
            data = make(dict(command=[], dependencies=[], enqueued=[], first_encode=[45000], redraw=[]))
            data["version"] = 3
            if bad == "missing":
                del data["stages_us"]["redraw"]
            elif bad == "timestamp":
                data["stages_us"]["first_encode"] = [-1]
            else:
                data["gaps"][0]["counts"]["redraw"] = 1
            with self.assertRaises(ValueError):
                list(p.intervals(data, 2, 1, fifo=True))

    def test_incompatible_schema(self):
        for data, fifo in ((make(), True), (dict(make(), version=2), False),
                           (dict(make(), version=2), True)):
            with self.assertRaises(ValueError):
                list(p.intervals(data, 2, 1, fifo=fifo))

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

    def test_activity_csv_allowlist_and_no_warmup(self):
        with patch("sys.argv", ["pipeline.py", "--activity", "drag.json"]), \
             patch.object(p.Path, "read_text", return_value=json.dumps(activity_session())), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            p.main()
        self.assertNotIn("unused", out.getvalue())
        out.seek(0)
        row, = csv.DictReader(out)
        self.assertEqual(list(row), p.ACTIVITY_FIELDS)
        self.assertEqual(row["run"], "drag")
        self.assertEqual(row["inside_cycles_per_us"], "3.2")
        self.assertEqual(row["outside_median_ack_us"], "250.5")
        self.assertEqual(row["excluded_pairs"], "3")

    def test_gap_free_activity_keeps_blank_measurements(self):
        doc = activity_session()
        scroll = doc["rows"][0]["scroll"]
        scroll["pipeline"].update(queue_us=[0, 30000, 75000, 110000], gaps=[])
        scroll["presents"].update(at_least_50ms=0, long_at_turn=0, gaps_ms=[])
        scroll["activity"].update(inside=dict(pairs=0), excluded_pairs=6)
        row, = p.rows("drag", doc, activity=True)
        result = dict(zip(p.ACTIVITY_FIELDS, row))
        self.assertEqual(result["gaps_50"], 0)
        self.assertEqual(result["inside_pairs"], 0)
        self.assertIsNone(result["inside_cycles_per_us"])
        self.assertEqual(result["outside_pairs"], 2)

    def test_reject_invalid_activity(self):
        cases = [(None, "moves", 10), (None, "threads", True), (None, "excluded_pairs", 2),
                 (None, "longest_ack_us", -1), (None, "longest_read_us", "private"),
                 ("inside", "covered_us", 50001), ("outside", "covered_us", 60001),
                 ("inside", "pairs", 0), ("inside", "cycles_per_us", float("inf")),
                 ("outside", "median_ack_us", float("nan")), ("inside", "median_ack_us", True),
                 ("inside", "p95_ack_us", 550), ("inside", "max_thread_cycles_per_us", 3.5),
                 ("outside", "max_thread_cycles_per_us", 0.1)]
        for side, key, value in cases:
            doc = activity_session()
            data = doc["rows"][0]["scroll"]["activity"]
            (data[side] if side else data)[key] = value
            with self.subTest(side=side, key=key), self.assertRaises(ValueError):
                list(p.rows("drag", doc, activity=True))

    def test_activity_requires_report_and_consistent_pipeline(self):
        for key in ("activity", "gaps"):
            doc = activity_session()
            scroll = doc["rows"][0]["scroll"]
            if key == "activity":
                del scroll[key]
            else:
                scroll["pipeline"]["gaps"].clear()
            with self.assertRaises(ValueError):
                list(p.rows("drag", doc, activity=True))


if __name__ == "__main__":
    unittest.main()
