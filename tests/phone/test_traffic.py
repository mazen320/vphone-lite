import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

import phases
import traffic as t


class Traffic(unittest.TestCase):
    def test_instruction_regions(self):
        self.assertEqual(t.classify(None, 0, b""), "other_jit")
        for d, field in ((0x40, "gpr"), (0x138, "gpr"), (0x140, "pc"),
                         (0x210, "flags"), (0x21c, "flags"), (0x220, "state")):
            self.assertEqual(t.classify("store", d, b""), field + "_store")
        for op, result in (("48 23", "and"), ("03", "add"), ("81", "use")):
            self.assertEqual(t.classify("use", -64, bytes.fromhex(op)), "before_" + result)
        self.assertEqual(t.classify("store", -10, b""), "before_store")

    def test_crossing_and_busy(self):
        samples = [(0, 5, "gpr_load"), (3, 8, "idle"), (5, 9, "outside"),
                   (7, 11, "unknown"), (10, 12, "pc_load"), (11, 14, "gpr_store")]
        result = t.summarize(samples, 3, 12)
        self.assertEqual((result["samples"], result["busy"], result["jit"]), (4, 3, 1))
        self.assertNotIn("gpr_store", result["classes"])
        with self.assertRaises(ValueError):
            t.summarize(samples, 5, 5)

    def test_sampler_cycle_threshold_and_threads(self):
        profile = object.__new__(t.Profile)
        profile.threads = ["one", "two"]
        profile.sampler = Mock()
        profile.samples = []
        profile.category = Mock(return_value="pc_load")
        cycles = [10, 20, 100010, 100021]
        seen = []
        stop = t.threading.Event()

        def take(thread):
            seen.append(thread)
            counter = cycles.pop(0)
            if not cycles:
                stop.set()
            return 4000, counter, (12345,)

        profile.sampler.sample.side_effect = take
        with patch.object(t.presents, "ticks", side_effect=range(1, 9)):
            profile.collect(stop)
        self.assertEqual(seen, ["one", "two"] * 2)
        self.assertEqual(profile.samples, [(1, 6, "idle"), (3, 8, "pc_load")])

    def test_busiest_cpu_changes_and_boundaries_exclude_partial_pairs(self):
        profile = object.__new__(t.ExecutionProfile)
        profile.probe = SimpleNamespace(frequency=1000000)
        profile.samples = [(100, 110, 0, 500, "translated"),
                           (100, 120, 1, 400, "system"),
                           (120099, 120102, 0, 5000000, "emulator"),
                           (120100, 135100, 0, 50, "idle"),
                           (122100, 135100, 1, 600, "translated"),
                           (140100, 160100, 1, 200, "emulator"),
                           (160100, 165100, 0, 700, "other")]
        row = profile.windows(100, 1000000, 200000, 140000, 20000)
        self.assertEqual(row["prior_peak_translated"], 1)
        self.assertEqual(row["prior_all_cycles"], 900)
        self.assertEqual(row["return_peak_cycles"], 800)
        self.assertEqual(row["return_peak_emulator"], 1)
        self.assertEqual(row["return_all_cycles"], 1550)
        self.assertEqual(row["return_all_idle"], 1)
        self.assertEqual(row["gap_all_cycles"], 200)
        self.assertEqual(row["gap_sampled_threads"], 1)
        sparse = profile.windows(100, 1000000, 200000, 180000, 500)
        self.assertEqual(sparse["gap_peak_cycles"], 0)
        self.assertEqual(sparse["gap_sampled_threads"], 0)
        with self.assertRaises(ValueError):
            profile.windows(100, 5000000, 200000, 180000, 500)
        profile.samples = [(100, 135, 0, 10, "private")]
        with self.assertRaises(ValueError):
            profile.windows(100, 1000000, 200000, 180000, 500)

    def test_execution_regions_never_expose_a_path(self):
        profile = object.__new__(t.ExecutionProfile)
        profile.symbols = Mock()
        for name, expected in (("translated guest code", "translated"),
                               ("unknown memory", "unknown"),
                               (r"X:\tmp\Qemu-system-aarch64.exe", "emulator"),
                               (r"Z:\windows\NTDLL.DLL", "system"),
                               ("private.dll", "other")):
            profile.symbols.location.return_value = (name, 0)
            self.assertEqual(profile.category(10), expected)

    def test_sampler_failure_is_fatal(self):
        profile = object.__new__(t.Profile)
        profile.samples = []
        profile.collect = Mock(side_effect=OSError("sampling failed"))
        with self.assertRaisesRegex(OSError, "sampling failed"):
            with profile.during_trial():
                pass
        self.assertTrue(profile.collect.call_args.args[0].is_set())

    def test_aggregation_never_writes_arbitrary_fields(self):
        counters = t.summarize([(0, 10, "gpr_store")], 0, 12)
        document = dict(app="notes", traffic_hz=1500, order="0", private="example",
                        rows=[dict(mode="original", phases=dict(content=dict(traffic=counters)))])
        data = list(t.rows(document))
        self.assertEqual(len(data), 3)
        self.assertEqual(data[1][:6], ["notes", 1, "content", 1, 1, 1])
        self.assertEqual(data[2][:4], ["notes", 1, "button", None])
        self.assertNotIn("example", json.dumps(data))
        with self.assertRaisesRegex(ValueError, "traffic.py"):
            list(phases.observations("one", document))
        for bad in ({"unknown_field": 1}, {"gpr_load": 2}, {"gpr_load": True}):
            counters["classes"] = bad
            with self.assertRaises(ValueError):
                list(t.rows(document))

    def test_upstream_pin_precedes_import(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "tools"
            folder.mkdir()
            (folder / "_win.py").write_text("raise AssertionError")
            with self.assertRaisesRegex(RuntimeError, "pinned"):
                t.tools(Path(root))

    def test_snapshot_does_not_change_phase_counters(self):
        p = object.__new__(t.Profile)
        p.probe = Mock()
        p.probe.interval.return_value = {"elapsed_s": 1.0}
        p.samples = [(2, 5, "flags_load")]
        row = p.interval(SimpleNamespace(tick=1), SimpleNamespace(tick=6))
        self.assertEqual(row["elapsed_s"], 1)
        self.assertEqual(row["traffic"]["jit"], 1)


if __name__ == "__main__":
    unittest.main()
