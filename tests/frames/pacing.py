"""Export one CSV row per scheduled second of each measured version 3 drag."""
import argparse
from bisect import bisect_left
import csv
import json
from pathlib import Path
import sys

from export import observations
from pipeline import FIFO_ORDER, counter, times

SECOND = 1_000_000
MODES = ("original", "large_l3", "per_core", "small_l3", "vcpu_l3")
STAGES = FIFO_ORDER + ("first_encode", "redraw")
STREAMS = ("signal", "first_encode", "queue")
METRICS = ("intervals", "gt_8334us", "ge_16667us", "ge_50000us", "p95_us",
           "worst_us", "lead_us", "tail_us", "silence_us")
FIELDS = ("run round position scheduling leg_ms second signal first_encode redraw committed "
          "queue_calls").split() + [f"{stream}_{key}" for stream in STREAMS for key in METRICS]


def bucket(stamps, start):
    """Charge each complete interval to its endpoint. Clip silence to this second."""
    stop = start + SECOND
    lo, hi = bisect_left(stamps, start), bisect_left(stamps, stop)
    if lo == hi:
        return [0, 0, 0, 0, None, None, SECOND, SECOND, SECOND]
    lead, tail = stamps[lo] - start, stop - stamps[hi - 1]
    intervals = [stamps[i] - stamps[i - 1] for i in range(lo + 1, hi)]
    silence = max([lead, tail, *intervals])
    if lo:
        intervals.append(stamps[lo] - stamps[lo - 1])
    intervals.sort()
    n = len(intervals)
    # Successive QPC offsets are independently rounded to microseconds. Both
    # 8,333 and 8,334 us are consistent with exact 120 Hz pacing.
    return [n, sum(d > 8334 for d in intervals), sum(d >= 16667 for d in intervals),
            sum(d >= 50000 for d in intervals), intervals[(95*n - 1)//100] if n else None,
            intervals[-1] if n else None, lead, tail, silence]


def tracks(scroll, seconds):
    p, data = scroll["presents"], scroll["pipeline"]
    if (counter(data, "version") != 3 or set(data["counts"]) != set(STAGES)
            or set(data["stages_us"]) != set(STAGES)):
        raise ValueError("Expected all version 3 renderer markers")
    result = {}
    for name in STAGES:
        stamps = data["stages_us"][name]
        if not isinstance(stamps, list) or (not stamps and name != "redraw"):
            raise ValueError("Missing renderer measurements")
        result[name] = times(stamps, counter(data["counts"], name))
    queue = data["queue_us"]
    if not isinstance(queue, list) or len(queue) < 2:
        raise ValueError("Missing complete presentation calls")
    result["queue"] = times(queue, counter(p, "calls"))
    # The release reply can arrive after the scheduled drag. Validate the
    # recorded extent, then use only complete scheduled seconds for all tracks.
    end = queue[-1] + round(p["tail_ms"] * 1000)
    if (p["tail_ms"] < 0 or abs(round(p["first_ms"] * 1000) - queue[0]) > 1
            or end < seconds * SECOND - 1000
            or any(ts and ts[-1] > end + 1 for ts in result.values())):
        raise ValueError("Inconsistent drag timeline")
    return result


def rows(run, doc):
    seconds = counter(doc, "seconds")
    if (doc["clocked"] is not True or not seconds or not 100 <= counter(doc, "leg_ms") <= 4000
            or not isinstance(doc["order"], str) or not doc["order"]):
        raise ValueError("Use a completed --clocked --frames --stages session")
    for meta, row, arm in zip(observations(run, doc), doc["rows"], doc["order"]):
        scroll = row["scroll"]
        if (arm not in "01234" or row["mode"] != MODES[int(arm)]
                or counter(scroll, "input_events") + counter(scroll, "skipped_targets") != 75 * seconds):
            raise ValueError("Unexpected placement or incomplete gesture")
        streams = tracks(scroll, seconds)
        for second in range(seconds):
            start = second * SECOND
            counts = [bisect_left(streams[k], start + SECOND) - bisect_left(streams[k], start)
                      for k in ("signal", "first_encode", "redraw", "committed", "queue")]
            metrics = [v for k in STREAMS for v in bucket(streams[k], start)]
            yield [run, meta[1], doc["position"], row["mode"], doc["leg_ms"], second,
                   *counts, *metrics]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    if len({path.stem.casefold() for path in args.files}) != len(args.files):
        parser.error("Choose unique run labels")
    try:
        data = [row for path in args.files
                for row in rows(path.stem, json.loads(path.read_text(encoding="utf-8-sig")))]
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError):
        parser.error("Expected matching version 3 reports and simple run labels")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(FIELDS)
    writer.writerows(data)


if __name__ == "__main__":
    main()
