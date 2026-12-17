"""Compare the same ARM64 TCG executable with the embedded TLB off and on."""
import argparse
import json
import mmap
from pathlib import Path
import random
import statistics
import struct
import tempfile
from unittest.mock import patch

import bench

SWITCH = "VPHONE_LITE_FIXED_TLB"
PAGE = 1 << 14
ROOT, LEAVES = 0x40110000, 0x40114000
DATA, USER = 0x40200000, 0x42000000
PAN_OFF, PAN_ON = 0xD500409F, 0xD500419F
LDR, LDTR = 0xB9400140, 0xB8400940  # ldr / ldtr w0,[x10]
UNROLL = 8


def chain(pages, steps):
    """A single cycle. Vary the offset in each page to avoid one host cache set."""
    rng = random.Random(421)
    order = [i * PAGE + 64 * rng.randrange(PAGE // 64) for i in range(pages)]
    rng.shuffle(order)
    links = dict(zip(order, order[1:] + order[:1]))
    value = 0x6D3D
    for i in range(steps):
        value = bench.rol(value + order[(i + 1) % pages], 19)
    return order[0], links, value


def guest(pages, steps, samples):
    """Build a freestanding EL1 image for virt. No firmware or assembler required."""
    start, links, checksum = chain(pages, steps)
    image, checks, expected = bytearray(), {}, []

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def mov(reg, value):
        emit(0xD2800000 | ((value & 65535) << 5) | reg)
        for i in range(1, 4):
            part = (value >> (i * 16)) & 65535
            if part:
                emit(0xF2800000 | (i << 21) | (part << 5) | reg)

    def bne(pos):
        offset = (pos - len(image)) // 4
        assert -(1 << 18) <= offset < 0
        emit(0x54000001 | ((offset & 0x7FFFF) << 5))

    def uart(reg):
        for shift in range(0, 32, 8):
            emit(0x5300001C | shift << 16 | (shift + 7) << 10 | reg << 5,
                 0xB90003BC)  # ubfx w28,wN,#shift,#8 then str w28,[x29]

    # Same 36-bit TTBR0 regime as bench.py, with a level 3 table for USER.
    mov(13, 0)  # exception count
    mov(10, bench.VECTORS)
    emit(0xD518C00A)  # msr vbar_el1,x10
    mov(28, ROOT)
    emit(0xD518201C)
    mov(28, 0xFF)
    emit(0xD518A21C)
    mov(28, (2 << 32) | (2 << 30) | (1 << 23) | (28 << 16) | (2 << 14) | 28)
    emit(0xD518205C, 0xD5033FDF)
    mov(28, 5)
    emit(0xD538101B, 0xAA1C037B, 0xD518101B, 0xD5033FDF, PAN_OFF)
    mov(29, 0x09000000)
    emit(0xD53BE01A)  # mrs x26,cntfrq_el0
    uart(26)
    mov(25, samples + 1)
    again = len(image)
    # All code runs at EL1. LDTR requests EL0 data permissions (index 0).
    # EL1 data uses index 2 or, with privileged access never set, index 4.
    for name, base, pan, load in (("el1", USER, PAN_OFF, LDR),
                                  ("unprivileged", USER, PAN_OFF, LDTR),
                                  ("el1_pan", DATA, PAN_ON, LDR)):
        checks[name] = checksum
        emit(pan)
        mov(0, start)
        mov(1, steps // UNROLL)
        mov(2, 0x6D3D)
        mov(3, base)
        emit(0xD53BE050)  # mrs x16,cntvct_el0
        loop = len(image)
        for _ in range(UNROLL):
            emit(0x8B00006A, load, 0x0B000042, 0x13823442)  # address, next, add, ror #13
        emit(0x71000421)  # subs w1,w1,#1
        bne(loop)
        emit(0xD53BE058, 0xCB100318, 0xD360FF1B)  # elapsed ticks, high half
        uart(24)
        uart(27)
        uart(2)
    emit(0x71000739)  # subs w25,w25,#1
    bne(again)
    emit(PAN_OFF)

    def read(address, value, name, op=LDR):
        mov(10, address)
        emit(op)
        uart(0)
        expected.append((name, value, bench.MASK))

    def write(address, value):
        mov(10, address)
        mov(1, value)
        emit(0xB9000141)  # str w1,[x10]

    # A 16 MiB stride collides at either 4 or 16 KiB target page size.
    other, high = USER + 1024 * PAGE, USER + (1 << 32)
    tags = [(USER, 0xAABBCCDD), (other, 0x11002200), (high, 0x88FF99EE)]
    for address, value in tags:
        write(address, value)
    for op in (LDR, LDTR):
        for address, value in tags * 2:
            read(address, value, f"tag {address:#x} op {op:#x}", op)
    read(DATA, tags[0][1], "physical alias")
    write(USER + PAGE - 2, 0xABCDEF12)
    read(DATA + PAGE - 2, 0xABCDEF12, "unaligned crossing")
    read(USER + PAGE - 2, 0xABCDEF12, "unprivileged crossing", LDTR)
    # The page at other aliases DATA + 2*PAGE, far from its virtual neighbor.
    boundary = DATA + 1024 * PAGE
    write(boundary - 4, 0x13572468)
    write(boundary, 0x9BDFACE0)
    write(other - 2, 0x54327610)
    read(other - 2, 0x54327610, "noncontiguous crossing", LDTR)
    read(boundary - 4, 0x76102468, "crossing first fragment")
    read(DATA + 2 * PAGE, 0x11005432, "crossing second fragment")
    read(boundary, 0x9BDFACE0, "physical neighbor unchanged")

    def remap(leaf, invalidate):
        # Break before make. The TLBI operand uses bits [55:12] for all granules.
        mov(5, LEAVES)
        mov(6, USER >> 12)
        mov(7, leaf)
        emit(0xF90000BF, 0xD5033A9F, invalidate, 0xD5033B9F, 0xD5033FDF,
             0xF90000A7, 0xD5033A9F, 0xD5033FDF)

    replacement = 0x12BC56ED
    write(DATA + PAGE, replacement)
    read(USER, tags[0][1], "old mapping")
    read(USER, tags[0][1], "old user mapping", LDTR)
    remap((DATA + PAGE) | 0x743, 0xD5088766)  # tlbi vaae1,x6
    read(USER, replacement, "new mapping")
    read(USER, replacement, "new user mapping", LDTR)
    write(USER, replacement + 1)
    read(DATA + PAGE, replacement + 1, "new writable alias")
    remap((DATA + PAGE) | 0x7C3, 0xD508871F)  # tlbi vmalle1, read only
    mov(14, 0)
    write(USER, 0xDEADBEEF)
    uart(14)
    expected.append(("level 3 write permission fault", 0x9400004F, 0xFC00007F))
    read(USER, replacement + 1, "rejected write")
    mov(14, 0)
    emit(PAN_ON, LDR, PAN_OFF)  # x10 still addresses USER
    uart(14)
    expected.append(("PAN read permission fault", 0x9400000F, 0xFC00007F))
    read(USER, replacement + 1, "read after clearing PAN")
    uart(13)
    expected.append(("exception count", 2, bench.MASK))
    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF

    def seek(addr):
        image.extend(bytes(addr - bench.START - len(image)))

    seek(ROOT)
    root = [0] * 2048
    root[4] = 0x08000000 | 0x405  # PL011
    root[32] = 0x40000000 | 0x701  # kernel RAM
    root[33] = LEAVES | 3
    root[161] = 0x42000000 | 0x741  # same low 32 bits, different RAM
    image.extend(struct.pack("<2048Q", *root))
    leaves = [(DATA + i * PAGE) | 0x743 for i in range(1024)]
    leaves.append((DATA + 2 * PAGE) | 0x743)
    image.extend(struct.pack("<2048Q", *(leaves + [0] * (2048 - len(leaves)))))
    for offset in (0, 0x200):
        seek(bench.VECTORS + offset)
        # Record ESR_EL1 and skip the expected faulting instruction.
        emit(0x110005AD, 0xD538520E, 0xD538402F, 0x910011EF, 0xD518402F, 0xD69F03E0)
    seek(DATA + PAGE * pages)
    for offset, nxt in links.items():
        struct.pack_into("<I", image, DATA - bench.START + offset, nxt)
    return image, checks, expected


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu", type=Path)
    p.add_argument("--rounds", type=int, default=4)
    p.add_argument("--samples", type=int, default=3)
    p.add_argument("--pages", type=int, default=128)
    p.add_argument("--steps", type=int, default=1048576)
    p.add_argument("--control", choices=("off", "table"), default="off",
                   help="Compare against the default or fixed tables without inline addressing")
    p.add_argument("--out", type=Path)
    opts = p.parse_args()
    if opts.out and opts.out.exists():
        p.error("Choose a new output path")
    if not (1 <= opts.rounds <= 20 and 1 <= opts.samples <= 10 and 2 <= opts.pages <= 1024):
        p.error("Use 1..20 rounds, 1..10 samples and 2..1024 pages")
    if not 8 <= opts.steps <= 16777216 or opts.steps % UNROLL:
        p.error("Use 8..16777216 steps in multiples of 8")
    exe = opts.qemu.resolve(strict=True)
    with exe.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as binary:
        if binary.find(SWITCH.encode() + b"\0") < 0:
            p.error(f"Executable lacks {SWITCH}")
    image, checks, expected = guest(opts.pages, opts.steps, opts.samples)
    rows = []
    # Reuse the pinned virt machine, UART parser and warm-up handling from bench.
    control = {} if opts.control == "off" else {SWITCH: "table"}
    profiles = {opts.control: control, "on": {SWITCH: "1"}}
    with tempfile.TemporaryDirectory() as folder, patch.object(bench, "TASKS", tuple(checks)), \
            patch.dict(bench.PROFILES, profiles):
        (Path(folder) / "bench.guest").write_bytes(image)
        for i in range(opts.rounds):
            for name in (profiles if i % 2 == 0 else reversed(profiles)):
                values = bench.measure(exe, folder, name, checks, opts.samples, expected, 64, False)
                rows.append(dict(profile=name, round=i + 1, **values))
    print(f"Verified {len(expected)} memory checks and all chain checksums per process")
    for task in checks:
        baseline, on = ([statistics.median(row["samples_ms"][task]) for row in rows
                         if row["profile"] == name] for name in profiles)
        a, b = statistics.median(baseline), statistics.median(on)
        wins = sum(y < x for x, y in zip(baseline, on))
        print(f"{task:14} {opts.control} {a:.3f} ms  on {b:.3f} ms  {100*(b/a-1):+.1f}%  faster {wins}/{opts.rounds}")
    if opts.out:
        report = dict(cpu=bench.CPU, binary_sha256=bench.sha256(exe), base=bench.BASE,
                      profiles=profiles, page_bytes=PAGE, pages=opts.pages, steps=opts.steps,
                      checks=checks, memory_checks=len(expected), records=rows)
        opts.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
