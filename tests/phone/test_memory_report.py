import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import memory_report as report


def example(code=True, arena=False):
    dst = io.StringIO()
    writer = csv.writer(dst)
    writer.writerow([*report.FIELDS, *(report.CODE if code else ()), *(report.ARENA if arena else ()),
                     "complete", "private_note"])
    for i, t in enumerate((0, 5, 7)):
        extra = [2048 if arena else 64, (32, 60, 16)[i], 16] if code else []
        if arena:
            extra.extend([1535.75, (24, 48.25, 16)[i]])
        writer.writerow([t, 100 + 10*i, 200, 130, 202, *extra, int(i == 2), "secret"])
    return dst.getvalue()


def read(text):
    return report.recording(io.StringIO(text))


class MemoryReport(unittest.TestCase):
    def test_time_weighted_and_short_final_sample(self):
        values = report.metrics(read(example()))
        self.assertEqual(values["mean_private_mib"], round((105*5 + 115*2) / 7, 3))
        self.assertEqual(values["mean_code_mib"], round((46*5 + 38*2) / 7, 3))
        self.assertEqual(values["largest_code_drop_mib"], 44)
        self.assertEqual(values["max_interval_s"], 5)
        self.assertEqual(values["last_code_mib"], 16)
        self.assertEqual(values["peak_resident_mib"], 202)

    def test_process_only_pairs(self):
        text = example(False)
        first, second = read(text), read(text.replace(",200,", ",180,"))
        out = report.compare([(first, second), (second, second)])
        self.assertEqual(out["mean_control_minus_candidate"]["mean_resident_mib"], 10)
        self.assertNotIn("mean_code_mib", out["pairs"][0]["candidate"])

    def test_record_arena_weighting_and_drops(self):
        text = example(arena=True)
        out = report.compare([(read(text), read(text.replace("48.25", "34.25")))])
        control = out["pairs"][0]["control"]
        self.assertEqual(control["mean_arena_mib"], round((36.125*5 + 32.125*2) / 7, 3))
        self.assertEqual(control["arena_reserved_mib"], 1535.75)
        self.assertEqual(control["peak_arena_mib"], 48.25)
        self.assertEqual(control["peak_code_mib"], 60)
        self.assertEqual(control["last_arena_mib"], 16)
        self.assertEqual(control["largest_arena_drop_mib"], 32.25)
        self.assertEqual(out["mean_control_minus_candidate"]["mean_arena_mib"], 7)
        self.assertEqual(out["mean_control_minus_candidate"]["peak_arena_mib"], 14)

    def test_record_arena_validation_and_matching(self):
        s = example(arena=True)
        for old, new in [("48.25", "1536"), ("48.25", "48.01"), ("48.25", "0"),
                         ("48.25", "nan"), ("1535.75", "1280"), ("1535.75,24", "1536,24"),
                         ("arena_reserved_mib", "unknown"), ("arena_committed_mib", "unknown")]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                read(s.replace(old, new))
        with self.assertRaises(ValueError):
            read(example(code=False, arena=True))
        for other in (example().replace("64,", "2048,"), s.replace("1535.75", "1536")):
            with self.assertRaises(ValueError):
                report.compare([(read(s), read(other))])

    def test_incomplete_inconsistent_and_impossible(self):
        s = example()
        for old, new in [("1,secret", "0,secret"), ("0,secret", "1,secret"),
                         ("5,110", "0,110"), ("64,60", "64,65"), ("64,60", "70,60"),
                         ("100,200", "100,-1"), ("100,200", "100,nan"),
                         ("100,200", "100,inf"), ("130,202", "100,202"),
                         ("seconds,", "seconds,seconds,")]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                read(s.replace(old, new))

    def test_mismatched_pairs(self):
        text = example()
        for other in (example(False), text.replace("7,120", "10,120"), text.replace("64,", "70,")):
            with self.assertRaises(ValueError):
                report.compare([(read(text), read(other))])

    def test_cli_reduced_output(self):
        with tempfile.TemporaryDirectory() as folder:
            files = [Path(folder) / f"private-path-{i}.csv" for i in range(2)]
            for path in files:
                path.write_bytes(example(arena=True).encode("ascii"))
            cmd = [sys.executable, "-B", str(Path(report.__file__)), "--pair", *files]
            for extra in ([], ["--samples"]):
                out = subprocess.run(cmd + extra, text=True, capture_output=True, check=True).stdout
                self.assertNotIn("private-path", out)
                self.assertNotIn("secret", out)
                self.assertNotIn("private_note", out)
                if extra:
                    rows = list(csv.DictReader(io.StringIO(out)))
                    self.assertEqual(len(rows), 6)
                    self.assertEqual(float(rows[0]["arena_committed_mib"]), 24)
                else:
                    self.assertEqual(len(json.loads(out)["pairs"]), 1)
            dup = subprocess.run(cmd[:-1] + [files[0]], capture_output=True)
            self.assertNotEqual(dup.returncode, 0)


if __name__ == "__main__":
    unittest.main()
