# Combining two branch checks on Windows x64

**Keep the existing checks.** The prototype made the translated code slightly smaller. The changing-target test was slower at both cache sizes. It was faster in just four of ten pairs each time. This patch stays outside native builds and releases.

A cached return or indirect jump must still target a valid translation block. On this host, the adjacent 32-bit `flags` and `cflags` fields form one aligned 64-bit word. The [prototype](key.patch) reads the pair with one load and compares it to a single constant. It retains the invalid bit check in the high half, checks the layout at build time and leaves the address, stamp, `cs_base` and miss paths intact. The test asks whether fewer generated instructions help enough to justify a host-specific path.

## Measurements

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · host mask 0x30 · one emulated Cortex-A76 · no phone or Apple software running in these tests.

Each entry gives the percentage change in elapsed time and the number of faster pairs. Negative is faster. Ten alternating pairs per cache size, four warm samples of 1,048,576 iterations per workload per process. Compare medians of per-process medians. Both arms used the same candidate binary. The label `upstream` in these files means its switch-off control.

| Workload | [64 MiB](64.json) | [3072 MiB](3072.json) |
| --- | ---: | ---: |
| Guards | +0.0% (5/10) | +0.2% (5/10) |
| Pointers | +1.5% (3/10) | +1.2% (4/10) |
| Dispatch | −0.5% (7/10) | −0.1% (6/10) |
| Polymorphic | +8.1% (4/10) | +22.5% (4/10) |
| Mixed | +3.1% (6/10) | −15.1% (7/10) |

Timing was noisy. For example, the 64 MiB control included pointer samples of 6.03 and 44.17 ms in the same process. The mixed test changed direction across cache sizes. Avoid inferring an iOS launch improvement. A separate [1 MiB cache-clear stress run](1.json) used only one pair for correctness. Every process passed the 1,268 checks for memory, direct and indirect relinking, conditions and exceptions.

A separate run with `-d out_asm`, a 64 MiB cache, 128 passes and one warm sample reported 6,936 output blocks in each arm. Summing the `OUT: [size=N]` entries gave 7,524,043 and 7,522,795 bytes. The 1,248-byte saving was about 0.017% of this stream. The assembly trace was excluded from timings. This measures the code generated during the run.

## Reproduce

Use a disposable checkout containing these patches and the Lite sources from `6d3ef96` and the [paired build instructions](../../../native/README.md). Keep the fixed-table, code commitment, translation timer and renderer stage patches built, with runtime experiments off. Apply `key.patch` to the **candidate QEMU source after** the existing dispatch patch, then rebuild just the candidate. Apply `bench.patch` to the Lite checkout to add an isolated profile. Both patches retain the terms of their corresponding sources. Run from the Lite root using one physical core and a trusted candidate path.

```powershell
git apply tests/tcg/packed/bench.patch
python -B tests/tcg/bench.py $candidate --profile packed --cache 1 --rounds 1 --samples 1
python -B tests/tcg/bench.py $candidate --profile packed --cache 64 --rounds 10 --samples 4
python -B tests/tcg/bench.py $candidate --profile packed --cache 3072 --rounds 10 --samples 4
```
