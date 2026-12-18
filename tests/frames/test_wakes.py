"""Offline wake probe tests using synthetic Windows mappings and QPC ticks."""
import ctypes as c
import struct
import unittest
from unittest.mock import patch

import wakes


class WakeProbe(unittest.TestCase):
    def setUp(self):
        # Lay out only the two CPU rows touched by these tests, independently
        # of the reader constants. Verify the full mapping size at open.
        self.stride = 64 + 32768 * 32
        self.buf = c.create_string_buffer(64 + 2 * self.stride)
        self.base = c.addressof(self.buf)
        struct.pack_into("<4sIIIQ", self.buf, 0, b"VLW1", 1, 123, 64, 10_000_000)
        dll = patch.object(c, "WinDLL", create=True)
        self.api = dll.start().return_value
        self.addCleanup(dll.stop)
        self.api.OpenFileMappingW.return_value = 42
        self.api.MapViewOfFile.return_value = self.base

    def publish(self, cpu, serial, start, kick, returned):
        base = 64 + cpu * self.stride
        pos = base + 64 + (serial - 1) % 32768 * 32
        struct.pack_into("<QQQQ", self.buf, pos, serial, start, kick, returned)
        struct.pack_into("<Q", self.buf, base, serial)

    def test_read_only_mapping_and_ring_wrap(self):
        self.publish(0, 32767, 1, 2, 3)
        with wakes.mapping(123, 10_000_000) as view:
            first = wakes.snapshot(view, 2)
            self.assertEqual(first, (32767, 0))
            self.publish(0, 32768, 10, 15, 20)
            self.publish(0, 32769, 21, 0, 30)
            self.publish(1, 1, 10, 11, 12)
            self.assertEqual(wakes.read(view, first),
                             [(0, 10, 15, 20), (0, 21, 0, 30), (1, 10, 11, 12)])
            self.assertEqual(wakes.read(view, wakes.snapshot(view, 2)), [])
        self.api.OpenFileMappingW.assert_called_once_with(4, 0, r"Local\VPhoneLiteWake-123")
        self.api.MapViewOfFile.assert_called_once_with(42, 4, 0, 0, 64 + 64 * self.stride)
        self.api.UnmapViewOfFile.assert_called_once_with(self.base)
        self.api.CloseHandle.assert_called_once_with(42)
        with self.assertRaises(RuntimeError):
            wakes.snapshot(view, 1)

    def test_reject_unpublished_or_mismatched_header_and_close(self):
        for pos in (0, 4, 8, 12, 16):
            old = self.buf[pos]
            self.buf[pos] = old[0] ^ 1
            with self.assertRaises(ValueError), wakes.mapping(123, 10_000_000):
                self.fail("Invalid header accepted")
            self.buf[pos] = old
        self.assertEqual(self.api.UnmapViewOfFile.call_count, 5)
        self.assertEqual(self.api.CloseHandle.call_count, 5)

    def test_full_ring_overrun_reset_and_invalid_counts(self):
        with wakes.mapping(123, 10_000_000) as view:
            for serial in range(2, 32770):
                self.publish(0, serial, serial, serial, serial)
            self.assertEqual(len(wakes.read(view, (1,))), 32768)
            for first in ((0,), (32770,), (-1,), (True,), (), (0,) * 65):
                with self.assertRaises(ValueError):
                    wakes.read(view, first)

    def test_unpublished_and_overwritten_during_copy(self):
        with wakes.mapping(123, 10_000_000) as view:
            self.publish(0, 1, 10, 11, 12)
            struct.pack_into("<Q", self.buf, 128, 0)
            with self.assertRaises(ValueError):
                wakes.read(view, (0,))
            self.publish(0, 1, 10, 11, 12)
            copy = c.string_at

            def racing_copy(address, size):
                data = copy(address, size)
                self.publish(0, 32769, 20, 21, 22)
                return data

            with patch.object(c, "string_at", racing_copy), self.assertRaises(ValueError):
                wakes.read(view, (0,))

    def test_nonmonotonic_intervals(self):
        with wakes.mapping(123, 10_000_000) as view:
            self.publish(0, 1, 10, 11, 12)
            for start, returned in ((0, 20), (11, 14), (20, 19)):
                self.publish(0, 2, start, 0, returned)
                with self.assertRaises(ValueError):
                    wakes.read(view, (0,))


class WakeWindows(unittest.TestCase):
    def test_completion_bounds_and_unrounded_thresholds(self):
        # 25.1 us is late and 999.9 us is below 1 ms even though both
        # values round to the threshold in the integer report.
        events = [(0, 1, 2, 3), (0, 9000, 9250, 20000), (0, 20100, 20351, 30350),
                  (1, 19000, 19000, 30500), (1, 31000, 31000, 41000), (1, 42000, 0, 50000)]
        self.assertEqual(wakes.summarize(events, 20000, 50000, 10_000_000, 2),
                         dict(waits=4, unmatched=0, early=3, early_us=3225,
                              total_us=4225, busiest_us=2150, worst_us=1150, slow=3))

    def test_missing_and_out_of_interval_kicks(self):
        events = [(0, 100, 0, 200), (0, 300, 299, 400),
                  (0, 500, 601, 600), (0, 700, 700, 700)]
        self.assertEqual(wakes.summarize(events, 0, 800, 1_000_000, 1),
                         dict(waits=4, unmatched=3, early=1, early_us=0,
                              total_us=0, busiest_us=0, worst_us=0, slow=0))
        self.assertFalse(any(wakes.summarize(events, 701, 800, 1_000_000, 1).values()))

    def test_round_once_and_reject_invalid_inputs(self):
        events = [(0, 1, 1, 5), (0, 10, 10, 14)]
        result = wakes.summarize(events, 0, 20, 10_000_000, 1)
        self.assertEqual((result["total_us"], result["early_us"], result["worst_us"]), (1, 1, 0))
        for window in ((20, 20, 1, 1), (0, 20, 0, 1), (0, 20, 1, 65), (0, 20, 1, 0)):
            with self.assertRaises(ValueError):
                wakes.summarize(events, *window)
        with self.assertRaises(ValueError):
            wakes.summarize([(1, 1, 2, 3)], 0, 10, 1, 1)


if __name__ == "__main__":
    unittest.main()
