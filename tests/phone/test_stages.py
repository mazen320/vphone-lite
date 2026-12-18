"""Synthetic rings only. No emulator or live mapping needed."""
import ctypes as c
import json
import unittest
from unittest.mock import patch

import stages as s
from test_presents import ring as frames


def ring(rows=(), first=0, version=1):
    buf = bytearray(s.SIZE)
    s.HEADER.pack_into(buf, 0, 1000, version, s.CAPACITY, first + len(rows))
    for i, row in enumerate(rows, first):
        tick, stage = row[:2]
        slot = row[2] if len(row) == 3 else 0
        offset = s.HEADER.size + i % s.CAPACITY * s.RECORD.size
        shift = 16 if version == 4 else 8
        s.RECORD.pack_into(buf, offset, tick, ((i + 1) << shift) | (slot << 8) | stage)
    return buf


class StageTimings(unittest.TestCase):
    def test_wrapped_reservations_and_gap_boundaries(self):
        first = s.CAPACITY - 2
        data = ring([(999, 1), (1500, 4), (1460, 4), (1460, 1), (1510, 9),
                     (1600, 9), (1000, 3), (1700, 7), (1559, 5)], first)
        calls = frames([(1100, 1101, 0, 1), (1450, 1451, 0, 1), (1460, 1462, 0, 1),
                        (1510, 1511, 0, 1), (1599, 1601, 0, 1)])
        stats = s.summarize(data, first, 1000, 1600, calls, 1, 500)
        self.assertEqual(stats["queue_us"], [450000, 460000, 510000])
        self.assertEqual(stats["stages_us"]["callback"], [460000, 500000])
        self.assertEqual(stats["stages_us"]["signal"], [0])
        self.assertEqual(stats["stages_us"]["returned"], [510000])
        self.assertEqual(stats["stages_us"]["acquire"], [559000])
        self.assertEqual(sum(stats["counts"].values()), 6)
        self.assertEqual(len(stats["counts"]), 9)
        counts = dict.fromkeys(s.NAMES, 0)
        counts.update(present=1, callback=2)
        self.assertEqual(stats["gaps"], [dict(start_us=460000, duration_us=50000,
                                              at_turn=True, counts=counts)])
        self.assertEqual(json.loads(json.dumps(stats)), stats)

    def test_versioned_display_commands(self):
        calls = frames([(1100, 1101, 0, 1), (1200, 1201, 0, 1)])
        data = ring([(1199, 12), (1100, 10), (1111, 11), (1200, 10)], version=2)
        report = s.summarize(data, 0, 1000, 1300, calls, 0, 500)
        self.assertEqual(report["version"], 2)
        self.assertEqual(report["stages_us"]["command"], [100000, 200000])
        gap, = report["gaps"]
        self.assertEqual([gap["counts"][k] for k in s.SCHEMAS[2][9:]], [1, 1, 1])
        for version, stage in ((2, 0), (2, 13), (1, 10), (3, 15), (5, 1)):
            with self.subTest(version=version, stage=stage), self.assertRaises(ValueError):
                s.summarize(ring([(1130, stage)], version=version), 0, 1000, 1300, calls, 0, 500)

    def test_version_three_separates_first_encode_and_redraw(self):
        # Encode events are independent of queue starts. A late commit or a
        # repeated encode may land on the other side of the gap boundary.
        calls = frames([(1100, 1101, 0, 1), (1200, 1201, 0, 1)])
        first = s.CAPACITY - 2
        data = ring([(1110, 10), (1120, 6), (1199, 14), (1130, 13), (1140, 7),
                     (1200, 14), (1300, 13)], first, version=3)
        report = s.summarize(data, first, 1000, 1300, calls, 0, 500)
        self.assertEqual(report["version"], 3)
        self.assertEqual(tuple(report["counts"]), s.SCHEMAS[2] + ("first_encode", "redraw"))
        self.assertEqual(report["stages_us"]["first_encode"], [130000])
        self.assertEqual(report["stages_us"]["redraw"], [199000, 200000])
        self.assertEqual(report["counts"]["redraw"], 2)
        gap, = report["gaps"]
        for name in ("command", "acquired", "first_encode", "redraw", "committed"):
            self.assertEqual(gap["counts"][name], 1)

    def test_fifo_queues_clipping_and_equal_tick_order(self):
        first = s.CAPACITY - 2
        rows = [(999, 15, 63), (1120, 22, 63), (1120, 10, 0), (1000, 15, 0),
                (1100, 11, 63), (1150, 12, 63), (1150, 12, 0), (1100, 1),
                (1110, 13), (1130, 14), (1199, 10, 63), (1200, 22, 0)]
        calls = frames([(1100, 1101, 0, 1), (1150, 1151, 0, 1)])
        report = s.summarize(ring(rows, first, 4), first, 1000, 1200, calls, 0, 500)
        self.assertEqual(report["version"], 4)
        self.assertEqual(report["fifo_us"], [
            [0, 15, 0], [100000, 11, 63], [120000, 22, 63], [120000, 10, 0],
            [150000, 12, 63], [150000, 12, 0], [199000, 10, 63]])
        self.assertEqual(report["stages_us"]["command"], [120000, 199000])
        self.assertEqual(report["stages_us"]["redraw"], [130000])
        self.assertEqual(report["queue_us"], [100000, 150000])
        gap, = report["gaps"]
        self.assertEqual(gap["counts"]["dispatched"], 1)
        self.assertEqual(gap["counts"]["enqueued"], 0)
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_fifo_stage_names_and_legacy_output(self):
        calls = frames([])
        for version in (1, 2, 3):
            stats = s.summarize(ring([(1010, 1)], version=version), 0, 1000, 1100, calls, 0, 500)
            self.assertNotIn("fifo_us", stats)
        data = ring([(1000 + i, i) for i in range(1, 23)], version=4)
        stats = s.summarize(data, 0, 1000, 1100, calls, 0, 500)
        self.assertEqual(tuple(stats["counts"]), s.SCHEMAS[3] + (
            "kick", "notify", "empty", "resume", "execute", "executed", "other", "dispatched"))
        self.assertEqual(stats["fifo_us"], [[i * 1000, i, 0]
                                           for i in (10, 11, 12, 15, 16, 17, 18, 19, 20, 21, 22)])
        empty = s.summarize(ring([(1010, 1)], version=4), 0, 1000, 1100, calls, 0, 500)
        self.assertEqual(empty["fifo_us"], [])

    def test_invalid_fifo_records_even_outside_window(self):
        calls = frames([])
        bad = [(0, 10, 0), (999, 0, 0), (1200, 23, 0), (1100, 10, 64), (999, 22, 255)]
        bad.extend((1100, stage, 1) for stage in (*range(1, 10), 13, 14))
        for row in bad:
            with self.subTest(row=row), self.assertRaises(ValueError):
                s.summarize(ring([row], version=4), 0, 1000, 1100, calls, 0, 500)
        first = s.CAPACITY
        for stamp in (0, (1 << 16) | 15, ((first + 1) << 8) | 15, ((first + 2) << 16) | 15):
            data = ring([(1000, 15)], first, 4)
            s.RECORD.pack_into(data, s.HEADER.size, 1000, stamp)
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                s.summarize(data, first, 1000, 1100, calls, 0, 500)

    def test_no_redraw_or_encode_is_inferred_from_other_markers(self):
        calls = frames([(1030, 1031, 0, 1)])
        for events in ([(1020, 5)], [(1020, 6), (1021, 7)], [(1020, 13)]):
            out = s.summarize(ring(events, version=3), 0, 1000, 1100, calls, 0, 500)
            self.assertEqual(out["stages_us"]["redraw"], [])
            self.assertEqual(out["counts"]["redraw"], 0)
            self.assertEqual(out["counts"]["first_encode"], int((1020, 13) in events))

    def test_invalid_stamp_or_stage_even_beyond_end(self):
        for stamp in (0, 256, 266, 513):
            data = ring([(1250, 1)])
            s.RECORD.pack_into(data, s.HEADER.size, 1250, stamp)
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                s.summarize(data, 0, 1000, 1100, frames([]), 0, 500)

    def test_reject_overwrite_or_malformed_metadata(self):
        for buf, initial in [(ring(first=s.CAPACITY + 1), 0), (ring(), 1),
                             (ring(), -1), (b"", 0), (bytearray(s.SIZE), 0)]:
            with self.assertRaises(ValueError):
                s.summarize(buf, initial, 0, 100, frames([]), 0, 500)
        data = ring()
        s.HEADER.pack_into(data, 0, 10000000, 1, s.CAPACITY, 0)
        with self.assertRaises(ValueError):
            s.summarize(data, 0, 0, 100, frames([]), 0, 500)
        with self.assertRaises(ValueError):
            s.summarize(ring(), 0, 0, 100, frames([(10, 11, -4, 1)]), 0, 500)

    def test_records_appended_during_copy_are_outside_frozen_range(self):
        first = s.CAPACITY - 1
        buf = ring([(1010, 17, 4), (1030, 15, 4)], first, 4)
        extra = ring([(1010, 17, 4), (1030, 15, 4), (1032, 16, 4)], first, 4)
        def append(offset, size):
            result = bytes(buf[offset:offset+size])
            if offset:
                buf[:] = extra
            return result
        data = s.frozen_read(0, first, append)
        self.assertEqual(s.header(data), (1000, first + 2))
        self.assertEqual(s.header(buf), (1000, first + 3))
        out = s.summarize(data, first, 1000, 1100, frames([]), 0, 500)
        self.assertEqual(out["fifo_us"], [[10000, 17, 4], [30000, 15, 4]])

    def test_cursor_read_and_torn_or_overwritten_records(self):
        buf = ring([(1001, 15, 1)], version=4)
        cursor = s.frozen_read(0, None, lambda offset, size: buf[offset:offset+size])
        self.assertEqual(s.header(cursor), (1000, 1))
        with self.assertRaises(ValueError):
            s.summarize(cursor, 0, 1000, 1100, frames([]), 0, 500)
        def torn(offset, size):
            if offset:
                buf[offset] ^= 1
            return bytes(buf[offset:offset+size])
        with self.assertRaisesRegex(RuntimeError, "Unstable stage records"):
            s.frozen_read(0, 0, torn)
        def overrun(offset, size):
            if offset:
                s.HEADER.pack_into(buf, 0, 1000, 4, s.CAPACITY, s.CAPACITY + 2)
            return bytes(buf[offset:offset+size])
        with self.assertRaisesRegex(ValueError, "Overwritten"):
            s.frozen_read(0, 0, overrun)

    def test_read_only_snapshot_and_cleanup(self):
        buf = ring([(22, 3)])
        view = c.addressof(c.c_char.from_buffer(buf))
        with patch.object(c, "WinDLL", create=True) as dll:
            kernel = dll.return_value
            kernel.OpenFileMappingW.return_value = 42
            kernel.MapViewOfFile.return_value = view
            self.assertEqual(s.snapshot(123, 0), buf)
            kernel.OpenFileMappingW.assert_called_once_with(4, 0, r"Local\VPhoneLiteStages-123")
            kernel.MapViewOfFile.assert_called_once_with(42, 4, 0, 0, s.SIZE)
            kernel.UnmapViewOfFile.assert_called_once_with(view)
            kernel.CloseHandle.assert_called_once_with(42)


if __name__ == "__main__":
    unittest.main()
