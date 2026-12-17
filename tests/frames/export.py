"""Export selected numerical measurements from one reviewed phone session."""
import argparse
import csv
import json
from pathlib import Path
import sys

FIELDS = ("run round position leg_ms seconds scheduling moves skipped frames updates_per_s cpu_cores "
          "interval_p50_ms interval_p95_ms interval_p99_ms longest_ms inside_max_ms outside_max_ms "
          "first_ms tail_ms gaps_50 gaps_crossing_turn inside_long_ms outside_long_ms").split()


def observations(run, doc):
    """Skip the warm-up and never write device names, absolute clocks or identifiers."""
    if not run.isascii() or not run[:1].isalpha() or not run.replace("-", "").isalnum():
        raise ValueError("Choose a simple run label")
    if not doc["clocked"] or len(doc["rows"]) != len(doc["order"]):
        raise ValueError("Use a completed --clocked run")
    for i, row in enumerate(doc["rows"], 1):
        s = row["scroll"]
        p = s["presents"]
        intervals = p["interval_ms"]
        if row["mode"] not in ("original", "large_l3", "small_l3", "per_core"):
            raise ValueError("Unknown CPU placement")
        if doc["position"] not in ("top", "inset", "resume"):
            raise ValueError("Unknown start position")
        values = [doc["leg_ms"], doc["seconds"], row["mode"], s["input_events"],
                  s["skipped_targets"], p["calls"], s["window"]["mean_fps"], s["cores"],
                  intervals["p50"], intervals["p95"], intervals["p99"], intervals["max"],
                  p["in_present_ms"]["max"], p["outside_present_ms"]["max"], p["first_ms"],
                  p["tail_ms"], p["at_least_50ms"], p["long_at_turn"],
                  p["long_inside_ms"], p["long_outside_ms"]]
        if any(type(v) not in (int, float) for j, v in enumerate(values) if j != 2):
            raise ValueError("Missing timing or counter")
        yield [run, i, doc["position"], *values]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(FIELDS)
    for path in args.files:
        writer.writerows(observations(path.stem, json.loads(path.read_text(encoding="utf8"))))


if __name__ == "__main__":
    main()
