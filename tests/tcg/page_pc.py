"""Exercise linked A64 EL0 exits with shared code and distinct data at two live VAs.

Run page_pc.py QEMU to check both settings in a patched executable. Add
--packed to check five same-page exits and a third setting. Use page_pc.py
STOCK --reference-only for the fixture alone, or page_pc.py STOCK CANDIDATE
to compare builds. No OS image, firmware, disk or guest NIC.
"""
import argparse
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

import bench
from edge_guest import USER
from longer import ALIAS, LEAVES, PAGE, RET, ROOT

SWITCH = "VPHONE_LITE_PAGE_PC"
CODE = bench.TABLE
ENTRY = 0x680
LEAF = 0x280
# Some virt builds still use 4 KiB translation pages with 16 KiB TG0.
# Keep the first side exit and both terminal edges inside the first 4 KiB.
# Other guards cross 4 KiB boundaries inside this shared 16 KiB granule.
PATHS = (0xE80, 0x1490, 0x3FE0, 0xCB0, ENTRY + 32)
# All five targets share the first 4 KiB. Slot 1 branches backwards to
# offset zero. Slot 4 lands on the last word, so the next ADRP at 0x1000
# also checks the PC on the transition to the following translation page.
PACKED_PATHS = (0xE80, 0x9F0, 0xFFC, 0, ENTRY + 32)
LITERALS = (0x0123456789ABCDEF, 0xFEDCBA9876543210)
PASSES = 6


def guest(paths=PATHS):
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

    # Masked EL0t under the normal 16 KiB TG0 translation regime. Enable
    # alignment checks, and keep the test kernel, tables and UART EL1-only.
    mov(10, bench.VECTORS)
    emit(0xD518C00A)
    mov(28, ROOT)
    emit(0xD518201C)
    mov(28, 0xFF)
    emit(0xD518A21C)
    mov(28, (2 << 32) | (2 << 30) | (1 << 23) | (28 << 16) | (2 << 14) | 28)
    emit(0xD518205C, 0xD5033FDF)
    mov(28, 7)
    emit(0xD538101B, 0xAA1C037B, 0xD518101B, 0xD5033FDF)
    mov(29, 0x09000000)
    emit(0xD53BE01A)
    uart(26)  # bench.measure's CNTFRQ header

    # One persistent address space. Alternate aliases after every launch,
    # keeping both mapped throughout. Warm passes revisit every linked path.
    cases = 0
    for turn in range(PASSES):
        for i, path in enumerate(paths):
            loop = 0x100 + 16 * i
            for high, literal in enumerate(LITERALS):
                base = USER + high * ALIAS
                # Alternate an alignment abort on a mapped page and a
                # level-three translation fault at an aligned, unmapped VA.
                fault = base + (PAGE * 2 + 0x88 if turn % 2 else PAGE + 1)
                sentinel = 0xBEEF0000 + cases
                cases += 1
                mov(0, i)
                mov(5, sentinel)
                mov(8, fault)
                mov(14, 0)
                mov(19, 3)
                mov(20, base + ENTRY)
                mov(21, 0x3C0)
                emit(0xD5184034, 0xD5184015,  # ELR_EL1, SPSR_EL1
                     0x10000051, 0xD69F03E0)  # adr x17,.+8 then eret
                label = f"pass={turn + 1} path={i} high={high}"

                def check(reg, field, value, wide=True):
                    uart(reg)
                    expected.append((f"{label} {field}", value & bench.MASK, bench.MASK))
                    if wide:
                        emit(0xD360FC1B | reg << 5)  # lsr x27,xN,#32
                        uart(27)
                        expected.append((f"{label} {field} high", value >> 32, bench.MASK))

                flags = bench.cc_oracle(i, min(i, 3), 32, False)[0]
                check(1, "ADR", base + path)
                check(2, "ADRP", ((base + path + 4) & ~4095) + 4096)
                check(3, "LDR literal", literal)
                check(4, "return PC", base + path + 16)
                check(5, "fault destination", sentinel)
                check(6, "abort resume PC", base + LEAF + 4)
                check(7, "BL link", base + path + 16)
                check(9, "loop PC", base + loop)
                check(10, "abort SPSR", flags | 0x3C0, False)
                check(11, "abort ESR", 0x92000007 if turn % 2 else 0x92000021, False)
                check(12, "abort ELR", base + LEAF)
                check(13, "abort FAR", fault)
                check(15, "SVC SPSR", flags | 0x3C0, False)
                check(16, "SVC ESR", 0x56000000 | (i + 1), False)
                check(18, "SVC ELR", base + loop + 16)
                check(19, "loop counter", 0, False)
                check(30, "final LR", base + path + 16)
    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF

    # Lower EL A64 synchronous vector. Capture the first exception and
    # resume at the next instruction. Return to the driver on the second.
    seek(bench.VECTORS + 0x400)
    emit(0xB500012E,  # cbnz x14,.+36
         0xD538400A, 0xD538520B, 0xD538402C, 0xD538600D,  # SPSR, ESR, ELR, FAR
         0xD280002E, 0x9100118F, 0xD518402F, 0xD69F03E0,  # x14=1, eret to ELR+4
         0xD538400F, 0xD5385210, 0xD5384032, 0xD61F0220)  # SPSR, ESR, ELR, br x17

    seek(ROOT)
    root = [0] * 2048
    root[4] = 0x08000405
    root[32] = 0x40000701
    for high in range(2):
        root[(USER + high * ALIAS) >> 25] = (LEAVES + high * PAGE) | 3
    image.extend(struct.pack("<2048Q", *root))
    for high in range(2):
        leaves = [CODE | 0x743, (CODE + (1 + high) * PAGE) | 0x743] + [0] * 2046
        image.extend(struct.pack("<2048Q", *leaves))

    def routine(i, path):
        seek(CODE + path)
        emit(0x10000001, 0xB0000002)  # adr x1,. then adrp x2,+4096
        emit(0x58000003 | ((CODE + PAGE - pc()) // 4) << 5)  # ldr x3,literal
        emit(0x94000000 | (((CODE + LEAF - pc()) // 4) & 0x3FFFFFF))  # bl leaf
        emit(0x10000004)  # adr x4,.
        emit(0x14000000 | (((CODE + 0x100 + 16 * i - pc()) // 4) & 0x3FFFFFF))

    if 0 in paths:
        routine(paths.index(0), 0)
    seek(CODE + 0x100)
    for i in range(len(paths)):
        emit(0x10000009,  # adr x9,.
             0x51000673, 0x35FFFFD3,  # sub w19,w19,#1 then cbnz w19,.-8
             0xD4000001 | (i + 1) << 5)  # svc at first insn of fallthrough
    seek(CODE + LEAF)
    emit(0xF9400105,  # ldr x5,[x8] faults as first instruction after BL
         0x10000006, 0xAA1E03E7, RET)  # adr x6,. then mov x7,x30 then ret
    seek(CODE + ENTRY)
    for i, path in enumerate(paths[:-1]):
        emit(0x7100001F | i << 10)  # cmp w0,#i
        emit(0x54000000 | (((CODE + path - pc()) // 4) & 0x7FFFF) << 5)  # b.eq path
    for i, path in sorted(enumerate(paths), key=lambda pair: pair[1]):
        if path:
            routine(i, path)
    for high, literal in enumerate(LITERALS):
        seek(CODE + (1 + high) * PAGE)
        image.extend(struct.pack("<Q", literal))
    return image, expected, cases


def check_order(trace, profile, slots=3):
    """Ensure the test actually translated the opt-in path on this host."""
    # Filtered to ENTRY. Slots 0 and 1 are fallthrough/taken, 2 is the
    # first side exit. In packed mode the PC is deferred to the dispatcher.
    want = []
    for index in range(slots):
        jump = f"goto_tb {index:#x}"
        want.extend((jump, "pc") if profile == "page-pc" else ("pc", jump))
    blocks = trace.split("OP:")[1:]
    if not blocks:
        raise RuntimeError(f"{profile}: missing entry translation")
    for block in blocks:
        if profile == "packed":
            # No PC write anywhere in this entry block. Each direct jump is
            # followed immediately by an exit returning that slot in bits 0..2.
            pairs = re.findall(r"^ +goto_tb \$(0x[0-4])\s+exit_tb \$(0x[\da-fA-F]+)",
                               block, re.MULTILINE)
            exits = [(int(jump, 16), int(ret, 16) & 7) for jump, ret in pairs]
            if (exits != [(n, n) for n in range(slots)]
                    or re.search(r"^ +\w+_i64 pc,", block, re.MULTILINE)):
                raise RuntimeError(f"packed: expected {slots} deferred PC exits, got {exits}")
            continue
        ops = re.findall(r"^ +(goto_tb \$0x[0-4]|\w+_i64 pc,)", block, re.MULTILINE)
        got = [op.replace("$", "") if op.startswith("goto_tb") else "pc" for op in ops]
        if got[:len(want)] != want:
            raise RuntimeError(f"{profile}: expected entry order {want}, got {got[:len(want)]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path, nargs="?")
    parser.add_argument("--reference-only", action="store_true")
    parser.add_argument("--packed", action="store_true",
                        help="keep all five exits on one page and also test the packed switch")
    parser.add_argument("--cache", type=int, choices=(1, 64, 3072), default=64)
    args = parser.parse_args()
    if args.reference_only and args.candidate:
        parser.error("omit the candidate with --reference-only")
    runs = [("upstream", args.reference.resolve(strict=True))]
    if not args.reference_only:
        candidate = (args.candidate or args.reference).resolve(strict=True)
        runs.append(("page-pc", candidate))
        if args.packed:
            runs.append(("packed", candidate))
    image, expected, cases = guest(PACKED_PATHS if args.packed else PATHS)
    slots = 5 if args.packed else 3
    # Reuse the standard isolated virt process, 60-second timeout and UART
    # oracle with zero timing tasks. The control has the switch entirely unset.
    profiles = {"page-pc": {SWITCH: "1"}, "packed": {SWITCH: "packed"}}
    with patch.object(bench, "TASKS", ()), patch.dict(bench.PROFILES, profiles):
        for profile, exe in runs:
            bench.check_profile(parser, exe, profile)
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "bench.guest").write_bytes(image)
                bench.measure(exe, folder, profile, {}, 0, expected, args.cache, False,
                              trace_entry=USER + ENTRY)
                check_order((Path(folder) / "ops.log").read_text(encoding="utf8"), profile, slots)
            print(f"{profile}: {cases} EL0 paths, {2 * cases} exceptions, "
                  f"{len(expected)} UART words and {slots} link orders checked ({PASSES} passes)")


if __name__ == "__main__":
    main()
