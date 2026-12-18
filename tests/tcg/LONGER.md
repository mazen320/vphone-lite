# More forward branches in one translation

**The five-branch option shortened two branch-heavy loops by 5–7%.** Changes in the five general workloads ranged from 0.8% faster to 1.0% slower. Keep this experiment opt-in. Loop results alone say little about an app opening or responding to a tap.

18 December 2026 · Ryzen 9 9950X3D · 64 GB installed · Windows 11 x64 · 96 MiB L3 group · same local executable for all timing comparisons · 64 MiB translation cache

The [iOS comparison](../phone/EXITS.md) found no repeatable app launch benefit. It also recorded one failed boot and a stall lasting more than five seconds.

## Design

The [pinned ARM translator](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/tcg/translate-a64.c) can continue past three eligible forward conditional branches. Each taken branch uses one of three dedicated jump slots. The [developer patch](../../native/longer-blocks.patch) lets the continuing path cross one or two additional branches. It can retain clean register values and avoid another block entry. TCG still synchronizes guest state at conditional branches and possible faults.

The terminal instruction gets the first choice of slots 0 and 1. The first three forward branches still use slots 2 through 4. The fourth and fifth branches can borrow unused terminal slots. When none is free, the taken branch restores its target PC and uses the existing generic lookup. It leaves the final instruction's return predictor and indirect target cache alone. The translator uses a little extra scratch space. **Each cached block still has a 256-byte record** on this PC. Generated code size and the frequency of cache clears can still change.

The switch takes effect only on the native Windows x64 developer build with `VPHONE_LONG_TB=3`. Set `VPHONE_LITE_SIDE_EXITS` to exactly `4` or `5` before starting a fresh process. Leave it unset for the control. Single-step, instruction counting, disabled chaining and explicit instruction limits keep their existing behavior. Check the effective limit with `info jit` outside timing runs. Direct jump statistics based only on slots 0 and 1 can now include borrowed slots.

## Checks

[longer.py](longer.py) generates a small ARM64 program. It exercises 168 paths and checks 2,112 serial output words plus independent loop checksums per process. It enters the same code through two virtual addresses, exercises forward exits before a return, call, conditional branch or fault, checks stores to adjacent pages and validates the PC, link register, flags and saved exception state. This includes 16 intentional misaligned loads. The packaged reference passed separately. With the development executable we ran all three settings.

For the five-guard routine ending in a return, a separate QEMU `-d op` trace limited to `0x40143f00..0x40143f7f` showed 20 and 8 guest instruction markers in two translated blocks in the control. Four exits gave 25 and 3 in two blocks. Five exits yielded a single block of 28. This confirms the setting changed the translation. The trace used only the generated test program.

Each extended setting also passed 112 memory, 192 relinking, 288 indirect branch and 676 flag and exception checks at 1, 64 and 3,072 MiB cache sizes. The 1 MiB run stresses cache turnover. The 3,072 MiB run exercises the x64 far-jump path. Concurrent invalidation and interrupt delivery still need targeted tests.

## Timings

Each loop repeats 2,097,161 times. Each forward branch skips its own weighted addition about once per 256 iterations, so the continuing path dominates. Discard one cold iteration of each workload per process. Take the median of five warm times in each process, then the median across ten rounds. The order reverses on alternating rounds and rotates after each pair. Parentheses show faster rounds against the same round's three-exit control.

| Workload | 3 exits | 4 exits | 5 exits |
| --- | ---: | ---: | ---: |
| Four guards | 8.216 ms | 7.691 ms (10/10) | 7.669 ms (10/10) |
| Five guards | 9.620 ms | 9.801 ms (2/10) | 9.123 ms (10/10) |

See [per-process medians](results/longer.json) and the general workload samples for [four](results/side4.json) and [five](results/side5.json) exits. These last two series used six rounds and four warm samples per process. The labels `stock` and `upstream` in these files both mean the switch was off in this same developer binary. The compiler warned that several changed functions no longer matched the original build's profile data. All timed modes used the same compiled code.

## What changes when branches are frequently taken?

A second [eight-round test](results/side-extended.json) adds two controls. One guard fires in five out of eight iterations in the frequent case, compared with five out of 256 in the rare case. In the original loop a final conditional branch needs both terminal slots. In the call case a separate subroutine ends with a return, leaving both slots available. Each table entry is the median of eight within-round ratios against the same binary with the three-branch default. Negative values mean less elapsed time. These runs used four warm samples per process.

| Five guards | 4 exits | 5 exits | Faster rounds with 5 |
| --- | ---: | ---: | ---: |
| Rare, loop | +3.6% | −5.5% | 8/8 |
| Frequent, loop | +17.4% | **+26.3%** | 0/8 |
| Rare, call | +4.4% | −4.4% | 7/8 |
| Frequent, call | +12.1% | **−7.1%** | 8/8 |

Frequent taken exits with no spare direct links are expensive. The call also changes the surrounding instruction sequence, so the difference between rows cannot isolate a single cost. This is a reason to test restricting extensions to blocks with spare slots. Keep the original three-branch default.

The second run also gives the two virtual aliases different physical code for four cross-page destination pages, with the same source instructions. The high targets add 1,024 to their results. Reusing the wrong physical destination would now change the expected numeric result even if the program counter and return address were correct. All 2,112 output words per process matched in the reference check and at all three limits in the developer binary.

## Preserve the direct jumps

The [linked-exit patch](../../native/linked-exits.patch) retries translation once with three guards when a fourth or fifth would lose an otherwise usable jump slot. This happens while the block is still in intermediate form, before emitting machine code. It retains the same instruction budget and locked page. The retry excludes plugins, unusual translation modes, multiple pages and input assembly logging. The extra translation work can affect cold starts.

In a [separate eight-round run](results/linked-extended.json), the frequent loop took **28.6% longer** at five exits and **1.1% longer** with the retry. Both compare against three exits in that same executable. The rare loop went from 4.7% faster to 0.2% slower. The call cases with the retry took 3.5% less time with rare guards and 2.1% less with frequent guards. This limits the loss on one synthetic workload. It does not establish a speedup on iOS.

The test first inspects QEMU's intermediate operations for two five-guard routines without timing. A routine ending in a return retained all 28 guest instructions at either five-exit setting. A routine ending in a conditional translated 27 instructions at five exits and 20 with the retry, matching the original 20. The six checks use `-d op` on the synthetic image. Logging with `-d in_asm` disables retries. The `info jit` line reports the configured mode, not how many blocks used it.

## Reproduce

Follow the [native build procedure](../../native/README.md) and make the verified runtime DLLs available to the child processes. From the repository root, use the same candidate for every arm.

```powershell
python -B tests/tcg/longer.py $candidate --rounds 10 --samples 5 --out longer.json
python -B tests/tcg/longer.py $candidate --remap --frequent --rounds 8 --samples 4 --out side-extended.json
python -B tests/tcg/longer.py $candidate --remap --frequent --linked --rounds 8 --samples 4 --out linked-extended.json
foreach ($mode in 'side4','side5','linked5') {
    python -B tests/tcg/bench.py $candidate --profile $mode --rounds 6 --samples 4 --out "$mode.json"
    foreach ($size in 1,64,3072) {
        python -B tests/tcg/bench.py $candidate --profile $mode --cache $size --rounds 1 --samples 1
    }
}
```
