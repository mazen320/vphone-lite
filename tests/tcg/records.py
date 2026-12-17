"""Measure committed record storage in the pinned x64 emulator using allocation metadata."""
import ctypes as c
from ctypes import wintypes as w
import os

CHUNK = 256 * 1024


class Region(c.Structure):
    _fields_ = [("base", c.c_void_p), ("allocation", c.c_void_p), ("protection", w.DWORD),
                ("partition", w.WORD), ("size", c.c_size_t), ("state", w.DWORD),
                ("current", w.DWORD), ("kind", w.DWORD)]


def reservations(pid):
    # Query ranges in the verified test process. No contents are read.
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8:
        raise RuntimeError("Allocation measurements require 64-bit Windows Python.")
    k = c.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.OpenProcess.restype = w.HANDLE
    k.VirtualQueryEx.argtypes = [w.HANDLE, c.c_void_p, c.POINTER(Region), c.c_size_t]
    k.VirtualQueryEx.restype = c.c_size_t
    k.CloseHandle.argtypes = [w.HANDLE]
    handle = k.OpenProcess(0x400, False, pid)  # PROCESS_QUERY_INFORMATION
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        result = {}
        start, r = 0, Region()
        while k.VirtualQueryEx(handle, start, c.byref(r), c.sizeof(r)):
            if r.kind == 0x20000 and r.protection == 4:  # MEM_PRIVATE, PAGE_READWRITE
                totals = result.setdefault(r.allocation, [0, 0])
                totals[0] += r.size
                if r.state == 0x1000:  # MEM_COMMIT
                    totals[1] += r.size
            start = (r.base or 0) + r.size
        if c.get_last_error() != 87:  # ERROR_INVALID_PARAMETER at end of address space
            raise c.WinError(c.get_last_error())
        return list(result.values())
    finally:
        k.CloseHandle(handle)


def arena_totals(capacity, regions):
    # Match the exact allocation length from vta_init in the pinned fork.
    reserved = ((capacity // 4 * 3 + CHUNK - 1) // CHUNK) * CHUNK
    candidates = [amount for size, amount in regions if size == reserved]
    if len(candidates) != 1 or not 0 < candidates[0] <= reserved or candidates[0] % CHUNK:
        raise RuntimeError(f"Cannot identify the arena uniquely: {reserved}, matches {candidates}")
    return dict(reserved=reserved, committed=candidates[0])
