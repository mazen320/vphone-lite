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
    for i, (tick, stage) in enumerate(rows, first):
        offset = s.HEADER.size + i % s.CAPACITY * s.RECORD.size
        s.RECORD.pack_into(buf, offset, tick, ((i + 1) << 8) | stage)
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
        for version, stage in ((2, 0), (2, 13), (1, 10), (3, 15), (4, 1)):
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

    def test_read_only_snapshot_and_cleanup(self):
        buf = ring([(22, 3)])
        view = c.addressof(c.c_char.from_buffer(buf))
        with patch.object(c, "WinDLL", create=True) as dll:
            kernel = dll.return_value
            kernel.OpenFileMappingW.return_value = 42
            kernel.MapViewOfFile.return_value = view
            self.assertEqual(s.snapshot(123), buf)
            kernel.OpenFileMappingW.assert_called_once_with(4, 0, r"Local\VPhoneLiteStages-123")
            kernel.MapViewOfFile.assert_called_once_with(42, 4, 0, 0, s.SIZE)
            kernel.UnmapViewOfFile.assert_called_once_with(view)
            kernel.CloseHandle.assert_called_once_with(42)


if __name__ == "__main__":
    unittest.main()
