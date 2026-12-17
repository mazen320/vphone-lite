"""Compare completed memory recordings without printing file paths or phone details."""
import argparse
import csv
import json
import math
from pathlib import Path
import statistics
import sys

FIELDS = ("seconds", "private_mib", "resident_mib", "peak_commit_mib", "peak_resident_mib")
CODE = ("code_reserved_mib", "code_committed_mib", "code_executable_mib")
ARMS = ("control", "candidate")


def recording(source):
    reader = csv.DictReader(source)
    header = reader.fieldnames or []
    if len(header) != len(set(header)):
        raise ValueError("Repeated column name")
    fields = FIELDS + (CODE if any(k in header for k in CODE) else ())
    rows, done = [], False
    for data in reader:
        if done or data["complete"] not in ("0", "1") or None in data:
            raise ValueError("Invalid completion marker or extra row")
        done = data["complete"] == "1"
        row = {k: float(data[k]) for k in fields}
        if not all(math.isfinite(n) and n >= 0 for n in row.values()):
            raise ValueError("Invalid measurement")
        if rows and row["seconds"] <= rows[-1]["seconds"]:
            raise ValueError("Samples must be strictly ordered")
        if row["peak_commit_mib"] < row["private_mib"] or row["peak_resident_mib"] < row["resident_mib"]:
            raise ValueError("Invalid process peak")
        if CODE[0] in row:
            if not 0 < row[CODE[2]] <= row[CODE[1]] <= row[CODE[0]]:
                raise ValueError("Invalid code allocation")
            if rows and row[CODE[0]] != rows[0][CODE[0]]:
                raise ValueError("Code reservation changed")
        rows.append(row)
    if not done or len(rows) < 2 or rows[0]["seconds"] != 0:
        raise ValueError("Expected a complete recording starting at zero")
    return rows


def metrics(rows):
    def spans():
        for a, b in zip(rows, rows[1:]):
            yield a, b, b["seconds"] - a["seconds"]

    def average(key):
        # Integrate between samples to include short final intervals correctly.
        area = sum((a[key] + b[key]) * dt / 2 for a, b, dt in spans())
        return round(area / rows[-1]["seconds"], 3)

    out = dict(samples=len(rows), seconds=rows[-1]["seconds"],
               max_interval_s=round(max(dt for _, _, dt in spans()), 3),
               mean_private_mib=average("private_mib"), mean_resident_mib=average("resident_mib"),
               peak_commit_mib=max(r["peak_commit_mib"] for r in rows),
               peak_resident_mib=max(r["peak_resident_mib"] for r in rows))
    if CODE[0] in rows[0]:
        out.update(code_reserved_mib=rows[0][CODE[0]], mean_code_mib=average(CODE[1]),
                   largest_code_drop_mib=round(max([0] + [a[CODE[1]] - b[CODE[1]] for a, b, _ in spans()]), 3),
                   last_code_mib=rows[-1][CODE[1]])
    return out


def compare(pairs):
    reports, expected = [], None
    for control, candidate in pairs:
        pair = dict(control=metrics(control), candidate=metrics(candidate))
        for m in pair.values():
            spec = (round(m["seconds"]), m.get("code_reserved_mib"))
            if expected is not None and spec != expected:
                raise ValueError("Use matching durations and code reservations")
            expected = spec
        reports.append(pair)
    if not reports:
        raise ValueError("No pairs")
    keys = [k for k in reports[0]["control"] if k.startswith(("mean_", "peak_"))]
    saved = {k: round(statistics.mean(p["control"][k] - p["candidate"][k] for p in reports), 3)
             for k in keys}
    return dict(pairs=reports, mean_control_minus_candidate=saved)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pair", required=True, action="append", nargs=2, type=Path,
                   metavar=("CONTROL", "CANDIDATE"))
    p.add_argument("--samples", action="store_true", help="Emit the reduced sample CSV instead of JSON")
    args = p.parse_args()
    pairs, seen = [], set()
    try:
        for paths in args.pair:
            pair = []
            for path in paths:
                path = path.resolve(strict=True)
                if path in seen:
                    p.error("Use each recording only once")
                seen.add(path)
                with path.open("r", encoding="utf-8-sig", newline="") as src:
                    pair.append(recording(src))
            pairs.append(pair)
        report = compare(pairs)
    except (OSError, KeyError, TypeError, ValueError, csv.Error, OverflowError):
        p.error("Expected complete, matched recordings from pressure.py. Check headers, duration and code size.")
    if args.samples:
        fields = ["pair", "arm", *pairs[0][0][0]]
        writer = csv.DictWriter(sys.stdout, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for number, pair in enumerate(pairs, 1):
            for arm, rows in zip(ARMS, pair):
                writer.writerows(dict(pair=number, arm=arm, **r) for r in rows)
    else:
        print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
