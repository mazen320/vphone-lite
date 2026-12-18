"""Export 50 ms renderer gaps or per-drag CPU activity from a completed --stages series."""
import argparse
from bisect import bisect_left
import csv
import json
import math
from pathlib import Path
import sys

from export import observations

# One previous swapchain return, followed by one new path to the next queue call.
ORDER = ("returned", "present", "ready", "signal", "callback", "acquire", "acquired",
         "committed", "scheduled")
SPANS = ("previous_return", "before_request", "display_wait", "frame_setup", "dispatch",
         "wake", "get_image", "encode", "schedule", "to_queue")
FIFO_ORDER = ORDER[:1] + ("command", "dependencies", "enqueued") + ORDER[1:]
PACING_ORDER = FIFO_ORDER + ("first_encode", "redraw")
FIFO_SPANS = SPANS[:1] + ("before_command", "dependency_wait", "stamp_publish", "before_present") + SPANS[2:]
FIELDS = (["run", "round", "scheduling", "gap", "duration_us", "at_turn",
           "first_request_us", "first_callback_us"] +
          [key + "_count" for key in ORDER] + [key + "_us" for key in SPANS])
FIFO_FIELDS = (FIELDS[:8] + ["first_command_us"] + [key + "_count" for key in FIFO_ORDER] +
               [key + "_us" for key in FIFO_SPANS])
ACTIVITY = ("threads", "moves", "excluded_pairs", "longest_ack_us", "longest_read_us")
GROUP = ("pairs", "covered_us", "cycles_per_us", "max_thread_cycles_per_us",
         "median_ack_us", "p95_ack_us")
ACTIVITY_FIELDS = (["run", "round", "scheduling", "gaps_50", *ACTIVITY] +
                   [side + "_" + key for side in ("inside", "outside") for key in GROUP])


def times(values, expected):
    if (len(values) != expected or any(type(t) is not int or t < 0 for t in values)
            or any(b < a for a, b in zip(values, values[1:]))):
        raise ValueError("Expected ordered nonnegative timestamps")
    return values


def intervals(pipeline, calls, long_count, fifo=False):
    order = FIFO_ORDER if fifo else ORDER
    version = pipeline["version"]
    # Version 3 adds pacing counters outside the ordered display command path.
    schema = PACING_ORDER if version == 3 else order
    if (type(version) is not int or version not in ((2, 3) if fifo else (1,))
            or set(pipeline["counts"]) != set(schema) or set(pipeline["stages_us"]) != set(schema)
            or len(pipeline["gaps"]) != long_count):
        raise ValueError("Invalid renderer report")
    queue = times(pipeline["queue_us"], calls)
    stages = {k: times(pipeline["stages_us"][k], counter(pipeline["counts"], k)) for k in schema}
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
        if (set(gap["counts"]) != set(schema)
                or any(counter(gap["counts"], k) > len(stages[k]) for k in schema)):
            raise ValueError("Invalid stage count")
        counts = [gap["counts"][k] for k in order]
        # The original counts use QPC ticks. Rounding to microseconds can move
        # a marker across a boundary. Suppress the timing when counts disagree.
        first = []
        for name in (("present", "callback", "command") if fifo else ("present", "callback")):
            events = selected[name]
            first.append(events[0] - start if events and len(events) == gap["counts"][name] else None)
        spans = [None] * (len(order) + 1)
        if all(c == len(selected[k]) == 1 for k, c in zip(order, counts)):
            stamps = [start, *(selected[k][0] for k in order), end]
            deltas = [b - a for a, b in zip(stamps, stamps[1:])]
            if min(deltas) >= 0:
                spans = deltas
        yield [duration, int(gap["at_turn"]), *first, *counts, *spans]


def counter(data, key):
    value = data.get(key)
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected a nonnegative integer for {key}")
    return value


def activity_values(scroll):
    """Keep both populations on one row, even for a drag without long gaps."""
    data = scroll.get("activity")
    if not isinstance(data, dict):
        raise ValueError("Expected a measured --activity round")
    threads, moves, excluded, longest, read = [counter(data, k) for k in ACTIVITY]
    if not threads or moves < 2 or moves != counter(scroll, "input_events"):
        raise ValueError("Invalid thread or move count")
    pipeline = scroll["pipeline"]
    queue = pipeline["queue_us"]
    # intervals() has validated the gap boundaries. As in activity.py, use the
    # rounded queue stamps themselves to avoid one-microsecond duration errors.
    inside = sum(queue[bisect_left(queue, g["start_us"]) + 1] - g["start_us"]
                 for g in pipeline["gaps"])
    values = [len(pipeline["gaps"]), threads, moves, excluded, longest, read]
    accounted = excluded
    for side, available in (("inside", inside), ("outside", queue[-1] - queue[0] - inside)):
        group = data.get(side)
        if not isinstance(group, dict):
            raise ValueError("Expected both activity groups")
        pairs = counter(group, "pairs")
        accounted += pairs
        if not pairs:
            if any(k in group for k in GROUP[1:]):
                raise ValueError("Unexpected measurements without sample pairs")
            values.extend([0] + [None] * (len(GROUP) - 1))
            continue
        covered = counter(group, "covered_us")
        p95 = counter(group, "p95_ack_us")
        total, peak, median = (group.get(k) for k in GROUP[2:5])
        if (any(type(v) not in (int, float) or not math.isfinite(v) or v < 0
                for v in (total, peak, median))
                or not pairs <= covered <= available or not median <= p95 <= min(longest, covered)
                or peak > total or total > threads * (peak + 0.005) + 0.005):
            raise ValueError("Inconsistent CPU rates, coverage or acknowledgements")
        values.extend([pairs, covered, total, peak, median, p95])
    if accounted != moves - 1:
        raise ValueError("Activity pairs do not match the move count")
    return values


def rows(run, doc, activity=False, fifo=False):
    for meta, row in zip(observations(run, doc), doc["rows"]):
        s = row["scroll"]
        p = s["presents"]
        values = intervals(s["pipeline"], counter(p, "calls"), counter(p, "at_least_50ms"), fifo)
        if activity:
            if p["calls"] < 2:
                raise ValueError("Expected at least two queue calls")
            list(values)  # Validate the stage trace even though no per-gap rows are written.
            yield [run, meta[1], row["mode"], *activity_values(s)]
            continue
        for i, record in enumerate(values, 1):
            yield [run, meta[1], row["mode"], i, *record]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fifo", action="store_true", help="Require version 2 or 3 display command markers")
    parser.add_argument("--activity", action="store_true",
                        help="Export one row per --activity drag, comparing pairs inside and outside long gaps")
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(ACTIVITY_FIELDS if args.activity else FIFO_FIELDS if args.fifo else FIELDS)
    version = None
    for path in args.files:
        doc = json.loads(path.read_text(encoding="utf8"))
        for row in doc["rows"]:
            current = row["scroll"]["pipeline"]["version"]
            if version is not None and current != version:
                raise ValueError("Use a single renderer trace version per export")
            version = current
        writer.writerows(rows(path.stem, doc, args.activity, args.fifo))


if __name__ == "__main__":
    main()
