"""Check Windows x64 TCG record commitment before a flush, after it and on refill."""
import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

import arena
from bench import sha256
from records import CHUNK, arena_totals, code_totals, reservations

MIB = 1024 * 1024
CACHE, CPUS = 32, 4
BODY = 2 * MIB - 4096  # Sixteen code regions, each with one guard page.
KEEP = 16 * MIB


def run(exe, count, trim):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(arena.BASE, VPHONE_LITE_LAZY_CODE="trim", VPHONE_TB_ARENA="1", VPHONE_TB_RECYCLE="0")
    if trim:
        env["VPHONE_LITE_TRIM_RECORDS"] = "1"
    args = [str(exe), "-M", "virt", "-cpu", arena.CPU, "-m", "64M", "-smp", str(CPUS),
            "-accel", f"tcg,tb-size={CACHE},thread=multi", "-nodefaults", "-display", "none",
            "-monitor", "none", "-nic", "none", "-serial", "file:result.bin", "-qmp", "stdio",
            "-device", f"loader,file=program.bin,addr={arena.START:#x},cpu-num=0,force-raw=on"]
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "program.bin").write_bytes(arena.program(count))
        uart = folder / "result.bin"
        with subprocess.Popen(args, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            try:
                end = time.monotonic() + 60
                while not uart.exists() or uart.stat().st_size < 4:
                    if child.poll() is not None:
                        raise RuntimeError(f"QEMU exited early: {child.stderr.read()[:400]!r}")
                    if time.monotonic() >= end:
                        raise TimeoutError("Missing ARM checksum")
                    time.sleep(.025)
                # Only CPU 0 runs. It idles in WFI after emitting the checksum.
                regions = reservations(child.pid)
                code = code_totals(CACHE, reservations(child.pid, code=True))
                info, err = arena.jit_info(child)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        if child.returncode or uart.read_bytes() != struct.pack("<I", count):
            raise RuntimeError(f"QEMU exit {child.returncode} or bad ARM checksum: {err[:400]!r}")

    def field(label, prefix=""):
        match = re.search(rf"^{label}\s+{prefix}(\d+)", info, re.M)
        if not match:
            raise RuntimeError(f"Missing info jit field {label}")
        return int(match[1])

    capacity = field("gen code size", r"\d+/")
    if field("TB invalidate count") or code["committed"] != code["executable"]:
        raise RuntimeError("Unexpected invalidation or fallback to eager code pages")
    return dict(stride=field("TB record stride"), blocks=field("TB count"), capacity=capacity,
                flushes=field("TB flush count"), code_committed=code["committed"],
                **arena_totals(capacity, regions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if os.name != "nt" or struct.calcsize("P") != 8:
        parser.error("Requires Windows x64 with 64-bit Python")
    if args.out and args.out.exists():
        parser.error("Choose a new output path")
    exe = args.qemu.resolve(strict=True)
    runs = []
    # Each endpoint starts a fresh guest. The backwards add chain consumes one
    # record per addition, with a few more for the driver and UART writes.
    for case, chunks in (("start", 0), ("flush", 96), ("refill", 176)):
        # Half a chunk of slack keeps the driver's extra records clear of
        # boundaries. The final run fills 80.5 chunks after its first flush.
        if case == "start":
            count = 4096
        else:
            per_chunk = CHUNK // runs[0]["stride"]  # Narrow chunks waste 64 bytes.
            count = chunks * per_chunk + per_chunk // 2
        pair = []
        for trim in (False, True):
            row = run(exe, count, trim)
            print(case, f"trim={int(trim)} checksum={count}", row, flush=True)
            runs.append(dict(case=case, trim=trim, checksum=count, **row))
            if row["stride"] not in (192, 256) or row["reserved"] != 24 * MIB:
                raise RuntimeError("Expected a compact or narrow 24 MiB record arena")
            per_chunk = CHUNK // row["stride"]
            full = row["reserved"] // CHUNK * per_chunk
            flushes, tail = divmod(count, full)
            if (row["flushes"] != flushes or not tail <= row["blocks"] < tail + 100 or
                    row["capacity"] != runs[0]["capacity"] or row["stride"] != runs[0]["stride"]):
                raise RuntimeError("Unexpected record layout, full clear count or live translations")
            live_bytes = ((row["blocks"] + per_chunk - 1) // per_chunk) * CHUNK
            expected = live_bytes
            if flushes:
                expected = max(live_bytes, KEEP if trim else row["reserved"])
            if row["committed"] != expected:
                raise RuntimeError(f"Expected {expected} bytes of committed record storage")
            if case != "refill" and row["code_committed"] != CPUS * BODY:
                raise RuntimeError("Expected only the four initial code regions")
            pair.append(row)
        if any(pair[0][k] != pair[1][k] for k in ("blocks", "code_committed")):
            raise RuntimeError("Trimming changed live translations or code commitment")
    if args.out:
        with args.out.open("x", encoding="ascii") as output:
            json.dump(dict(binary_sha256=sha256(exe), cache_mib=CACHE, cpus=CPUS, runs=runs),
                      output, indent=2)
            output.write("\n")


if __name__ == "__main__":
    main()
