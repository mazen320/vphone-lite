"""Verify partial TCG region reuse with 192-byte Windows x64 block records.

Run recycle.py CANDIDATE [--reference PREVIOUS_256_BYTE_BUILD]. Each build
runs once with full clears, then once with recycling. No phone or OS image.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

import arena


# Eight 2 MiB regions. Four vCPUs hold one each, but only CPU 0 runs code.
# At 8 MiB there would be no spare regions to recycle in this fixture.
CPUS, CACHE = 4, 16
COUNT, TAIL = 65536, 1024
EVENTS = ("tb_gen", "tb_first", "tb_again_samekey", "tb_recycle", "tb_flush", "tb_inval")


def program():
    """Walk an oversized chain twice, replaying its hot tail after each pass."""
    image = bytearray(arena.program(COUNT))
    idle = image.index(struct.pack("<II", 0xD503207F, 0x17FFFFFF))  # wfi ; b idle
    uart, halt = image[8:idle], image[idle:idle + 8]
    chain = len(image) - COUNT * 8  # add w0,w0,#1 ; b previous
    # Replace the first halt with a direct branch past the original chain.
    struct.pack_into("<I", image, idle, 0x14000000 | ((len(image) - idle) // 4))
    expected = [COUNT]
    for seed, length in ((1, TAIL), (2, COUNT), (3, TAIL)):
        dest = chain + (length - 1) * 8
        delta = (dest - len(image) - 4) // 4
        image.extend(struct.pack("<II", 0xD2800000 | seed << 5,  # mov x0,#seed
                                 0x94000000 | (delta & 0x3FFFFFF)))  # bl dest
        image.extend(uart)
        expected.append(seed + length)
    image.extend(halt)
    return image, struct.pack("<4I", *expected)


def event_totals(log):
    # The native logger divides each delta by the period. At exactly one
    # second the fields are counts, so no full clears or reuses round away.
    totals = Counter()
    for line in log.splitlines():
        if line.startswith("vphone-ev "):
            row = dict(re.findall(r"\b(\w+)=(\d+)", line))
            if not all(k in row for k in EVENTS):
                raise RuntimeError("Incomplete TCG event sample")
            totals.update({k: int(row[k]) for k in EVENTS})
    return totals


def check(info, events, stride, recycle):
    def field(label):
        match = re.search(rf"^{label}\s+(\d+)", info, re.MULTILINE)
        if not match:
            raise RuntimeError(f"Missing info jit field {label}")
        return int(match[1])

    if field("TB record stride") != stride:
        raise RuntimeError(f"Expected the {stride}-byte record build")
    live = field("TB count")
    if (field("TB flush count") != events["tb_flush"] + events["tb_recycle"]
            or field("TB invalidate count") != events["tb_inval"]):
        raise RuntimeError(f"QMP and TCG events disagree: {events}")
    if (not COUNT <= events["tb_first"] < COUNT + 100 or
            events["tb_again_samekey"] < COUNT // 2 or not 0 < live < COUNT):
        raise RuntimeError(f"Missing fresh or repeated translations: live={live}, {events}")
    if recycle:
        # With no full clear or guest code writes, every completed translation
        # either survives in the region trees or was individually invalidated.
        if (events["tb_recycle"] < 2 or events["tb_flush"] or
                events["tb_inval"] < COUNT or live + events["tb_inval"] != events["tb_gen"]):
            raise RuntimeError(f"Expected repeated partial recycling: live={live}, {events}")
    elif events["tb_flush"] < 2 or events["tb_recycle"] or events["tb_inval"]:
        raise RuntimeError(f"Expected full clears only: {events}")
    return dict(live=live, **events)


def run(exe, stride, recycle):
    image, expected = program()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(arena.BASE, VPHONE_TB_ARENA="0", VPHONE_TB_RECYCLE=str(int(recycle)),
               VPHONE_EVENT_STATS="1")
    args = [str(exe), "-M", "virt", "-accel", f"tcg,tb-size={CACHE},thread=multi",
            "-cpu", arena.CPU, "-m", "64M", "-smp", str(CPUS), "-nodefaults", "-display", "none",
            "-monitor", "none", "-nic", "none", "-serial", "file:result.bin", "-qmp", "stdio",
            "-device", f"loader,file=program.bin,addr={arena.START:#x},cpu-num=0,force-raw=on"]
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "program.bin").write_bytes(image)
        uart, log = folder / "result.bin", folder / "events.txt"
        # File redirection avoids a full stderr pipe if translation takes time.
        with (log.open("wb") as output,
              subprocess.Popen(args, cwd=folder, env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=output,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child):
            try:
                end = time.monotonic() + 90
                while not uart.exists() or uart.stat().st_size < len(expected):
                    if child.poll() is not None or time.monotonic() >= end:
                        raise RuntimeError(f"Missing ARM checksums: {log.read_bytes()[:400]!r}")
                    time.sleep(.05)
                # The guest sleeps in WFI. Allow the periodic event logger to
                # publish the final partial second before querying and quitting.
                time.sleep(2.1)
                info, _ = arena.jit_info(child)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        if child.returncode or uart.read_bytes() != expected:
            raise RuntimeError(f"QEMU exit {child.returncode} or stale ARM chain result")
        return check(info, event_totals(log.read_text(encoding="ascii", errors="replace")),
                     stride, recycle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    for path, stride in ((args.reference, 256), (args.candidate, 192)):
        if path:
            exe = path.resolve(strict=True)
            for recycle in (False, True):
                result = run(exe, stride, recycle)
                print(f"{stride} bytes, recycle={int(recycle)}, four checksums verified", result, flush=True)


if __name__ == "__main__":
    main()
