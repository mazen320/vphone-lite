import struct
import unittest
import os
from topology import parse, candidate, topology
from measure import checked_qmp, summary, translation_stats, active_scroll, module, HERE
import io
from measure import storage_counts, storage_delta
from unittest.mock import Mock


class Helpers(unittest.TestCase):
    def test_storage_ignores_backing_layers_and_detects_resets(self):
        q = Mock()
        stats = dict(rd_bytes=42, wr_bytes=0, rd_operations=1, wr_operations=0, flush_operations=0,
                     rd_total_time_ns=45000, wr_total_time_ns=0, flush_total_time_ns=0)
        device = {"stats": stats, "parent": {"stats": stats}, "device": "private"}
        q.cmd.return_value = {"return": [device, device]}
        totals = storage_counts(q)
        self.assertEqual(totals["rd_bytes"], 84)
        self.assertEqual(storage_delta(stats, totals), stats)
        self.assertIsNone(storage_delta(totals, stats))
        self.assertIsNone(storage_delta(None, totals))

    def test_qmp_error_cannot_reuse_a_stale_image(self):
        class Fake:
            def __init__(self, port):
                pass

            def cmd(self, name, **args):
                return {"return": {}} if name == "ok" else {"error": {}}

        q = checked_qmp(Fake, 1)
        self.assertIn("return", q.cmd("ok"))
        with self.assertRaisesRegex(RuntimeError, "screendump"):
            q.cmd("screendump", filename="example")
        with self.assertRaisesRegex(RuntimeError, "input-send-event"):
            q.cmd("input-send-event", events=[])

    def test_failed_termination_cannot_count_as_fast_launch(self):
        samples = [dict(app="a", appeared=t, settled=t, cpu_s=t, terminate_error=failed)
                   for t, failed in [(0.1, True), (1.5, False)]]
        row = dict(mode="stock", launch=samples, scroll=dict(input_events=40, guest=None, window=None))
        out = summary([row])["stock"]
        self.assertEqual(out["apps"]["a"], {"appearances": 1, "median_s": 1.5})
        self.assertEqual(out["appeared"], 1.5)
        self.assertEqual(out["terminate_errors"], 1)
        self.assertEqual(out["scroll_events"], 40)

    def test_scrolling_excludes_idle_carry_but_keeps_real_stalls(self):
        report = module("report", HERE.parent / "graphics" / "report.py")
        def interval(rate, gap):
            return (f"reims-vgpu stats: port 0: guest {rate}.0/s, max gap {gap}.0 ms; "
                    f"window {rate}.0/s, max gap {gap}.0 ms; window GPU -\r\n").encode()
        raw = interval(0, 6201) + interval(54, 6314) + interval(60, 50) + interval(0, 1040)
        data = active_scroll(report, io.BytesIO(raw), 0, len(raw))
        self.assertEqual(data["window"]["samples"], 2)
        self.assertEqual(data["window"]["mean_fps"], 30)
        self.assertEqual(data["window"]["longest_gap_ms"], 1040)
        with self.assertRaises(RuntimeError):
            active_scroll(report, io.BytesIO(raw), 0, len(interval(0, 6201)))

    def test_translation_counts(self):
        q = Mock()
        q.cmd.return_value = {"return": "gen code size   3111222333/4294967296\r\n"
                              "TB count     5300123\r\nTB flush count  2\r\n"}
        self.assertEqual(translation_stats(q),
                         dict(used_bytes=3111222333, capacity=4294967296, blocks=5300123, flushes=2))
        q.cmd.return_value = {"error": "unavailable"}
        with self.assertRaises(RuntimeError):
            translation_stats(q)

    def test_asymmetric_cache(self):
        records = bytearray()
        for core in range(16):
            record = bytearray(48)
            struct.pack_into("<II", record, 0, 0, len(record))
            struct.pack_into("<HQH", record, 30, 1, 3 << (core*2), 0)
            records += record
        for mb, mask in ((32, 0xffff0000), (96, 0xffff)):
            record = bytearray(56)
            struct.pack_into("<IIB", record, 0, 2, len(record), 3)
            struct.pack_into("<I", record, 12, mb << 20)
            struct.pack_into("<HQH", record, 38, 1, mask, 0)
            records += record
        rows = parse(records)
        self.assertEqual(candidate(rows, 0xffffffff), 0xffff)
        for data in (rows[:1], [rows[1], rows[1]], [dict(rows[0], cores=6), rows[1]]):
            with self.assertRaises(RuntimeError):
                candidate(data, 0xffffffff)
        with self.assertRaises(RuntimeError):
            candidate(rows, 0xffff0000)
        with self.assertRaises(ValueError):
            parse(records[:-12])

    @unittest.skipUnless(os.name == "nt", "Windows host check")
    def test_host_topology(self):
        self.assertIsInstance(topology(), list)

    def test_missing_launch_results_are_not_zero_times(self):
        row = dict(mode="reference", launch=[dict(appeared=-1, settled=-1, cpu_s=-1, terminate_error=True),
                                             dict(appeared=1.2, settled=2.5, cpu_s=3)],
                   scroll=dict(cores=2.4, guest=dict(mean_fps=51.0, lowest_fps=34.8,
                                          p95_interval_max_gap_ms=None), window=None))
        data = summary([row])["reference"]
        self.assertEqual(data["appeared_missing"], 1)
        self.assertEqual(data["terminate_errors"], 1)
        self.assertEqual(data["scroll_cores"], 2.4)
        self.assertEqual(data["appeared"], 1.2)
        self.assertIsNone(data["window_mean_fps"])
        self.assertIsNone(data["guest_p95_interval_max_gap_ms"])


if __name__ == "__main__":
    unittest.main()
