"""Measure committed record storage in the pinned x64 emulator using allocation metadata."""
import ctypes as c
from ctypes import wintypes as w
import os

CHUNK = 256 * 1024


class Region(c.Structure):
    _fields_ = [("base", c.c_void_p), ("allocation", c.c_void_p), ("protection", w.DWORD),
                ("partition", w.WORD), ("size", c.c_size_t), ("state", w.DWORD),
                ("current", w.DWORD), ("kind", w.DWORD)]


def reservations(pid, *, code=False):
    # Query ranges in the verified test process. No contents are read.
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8:
        raise RuntimeError("Allocation measurements require 64-bit Windows Python.")
    k = c.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.OpenProcess.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    handle = k.OpenProcess(0x400, False, pid)  # PROCESS_QUERY_INFORMATION
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        return process_reservations(handle, code=code)
    finally:
        k.CloseHandle(handle)


def process_reservations(handle, *, code):
    """Read allocation metadata. With code=None return (code, data) in one scan."""
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8:
        raise RuntimeError("Allocation measurements require 64-bit Windows Python.")
    k = c.WinDLL("kernel32", use_last_error=True)
    k.VirtualQueryEx.argtypes = [w.HANDLE, c.c_void_p, c.POINTER(Region), c.c_size_t]
    k.VirtualQueryEx.restype = c.c_size_t
    ranges = {4: {}, 0x40: {}} if code is None else {0x40 if code else 4: {}}
    start, r = 0, Region()
    while k.VirtualQueryEx(handle, start, c.byref(r), c.sizeof(r)):
        if r.kind == 0x20000 and r.protection in ranges:
            # MEM_PRIVATE. Code reserves executable pages. The arena uses plain data.
            executable = r.protection == 0x40
            totals = ranges[r.protection].setdefault(r.allocation, [0, 0, 0] if executable else [0, 0])
            totals[0] += r.size
            if r.state == 0x1000:  # MEM_COMMIT
                totals[1] += r.size
                if executable and r.current == 0x40:
                    totals[2] += r.size
        start = (r.base or 0) + r.size
    if c.get_last_error() != 87:  # ERROR_INVALID_PARAMETER at end of address space
        raise c.WinError(c.get_last_error())
    if code is None:
        return list(ranges[0x40].values()), list(ranges[4].values())
    return list(ranges[0x40 if code else 4].values())


def code_totals(cache_mib, ranges):
    """Identify the test's contiguous code reservation, excluding non-executable guards."""
    size = cache_mib * 1024 * 1024
    found = [(commit, usable) for reserved, commit, usable in ranges if reserved == size]
    if len(found) != 1 or not 0 < found[0][1] <= found[0][0] <= size:
        raise RuntimeError("Could not identify a unique JIT code allocation")
    return dict(reserved=size, committed=found[0][0], executable=found[0][1])


def arena_totals(capacity, regions):
    # Match the exact allocation length from vta_init in the pinned fork.
    reserved = ((capacity // 4 * 3 + CHUNK - 1) // CHUNK) * CHUNK
    candidates = [amount for size, amount in regions if size == reserved]
    if len(candidates) != 1 or not 0 < candidates[0] <= reserved or candidates[0] % CHUNK:
        raise RuntimeError(f"Cannot identify the arena uniquely: {reserved}, matches {candidates}")
    return dict(reserved=reserved, committed=candidates[0])
