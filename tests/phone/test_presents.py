import unittest

import presents as p


def ring(rows, first=0):
    buf = bytearray(p.SIZE)
    p.HEADER.pack_into(buf, 0, 1000, 1, p.CAPACITY, first + len(rows))
    for n, row in enumerate(rows, first):
        p.RECORD.pack_into(buf, p.HEADER.size + n % p.CAPACITY * p.RECORD.size, *row)
    return buf


class FrameTimings(unittest.TestCase):
    def test_percentiles_and_gap_at_turn(self):
        # 10 ms, 50 ms and 10 ms. The long interval spends 2 ms inside the API.
        rows = [(460, 461, 0, 1), (470, 472, 0, 1), (520, 521, p.SUBOPTIMAL, 1), (530, 531, 0, 1)]
        first = p.CAPACITY - 2
        stats = p.summarize(ring(rows, first), first, 0, 555, True)
        self.assertEqual(stats["calls"], 4)
        self.assertEqual(stats["suboptimal"], 1)
        self.assertEqual(stats["interval_ms"], dict(p50=10, p95=50, p99=50, max=50))
        self.assertEqual(stats["in_present_ms"]["max"], 2)
        self.assertEqual(stats["long_inside_ms"], 2)
        self.assertEqual(stats["long_outside_ms"], 48)
        self.assertEqual(stats["long_at_turn"], 1)
        self.assertEqual(stats["at_least_50ms"], 1)
        self.assertEqual(stats["first_ms"], 460)
        self.assertEqual(stats["tail_ms"], 25)
        self.assertEqual(stats["gaps_ms"], [[470, 50]])
        other = p.summarize(ring(rows, first), first, 0, 555, True, 750)
        self.assertEqual(other["long_at_turn"], 0)

    def test_drop_idle_and_post_release(self):
        rows = [(10, 11, 0, 1), (1100, 1101, 0, 1), (1109, 1110, 0, 1),
                (1250, 1301, 0, 1), (1390, 1391, 0, 1)]
        stats = p.summarize(ring(rows), 0, 1000, 1300, False)
        self.assertEqual(stats["interval_ms"]["max"], 9)
        self.assertEqual(stats["at_least_50ms"], 0)
        self.assertNotIn("long_at_turn", stats)

    def test_invalid_or_overlapping_presents(self):
        for second in [(20, 21, -4, 1), (20, 21, 0, 2), (13, 15, 0, 1), (20, 19, 0, 1)]:
            with self.subTest(second=second), self.assertRaises(ValueError):
                p.summarize(ring([(10, 14, 0, 1), second]), 0, 0, 32, True)

    def test_stale_or_overrun(self):
        for data in (ring([], p.CAPACITY), ring([]), bytearray(p.SIZE)):
            with self.assertRaises(ValueError):
                p.summarize(data, 0, 0, 15, True)

    def test_switching_swapchains_fails_the_drag(self):
        data = ring([(100, 101, 0, 5), (120, 121, 0, 6)])
        p.HEADER.pack_into(data, 0, 1000, 2, p.CAPACITY, 2)
        with self.assertRaises(ValueError):
            p.summarize(data, 0, 0, 140, True)
        p.RECORD.pack_into(data, p.HEADER.size, 100, 101, 0, 6)
        self.assertEqual(p.summarize(data, 0, 0, 140, True)["calls"], 2)

    def test_nearest_rank(self):
        t = 0
        rows = [(t, t, 0, 1)]
        for i in range(1, 101):
            t += i
            rows.append((t, t, 0, 1))
        stats = p.summarize(ring(rows), 0, 0, t + 1, False)
        self.assertEqual(stats["interval_ms"], dict(p50=50, p95=95, p99=99, max=100))
        self.assertEqual(stats["at_least_50ms"], 51)


if __name__ == "__main__":
    unittest.main()
