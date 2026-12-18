"""Rewrite live A64 direct links in both directions on a bare virt machine.

Run relink.py QEMU [OTHER_QEMU] [--cache 1|64|3072]. No guest OS or disk.
"""
import argparse
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

import bench


CHECK = bench.START + 0x2000
CALLERS = tuple(bench.START + offset for offset in (0x4000, 0x8000, 0x8100, 0x8200))
TARGET = bench.START + 0x8C00
FALLTHROUGH = 4 * (1 + 4 * 3)  # initial ADD and four ADD/CMP/B.EQ groups
REPEATS = 3
VERSIONS = 8
RETURN = (0x13803400, 0xD65F03C0)  # ror w0,w0,#13 ; ret


def guest():
    image, expected = bytearray(), []

    def pc():
        return bench.START + len(image)

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def seek(address):
        image.extend(bytes(address - pc()))

    def mov(reg, value):
        assert 0 <= value <= bench.MASK
        emit(0xD2800000 | (value & 65535) << 5 | reg)
        if value >> 16:
            emit(0xF2A00000 | (value >> 16) << 5 | reg)

    def add(value):
        assert 0 < value < 4096
        return 0x11000000 | value << 10  # add w0,w0,#value

    def bl(dest):
        emit(0x94000000 | (((dest - pc()) // 4) & 0x3FFFFFF))

    def branch(dest, ne=False):
        delta = (dest - pc()) // 4
        assert -(1 << 18) <= delta < (1 << 18)
        emit(0x54000000 | (delta & 0x7FFFF) << 5 | int(ne))

    def uart(reg):
        for shift in range(0, 32, 8):
            emit(0x5300001C | shift << 16 | (shift + 7) << 10 | reg << 5,
                 0xB90003BC)  # ubfx w28,wN,#shift,#8 ; str w28,[x29]

    # Stay at EL1 with the MMU off. All modifications are aligned 32-bit
    # writes to the same physical RAM from which the instructions execute.
    mov(29, 0x09000000)
    emit(0xD53BE01A)  # mrs x26,cntfrq_el0 for bench.measure
    uart(26)
    checksum = 0x634D281B
    mov(0, checksum)
    initial = {TARGET: 11}
    for i, src in enumerate(CALLERS):
        initial[src] = 100 * (i + 1)
        initial[src + FALLTHROUGH] = 1000 + 100 * i
    values = initial.copy()

    # Establish all links, then remove a source while the destination and
    # other callers stay live. Rebuild before replacing the shared target,
    # then replace just that caller's slot-0 destination. Check every call.
    updates = [None]
    for _ in range(VERSIONS):
        for src in CALLERS:
            updates.extend((src, TARGET, src + FALLTHROUGH))
    for step, address in enumerate(updates):
        if address is not None:
            values[address] += 1
            mov(12, address)
            mov(13, add(values[address]))
            emit(0xB900018D, 0xD50B7B2C, 0xD5033B9F,  # str w13,[x12] ; dc cvau ; dsb ish
                 0xD50B752C, 0xD5033B9F, 0xD5033FDF)  # ic ivau ; dsb ish ; isb
        bl(CHECK)
        for repeat in range(REPEATS):
            for i, src in enumerate(CALLERS):
                for path, prefix in enumerate((1, 3, 7, 15, 15)):
                    bonus = values[src + FALLTHROUGH] if path == 4 else 3 * values[TARGET]
                    checksum = bench.rol(checksum + values[src] + prefix + bonus, 19)
                    label = f"step={step} repeat={repeat} caller={i} path={path}"
                    expected.append((label, checksum, bench.MASK))
    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF ; b .

    seek(CHECK)
    emit(0xAA1E03FB)  # mov x27,x30
    mov(10, REPEATS)
    again = pc()
    for src in CALLERS:
        for path in range(5):
            mov(1, path)
            mov(2, 3)
            bl(src)
            uart(0)
    emit(0x7100054A)  # subs w10,w10,#1
    branch(again, ne=True)
    emit(0xAA1B03FE, 0xD65F03C0)  # mov x30,x27 ; ret

    # One cross-page and three same-page sources. Each sends slots 2,3,4
    # and 1 to the very same target, but slot 0 to its own fallthrough.
    for src in CALLERS:
        seek(src)
        emit(add(initial[src]))
        for i in range(4):
            emit(add(1 << i), 0x7100003F | i << 10)  # cmp w1,#i
            branch(TARGET)
        assert pc() == src + FALLTHROUGH
        emit(add(initial[pc()]), *RETURN)
    seek(TARGET)
    emit(add(initial[TARGET]), 0x71000442)  # subs w2,w2,#1
    branch(TARGET, ne=True)  # self-link among the other incoming links
    emit(*RETURN)
    return image, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path, nargs="+")
    parser.add_argument("--cache", type=int, choices=(1, 64, 3072), default=64)
    parser.add_argument("--layout", choices=("arena", "inline", "recycle"), default="arena")
    args = parser.parse_args()
    allocator = dict(VPHONE_TB_ARENA="1" if args.layout == "arena" else "0",
                     VPHONE_TB_RECYCLE="1" if args.layout == "recycle" else "0")
    image, expected = guest()
    for exe in args.qemu:
        with (tempfile.TemporaryDirectory() as folder,
              patch.dict(bench.BASE, allocator), patch.object(bench, "TASKS", ())):
            (Path(folder) / "bench.guest").write_bytes(image)
            bench.measure(exe.resolve(strict=True), folder, "upstream", {}, 0, expected,
                          args.cache, False, trace_entry=CALLERS[1])
            blocks = (Path(folder) / "ops.log").read_text(encoding="utf8").split("OP:")[1:]
            if len(blocks) < VERSIONS + 1 or any(
                    sorted(re.findall(r"^ +goto_tb \$0x([0-4])", b, re.MULTILINE)) != list("01234")
                    for b in blocks):
                raise RuntimeError("Expected all five direct slots after each caller rewrite")
        print(f"{exe.parent.name}/{exe.name} ({args.layout}): {len(expected)} calls checked, final checksum {expected[-1][1]:#010x}")


if __name__ == "__main__":
    main()
