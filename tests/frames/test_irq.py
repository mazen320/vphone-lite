import unittest

import irq
from irq import stages
from test_stores import session


class Interrupts(unittest.TestCase):
    def capture(self, events, freq=10000000):
        buf = bytearray(stages.SIZE)
        n = stages.CAPACITY
        first = n - 1
        stages.HEADER.pack_into(buf, 0, freq, 1, n, first + len(events))
        for i, (tick, kind, cpu) in enumerate(events, first):
            offset = stages.HEADER.size + i % n * stages.RECORD.size
            stages.RECORD.pack_into(buf, offset, tick & ((1 << 64)-1),
                                    ((i+1) << 16) | (cpu << 8) | kind)
        return buf

    def decode(self, events):
        return irq.decode(self.capture(events), stages.CAPACITY-1, 10000000, 100, 140)

    def test_deadline_is_signed_and_shares_the_callback_clock(self):
        out = self.decode([(110, 8, 0), (-101, 9, 0), (104, 1, 2), (110, 3, 0),
                           (120, 8, 1), (1001, 9, 1), (140, 1, 0)])
        self.assertEqual(out, [[0, 1, 2, None], [1, 8, 0, -101], [1, 3, 0, None],
                               [2, 8, 1, 1001]])

    def test_reject_unpaired_callback_and_corrupt_stamps(self):
        for data in [[(101, 8, 1)], [(101, 8, 1), (1, 9, 2)], [(110, 9, 1)],
                     [(101, 1, 255)], [(101, 10, 1)], [(101, 8, 2), (110, 1, 2)]]:
            with self.assertRaises(ValueError):
                self.decode(data)
        with self.assertRaises(ValueError):
            irq.decode(self.capture([(110, 1, 2)]), stages.CAPACITY-2, 10000000, 100, 140)
        with self.assertRaises(ValueError):
            irq.decode(self.capture([]), 0, 10, 100, 140)

    def test_timer_level_vs_graphics_pulse(self):
        events = [[10, 1, 0, None], [14, 1, 1, None], [16, 2, 1, None],
                  [20, 3, 0, None], [22, 7, 255, None], [24, 4, 255, None],
                  [25, 5, 255, None], [70, 6, 0, None], [75, 8, 0, 5200]]
        row = irq.stats(events, 10, 80)
        self.assertEqual(row["ppi_edges"], 2)
        self.assertEqual(row["ppi_matched"], 1)
        self.assertEqual(row["ppi_max_us"], 10)
        self.assertEqual(row["spi_max_us"], 46)
        self.assertEqual(row["dispatch_max_us"], 2)
        self.assertEqual(row["late_max_ns"], 5200)
        self.assertEqual(row["callbacks"], 1)

    def test_coalescing_and_boundary_censoring(self):
        events = [[1, 1, 4, None], [2, 1, 2, None], [4, 3, 4, None],
                  [7, 4, 255, None], [8, 4, 255, None], [10, 6, 7, None],
                  [20, 3, 2, None], [21, 1, 4, None]]
        row = irq.stats(events, 2, 21)
        self.assertEqual((row["ppi_edges"], row["ppi_matched"], row["ppi_max_us"]), (1, 1, 18))
        self.assertEqual((row["spi_edges"], row["spi_matched"]), (2, 0))
        self.assertIsNone(row["spi_max_us"])
        self.assertIsNone(row["late_max_ns"])
        self.assertEqual(row["ppi_acks"], 2)
        self.assertEqual(irq.stats(events, 3, 19)["ppi_overlap_us"], 16)

    def test_overlapping_dispatches_remain_ambiguous_until_drained(self):
        # Three distinct callbacks interleave with three scheduled pulses.
        events = [[t, k, 255, None] for t, k in
                  [(1, 7), (3, 7), (6, 4), (9, 7), (12, 4), (17, 4),
                   (20, 7), (22, 4)]]
        row = irq.stats(events, 0, 30)
        self.assertEqual(row["dispatch_edges"], 4)
        self.assertEqual(row["dispatch_matched"], 1)
        self.assertEqual(row["dispatch_max_us"], 2)
        self.assertEqual(row["dispatch_overlap_us"], 16)
        clipped = irq.stats(events, 7, 16)
        self.assertEqual(clipped["dispatch_matched"], 0)
        self.assertEqual(clipped["dispatch_overlap_us"], 9)

    def test_export_limits_to_numeric_fields_and_fixed_windows(self):
        data = session()
        data["trace"]["irq_us"] = [[780001, 8, 0, 1], [780003, 1, 0, None],
                                   [780004, 3, 0, None], [780010, 4, 255, None],
                                   [780015, 6, 4, None]]
        data["trial"]["name"] = "unrelated"
        rows = list(irq.summarize(data))
        self.assertEqual([r["window"] for r in rows], ["gap", "quiet", "control", "return"])
        self.assertEqual([r["duration_us"] for r in rows], [80000, 78800, 120000, 120000])
        self.assertEqual([r["callbacks"] for r in rows], [1, 0, 0, 1])
        self.assertTrue(all(set(r) == set(irq.FIELDS) for r in rows))
        data["trace"]["irq_us"][1][0] = 1
        with self.assertRaises(ValueError):
            list(irq.summarize(data))


if __name__ == "__main__":
    unittest.main()
