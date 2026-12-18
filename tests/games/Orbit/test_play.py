import io
import re
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch

import play


class OrbitTests(unittest.TestCase):
    def test_window_flags_are_checked_before_connecting(self):
        args = ["play.py", "--vm", "phone", "--checkout", "source", "--out", "run.json"]
        for extra in (["--window"], ["--frames", "--window", "fast", "--census"]):
            with self.subTest(extra=extra), patch("sys.argv", args + extra), \
                    patch("sys.stderr", new_callable=io.StringIO) as error, patch.object(play, "run") as run:
                with self.assertRaises(SystemExit) as stop:
                    play.main()
                self.assertEqual(stop.exception.code, 2)
                self.assertIn("Use --window with --frames", error.getvalue())
                run.assert_not_called()

    def test_deadlines_match_the_game_and_do_not_drift(self):
        source = Path(__file__).with_name("OrbitLogic.h").read_text()
        sequence = re.search(r"sequence\[GateCount\] = \{([^}]+)\}", source)[1]
        lanes = tuple(int(n) for n in sequence.split(","))
        self.assertEqual(lanes, play.LANES)
        expected = [0] + [i * 1.2 + .51 for i in range(1, len(lanes)) if lanes[i] != lanes[i-1]]
        for active in (False, True):
            clock, pressed = 0, []
            def sleep(seconds):
                nonlocal clock
                self.assertGreaterEqual(seconds, 0)
                clock += seconds

            def touch(x, y, down):
                self.assertEqual((x, y), (.5, .765))
                if down:
                    pressed.append(clock)
                sleep(.015)

            data = play.play(Mock(touch=touch), active, lambda: clock, sleep)
            self.assertEqual(pressed, expected if active else [0])
            self.assertEqual(data["switches"], len(pressed) - 1)
            self.assertEqual(data["elapsed_s"], 24)
            self.assertEqual(data["max_late_ms"], 0)

    def test_no_tap_if_orbit_not_frontmost(self):
        q = Mock()
        for confirmed in (False, None, "false"):
            rpc = Mock(side_effect=[dict(data_migration_done=True), dict(frontmost_verified=confirmed)])
            with self.assertRaises(RuntimeError):
                play.prepare(q, rpc, True)
            q.touch.assert_not_called()

    def test_release_after_interruption_and_no_burst_after_stall(self):
        q = Mock()
        with self.assertRaises(KeyboardInterrupt):
            play.tap(q, .3, Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(q.touch.call_args_list, [call(.5, .3, True), call(.5, .3, False)])
        q.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "Missed"):
            play.play(q, True, Mock(side_effect=[0, .1, 5]), Mock())
        self.assertEqual(q.touch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
