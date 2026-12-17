"""Generated QPC and touchrep streams. No guest, real logs or images."""
import json
import unittest

import hid


BEGIN = 1234567890123000


def capture(mute=False, begin=BEGIN):
    moves = [[max(1000, i * 1000000 // 75), max(1000, i * 1000000 // 75) + 400] for i in range(450)]
    clock = dict(begin_ns=begin, end_ns=begin + 6000500000, release_us=6000000, moves_us=moves)
    frames = dict(at_least_50ms=1, gaps_ms=[[965, 70]])
    scroll = dict(input_events=450, skipped_targets=0, hid=clock, presents=frames)
    doc = dict(seconds=6, leg_ms=500, order="0", position="top", clocked=True, warmup="private",
               rows=[dict(mode="original", scroll=scroll)])

    def event(us, button, y=24575):
        return f"touchrep {begin + 1000 * us} btn {button} x 16383 y {y}\r\n".encode()

    lines = [b"private\n", event(200, 0), event(500, 1)]
    for t, _ in moves:
        if not mute or not 965000 <= t + 1000 < 1035000:
            phase = (t % 1000000) / 500000
            y = int(32767 * (0.25 + 0.5 * abs(1 - phase)))
            lines.append(event(t + 1000, 1, y))
    # The last position and lift reach the endpoint after the QMP release reply.
    lines.extend([event(6000600, 1, y), event(6000800, 0, y)])
    return doc, lines


class Hid(unittest.TestCase):
    def test_motion_in_both_directions_during_frame_gap(self):
        doc, lines = capture()
        result = hid.analyze(doc, lines)
        row, = result["rounds"]
        self.assertEqual(row["held_reports"], 451)
        gap, = row["gaps"]
        self.assertEqual(gap["turns"], [2])
        self.assertEqual((gap["moves"], gap["replies"], gap["held_reports"]), (5, 5, 5))
        self.assertEqual((gap["y_increases"], gap["y_decreases"]), (3, 2))
        self.assertEqual(gap["hid_silence_us"], 13334)
        for private in ("private", str(BEGIN), "16383", "24575", "begin_ns", "moves_us"):
            self.assertNotIn(private, json.dumps(result))

    def test_usb_silence_is_distinct_from_qmp_replies(self):
        row, = hid.analyze(*capture(mute=True))["rounds"]
        gap, = row["gaps"]
        self.assertEqual(gap["replies"], 5)
        self.assertEqual(gap["hid_silence_us"], 70000)
        self.assertEqual(gap["held_reports"], 0)
        self.assertGreater(row["max_hid_silence_us"], 70000)

    def test_select_rounds_by_clock_and_exclude_unrelated_gestures(self):
        doc, lines = capture()
        later, other = capture(mute=True, begin=BEGIN + 10000000000)
        self.assertEqual(hid.analyze(later, lines + other)["rounds"][0]["gaps"][0]["held_reports"], 0)
        doc["rows"].extend(later["rows"])
        doc["order"] = "00"
        rounds = hid.analyze(doc, lines + other)["rounds"]
        self.assertEqual([r["gaps"][0]["held_reports"] for r in rounds], [5, 0])
        with self.assertRaises(ValueError):
            hid.analyze(doc, lines)

    def test_reduced_export_omits_clock_and_marks_boundaries(self):
        import csv
        import io
        doc, lines = capture()
        doc["rows"][0]["scroll"]["presents"].update(gaps_ms=[[0, 50], [965, 70]], at_least_50ms=2)
        output = io.StringIO()
        hid.export_gaps(hid.analyze(doc, lines), output)
        output.seek(0)
        edge, gap = csv.DictReader(output)
        self.assertEqual((edge["edge"], edge["moves"]), ("1", ""))
        self.assertEqual((gap["edge"], gap["turns"], gap["held_reports"]), ("0", "2", "5"))
        self.assertNotIn(str(BEGIN), output.getvalue())
        self.assertNotIn("private", output.getvalue())

    def test_edge_and_gap_free_drags(self):
        doc, lines = capture()
        frames = doc["rows"][0]["scroll"]["presents"]
        frames.update(gaps_ms=[[0, 50]])
        gap, = hid.analyze(doc, lines)["rounds"][0]["gaps"]
        self.assertTrue(gap["edge"])
        self.assertNotIn("moves", gap)
        frames.update(gaps_ms=[], at_least_50ms=0)
        self.assertEqual(hid.analyze(doc, lines)["rounds"][0]["gaps"], [])

    def test_interleaved_graphics_record_preserves_the_entire_touch_report(self):
        stats = (b"reims-vgpu stats: port 0: guest 40.0/s, max gap 110.5 ms; "
                 b"window 40.0/s, max gap 110.4 ms; window GPU 1.23 ms avg, 2.55 ms max\n")
        event = b"touchrep 123456789 btn 1 x 16383 y 24575\r\n"
        for index in (10, 24, 29, -2):
            self.assertEqual(hid.reports([event[:index] + stats, event[index:]]), hid.reports([event]))
        for bad in ([event[:10] + stats], [event[:10] + stats, event],
                    [event[:10] + stats.replace(b"GPU", b"unknown"), event[10:]]):
            with self.assertRaises(ValueError):
                hid.reports(bad)

    def test_reject_incomplete_or_ambiguous_trace(self):
        doc, lines = capture()
        for bad in ([], lines[:-1], lines[:1] + lines[2:], lines + lines, lines + [b"touchrep broken"],
                    lines[:4] + [lines[4].replace(b"btn 1", b"btn 0")] + lines[5:],
                    lines[:4] + [lines[4].replace(b"16383", b"12345")] + lines[5:]):
            with self.assertRaises(ValueError):
                hid.analyze(doc, bad)

    def test_reject_clock_mismatch_bad_moves_or_gaps(self):
        for broken in (lambda s: s["hid"].update(begin_ns=BEGIN - 500000000),
                       lambda s: s["hid"]["moves_us"].pop(),
                       lambda s: s["hid"]["moves_us"].reverse(),
                       lambda s: s["presents"].update(at_least_50ms=2),
                       lambda s: s["presents"].update(gaps_ms=[[1000, 30]])):
            doc, lines = capture()
            broken(doc["rows"][0]["scroll"])
            with self.assertRaises(ValueError):
                hid.analyze(doc, lines)


if __name__ == "__main__":
    unittest.main()
