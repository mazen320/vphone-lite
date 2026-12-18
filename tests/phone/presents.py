"""Read the test layer's QPC ring, keeping only aggregate timings."""
import ctypes as c
from contextlib import contextmanager
import math
import struct

HEADER = struct.Struct("<qIIq")
RECORD = struct.Struct("<qqiI")
CAPACITY = 16384
SIZE = HEADER.size + CAPACITY * RECORD.size
SUBOPTIMAL = 1000001003  # VK_SUBOPTIMAL_KHR


def ticks():
    result = c.c_int64()
    if not c.windll.kernel32.QueryPerformanceCounter(c.byref(result)):
        raise c.WinError()
    return result.value


@contextmanager
def mapped_ring(pid):
    """Keep a read-only mapping open across repeated measurements."""
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenFileMappingW.argtypes = [c.c_ulong, c.c_int, c.c_wchar_p]
    kernel.OpenFileMappingW.restype = c.c_void_p
    kernel.MapViewOfFile.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_ulong, c.c_size_t]
    kernel.MapViewOfFile.restype = c.c_void_p
    kernel.UnmapViewOfFile.argtypes = [c.c_void_p]
    kernel.CloseHandle.argtypes = [c.c_void_p]
    read = 4  # FILE_MAP_READ
    handle = kernel.OpenFileMappingW(read, 0, f"Local\\VPhoneLiteFrames-{int(pid)}")
    if not handle:
        raise RuntimeError("No Vulkan timing layer for this emulator. See tests/frames.") from c.WinError(c.get_last_error())
    try:
        view = kernel.MapViewOfFile(handle, read, 0, 0, SIZE)
        if not view:
            raise c.WinError(c.get_last_error())
        try:
            yield view
        finally:
            kernel.UnmapViewOfFile(view)
    finally:
        kernel.CloseHandle(handle)


def read_ring(view):
    for _ in range(8):
        before = c.string_at(view, HEADER.size)
        buf = c.string_at(view, SIZE)
        if before == buf[:HEADER.size] == c.string_at(view, HEADER.size):
            return buf
    raise RuntimeError("Could not read consistent frame counters")


def snapshot(pid):
    with mapped_ring(pid) as view:
        return read_ring(view)


def header(data):
    freq, version, capacity, count = HEADER.unpack_from(data)
    if len(data) != SIZE or version not in (1, 2) or capacity != CAPACITY or freq <= 0 or count < 0:
        raise ValueError("Unexpected frame counter format")
    return freq, count


def checked_calls(data, initial, begin, end):
    """Select complete calls in a single stream, including short or idle phases."""
    freq, count = header(data)
    if initial < 0 or count < initial or count - initial >= CAPACITY or end <= begin:
        raise ValueError("Incomplete or overwritten frame trace")
    rows = []
    stream = None
    version = HEADER.unpack_from(data)[1]
    for i in range(initial, count):
        offset = HEADER.size + (i % CAPACITY) * RECORD.size
        t0, t1, result, generation = RECORD.unpack_from(data, offset)
        if not begin <= t0 < end or t1 > end:
            continue
        if stream is None:
            stream = generation if version == 2 else 1
        if (result not in (0, SUBOPTIMAL) or not generation or generation != stream
                or t1 < t0 or (rows and t0 < rows[-1][1])):
            raise ValueError("Expected one successful non-overlapping Vulkan presentation stream")
        rows.append((t0, t1, result))
    return freq, version, rows


def boundary_stats(drags):
    """Keep partial intervals visible even if presentation stopped during a drag."""
    result = {}
    for key in ("first_ms", "tail_ms"):
        values = [drag[key] for drag in drags]
        result[f"max_{key}"] = max(values)
        result[key.removesuffix("_ms") + "_at_least_50ms"] = sum(t >= 50 for t in values)
    return result


def summarize(data, initial, begin, end, clocked, leg_ms=500):
    freq, version, rows = checked_calls(data, initial, begin, end)
    if len(rows) < 2:
        raise ValueError("No usable presentation intervals")

    def ms(delta):
        return round(delta * 1000 / freq, 3)

    def distribution(values):
        ordered = sorted(values)
        return {f"p{p}": ms(ordered[math.ceil(p * len(values) / 100) - 1]) for p in (50, 95, 99)} | {
            "max": ms(ordered[-1])}

    intervals = [b[0] - a[0] for a, b in zip(rows, rows[1:])]
    costs = [t1 - t0 for t0, t1, _ in rows]
    outside = [delta-cost for delta, cost in zip(intervals, costs)]
    long = [i for i, delta in enumerate(intervals) if 20 * delta >= freq]
    result = dict(layer_version=version, calls=len(rows), suboptimal=sum(code == SUBOPTIMAL for _, _, code in rows),
                  first_ms=ms(rows[0][0] - begin), tail_ms=ms(end - rows[-1][0]),
                  interval_ms=distribution(intervals), in_present_ms=distribution(costs),
                  outside_present_ms=distribution(outside),
                  over_33ms=sum(30 * dt > freq for dt in intervals), at_least_50ms=len(long),
                  long_inside_ms=ms(sum(costs[i] for i in long)),
                  long_outside_ms=ms(sum(outside[i] for i in long)))
    result["gaps_ms"] = [[ms(rows[i][0] - begin), ms(intervals[i])] for i in long]
    if clocked:
        # Count intervals that cross a change in drag direction.
        def leg(tick):
            return (tick - begin) * 1000 // (freq * leg_ms)
        result["long_at_turn"] = sum(leg(rows[i][0]) != leg(rows[i+1][0]) for i in long)
    return result
