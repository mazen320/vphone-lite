# ARM64 translation checks

[bench.py](bench.py) exercises the real AArch64 translator with a small, self-contained instruction stream. It needs Python 3.9+ and a trusted QEMU executable with its dependencies. The test uses a temporary guest RAM image, one vCPU, 64 MiB of RAM, a 64 MiB TCG cache, no guest disk or networking, and no Apple software. Each guest shuts down through PSCI. Each child has a 60-second timeout.

## Run

Run these examples from the repository root after extracting and verifying the pinned Windows runtime. Adjust the executable paths to match your local builds.

```powershell
$release = '.build/runtime/bin/qemu-system-aarch64.exe'
python -B tests/tcg/bench.py $release --profile short --rounds 2 --samples 2
```

This quick comparison uses the Windows launcher's current CPU settings as its reference. The second arm disables forward branch chaining. The benchmark clears inherited QEMU and vphone tuning settings in the child environment. Checksums and exception checks are pass/fail gates. Timing varies across hosts.

For a source comparison, build baseline and patched QEMU from the same source and toolchain with identical options. Set the paths to the two local builds below. With the switches off the candidate can serve as its own baseline, so the first path may point to the patched binary as well.

```powershell
$base = '.build/baseline/qemu-system-aarch64.exe'
$candidate = '.build/candidate/qemu-system-aarch64.exe'
python -B tests/tcg/bench.py $base --candidate-exe $candidate --profile combined --rounds 8 --samples 4 --passes 32768 --out .build/tcg-combined.json
```

Run `split` and `index` separately before attributing a change to either patch. The script checks that the candidate includes the requested Lite switch names. That check alone cannot prove the optimized code executed. In particular the indexed path needs host BMI2 support. JSON output preserves every timed sample, switch overrides and executable SHA-256 values without storing local paths. Keep the PC otherwise idle, avoid background builds and repeat runs before drawing conclusions.

| Profile | Change from the reference arm |
| --- | --- |
| `upstream` | No override. Use this to compare two builds at identical settings. |
| `short` | `VPHONE_LONG_TB=0` instead of the launcher's 3. |
| `split` | `VPHONE_LITE_SPLIT_CC=1` in a patched binary. |
| `index` | `VPHONE_LITE_TLB_INDEX=1` in a patched binary. |
| `combined` | Both Lite switches. |
| `no-ibc` | Disable the fork's indirect branch cache. |
| `replace1`, `replace2`, `replace4`, `replace16`, `replace32`, `replace64` | Change the replacement interval for the indirect branch cache from 8. |
| `flags` | Negative control for the upstream experimental `VPHONE_FLAGS=1` path. On the pinned v0.5.43 binary this fails the saved-flags check described below. Leave it disabled for normal use. |

## What runs

The generic Arm `virt` board allows a tiny test program to execute without boot ROMs. The `cortex-a76` CPU shares the absence of branch target identification with the fork's [apple-gxf model](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/cpu64.c#L747-L779). This matters because the [indirect branch cache](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/tcg/translate-a64.c#L1058-L1099) is unavailable on the generic `max` CPU with BTI. The guest enables stage-1 translation with a 16 KiB granule, maps its RAM with 32 MiB blocks and writes results to a PL011 serial port.

| Timed case | Instructions exercised |
| --- | --- |
| Guards | Integer mixing with three forward conditional branches and a backward loop |
| Pointers | Paired loads through a shuffled 64 KiB cyclic graph, scratch stores and reloads |
| Dispatch | Indirect calls with a preferred target for each batch, eight handlers on different pages and returns |
| Polymorphic | The same indirect call site with frequent target changes |
| Mixed | Dependent loads, branch-based target selection, indirect calls, arithmetic, stores and reloads |

Each process runs one discarded warm-up followed by the requested timed samples. The guest reads its virtual counter immediately before and after each workload. UART output, process startup and validation are outside the measured interval. The host recomputes results independently with Python integers and checks **every** sample including warm-up. Run order alternates by process pair. The reported value is the median of the process medians, and the delta is the percentage change in elapsed time. Lower is faster. Host scheduling and thermal variation still affect the values.

## Correctness gates

After timing, every process checks 112 memory results and 676 condition and exception results.

- The memory cases cross 16 KiB boundaries with unaligned byte, word and paired operations. Surrounding bytes must survive a paired store. Two virtual addresses 4 GiB apart map to distinct physical RAM with identical low address bits. Alternating reads must return the correct value even when the TLB indices collide.
- The condition matrix compares branch choice and the full NZCV register for 32-bit and 64-bit CMP and ANDS, register and immediate operands, six input pairs, and all fourteen conditional branch codes. High input bits are deliberately nonzero for W-register operations.
- The final two cases enable alignment checking, compare `0x80000000` against 1, take either branch path, then read an unaligned word before the next compare. An EL1 exception handler saves the syndrome and status before it returns. Both paths must report a synchronous alignment fault with carry and overflow set (`NZCV = 0x30000000`). The upstream experimental flags scan loses this state on the pinned build, even though ordinary workload checksums pass.

These are focused single-core translator experiments. They do not reproduce a full iOS guest, real applications, multi-core scheduling, frame pacing, boot latency or graphics. A shorter guest loop alone cannot establish an iOS speedup.
