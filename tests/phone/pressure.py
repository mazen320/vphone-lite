"""Sample Windows memory during ordinary phone use. Does not send commands or input."""
import argparse
from contextlib import ExitStack
import csv
import ctypes as c
import math
from pathlib import Path
import time

import measure


class Host(c.Structure):
    _fields_ = [("cb", c.c_uint32)] + [(k, c.c_size_t) for k in
        "committed limit peak total available cache kernel paged nonpaged page_size".split()] + [
        (k, c.c_uint32) for k in ("handles", "processes", "threads")]


class Process(c.Structure):
    _fields_ = [("cb", c.c_uint32), ("faults", c.c_uint32)] + [(k, c.c_size_t) for k in
        "peak_ws ws peak_paged paged peak_nonpaged nonpaged pagefile peak_pagefile private".split()]


class Rate(c.Structure):
    _fields_ = [("status", c.c_uint32), ("value", c.c_double)]


def page_reads(stack):
    # PDH uses English counter names even on localized installations with this API.
    # Missing or disabled performance counters should never look like zero reads.
    pdh = c.WinDLL("pdh")
    query, counter = c.c_void_p(), c.c_void_p()
    if pdh.PdhOpenQueryW(None, 0, c.byref(query)):
        return lambda: None
    stack.callback(pdh.PdhCloseQuery, query)
    if pdh.PdhAddEnglishCounterW(query, r"\Memory\Page Reads/sec", 0, c.byref(counter)):
        return lambda: None

    def read():
        result = Rate()
        if (pdh.PdhCollectQueryData(query) or
                pdh.PdhGetFormattedCounterValue(counter, 0x200, None, c.byref(result)) or
                result.status not in (0, 1) or not math.isfinite(result.value) or result.value < 0):
            return None
        return round(result.value, 3)
    return read


def metrics(host, proc, reads):
    if not host.page_size or not host.total or not host.limit or host.available > host.total:
        raise ValueError("Invalid Windows memory counters")

    def mib(pages):
        return round(pages * host.page_size / 2**20, 2)

    return dict(visible_mib=mib(host.total), available_mib=mib(host.available),
                commit_mib=mib(host.committed), limit_mib=mib(host.limit),
                headroom_mib=mib(host.limit - host.committed), page_reads_s=reads,
                resident_mib=round(proc.ws / 2**20, 2), peak_resident_mib=round(proc.peak_ws / 2**20, 2),
                private_mib=round(proc.private / 2**20, 2), peak_commit_mib=round(proc.peak_pagefile / 2**20, 2),
                faults=proc.faults)


def valid_capacity(cache, capacity):
    # tcg_code_capacity excludes one 4 KiB guard and a 1 KiB high-water
    # margin per region. tcg_n_regions budgets at least 2 MiB per region.
    if not cache or capacity <= 0:
        return False
    regions, remainder = divmod(cache * 2**20 - capacity, 4096 + 1024)
    return not remainder and 1 <= regions <= cache // 2


def code_metrics(records, handle, cache, arena=None):
    if arena is None:
        code = records.process_reservations(handle, code=True)
    else:
        code, data = records.process_reservations(handle, code=None)
    allocations = {"code": records.code_totals(cache, code)}
    if arena is not None:
        allocations["arena"] = records.arena_totals(arena, data)
    return {f"{name}_{key}_mib": round(value / 2**20, 3)
            for name, sizes in allocations.items() for key, value in sizes.items()}


def sampler(stack, pid, cache=None, arena=None):
    kernel = c.WinDLL("kernel32", use_last_error=True)
    api = c.WinDLL("psapi", use_last_error=True)
    kernel.OpenProcess.argtypes = (c.c_uint32, c.c_int, c.c_uint32)
    kernel.OpenProcess.restype = c.c_void_p
    # Hold the exact process open. Ask for QUERY_INFORMATION only for VirtualQueryEx.
    access = 0x100000 | (0x400 if cache else 0x1000)
    handle = c.c_void_p(kernel.OpenProcess(access, 0, pid))
    if not handle:
        raise c.WinError(c.get_last_error())
    stack.callback(kernel.CloseHandle, handle)
    if cache:
        records = measure.module("records", measure.HERE.parent / "tcg" / "records.py")
    reads = page_reads(stack)
    host, proc = Host(), Process()

    def exited():
        status = kernel.WaitForSingleObject(handle, 0)
        if status == 0:
            return True
        if status != 258:  # WAIT_TIMEOUT
            raise c.WinError(c.get_last_error())
        return False

    def sample():
        if exited():
            return None
        rate = reads()
        if not api.GetPerformanceInfo(c.byref(host), c.sizeof(host)):
            raise c.WinError(c.get_last_error())
        if not api.GetProcessMemoryInfo(handle, c.byref(proc), c.sizeof(proc)):
            error = c.get_last_error()
            if exited():
                return None
            raise c.WinError(error)
        row = metrics(host, proc, rate)
        if cache:
            try:
                row.update(code_metrics(records, handle, cache, arena))
            except (OSError, RuntimeError):
                if exited():
                    return None
                raise
        return row
    return sample


def record(sample, output, seconds, now=time.monotonic, sleep=time.sleep):
    start = now()
    writer = None
    while True:
        elapsed = now() - start
        row = sample()
        if row is None:
            return False
        done = elapsed >= seconds
        values = dict(seconds=round(elapsed, 3), complete=int(done), **row)
        if writer is None:
            writer = csv.DictWriter(output, fieldnames=list(values))
            writer.writeheader()
        writer.writerow(values)
        output.flush()
        if done:
            return True
        sleep(max(0, min(elapsed + 5, seconds) - (now() - start)))


def summary(rows):
    if not rows:
        return "No samples recorded."
    times = [float(row["seconds"]) for row in rows]
    gap = max((b - a for a, b in zip(times, times[1:])), default=0)
    available = min(float(row["available_mib"]) for row in rows)
    headroom = min(float(row["headroom_mib"]) for row in rows)
    peak = max(float(row["peak_resident_mib"]) for row in rows)
    rates = [float(row["page_reads_s"]) for row in rows if row["page_reads_s"] != ""]
    paging = f"{max(rates):.1f}/s peak across {len(rates)} samples" if rates else "unavailable"
    return (f"{len(rows)} samples over {times[-1]:.1f} s. Longest sampling interval {gap:.1f} s.\n"
            f"Minimum available RAM {available:.0f} MiB. Minimum commit headroom {headroom:.0f} MiB.\n"
            f"Emulator peak resident memory since start {peak:.0f} MiB. System page reads {paging}.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vm", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seconds", type=int, default=3600)
    p.add_argument("--code-mib", type=int, choices=(1024, 2048, 3072, 4096),
                   help="Also track the translator's code allocation of this exact size in MiB.")
    p.add_argument("--arena", type=int, metavar="CAPACITY_BYTES",
                   help="Track translation records too. Supply the verified info jit usable code "
                        "capacity in bytes for this configuration, alongside --code-mib.")
    args = p.parse_args()
    if args.arena is not None and not valid_capacity(args.code_mib, args.arena):
        p.error("--arena needs --code-mib and its usable code capacity in bytes, excluding guards and margins.")
    if not 1 <= args.seconds <= 86400 or args.out.suffix.lower() != ".csv" or args.out.exists():
        p.error("Choose 1 to 86400 seconds and a new CSV path.")
    state = measure.session(args.vm)
    with ExitStack() as stack:
        sample = sampler(stack, int(state["Pid"]), args.code_mib, args.arena)
        # Recheck after opening the handle so an intervening PID reuse cannot redirect sampling.
        if state != measure.session(args.vm):
            raise RuntimeError("The phone session changed.")
        with args.out.open("x+", encoding="ascii", newline="") as output:
            print("Recording memory every five seconds. Keep the phone running.", flush=True)
            complete = record(sample, output, args.seconds)
            output.seek(0)
            print(summary(list(csv.DictReader(output))))
            if not complete:
                raise SystemExit("The emulator exited early. Keep the incomplete CSV for review.")
    print("Recording complete. Verify the phone still responds and shuts down normally.")


if __name__ == "__main__":
    main()
