"""Measure launch phases on Windows or export numerical timings from tap.py --phases."""
import argparse
from contextlib import ExitStack
import csv
import ctypes as c
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
import time

import presents
from topology import MODES, TAP_MODES


def cpu_threads(q):
    """The pinned vresearch101 machine puts the SEP at index smp.cpus."""
    smp = q.cmd("qom-get", path="/machine", property="smp")["return"]
    cpus = q.cmd("query-cpus-fast")["return"]
    n = smp["cpus"]
    if (type(n) is not int or n < 1 or smp["maxcpus"] != n + 1 or len(cpus) != n + 1
            or sorted(row["cpu-index"] for row in cpus) != list(range(n + 1))):
        raise ValueError("Expected the application CPUs and one SEP")
    ids = [row["thread-id"] for row in sorted(cpus, key=lambda row: row["cpu-index"])]
    if any(type(t) is not int or not 0 < t <= 0xffffffff for t in ids) or len(set(ids)) != n + 1:
        raise ValueError("Expected distinct CPU threads")
    return ids


def kernel():
    api = c.WinDLL("kernel32", use_last_error=True)
    for fn in (api.OpenThread, api.OpenProcess):
        fn.argtypes = [c.c_ulong, c.c_int, c.c_ulong]
        fn.restype = c.c_void_p
    for fn in (api.GetProcessTimes, api.GetThreadTimes):
        fn.argtypes = [c.c_void_p] + [c.POINTER(c.c_uint64)] * 4
    api.GetProcessIdOfThread.argtypes = [c.c_void_p]
    api.GetProcessIdOfThread.restype = c.c_ulong
    api.CloseHandle.argtypes = [c.c_void_p]
    return api


@dataclass(frozen=True)
class Mark:
    source: object
    monotonic: float
    tick: int
    total: int
    threads: tuple
    count: int
    generated: tuple = None


def interval(before, after):
    """Summarize before closing the probe. Complete Vulkan calls only."""
    probe = before.source
    if (probe is not after.source or not probe.view or after.count < before.count
            or len(before.threads) != len(after.threads)):
        raise ValueError("Expected ordered marks from the same open probe")
    data = presents.read_ring(probe.view)
    freq, version, calls = presents.checked_calls(data, before.count, before.tick, after.tick)
    if freq != probe.frequency or presents.header(data)[1] < after.count:
        raise ValueError("Unexpected frame clock or counter")
    elapsed = (after.tick - before.tick) / freq
    total = after.total - before.total
    delta = [b - a for a, b in zip(before.threads, after.threads)]
    if min(total, *delta) < 0:
        raise ValueError("CPU time decreased")
    sep = delta.pop()
    active = sum(delta)
    # Windows CPU counters use 100 ns units. Separate samples can straddle an
    # accounting update, so expose any shortfall instead of reporting negative work.
    other = total - active - sep
    result = dict(elapsed_s=round(elapsed, 6), vcpus=len(delta),
                  cpu_s=total / 1e7, vcpu_s=active / 1e7, sep_s=sep / 1e7,
                  other_cpu_s=max(other, 0) / 1e7, cpu_skew_s=max(-other, 0) / 1e7,
                  vcpu_cores=round(active / 1e7 / elapsed, 4),
                  busiest_vcpu_fraction=round(max(delta) / 1e7 / elapsed, 4))

    def ms(ticks):
        return round(ticks * 1000 / freq, 3)

    starts = [start for start, _, _ in calls]
    gaps = sorted(b - a for a, b in zip(starts, starts[1:]))
    costs = [end - start for start, end, _ in calls]
    # Without a complete call both boundary delays cover the same censored phase.
    result.update(layer_version=version, calls=len(calls),
                  first_ms=ms((starts[0] if starts else after.tick) - before.tick),
                  tail_ms=ms(after.tick - (starts[-1] if starts else before.tick)),
                  interval_p95_ms=ms(gaps[(95 * len(gaps) - 1) // 100]) if gaps else None,
                  interval_max_ms=ms(gaps[-1]) if gaps else None,
                  present_total_ms=ms(sum(costs)), present_max_ms=ms(max(costs)) if costs else None)
    if before.generated is not None or after.generated is not None:
        import translation
        if (before.generated is None or after.generated is None
                or len(before.generated) != len(before.threads)):
            raise ValueError("Mismatched translation counter marks")
        result.update(translation.interval(before.generated, after.generated, freq))
    return result


class Probe(ExitStack):
    """One per verified phone. Take marks on one thread, then analyze off the timed path."""
    interval = staticmethod(interval)

    def __init__(self, pid, q, *, translations=False):
        super().__init__()
        ids = cpu_threads(q)
        self.api = api = kernel()
        self.values = [c.c_uint64() for _ in range(4)]
        self.args = tuple(c.byref(t) for t in self.values)

        def retain(handle):
            if not handle:
                raise c.WinError(c.get_last_error())
            self.callback(api.CloseHandle, handle)
            return handle

        try:
            self.process = retain(api.OpenProcess(0x1000, False, pid))  # QUERY_LIMITED_INFORMATION
            self.threads = [retain(api.OpenThread(0x0800, False, tid)) for tid in ids]
            if any(api.GetProcessIdOfThread(h) != pid for h in self.threads):
                raise RuntimeError("Unexpected CPU thread owner")
            self.view = self.enter_context(presents.mapped_ring(pid))
            self.callback(setattr, self, "view", None)
            self.frequency, _ = presents.header(presents.read_ring(self.view))
            frequency = c.c_int64()
            if not api.QueryPerformanceFrequency(c.byref(frequency)) or frequency.value != self.frequency:
                raise ValueError("Unexpected frame clock frequency")
            self.translator = None
            if translations:
                import translation
                self.translator = self.enter_context(translation.mapping(pid, self.frequency))
        except BaseException:
            self.close()
            raise

    def _cpu(self, query, handle):
        if not query(handle, *self.args):
            raise c.WinError(c.get_last_error())
        return self.values[2].value + self.values[3].value

    def snapshot(self):
        if not self.view:
            raise RuntimeError("Closed phase probe")
        # Mark the count just before QPC. The interval filter drops earlier
        # calls and checks for overwrites when the ring is copied later.
        count = presents.HEADER.unpack(c.string_at(self.view, presents.HEADER.size))[-1]
        now, tick = time.monotonic(), presents.ticks()
        total = self._cpu(self.api.GetProcessTimes, self.process)
        threads = tuple(self._cpu(self.api.GetThreadTimes, h) for h in self.threads)
        generated = None
        if self.translator is not None:
            import translation
            generated = translation.snapshot(self.translator, len(threads))
        return Mark(self, now, tick, total, threads, count, generated)


FIELDS = ("elapsed_s vcpus vcpu_cores busiest_vcpu_fraction cpu_s vcpu_s sep_s other_cpu_s "
          "cpu_skew_s layer_version calls first_ms tail_ms interval_p95_ms interval_max_ms "
          "present_total_ms present_max_ms").split()


def export_fields(translations):
    if translations:
        import translation
        return FIELDS + list(translation.FIELDS)
    return FIELDS


def observations(run, doc, *, translations=False):
    """Keep missed milestones and empty intervals visible. Ignore all other fields."""
    if not run.isascii() or not run[:1].isalpha() or not run.replace("-", "").isalnum():
        raise ValueError("Choose a simple run label")
    if "traffic_hz" in doc:
        raise ValueError("Use traffic.py to export sampled trials separately")
    app = doc.get("app", "settings")
    if app not in ("settings", "calendar", "notes"):
        raise ValueError("Unknown application")
    if translations and doc.get("translations") is not True:
        raise ValueError("Use tap.py --phases --translations")
    fields = export_fields(translations)
    action = "scroll" if app == "settings" else "button"
    order = doc["order"]
    if not order or set(order).difference(TAP_MODES) or len(doc["rows"]) != len(order):
        raise ValueError("Expected a completed tap test")
    if "phases" not in doc["warmup"]:
        raise ValueError("Use tap.py --phases")
    for i, row in enumerate(doc["rows"], 1):
        mode = MODES[order[i - 1]]
        if row["mode"] != mode:
            raise ValueError("Unexpected scheduling order")
        for phase, key in (("change", "change_s"), ("content", "content_s"),
                           (action, action + "_confirmed_s")):
            stats = row.get("phases", {}).get(phase)
            values = [row[key]] + ([stats[k] for k in fields] if stats is not None else [None] * len(fields))
            if any(v is not None and (type(v) not in (int, float) or not math.isfinite(v) or v < 0)
                   for v in values):
                raise ValueError("Expected nonnegative numerical measurements")
            yield [run, i, mode, phase, *values]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--translations", action="store_true", help="Require and include translation counters")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["run", "round", "scheduling", "phase", "from_press_s", *export_fields(args.translations)])
    for path in args.files:
        doc = json.loads(path.read_text(encoding="utf8"))
        writer.writerows(observations(path.stem, doc, translations=args.translations))


if __name__ == "__main__":
    main()
