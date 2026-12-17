"""Check AArch64 TBZ/TBNZ results and compare low/high bit branch timings."""
import argparse
import json
import mmap
from pathlib import Path
import statistics
import struct
import tempfile
from unittest.mock import patch

import bench


SWITCH = "VPHONE_LITE_BIT_TEST"
INPUTS = bench.START + 0x40000
MASK64 = (1 << 64) - 1
SEED = 0xD593E71A1CA77E6B
LOOPS = 524288 + 17  # Include a partial rotation so individual bit choices affect the sum.


def branch(bit, nz, reg, words):
    """Encode a signed instruction displacement and bit number split across b5:b40."""
    assert 0 <= bit < 64 and -(1 << 13) <= words < 1 << 13
    return (0x36000000 | ((bit >> 5) << 31) | (nz << 24) | ((bit & 31) << 19)
            | ((words & 0x3FFF) << 5) | reg)


def checksum(first):
    """Sum fall-through adds over the 64 rotations of the input word."""
    cycle = []
    for step in range(64):
        word = ((SEED >> step) | (SEED << (64 - step))) & MASK64
        cycle.append(sum(i + 1 for i in range(32) if ((word >> (first + i)) & 1) != i % 2))
    turns, tail = divmod(LOOPS, 64)
    return (sum(cycle) * turns + sum(cycle[:tail])) & bench.MASK


def guest(samples):
    """One freestanding virt image. No assembler, firmware or guest disk required."""
    image, inputs = bytearray(), bytearray()
    checks, expected = {}, []

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def mov(reg, value):
        emit(0xD2800000 | ((value & 65535) << 5) | reg)
        for i in range(1, 4):
            part = (value >> (16 * i)) & 65535
            if part:
                emit(0xF2800000 | (i << 21) | (part << 5) | reg)

    def bne(label):
        offset = (label - len(image)) // 4
        assert -(1 << 18) <= offset < 0
        emit(0x54000001 | ((offset & 0x7FFFF) << 5))

    def uart(reg):
        for shift in range(0, 32, 8):
            emit(0x5300001C | shift << 16 | (shift + 7) << 10 | reg << 5,
                 0xB90003BC)  # ubfx w28,wN,#shift,#8 then str w28,[x29]

    mov(29, 0x09000000)
    emit(0xD53BE01A)  # mrs x26,cntfrq_el0
    uart(26)
    mov(25, samples + 1)
    again = len(image)
    for name, first in (("bits_0_31", 0), ("bits_32_63", 32)):
        checks[name] = checksum(first)
        mov(0, SEED)
        mov(17, 0)
        mov(18, LOOPS)
        emit(0xD53BE050)  # mrs x16,cntvct_el0
        loop = len(image)
        for i in range(32):
            emit(branch(first + i, i % 2, 0, 2),  # alternate tbz/tbnz .+8
                 0x11000231 | ((i + 1) << 10))  # add w17,w17,#i+1
        emit(0x93C00400, 0x71000652)  # ror x0,x0,#1 ; subs w18,w18,#1
        bne(loop)
        emit(0xD53BE058, 0xCB100318, 0xD360FF1B)  # end counter, elapsed, high half
        uart(24)
        uart(27)
        uart(17)
    emit(0x71000739)  # subs w25,w25,#1
    bne(again)

    # Test data comes from RAM to keep the translator from folding constants.
    # Make SP distinguishable from XZR. This code does not access the stack.
    mov(12, INPUTS)
    mov(9, MASK64)
    emit(0x910003EA, 0x9100013F)  # mov x10,sp ; mov sp,x9
    for bit in range(64):
        mask = 1 << bit
        for nz in (0, 1):
            for delta in (2, -2):
                for reg, value in ((0, mask), (0, MASK64 ^ mask), (31, MASK64)):
                    if reg == 0:
                        inputs.extend(struct.pack("<Q", value))
                        emit(0xF8408580)  # ldr x0,[x12],#8
                    flags = ((bit + nz + delta) & 15) << 28
                    mov(7, flags)
                    emit(0xD51B4207)  # msr nzcv,x7
                    test = branch(bit, nz, reg, delta)
                    if delta > 0:
                        emit(0x52800023, test, 0x52800003)  # w3 = taken ? 1 : 0
                    else:
                        # Enter at the test. Its backward target sets the marker
                        # and skips the test on the way out, so neither path loops.
                        emit(0x52800003, 0x14000003, 0x52800023, 0x14000002, test)
                    if reg == 31:
                        emit(0x910003E0)  # mov x0,sp
                    emit(0xD53B4206, 0x2A060063, 0xD360FC04)  # NZCV | w3, source high half
                    taken = bool((0 if reg == 31 else value) & mask) == bool(nz)
                    label = (f"{'tbnz' if nz else 'tbz'} bit={bit} rt={reg} "
                             f"words={delta} source={value:#018x}")
                    for r, field, want in ((3, "NZCV and direction", flags | taken),
                                           (0, "source low", value & bench.MASK),
                                           (4, "source high", value >> 32)):
                        uart(r)
                        expected.append((f"{label} {field}", want, bench.MASK))
    emit(0x9100015F)  # mov sp,x10
    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF
    image.extend(bytes(INPUTS - bench.START - len(image)))
    image.extend(inputs)
    return image, checks, expected


def compare(arms, rounds, samples):
    image, checks, expected = guest(samples)
    results = []
    with tempfile.TemporaryDirectory() as folder, patch.object(bench, "TASKS", tuple(checks)):
        (Path(folder) / "bench.guest").write_bytes(image)
        for long_tb in ("0", "3"):
            profiles = {name: {"VPHONE_LONG_TB": long_tb, SWITCH: str(int(name == "candidate"))}
                        for name in arms}
            timings = {name: {task: [] for task in checks} for name in arms}
            with patch.dict(bench.PROFILES, profiles):
                for i in range(rounds):
                    for name in (arms if i % 2 == 0 else reversed(arms)):
                        run = bench.measure(arms[name], folder, name, checks, samples, expected, 64, False)
                        for task, values in run["samples_ms"].items():
                            timings[name][task].append(statistics.median(values))
            for task in checks:
                pairs = {name: data[task] for name, data in timings.items()}
                ref, alt = (statistics.median(pairs[k]) for k in ("reference", "candidate"))
                wins = sum(b < a for a, b in zip(pairs["reference"], pairs["candidate"]))
                print(f"LONG_TB={long_tb} {task:10} reference {ref:.3f} ms  candidate {alt:.3f} ms  "
                      f"{100 * (alt / ref - 1):+.1f}%  faster {wins}/{rounds}")
                results.append(dict(long_tb=int(long_tb), workload=task, process_medians_ms=pairs))
    print(f"Verified {len(expected) // 3} TBZ/TBNZ cases and all timing checksums per process")
    return dict(cpu=bench.CPU, branches_per_sample=LOOPS * 32, rounds=rounds, samples=samples,
                cases=len(expected) // 3, checksums=checks, switch=SWITCH, results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--samples", type=int, default=2)
    parser.add_argument("--out", type=Path)
    opts = parser.parse_args()
    if not 1 <= opts.rounds <= 20 or not 1 <= opts.samples <= 10:
        parser.error("Use 1..20 rounds and 1..10 samples")
    if opts.out and opts.out.exists():
        parser.error("Choose a new output path")
    arms = {name: getattr(opts, name).resolve(strict=True) for name in ("reference", "candidate")}
    with arms["candidate"].open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as binary:
        if binary.find(SWITCH.encode() + b"\0") < 0:
            parser.error(f"Candidate lacks {SWITCH}")
    report = compare(arms, opts.rounds, opts.samples)
    if opts.out:
        report["binary_sha256"] = {name: bench.sha256(path) for name, path in arms.items()}
        with opts.out.open("x", encoding="utf8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
