"""Measure graphics doorbell writes surrounding the worst return interval."""
import argparse
import csv
import json
from pathlib import Path
import sys

import fifo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phone"))
import stages


FIELDS = ("trial position turn_ms lead_ms sent skipped start_us duration_us "
          "first_kick_us wake_request_us first_attempt_us no_attempt_us recompiles stores max_wait_us sum_wait_us "
          "display_attempt_us display_prepare_us display_wait_us display_dispatch_us").split()


def decode(data, initial, frequency, begin, end):
    """Sort by original QPC ticks before rounding to the renderer's time base."""
    freq, count = stages.header(data)
    if (len(data) != stages.SIZE or stages.HEADER.unpack_from(data)[1] != 1
            or freq != frequency or begin >= end
            or not 0 <= initial <= count < initial + stages.CAPACITY):
        raise ValueError("Missing or overwritten store capture")
    events = []
    for i in range(initial, count):
        pos = stages.HEADER.size + i % stages.CAPACITY * stages.RECORD.size
        tick, stamp = stages.RECORD.unpack_from(data, pos)
        kind = stamp & 255
        if not tick or stamp >> 16 != i + 1 or not 1 <= kind <= 5:
            raise ValueError("Invalid or uncommitted store record")
        if begin <= tick < end:
            events.append((tick, kind, (stamp >> 8) & 255))
    events.sort(key=lambda e: e[0])
    return [[((t-begin) * 1_000_000 + freq//2) // freq, kind, cpu] for t, kind, cpu in events]


def paths(events, start, stop):
    """Match per-CPU operations. Reject partial paths touching the measured window."""
    pending = {}
    complete = []
    attempts = []
    last = 0
    for t, kind, cpu in events:
        if fifo.natural(t) < last or fifo.natural(cpu) > 255 or not 1 <= fifo.natural(kind) <= 5:
            raise ValueError("Invalid store timeline")
        last = t
        if kind <= 2:
            if pending.get(cpu):
                raise ValueError("Interrupted store")
            if start <= t < stop:
                attempts.append((t, kind))
            # A recompile exits the instruction helper. Never assume the next
            # store is the same operation, even on the same CPU.
            pending[cpu] = [] if kind == 1 else [t]
        else:
            if cpu not in pending and t < start:
                # A store can begin before tracing. A leading fragment ending
                # before the window cannot contribute to the measured wait.
                if kind == 5:
                    pending[cpu] = []
                continue
            path = pending.get(cpu, [])
            if len(path) != kind - 2:
                raise ValueError("Missing or reordered store phase")
            path.append(t)
            if kind == 5:
                if path[0] < stop and t >= start:
                    complete.append(path)
                pending[cpu] = []
    if any(p and p[0] < stop for p in pending.values()):
        raise ValueError("Incomplete store across measurement")
    if not events:
        raise ValueError("No observed graphics writes in trace")
    return attempts, complete


def summarize(data):
    summary = fifo.summarize(data)
    start = summary["start_us"]
    stop = start + summary["duration_us"]
    attempts, complete = paths(data["trace"]["stores_us"], start, stop)
    row = {k: summary[k] for k in FIELDS if k in summary}
    row["stores"] = len(complete)
    row["recompiles"] = sum(kind == 1 for _, kind in attempts)
    if attempts:
        row["first_attempt_us"] = attempts[0][0] - start
    points = [start, *(t for t, _ in attempts), stop]
    row["no_attempt_us"] = max(b - a for a, b in zip(points, points[1:]))
    waits = [max(0, min(c, stop) - max(b, start)) for _, b, c, _ in complete]
    row["max_wait_us"] = max(waits, default=0)
    row["sum_wait_us"] = sum(waits)
    if "wake_request_us" in row:
        kick = start + row["wake_request_us"]
        # The renderer records its request synchronously inside the MMIO call.
        # Adjacent calls may share a rounded microsecond. Omit ambiguous matches.
        matching = [path for path in complete if path[2] <= kick <= path[3]]
        if len(matching) == 1:
            a, b, c, _ = matching[0]
            row.update(display_attempt_us=a-start, display_prepare_us=b-a,
                       display_wait_us=c-b, display_dispatch_us=kick-c)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    with args.capture.open(encoding="ascii") as f:
        rows = [summarize(json.loads(line)) for line in f]
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
