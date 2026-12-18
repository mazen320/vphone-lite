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
SCHEMAS[4] = SCHEMAS[3] + ("kick", "notify", "empty", "resume", "execute",
                          "executed", "other", "dispatched")
FIFO_STAGES = frozenset((10, 11, 12, *range(15, 23)))


def frozen_read(view, initial, read=c.string_at):
    """Freeze an end cursor and verify only the measured slots as producers continue."""
    for _ in range(8):
        head = read(view, HEADER.size)
        if head == read(view, HEADER.size):
            break
    else:
        raise RuntimeError("Unstable stage cursor")
    freq, version, capacity, end = HEADER.unpack(head)
    if freq <= 0 or version not in SCHEMAS or capacity != CAPACITY or end < 0:
        raise ValueError("Unexpected stage counter format")
    if initial is None:
        # Before a gesture only the cursor is needed. No event data is consumed.
        return head
    if initial < 0 or not initial <= end < initial + CAPACITY:
        raise ValueError("Incomplete or overwritten stage trace")
    buf = bytearray(SIZE)
    buf[:HEADER.size] = head
    start = initial
    while start < end:
        slot = start % CAPACITY
        count = min(end - start, CAPACITY - slot)
        offset = HEADER.size + slot * RECORD.size
        length = count * RECORD.size
        # Readers must see stable bytes even when a producer reserves a slot
        # before publishing its stamp. summarize validates every stamp separately.
        for _ in range(8):
            part = read(view + offset, length)
            if part == read(view + offset, length):
                break
        else:
            raise RuntimeError("Unstable stage records")
        buf[offset:offset+length] = part
        start += count
    after = HEADER.unpack(read(view, HEADER.size))
    if after[:3] != (freq, version, capacity) or not end <= after[3] < initial + CAPACITY:
        raise ValueError("Overwritten stage window")
    return buf


def snapshot(pid, initial=None, *, stores=False, irq=False):
    """Open an existing read-only view. A missing probe must never create a ring."""
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenFileMappingW.argtypes = [c.c_ulong, c.c_int, c.c_wchar_p]
    kernel.OpenFileMappingW.restype = c.c_void_p
    kernel.MapViewOfFile.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_ulong, c.c_size_t]
    kernel.MapViewOfFile.restype = c.c_void_p
    kernel.UnmapViewOfFile.argtypes = [c.c_void_p]
    kernel.CloseHandle.argtypes = [c.c_void_p]
    read = 4  # FILE_MAP_READ
    if stores and irq:
        raise ValueError("Select one trace ring")
    kind = "IRQ" if irq else "Stores" if stores else "Stages"
    handle = kernel.OpenFileMappingW(read, 0, f"Local\\VPhoneLite{kind}-{int(pid)}")
    if not handle:
        raise RuntimeError(f"{kind} probe unavailable") from c.WinError(c.get_last_error())
    try:
        view = kernel.MapViewOfFile(handle, read, 0, 0, SIZE)
        if not view:
            raise c.WinError(c.get_last_error())
        try:
            return frozen_read(view, initial)
        finally:
            kernel.UnmapViewOfFile(view)
    finally:
        kernel.CloseHandle(handle)


def header(buf):
    if len(buf) not in (HEADER.size, SIZE):
        raise ValueError("Unexpected stage ring size")
    freq, version, capacity, count = HEADER.unpack_from(buf)
    if version not in SCHEMAS or capacity != CAPACITY or freq <= 0 or count < 0:
        raise ValueError("Unexpected stage counter format")
    return freq, count


def summarize(data, initial, begin, end, present_data, present_initial, leg_ms):
    """Count stage events in [queue start, next start). Events can belong to other frames."""
    if len(data) != SIZE:
        raise ValueError("Missing captured stage records")
    freq, count = header(data)
    version = HEADER.unpack_from(data)[1]
    names = SCHEMAS[version]
    if initial < 0 or count < initial or count - initial >= CAPACITY:
        raise ValueError("Incomplete or overwritten stage trace")
    clock, _, calls = presents.checked_calls(present_data, present_initial, begin, end)
    if clock != freq or leg_ms <= 0:
        raise ValueError("Expected matching clocks and a positive drag period")

    events = {name: [] for name in names}
    fifo = []
    shift = 16 if version == 4 else 8
    for i in range(initial, count):
        tick, stamp = RECORD.unpack_from(data, HEADER.size + (i % CAPACITY) * RECORD.size)
        stage = stamp & 255
        if stamp >> shift != i + 1 or not 1 <= stage <= len(names):
            raise ValueError("Uncommitted or invalid stage record")
        if version == 4:
            slot = (stamp >> 8) & 255
            if not tick or slot >= 64 or (slot and stage not in FIFO_STAGES):
                raise ValueError("Invalid stage timestamp or FIFO slot")
        if begin <= tick < end:
            events[names[stage - 1]].append(tick)
            if version == 4 and stage in FIFO_STAGES:
                fifo.append((tick, stage, slot))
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
    report = dict(version=version, counts={name: len(ts) for name, ts in events.items()},
                  stages_us={name: [us(t - begin) for t in ts] for name, ts in events.items()},
                  queue_us=[us(t - begin) for t in queue], gaps=gaps)
    if version == 4:
        # Stable sort on unrounded ticks preserves reservation order on ties.
        fifo.sort(key=lambda event: event[0])
        report["fifo_us"] = [[us(t - begin), stage, slot] for t, stage, slot in fifo]
    return report
