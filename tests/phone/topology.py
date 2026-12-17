"""Find a whole, shared L3 cache group on Windows x64. No global settings."""
import ctypes as c
import struct
from contextlib import contextmanager


def parse(records):
    cores, caches = [], []
    pos = 0
    while pos < len(records):
        kind, size = struct.unpack_from("<II", records, pos)
        if size < 8 or pos + size > len(records):
            raise ValueError("Invalid processor topology")
        if kind == 0 and size >= 48:  # RelationProcessorCore, one GROUP_AFFINITY
            count, mask, group = struct.unpack_from("<HQH", records, pos + 30)
            if count == 1 and group == 0:
                cores.append((mask, records[pos + 9]))
        if kind == 2 and size >= 56 and records[pos + 8] == 3:
            capacity, kind_cache = struct.unpack_from("<II", records, pos + 12)
            count, mask, group = struct.unpack_from("<HQH", records, pos + 38)
            if count <= 1 and kind_cache == 0 and group == 0:
                caches.append((capacity, mask))
        pos += size
    best = max((rank for _, rank in cores), default=0)
    return sorted([dict(mib=cap >> 20, mask=mask,
                        cores=sum(bool(m & mask) and rank == best for m, rank in cores))
                   for cap, mask in caches], key=lambda row: -row["mib"])


def topology():
    size = c.c_ulong()
    query = c.windll.kernel32.GetLogicalProcessorInformationEx
    query(0xffff, None, c.byref(size))
    data = c.create_string_buffer(size.value)
    if not query(0xffff, data, c.byref(size)):
        raise c.WinError()
    return parse(data.raw[:size.value])


def candidate(rows, allowed):
    """Only the asymmetric eight-core case under study. Avoid tying up small clusters."""
    if len(rows) == 2 and rows[0]["mib"] > rows[1]["mib"] and rows[0]["cores"] >= 8:
        mask = rows[0]["mask"]
        if allowed & mask == mask and allowed != mask and not rows[1]["mask"] & mask:
            return mask
    raise RuntimeError("No eligible larger L3 cluster in this process's allowed CPU set")


@contextmanager
def affinity(pid, local):
    if not local:
        yield
        return
    api = c.windll.kernel32
    api.OpenProcess.restype = c.c_void_p
    handle = c.c_void_p(api.OpenProcess(0x0200 | 0x1000, False, pid))
    if not handle:
        raise c.WinError()
    try:
        saved, system = c.c_size_t(), c.c_size_t()
        if not api.GetProcessAffinityMask(handle, c.byref(saved), c.byref(system)):
            raise c.WinError()
        mask = candidate(topology(), saved.value)
        if not api.SetProcessAffinityMask(handle, c.c_size_t(mask)):
            raise c.WinError()
        try:
            yield
        finally:
            if not api.SetProcessAffinityMask(handle, saved):
                raise c.WinError()
    finally:
        api.CloseHandle(handle)


if __name__ == "__main__":
    print(topology())
