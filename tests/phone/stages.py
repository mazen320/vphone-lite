"""Private renderer stage timings relative to a measured drag."""
from bisect import bisect_left
import ctypes as c
import struct

import presents

HEADER = struct.Struct("<qIIq")
RECORD = struct.Struct("<QQ")
CAPACITY = 65536
SIZE = HEADER.size + CAPACITY * RECORD.size
NAMES = ("present", "ready", "signal", "callback", "acquire", "acquired",
         "committed", "scheduled", "returned")
SCHEMAS = {1: NAMES, 2: NAMES + ("command", "dependencies", "enqueued")}
# The host counts a first encode once per new-frame flag. An existing frame
# can be encoded again. Neither marker implies a pixel change or scanout.
SCHEMAS[3] = SCHEMAS[2] + ("first_encode", "redraw")


def snapshot(pid):
    """Open an existing read-only view. A missing probe must never create a ring."""
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenFileMappingW.argtypes = [c.c_ulong, c.c_int, c.c_wchar_p]
    kernel.OpenFileMappingW.restype = c.c_void_p
    kernel.MapViewOfFile.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_ulong, c.c_size_t]
    kernel.MapViewOfFile.restype = c.c_void_p
    kernel.UnmapViewOfFile.argtypes = [c.c_void_p]
    kernel.CloseHandle.argtypes = [c.c_void_p]
    read = 4  # FILE_MAP_READ
    handle = kernel.OpenFileMappingW(read, 0, f"Local\\VPhoneLiteStages-{int(pid)}")
    if not handle:
        raise RuntimeError("Renderer stage probe unavailable") from c.WinError(c.get_last_error())
    try:
        view = kernel.MapViewOfFile(handle, read, 0, 0, SIZE)
        if not view:
            raise c.WinError(c.get_last_error())
        try:
            for _ in range(8):
                data = c.string_at(view, SIZE)
                # A writer can publish a reserved record without changing the header.
                if data == c.string_at(view, SIZE) and data[:HEADER.size] == c.string_at(view, HEADER.size):
                    return data
            raise RuntimeError("Could not read consistent stage counters")
        finally:
            kernel.UnmapViewOfFile(view)
    finally:
        kernel.CloseHandle(handle)


def header(buf):
    if len(buf) != SIZE:
        raise ValueError("Unexpected stage ring size")
    freq, version, capacity, count = HEADER.unpack_from(buf)
    if version not in SCHEMAS or capacity != CAPACITY or freq <= 0 or count < 0:
        raise ValueError("Unexpected stage counter format")
    return freq, count


def summarize(data, initial, begin, end, present_data, present_initial, leg_ms):
    """Count stage events in [queue start, next start). Events can belong to other frames."""
    freq, count = header(data)
    version = HEADER.unpack_from(data)[1]
    names = SCHEMAS[version]
    if initial < 0 or count < initial or count - initial >= CAPACITY:
        raise ValueError("Incomplete or overwritten stage trace")
    clock, _, calls = presents.checked_calls(present_data, present_initial, begin, end)
    if clock != freq or leg_ms <= 0:
        raise ValueError("Expected matching clocks and a positive drag period")

    events = {name: [] for name in names}
    for i in range(initial, count):
        tick, stamp = RECORD.unpack_from(data, HEADER.size + (i % CAPACITY) * RECORD.size)
        stage = stamp & 255
        if stamp >> 8 != i + 1 or not 1 <= stage <= len(names):
            raise ValueError("Uncommitted or invalid stage record")
        if begin <= tick < end:
            events[names[stage - 1]].append(tick)
    for times in events.values():
        times.sort()  # Writers can reserve slots in a different order from their QPC reads.

    def us(dt):
        return (dt * 1_000_000 + freq // 2) // freq

    def leg(tick):
        return (tick - begin) * 1000 // (freq * leg_ms)

    queue = [t0 for t0, _, _ in calls]
    gaps = []
    for start, stop in zip(queue, queue[1:]):
        if 20 * (stop - start) >= freq:
            counts = {name: bisect_left(ts, stop) - bisect_left(ts, start)
                      for name, ts in events.items()}
            gaps.append(dict(start_us=us(start - begin), duration_us=us(stop - start),
                             at_turn=leg(start) != leg(stop), counts=counts))
    return dict(version=version, counts={name: len(ts) for name, ts in events.items()},
                stages_us={name: [us(t - begin) for t in ts] for name, ts in events.items()},
                queue_us=[us(t - begin) for t in queue], gaps=gaps)
