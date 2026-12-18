# Reducing the work at ARM64 block boundaries

**The same-page change helped in a synthetic loop that takes many forward branches.** On the largest test the shorter interrupt poll alone made the taken path slower in all four pairs. Both switches are off by default. These tests exercise the developer engine on ARM64 virt. They cannot measure an iOS launch.

The [eight-boot iOS comparison](../phone/PAGE-PC.md) found a much smaller difference in launch time and no consistent improvement in scrolling. Both versions remain off by default.

## What the switches change

[Page PC](../../native/page-pc.patch) lets an eligible block start with the right virtual page and the predecessor's offset. A same-page direct jump can then skip writing the program counter on its hot path. A block that needs an address, for example an ADR instruction or a call's return address, reconstructs it from the live virtual page and its own instruction offset. If a link is missing or has been invalidated, the code after the jump still computes the complete PC before returning to the dispatcher. Indirect branches and checked cross-page jumps always supply a full address.

Only ordinary AArch64 user-mode blocks with a known code page and PC-relative translation can opt in. Special modes such as instruction counting, breakpoints, guarded entry checks and single stepping stay on the old path. An eligible block cannot link directly to a block that needs an exact incoming PC. The entry offset plus one fits in the block record's existing padding. Zero marks an ordinary entry. The interrupt exit uses that offset to reconstruct the unexecuted block's address. Per-instruction fault recovery already uses the guest page and a saved offset.

A cost of this approach is extra masking when a full PC is needed. The generated fallback code can also be larger. A debug print that reads the raw entry PC before fault recovery can see the predecessor's offset. Treat this as a developer experiment.

[Fold poll](../../native/fold-poll.patch) changes the first x64 interrupt check from a load into a temporary followed by a register test to a signed compare against zero in memory. It reads the same aligned 32 bits at the same point and keeps the same conditional jump. It only matches the adjacent operations when the temporary dies at that branch. The original path handles all other forms and remains available for per-op size profiling.

## Correctness checks

Run these in the same Windows build environment as [build-pair.sh](../../native/build-pair.sh). Set `$candidate` to the new native executable with its runtime dependencies available. Both options require the native x64 candidate with plugins disabled. Tests run with one virtual CPU and no Apple assets.

```powershell
foreach ($cache in 1,64,3072) {
    python -B tests/tcg/page_pc.py $candidate --cache $cache
    python -B tests/tcg/bench.py $candidate --profile fold-poll --cache $cache --rounds 1 --samples 1
}
python -B tests/tcg/entry.py $candidate --timings .build/entry.csv
```

- [Address aliases](page_pc.py) checked both modes at each cache size. Each run covered 60 user-mode paths, 120 exceptions and 1,740 expected UART words. Two virtual addresses share one physical code page and see different data beyond it. Checks include ADR, ADRP, literal loads, return addresses, first-instruction alignment and translation faults, supervisor calls and exact saved state. A filtered translation trace verifies that the PC update moved past the jump for each of three link slots. The test uses a 16 KiB guest granule. The virt target reported a 4 KiB translation page. The phone uses 16 KiB.
- [Interrupts](entry.py) checked 64 asynchronous monitor stops per setting in all four combinations. Each link in a 37-block loop updates a progress register. The saved PC must agree exactly with that register at every stop. This checks resumption after a host stop. The guest masks hardware interrupts.
- On six synthetic blocks the generated lengths in bytes changed from 63, 84, 96, 112, 128, 144 to 63, 80, 96, 112, 128, 140. Alignment absorbed some byte savings. The benchmark also checked memory, relinking, indirect branches, conditions and exceptions at each cache size.

## Branch timings

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB RAM · 96 MiB L3 group · one Cortex-A76 guest CPU · 64 MiB translation cache · three forward side exits

The [raw table](entry.csv) contains the medians of three warm samples after one warm-up per direction. Each sample covers 20,971,520 conditional branches, including the time to send a selector and receive the result over a local emulated serial port. Every sample must return the expected checksum. Taking the branch skips one addition. Compare settings **within each direction**. The test ran four times in alternating order, starting with both switches off, poll only, page only, then both on.

| Guards in loop | Direction | Both off | Poll only | Page only | Both on | Page only, paired change |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 32 | Taken | 9.606 ms | 9.368 ms | 8.851 ms | 8.509 ms | −7.90% |
| 256 | Taken | 9.463 ms | 9.032 ms | 8.519 ms | 8.456 ms | −10.26% |
| 2,048 | Taken | 23.105 ms | 25.148 ms | 20.729 ms | 21.675 ms | −13.16% |
| 32 | Fall through | 8.338 ms | 8.360 ms | 8.208 ms | 8.205 ms | −1.57% |
| 256 | Fall through | 8.363 ms | 8.318 ms | 8.249 ms | 8.265 ms | −0.95% |
| 2,048 | Fall through | 11.325 ms | 11.457 ms | 10.297 ms | 10.263 ms | −9.34% |

Times are medians across the four rounds. The last column uses the median of four within-round percentage changes. Only the page setting improved all six medians independently. We selected it alone for phone testing. The largest taken case improved in three of four rounds. The poll-only change there was +8.97%, which warrants further investigation before enabling it generally.

## Packed exits

The [packed mode](../../native/packed-pc.patch) moves the unlinked same-page fallback out of generated code. A PC-relative block has no fixed virtual address, so its unused 64-bit field can hold five 12-bit offsets in instruction units. A separate mask says which links need reconstruction. A target of zero is valid. This still uses 256-byte block records. The current translation page must be at most 16 KiB.

When a link is missing, the CPU dispatcher combines the current virtual page with the offset of the actual exit slot before processing interrupts. It reads immutable data from the source block. A concurrent unlink cannot change the offset. A null return, interrupted block entry, checked cross-page link or indirect jump keeps its own handling. In-place retries reset both the mask and the offsets before translation.

Use `VPHONE_LITE_PAGE_PC=packed` for a new developer process. In `info jit` the mode is 2, compared with 1 for the inline fallback and 0 for the original. The page and packed block counts show the active code in the current cache. Neither measures how often those blocks execute.

```powershell
foreach ($cache in 1,64,3072) {
    python -B tests/tcg/page_pc.py $candidate --packed --cache $cache
}
python -B tests/tcg/entry.py $candidate --packed --timings .build/packed-pc.csv
```

The five-slot test includes destinations at offsets zero and 0xffc. Each setting passed all 60 paths and 120 exceptions at each cache size. The translation trace checked for a direct jump followed immediately by an exit with the correct slot. All 384 asynchronous stop checks passed across three PC modes with the poll switch on and off.

### How much space did it save?

We repeated the same two-direction branch test in a new build with the poll optimization disabled. The [36 runs](packed-pc.csv) used the original, inline and packed settings in alternating order. We read the code buffer after timing both directions, including the small supervisor driver. No cache flushed. Each row gives the median across four runs at that size. The times are percentage changes from the original in the same round, summarized by their median.

| Guards | Blocks | Original bytes | Inline bytes | Packed bytes | Packed size change | Packed taken time | Packed fall-through time |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 72 | 21,967 | 24,175 | 18,703 | −14.86% | −18.16% | −1.58% |
| 256 | 352 | 125,903 | 145,135 | 100,239 | −20.38% | −21.29% | −1.04% |
| 2,048 | 2,594 | 959,679 | 1,113,663 | 756,975 | −21.12% | −14.12% | −8.09% |

The packed version was faster on all 12 taken comparisons and nine of 12 fall-through comparisons. The first two loops deliberately stress direct branches. Ordinary iOS code also performs loads, calls, arithmetic, indirect jumps and graphics work. Code buffer savings in these loops cannot establish a reduction in total phone RAM or predict time to app content.
