import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import memory_report as report


def example(code=True):
    dst = io.StringIO()
    writer = csv.writer(dst)
    writer.writerow([*report.FIELDS, *(report.CODE if code else ()), "complete", "private_note"])
    for i, t in enumerate((0, 5, 7)):
        extra = [64, (32, 60, 16)[i], 16] if code else []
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
                path.write_bytes(example().encode("ascii"))
            cmd = [sys.executable, "-B", str(Path(report.__file__)), "--pair", *files]
            for extra in ([], ["--samples"]):
                out = subprocess.run(cmd + extra, text=True, capture_output=True, check=True).stdout
                self.assertNotIn("private-path", out)
                self.assertNotIn("secret", out)
                self.assertNotIn("private_note", out)
                if extra:
                    self.assertEqual(len(list(csv.DictReader(io.StringIO(out)))), 6)
                else:
                    self.assertEqual(len(json.loads(out)["pairs"]), 1)
            dup = subprocess.run(cmd[:-1] + [files[0]], capture_output=True)
            self.assertNotEqual(dup.returncode, 0)


if __name__ == "__main__":
    unittest.main()
