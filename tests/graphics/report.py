"""Summarize reims-vgpu stats and optional per-device work deltas from a local log."""
import argparse
import json
import math
import re
import statistics
from collections import Counter


# Each statistic covers the previous reporting interval, typically one second.
# A missing gap means there hasn't yet been a present. A zero rate is meaningful.
STATS = re.compile(
    rb"reims-vgpu stats: port (?P<port>[0-9]+): "
    rb"guest (?P<guest>[0-9]+\.[0-9]+)/s, max gap (?:(?P<guest_gap>[0-9]+\.[0-9]+) ms|-)"
    rb"(?:; window (?P<window>[0-9]+\.[0-9]+)/s, max gap (?:(?P<window_gap>[0-9]+\.[0-9]+) ms|-)"
    rb"; window GPU (?:(?P<gpu>[0-9]+\.[0-9]+) ms avg, (?P<gpu_max>[0-9]+\.[0-9]+) ms max|-))?$"
)
WORK = re.compile(rb"reims-vgpu work [0-9a-f]+:(.+)$")
FIELDS = (
    "variants_taken_back", "variant_pipelines_made", "shader_modules_made",
    "shader_modules_shared", "pipeline_layouts_made", "pipelines_linked",
    "linked_pipelines_shared", "render_pipeline_create_nanos", "compute_pipeline_create_nanos",
    "shader_cache_read_nanos", "shader_cache_write_nanos", "shader_cache_writes_on_thread",
)
DELTA = re.compile(rb"\b(" + b"|".join(key.encode() for key in FIELDS) + rb") \+([0-9]+)\b")


def lines(source, offset, stop):
    """Read only complete records inside [offset, stop), ignoring partial tails."""
    source.seek(0, 2)
    length = source.tell()
    if stop is None:
        stop = length
    if not (0 <= offset <= stop <= length):
        raise ValueError("Check byte offsets. The log may have rotated.")
    source.seek(max(0, offset - 1))
    discard = bool(offset and source.read(1) != b"\n")
    while source.tell() < stop:
        part = source.readline(min(256 * 1024, stop - source.tell()))
        if not part:
            break
        if not discard and part.endswith(b"\n"):
            yield part.rstrip(b"\r\n")
        discard = not part.endswith(b"\n")


def pacing(rates, peaks):
    if not rates:
        return None
    return {
        "samples": len(rates),
        "mean_fps": round(statistics.mean(rates), 2),
        "median_fps": round(statistics.median(rates), 2),
        "lowest_fps": min(rates),
        "p95_interval_max_gap_ms": sorted(peaks)[math.ceil(len(peaks) * .95) - 1] if peaks else None,
        "longest_gap_ms": max(peaks, default=None),
        "intervals_gap_over_50ms": sum(p > 50 for p in peaks),
        "intervals_with_gap": len(peaks),
    }


def summarize(source, offset=0, stop=None, port=0):
    samples = []
    totals = Counter()
    count = 0
    for line in lines(source, offset, stop):
        frame = STATS.search(line)
        if frame and int(frame["port"]) == port:
            samples.append(frame)
            continue
        work = WORK.search(line)
        if work:
            count += 1
            for field, value in DELTA.findall(work[1]):
                totals[field.decode("ascii")] += int(value)

    def values(field):
        return [float(record[field]) for record in samples if record[field] is not None]

    gpu = values("gpu")
    return {
        "port": port,
        "guest": pacing(values("guest"), values("guest_gap")),
        "window": pacing(values("window"), values("window_gap")),
        "window_gpu": {
            "samples": len(gpu),
            "mean_of_interval_means_ms": round(statistics.mean(gpu), 3),
            "max_ms": max(values("gpu_max")),
        } if gpu else None,
        "work_reports": count,
        "work_deltas_all_devices": {field: totals[field] for field in FIELDS} if count else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", help="Local qemu.err.log")
    parser.add_argument("--port", type=int, default=0, help="Display port (default 0)")
    parser.add_argument("--offset", type=int, default=0, help="Start byte, inclusive")
    parser.add_argument("--stop", type=int, help="End byte, exclusive")
    args = parser.parse_args()
    try:
        with open(args.log, "rb") as source:
            summary = summarize(source, args.offset, args.stop, args.port)
    except OSError:
        parser.error("Cannot open the log for reading.")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(summary, indent=2, allow_nan=False))
    if not summary["guest"] and not summary["work_reports"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
