"""Export relative renderer timings for 50 ms gaps in a completed --stages drag series."""
import argparse
from bisect import bisect_left
import csv
import json
from pathlib import Path
import sys

from export import observations

# One previous swapchain return, followed by one new path to the next queue call.
ORDER = ("returned", "present", "ready", "signal", "callback", "acquire", "acquired",
         "committed", "scheduled")
SPANS = ("previous_return", "before_request", "display_wait", "frame_setup", "dispatch",
         "wake", "get_image", "encode", "schedule", "to_queue")
FIELDS = (["run", "round", "scheduling", "gap", "duration_us", "at_turn",
           "first_request_us", "first_callback_us"] +
          [key + "_count" for key in ORDER] + [key + "_us" for key in SPANS])


def times(values, expected):
    if (len(values) != expected or any(type(t) is not int or t < 0 for t in values)
            or any(b < a for a, b in zip(values, values[1:]))):
        raise ValueError("Expected ordered nonnegative timestamps")
    return values


def intervals(pipeline, calls, long_count):
    if pipeline["version"] != 1 or len(pipeline["gaps"]) != long_count:
        raise ValueError("Invalid renderer report")
    queue = times(pipeline["queue_us"], calls)
    stages = {k: times(pipeline["stages_us"][k], pipeline["counts"][k]) for k in ORDER}
    prior = -1
    for gap in pipeline["gaps"]:
        start, duration = gap["start_us"], gap["duration_us"]
        if (type(start) is not int or type(duration) is not int or duration < 50000
                or type(gap["at_turn"]) is not bool):
            raise ValueError("Invalid gap")
        pos = bisect_left(queue, start)
        if (pos <= prior or pos + 1 >= len(queue) or queue[pos] != start
                or abs(queue[pos + 1] - start - duration) > 1):
            raise ValueError("Expected a gap between successive queue calls")
        prior = pos
        end = queue[pos + 1]
        selected = {k: ts[bisect_left(ts, start):bisect_left(ts, end)] for k, ts in stages.items()}
        counts = [gap["counts"][k] for k in ORDER]
        if any(type(c) is not int or c < 0 or c > len(stages[k]) for k, c in zip(ORDER, counts)):
            raise ValueError("Invalid stage count")
        # The original counts use QPC ticks. Rounding to microseconds can move
        # a marker across a boundary. Suppress the timing when counts disagree.
        first = []
        for name in ("present", "callback"):
            events = selected[name]
            first.append(events[0] - start if events and len(events) == gap["counts"][name] else None)
        spans = [None] * len(SPANS)
        if all(c == len(selected[k]) == 1 for k, c in zip(ORDER, counts)):
            stamps = [start, *(selected[k][0] for k in ORDER), end]
            deltas = [b - a for a, b in zip(stamps, stamps[1:])]
            if min(deltas) >= 0:
                spans = deltas
        yield [duration, int(gap["at_turn"]), *first, *counts, *spans]


def rows(run, doc):
    for meta, row in zip(observations(run, doc), doc["rows"]):
        s = row["scroll"]
        p = s["presents"]
        values = intervals(s["pipeline"], p["calls"], p["at_least_50ms"])
        for i, record in enumerate(values, 1):
            yield [run, meta[1], row["mode"], i, *record]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(FIELDS)
    for path in args.files:
        writer.writerows(rows(path.stem, json.loads(path.read_text(encoding="utf8"))))


if __name__ == "__main__":
    main()
