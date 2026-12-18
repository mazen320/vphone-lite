"""Check long AArch64 blocks against an independent EL1 oracle and time repeated guards."""
import argparse
import json
from pathlib import Path
import statistics
import struct
import tempfile
from unittest.mock import patch

import bench


PAGE = 1 << 14
ALIAS = 1 << 32
ROOT = bench.VECTORS + PAGE
LEAVES = ROOT + PAGE
HIGH_BONUS = 0x400
DATA = bench.TABLE + PAGE - 4
LOOPS = (1 << 21) + 9
RET = 0xD65F03C0
TERMINALS = ("ret", "bl", "cond", "fault")


def routine_entry(index):
    return bench.START + 0x20000 + (2 * index + 1) * PAGE - 256


def guest(samples, remap=False, frequent=False):
    """Emit a freestanding virt image. A guard exits on equality with its 1-based index."""
    image, checks, expected = bytearray(), {}, []

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def pc():
        return bench.START + len(image)

    def seek(address):
        image.extend(bytes(address - pc()))

    def mov(reg, value):
        emit(0xD2800000 | ((value & 65535) << 5) | reg)
        for i in range(1, 4):
            part = (value >> (16 * i)) & 65535
            if part:
                emit(0xF2800000 | (i << 21) | (part << 5) | reg)

    def bne(address):
        delta = (address - pc()) // 4
        assert -(1 << 18) <= delta < 0
        emit(0x54000001 | ((delta & 0x7FFFF) << 5))

    def uart(reg):
        for shift in range(0, 32, 8):
            emit(0x5300001C | shift << 16 | (shift + 7) << 10 | reg << 5,
                 0xB90003BC)  # ubfx w28,wN,#shift,#8 then str w28,[x29]

    # The same 16 KiB granules as bench.py, with SCTLR_EL1.A set. Map one
    # block of RAM twice, including the tested code, and leave PL011 as Device.
    mov(10, bench.VECTORS)
    emit(0xD518C00A)  # msr vbar_el1,x10
    mov(28, ROOT)
    emit(0xD518201C)  # msr ttbr0_el1,x28
    mov(28, 0xFF)
    emit(0xD518A21C)  # msr mair_el1,x28
    mov(28, (2 << 32) | (2 << 30) | (1 << 23) | (28 << 16) | (2 << 14) | 28)
    emit(0xD518205C, 0xD5033FDF)
    mov(28, 7)  # SCTLR_EL1.M | A | C
    emit(0xD538101B, 0xAA1C037B, 0xD518101B, 0xD5033FDF)
    mov(29, 0x09000000)
    emit(0xD53BE01A)  # mrs x26,cntfrq_el0
    uart(26)
    mov(25, samples + 1)
    again = pc()
    tasks = [("guards_4", 4, 256), ("guards_5", 5, 256)]
    if frequent:
        tasks.extend([("frequent_5", 5, 8), ("call_rare", 5, 256), ("call_frequent", 5, 8)])
    for name, count, period in tasks:
        # Each guard skips its own weighted add once per counter period.
        turns, tail = divmod(LOOPS, period)
        checks[name] = sum(i * i * (LOOPS - turns - (i <= tail))
                           for i in range(1, count + 1)) & bench.MASK
        mov(17, 0)
        mov(18, LOOPS)
        emit(0xD53BE050)  # mrs x16,cntvct_el0
        loop = pc()
        call = name.startswith("call_")
        if call:
            # BL into a separate routine whose terminal RET leaves both direct
            # link slots free. On the last iteration, skip over the routine.
            emit(0x94000004, 0x71000652)  # bl .+16 then subs w18,w18,#1
            bne(loop)
            emit(0x14000000 | (3 + 3 * count))
        emit(0x12001E41 if period == 256 else 0x12000A41)  # and w1,w18,#255 or #7
        for i in range(1, count + 1):
            emit(0x7100003F | i << 10, 0x54000040,  # cmp w1,#i then b.eq .+8
                 0x11000231 | (i*i) << 10)  # add w17,w17,#i*i
        if call:
            emit(RET)
        else:
            emit(0x71000652)  # subs w18,w18,#1
            bne(loop)
        emit(0xD53BE058, 0xCB100318, 0xD360FF1B)  # elapsed ticks and high half
        uart(24)
        uart(27)
        uart(17)
    emit(0x71000739)  # subs w25,w25,#1
    bne(again)

    # BLR starts the guards in their own block. Alternate low and high code
    # aliases at each selector, then revisit already linked late exits.
    routines = []
    cases = 0
    for depth in (4, 5):
        for kind in TERMINALS:
            entry = routine_entry(len(routines))
            page_end = entry + 256
            side = page_end if kind in ("bl", "fault") else page_end - 96
            tail = entry + 20 * depth
            leaf = page_end + 64
            routines.append((depth, kind, entry, side, tail, leaf))
            for selector in (*range(1, depth + 1), 6, 7, depth, 4, 7, 6):
                for alias in (0, ALIAS):
                    cases += 1
                    label = f"{kind} depth={depth} selector={selector} high={alias >> 32}"

                    def check(reg, field, value, mask=bench.MASK):
                        uart(reg)
                        expected.append((f"{label} {field}", value & mask, mask))

                    def address(reg, field, value):
                        check(reg, field, value)
                        emit(0xD360FC1B | reg << 5)  # lsr x27,xN,#32
                        check(27, field + " high", value >> 32)

                    mov(0, selector)
                    mov(7, 0x55AA)
                    mov(8, DATA + alias + 1)
                    mov(9, 0)  # nested BL link
                    mov(10, entry + alias)
                    mov(11, DATA + (ALIAS - alias))  # opposite alias for verification
                    mov(12, DATA + alias)
                    mov(17, 0)  # exception count
                    emit(0xB900017F, 0xB900057F, 0xD63F0140)  # zero both words then blr x10
                    resume = pc()
                    emit(0xD53B4203, 0xB9400160, 0xB9400561)  # NZCV, both memory words

                    # Compute the exact architectural state on the selected edge.
                    n = min(selector, depth)
                    total = n * (n + 1) // 2
                    memory = [total, total - n]
                    if n % 2:
                        memory.reverse()
                    exited = selector <= depth
                    fault = not exited and kind == "fault"
                    compare = n
                    link = 0
                    if exited:
                        target, bonus = side + (n - 1) * 12, 100 + n
                    elif kind == "bl":
                        target, bonus, link = leaf, 20, tail + alias + 8
                    elif kind == "cond":
                        compare = 6
                        target, bonus = (tail + 20, 30) if selector == 6 else (tail + 8, 31)
                    elif fault:
                        target, bonus = tail + 4, 40
                    else:
                        target, bonus = tail, 10
                    # A stale physical target can still produce the right virtual
                    # ADR and link. Check a distinct immediate on the high copy.
                    if remap and alias and target // PAGE != entry // PAGE:
                        bonus += HIGH_BONUS
                    flags = bench.cc_oracle(selector, compare, 32, False)[0]
                    check(0, "before page", memory[0])
                    check(1, "after page", memory[1])
                    check(2, "result", total + bonus)
                    check(3, "NZCV", flags)
                    address(6, "destination PC", target + alias)
                    check(7, "faulting load destination", 0x55AA)
                    address(9, "nested link", link)
                    check(17, "exceptions", int(fault))
                    address(30, "return link", resume)
                    if fault:
                        check(13, "saved NZCV", flags, 0xF0000000)
                        check(14, "alignment abort", 0x94000021, 0xFC00007F)
                        address(15, "ELR", tail + alias)
                        address(16, "FAR", DATA + alias + 1)

    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF

    def finish(bonus):
        emit(0x10000006, 0x11000042 | bonus << 10, RET)  # adr x6,. then add w2,w2,#bonus

    def targets(depth, kind, side, extra=0):
        seek(side)
        for i in range(1, depth + 1):
            finish(100 + i + extra)
        if kind == "bl":
            seek(side + 64)
            emit(0x10000006, 0xAA1E03E9,  # adr x6,. then mov x9,x30
                 0x11000042 | (20 + extra) << 10, RET)

    for depth, kind, entry, side, tail, leaf in routines:
        seek(entry)
        for i in range(1, depth + 1):
            # Ping-pong through adjacent pages. A premature or stale exit can
            # change the memory history even if it reaches the correct RET.
            emit(0xB9400182 | ((i - 1) % 2) << 10,  # ldr w2,[x12,#previous]
                 0x11000042 | i << 10,              # add w2,w2,#i
                 0xB9000182 | (i % 2) << 10,        # str w2,[x12,#current]
                 0x7100001F | i << 10)              # cmp w0,#i
            emit(0x54000000 | ((side + (i - 1) * 12 - pc()) // 4) << 5)  # b.eq
        assert pc() == tail
        if kind == "ret":
            finish(10)
        elif kind == "bl":
            emit(0xAA1E03E5)  # mov x5,x30
            emit(0x94000000 | ((leaf - pc()) // 4), 0xAA0503FE, RET)  # bl leaf, restore LR
        elif kind == "cond":
            emit(0x7100181F, 0x54000080)  # cmp w0,#6 then b.eq .+16
            finish(31)
            finish(30)
        else:
            emit(0xB9400107)  # ldr w7,[x8] faults on an unaligned address
            finish(40)
        targets(depth, kind, side)

    for offset in (0, 0x200):
        seek(bench.VECTORS + offset)
        emit(0x11000631,  # add w17,w17,#1
             0xD538400D, 0xD538520E, 0xD538402F, 0xD5386010,  # SPSR, ESR, ELR, FAR
             0x910011F2, 0xD5184032, 0xD69F03E0)  # resume at ELR + 4 via eret
    seek(ROOT)
    entries = [0] * 2048
    entries[4] = 0x08000000 | 0x405
    entries[32] = 0x40000000 | 0x701
    entries[160] = (LEAVES | 3) if remap else entries[32]
    image.extend(struct.pack("<2048Q", *entries))
    if remap:
        # Split only the high 32 MiB mapping. Each source ends just before
        # a 16 KiB granule boundary, also a 4 KiB QEMU virt page boundary.
        # Keep the guards and all data shared. Only cross-page targets get
        # private physical pages, including the BL leaf on the same page.
        leaves = [(0x40000000 + i * PAGE) | 0x703 for i in range(2048)]
        copies = []
        for depth, kind, entry, side, _, _ in routines:
            if side // PAGE == entry // PAGE:
                continue
            assert side % PAGE == 0 and side - entry == 256
            addr = LEAVES + (len(copies) + 1) * PAGE
            assert addr + PAGE <= bench.TABLE
            leaves[(side // PAGE) % 2048] = addr | 0x703
            copies.append((depth, kind, addr))
        image.extend(struct.pack("<2048Q", *leaves))
        for depth, kind, addr in copies:
            targets(depth, kind, addr, HIGH_BONUS)
    return image, checks, expected, cases


def verify_links(exe):
    """Check actual translated block boundaries separately from all timing runs."""
    image, checks, expected, _ = guest(1, remap=True)
    with tempfile.TemporaryDirectory() as folder, patch.object(bench, "TASKS", tuple(checks)):
        (Path(folder) / "bench.guest").write_bytes(image)
        for kind in ("ret", "cond"):
            # A RET leaves both slots available. The final conditional needs both.
            index = len(TERMINALS) + TERMINALS.index(kind)
            entry = routine_entry(index)
            for profile in ("upstream", "side5", "linked5"):
                bench.measure(exe, folder, profile, checks, 1, expected, 64, False,
                              trace_entry=entry)
                path = Path(folder) / "ops.log"
                blocks = path.read_text(encoding="utf8").split("OP:")[1:]
                path.unlink()
                lengths = {block.count(" ---- ") for block in blocks}
                # Each guard has five instructions. The short translation
                # stops at the fourth branch. The RET path adds three instructions,
                # the conditional path a compare and a branch.
                retry = profile == "linked5" and kind == "cond"
                want = 20 if profile == "upstream" or retry else (28 if kind == "ret" else 27)
                if lengths != {want}:
                    raise RuntimeError(f"{profile} {kind}: expected {want} guest instructions, got {lengths}")
                print(f"{profile} {kind}: {want} guest instructions")


def compare(reference, candidate, rounds, samples, remap=False, frequent=False, linked=False):
    image, checks, expected, cases = guest(samples, remap, frequent)
    profiles = {"stock": {"VPHONE_LONG_TB": "3"}}
    if candidate:
        names = ("side4", "side5", "linked5") if linked else ("side4", "side5")
        for name in names:
            profiles[name] = {"VPHONE_LONG_TB": "3", **bench.PROFILES[name]}
    rows = []
    with tempfile.TemporaryDirectory() as folder, patch.object(bench, "TASKS", tuple(checks)), \
            patch.dict(bench.PROFILES, profiles):
        (Path(folder) / "bench.guest").write_bytes(image)
        for i in range(rounds):
            # Reverse each pair and rotate the starting profile across pairs.
            names = list(profiles)
            start = (i // 2) % len(names)
            order = names[start:] + names[:start]
            for name in (order if i % 2 == 0 else reversed(order)):
                exe = reference if name == "stock" else candidate
                run = bench.measure(exe, folder, name, checks, samples, expected, 64, False)
                medians = {task: statistics.median(v) for task, v in run["samples_ms"].items()}
                rows.append(dict(profile=name, round=i + 1, medians_ms=medians))
    print(f"Verified {cases} paths, {len(expected)} UART checks and all timing checksums per process")
    for task in checks:
        times = {name: [r["medians_ms"][task] for r in rows if r["profile"] == name]
                 for name in profiles}
        baseline = statistics.median(times["stock"])
        print(f"{task} stock {baseline:.3f} ms")
        for name, values in times.items():
            if name != "stock":
                median = statistics.median(values)
                wins = sum(y < x for x, y in zip(times["stock"], values))
                ratio = statistics.median(y / x for x, y in zip(times["stock"], values))
                print(f"  {name} {median:.3f} ms  {100*(median/baseline-1):+.1f}%  "
                      f"paired {100*(ratio-1):+.1f}%  faster {wins}/{rounds}")
    report = dict(cpu=bench.CPU, profiles=profiles, samples=samples, rounds=rounds, cases=cases,
                  loops=LOOPS, checksums=checks, results=rows)
    if remap:
        report["remap"] = True
    if frequent:
        report["frequent"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path, nargs="?", help="default to the same patched binary")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reference-only", action="store_true", help="check the stock fixture alone")
    mode.add_argument("--linked", action="store_true",
                      help="also run linked5, retrying blocks that run out of direct links")
    parser.add_argument("--remap", action="store_true",
                        help="give high-alias cross-page destinations distinct physical code")
    parser.add_argument("--frequent", action="store_true",
                        help="also time frequent branches and two call/return workloads")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--samples", type=int, default=2)
    parser.add_argument("--out", type=Path)
    opts = parser.parse_args()
    if not 1 <= opts.rounds <= 20 or not 1 <= opts.samples <= 10:
        parser.error("Use 1..20 rounds and 1..10 samples")
    if opts.out and opts.out.exists():
        parser.error("Choose a new output path")
    if opts.reference_only and opts.candidate:
        parser.error("Omit the candidate when checking the reference alone")
    reference = opts.reference.resolve(strict=True)
    candidate = None if opts.reference_only else (opts.candidate or reference).resolve(strict=True)
    if candidate:
        bench.check_profile(parser, candidate, "linked5" if opts.linked else "side5")
    if opts.linked:
        verify_links(candidate)
    report = compare(reference, candidate, opts.rounds, opts.samples, opts.remap, opts.frequent, opts.linked)
    if opts.out:
        report["binary_sha256"] = {"reference": bench.sha256(reference)}
        if candidate:
            report["binary_sha256"]["candidate"] = bench.sha256(candidate)
        with opts.out.open("x", encoding="utf8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
