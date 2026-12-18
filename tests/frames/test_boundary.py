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
    def test_verify_wake_after_lock_screen(self):
        calls = []
        def rpc(method, params):
            calls.append(method)
            return dict(locked=False, screen_off=False, was_locked=len(calls) == 1,
                        was_screen_off=len(calls) == 1)
        with patch.object(b.time, "sleep") as sleep:
            b.wake(rpc)
        self.assertEqual(calls, ["screen.unlock"] * 2)
        sleep.assert_called_once_with(4)

    def test_recheck_display_after_settling_even_if_initially_awake(self):
        from unittest.mock import Mock, call
        ready = dict(locked=False, screen_off=False)
        rpc = Mock(side_effect=[ready, dict(ready, was_screen_off=True), ready])
        with patch.object(b.time, "sleep") as sleep:
            b.wake(rpc)
        self.assertEqual(rpc.call_args_list, [call("screen.unlock", {})] * 3)
        self.assertEqual(sleep.call_args_list, [call(2), call(4)])

    def test_do_not_proceed_on_unconfirmed_wake(self):
        for status in ({}, dict(locked=True, screen_off=False), dict(locked=False, screen_off=True),
                       dict(locked=False, screen_off=False, was_locked=True)):
            with patch.object(b.time, "sleep"), self.assertRaises(RuntimeError):
                b.wake(lambda *_: status)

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

    def test_same_path_at_different_return_speeds(self):
        traces = []
        for slot, rate in zip(b.SPEEDS, (2, 1, .5)):
            q = Clock()
            row = q.run(slot, leg=.48, speed=True)
            self.assertEqual(row["sent"], slot + 33)
            self.assertEqual(row["skipped"], 0)
            self.assertEqual(row["peak_us"], row["target_us"])
            self.assertEqual(row["peak_y"], .75)
            self.assertEqual(row["return_screens_per_s"], rate)
            ys = [y for x, y, _ in q.events[1:-1]]
            self.assertAlmostEqual(min(ys), .27)
            self.assertAlmostEqual(ys[36], .27)
            self.assertAlmostEqual(ys[slot], .75)
            self.assertAlmostEqual(ys[slot-1], .75 - rate / 75)
            self.assertAlmostEqual(ys[slot+1], .75 - 1 / 75)
            traces.append(ys[:37] + ys[slot:])
        for trace in traces[1:]:
            for a, c in zip(traces[0], trace, strict=True):
                self.assertAlmostEqual(a, c)

    def test_fifo_capture_uses_custom_turn_times(self):
        stamps = [700000, 746000, 820000, 880000]
        report = dict(version=4, queue_us=stamps, stages_us=dict(first_encode=stamps),
                      fifo_us=[[819000, 10, 4]], gaps=[dict(at_turn=False)])
        with (patch.object(b.presents, "header", return_value=(1000000, 1)),
              patch.object(b.presents, "snapshot", return_value=None),
              patch.object(b.presents, "ticks", side_effect=[1000, 2000000]*2),
              patch.object(b.stages, "header", return_value=(1000000, 1)),
              patch.object(b.stages, "snapshot", return_value=None),
              patch.object(b.stages, "summarize", return_value=report),
              patch.object(b, "motion", return_value={"peak_us": 840000, "sent": 2})):
            data = {}
            result = b.timing(None, 1, 51, .34, True, .16, capture=data)
            self.assertEqual(result["queue_nominal_gap_us"], 60000)
            self.assertEqual(result["queue_worst_us"], 74000)
            self.assertNotIn("gaps", data)
            self.assertEqual(data["fifo_us"], report["fifo_us"])
            report["version"] = 3
            with self.assertRaisesRegex(ValueError, "version 4"):
                b.timing(None, 1, 51, .34, True, .16, capture={})

    def test_completed_wakes_follow_the_observed_gap(self):
        # QPC runs at 10 MHz, relative input windows are in microseconds.
        start = 12000000
        def event(cpu, at_us):
            end = start + at_us * 10
            return cpu, end - 1200, end - 1000, end
        records = [event(0, 600000), event(1, 720000), event(0, 809999), event(1, 810000)]
        row = b.wake_windows(records, start, 10000000, 2, 800000, 700000, 110000)
        self.assertEqual(row["prior_wake_waits"], 1)
        self.assertEqual(row["return_wake_waits"], 3)
        self.assertEqual(row["worst_wake_waits"], 2)
        self.assertEqual(row["worst_wake_busiest_us"], 100)
        self.assertEqual(row["worst_wake_total_us"], 200)
        self.assertEqual(row["return_wake_busiest_us"], 200)

    def test_translation_windows_use_complete_reads_and_separate_sep(self):
        begin = 250
        # A read touching an endpoint (720 ms or 780 ms) is not wholly outside.
        def sample(t, i):
            counters = ((i, 10*i, i, 80*i, i*30, 0, 0), (0, 0, i, 30*i, 0, 0, i),
                        (i, 70*i, i, 99999*i, 0, 0, 0))
            return begin + 1000*t, begin + 1000*t + 100, counters

        points = [sample(t, i) for i, t in enumerate((599, 600, 719, 720, 730, 780, 781, 841))]
        row = b.translation_windows(points, begin, 1000000, 800000, 720000, 60000)
        self.assertEqual(row["prior_read_start_us"], 599000)
        self.assertEqual(row["prior_read_end_us"], 730100)
        self.assertEqual(row["return_read_start_us"], 719000)
        self.assertEqual(row["return_read_end_us"], 841100)
        self.assertEqual(row["worst_read_start_us"], 719000)
        self.assertEqual(row["worst_read_end_us"], 781100)
        self.assertEqual(row["worst_barriers"], 8)
        self.assertEqual(row["worst_barrier_ms"], .44)
        self.assertEqual(row["worst_busiest_barrier_ms"], .32)
        self.assertEqual(row["worst_empty_polls"], 120)
        self.assertEqual(row["worst_fallbacks"], 4)
        self.assertEqual(row["worst_translation_ms"], .04)
        self.assertEqual(row["worst_sep_translation_ms"], .28)
        self.assertEqual(row["max_snapshot_us"], 100)
        for bad in (points[1:], points[:-1], points[::-1], []):
            with self.assertRaises(ValueError):
                b.translation_windows(bad, begin, 1000000, 800000, 720000, 60000)
        with self.assertRaises(ValueError):
            b.translation_windows(points, begin, 1000000, 800000, 780000, 65000)

    def test_translation_samples_only_moves_and_preserves_release(self):
        from unittest.mock import Mock, call
        probe = Mock(threads=(1, 2, 3), translator=42)
        q = Mock()
        with patch.object(b.translation, "snapshot", return_value=((0, 0, 1),) * 3):
            moves = b.TranslationMoves(q, probe)
        with (patch.object(b.presents, "ticks", side_effect=(500, 600)),
              patch.object(b.translation, "snapshot", return_value=(123,)) as read):
            moves.touch(.5, .7, True)
            self.assertIs(moves.touch(.5, .5), q.touch.return_value)
            moves.touch(.5, .5, False)
        self.assertEqual(q.touch.call_args_list, [call(.5, .7, True), call(.5, .5), call(.5, .5, False)])
        read.assert_called_once_with(42, 3)
        self.assertEqual(moves.samples, [(500, 600, (123,))])

    def test_translation_probe_rejects_absent_application_counters(self):
        from unittest.mock import Mock
        probe = Mock(threads=(1, 2, 3), translator=42)
        with (patch.object(b.translation, "snapshot", return_value=((0, 0, 0), (0, 0, 0), (0, 0, 1))),
              self.assertRaisesRegex(ValueError, "No TLB barriers")):
            b.TranslationMoves(Mock(), probe)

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
        self.assertNotIn("reference_us", result)

    def test_execution_samples_bracket_the_actual_worst_interval(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        profile = Mock()
        profile.during_trial.return_value = nullcontext()
        profile.windows.return_value = {"gap_peak_translated": 5}
        calls = [(1000 + t, 1001 + t, 0) for t in (670000, 760000, 815000, 860000, 900000)]
        with (patch.object(b.presents, "header", return_value=(1000000, 1)),
              patch.object(b.presents, "snapshot", return_value=None),
              patch.object(b.presents, "ticks", side_effect=[1000, 1300000]),
              patch.object(b.presents, "checked_calls", return_value=(1000000, 2, calls)),
              patch.object(b, "motion", return_value={"peak_us": 838000})):
            result = b.timing(None, 1, 51, .34, False, .16, execution=profile)
        profile.during_trial.assert_called_once_with()
        profile.windows.assert_called_once_with(1000, 1000000, 840000, 670000, 90000)
        self.assertEqual(result["gap_peak_translated"], 5)

    def test_fixed_activity_windows(self):
        begin, reference = 12345000, 840000
        moves = object.__new__(b.activity.Moves)
        moves.frequency = 10_000_000
        moves.samples = []
        for dt in (-210000, -200000, -160000, -120000, -81000, -80000, -40000, 0, 39900, 40000):
            t = reference + dt
            a = begin + t * 10
            ack = 50 if dt < -80000 else 80
            counts = [t, 2*t + max(0, dt + 80000)]
            moves.samples.append((a, a + ack*10, a + 1000, counts))
        row = b.window_activity(moves, begin, reference)
        self.assertEqual(row["app_threads"], 2)
        self.assertEqual(row["control_pairs"], 3)
        self.assertEqual(row["control_covered_us"], 119000)
        self.assertEqual(row["control_cycles_per_us"], 3)
        self.assertEqual(row["control_median_ack_us"], 50)
        self.assertEqual(row["reference_pairs"], 3)
        self.assertEqual(row["reference_covered_us"], 119900)
        self.assertEqual(row["reference_cycles_per_us"], 4)
        self.assertEqual(row["reference_max_thread_cycles_per_us"], 3)
        self.assertEqual(row["reference_p95_ack_us"], 80)
        moves.samples = moves.samples[:6]
        sparse = b.window_activity(moves, begin, reference)
        self.assertEqual(sparse.keys(), row.keys())
        self.assertEqual(sparse["reference_pairs"], 0)
        self.assertEqual(sparse["reference_covered_us"], 0)
        self.assertIsNone(sparse["reference_cycles_per_us"])
        self.assertIsNone(sparse["reference_p95_ack_us"])

    def test_activity_uses_nominal_return_even_for_an_early_turn(self):
        calls = [(1000 + t, 1010 + t, 0) for t in (810000, 940000, 1020000, 1100000)]
        with (patch.object(b.presents, "header", return_value=(1000000, 1)),
              patch.object(b.presents, "snapshot", return_value=None),
              patch.object(b.presents, "ticks", side_effect=[1000, 2000000]),
              patch.object(b.presents, "checked_calls", return_value=(1000000, 2, calls)),
              patch.object(b.activity, "Moves") as wrapper,
              patch.object(b, "motion", return_value={"peak_us": 920000, "sent": 2}) as motion):
            moves = wrapper.return_value
            moves.frequency = 1000000
            moves.samples = [1, 2]
            moves.report.return_value = dict(threads=3, inside=dict(pairs=0), outside=dict(pairs=0))
            result = b.timing(None, 1, 69, .5, False, probe=object())
            motion.assert_called_once_with(moves, 69, leg=.5, delay=0, speed=False)
            self.assertEqual(result["reference_us"], 1000000)
            self.assertEqual(result["reference_pairs"], 0)
            moves.frequency = 100
            with self.assertRaisesRegex(ValueError, "clock"):
                b.timing(None, 1, 69, .5, False, probe=object())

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
