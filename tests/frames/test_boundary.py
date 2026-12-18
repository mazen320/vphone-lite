import random
import unittest
from unittest.mock import patch

import boundary as b


class Clock:
    def __init__(self):
        self.t = 300.0
        self.events = []

    def sleep(self, dt):
        self.t += dt

    def touch(self, x, y, down=None):
        self.events.append((x, y, down))

    def run(self, slot, **kwargs):
        return b.motion(self, slot, now=lambda: self.t, sleep=self.sleep, **kwargs)


class Boundary(unittest.TestCase):
    def test_delayed_short_sweep(self):
        times = []
        q = Clock()
        touch = q.touch
        def record(*args):
            times.append(q.t)
            touch(*args)
        q.touch = record
        result = q.run(51, leg=.34, delay=.16)
        self.assertAlmostEqual(times[1] - times[0], .16)
        self.assertEqual(result["peak_us"], 840000)
        self.assertEqual(result["target_us"], 840000)
        self.assertEqual(result["sent"], 84)
        short = Clock()
        short.run(51, leg=.34)
        self.assertEqual(q.events, short.events)
        self.assertEqual(len(list(b.order(4, b.DELAYS))), 24)

    def test_controlled_distance(self):
        for slot in b.DISTANCES:
            q = Clock()
            leg = slot / 150
            result = q.run(slot, leg=leg)
            self.assertAlmostEqual(min(y for _, y, _ in q.events[:slot+1]), .75 - leg, delta=.007)
            self.assertAlmostEqual(result["peak_y"], .75)
            self.assertEqual(result["peak_us"], result["target_us"])
            self.assertEqual(result["skipped"], 0)
            self.assertEqual(result["sent"], slot + 33)
            self.assertEqual(q.events[-1][2], False)

    def test_constant_first_leg(self):
        for slot, endpoint in zip(b.TURNS, [.67, .75, .83]):
            q = Clock()
            result = q.run(slot)
            self.assertEqual(result["peak_y"], endpoint)
            self.assertEqual(result["sent"], 108)
            self.assertAlmostEqual(b.height(.5, slot / 75), .25)
            self.assertAlmostEqual(b.height(.6, slot / 75), .35)
            self.assertEqual(q.events[0], (.5, .75, True))

    def test_hold_and_release_on_error(self):
        q = Clock()
        def sample():
            self.assertAlmostEqual(q.t, 301.43)
            self.assertAlmostEqual(q.events[-1][1], .83)
            raise OSError("capture unavailable")
        with self.assertRaises(OSError):
            q.run(81, sample=sample)
        self.assertEqual(q.events[-1][2], False)

    def test_late_wakeup(self):
        q = Clock()
        q.sleep = lambda dt: setattr(q, "t", q.t + dt + .025)
        result = q.run(75)
        self.assertGreater(result["skipped"], 0)
        self.assertEqual(result["sent"] + result["skipped"], 108)

    def test_balanced_pairs(self):
        rows = list(b.order(4))
        for i in (0, 12):
            pair = [(pos, slot) for _, pos, slot in rows[i:i+12]]
            self.assertEqual(pair[:6], list(reversed(pair[6:])))
            self.assertEqual(len(set(pair[:6])), 6)

    def test_interval_endpoints(self):
        self.assertEqual(b.crossing([2, 4, 9], 4), (4, 5))
        for t in (1, 9, 10):
            with self.assertRaises(ValueError):
                b.crossing([2, 4, 9], t)

    def test_release_measurements_skip_optional_stages(self):
        calls = [(1000 + t, 1000 + t + 1, 0) for t in [810000, 920000, 940000, 1020000, 1100000]]
        with (patch.object(b.presents, "header", return_value=(1000000, 1)),
              patch.object(b.presents, "snapshot", return_value=None),
              patch.object(b.presents, "ticks", side_effect=[1000, 2000000]),
              patch.object(b.presents, "checked_calls", return_value=(1000000, 2, calls)),
              patch.object(b.stages, "snapshot", side_effect=AssertionError),
              patch.object(b, "motion", return_value={"peak_us": 920000})):
            result = b.timing(None, 1, 69, .5, False)
        self.assertEqual(result["queue_peak_gap_us"], 20000)
        self.assertEqual(result["queue_nominal_gap_us"], 80000)
        self.assertEqual(result["queue_worst_us"], 110000)
        self.assertNotIn("encode_count", result)

    def test_detects_signed_shift(self):
        rng = random.Random(0)
        cols = 70
        data = tuple(rng.randbytes(cols * 100) for _ in range(3))
        reference = b.Pattern((cols * 8, 800, data))
        for rows in (-12, -3, 0, 7, 14):
            offset = rows * cols
            frame = tuple(ch[-offset:] + ch[:-offset] for ch in data)
            result = b.shift(reference, (cols * 8, 800, frame))
            self.assertEqual(result, {"shift_px": rows * 8, "match": 1.0})
        with self.assertRaises(ValueError):
            b.shift(reference, (200, 200, data))


if __name__ == "__main__":
    unittest.main()
