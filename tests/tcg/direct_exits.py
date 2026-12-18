"""Exercise cold, linked and rewritten EL0 conditional exits on ARM64 virt.

Run direct_exits.py CANDIDATE on the compact Win64 build. Add --narrow for
the 192-byte build, which must retain ordinary jumps even when requested.
The 3072 MiB fallback run uses the on-demand code allocation mode.
"""
import argparse
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

import bench
import bit_test
import page_pc
from edge_guest import USER
from longer import LEAVES, ROOT


SWITCH = "VPHONE_LITE_DIRECT_EXITS"
ENTRY = 0x3E0
# Three forward side exits, one terminal backward exit and fallthrough.
# Keep even the zero-offset destination on the same 4 KiB guest page.
TARGETS = (0x600, 0x800, 0xA00, 0, ENTRY + 32)
SLOTS = (2, 3, 4, 1, 0)
UPDATES = (None, *TARGETS, ENTRY, *reversed(TARGETS))
REPEATS = 3
DRIVER = bench.START + 0x1000


def guest():
    image, expected = bytearray(), []

    def pc():
        return bench.START + len(image)

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def seek(address):
        image.extend(bytes(address - pc()))

    def mov(reg, value):
        emit(0xD2800000 | (value & 65535) << 5 | reg)
        for i in range(1, 4):
            part = value >> (16 * i) & 65535
            if part:
                emit(0xF2800000 | i << 21 | part << 5 | reg)

    def uart(reg):
        for shift in range(0, 32, 8):
            emit(0x5300001C | shift << 16 | (shift + 7) << 10 | reg << 5,
                 0xB90003BC)  # ubfx w28,wN,#shift,#8 then str w28,[x29]

    def add(value):
        assert 0 < value < 4096
        return 0x11000084 | value << 10  # add w4,w4,#value

    # Same masked EL0t and 16 KiB TTBR0 mappings as page_pc.py. EL1
    # modifies a private RAM page through its identity-mapped alias.
    mov(10, bench.VECTORS)
    emit(0xD518C00A)
    mov(28, ROOT)
    emit(0xD518201C)
    mov(28, 0xFF)
    emit(0xD518A21C)
    mov(28, (2 << 32) | (2 << 30) | (1 << 23) | (28 << 16) | (2 << 14) | 28)
    emit(0xD518205C, 0xD5033FDF)
    mov(28, 5)
    emit(0xD538101B, 0xAA1C037B, 0xD518101B, 0xD5033FDF)
    mov(29, 0x09000000)
    emit(0xD53BE01A)
    uart(26)  # bench.measure's CNTFRQ header
    mov(20, USER + ENTRY)

    # Rewrite one destination at a time with the caller still live. Then
    # replace the caller itself and repeat in reverse order. Inspect every
    # result, including the first invocation before a link can be patched.
    initial = {dst: 100 * (i + 1) for i, dst in enumerate(TARGETS)}
    initial[ENTRY] = 1
    values = initial.copy()
    seed = 0xFFFFFFC0
    for stage, offset in enumerate(UPDATES):
        if offset is not None:
            values[offset] += 17
            mov(12, page_pc.CODE + offset)
            mov(13, add(values[offset]))
            mov(14, USER + offset)
            emit(0xB900018D, 0xD50B7B2C, 0xD5033B9F,  # str w13,[x12] ; dc cvau,x12 ; dsb ish
                 0xD50B752E, 0xD5033B9F, 0xD5033FDF)  # ic ivau,x14 ; dsb ish ; isb
        emit(0x94000000 | ((DRIVER - pc()) // 4))  # bl driver
        for repeat in range(REPEATS):
            for i, dst in enumerate(TARGETS):
                label = f"stage={stage} repeat={repeat} slot={SLOTS[i]}"
                total = seed + values[ENTRY] + (0, 2, 6, 14, 14)[i] + values[dst]
                for field, value in (("sum", total), ("ADR", USER + dst + 4),
                                     ("ESR", 0x56000001 + i), ("ELR", USER + dst + 12),
                                     ("SPSR", 0x3C0 | (i + 1) << 28)):
                    expected.append((f"{label} {field}", value & bench.MASK, bench.MASK))
    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF

    seek(DRIVER)
    mov(23, REPEATS)
    again = pc()
    for i in range(len(TARGETS)):
        mov(0, int(i != 0))
        mov(1, int(i == 1))
        mov(2, 0 if i == 2 else 1 << 5)
        mov(3, 1 << 37 if i == 3 else 0)
        mov(4, seed)
        mov(21, 0x3C0 | (i + 1) << 28)
        emit(0xD5184034, 0xD5184015,  # ELR_EL1, SPSR_EL1
             0x10000051, 0xD69F03E0)  # adr x17,.+8 then eret
        for reg in (4, 5, 10, 11, 12):
            uart(reg)
    emit(0x710006F7)  # subs w23,w23,#1
    emit(0x54000001 | (((again - pc()) // 4) & 0x7FFFF) << 5, 0xD65F03C0)
    seek(bench.VECTORS + 0x400)
    emit(0xD538520A, 0xD538402B, 0xD538400C, 0xD61F0220)  # ESR, ELR, SPSR, br x17

    seek(ROOT)
    root = [0] * 2048
    root[4], root[32], root[USER >> 25] = 0x08000405, 0x40000701, LEAVES | 3
    image.extend(struct.pack("<2048Q", *root))
    seek(LEAVES)
    image.extend(struct.pack("<Q", page_pc.CODE | 0x743))
    for offset in sorted(initial):
        seek(page_pc.CODE + offset)
        if offset != ENTRY:
            emit(add(initial[offset]), 0x10000005, 0xD4000001 | (TARGETS.index(offset) + 1) << 5)
            continue
        for r, dst in enumerate(TARGETS[:-1]):
            emit(add(1 << r))
            words = (page_pc.CODE + dst - pc()) // 4
            if r < 2:
                emit((0xB4000000 if r == 0 else 0x35000001) | words << 5)  # cbz x0 / cbnz w1
            else:
                emit(bit_test.branch(5 if r == 2 else 37, r == 3, r, words))  # tbz / tbnz
        assert pc() == page_pc.CODE + TARGETS[-1]
    return image, expected


def check_trace(trace, direct, packed):
    """Verify emission and actual link installation without exporting host pointers."""
    page_pc.check_order(trace, "packed" if packed else "page-pc", slots=5)
    blocks = trace.split("OP:")[1:]
    if len(blocks) != 2:
        raise RuntimeError(f"Expected two translations of the caller, got {len(blocks)}")
    for block in blocks:
        markers = re.findall(r"^lite-direct slot=(\d+) disp=(\d+) reset=(\d+)$", block, re.M)
        slots = sorted(int(slot) for slot, _, _ in markers)
        if slots != ([1, 2, 3, 4] if direct else []):
            raise RuntimeError(f"Unexpected direct exit slots {slots}")
        for _, disp, reset in markers:
            if int(disp) % 4 or int(reset) <= int(disp) + 10:
                raise RuntimeError("Unaligned displacement or missing unlinked fallback")

    # The execution trace is filtered to the entry PC. Link records can
    # include unrelated blocks, so count only those from these two callers.
    callers = set(re.findall(r"^Trace 0: (\S+) \[", trace, re.M))
    if len(callers) != 2:
        raise RuntimeError(f"Expected two executed caller versions, got {len(callers)}")
    links = re.findall(r"^Linking TBs (\S+) index (\d+) -> (\S+)$", trace, re.M)
    for caller in callers:
        for slot in SLOTS:
            targets = {dst for src, n, dst in links if src == caller and int(n) == slot}
            if len(targets) != 2:
                raise RuntimeError(f"Slot {slot} linked to {len(targets)} destinations, expected two")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--narrow", action="store_true", help="expect fallback on a 192-byte build")
    args = parser.parse_args()
    exe = args.candidate.resolve(strict=True)
    image, expected = guest()
    for name, mode, request, cache in (("off", "packed", 0, 64), ("on", "packed", 1, 64),
                                      ("unpacked", "1", 1, 64), ("far", "packed", 1, 3072)):
        settings = {page_pc.SWITCH: mode, SWITCH: str(request), "VPHONE_LITE_LAZY_CODE": "1"}
        with patch.dict(bench.PROFILES, {name: settings}), patch.object(bench, "TASKS", ()):
            if not args.narrow:
                bench.check_profile(parser, exe, name)
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "bench.guest").write_bytes(image)
                bench.measure(exe, folder, name, {}, 0, expected, cache, False,
                              trace_entry=USER + ENTRY, trace_exec=True)
                trace = (Path(folder) / "ops.log").read_text(encoding="utf8")
            direct = name == "on" and not args.narrow
            check_trace(trace, direct, mode == "packed")
        print(f"{name}, {cache} MiB: direct={direct}, {len(expected) // 5} EL0 calls, "
              f"{len(expected)} UART words, five slots linked and relinked on two caller versions")


if __name__ == "__main__":
    main()
