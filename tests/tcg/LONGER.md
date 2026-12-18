# More forward branches in one translation

**The five-branch option shortened two branch-heavy loops by 5–7%.** Changes in the five general workloads ranged from 0.8% faster to 1.0% slower. Keep this experiment opt-in. Loop results alone say little about an app opening or responding to a tap.

18 December 2026 · Ryzen 9 9950X3D · 64 GB installed · Windows 11 x64 · 96 MiB L3 group · same local executable for all timing comparisons · 64 MiB translation cache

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

## Reproduce

Follow the [native build procedure](../../native/README.md) and make the verified runtime DLLs available to the child processes. From the repository root, use the same candidate for every arm.

```powershell
python -B tests/tcg/longer.py $candidate --rounds 10 --samples 5 --out longer.json
foreach ($mode in 'side4','side5') {
    python -B tests/tcg/bench.py $candidate --profile $mode --rounds 6 --samples 4 --out "$mode.json"
    foreach ($size in 1,64,3072) {
        python -B tests/tcg/bench.py $candidate --profile $mode --cache $size --rounds 1 --samples 1
    }
}
```
