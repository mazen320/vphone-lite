import unittest
from unittest.mock import patch

import tap


def frame(top=30):
    # Synthetic high-contrast list icons, bottom of each item has another color.
    pixels = bytearray([250] * (109 * 234))
    for row in range(5):
        for y in range(top + row * 25, top + row * 25 + 15):
            for x in range(8, 98, 5):
                pixels[109*y + x] = 40 + row * 35
    return 866, 1865, (pixels,) * 3


class TapTest(unittest.TestCase):
    def test_settings_can_settle_without_a_second_launch_or_touch(self):
        from unittest.mock import Mock, call
        rpc = Mock(return_value={"frontmost_verified": True})
        q = Mock()
        samples = iter([frame(30), frame(65), frame(65)])
        with patch.object(tap.time, "sleep") as sleep, patch.object(tap.measure, "position_list") as position:
            content, target = tap.calibrate(rpc, q, lambda: next(samples))
        rpc.assert_called_once_with("apps.launch", tap.SETTINGS)
        position.assert_called_once_with(q, "top")
        self.assertEqual(sleep.call_args_list, [call(7), call(1), call(1)])
        self.assertEqual(content.score(frame(65)), 1)
        self.assertIs(target.content, content)

    def test_unstable_settings_never_becomes_a_reference(self):
        from unittest.mock import Mock
        rpc = Mock(return_value={"frontmost_verified": True})
        samples = iter([frame(y) for y in (30, 65, 30, 65, 30)])
        with patch.object(tap.time, "sleep"), patch.object(tap.measure, "position_list"):
            with self.assertRaisesRegex(RuntimeError, "Settings changed"):
                tap.calibrate(rpc, Mock(), lambda: next(samples))
        self.assertFalse(any(samples))

    def test_distinct_content(self):
        a = frame(50)
        ref = tap.Pattern(a)
        self.assertEqual(ref.score(a), 1)
        self.assertLess(ref.score(frame(25)), 0.4)
        blank = (866, 1865, (bytes([255]) * (109*234),) * 3)
        self.assertEqual(ref.score(blank), 0)
        with self.assertRaises(ValueError):
            tap.Pattern(blank)
        with self.assertRaises(ValueError):
            ref.score((860, 1865, a[2]))

    def test_flat_black_cannot_match_text(self):
        mono = bytes(0 if p < 240 else 255 for p in frame()[2][0])
        ref = tap.Pattern((866, 1865, (mono,) * 3))
        self.assertEqual(ref.score((866, 1865, (bytes(len(mono)),) * 3)), 0)

    def test_scroll_direction_and_distance(self):
        first = frame(50)
        moved = tap.ScrolledList(tap.Pattern(first))
        self.assertEqual(moved.score(first), 0)
        self.assertEqual(moved.score(frame(25)), 1)
        self.assertEqual(moved.score(frame(12)), 1)
        # Repeated shapes can partly overlap even when moving the wrong way.
        self.assertLess(moved.score(frame(70)), 0.1)
        self.assertEqual(moved.score((866, 1865, (bytes(109*234),) * 3)), 0)

    def test_icon_changes_inside_otherwise_unchanged_screen(self):
        original = frame()
        self.assertTrue(tap.same_icon(original, original, (.5, .5)))
        altered = bytearray(original[2][0])
        for y in range(111, 123):
            altered[y*109+48:y*109+61] = bytes(13)
        swapped = (866, 1865, (altered,) * 3)
        self.assertTrue(tap.same_icon(original, swapped, (.2, .2)))
        self.assertFalse(tap.same_icon(original, swapped, (.5, .5)))
        self.assertFalse(tap.same_icon(original, swapped, (.001, .99)))

    def test_delayed_content_and_timeout(self):
        clock = [0]
        target = tap.Pattern(frame(50))
        def pause(t):
            clock[0] += t
        def sample():
            pause(0.020)
            return frame(25 if clock[0] < 0.15 else 50)
        result = tap.wait_match(sample, target, 0.8, 1, now=lambda: clock[0], sleep=pause)
        self.assertAlmostEqual(result, 0.17)
        self.assertIsNone(tap.wait_match(sample, target, 0.8, 0.01, now=lambda: clock[0], sleep=pause))

    def test_first_change_distinct_from_content(self):
        class Q:
            def touch(self, x, y, down):
                pass

        def matching(sample, pattern, threshold, timeout, *, observe=None):
            if observe is None:
                return 12.5
            for value, delay in [(0.30, .1), (.31, .3), (.4, .5)]:
                observe(value, 10 + delay)
            return 11.5

        with patch.object(tap, "wait_match", side_effect=matching), patch.object(tap, "swipe"), \
                patch.object(tap.time, "monotonic", return_value=10):
            result = tap.trial(Q(), None, (.2, .3), None, None, lambda v: v)
        self.assertEqual(result, dict(change_s=0.3, content_s=1.5, scroll_confirmed_s=2.5))

    def test_release_after_error(self):
        calls = []
        class Q:
            def touch(self, x, y, down=None):
                calls.append(down)
                if down is None:
                    raise RuntimeError
        with self.assertRaises(RuntimeError):
            tap.swipe(Q(), sleep=lambda _: None)
        self.assertEqual(calls, [True, None, False])

    def test_phase_marks_and_single_sample_transition(self):
        from unittest.mock import Mock
        for change, expected in [(1, {"change": (0, 1), "content": (1, 2), "scroll": (2, 3)}),
                                 (2, {"change": (0, 1), "scroll": (1, 2)})]:
            probe = Mock()
            probe.snapshot.side_effect = range(4)
            probe.interval.side_effect = lambda a, b: (a, b)

            def matches(sample, pattern, threshold, timeout, *, observe=None):
                if observe is None:
                    return 13
                observe(None, 10 + change)
                return 12

            with patch.object(tap, "wait_match", side_effect=matches), patch.object(tap, "swipe"), \
                    patch.object(tap.time, "monotonic", return_value=10):
                data = tap.trial(Mock(), None, (.2, .3), None, None, lambda _: 1, probe)
            self.assertEqual(data["phases"], expected)

    def test_no_drag_on_unknown_content(self):
        with patch.object(tap, "wait_match", return_value=None), patch.object(tap, "swipe") as swipe:
            class Q:
                def touch(self, x, y, down):
                    pass
            result = tap.trial(Q(), None, (.2, .3), None, None)
            swipe.assert_not_called()
            self.assertIsNone(result["content_s"])
            self.assertIsNone(result["scroll_confirmed_s"])

    def test_control_match_rejects_unchanged_and_dimmed_detail(self):
        reference = frame(50)
        with self.assertRaises(ValueError):
            tap.button_pattern(reference, reference)
        dimmed = (*reference[:2], tuple(bytes(v // 2 for v in c) for c in reference[2]))
        with self.assertRaises(ValueError):
            tap.button_pattern(reference, dimmed)
        after = frame(20)
        target = tap.button_pattern(reference, after)
        self.assertEqual(target.score(reference), 0)
        self.assertEqual(target.score(after), 1)
        with self.assertRaises(ValueError):
            tap.Pattern(reference, (.7, .2))

    def test_menu_alignment_requires_one_small_global_offset(self):
        import tempfile
        from pathlib import Path
        first, after = frame(50), frame(20)
        w, h, channels = after
        stride = (3 * w + 3) & ~3
        blank = (w, h, (bytes([250]) * len(channels[0]),) * 3)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "sample.ppm")
            target = tap.MenuPattern(tap.button_pattern(first, after), path)
            for split, dx, expected in [(False, -3, True), (False, 3, True),
                                        (False, 8, True), (False, -16, True),
                                        (False, 17, False), (True, 3, False)]:
                rgb = bytearray([250]) * (stride * h)
                for i, value in enumerate(channels[0]):
                    if value != 250:
                        y, x = divmod(i, (w+7)//8)
                        shift = -dx if split and x < 52 else dx
                        pos = 8 * y * stride + 3 * (8 * x + shift)
                        rgb[pos:pos+3] = bytes([value])*3
                path.write_bytes(f"P6\n{w} {h}\n255\n".encode() + rgb)
                self.assertEqual(target.score(blank) >= .8, expected)
                if expected:
                    self.assertEqual(target.shift, dx)

    def test_unconfirmed_calibration_never_touches_the_wrong_app(self):
        from unittest.mock import Mock
        for response in ({}, {"frontmost_verified": False}, {"frontmost_verified": "false"}):
            rpc, q, sample = Mock(return_value=response), Mock(), Mock()
            with self.assertRaisesRegex(RuntimeError, "frontmost"):
                tap.calibrate(rpc, q, sample)
            with self.assertRaisesRegex(RuntimeError, "frontmost"):
                tap.calibrate_control(rpc, q, sample, "calendar", (.7, .1))
            sample.assert_not_called()
            q.touch.assert_not_called()

    def test_search_reference_can_exclude_blinking_cursor_only_if_stable(self):
        from unittest.mock import Mock
        rpc = Mock(return_value={"frontmost_verified": True})
        before, after = frame(20), frame(70)
        with_cursor = bytearray(after[2][0])
        for y in range(170, 220):
            for x in range(5, 100, 5):
                with_cursor[y * 109 + x] = 0
        blink = (*after[:2], (with_cursor,) * 3)
        self.assertLess(tap.button_pattern(before, blink).score(after), .90)
        with patch.object(tap.time, "sleep"):
            samples = iter((before, before, blink, after, blink))
            _, target = tap.calibrate_control(rpc, Mock(), lambda: next(samples),
                                              "calendar", (.7, .1))
            self.assertGreaterEqual(target.score(blink), .90)
            self.assertEqual(target.score(after), 1)
            samples = iter((before, before, frame(110), after, after))
            with self.assertRaises(RuntimeError):
                tap.calibrate_control(rpc, Mock(), lambda: next(samples), "calendar", (.7, .1))

    def test_search_calibration_wait_is_separate_from_trial_deadline(self):
        from unittest.mock import Mock, call
        q, rpc = Mock(), Mock(return_value={"frontmost_verified": True})
        before, after = frame(20), frame(70)
        samples = iter((before, before, after, after, after))
        with patch.object(tap.time, "sleep") as sleep:
            tap.calibrate_control(rpc, q, lambda: next(samples), "calendar", (.7, .1))
            self.assertEqual(sleep.call_args_list, [call(8), call(1), call(.1), call(8), call(.5), call(.25)])
        with patch.object(tap, "wait_match", side_effect=[10, None]) as match, \
                patch.object(tap.time, "sleep"), patch.object(tap.time, "monotonic", return_value=9):
            data = tap.trial(q, None, (.5, .5), None, None, button=(.7, .1))
            self.assertEqual(match.call_args_list[-1], call(None, None, .8, 4))
            self.assertIsNone(data["button_confirmed_s"])

    def test_control_press_only_after_recognizable_app(self):
        from unittest.mock import Mock, call
        for seen in (True, False):
            q = Mock()
            with patch.object(tap, "wait_match", side_effect=[12 if seen else None, 13]), \
                    patch.object(tap.time, "monotonic", return_value=10), patch.object(tap.time, "sleep"):
                result = tap.trial(q, None, (.1, .3), None, None, button=(.8, .2))
            expected = [call(.1, .3, True), call(.1, .3, False)]
            if seen:
                expected.extend([call(.8, .2, True), call(.8, .2, False)])
            self.assertEqual(q.touch.call_args_list, expected)
            self.assertEqual(result["button_confirmed_s"], 3 if seen else None)

    def test_count_missed_input(self):
        data = [dict(mode="original", change_s=t, content_s=t, scroll_confirmed_s=s)
                for t, s in [(2, None), (4, 5), (None, None)]]
        out = tap.summary(data)["original"]
        self.assertEqual(out, dict(attempts=3, change_s=3, change_s_missing=1,
                                   content_s=3, content_s_missing=1,
                                   scroll_confirmed_s=5, scroll_confirmed_s_missing=2))


if __name__ == "__main__":
    unittest.main()
