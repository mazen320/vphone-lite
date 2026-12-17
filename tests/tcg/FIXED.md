# Does a shorter memory lookup make ARM code faster?

On this PC, the biggest change in a dependent load loop came from **which addresses competed for the same table entries**. With equal table sizes, the shorter lookup saved less than 1% in the smallest test. Larger tests went in both directions.

[The prototype](../../native/README.md#memory-indexing) changes how generated x64 code finds recently translated guest addresses. The control uses dynamic tables. The `table` mode uses embedded tables of 1,024 entries with the old lookup. The `on` mode uses the same tables and addresses them directly. All modes used the same executable with the same reserved space. Only the developer build includes this experiment.

## Separating capacity from instructions

[inline.py](inline.py) walks a shuffled cycle of 1,048,576 dependent loads. Each page has a single node. The guest runs at EL1 and tests ordinary loads, loads with unprivileged permissions and loads with privileged access never (PAN) set. Timings are in milliseconds. Each link in the first column opens all samples for that comparison.

| Pages | Control | EL1 control → on | Unprivileged control → on | EL1 with PAN control → on |
| --- | --- | ---: | ---: | ---: |
| [32](results/fixed-off-32.json) | Dynamic | 2.573 → 2.557 | 2.574 → 2.561 | 2.568 → 2.554 |
| [32](results/fixed-table-32.json) | Table | 2.576 → 2.560 | 2.583 → 2.563 | 2.590 → 2.563 |
| [128](results/fixed-chain.json) | Dynamic | 23.158 → 3.810 | 38.413 → 3.795 | 23.453 → 3.815 |
| [128](results/fixed-table-128.json) | Table | 3.833 → 3.816 | 3.825 → 4.022 | 3.781 → 3.932 |
| [512](results/fixed-table-512.json) | Table | 68.008 → 81.599 | 79.771 → 80.054 | 76.623 → 80.865 |
| [1,024](results/fixed-table-1024.json) | Table | 164.716 → 130.594 | 144.213 → 157.029 | 110.693 → 126.564 |

The 128-page result is a warning against extrapolating a microbenchmark to iOS. The guest uses 16 KiB translation granules. The [virt board](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/hw/arm/virt.c#L3288) requests a 4 KiB minimum target page. With 4 KiB indexing, the 128 nodes compete for just 114 distinct slots in a 256-entry table. With 1,024 entries all 128 land in distinct slots. The 32 nodes land in distinct slots in both cases. These are predicted slot counts for the generated addresses. The guest does not count actual misses or dynamic resizing. Holding the table layout fixed removes the spectacular speedup.

All processes passed the three chain checksums and 29 memory checks, including colliding addresses, aliases above 4 GiB, unaligned accesses across pages, remapping, permission faults and invalidation.

## Mixed execution

The [general translator test](README.md) ran with the switch off and on. In these files `upstream` means the same experimental executable with the switch off. Numbers give elapsed time change and faster pairs out of eight. Negative values mean faster. Runs varied substantially, especially for indirect branches.

| Workload | [64 MiB code cache](results/fixed-mix-64.json) | [3,072 MiB code cache](results/fixed-mix-3072.json) |
| --- | ---: | ---: |
| Guards | +0.9% (2) | −0.2% (5) |
| Pointers | +2.3% (3) | −0.3% (4) |
| Dispatch | +1.8% (1) | +6.3% (4) |
| Polymorphic | −12.3% (6) | −21.1% (5) |
| Mixed | −2.0% (5) | −11.3% (5) |

All processes passed the 1,268 correctness checks. The [1 MiB cache stress run](results/fixed-mix-1.json) forced additional code churn. It had one pair only and is excluded from performance comparisons.

## Reproduce

Windows 11 x64, Ryzen 9 9950X3D, one physical core with two threads on the 96 MiB cache group (mask `0x30` on this PC), 17 December 2026. [Source](https://github.com/mazen320/vphone-lite/tree/f34971c), local stripped QEMU SHA-256 `99b7e434a0c575222257ecb294d1f37f46a676eaa603e0d68a99f085b9fd08fa`. One discarded warm-up and four measured samples per process. Pair order alternated. Each number is the median of process medians. The 32-page follow-up ran separately, between phone boots. No phone was running during these measurements.

Use a trusted developer build, set `$exe` to its executable path and put the runtime dependencies on your process PATH. Choose an available physical core on your own processor. Leave other experimental switches off.

```powershell
foreach ($pages in 32,128,512,1024) {
    python -B tests/tcg/inline.py $exe --rounds 8 --samples 4 --control table --pages $pages
    if ($pages -le 128) {
        python -B tests/tcg/inline.py $exe --rounds 8 --samples 4 --control off --pages $pages
    }
}
foreach ($cache in 64,3072) {
    python -B tests/tcg/bench.py $exe --profile direct --rounds 8 --samples 4 --cache $cache
}
python -B tests/tcg/bench.py $exe --profile direct --rounds 1 --samples 4 --cache 1
```

These workloads test one vCPU. They cannot establish multi-CPU correctness, compatibility on hosts without BMI2, or a speedup on a phone.
