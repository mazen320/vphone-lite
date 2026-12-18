import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compare


def boot(times=((1, 4), (3, 6))):
    def row(values, i):
        p = dict(layer_version=2, calls=200 + i, at_least_50ms=i,
                 interval_ms=dict(p95=10 + 4*i, p99=20 + 6*i), first_ms=5 + i, tail_ms=10 + 2*i)
        return dict(mode="original",
                    launch=[dict(app=key, appeared=t, terminate_error=False)
                            for key, t in zip(compare.APPS, values)],
                    scroll=dict(input_events=900 - i, skipped_targets=i, presents=p))
    warmup = row([99] * len(times[0]), 10)
    del warmup["mode"]
    return dict(order="0" * len(times), seconds=12, settle=180, clocked=True,
                leg_ms=500, position="inset", warmup=warmup,
                rows=[row(values, i) for i, values in enumerate(times)])


def placed(arm="1", mode="large_l3"):
    doc = boot()
    doc["order"] = arm * len(doc["rows"])
    for row in doc["rows"]:
        row["mode"] = mode
    return doc


class Comparison(unittest.TestCase):
    def test_pair_before_pooling_and_exclude_warmup(self):
        # Each app contributes one ratio per complete boot pair.
        pairs = [(boot(), boot(((1, 1), (1, 9)))),
                 (boot(((2, 4), (6, 6))), boot(((6, 8), (10, 12))))]
        out = compare.compare(pairs)
        settings = out["apps"]["Settings"]
        self.assertEqual(settings["control"]["median_s"], 2.5)
        self.assertEqual(settings["candidate"]["median_s"], 3.5)
        self.assertEqual(settings["paired"]["median_candidate_over_control"], 1.25)
        self.assertEqual(out["paired_app_boots"], dict(
            paired_samples=4, excluded=0, median_candidate_over_control=1.5))
        self.assertEqual(out["frames"]["control"], dict(
            drags=4, calls=802, moves=3598, skipped_targets=2, gaps_50ms=2,
            gaps_per_drag_minute=2.5, mean_drag_p95_ms=12, mean_drag_p99_ms=23,
            mean_first_ms=5.5, max_first_ms=6, mean_tail_ms=11, max_tail_ms=12,
            first_at_least_50ms=0, tail_at_least_50ms=0))

    def test_stall_at_end_of_active_drag_survives_summary(self):
        candidate = boot()
        stall = candidate["rows"][0]["scroll"]["presents"]
        stall.update(first_ms=50, tail_ms=5618.055)
        stats = compare.compare([(boot(), candidate)])["frames"]["candidate"]
        self.assertEqual(stats["max_tail_ms"], 5618.055)
        self.assertEqual(stats["first_at_least_50ms"], 1)
        self.assertEqual(stats["tail_at_least_50ms"], 1)
        self.assertEqual(stats["gaps_50ms"], 1)  # Only complete intervals.
        stall["tail_ms"] = 12000
        with self.assertRaisesRegex(ValueError, "Boundary"):
            compare.compare([(boot(), candidate)])

    def test_incomplete_app_only_excludes_its_pair(self):
        candidate = boot(((-1, 2), (2, 3)))
        candidate["rows"][1]["launch"][0]["terminate_error"] = True
        out = compare.compare([(boot(), candidate)])
        settings = out["apps"]["Settings"]
        self.assertEqual(settings["candidate"], dict(attempts=2, detected=0, median_s=None,
                                                     failed_terminations=1, undetected=1))
        self.assertEqual(settings["paired"], dict(
            paired_samples=0, excluded=1, median_candidate_over_control=None))
        self.assertEqual(out["paired_app_boots"], dict(
            paired_samples=1, excluded=1, median_candidate_over_control=0.5))

    def test_partial_success_and_zero_denominator(self):
        control = boot(((-1, 0), (2, 0)))
        out = compare.compare([(control, boot()), (boot(), boot())])
        self.assertEqual(out["apps"]["Settings"]["control"]["detected"], 3)
        self.assertEqual(out["paired_app_boots"]["paired_samples"], 2)
        self.assertEqual(out["paired_app_boots"]["excluded"], 2)

    def test_scroll_only_without_warmup(self):
        doc = boot(((), ()))
        doc["warmup"] = None
        out = compare.compare([(doc, doc)])
        self.assertEqual(out["apps"], {})
        self.assertIsNone(out["paired_app_boots"]["median_candidate_over_control"])

    def test_placement_is_explicit_and_uniform_across_every_pair(self):
        baseline = compare.compare([(boot(), boot())])
        self.assertNotIn("cpu_placement", baseline["workload"])
        for arm, mode in (("1", "large_l3"), ("4", "vcpu_l3"), ("5", "vcpu_one_smt")):
            pair = (placed(arm, mode), placed(arm, mode))
            with self.subTest(arm=arm):
                out = compare.compare([pair], placement=arm)
                self.assertEqual(out["workload"].pop("cpu_placement"), mode)
                self.assertEqual(out, baseline)
                with self.assertRaises(ValueError):
                    compare.compare([pair])
                with self.assertRaises(ValueError):
                    compare.compare([pair, (pair[0], boot())], placement=arm)

    def test_wrong_mode_mixed_order_or_incomplete_placement(self):
        for order in ("10", "11", "111", "44"):
            doc = placed()
            doc["order"] = order
            if order == "11":
                doc["rows"][1]["mode"] = "original"
            with self.subTest(order=order), self.assertRaises(ValueError):
                compare.compare([(doc, placed())], placement="1")
        doc = placed()
        doc["warmup"]["mode"] = "original"
        with self.assertRaises(ValueError):
            compare.compare([(placed(), doc)], placement="1")

    def test_cli_large_l3_requires_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp) / f"boot-{i}.json" for i in range(2)]
            for path in files:
                path.write_text(json.dumps(placed()), encoding="utf8")
            cmd = [sys.executable, "-B", str(Path(__file__).with_name("compare.py")), "--pair", *files]
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            out = subprocess.run(cmd + ["--placement", "1"], capture_output=True, check=True)
            self.assertEqual(json.loads(out.stdout)["workload"]["cpu_placement"], "large_l3")

    def test_mismatched_and_incomplete_boot_reports(self):
        for key, value in (("seconds", 15), ("leg_ms", 750), ("position", "top"),
                           ("settle", 30), ("warmup", None), ("clocked", False),
                           ("order", "01"), ("order", "000")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                compare.compare([(boot(), dict(boot(), **{key: value}))])
        with self.assertRaises(ValueError):
            compare.compare([(boot(), boot()), (boot(((1,),)), boot(((2,),)))])
        older = boot()
        for row in older["rows"] + [older["warmup"]]:
            row["scroll"]["presents"]["layer_version"] = 1
        with self.assertRaises(ValueError):
            compare.compare([(boot(), older)])

    def test_bad_round_even_in_warmup(self):
        for change in (lambda r: r["launch"].reverse(),
                       lambda r: r["launch"][0].update(appeared=float("nan")),
                       lambda r: r["scroll"].update(skipped_targets=55),
                       lambda r: r["scroll"]["presents"].update(layer_version=1),
                       lambda r: r["scroll"]["presents"].update(calls=1)):
            doc = boot()
            change(doc["warmup"])
            with self.assertRaises(ValueError):
                compare.compare([(doc, boot())])

    def test_cli_only_emits_aggregates(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp) / f"private-{i}.json" for i in range(4)]
            for path in files:
                path.write_text(json.dumps(dict(boot(), summary="private detail")), encoding="utf8")
            cmd = [sys.executable, "-B", str(Path(__file__).with_name("compare.py")),
                   "--pair", *files[:2], "--pair", *files[2:]]
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)["boot_pairs"], 2)
            self.assertNotIn("private", result.stdout)
            self.assertNotIn("com.apple", result.stdout)
            repeated = subprocess.run(cmd[:-1] + [files[0]], capture_output=True, text=True)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertNotIn("private", repeated.stderr)
            doc = boot()
            del doc["rows"][-1]["scroll"]["presents"]
            files[0].write_text(json.dumps(doc), encoding="utf8")
            missing = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertNotIn("private", missing.stderr)
            files[0].write_text("private detail", encoding="utf8")
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("private", result.stderr)
            self.assertFalse(result.stdout)


if __name__ == "__main__":
    unittest.main()
