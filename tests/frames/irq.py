"""Align host timer and interrupt events with a Settings swipe, using relative times."""
import argparse
import csv
import json
from pathlib import Path
import statistics
import sys

import fifo
import stores
from stores import stages

FIELDS = ("trial position turn_ms lead_ms sent skipped gap_us window start_us duration_us "
          "callbacks late_min_ns late_p50_ns late_max_ns "
          "ppi_edges ppi_acks ppi_matched ppi_max_us ppi_overlap_us "
          "spi_edges spi_acks spi_matched spi_max_us spi_overlap_us "
          "dispatch_edges dispatch_matched dispatch_max_us dispatch_overlap_us").split()


def check(kind, cpu):
    if (not 1 <= fifo.natural(kind) <= 8 or fifo.natural(cpu) > 255
            or (kind in (4, 5, 7)) != (cpu == 255)):
        raise ValueError("Unexpected interrupt marker")


def decode(data, initial, frequency, begin, end):
    """Keep virtual deadline errors separate from the common QPC time base."""
    freq, count = stages.header(data)
    if (len(data) != stages.SIZE or stages.HEADER.unpack_from(data)[1] != 1
            or freq != frequency or begin >= end
            or not 0 <= initial <= count < initial + stages.CAPACITY):
        raise ValueError("Invalid interrupt capture")

    def record(i):
        if i >= count:
            raise ValueError("Missing deadline error")
        pos = stages.HEADER.size + i % stages.CAPACITY * stages.RECORD.size
        tick, stamp = stages.RECORD.unpack_from(data, pos)
        if stamp >> 16 != i + 1:
            raise ValueError("Uncommitted interrupt record")
        return tick, stamp & 255, (stamp >> 8) & 255

    events = []
    i = initial
    while i < count:
        tick, kind, cpu = record(i)
        if not tick:
            raise ValueError("Missing timestamp")
        check(kind, cpu)
        i += 1
        error = None
        if kind == 8:
            value, tag, owner = record(i)
            if tag != 9 or owner != cpu:
                raise ValueError("Invalid deadline error")
            error = value if value < 1 << 63 else value - (1 << 64)
            i += 1
        if begin <= tick < end:
            events.append((tick, kind, cpu, error))
    events.sort(key=lambda event: event[0])
    return [[((t-begin)*1_000_000 + freq//2)//freq, kind, cpu, error]
            for t, kind, cpu, error in events]


def latencies(events, start, end, rise, accept, cancel=None):
    """Count a pair only when the two endpoints fall inside the window.

    Track the observed time pending even across a window boundary or merged
    assertions. On this machine the graphics input is pulsed, so its falling
    edge does not cancel delivery. The per-CPU virtual timer is level-triggered.
    """
    pending = {}
    waits = []
    edges = acks = overlap = 0
    for t, kind, cpu, _ in events:
        if t >= end:
            break
        if kind not in (rise, accept, cancel):
            continue
        key = cpu if rise == 1 else 0
        if kind == rise:
            edges += t >= start
            first, _ = pending.get(key, (t, False))
            pending[key] = (first, key in pending)
        else:
            acks += kind == accept and t >= start
            if key in pending:
                first, merged = pending.pop(key)
                overlap = max(overlap, t - max(first, start))
                if kind == accept and not merged and first >= start:
                    waits.append(t - first)
    for first, _ in pending.values():
        overlap = max(overlap, end - max(start, first))
    return dict(edges=edges, acks=acks, matched=len(waits), max_us=max(waits, default=None),
                overlap_us=overlap)


def dispatches(events, start, end):
    """Every host callback queues its own pulse, even while another is pending.

    Without IDs we can time only isolated requests. Track the entire busy
    interval for overlapping requests until every observed pulse has arrived.
    """
    depth = edges = overlap = 0
    waits = []
    for t, kind, _, _ in events:
        if t >= end:
            break
        if kind == 7:
            edges += t >= start
            if not depth:
                first = t
            depth += 1
            isolated = depth == 1
        elif kind == 4 and depth:
            depth -= 1
            if not depth:
                overlap = max(overlap, t - max(first, start))
                if isolated and first >= start:
                    waits.append(t - first)
    if depth:
        overlap = max(overlap, end - max(first, start))
    return dict(edges=edges, matched=len(waits), max_us=max(waits, default=None),
                overlap_us=overlap)


def stats(events, start, end):
    late = [error for t, kind, _, error in events if kind == 8 and start <= t < end]
    out = dict(callbacks=len(late), late_min_ns=min(late, default=None),
               late_p50_ns=statistics.median(late) if late else None,
               late_max_ns=max(late, default=None))
    for name, codes in (("ppi", (1, 3, 2)), ("spi", (4, 6))):
        values = latencies(events, start, end, *codes)
        out.update({name + "_" + k: v for k, v in values.items()})
    out.update({"dispatch_" + k: v for k, v in dispatches(events, start, end).items()})
    return out


def summarize(data):
    base = stores.summarize(data)
    events = data["trace"]["irq_us"]
    previous = 0
    for t, kind, cpu, error in events:
        check(kind, cpu)
        if (fifo.natural(t) < previous or (kind != 8 and error is not None)
                or (kind == 8 and (type(error) is not int or not -(1<<63) <= error < 1<<63))):
            raise ValueError("Invalid interrupt timeline")
        previous = t
    if not events:
        raise ValueError("Empty interrupt capture")
    start, size = base["start_us"], base["duration_us"]
    attempts, _ = stores.paths(data["trace"]["stores_us"], start, start + size)
    points = [start, *(t for t, _ in attempts), start + size]
    quiet, left = max((b-a, a) for a, b in zip(points, points[1:]))
    at = base["turn_ms"] * 1000
    row = {k: base[k] for k in ("trial", "position", "turn_ms", "lead_ms", "sent", "skipped")}
    for label, a, length in (("gap", start, size), ("quiet", left, quiet),
                             ("control", at-200000, 120000), ("return", at-80000, 120000)):
        if a < 0 or length <= 0:
            raise ValueError("Invalid time window")
        yield dict(row, window=label, gap_us=size, start_us=a, duration_us=length,
                   **stats(events, a, a+length))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    with args.capture.open(encoding="ascii") as f:
        results = [r for line in f for r in summarize(json.loads(line))]
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)


if __name__ == "__main__":
    main()
