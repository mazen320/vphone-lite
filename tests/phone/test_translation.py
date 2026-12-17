"""Offline ABI, publication and timing checks using synthetic CPU rows."""
import ctypes as c
import struct
import unittest
from unittest.mock import call, patch

import translation as t


def legacy(count=0, ticks=0):
    return (count, ticks, 0, 0, 0, 0, 0)


class Probe(unittest.TestCase):
    def setUp(self):
        # Pack the native ABI independently of the reader's layout constants.
        self.buf = c.create_string_buffer(4160)
        self.base = c.addressof(self.buf)
        self.header = (b"VLT1", 1, 123, 64, 10_000_000)
        struct.pack_into("<4sIIIQ", self.buf, 0, *self.header)
        dll = patch.object(c, "WinDLL", create=True)
        self.api = dll.start().return_value
        self.addCleanup(dll.stop)
        self.api.OpenFileMappingW.return_value = 42
        self.api.MapViewOfFile.return_value = self.base

    def row(self, index, seq, count, ticks, *barriers):
        fmt = "<QQQQQQQQ" if barriers else "<QQQ40x"
        struct.pack_into(fmt, self.buf, 64 * (index + 1), seq, count, ticks, *barriers)

    def test_read_only_mapping_and_full_range(self):
        self.row(63, 6, 3, 1 << 63)
        with t.mapping(123, 10_000_000) as view:
            self.assertEqual(t.snapshot(view, 64), (legacy(),) * 63 + (legacy(3, 1 << 63),))
            self.row(0, 2, 1, 0)
            self.assertEqual(t.snapshot(view, 2), (legacy(1), legacy()))
            self.api.CloseHandle.assert_not_called()
        self.api.OpenFileMappingW.assert_called_once_with(4, 0, r"Local\VPhoneLiteTranslation-123")
        self.api.MapViewOfFile.assert_called_once_with(42, 4, 0, 0, 4160)
        self.api.UnmapViewOfFile.assert_called_once_with(self.base)
        self.api.CloseHandle.assert_called_once_with(42)
        with self.assertRaises(RuntimeError):
            t.snapshot(view, 2)

    def test_retry_only_the_updating_cpu(self):
        self.row(0, 2, 1, 55)
        self.row(1, 3, 1, 99)
        reads = []

        def sequence(address):
            reads.append(address)
            if len(reads) == 4:
                self.row(1, 4, 2, 150)
            if len(reads) == 5:  # A barrier published after the copy must trigger a retry.
                self.row(1, 6, 2, 150, 1, 92, 4, 2, 1)
            return c.c_uint64.from_address(address).value

        with t.mapping(123, 10_000_000) as view, patch.object(t, "_sequence", sequence):
            self.assertEqual(t.snapshot(view, 2), (legacy(1, 55), (2, 150, 1, 92, 4, 2, 1)))
        self.assertEqual(reads, [self.base + 64] * 2 + [self.base + 128] * 5)

    def test_abandoned_writer_and_cleanup(self):
        self.row(1, 1, 0, 0)
        with self.assertRaisesRegex(RuntimeError, "CPU 1"), t.mapping(123, 10_000_000) as view:
            t.snapshot(view, 2)
        self.assertEqual(self.api.mock_calls[-2:],
                         [call.UnmapViewOfFile(self.base), call.CloseHandle(42)])

    def test_unpublished_or_wrong_owner_version_capacity_clock(self):
        for index, value in enumerate((b"\0" * 4, 2, 124, 65, 1000)):
            with self.subTest(field=index):
                fields = list(self.header)
                fields[index] = value
                struct.pack_into("<4sIIIQ", self.buf, 0, *fields)
                with self.assertRaises(ValueError), t.mapping(123, 10_000_000):
                    self.fail("Bad header accepted")
                self.assertEqual(self.api.mock_calls[-2:],
                                 [call.UnmapViewOfFile(self.base), call.CloseHandle(42)])

    def test_mapping_and_argument_failures(self):
        for pid in (True, 0, -1, 1 << 32, "123"):
            with self.assertRaises(ValueError), t.mapping(pid, 10_000_000):
                self.fail("Bad PID accepted")
        self.api.OpenFileMappingW.assert_not_called()
        with patch.object(c, "WinError", create=True, return_value=OSError()), \
                patch.object(c, "get_last_error", create=True, return_value=2):
            self.api.OpenFileMappingW.return_value = None
            with self.assertRaises(RuntimeError), t.mapping(123, 10_000_000):
                self.fail("Missing mapping accepted")
            self.api.CloseHandle.assert_not_called()
            self.api.OpenFileMappingW.return_value = 42
            self.api.MapViewOfFile.return_value = None
            with self.assertRaises(RuntimeError), t.mapping(123, 10_000_000):
                self.fail("Missing view accepted")
        self.api.UnmapViewOfFile.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(42)
        self.api.MapViewOfFile.return_value = self.base + 1
        with self.assertRaises(ValueError), t.mapping(123, 10_000_000):
            self.fail("Unaligned view accepted")
        self.api.UnmapViewOfFile.assert_called_once_with(self.base + 1)

    def test_bounds(self):
        with t.mapping(123, 10_000_000) as view:
            for n in (0, 65, -1, True, 1.0):
                with self.subTest(n=n), self.assertRaises(ValueError):
                    t.snapshot(view, n)


class Intervals(unittest.TestCase):
    def test_sum_before_rounding_and_exclude_sep(self):
        before = (legacy(1, 1 << 60), legacy(), legacy(5, 300))
        after = (legacy(3, (1 << 60) + 6), legacy(1, 7), legacy(9, 123456))
        result = t.interval(before, after, 10_000_000)
        self.assertEqual(tuple(result), t.FIELDS)
        self.assertEqual(result, dict(translations=3, translation_ms=0.001,
                                      busiest_translation_ms=0.001,
                                      sep_translations=4, sep_translation_ms=12.316,
                                      barriers=0, barrier_ms=0, busiest_barrier_ms=0,
                                      empty_polls=0, queued_polls=0, fallbacks=0))
        self.assertEqual(t.interval(before, before, 1000), dict.fromkeys(t.FIELDS, 0))

    def test_overlapping_work_and_idle_sep(self):
        result = t.interval((legacy(),) * 3, (legacy(1, 350), legacy(4, 100), legacy()), 1000)
        self.assertEqual(result["translations"], 5)
        self.assertEqual(result["translation_ms"], 450)
        self.assertEqual(result["busiest_translation_ms"], 350)
        self.assertEqual(result["sep_translation_ms"], 0)

    def test_barriers_exclude_sep_and_include_zero_duration(self):
        before = ((0, 0, 4, 1 << 60, 500, 200, 3), legacy(), legacy(), legacy())
        after = ((0, 0, 6, (1 << 60) + 41, 520, 210, 4), (0, 0, 3, 9, 2, 8, 2),
                 (0, 0, 10, 0, 0, 0, 0), (0, 0, 99, 900, 900, 900, 99))
        result = t.interval(before, after, 10_000)
        self.assertEqual(result["barriers"], 15)
        self.assertEqual(result["barrier_ms"], 5)
        self.assertEqual(result["busiest_barrier_ms"], 4.1)
        self.assertEqual(result["empty_polls"], 22)
        self.assertEqual(result["queued_polls"], 18)
        self.assertEqual(result["fallbacks"], 3)

    def test_bad_barrier_updates(self):
        row = (1, 1, 4, 5, 6, 7, 1)
        for column in range(2, 7):
            for change in (-1, 1 << 64, False):
                bad = list(row)
                bad[column] = row[column] - 1 if change == -1 else change
                with self.subTest(column=column, change=change), self.assertRaises(ValueError):
                    t.interval((row, row), (row, tuple(bad)), 1000)
        # Positive deltas in each counter require a barrier. A barrier can
        # fall back at most once, even when cumulative totals look plausible.
        for delta in ((0, 1, 0, 0, 0), (0, 0, 1, 0, 0), (0, 0, 0, 1, 0),
                      (0, 0, 0, 0, 1), (1, 0, 0, 0, 2)):
            bad = tuple(a + b for a, b in zip(row, (0, 0, *delta)))
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                t.interval((row, row), (bad, row), 1000)

    def test_bad_intervals(self):
        initial = (legacy(3, 90), legacy(1, 5))
        for freq in (False, 0, -1, 1 << 63, 1.0):
            with self.assertRaises(ValueError):
                t.interval(initial, initial, freq)
        for bad in ((), initial[:1], initial * 33):
            with self.assertRaises(ValueError):
                t.interval(bad, bad, 1000)
        for bad in (initial * 2, (legacy(2, 100), legacy(5, 99)), (initial[0], legacy(2, 1)),
                    (legacy(3, 91), initial[1]), (initial[0], legacy(True, 5)),
                    (initial[0], legacy(1, -1)), (initial[0], legacy(1, 1 << 64)),
                    ((3, 90), initial[1])):
            with self.subTest(after=bad), self.assertRaises(ValueError):
                t.interval(initial, bad, 1000)


if __name__ == "__main__":
    unittest.main()
