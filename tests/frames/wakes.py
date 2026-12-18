"""Read completed vCPU waits from the optional Windows x64 wake probe."""
from contextlib import contextmanager
import ctypes as c
import struct


HEADER = struct.Struct("<4sIIIQ40x")
COUNT = struct.Struct("<Q56x")
RECORD = struct.Struct("<QQQQ")
SLOTS = 64
CAPACITY = 32768
STRIDE = COUNT.size + CAPACITY * RECORD.size
SIZE = HEADER.size + SLOTS * STRIDE


def _positive(value):
    return type(value) is int and 0 < value < 1 << 63


@contextmanager
def mapping(pid, frequency):
    """Open an existing mapping read-only for a previously verified QEMU PID."""
    if not _positive(pid) or pid >= 1 << 32 or not _positive(frequency):
        raise ValueError("Invalid emulator PID or QPC frequency")
    if c.sizeof(c.c_void_p) != 8 or not hasattr(c, "WinDLL"):
        raise RuntimeError("Wake timing requires 64-bit Windows Python")

    api = c.WinDLL("kernel32", use_last_error=True)
    api.OpenFileMappingW.argtypes = [c.c_ulong, c.c_int, c.c_wchar_p]
    api.OpenFileMappingW.restype = c.c_void_p
    api.MapViewOfFile.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_ulong, c.c_size_t]
    api.MapViewOfFile.restype = c.c_void_p
    api.UnmapViewOfFile.argtypes = [c.c_void_p]
    api.CloseHandle.argtypes = [c.c_void_p]
    read_only = 4  # FILE_MAP_READ
    handle = api.OpenFileMappingW(read_only, 0, f"Local\\VPhoneLiteWake-{pid}")
    if not handle:
        raise RuntimeError("Wake timing probe unavailable") from c.WinError(c.get_last_error())
    try:
        base = api.MapViewOfFile(handle, read_only, 0, 0, SIZE)
        if not base:
            raise RuntimeError("Could not map wake probe") from c.WinError(c.get_last_error())
        view = c.c_void_p(base)
        try:
            # The writer publishes magic after the rest of the immutable header.
            if base % 8 or c.string_at(base, 4) != b"VLW1":
                raise ValueError("Invalid or unpublished wake probe")
            if HEADER.unpack(c.string_at(base, HEADER.size)) != (b"VLW1", 1, pid, SLOTS, frequency):
                raise ValueError("Unexpected wake probe version, owner, capacity or clock")
            yield view
        finally:
            view.value = None
            api.UnmapViewOfFile(base)
    finally:
        api.CloseHandle(handle)


def _load(address):
    # One aligned 64-bit load on the x64 host.
    return c.c_uint64.from_address(address).value


def snapshot(view, n):
    """Read each vCPU's last published serial."""
    if not _positive(n) or n > SLOTS:
        raise ValueError("Invalid wake CPU count")
    if not isinstance(view, c.c_void_p) or not view.value or view.value % 8:
        raise RuntimeError("Expected an open, aligned wake view")
    return tuple(_load(view.value + HEADER.size + cpu * STRIDE) for cpu in range(n))


def read(view, first):
    """Copy completed waits since the snapshot, in serial order per vCPU."""
    if not isinstance(first, tuple) or any(type(x) is not int or not 0 <= x < 1 << 64 for x in first):
        raise ValueError("Invalid wake snapshot")
    last = snapshot(view, len(first))
    events = []
    for cpu, (before, after) in enumerate(zip(first, last)):
        if not 0 <= after - before <= CAPACITY:
            raise ValueError(f"Wake counter reset or ring overrun on CPU {cpu}")
        ring = view.value + HEADER.size + cpu * STRIDE + COUNT.size
        previous = 0
        for i in range(before, after):
            address = ring + (i % CAPACITY) * RECORD.size
            # The writer clears the serial before reusing a slot. Check both
            # sides of the copy, even if the ring was just full at snapshot.
            if _load(address) != i + 1:
                raise ValueError(f"Missing wake record on CPU {cpu}")
            serial, start, kick, returned = RECORD.unpack(c.string_at(address, RECORD.size))
            if serial != i + 1 or _load(address) != serial:
                raise ValueError(f"Overwritten wake record on CPU {cpu}")
            if not start or not previous <= start <= returned < 1 << 63:
                raise ValueError(f"Invalid wake interval on CPU {cpu}")
            events.append((cpu, start, kick, returned))
            previous = returned
    return events


def summarize(events, begin, end, frequency, n):
    """Charge the full kick-to-return delay to the window containing completion."""
    if (type(begin) is not int or not _positive(end) or not 0 <= begin < end
            or not _positive(frequency) or not _positive(n) or n > SLOTS):
        raise ValueError("Invalid wake window, frequency or CPU count")
    totals = [0] * n
    waits = unmatched = early = early_ticks = worst = slow = 0
    for cpu, start, kick, returned in events:
        if (type(cpu) is not int or not 0 <= cpu < n or not _positive(start)
                or not _positive(returned) or returned < start):
            raise ValueError("Invalid wake record")
        if not begin <= returned < end:
            continue
        waits += 1
        if not _positive(kick) or not start <= kick <= returned:
            unmatched += 1
            continue
        delay = returned - kick
        totals[cpu] += delay
        worst = max(worst, delay)
        slow += delay * 1000 >= frequency
        if (kick - start) * 1_000_000 <= 25 * frequency:
            early += 1
            early_ticks += delay

    def us(ticks):
        return (ticks * 1_000_000 + frequency // 2) // frequency

    return dict(waits=waits, unmatched=unmatched, early=early, early_us=us(early_ticks),
                total_us=us(sum(totals)), busiest_us=us(max(totals)), worst_us=us(worst), slow=slow)
