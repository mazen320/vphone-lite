"""Find a whole, shared L3 cache group on Windows x64. No global settings."""
import ctypes as c
import struct
from contextlib import contextmanager, ExitStack

MODES = {"0": "original", "1": "large_l3", "2": "per_core", "3": "small_l3", "4": "vcpu_l3",
         "5": "vcpu_one_smt"}
TAP_MODES = ("0", "1", "4", "5")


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
                        pairs=sorted(m for m, rank in cores if m and m & mask == m and rank == best),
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


def candidate(rows, allowed, small=False):
    """Only the asymmetric eight-core case under study. Avoid tying up small clusters."""
    if len(rows) == 2 and rows[0]["mib"] > rows[1]["mib"] and rows[0]["cores"] >= 8:
        group = rows[1 if small else 0]
        mask = group["mask"]
        if (mask and group["cores"] >= 8 and allowed & mask == mask and allowed != mask
                and not rows[0]["mask"] & rows[1]["mask"]):
            return mask
    raise RuntimeError("No eligible larger L3 cluster in this process's allowed CPU set")


def core_pairs(group):
    """Require complete, disjoint two-thread cores for the tested eight-core group."""
    masks = group["pairs"]
    union = 0
    for mask in masks:
        if mask <= 0 or mask & union or bin(mask).count("1") != 2:
            raise ValueError("Expected disjoint SMT pairs")
        union |= mask
    if union != group["mask"] or len(masks) != 8 or group["cores"] != 8:
        raise ValueError("Expected eight complete SMT pairs")
    return masks


def one_smt_mask(groups, allowed, system):
    """Common vCPU mask for a phone already running on the 96 MiB group."""
    if ([row["mib"] for row in groups] != [96, 32] or groups[0]["mask"] != allowed
            or allowed & groups[1]["mask"] or allowed | groups[1]["mask"] != system):
        raise RuntimeError("Mode 5 requires the 96 MiB launch mask on a 96/32 MiB host")
    core_pairs(groups[1])
    return sum(pair & -pair for pair in core_pairs(groups[0]))


def placements(group, cpus):
    """Match each guest CPU to one whole physical core in this test group."""
    masks = core_pairs(group)
    ids = {cpu["cpu-index"]: cpu["thread-id"] for cpu in cpus}
    if len(cpus) != 8 or sorted(ids) != list(range(8)) or len(set(ids.values())) != 8:
        raise ValueError("Expected eight active guest CPUs and eight physical cores")
    return [(ids[i], m) for i, m in enumerate(masks)]


def application_cpus(q):
    # vresearch101 gives sepOS its own processor at index smp.cpus.
    # Leave it and all graphics threads eligible for the whole cache group.
    smp = q.cmd("qom-get", path="/machine", property="smp")["return"]
    all_cpus = q.cmd("query-cpus-fast")["return"]
    if (smp["cpus"] != 8 or smp["maxcpus"] != 9
            or any(type(v["thread-id"]) is not int or not 0 < v["thread-id"] < 2**32
                   or type(v["cpu-index"]) is not int for v in all_cpus)
            or sorted(v["cpu-index"] for v in all_cpus) != list(range(9))
            or len({v["thread-id"] for v in all_cpus}) != 9):
        raise ValueError("Expected the vphone 8 + 1 CPU configuration")
    return [v for v in all_cpus if v["cpu-index"] < 8]


@contextmanager
def pin_vcpus(pid, group, q, *, shared=None, expected=None):
    api = c.WinDLL("kernel32", use_last_error=True)
    api.OpenThread.restype = c.c_void_p
    api.OpenThread.argtypes = [c.c_ulong, c.c_int, c.c_ulong]
    api.GetProcessIdOfThread.argtypes = [c.c_void_p]
    api.GetProcessIdOfThread.restype = c.c_ulong
    api.SetThreadAffinityMask.argtypes = [c.c_void_p, c.c_size_t]
    api.SetThreadAffinityMask.restype = c.c_size_t
    api.CloseHandle.argtypes = [c.c_void_p]

    def assign(handle, mask):
        previous = api.SetThreadAffinityMask(handle, mask)
        if not previous:
            raise c.WinError(c.get_last_error())
        return previous

    with ExitStack() as cleanup:
        for tid, mask in placements(group, application_cpus(q)):
            # THREAD_QUERY_LIMITED_INFORMATION | THREAD_SET_INFORMATION
            h = api.OpenThread(0x0800 | 0x0020, 0, tid)
            if not h:
                raise c.WinError(c.get_last_error())
            cleanup.callback(api.CloseHandle, h)
            if api.GetProcessIdOfThread(h) != pid:
                raise RuntimeError("Unexpected vCPU thread owner")
            # Keep SEP and workers on their original masks. Register restoration
            # before checking for a pre-existing thread restriction.
            previous = assign(h, mask if shared is None else shared)
            cleanup.callback(assign, h, previous)
            if previous != (group["mask"] if expected is None else expected):
                raise RuntimeError("Existing thread placement detected")
        yield


@contextmanager
def trial_placement(pid, arm, q):
    if arm not in MODES:
        raise ValueError("Unknown CPU placement")
    if arm == "0":
        yield
        return
    api = c.windll.kernel32
    api.OpenProcess.restype = c.c_void_p
    access = 0x1000 if arm in ("4", "5") else 0x0200 | 0x1000
    handle = c.c_void_p(api.OpenProcess(access, False, pid))
    if not handle:
        raise c.WinError()
    try:
        saved, system = c.c_size_t(), c.c_size_t()
        if not api.GetProcessAffinityMask(handle, c.byref(saved), c.byref(system)):
            raise c.WinError()
        groups = topology()
        if arm == "5":
            if api.GetActiveProcessorGroupCount() != 1:
                raise RuntimeError("Mode 5 requires a single Windows processor group")
            shared = one_smt_mask(groups, saved.value, system.value)
            with pin_vcpus(pid, groups[0], q, shared=shared):
                yield
            return
        mask = candidate(groups, saved.value, arm == "3")
        if arm == "4":
            with pin_vcpus(pid, groups[0], q, shared=mask, expected=saved.value):
                yield
            return
        if not api.SetProcessAffinityMask(handle, c.c_size_t(mask)):
            raise c.WinError()
        try:
            if arm == "2":
                with pin_vcpus(pid, groups[0], q):
                    yield
            else:
                yield
        finally:
            if not api.SetProcessAffinityMask(handle, saved):
                raise c.WinError()
    finally:
        api.CloseHandle(handle)


if __name__ == "__main__":
    print(topology())
