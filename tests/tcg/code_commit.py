"""Exercise Windows x64 JIT reservations, growth, guard pages and resets without a phone."""
import argparse
import json
from pathlib import Path

import arena
from bench import sha256

MIB = 1024 * 1024


def check(pair, cache, cpus, count, case):
    eager, lazy = pair
    if eager["capacity"] != lazy["capacity"] or any(r["reserved"] != cache * MIB for r in pair):
        raise RuntimeError("Code capacity changed")
    if eager["committed"] != eager["reserved"] or eager["executable"] >= eager["committed"]:
        raise RuntimeError("Expected eager pages and inaccessible guards")
    if case == "fallback":
        if any(r["flushes"] or not count <= r["blocks"] < count + 100 for r in pair):
            raise RuntimeError("Unexpected fallback workload")
        if any(lazy[key] != eager[key] for key in ("committed", "executable")):
            raise RuntimeError("Expected the original allocator")
        return
    if not 0 < lazy["committed"] == lazy["executable"] <= eager["executable"]:
        raise RuntimeError("Unexpected lazy commitment or guard pages")
    # The checks below use exact multiples of 2 MiB and at most 8 vCPUs.
    regions = min(cache // 2, cpus * 8)
    if eager["reserved"] - eager["executable"] != regions * 4096:
        raise RuntimeError("Unexpected guard size")
    body = cache * MIB // regions - 4096
    if lazy["committed"] % body:
        raise RuntimeError("A partial code region was committed")
    if case == "reset":
        if any(r["flushes"] == 0 for r in pair) or lazy["committed"] != eager["executable"]:
            raise RuntimeError("Expected the translator to clear the cache")
    elif any(r["flushes"] or not count <= r["blocks"] < count + 100 for r in pair):
        raise RuntimeError("Expected the complete program in the cache")
    if case == "start" and lazy["committed"] != cpus * body:
        raise RuntimeError("Unexpected number of initial regions")
    if case == "grow" and lazy["committed"] <= cpus * body:
        raise RuntimeError("Did not exercise a fresh region assignment")


def check_reclaim(exe, runs, cache, cpus, count, last):
    # Stop shortly after the last full clear. Calibrate against this exact
    # binary so differences in generated block size do not hide reclamation.
    tail = count - last["blocks"] + 1024
    if not 1024 < tail <= count + 1024:
        raise RuntimeError("Unexpected final block count")
    pair = []
    for mode in ("lazy", "trim"):
        data = arena.run(exe, cache, allocator=mode, cpus=cpus, count=tail, records=False)
        print("reclaim", cache, cpus, mode, data, flush=True)
        pair.append(data)
        runs.append(dict(case="reclaim", cache_mib=cache, cpus=cpus, checksum=tail, allocator=mode, **data))
    kept, trimmed = pair
    for key in ("capacity", "reserved", "flushes"):
        if kept[key] != trimmed[key] or kept[key] != last[key]:
            raise RuntimeError(f"Reclamation changed {key}")
    body = 2 * MIB - 4096  # Four vCPUs, eight 2 MiB regions.
    if (kept["committed"] != last["committed"] or
            trimmed["executable"] != trimmed["committed"] or
            trimmed["committed"] != cpus * body):
        raise RuntimeError("Expected only the starting regions after a full clear")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--trim", action="store_true", help="Also exercise decommit after multiple clears")
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Choose a new output path")
    exe = args.qemu.resolve(strict=True)
    result = dict(binary_sha256=sha256(exe), runs=[])
    # Only CPU 0 executes the checksum workload. The remaining vCPUs reserve
    # initial translation regions but do not run independent test loops.
    cases = [
        ("start", 2048, 4, 4096), ("start", 2048, 8, 4096),
        ("grow", 128, 4, arena.COUNT), ("reset", 16, 4, arena.COUNT),
        ("fallback", 64, 1, 4096), ("fallback", 8, 4, 4096),
    ]
    for case, cache, cpus, count in cases:
        pair = []
        for mode in ("eager", "lazy"):
            # Isolate code exhaustion from the separate metadata arena on reset.
            data = arena.run(exe, cache, allocator=mode, cpus=cpus, count=count, records=case != "reset")
            print(case, cache, cpus, mode, data, flush=True)
            pair.append(data)
            result["runs"].append(dict(case=case, cache_mib=cache, cpus=cpus, checksum=count,
                                       lazy=mode == "lazy", **data))
        check(pair, cache, cpus, count, case)
        if args.trim and case == "reset":
            check_reclaim(exe, result["runs"], cache, cpus, count, pair[1])
    if args.out:
        with args.out.open("x", encoding="ascii") as f:
            json.dump(result, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
