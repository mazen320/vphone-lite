import unittest

import stores
from stores import stages
from test_fifo import sample


def session():
    data = sample()
    data["trace"]["stores_us"] = [
        [500, 4, 1], [600, 5, 1],  # an operation already in flight
        [779998, 2, 0], [779999, 3, 0],
        [781000, 1, 1], [781200, 2, 1], [781300, 3, 1],
        [840000, 4, 0], [840001, 5, 0],
        [849990, 4, 1], [850004, 5, 1], [861000, 2, 0]]
    return data


class Stores(unittest.TestCase):
    def test_clipped_wait_and_distinct_cpus(self):
        row = stores.summarize(session())
        self.assertEqual(row["max_wait_us"], 68690)
        self.assertEqual(row["sum_wait_us"], 128690)
        self.assertEqual(row["no_attempt_us"], 78800)
        self.assertEqual(row["first_attempt_us"], 1000)
        self.assertEqual(row["recompiles"], 1)
        self.assertEqual(row["stores"], 2)
        self.assertEqual(row["display_attempt_us"], 1200)
        self.assertEqual(row["display_prepare_us"], 100)
        self.assertEqual(row["display_wait_us"], 68690)
        self.assertEqual(row["display_dispatch_us"], 10)
        self.assertEqual(set(row), set(stores.FIELDS))

    def test_no_writes_in_window_but_valid_trace(self):
        data = session()
        data["trace"]["stores_us"] = [[100, 2, 0], [101, 3, 0], [101, 4, 0], [103, 5, 0]]
        row = stores.summarize(data)
        self.assertEqual(row["max_wait_us"], 0)
        self.assertEqual(row["stores"], 0)
        self.assertEqual(row["no_attempt_us"], 80000)
        self.assertNotIn("display_attempt_us", row)
        self.assertNotIn("first_attempt_us", row)
        data["trace"]["stores_us"] = []
        with self.assertRaises(ValueError):
            stores.summarize(data)

    def test_ambiguous_at_same_microsecond(self):
        data = session()
        data["trace"]["stores_us"][8][0] = 849990
        data["trace"]["stores_us"][9][0] = 849990
        data["trace"]["fifo_us"][3][0] = 849990
        row = stores.summarize(data)
        self.assertNotIn("display_wait_us", row)
        self.assertEqual(row["max_wait_us"], 68690)

    def test_reject_bad_records_and_incomplete_wait(self):
        for index, event in [(5, [781200, 6, 1]), (5, [781200, 2, 256]),
                             (6, [781000, 3, 1]), (5, [781200, 4, 1])]:
            data = session()
            data["trace"]["stores_us"][index] = event
            with self.assertRaises(ValueError):
                stores.summarize(data)
        data = session()
        data["trace"]["stores_us"] = [[790000, 2, 0], [790001, 3, 0]]
        with self.assertRaises(ValueError):
            stores.summarize(data)

    def test_ring_wrap_order_and_clock(self):
        n = stages.CAPACITY
        buf = bytearray(stages.SIZE)
        stages.HEADER.pack_into(buf, 0, 10000000, 1, n, n+2)
        for i, tick, code in [(n-1, 110, 2), (n, 120, 3), (n+1, 115, 1)]:
            cpu = 7 if code == 1 else 3
            stages.RECORD.pack_into(buf, stages.HEADER.size + i % n * stages.RECORD.size,
                                    tick, ((i+1) << 16) | (cpu << 8) | code)
        self.assertEqual(stores.decode(buf, n-1, 10000000, 100, 125),
                         [[1, 2, 3], [2, 1, 7], [2, 3, 3]])
        for first, freq in [(1, 10000000), (n-1, 1001), (n-2, 10000000)]:
            with self.assertRaises(ValueError):
                stores.decode(buf, first, freq, 100, 125)


if __name__ == "__main__":
    unittest.main()
