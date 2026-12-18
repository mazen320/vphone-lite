"""Synthetic phase measurements. No running phone or timing layer required."""
from contextlib import nullcontext
import ctypes as c
from dataclasses import replace
import json
import os
import threading
import unittest
from unittest.mock import Mock, patch

import phases
import presents


def machine():
    q = Mock()
    # Out of order, with SEP first. Only the cpu-index determines its role.
    q.cmd.side_effect = [{"return": {"cpus": 2, "maxcpus": 3}},
                         {"return": [{"cpu-index": i, "thread-id": 99901 + i} for i in (2, 0, 1)]}]
    return q


def ring(*calls, initial=0):
    data = c.create_string_buffer(presents.SIZE)
    presents.HEADER.pack_into(data, 0, 1000, 2, presents.CAPACITY, initial + len(calls))
    for i, row in enumerate(calls, initial):
        offset = presents.HEADER.size + (i % presents.CAPACITY) * presents.RECORD.size
        presents.RECORD.pack_into(data, offset, *row)
    return data


class Phases(unittest.TestCase):
    def setUp(self):
        self.source = Mock(frequency=1000, view=ring())
        self.a = phases.Mark(self.source, 0.1, 100, 10, (1, 2, 3), 0)
        self.b = phases.Mark(self.source, 1.1, 1100, 20, (4, 6, 4), 0)

    def test_zero_and_one_complete_call(self):
        self.source.view = ring((95, 110, 0, 1), (1099, 1120, 0, 1))
        empty = phases.interval(self.a, self.b)
        self.assertEqual(empty["calls"], 0)
        self.assertEqual(empty["first_ms"], 1000)
        self.assertEqual(empty["tail_ms"], 1000)
        self.assertEqual(empty["present_total_ms"], 0)
        self.assertIsNone(empty["present_max_ms"])
        self.assertIsNone(empty["interval_max_ms"])
        self.source.view = ring((250, 260, presents.SUBOPTIMAL, 1))
        single = phases.interval(self.a, self.b)
        self.assertEqual(single["first_ms"], 150)
        self.assertEqual(single["tail_ms"], 850)
        self.assertEqual(single["present_total_ms"], 10)
        self.assertIsNone(single["interval_p95_ms"])

    def test_export_skips_warmup_and_keeps_misses(self):
        stats = phases.interval(self.a, self.b)
        stats["unknown"] = "private"
        row = dict(mode="large_l3", change_s=1, content_s=1, scroll_confirmed_s=None,
                   phases={"change": stats}, icon="private")
        doc = dict(warmup=row, rows=[row], order="1")
        rows = list(phases.observations("a-1", doc))
        self.assertEqual(len(rows), 3)
        self.assertNotIn("private", json.dumps(rows))
        self.assertEqual(rows[0][:6], ["a-1", 1, "large_l3", "change", 1, 1])
        self.assertEqual(rows[1][4:], [1] + [None] * len(phases.FIELDS))
        self.assertEqual(rows[2][4:], [None] * (1 + len(phases.FIELDS)))

    def test_one_smt_alternates_with_original(self):
        row = dict(mode="original", change_s=1, content_s=2, scroll_confirmed_s=3,
                   phases={"change": phases.interval(self.a, self.b)})
        doc = dict(warmup=row, rows=[row, dict(row, mode="vcpu_one_smt")], order="05")
        self.assertEqual([r[2] for r in phases.observations("run", doc)],
                         ["original"] * 3 + ["vcpu_one_smt"] * 3)

    def test_export_rejects_bad_order_labels_and_measurements(self):
        row = dict(mode="original", change_s=1, content_s=2, scroll_confirmed_s=3,
                   phases={"change": phases.interval(self.a, self.b)})
        doc = dict(warmup=row, rows=[row], order="0")
        for name, order in [("=bad", "0"), ("a", "1"), ("a", "00")]:
            with self.assertRaises(ValueError):
                list(phases.observations(name, dict(doc, order=order)))
        for value in ("private", float("inf"), True, -1):
            row["phases"]["change"]["vcpu_s"] = value
            with self.assertRaises(ValueError):
                list(phases.observations("a", doc))

    def test_translation_and_control_export(self):
        a = replace(self.a, generated=((10, 100, 5, 20, 3, 4, 1), (1, 2, 0, 0, 0, 0, 0), (0,) * 7))
        b = replace(self.b, generated=((14, 106, 7, 25, 5, 8, 2), (2, 10, 1, 3, 1, 0, 0),
                                      (1, 3, 9, 999, 8, 7, 6)))
        result = phases.interval(a, b)
        self.assertEqual(result["translations"], 5)
        self.assertEqual(result["translation_ms"], 14)
        self.assertEqual(result["sep_translation_ms"], 3)
        row = dict(mode="original", change_s=1, content_s=2, button_confirmed_s=3,
                   phases={"button": result})
        doc = dict(app="calendar", translations=True, warmup=row, rows=[row], order="0")
        rows = list(phases.observations("app", doc, translations=True))
        self.assertEqual(rows[2][3:5], ["button", 3])
        self.assertEqual(rows[2][-11:], [5, 14, 8, 1, 3, 3, 8, 5, 3, 4, 1])
        self.assertEqual(rows[0][-11:], [None] * 11)
        with self.assertRaises(ValueError):
            phases.interval(a, self.b)
        for change in [dict(app="private"), dict(translations=False)]:
            with self.assertRaises(ValueError):
                list(phases.observations("app", dict(doc, **change), translations=True))

    def test_wrap_and_nearest_rank(self):
        start = presents.CAPACITY - 1
        calls = [(100 + i * 10, 101 + i * 10, 0, 1) for i in range(20)]
        self.source.view = ring(*calls, (500, 505, 0, 1), initial=start)
        stats = phases.interval(replace(self.a, count=start), replace(self.b, count=start + 21))
        self.assertEqual(stats["calls"], 21)
        self.assertEqual(stats["interval_p95_ms"], 10)
        self.assertEqual(stats["interval_max_ms"], 210)
        self.assertEqual(stats["present_total_ms"], 25)
        self.assertEqual(stats["present_max_ms"], 5)

    def test_invalid_samples(self):
        for b in [replace(self.b, source=Mock()), replace(self.b, tick=100),
                  replace(self.b, total=5), replace(self.b, count=1)]:
            with self.assertRaises(ValueError):
                phases.interval(self.a, b)
        for bad in (ring(initial=presents.CAPACITY), ring((200, 201, -4, 1)),
                    ring((200, 201, 0, 1), (210, 214, 0, 2))):
            self.source.view = bad
            with self.assertRaises(ValueError):
                phases.interval(self.a, self.b)

    def test_query_and_verify_ownership(self):
        q = machine()
        q.cmd.side_effect = [{"return": {"cpus": 2, "maxcpus": 2}}, {"return": []}]
        with self.assertRaises(ValueError):
            phases.cpu_threads(q)
        api = Mock()
        api.GetProcessIdOfThread.return_value = 8
        with patch.object(phases, "kernel", return_value=api), self.assertRaises(RuntimeError):
            phases.Probe(7, machine())
        self.assertEqual(api.CloseHandle.call_count, 4)

    @unittest.skipUnless(os.name == "nt", "Windows counter check")
    def test_windows_counters_on_this_python_process(self):
        # Exercise the actual ctypes signatures on our own threads only.
        freq = c.c_int64()
        self.assertTrue(phases.kernel().QueryPerformanceFrequency(c.byref(freq)))
        data = ring()
        presents.HEADER.pack_into(data, 0, freq.value, 2, presents.CAPACITY, 0)
        done = threading.Event()
        helper = threading.Thread(target=done.wait)
        helper.start()
        try:
            ids = (threading.get_native_id(), helper.native_id)
            q = Mock()
            q.cmd.side_effect = [{"return": {"cpus": 1, "maxcpus": 2}},
                                 {"return": [{"cpu-index": i, "thread-id": t} for i, t in enumerate(ids)]}]
            with patch.object(presents, "mapped_ring", return_value=nullcontext(data)), \
                    phases.Probe(os.getpid(), q) as probe:
                stats = probe.interval(probe.snapshot(), probe.snapshot())
                self.assertEqual(stats["vcpus"], 1)
                self.assertGreater(stats["elapsed_s"], 0)
        finally:
            done.set()
            helper.join()

    def test_marks_track_both_cpu_counters_and_separate_sep(self):
        api = Mock()
        api.OpenProcess.return_value = 7
        api.OpenThread.side_effect = lambda flags, inherit, tid: tid
        api.GetProcessIdOfThread.return_value = 7
        now = {7: 0, 99901: 0, 99902: 0, 99903: 0}

        def read(handle, created, exited, kernel, user):
            kernel._obj.value = now[handle]
            user._obj.value = now[handle] * 3
            return True

        def frequency(out):
            out._obj.value = 1000
            return True

        api.GetThreadTimes.side_effect = api.GetProcessTimes.side_effect = read
        api.QueryPerformanceFrequency.side_effect = frequency
        with patch.object(phases, "kernel", return_value=api), \
                patch.object(presents, "mapped_ring", return_value=nullcontext(ring())), \
                patch.object(presents, "ticks", side_effect=[100, 1100]), phases.Probe(7, machine()) as probe:
            first = probe.snapshot()
            now.update({7: 5000000, 99901: 1500000, 99902: 500000, 99903: 2000000})
            last = probe.snapshot()
            stats = probe.interval(first, last)
            self.assertEqual(stats["cpu_s"], 2)
            self.assertEqual(stats["vcpu_s"], 0.8)
            self.assertEqual(stats["vcpu_cores"], 0.8)
            self.assertEqual(stats["busiest_vcpu_fraction"], 0.6)
            self.assertEqual(stats["sep_s"], 0.8)
            self.assertEqual(stats["other_cpu_s"], 0.4)
            self.assertNotIn("9990", json.dumps(stats))
        self.assertEqual(api.CloseHandle.call_count, 4)
        with self.assertRaises(ValueError):
            phases.interval(first, last)


if __name__ == "__main__":
    unittest.main()
