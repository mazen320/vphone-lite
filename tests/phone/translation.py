"""Read completed translations and TLB barriers from the Windows x64 QEMU probe."""
from contextlib import contextmanager
import ctypes as c
import struct
import time


HEADER = struct.Struct("<4sIIIQ40x")
RECORD = struct.Struct("<8Q")
# Earlier VLT1 writers leave the five barrier counters zeroed.
COUNTERS = struct.Struct("<7Q")
CAPACITY = 64
SIZE = HEADER.size + CAPACITY * RECORD.size
FIELDS = ("translations", "translation_ms", "busiest_translation_ms",
          "sep_translations", "sep_translation_ms", "barriers", "barrier_ms",
          "busiest_barrier_ms", "empty_polls", "queued_polls", "fallbacks")


def _check_frequency(frequency):
    if type(frequency) is not int or not 0 < frequency < 1 << 63:
        raise ValueError("Expected a positive QPC frequency")


@contextmanager
def mapping(pid, frequency):
    """Open an existing read-only view for a previously verified emulator PID."""
    if type(pid) is not int or not 0 < pid < 1 << 32:
        raise ValueError("Invalid emulator PID")
    _check_frequency(frequency)
    if c.sizeof(c.c_void_p) != 8 or not hasattr(c, "WinDLL"):
        raise RuntimeError("Translation timing requires 64-bit Windows Python")

    api = c.WinDLL("kernel32", use_last_error=True)
    api.OpenFileMappingW.argtypes = [c.c_ulong, c.c_int, c.c_wchar_p]
    api.OpenFileMappingW.restype = c.c_void_p
    api.MapViewOfFile.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_ulong, c.c_size_t]
    api.MapViewOfFile.restype = c.c_void_p
    api.UnmapViewOfFile.argtypes = [c.c_void_p]
    api.CloseHandle.argtypes = [c.c_void_p]
    read = 4  # FILE_MAP_READ
    handle = api.OpenFileMappingW(read, 0, f"Local\\VPhoneLiteTranslation-{pid}")
    if not handle:
        raise RuntimeError("Translation timing probe unavailable") from c.WinError(c.get_last_error())
    try:
        base = api.MapViewOfFile(handle, read, 0, 0, SIZE)
        if not base:
            raise RuntimeError("Could not map translation counters") from c.WinError(c.get_last_error())
        view = c.c_void_p(base)
        try:
            # The writer publishes the magic last. Read it before the immutable header.
            if base % 8 or c.string_at(base, 4) != b"VLT1":
                raise ValueError("Invalid or unpublished translation probe")
            header = HEADER.unpack(c.string_at(base, HEADER.size))
            if header != (b"VLT1", 1, pid, CAPACITY, frequency):
                raise ValueError("Unexpected translation probe version, owner, capacity or clock")
            yield view
        finally:
            view.value = None
            api.UnmapViewOfFile(base)
    finally:
        api.CloseHandle(handle)


def _sequence(address):
    # One aligned 64-bit load on the pinned x64 host.
    return c.c_uint64.from_address(address).value


def _read_cpu(base, index):
    address = base + HEADER.size + index * RECORD.size
    for attempt in range(64):
        first = _sequence(address)
        if not first & 1:
            values = COUNTERS.unpack(c.string_at(address + 8, COUNTERS.size))
            if first == _sequence(address):
                return values
        if attempt % 8 == 7:
            time.sleep(0)  # A preempted writer may still own this row.
    raise RuntimeError(f"Could not read consistent translation counters for CPU {index}")


def snapshot(view, n):
    """Read seven cumulative counters in ABI order for each of the first n CPUs."""
    if type(n) is not int or not 1 <= n <= CAPACITY:
        raise ValueError("Invalid translation CPU count")
    if not isinstance(view, c.c_void_p) or not view.value or view.value % 8:
        raise RuntimeError("Expected an open, aligned translation view")
    base = view.value
    return tuple(_read_cpu(base, i) for i in range(n))


def _validate_cpu(point):
    """Check cumulative values or their deltas. A barrier may finish without polling."""
    if (not isinstance(point, tuple) or len(point) != 7
            or any(type(x) is not int or not 0 <= x < 1 << 64 for x in point)):
        raise ValueError("Invalid translation or barrier counters")
    count, ticks, waits, wait_ticks, empty, queued, fallbacks = point
    if (not count and ticks) or (not waits and (wait_ticks or empty or queued)) or fallbacks > waits:
        raise ValueError("Inconsistent translation or barrier counters")


def interval(before, after, frequency):
    """Account completed calls at their end. Summed durations can overlap across CPUs."""
    _check_frequency(frequency)
    if (not isinstance(before, tuple) or not isinstance(after, tuple)
            or not 2 <= len(before) <= CAPACITY or len(before) != len(after)):
        raise ValueError("Expected matching application CPU and SEP snapshots")

    deltas = []
    for left, right in zip(before, after):
        _validate_cpu(left)
        _validate_cpu(right)
        delta = tuple(b - a for a, b in zip(left, right))
        _validate_cpu(delta)
        deltas.append(delta)

    def ms(ticks):
        return round(ticks * 1000 / frequency, 3)

    sep_count, sep_ticks = deltas.pop()[:2]
    counts, durations, waits, wait_ticks, empty, queued, fallbacks = zip(*deltas)
    return dict(translations=sum(counts), translation_ms=ms(sum(durations)),
                busiest_translation_ms=ms(max(durations)), sep_translations=sep_count,
                sep_translation_ms=ms(sep_ticks), barriers=sum(waits),
                barrier_ms=ms(sum(wait_ticks)), busiest_barrier_ms=ms(max(wait_ticks)),
                empty_polls=sum(empty), queued_polls=sum(queued), fallbacks=sum(fallbacks))
