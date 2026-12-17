"""Correlate application-CPU cycle counters and move acknowledgements with long gaps."""
from bisect import bisect_left
import ctypes as c
import statistics

from phases import Probe
from presents import ticks


class Moves:
    """Wrap a verified test phone's touch commands during one clocked drag."""

    def __init__(self, q, probe: Probe):
        self.q = q
        self.handles = probe.threads[:-1]  # exclude SEP
        self.read = probe.api.QueryThreadCycleTime
        self.read.argtypes = (c.c_void_p, c.POINTER(c.c_uint64))
        self.frequency = probe.frequency
        self.value = c.c_uint64()
        self.samples = []

    def touch(self, x, y, *button):
        if button:
            return self.q.touch(x, y, *button)
        start = ticks()
        result = self.q.touch(x, y)
        stop = ticks()
        values = []
        for handle in self.handles:
            if not self.read(handle, c.byref(self.value)):
                raise c.WinError(c.get_last_error())
            values.append(self.value.value)
        self.samples.append((start, stop, ticks(), values))
        return result

    def report(self, begin, pipeline):
        def us(t):
            return ((t - begin) * 1_000_000 + self.frequency // 2) // self.frequency

        return summarize([(us(a), us(b), us(c), counts) for a, b, c, counts in self.samples], pipeline)


def summarize(samples, pipeline):
    """Use pairs of complete samples. Skip pairs straddling a long gap boundary."""
    queue = pipeline["queue_us"]
    gaps = []
    for item in pipeline["gaps"]:
        start = item["start_us"]
        i = bisect_left(queue, start)
        if i + 1 >= len(queue) or queue[i] != start or (gaps and start < gaps[-1][1]):
            raise ValueError("Unordered or missing gap")
        gaps.append((start, queue[i+1]))
    if len(samples) < 2 or not queue:
        raise ValueError("Need at least two samples and a presentation")
    width = len(samples[0][3])
    for a, b, end, counts in samples:
        if not 0 <= a <= b <= end or not width or len(counts) != width:
            raise ValueError("Invalid sample timing or thread count")
    # Compare samples within gaps to samples between gaps during this same drag.
    # A pair starts before its first command and ends after the final counter.
    groups = {"inside": [], "outside": []}
    pos = skipped = 0
    for (a, _, t0, left), (b, ack, t1, right) in zip(samples, samples[1:]):
        diff = [r - l for l, r in zip(left, right)]
        if min(diff) < 0 or b < t0 or t1 <= t0:
            raise ValueError("Nonmonotonic measurements")
        while pos < len(gaps) and gaps[pos][1] <= a:
            pos += 1
        if a < queue[0] or t1 > queue[-1]:
            skipped += 1
            continue
        group = "outside"
        if pos < len(gaps) and t1 > gaps[pos][0]:
            if a < gaps[pos][0] or t1 > gaps[pos][1]:
                skipped += 1
                continue
            group = "inside"
        groups[group].append((t1-t0, sum(diff), max(diff), ack-b))

    def stats(rows):
        if not rows:
            return dict(pairs=0)
        span, total, busiest, acknowledgements = zip(*rows)
        elapsed = sum(span)
        return dict(pairs=len(rows), covered_us=elapsed,
                    cycles_per_us=round(sum(total)/elapsed, 2),
                    max_thread_cycles_per_us=round(sum(busiest)/elapsed, 2),
                    median_ack_us=statistics.median(acknowledgements),
                    p95_ack_us=sorted(acknowledgements)[(95*len(rows)-1)//100])

    return dict(threads=width, moves=len(samples), excluded_pairs=skipped,
                longest_ack_us=max(b-a for a, b, _, _ in samples),
                longest_read_us=max(t-b for _, b, t, _ in samples),
                **{name: stats(rows) for name, rows in groups.items()})
