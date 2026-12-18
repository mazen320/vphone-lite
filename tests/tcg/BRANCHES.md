# Testing one ARM bit per branch

**Keep this prototype off by default.** The change shrank generated code for two isolated branches. A dedicated branch loop often ran faster, with considerable variation across processes. The [four-boot iOS comparison](../phone/BITS.md) found no consistent launch benefit.

## Why this change

ARM64 `TBZ` and `TBNZ` branch on a single bit without updating NZCV. In [the candidate](../../native/bit-test.patch), the translator sends the source register and mask directly to the backend as a TCG test condition. Windows x64 can choose an immediate test or bit test and avoid a temporary register. The normal and side-exit destinations stay the same.

On one Windows x64 build, the first translation block for `tbz x5, #3, .+8` shrank from 115 to 111 bytes. For bit 39 it shrank from 127 to 115 bytes. These include block overhead. To check, use the diskless [test harness](bench.py) with `VPHONE_LONG_TB=0`. At the loader address put `branch(bit, 0, 5, 2)` from [bit_test.py](bit_test.py), a NOP and the PSCI shutdown sequence. Inspect the first block with `-d op_opt,out_asm`. The optimized IR changed from `and_i64` and `brcond_i64 eq` to `brcond_i64 tsteq`.

## Timed loops

18 December 2026 · Ryzen 9 9950X3D · Windows 11 x64 · same private candidate on both arms · upstream 0.5.50 pins · 64 MiB code cache · one virtual ARM CPU · process allowed both logical processors of one physical core.

Each [pair](branches.csv) uses two new processes in alternating order. Each process checks one cold and five warm samples, 16,777,760 bit branches per sample, the expected sums and 768 branch cases. The table gives the median of ten process medians in milliseconds. Wins count pairs in which the enabled process finished its loop sooner.

| Batch | Long blocks | Bits | Off | On | Wins |
| --- | ---: | --- | ---: | ---: | ---: |
| 1 | 0 | 0–31 | 36.986 | 17.018 | 7/10 |
| 1 | 0 | 32–63 | 16.533 | 22.075 | 4/10 |
| 1 | 3 | 0–31 | 12.254 | 9.660 | 8/10 |
| 1 | 3 | 32–63 | 12.864 | 13.814 | 7/10 |
| 2 | 0 | 0–31 | 13.681 | 13.041 | 9/10 |
| 2 | 0 | 32–63 | 15.701 | 15.083 | 6/10 |
| 2 | 3 | 0–31 | 11.310 | 10.312 | 7/10 |
| 2 | 3 | 32–63 | 13.142 | 11.172 | 9/10 |

The first batch overlapped other work on the PC. For example, the first control loop varied from 14.55 to 57.64 ms. The repeat began after two consecutive seven-second samples with less than 32% host CPU use and at least 14 GiB free in both RAM and the commit budget. There was no isolation from other Windows processes. Retain both batches and report the variability.

The [general ARM checks](README.md#single-bit-branches) also passed with 1, 64 and 3,072 MiB translation caches. This covers memory access, relinking, indirect calls, flags and exceptions. The switch is developer-only and requires a fresh process.
