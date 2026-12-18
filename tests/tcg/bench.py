"""Run self-contained AArch64 workloads under the verified Windows QEMU build."""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import random
import re
import statistics
import struct
import subprocess
import tempfile

# Values normally set by app/vphone.ps1. Omit guest-specific I/O settings.
BASE = dict(VPHONE_TARGET_PAGE_BITS="14", VPHONE_TLB_RANGE_PAGES="1",
            VPHONE_XPAGE_LINKS="1", VPHONE_RET_PREFETCH="0",
            QEMU_TLB_UNSYNCED="2", VPHONE_LONG_TB="3")
PROFILES = {"upstream": {}, "short": {"VPHONE_LONG_TB": "0"},
            "split": {"VPHONE_LITE_SPLIT_CC": "1"},
            "index": {"VPHONE_LITE_TLB_INDEX": "1"},
            "embedded": {"VPHONE_LITE_FIXED_TLB": "table"},
            "direct": {"VPHONE_LITE_FIXED_TLB": "1"},
            "lazy-code": {"VPHONE_LITE_LAZY_CODE": "1"},
            "bit-test": {"VPHONE_LITE_BIT_TEST": "1"},
            "fold-poll": {"VPHONE_LITE_FOLD_POLL": "1"},
            "keep-temps": {"VPHONE_LITE_KEEP_TEMPS": "1"},
            "direct-exits": {"VPHONE_LITE_PAGE_PC": "packed", "VPHONE_LITE_DIRECT_EXITS": "1"},
            "side4": {"VPHONE_LITE_SIDE_EXITS": "4"},
            "side5": {"VPHONE_LITE_SIDE_EXITS": "5"},
            "linked5": {"VPHONE_LONG_TB": "3", "VPHONE_LITE_SIDE_EXITS": "5",
                        "VPHONE_LITE_LINKED_EXITS": "1"},
            "local-dispatch": {"VPHONE_LITE_DISPATCH": "1"},
            "combined": {"VPHONE_LITE_SPLIT_CC": "1", "VPHONE_LITE_TLB_INDEX": "1"},
            "flags": {"VPHONE_FLAGS": "1"}, "no-ibc": {"VPHONE_IBC": "0"}}
for size in (1, 2, 4, 16, 32, 64):
    PROFILES[f"replace{size}"] = {"VPHONE_IBC_REPLACE": str(size)}
START = 0x40100000
HANDLERS = START + 0x40000
PATCH_SITE = START + 0x60000
SAME_PAGE_JUMP = PATCH_SITE + 64
FIXED_TARGET = PATCH_SITE + 16384
# Equal low 22 bits on the same contiguous RAM mapping collide in the
# secondary cache. The full host address must distinguish the two targets.
COLLISION_TARGET = PATCH_SITE + 0x400000
CHAIN = 0x40400000
CHAIN_BLOCKS = 16384
TABLE = START + 0x100000
VECTORS = START + 0x80000
MASK = (1 << 32) - 1
INNER = 128
SEEDS = 64
TASKS = ("guards", "pointers", "dispatch", "polymorphic", "mixed")
CPU = "cortex-a76"  # Like the fork's apple-gxf model, this CPU lacks BTI. 'max' skips the IBC.


def rol(value, n):
    value &= MASK
    return ((value << n) | (value >> (32 - n))) & MASK


def graph():
    # A single cycle over 8192 disjoint, eight-byte nodes, spread over 64 KiB.
    rng = random.Random(37)
    order = list(range(8192))
    rng.shuffle(order)
    nodes = [None] * len(order)
    for i, node in enumerate(order):
        nodes[node] = order[i - 1], rng.getrandbits(32)
    return nodes


def reference(task, nodes, passes):
    """Independent scalar results for all seeds. The guest repeats each seed equally."""
    total = 0
    for seed in range(SEEDS):
        x = seed
        value = 0x6D3D
        for step in range(INNER):
            if task == "guards":
                key = x & 31
                if key != 0:
                    x += key
                x = (x & MASK) ^ ((x & MASK) >> 11)
                if key < 30:
                    x = (x * 257 + value) & MASK
                if key >= 2:
                    x = rol(x, 19)
            elif task == "pointers":
                x, delta = nodes[x]
                value = rol(value + delta, 19)
            elif task == "mixed":
                x, delta = nodes[x]
                key = value ^ delta
                method = key & 127
                if method >= 8:
                    method = seed & 7
                value = rol((key + method + 1) * 257 + value, 19)
            else:
                # One call site with a preferred method per batch, or constant churn.
                method = x & 127
                if task == "polymorphic":
                    method &= 7
                elif method >= 8:
                    method = seed & 7
                x = rol((x + method + 1) * 257 + value, 19)
        total += value if task in ("pointers", "mixed") else x
    return total * (passes // SEEDS) & MASK


def check_memory(emit, mov, uart, nodes):
    """Cross page boundaries with unaligned loads, paired stores and guard bytes."""
    expected = []
    memory = bytearray().join(struct.pack("<II", *pair) for pair in nodes)
    for boundary in (16384, 32768, 49152):
        for skew in (-7, -3, -1, 0):
            offset = boundary + skew
            mov(12, TABLE + offset)

            def capture(name, reg, displacement=0, size=4):
                uart(reg)
                i = offset + displacement
                value = int.from_bytes(memory[i:i+size], "little")
                expected.append((f"{name} offset {offset}", value, MASK))

            emit(0x3940018D)  # ldrb w13, [x12]
            capture("ldrb", 13, size=1)
            emit(0xB940018D)  # ldr w13, [x12]
            capture("ldr", 13)
            emit(0x2940398D)  # ldp w13, w14, [x12]
            capture("ldp low", 13)
            capture("ldp high", 14, 4)
            lo, hi = offset ^ 0x0ED5CBA9, offset ^ 0xAB12CD34
            mov(15, lo)
            mov(16, hi)
            emit(0x2900418F)  # stp w15, w16, [x12]
            struct.pack_into("<II", memory, offset, lo, hi)
            emit(0x2940398D)  # ldp w13, w14, [x12]
            capture("stp low", 13)
            capture("stp high", 14, 4)
            emit(0xB85FF18D)  # ldur w13, [x12, #-1]
            capture("stp left guard", 13, -1)
            emit(0xB840518D)  # ldur w13, [x12, #5]
            capture("stp right guard", 13, 5)
    # Same low 32 VA bits, different RAM. Index collisions are fine, false hits are not.
    for offset in (0, 0x3FFF, 0x4000, 0xCAFE):
        for high in (0, 1):
            mov(12, TABLE + offset + (high << 32))
            mov(13, ((high + 1) << 24) | offset)
            emit(0xB900018D)  # str w13, [x12]
        for high in (0, 1, 0, 1):
            mov(12, TABLE + offset + (high << 32))
            emit(0xB940018D)  # ldr w13, [x12]
            uart(13)
            expected.append((f"VA high={high} offset={offset}", ((high + 1) << 24) | offset, MASK))
    return expected


def check_relink(image, emit, mov, bne, uart):
    """Rewrite one instruction and check both paths into it after every call."""
    versions, repeats = 32, 3
    paths = (("cross-page BL", PATCH_SITE), ("same-page B", SAME_PAGE_JUMP))
    seed = 0x31415926
    mov(0, seed)
    mov(12, PATCH_SITE)
    mov(13, 0x11000400)  # encoding of add w0, w0, #1
    mov(14, versions)
    rewrite = len(image)
    emit(0xB900018D,  # str w13, [x12]
         0xD50B7B2C,  # dc cvau, x12
         0xD5033B9F,  # dsb ish
         0xD50B752C,  # ic ivau, x12
         0xD5033B9F,  # dsb ish
         0xD5033FDF)  # isb
    mov(15, repeats)
    call = len(image)
    for _, target in paths:
        delta = (target - START - len(image)) // 4
        assert 0 < delta < (1 << 25)
        emit(0x94000000 | delta)  # bl target
        uart(0)
    emit(0x710005EF)  # subs w15, w15, #1
    bne(call)
    emit(0x111001AD,  # add w13, w13, #1024 (increment the encoded immediate)
         0x710005CE)  # subs w14, w14, #1
    bne(rewrite)

    # Reuse both call sites after linking. Even one stale result must fail,
    # regardless of whether a later call restores the final checksum.
    expected = []
    checksum = seed
    for version in range(1, versions + 1):
        for attempt in range(1, repeats + 1):
            for path, _ in paths:
                checksum = rol(checksum + version, 19)
                expected.append((f"relink {path} version={version} call={attempt}", checksum, MASK))
    return expected


def check_indirect(image, emit, mov, bne, uart, stress):
    """A single BLR cycles through stable, rewritten and colliding code."""
    seed = 0x70305011
    mov(0, seed)
    mov(12, PATCH_SITE)
    mov(13, 0x11000400)  # add w0,w0,#1
    mov(14, 32)
    mov(8, PATCH_SITE)
    mov(9, COLLISION_TARGET)
    mov(11, FIXED_TARGET)
    rewrite = len(image)
    emit(0xB900018D, 0xD50B7B2C, 0xD5033B9F,  # str w13,[x12] ; dc cvau ; dsb ish
         0xD50B752C, 0xD5033B9F, 0xD5033FDF)  # ic ivau ; dsb ish ; isb
    mov(15, 9)
    call = len(image)
    emit(0xD63F0160)  # blr x11
    uart(0)
    emit(0xAA0B03E6,  # mov x6,x11
         0xAA0803EB,  # mov x11,x8
         0xAA0903E8,  # mov x8,x9
         0xAA0603E9,  # mov x9,x6
         0x710005EF)  # subs w15,w15,#1
    bne(call)
    if stress:
        # Walk enough distinct blocks to overflow the 1 MiB code buffer
        # between rewrites, then return to the same indirect call site.
        delta = (CHAIN + 4 + (CHAIN_BLOCKS - 1) * 8 - START - len(image)) // 4
        assert 0 < delta < (1 << 25)
        emit(0x94000000 | delta)
    emit(0x111001AD, 0x710005CE)
    bne(rewrite)
    result, checksum = [], seed
    for version in range(1, 33):
        for i in range(9):
            checksum = rol(checksum + (97, version, 391)[i % 3], 19)
            result.append((f"indirect version={version} call={i+1}", checksum, MASK))
    return result


def cc_oracle(x, y, bits, logical):
    """Return architectural NZCV and all 14 genuine conditional branch outcomes."""
    sign = 1 << (bits - 1)
    mask = (sign << 1) - 1
    x, y = x & mask, y & mask
    value = (x & y) if logical else ((x - y) & mask)
    n = bool(value & sign)
    z = value == 0
    c = not logical and x >= y
    v = not logical and bool((x ^ y) & (x ^ value) & sign)
    flags = (n << 31) | (z << 30) | (c << 29) | (v << 28)
    tests = (z, c, n, v, c and not z, n == v, not z and n == v)
    return flags, tuple(outcome for test in tests for outcome in (test, not test))


def check_flags(emit, mov, uart):
    """Check results and exceptions after timing. Return UART expectations."""
    expected = []
    for bits in (32, 64):
        sign = 1 << (bits - 1)
        sf = 1 << 31 if bits == 64 else 0
        for name, opcode, logical, immediate in (
            ("cmp-imm", 0x7100041F, False, True),  # cmp w0, #1
            ("cmp-reg", 0x6B01001F, False, False),  # cmp w0, w1
            ("ands-imm", 0x72000005, True, True),  # ands w5, w0, #1
            ("ands-reg", 0x6A010005, True, False),  # ands w5, w0, w1
        ):
            for x, y in ((0, 1), (1, 1), (sign, 1), (sign - 1, sign + 9),
                         (sign + 1, sign), (2 * sign - 1, 0)):
                flags, outcomes = cc_oracle(x, 1 if immediate else y, bits, logical)
                # Deliberately retain non-zero upper bits for W-register inputs.
                mov(0, x if bits == 64 else x | (0x9876 << 32))
                mov(1, y)
                for cond, taken in enumerate(outcomes):
                    emit(opcode | sf,
                         0x54000060 | cond,  # b.cond taken
                         0x52800026,  # mov w6, #1
                         0x14000002,  # b done
                         0x52800046,  # taken: mov w6, #2
                         0xD53B4207,  # done: mrs x7, nzcv
                         0x2A0600E7)  # orr w7, w7, w6
                    uart(7)
                    expected.append((f"{name}/{bits} x={x:#x} y={y:#x} cond={cond}",
                                     flags | (2 if taken else 1), MASK))

    # EL1 alignment check. The handler saves the flags a guest actually sees on
    # exception entry. A later CMP must not make those flags dead before a load.
    mov(10, VECTORS)
    mov(12, TABLE + 1)
    mov(8, 2)
    emit(0xD518C00A,  # msr vbar_el1, x10
         0xD5381009,  # mrs x9, sctlr_el1
         0xAA080129,  # orr x9, x9, x8
         0xD5181009,  # msr sctlr_el1, x9
         0xD5033FDF)  # isb
    for cond in (0, 1):
        mov(0, 0x80000000)
        mov(1, 1)
        mov(13, 0)
        mov(14, 0)
        emit(0x7100041F,  # cmp w0, #1
             0x54000040 | cond,  # b.eq / b.ne .+8
             0xD503201F,  # nop
             0xB940018B,  # ldr w11, [x12] => alignment fault
             0x7100043F)  # cmp w1, #1
        uart(14)
        uart(13)
        expected.append((f"EL1 data abort cond={cond}", 0x94000021, 0xFC00003F))
        expected.append((f"saved NZCV on alignment fault cond={cond}", 0x30000000, 0xF0000000))
    return expected


def guest(nodes, passes, samples, stress=False):
    """Emit only the instructions of this test. No external assembler or firmware."""
    image = bytearray()

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def mov(reg, value):
        assert 0 <= value < (1 << 64)
        emit(0xD2800000 | ((value & 65535) << 5) | reg)  # movz xN, lo
        for i in range(1, 4):
            chunk = (value >> (i * 16)) & 65535
            if chunk:
                emit(0xF2800000 | (i << 21) | (chunk << 5) | reg)  # movk xN, chunk

    def bne(label):
        delta = (label - len(image)) // 4
        assert -(1 << 18) <= delta < 0
        emit(0x54000001 | ((delta & 0x7FFFF) << 5))

    def uart(reg):
        for shift in (0, 8, 16, 24):
            emit(0x53000000 | (shift << 16) | ((shift + 7) << 10) | (reg << 5) | 28,
                 0xB90003BC)  # ubfx w28, wN, #shift, #8 ; str w28, [x29]

    # AArch64 treats RAM as Device memory while the MMU is off. Use 16 KiB
    # translation granules, 36-bit VA and normal memory for unaligned accesses.
    mov(28, 0x40300000)
    emit(0xD518201C)  # msr ttbr0_el1, x28
    mov(28, 0xFF)
    emit(0xD518A21C)  # msr mair_el1, x28
    mov(28, (2 << 32) | (2 << 30) | (1 << 23) | (28 << 16) | (2 << 14) | 28)
    emit(0xD518205C,  # msr tcr_el1, x28
         0xD5033FDF)  # isb
    mov(28, 5)
    emit(0xD538101B,  # mrs x27, sctlr_el1
         0xAA1C037B,  # orr x27, x27, x28
         0xD518101B,  # msr sctlr_el1, x27
         0xD5033FDF)  # isb
    mov(29, 0x09000000)  # virt PL011
    mov(19, HANDLERS)
    mov(20, TABLE)
    mov(21, TABLE + 0x10000)
    emit(0xD53BE01A)  # mrs x26, cntfrq_el0
    uart(26)
    mov(25, samples + 1)
    again = len(image)
    for task in TASKS:
        mov(18, passes)
        mov(17, 0)
        mov(4, 257)
        mov(3, 31 if task == "guards" else 7 if task == "polymorphic" else 127)
        emit(0xD53BE050)  # mrs x16, cntvct_el0
        outer = len(image)
        emit(0x12001640)  # and w0, w18, #63
        mov(1, INNER)
        mov(2, 0x6D3D)
        emit(0x12000806)  # and w6, w0, #7
        loop = len(image)
        if task == "guards":
            emit(0x6A030005,  # ands w5, w0, w3
                 0x54000040,  # b.eq .+8
                 0x0B050000,  # add w0, w0, w5
                 0x4A402C00,  # eor w0, w0, w0, lsr #11
                 0x710078BF,  # cmp w5, #30
                 0x54000042,  # b.hs .+8
                 0x1B040800,  # madd w0, w0, w4, w2
                 0x710008BF,  # cmp w5, #2
                 0x54000043,  # b.lo .+8
                 0x13803400)  # ror w0, w0, #13
        elif task == "pointers":
            emit(0x8B000E8A,  # add x10, x20, x0, lsl #3
                 0x29402D40,  # ldp w0, w11, [x10]
                 0x0B0B0042,  # add w2, w2, w11
                 0x8B000AAA,  # add x10, x21, x0, lsl #2
                 0xB9000142,  # str w2, [x10]
                 0xB940014B,  # ldr w11, [x10]
                 0x138B3562)  # ror w2, w11, #13
        else:
            if task == "mixed":
                emit(0x8B000E8A,  # add x10, x20, x0, lsl #3
                     0x29402D49,  # ldp w9, w11, [x10]
                     0x4A0B0040)  # eor w0, w2, w11
            emit(0x0A030005,  # and w5, w0, w3
                 0x710020BF)  # cmp w5, #8
            if task == "mixed":
                emit(0x54000043,  # b.lo .+8
                     0x2A0603E5)  # mov w5, w6
            else:
                emit(0x1A8630A5)  # csel w5, w5, w6, lo
            emit(0x8B053A6A,  # add x10, x19, x5, lsl #14
                 0xD63F0140)  # blr x10
            if task == "mixed":
                emit(0x8B090AAA,  # add x10, x21, x9, lsl #2
                     0xB9000140,  # str w0, [x10]
                     0xB9400142,  # ldr w2, [x10]
                     0x2A0903E0)  # mov w0, w9
        emit(0x71000421)  # subs w1, w1, #1
        bne(loop)
        emit(0x0B020231 if task in ("pointers", "mixed") else 0x0B000231,  # add w17, w17, w2/w0
             0x71000652)  # subs w18, w18, #1
        bne(outer)
        emit(0xD53BE058,  # mrs x24, cntvct_el0
             0xCB100318,  # sub x24, x24, x16
             0xD360FF1B)  # lsr x27, x24, #32
        uart(24)
        uart(27)
        uart(17)
    emit(0x71000739)  # subs w25, w25, #1
    bne(again)
    memory = check_memory(emit, mov, uart, nodes)
    relink = check_relink(image, emit, mov, bne, uart)
    indirect = check_indirect(image, emit, mov, bne, uart, stress)
    flags = check_flags(emit, mov, uart)
    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # hvc #0 (PSCI SYSTEM_OFF), b .
    for method in range(8):
        image.extend(bytes(HANDLERS + method * 16384 - START - len(image)))
        emit(0x11000000 | ((method + 1) << 10),  # add w0, w0, #method+1
             0x1B040800,  # madd w0, w0, w4, w2
             0x13803400,  # ror w0, w0, #13
             0xD65F03C0)  # ret
    image.extend(bytes(PATCH_SITE - START - len(image)))
    emit(0x11000000,  # add w0, w0, #0 (rewritten before each group of calls)
         0x13803400,  # ror w0, w0, #13
         0xD65F03C0)  # ret
    # The backward branch survives writes to the target on this page. It
    # cannot be folded into its destination by forward branch following.
    image.extend(bytes(SAME_PAGE_JUMP - START - len(image)))
    emit(0x14000000 | (((PATCH_SITE - SAME_PAGE_JUMP) // 4) & 0x3FFFFFF))
    image.extend(bytes(FIXED_TARGET - START - len(image)))
    emit(0x11018400, 0x13803400, 0xD65F03C0)  # add w0,w0,#97 ; ror #13 ; ret
    for offset in (0, 0x200):  # Same-EL synchronous vectors for SP0 and SPx
        image.extend(bytes(VECTORS + offset - START - len(image)))
        emit(0xD538400D,  # mrs x13, spsr_el1
             0xD538520E,  # mrs x14, esr_el1
             0xD538402F,  # mrs x15, elr_el1
             0x910011EF,  # add x15, x15, #4
             0xD518402F,  # msr elr_el1, x15
             0xD69F03E0)  # eret
    image.extend(bytes(TABLE - START - len(image)))
    for item in nodes:
        emit(*item)
    # Map PL011 as Device, and two RAM blocks as Normal. The second VA is 4 GiB
    # above the first to test that TLB lookup compares the whole address.
    image.extend(bytes(0x40300000 - START - len(image)))
    descriptors = [0] * 2048
    descriptors[4] = 0x08000000 | 0x405
    descriptors[32] = 0x40000000 | 0x701
    descriptors[160] = 0x42000000 | 0x701
    image.extend(struct.pack("<2048Q", *descriptors))
    if stress:
        image.extend(bytes(CHAIN - START - len(image)))
        emit(0xD65F03C0, 0x11000631, 0x17fffffe)  # ret ; add w17,w17,#1 ; b ret
        image.extend(struct.pack("<II", 0x11000631, 0x17fffffd) * (CHAIN_BLOCKS - 1))
    image.extend(bytes(COLLISION_TARGET - START - len(image)))
    emit(0x11000000 | (391 << 10), 0x13803400, 0xD65F03C0)
    return image, memory, relink, indirect, flags


def measure(exe, path, profile, checks, samples, expected, cache, diagnostics, cpus=1, *, trace_entry=None, trace_exec=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(BASE)
    env.update(PROFILES[profile])
    # Keep guest memory small. Disable disks, networking, UI and monitor.
    args = [str(exe), "-M", "virt", "-accel", f"tcg,tb-size={cache},thread=multi",
            "-cpu", CPU, "-m", "64M", "-smp", str(cpus), "-nodefaults",
            "-display", "none", "-monitor", "none", "-nic", "none", "-serial", "stdio",
            "-device", f"loader,file=bench.guest,addr={START:#x},cpu-num=0,force-raw=on"]
    if trace_entry is not None:
        args += ["-d", "op,exec" if trace_exec else "op", "-dfilter", f"{trace_entry:#x}..{trace_entry:#x}", "-D", "ops.log"]
    if diagnostics:
        env["VPHONE_IBC_STATS"] = "16"
        args += ["-d", "guest_errors"]
    child = subprocess.run(args, cwd=path, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    raw = child.stdout
    end = 4 + (samples + 1) * len(TASKS) * 12
    if child.returncode or len(raw) != end + len(expected) * 4:
        raise RuntimeError(f"QEMU exit {child.returncode}, UART bytes {len(raw)}, "
                           f"stderr {child.stderr[:500]!r}")
    frequency, = struct.unpack_from("<I", raw)
    values = {task: [] for task in TASKS}
    for i, (ticks, result) in enumerate(struct.iter_unpack("<QI", raw[4:end])):
        task = TASKS[i % len(TASKS)]
        if not ticks or not frequency or result != checks[task]:
            raise ValueError(f"{profile} {task}: timer {ticks}/{frequency}, "
                             f"checksum {result:#010x} expected {checks[task]:#010x}")
        if i >= len(TASKS):  # Discard one cold run per workload per process.
            values[task].append(1000 * ticks / frequency)
    for (value,), (name, target, mask) in zip(struct.iter_unpack("<I", raw[end:]), expected):
        if value & mask != target:
            raise ValueError(f"{profile} {name}: {value & mask:#010x} expected {target:#010x}")
    if diagnostics:
        counters = re.findall(rb"ibcstat cpu=0 hit=(\d+) empty=(\d+) tlb=(\d+) host=(\d+) keys=(\d+) fill=(\d+)",
                              child.stderr)
        if not counters:
            raise RuntimeError("No indirect call counters. Use the pinned engine and at least 8192 passes.")
        # A fill can also be a miss. Only the first five counters are disjoint.
        result = dict(zip(("hit", "empty", "tlb", "host", "keys", "fill"), map(int, counters[-1])))
        if (sum(result.values()) - result["fill"]) % (1 << 16):
            raise RuntimeError("Inconsistent indirect call counts")
        return dict(counters=result)
    return dict(samples_ms=values)


def check_profile(parser, exe, profile):
    """QEMU silently ignores unknown settings. Verify every switch of a Lite profile."""
    settings = PROFILES[profile]
    if not any(key.startswith("VPHONE_LITE_") for key in settings):
        return
    with exe.open("rb") as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as binary:
        for key in settings:
            if binary.find(key.encode("ascii") + b"\0") < 0:
                parser.error(f"the candidate binary lacks {key}")


def sha256(exe):
    digest = hashlib.sha256()
    with exe.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path)
    parser.add_argument("--candidate-exe", type=Path, help="trusted second QEMU build to compare")
    parser.add_argument("--profile", choices=PROFILES,
                        help="second configuration (default short, or upstream for --candidate-exe)")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--ibc", action="store_true", help="Report instrumented branch counters instead of timings")
    parser.add_argument("--cache", choices=[1, 64, 3072], type=int, default=64,
                        help="Translation buffer MiB. 1 stresses cache clears, 3072 emits far-jump stubs on x64.")
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--passes", type=int, default=8192)
    parser.add_argument("--out", type=Path)
    opts = parser.parse_args()
    if opts.passes % SEEDS or not SEEDS <= opts.passes <= 65535:
        parser.error(f"passes must be a multiple of {SEEDS} from {SEEDS} to 65472")
    if not 1 <= opts.samples <= 10 or not 1 <= opts.rounds <= 20:
        parser.error("use 1..10 samples and 1..20 rounds")
    exe = opts.qemu.resolve(strict=True)
    nodes = graph()
    checks = {task: reference(task, nodes, opts.passes) for task in TASKS}
    image, memory, relink, indirect, flags = guest(nodes, opts.passes, opts.samples, opts.cache == 1)
    expected = memory + relink + indirect + flags
    profile = opts.profile or ("upstream" if opts.candidate_exe else "short")
    cpus = 4 if profile == "lazy-code" else 1
    if profile == "lazy-code" and opts.cache == 1:
        parser.error("The lazy allocator needs more regions than vCPUs. Use --cache 64 or 3072.")
    candidate = "candidate" if opts.candidate_exe else profile
    arms = {"upstream": (exe, "upstream"),
            candidate: (opts.candidate_exe.resolve(strict=True) if opts.candidate_exe else exe, profile)}
    check_profile(parser, arms[candidate][0], profile)
    records = []
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "bench.guest").write_bytes(image)
        for i in range(opts.rounds):
            for name in (arms if i % 2 == 0 else reversed(arms)):
                build, settings = arms[name]
                result = measure(build, tmp, settings, checks, opts.samples, expected, opts.cache, opts.ibc, cpus)
                records.append(dict(profile=name, round=i + 1, **result))
    print(f"ARM64 TCG only | {CPU} | {opts.passes * INNER} iterations per sample | "
          f"{opts.rounds} runs x {opts.samples} warm samples")
    print(f"Passed {len(memory)} memory, {len(relink)} relinking, {len(indirect)} indirect and "
          f"{len(flags)} condition/exception checks per process.")
    if opts.ibc:
        for record in records:
            print(record["profile"], record["counters"])
    else:
        print("Lower milliseconds is better. Delta is relative to the first configuration.")
    for task in (() if opts.ibc else TASKS):
        results = {name: [statistics.median(r["samples_ms"][task]) for r in records
                          if r["profile"] == name] for name in arms}
        medians = {name: statistics.median(values) for name, values in results.items()}
        fields = [f"{name} {value:.3f} ms" for name, value in medians.items()]
        delta = (medians[candidate] / medians["upstream"] - 1) * 100
        wins = sum(b < a for a, b in zip(results["upstream"], results[candidate]))
        comparison = f" | {delta:+.1f}% | faster in {wins}/{opts.rounds}" if len(arms) > 1 else ""
        print(f"{task:12} checksum {checks[task]:08x} | {' | '.join(fields)}{comparison}")
    if opts.out:
        report = dict(cpu=CPU, passes=opts.passes, inner=INNER, base=BASE, cache_mib=opts.cache,
                      ibc=opts.ibc, profiles={name: PROFILES[settings] for name, (_, settings) in arms.items()},
                      binary_sha256={name: sha256(build) for name, (build, _) in arms.items()},
                      checks=checks, memory_checks=len(memory), relink_checks=len(relink),
                      relink_checksum=relink[-1][1], indirect_checks=len(indirect),
                      indirect_checksum=indirect[-1][1], flag_checks=len(flags), records=records)
        if cpus > 1:
            report["cpus"] = cpus
        opts.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
