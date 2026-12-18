"""Check live AArch64 register values across Win64 TCG memory hits and misses."""
import argparse
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

import bench


SWITCH = "VPHONE_LITE_KEEP_TEMPS"
MASK64 = (1 << 64) - 1
SOURCE = bench.TABLE
DEST = SOURCE + 3 * (1 << 14)
INPUT = 0xA1B2C3D4E5F68798
GUARD = 0x123456789ABCDEF0
# (bytes, sign-extend load to 64 bits, live registers). Vary pressure around
# the seven Win64 nonvolatile integer registers available to the allocator.
CASES = ((8, False, 10), (8, False, 6), (8, False, 7), (8, False, 8),
         (1, False, 9), (2, False, 10), (4, False, 11),
         (1, True, 10), (2, True, 11), (4, True, 9))


def guest():
    """Use aligned RAM accesses at EL1 with the MMU off, as in relink.py."""
    image, expected = bytearray(), []

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def mov(reg, value):
        emit(0xD2800000 | (value & 65535) << 5 | reg)
        for i in range(1, 4):
            part = (value >> (16 * i)) & 65535
            if part:
                emit(0xF2800000 | i << 21 | part << 5 | reg)

    def uart(reg):
        for shift in range(0, 32, 8):
            emit(0x5300001C | shift << 16 | (shift + 7) << 10 | reg << 5,
                 0xB90003BC)  # ubfx w28,wN,#shift,#8 then str w28,[x29]

    mov(29, 0x09000000)
    emit(0xD53BE01A)  # mrs x26,cntfrq_el0 for bench.measure
    uart(26)
    for i, (size, signed, count) in enumerate(CASES):
        values = [0xDEADBEEF12345678 - r * 0x111111110000093 for r in range(count)]
        for r, value in enumerate(values):
            mov(r, value)
        mov(20, SOURCE + 8 * i)
        mov(21, DEST + 8 * i)
        mov(15, 0)
        mov(19, 2)
        # Start a fresh block with unknown inputs. The first load and store
        # touch different, cold data pages. Execute the same code again
        # without invalidation or intervening I/O to exercise the hit path.
        emit(0xD508871F, 0xD5033B9F, 0xD5033FDF)  # tlbi vmalle1 ; dsb ish ; isb
        loop = len(image)
        if i == 0:
            entry = bench.START + loop
        scale = (size.bit_length() - 1) << 30
        for r in range(count):
            emit(0x91000000 | (r + 1) << 10 | r << 5 | r)  # add xN,xN,#N+1
        emit((0x39800000 if signed else 0x39400000) | scale | 20 << 5 | 14)  # ldr* [x20]
        for r in range(count):
            emit(0x8B0E0000 | r << 5 | r)  # add xN,xN,x14
        emit(0x39000000 | scale | 21 << 5 | (count - 1))  # str* last lane,[x21]
        for r in range(count):
            emit(0x93C00000 | r << 16 | (r + 1) << 10 | r << 5 | r)  # ror xN,xN,#N+1
        emit(0xAA0F03F0, 0xF94002AF,  # mov x16,x15 ; ldr x15,[x21] including guards
             0x71000673)  # subs w19,w19,#1
        emit(0x54000001 | (((loop - len(image)) // 4) & 0x7FFFF) << 5)  # b.ne loop

        # Check each register separately, plus both store readbacks. A good
        # second store must not hide a bad result from the cold helper.
        raw = INPUT.to_bytes(8, "little")[:size]
        loaded = int.from_bytes(raw, "little", signed=signed) & MASK64
        memory = bytearray(GUARD.to_bytes(8, "little"))
        stores = {}
        for snapshot in (16, 15):
            for r, value in enumerate(values):
                total = (value + r + 1 + loaded) & MASK64
                if r == count - 1:
                    memory[:size] = total.to_bytes(8, "little")[:size]
                    stores[snapshot] = int.from_bytes(memory, "little")
                shift = r + 1
                values[r] = ((total >> shift) | (total << (64 - shift))) & MASK64
        for r, value in [*enumerate(values), (14, loaded), *stores.items()]:
            emit(0xD360FC1B | r << 5)  # lsr x27,xN,#32
            uart(r)
            uart(27)
            label = f"case {i} size={size} signed={signed} x{r}"
            expected.extend([(label + " low", value & bench.MASK, bench.MASK),
                             (label + " high", value >> 32, bench.MASK)])

    mov(0, 0x84000008)
    emit(0xD4000002, 0x14000000)  # PSCI SYSTEM_OFF
    for base, word in ((SOURCE, INPUT), (DEST, GUARD)):
        image.extend(bytes(base - bench.START - len(image)))
        image.extend(struct.pack("<Q", word) * len(CASES))
    return image, expected, entry


def check_trace(trace, enabled):
    """Require real preservation in the first loop, not merely a known switch."""
    paths = re.findall(r"^lite-keep (ld|st) mask=([123])$", trace, re.MULTILINE)
    if "OP:" not in trace or "qemu_ld" not in trace or "qemu_st" not in trace:
        raise RuntimeError("Missing load/store block in the filtered TCG trace")
    if not enabled and paths:
        raise RuntimeError("Kept host temporaries with the switch disabled")
    # Labels appear in emission order. The final readback load may be a hit
    # even on turn one, so it cannot stand in for the initial cold load.
    if enabled and [kind for kind, _ in paths[:2]] != ["ld", "st"]:
        raise RuntimeError(f"Expected preservation on the first load and store, got {paths}")
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    exe = args.candidate.resolve(strict=True)
    image, expected, entry = guest()
    profiles = {"off": {SWITCH: "0"}, "on": {SWITCH: "1"}}
    with patch.object(bench, "TASKS", ()), patch.dict(bench.PROFILES, profiles):
        bench.check_profile(parser, exe, "on")
        for name in profiles:
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "bench.guest").write_bytes(image)
                bench.measure(exe, folder, name, {}, 0, expected, 64, False, trace_entry=entry)
                trace = (Path(folder) / "ops.log").read_text(encoding="utf8")
            paths = check_trace(trace, name == "on")
            print(f"{name}: {len(CASES)} cold/warm pairs, {len(expected)} UART words, "
                  f"first loop masks {paths}")


if __name__ == "__main__":
    main()
