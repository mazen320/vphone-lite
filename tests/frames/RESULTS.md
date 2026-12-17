# Frame pacing and CPU limits

The [follow-up on long gaps at the top of Settings](TURNS.md) tests a different memory lookup and two gesture timings. It includes the individual gaps for all 20 drags.

The [smaller phone profile results](../phone/MEMORY.md) cover separate trials. Their [per-drag data](memory.csv) are independent of the totals below.

17 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB installed · RTX 3080 · 144 Hz desktop · iPhone 16, iOS 27.0.1 · vphone-windows 0.5.50

## What to try

Use Standard graphics and leave the larger L3 group selected on the tested processor. Avoid assuming a faster display mode or pinning each virtual CPU to one physical core will help. This experiment measured Vulkan queue calls on one PC. Individual apps, GPUs and processors can behave differently.

## Repeatable Settings drags

[The measurements](measurements.csv) include two 12-second drags per condition per comparison. Each recorded 900 move events at 75 Hz, reversing direction every half second. We reset Settings to the top before each round. The **inset** test also moved the list upward by 40% of the screen height and paused before starting. Both positions used the same timed gesture. The earlier [phone experiments](../phone/RESULTS.md) used a different gesture and did not reset the list.

| Guest mode and start | CPU placement | Window updates/s | p95 interval, ms | p99 interval, ms | Gaps ≥50 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| 60 Hz, inset | All | 63.1 | 38.9 | 69.1 | 59 |
| 60 Hz, inset | 96 MiB group | 81.4 | 24.7 | 30.2 | 0 |
| 60 Hz, top | All | 88.8 | 17.7 | 85.7 | 30 |
| 60 Hz, top | 96 MiB group | 98.4 | 16.5 | 60.3 | 28 |
| 120 Hz, inset | All | 50.5 | 74.7 | 88.3 | 119 |
| 120 Hz, inset | 96 MiB group | 79.0 | 25.0 | 33.4 | 2 |
| 120 Hz, top | All | 79.0 | 19.2 | 95.6 | 25 |
| 120 Hz, top | 96 MiB group | 95.0 | 17.1 | 67.6 | 25 |

The 60 Hz inset comparison showed the clearest gain. At the top of the list the long intervals persisted. Of the 28 long intervals on the larger cache group, 22 overlapped a scheduled reversal. That timing alone cannot show whether the guest was stalled or the UI intentionally slowed motion near the boundary. A faster average can still include visible pauses.

**How to read the table.** The rate is the mean of two per-drag window update rates from the renderer. The interval statistics are means of the per-drag nearest-rank percentiles between adjacent Vulkan presentation calls. Gap counts are totals over the two drags, including the first reporting interval. They measure calls to the graphics API, not frames physically displayed. The "All" setting allows normal Windows scheduling. It does not require every core to be busy.

## Other CPU and graphics experiments

| Inset test, 60 Hz | CPU placement | Window updates/s | p95 interval, ms | Gaps ≥50 ms |
| --- | --- | ---: | ---: | ---: |
| Per-core comparison | 96 MiB group | 81.9 | 25.1 | 0 |
| Per-core comparison | 96 MiB group, one core per virtual CPU | 81.5 | 24.8 | 1 |
| Smaller cache comparison | All | 51.9 | 71.9 | 114 |
| Smaller cache comparison | 32 MiB group | 53.5 | 67.4 | 104 |

The smaller group showed little benefit here. The two cache groups also differ in clock behavior. These comparisons do not isolate cache size from every other CPU difference. The per-core option kept both SMT threads of a physical core available to its assigned guest CPU. Graphics and the separate SEP processor could use the whole selected group. Neither test justified adding another launcher option.

### How we measured

- See [the test layer and commands](README.md). All rows above used stock compact QEMU with 8 guest CPUs, a 6 GiB translation buffer and the same phone. We used the larger cache group in mode 1, individual vCPU placement in mode 2 and the smaller group in mode 3. No cache flush or skipped input target was recorded in those timed comparisons.
- The 60 Hz boot first ran exploratory drags. Then we ran `inset60` with order 0110, `top60` with 1001, `each-core` with 2112 and `small-cache` with 0330. The first version of the layer checked for a single swapchain per call. One visible phone was in use. The first two comparisons selected calls by start time. Later measurements exclude calls straddling release.
- The 120 Hz trial used a separate boot with a final QEMU machine option `-machine gfx-modes=860x1864@120`. We verified the guest mode with QMP on both boots. This changes the advertised mode and does not cap the recorded rates. The Windows display stayed at 144 Hz. The updated timing layer also detects a change of swapchain during the drag. We ran `refresh120` with order 0110 after a separate warm-up, then `top120` with 1001.
- The 24 rounds above recorded 21,377 Vulkan calls. Both rates and timings varied between control runs. Comparing placements inside each run is more informative than ranking separate boots. A dedicated test of input latency, compositor presentation and physical display behavior remains open.
- Use `python -B tests/frames/export.py inset60.json top60.json` with your reviewed files to generate a CSV of selected numeric fields. Treat the source JSON and diagnostic logs as private.

## Automatic guest CPU count

We restricted the launcher process to groups of complete physical cores on the same desktop. The launcher selected the guest CPU count automatically. We checked the host affinity, QEMU launch arguments and live QMP `smp.cpus`, then booted iOS, opened Settings and Calendar, dragged in Settings and shut down normally. Both sessions used the stock runtime and the development timing layer. Each had a 130-second settle after setup status, one warm-up and two measured rounds with four successful app appearances.

| Test | Available physical cores / hardware threads | Guest CPUs | Host L3 | Translation cache | Ready, s | Median appearance, s | Updates/s | p95 interval, ms | Gaps ≥50 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| auto-four | 4 / 8 | 4 | 32 MiB | 2 GiB | 90.5 | 3.79 | 42.3 | 88.4 | 132 |
| auto-six | 6 / 12 | 6 | 96 MiB | 6 GiB | 30.7 | 2.74 | 81.5 | 24.3 | 0 |

The translation cache sizes were set for these tests. The four-core session recorded a cache clear between the two JIT queries. The six-core session recorded none. The two rows change several variables, so they verify correct configuration and show possible behavior under load. They do not measure the effect of changing one setting or establish performance on another machine. Neither configuration ran on a physical 6+6 processor or a 16 GB computer.

When Windows restricts a supported non-hybrid process to fewer than eight physical cores, Lite counts each available core once, even when both SMT siblings are allowed. It keeps upstream's minimum of two guest CPUs. Multi-group systems, hybrid CPUs, custom CPU sets, explicit CPU overrides and incomplete topology information fall back to upstream behavior. The separate opt-in six-core L3 placement requires two whole groups of six cores with unequal caches of at least 96 and 32 MiB. That explicit choice includes a six-CPU limit.

## Four-core translation experiments

Keep the upstream translator defaults. We reran the four-core configuration on the same 32 MiB cache group with 4 guest CPUs and a 2 GiB translation buffer. Each row represents one boot, four detected app appearances and two 12-second inset drags after warm-up. The six-core test above ran between the initial control and the first experiment. The [per-round CSV](measurements.csv) includes Vulkan timing summaries for each drag.

| Run | Ready, s | Median appearance, s | Window updates/s | p95 interval, ms | Gaps ≥50 ms | JIT clears before → after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| auto-four, defaults | 90.5 | 3.79 | 42.3 | 88.4 | 132 | 1 → 2 |
| short-follow | 66.4 | 4.00 | 48.3 | 79.1 | 110 | 2 → 2 |
| short-sync | 82.3 | 3.55 | 49.5 | 71.3 | 127 | 1 → 2 |
| four-retest, defaults | 58.7 | 3.23 | 60.4 | 52.6 | 79 | 2 → 2 |

The first experiment used `VPHONE_LONG_TB_FOLLOW=0` to stop following direct forward jumps while keeping upstream conditional exits. The second used the ordinary translation settings and `VPHONE_TLB_BARRIER_US=250` to shorten the wait before the synchronized fallback. The original mode 2 memory invalidation protocol stayed in use. Both experimental settings were process-local.

Both experiments outpaced the first control on mean update rate and trailed the second. The control spread was larger than the apparent benefit, and the JIT clears occurred at different points in each run. Neither change has a demonstrated advantage. These four boots produced 16 successful measured app appearances. All 34 recorded drags in the full CSV combined captured 28,035 calls, with no missed input targets.
