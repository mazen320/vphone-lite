"""Synthetic activity boundaries and Windows thread counters. No guest required."""
import os
import unittest
from unittest.mock import Mock, call

import activity


def samples():
    return [(i*10000, i*10000 + 200, i*10000 + 240, [i*2000, i*3000]) for i in range(13)]


def trace():
    return dict(queue_us=[0, 30000, 90000, 100000, 125000], gaps=[dict(start_us=30000)])


class Activity(unittest.TestCase):
    def test_crossings_excluded_and_rates_weighted_by_time(self):
        s = samples()
        inside = activity.summarize(s, trace())
        self.assertEqual(inside["inside"]["pairs"], 5)
        self.assertEqual(inside["outside"]["pairs"], 5)
        self.assertEqual(inside["excluded_pairs"], 2)
        self.assertEqual(inside["inside"]["cycles_per_us"], 0.5)
        self.assertEqual(inside["inside"]["max_thread_cycles_per_us"], 0.3)
        self.assertEqual(inside["inside"]["median_ack_us"], 200)
        self.assertEqual(inside["longest_read_us"], 40)
        s[4] = (40000, 44400, 44500, s[4][3])
        result = activity.summarize(s, trace())
        self.assertEqual(result["inside"]["cycles_per_us"], 0.5)
        self.assertEqual(result["inside"]["p95_ack_us"], 4400)

    def test_no_gaps_no_inferred_cpu_use(self):
        out = activity.summarize(samples(), dict(trace(), gaps=[]))
        self.assertEqual(out["inside"], dict(pairs=0))
        self.assertEqual(out["outside"]["pairs"], 12)

    def test_fail_closed_on_nonmonotonic_counters_or_unknown_gap(self):
        s = samples()
        s[2][-1][0] = 1
        with self.assertRaises(ValueError):
            activity.summarize(s, trace())
        with self.assertRaises(ValueError):
            activity.summarize(samples(), dict(trace(), gaps=[dict(start_us=234)]))

    @unittest.skipUnless(os.name == "nt", "Windows counters")
    def test_self_thread_reads_and_button_passthrough(self):
        import ctypes as c
        api = c.WinDLL("kernel32")
        api.GetCurrentThread.restype = c.c_void_p
        probe = Mock(threads=[api.GetCurrentThread(), None], api=api, frequency=10000000)
        q = Mock()
        m = activity.Moves(q, probe)
        m.touch(.5, .75, True)
        m.touch(.5, .6)
        m.touch(.5, .4)
        m.touch(.5, .4, False)
        self.assertEqual(q.touch.call_args_list, [
            call(.5, .75, True), call(.5, .6), call(.5, .4), call(.5, .4, False)])
        self.assertEqual(len(m.samples), 2)
        self.assertEqual(len(m.samples[0][-1]), 1)
        self.assertGreaterEqual(m.samples[1][-1][0], m.samples[0][-1][0])


if __name__ == "__main__":
    unittest.main()
