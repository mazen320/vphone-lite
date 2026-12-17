import io
import unittest

from report import summarize


def frame(fps=60, gap=18, port=0):
    return (f"reims-vgpu stats: port {port}: guest {fps}.0/s, max gap {gap}.0 ms; "
            "window 60.0/s, max gap 17.0 ms; window GPU 0.45 ms avg, 0.88 ms max\r\n").encode()


class TestReport(unittest.TestCase):
    def test_selected_port_and_interval_peaks(self):
        samples = frame(port=1) + frame() * 18 + frame(22, 56) + frame(0, 400)
        result = summarize(io.BytesIO(samples))
        self.assertEqual(result["guest"]["samples"], 20)
        self.assertEqual(result["guest"]["lowest_fps"], 0)
        self.assertEqual(result["guest"]["intervals_gap_over_50ms"], 2)
        self.assertEqual(result["guest"]["p95_interval_max_gap_ms"], 56)
        self.assertEqual(result["window"]["mean_fps"], 60)
        self.assertEqual(result["window_gpu"]["mean_of_interval_means_ms"], 0.45)
        self.assertIsNone(result["work_deltas_all_devices"])

    def test_idle_and_no_window(self):
        first = b"reims-vgpu stats: port 0: guest 0.0/s, max gap -"
        result = summarize(io.BytesIO(first + b"\n"))
        self.assertIsNone(result["guest"]["longest_gap_ms"])
        self.assertIsNone(result["window"])
        result = summarize(io.BytesIO(first + b"; window 0.0/s, max gap -; window GPU -\n"))
        self.assertEqual(result["window"]["samples"], 1)
        self.assertIsNone(result["window_gpu"])

    def test_totals_across_devices_excluding_gauges(self):
        raw = (b"reims-vgpu work 1: variants_taken_back +12 shader_modules_made +2 count_live =9\n"
               b"reims-vgpu work 2a: variants_taken_back +2 render_pipeline_create_nanos +30001 shader_cache_read_nanos +987\n")
        result = summarize(io.BytesIO(raw))
        work = result["work_deltas_all_devices"]
        self.assertEqual(result["work_reports"], 2)
        self.assertEqual(work["variants_taken_back"], 14)
        self.assertEqual(work["variant_pipelines_made"], 0)
        self.assertEqual(work["render_pipeline_create_nanos"], 30001)
        self.assertEqual(work["shader_cache_read_nanos"], 987)
        self.assertNotIn("count_live", work)

    def test_exact_and_partial_byte_windows(self):
        start = len(frame(20))
        stop = start + len(frame())
        raw = frame(20) + frame() + frame(30)
        for lo, hi in ((start, stop), (1, stop + 8)):
            result = summarize(io.BytesIO(raw), lo, hi)
            self.assertEqual(result["guest"]["samples"], 1)
            self.assertEqual(result["guest"]["mean_fps"], 60)
        with self.assertRaises(ValueError):
            summarize(io.BytesIO(raw), 0, len(raw) + 1)

    def test_no_sensitive_data_out(self):
        result = summarize(io.BytesIO(b"private \xff\n" + b"x" * 300000 + frame() + frame()))
        self.assertNotIn("private", str(result))
        self.assertEqual(result["guest"]["samples"], 1)


if __name__ == "__main__":
    unittest.main()
