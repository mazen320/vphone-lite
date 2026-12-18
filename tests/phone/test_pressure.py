"""Memory recorder tests. The live check samples only this interpreter."""
from contextlib import ExitStack
import csv
import io
import os
import unittest
from unittest.mock import Mock, patch

import pressure


class Pressure(unittest.TestCase):
    def test_pages_and_bytes_stay_distinct(self):
        host = pressure.Host(available=256, committed=1200, limit=1300, total=1024, page_size=4096)
        proc = pressure.Process(ws=2**20, peak_ws=2**21, private=2**19, peak_pagefile=2**22, faults=52)
        values = pressure.metrics(host, proc, None)
        self.assertEqual(values, dict(visible_mib=4, available_mib=1, commit_mib=4.69, limit_mib=5.08,
                                      headroom_mib=0.39, page_reads_s=None, resident_mib=1,
                                      peak_resident_mib=2, private_mib=0.5, peak_commit_mib=4, faults=52))
        host.page_size = 0
        with self.assertRaises(ValueError):
            pressure.metrics(host, proc, 0)

    def test_code_allocation_is_separate_from_total_commit(self):
        records = pressure.measure.module("records", pressure.measure.HERE.parent / "tcg" / "records.py")
        mib = 2**20
        ranges = [[2048 * mib, 256 * mib, 256 * mib - 4096], [4 * mib, mib, mib]]
        with patch.object(records, "process_reservations", return_value=ranges) as read:
            self.assertEqual(pressure.code_metrics(records, 10, 2048),
                             dict(code_reserved_mib=2048, code_committed_mib=256,
                                  code_executable_mib=255.996))
            read.assert_called_once_with(10, code=True)
            with self.assertRaises(RuntimeError):
                pressure.code_metrics(records, 10, 1024)
            ranges.append(ranges[0])
            with self.assertRaises(RuntimeError):
                pressure.code_metrics(records, 10, 2048)

    def test_arena_needs_usable_capacity(self):
        self.assertTrue(pressure.valid_capacity(2048, 2147115008))
        self.assertTrue(pressure.valid_capacity(1024, 2**30 - 40 * 5120))
        for cache, size in ((None, 2147115008), (1024, 2147115008), (2048, 2**31),
                            (2048, 0), (2048, 2147115009), (2048, 2**31 - 1025 * 5120)):
            self.assertFalse(pressure.valid_capacity(cache, size))

    def test_one_scan_for_code_and_records(self):
        records = pressure.measure.module("records", pressure.measure.HERE.parent / "tcg" / "records.py")
        mib = 2**20
        # Recorded reservation for 72 regions with a nominal 2 GiB code cache.
        regions = iter([(0x40, 1, 64 * mib, True), (0x40, 1, 1984 * mib, False),
                        (4, 2, 16 * mib, True), (4, 2, 1610350592 - 16 * mib, False)])

        def query(handle, base, ptr, length):
            region = next(regions, None)
            if region is None:
                return 0
            r = ptr._obj
            r.protection, r.allocation, r.size, committed = region
            r.base, r.kind = base, 0x20000
            r.state, r.current = (0x1000, r.protection) if committed else (0x2000, 0)
            return length

        kernel = Mock()
        kernel.VirtualQueryEx.side_effect = query
        with patch.object(records, "os") as system, \
                patch.object(records.c, "WinDLL", return_value=kernel, create=True), \
                patch.object(records.c, "get_last_error", return_value=87, create=True):
            system.name = "nt"
            values = pressure.code_metrics(records, 10, 2048, 2147115008)
        self.assertEqual(kernel.VirtualQueryEx.call_count, 5)
        self.assertEqual(values, dict(code_reserved_mib=2048, code_committed_mib=64,
                                      code_executable_mib=64, arena_reserved_mib=1535.75,
                                      arena_committed_mib=16))
        data = [1610350592, 16 * mib]
        for bad in ([], [data, data], [[data[0], mib + 1]]):
            with patch.object(records, "process_reservations", return_value=([[2048*mib, mib, mib]], bad)):
                with self.assertRaises(RuntimeError):
                    pressure.code_metrics(records, 10, 2048, 2147115008)

    def test_only_full_duration_gets_completion_mark(self):
        for early in (True, False):
            clock = [0]
            output = io.StringIO()
            def sleep(n):
                clock[0] += n

            def sample():
                if early and clock[0] >= 7:
                    return None
                return dict(available_mib=10, page_reads_s=None if clock[0] == 0 else 0)

            self.assertEqual(pressure.record(sample, output, 7, lambda: clock[0], sleep), not early)
            rows = list(csv.DictReader(io.StringIO(output.getvalue())))
            self.assertEqual([float(row["seconds"]) for row in rows], [0, 5] if early else [0, 5, 7])
            self.assertEqual(rows[0]["page_reads_s"], "")
            self.assertEqual(rows[1]["page_reads_s"], "0")
            self.assertEqual([row["complete"] for row in rows], ["0", "0"] if early else ["0", "0", "1"])

    def test_summary_keeps_worst_sample_and_distinguishes_missing_reads(self):
        rows = [dict(seconds="0", available_mib="512", headroom_mib="123", peak_resident_mib="6200",
                     page_reads_s="")]
        self.assertIn("unavailable", pressure.summary(rows))
        rows.append(dict(rows[0], seconds="11", headroom_mib="882", peak_resident_mib="7030", page_reads_s="0"))
        text = pressure.summary(rows)
        for value in ("11.0 s", "123 MiB", "7030 MiB", "0.0/s"):
            self.assertIn(value, text)
        self.assertNotIn("unavailable", text)

    def test_unavailable_and_invalid_counters(self):
        api = Mock()
        api.PdhOpenQueryW.return_value = 0
        api.PdhAddEnglishCounterW.return_value = 1
        with patch.object(pressure.c, "WinDLL", return_value=api, create=True), ExitStack() as stack:
            self.assertIsNone(pressure.page_reads(stack)())
            api.PdhAddEnglishCounterW.return_value = api.PdhCollectQueryData.return_value = 0
            read = pressure.page_reads(stack)
            def format_rate(counter, fmt, kind, result):
                result._obj.status = status
                result._obj.value = number
                return 0
            api.PdhGetFormattedCounterValue.side_effect = format_rate
            for status, number, expected in [(2, 4, None), (0, -1, None), (0, float("nan"), None),
                                               (0, 0, 0), (1, 2.25, 2.25)]:
                self.assertEqual(read(), expected)
        self.assertEqual(api.PdhCloseQuery.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows counters")
    def test_local_process(self):
        with ExitStack() as stack:
            values = pressure.sampler(stack, os.getpid())()
        for key in ("visible_mib", "commit_mib", "resident_mib", "private_mib", "faults"):
            self.assertGreater(values[key], 0)
        self.assertGreaterEqual(values["peak_resident_mib"], values["resident_mib"])
        self.assertTrue(all(type(v) in (int, float) or v is None for v in values.values()))


if __name__ == "__main__":
    unittest.main()
