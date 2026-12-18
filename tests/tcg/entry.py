"""Check exact interrupt resumption and x64 poll emission on a synthetic ARM64 guest."""
import argparse
import csv
import os
from pathlib import Path
import re
from statistics import median
import struct
import subprocess
import tempfile
import time

import bench
import edge_guest as edge


POSITIONS = 37
PC = "VPHONE_LITE_PAGE_PC"
POLL = "VPHONE_LITE_FOLD_POLL"
DIRECT = "VPHONE_LITE_DIRECT_EXITS"


def ring(*, direct=False):
    """Each linked block starts with w2 equal to its index. All code fits in 4 KiB."""
    kernel, _ = edge.images(loop=True)
    words = []
    for _ in range(POSITIONS - 1):
        # A normal terminal branch (b .) permits a direct side exit.
        # Keep the original unreachable SVC for the other interrupt tests.
        words += [0x11000442, 0x34000041, 0x14000000 if direct else 0xD4000001]
    # mov w2,#0 / b first
    words.extend([0x52800002, 0x14000000 | (-(len(words) + 1) & 0x3FFFFFF)])
    return kernel, struct.pack(f"<{len(words)}I", *words)


def interrupt(q, uart):
    uart.settimeout(10)
    if uart.recv(1) != b"R":
        raise RuntimeError("Missing UART handshake")
    uart.sendall(b"\0")
    seen = set()
    for i in range(64):
        time.sleep(.05 if i == 0 else .003)
        q.cmd("stop")
        text = q.cmd("human-monitor-command", **{"command-line": "info registers"})["return"]
        pc = int(re.search(r"\bPC=([0-9a-fA-F]+)", text)[1], 16)
        index = int(re.search(r"\bX02=([0-9a-fA-F]+)", text)[1], 16)
        if index >= POSITIONS or pc != edge.USER + index * 12:
            raise RuntimeError(f"Stop {i} expected block {index}, got PC {pc:#x}")
        seen.add(index)
        q.cmd("cont")
    if len(seen) < 4:
        raise RuntimeError("Insufficient movement between stops")
    print(f"64 interrupts, {len(seen)} different entry PCs verified")


def poll_sizes(exe, fold):
    # The fork reports individual host block lengths without instruction
    # text. Vary alignment so padding cannot hide every one-byte saving.
    words = []
    for n in range(6):
        words.extend(0x91040000 | (r << 5) | r for r in range(n))  # add xN,xN,#256
        words.append(0x14000001)  # b .+4
    end = bench.START + 4 * len(words)
    words.extend([0xD2800100, 0xF2B08000, 0xD4000002, 0x14000000])  # PSCI system off
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(bench.BASE)
    env.update({"VPHONE_LONG_TB": "0", POLL: str(fold)})
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "poll.guest").write_bytes(struct.pack(f"<{len(words)}I", *words))
        args = [str(exe), "-M", "virt", "-cpu", bench.CPU, "-m", "64M", "-smp", "1",
                "-accel", "tcg,tb-size=64,thread=multi", "-nodefaults", "-display", "none",
                "-monitor", "none", "-nic", "none", "-serial", "none",
                "-d", "op_opt,out_asm", "-dfilter", f"{bench.START:#x}..{end-1:#x}",
                "-D", "poll.log", "-device",
                f"loader,file=poll.guest,addr={bench.START:#x},cpu-num=0,force-raw=on"]
        subprocess.run(args, env=env, cwd=tmp, stdin=subprocess.DEVNULL, timeout=30,
                       check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        trace = (Path(tmp) / "poll.log").read_text(encoding="ascii", errors="replace")
    sizes = [int(s) for s in re.findall(r"OUT: \[size=(\d+)\]", trace)]
    if len(sizes) != 6 or trace.count("brcond_i32") != 6:
        raise RuntimeError("Expected six interrupt checks in the optimized IR")
    return sizes


def branch_image(n, *, mixed=False):
    """20,971,520 dynamic guards per selector with the normal 40-pass driver."""
    kernel, _ = edge.images(loop=True)
    count = (1 << 19) // n
    words = [0x52800004 | count << 5]  # mov w4,#count
    # add w2,w2,#1 / cbz w1,+8 / add w2,w2,#1
    if mixed:
        # EOR w1,w1,#1 reverses every guard's direction on the next pass.
        # CBZ and CBNZ alternate so half the guards are taken each time.
        if n % 2:
            raise ValueError("Mixed guards require an even count")
        words.append(0x52000021)
        words.extend([0x11000442, 0x34000041, 0x11000442,
                      0x11000442, 0x35000041, 0x11000442] * (n // 2))
    else:
        words.extend([0x11000442, 0x34000041, 0x11000442] * n)
    # subs w4,w4,#1 / b.ne first guard / svc #0
    words.extend([0x71000484, 0x54000001 | (-len(words) & 0x7FFFF) << 5, 0xD4000001])
    return kernel, struct.pack(f"<{len(words)}I", *words)


def timing(q, uart, *, mixed=False):
    uart.settimeout(15)
    with uart.makefile("rb") as reader:
        if reader.read(1) != b"R":
            raise RuntimeError("Missing UART handshake")
        samples = [[], []]
        for i in range(4):
            for selector in (0, 1):
                start = time.perf_counter()
                uart.sendall(bytes([selector]))
                raw = reader.read(4)
                elapsed = time.perf_counter() - start
                per_pass = 3 << 18 if mixed else (1 + selector) << 19
                if raw != struct.pack("<I", edge.PASSES * per_pass):
                    raise RuntimeError(f"Guest checksum mismatch for selector {selector}")
                if i:
                    samples[selector].append(elapsed * 1000)
    return [round(median(s), 4) for s in samples]


def translation_size(q, page, stride, *, direct=None):
    """Read the aggregate only after timing, including the small EL1 driver."""
    report = q.cmd("human-monitor-command", **{"command-line": "info jit"})["return"]

    def value(name):
        match = re.search(r"^" + re.escape(name) + r"[ \t]+(\d+)", report, re.M)
        if not match:
            raise RuntimeError(f"Missing {name} counter")
        return int(match[1])

    mode = {"0": 0, "1": 1, "packed": 2}[page]
    active = value("Lite page blocks")
    packed = value("Lite packed blocks")
    if (value("Lite page PC") != mode or bool(active) != bool(mode)
            or bool(packed) != (mode == 2) or packed > active
            or value("TB record stride") != stride or value("TB flush count") != 0):
        raise RuntimeError("Unexpected PC mode, block counts or cache reset")
    sizes = [value("gen code size"), value("TB count"), active, packed]
    if direct is not None:
        blocks, sites = value("Lite direct blocks"), value("Lite direct sites")
        if bool(blocks) != bool(direct) or blocks > packed or not blocks <= sites <= 5 * blocks:
            raise RuntimeError("Unexpected conditional branch coverage")
        sizes.extend([blocks, sites])
    return sizes


def compare(exe, output, packed=False, stride=256):
    modes = [("0", "0"), ("1", "0"), ("packed", "0")] if packed else [
        ("0", "0"), ("0", "1"), ("1", "0"), ("1", "1")]
    size_fields = ["used_bytes", "blocks", "page_blocks", "packed_blocks"] if packed else []
    with output.open("x", encoding="ascii", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["guards", "round", "page_pc", "fold_poll", "taken_ms",
                         "fallthrough_ms", *size_fields])
        for size in (32, 256, 2048):
            sample = branch_image(size)
            for i in range(4):
                for page, poll in modes if i % 2 == 0 else reversed(modes):
                    settings = {PC: page, POLL: poll}

                    def trial(q, uart):
                        times = timing(q, uart)
                        if packed:
                            times.extend(translation_size(q, page, stride))
                        return times

                    values = edge.with_guest(exe, sample, settings, trial, cache=64)
                    writer.writerow([size, i + 1, page, poll, *values])
            print(f"Measured {len(modes)} settings with {size} guards")


def direct_compare(exe, output):
    """Compare the same packed exit settings with only the conditional patch site changed."""
    with output.open("x", encoding="ascii", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["guards", "round", "direct", "mixed", "selector0_ms", "selector1_ms",
                         "used_bytes", "blocks", "page_blocks", "packed_blocks", "direct_blocks", "sites"])
        for size in (32, 256, 2048):
            for mixed in (False, True):
                sample = branch_image(size, mixed=mixed)
                for i in range(6):
                    for enabled in (0, 1) if i % 2 == 0 else (1, 0):
                        settings = {PC: "packed", POLL: "0", DIRECT: str(enabled)}

                        def trial(q, uart):
                            times = timing(q, uart, mixed=mixed)
                            return times + translation_size(q, "packed", 256, direct=enabled)

                        values = edge.with_guest(exe, sample, settings, trial, cache=64)
                        writer.writerow([size, i + 1, enabled, int(mixed), *values])
            print(f"Measured direct branches with {size} guards")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--timings", type=Path, help="Also save synthetic branch timings in a new CSV")
    parser.add_argument("--direct", action="store_true",
                        help="Check direct conditional exits in packed mode and compare them in --timings")
    parser.add_argument("--packed", action="store_true", help="Check packed exits and compare PC modes")
    parser.add_argument("--stride", type=int, choices=(192, 256), default=256,
                        help="Expected TB record size for --packed --timings")
    args = parser.parse_args()
    exe = args.candidate.resolve(strict=True)
    if args.direct:
        if args.stride != 256 or args.packed:
            parser.error("Use --direct on its own with 256-byte translation records")
        bench.check_profile(parser, exe, "direct-exits")
        def validate(q, uart):
            interrupt(q, uart)
            sizes = translation_size(q, "packed", 256, direct=True)
            if sizes[-2:] != [POSITIONS - 1] * 2:
                raise RuntimeError("Expected a direct branch at each conditional entry")

        edge.with_guest(exe, ring(direct=True), {PC: "packed", DIRECT: "1"}, validate, cache=64)
        if args.timings:
            direct_compare(exe, args.timings)
        return
    normal, folded = (poll_sizes(exe, i) for i in (0, 1))
    savings = [a - b for a, b in zip(normal, folded)]
    if max(savings) != 4 or not set(savings) <= {0, 4}:
        raise RuntimeError(f"Unconfirmed poll folding, block sizes {normal} vs {folded}")
    print(f"Six x64 blocks (bytes) {normal} -> {folded}")
    settings = [(0, 0), (0, 1), (1, 0), (1, 1)]
    if args.packed:
        settings.extend([("packed", 0), ("packed", 1)])
    for page, fold in settings:
        print(f"Page PC {page}, folded poll {fold}")
        edge.with_guest(exe, ring(), {PC: str(page), POLL: str(fold)}, interrupt, cache=64)
    if args.timings:
        compare(exe, args.timings, args.packed, args.stride)


if __name__ == "__main__":
    main()
