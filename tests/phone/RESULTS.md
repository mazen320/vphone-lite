# iOS on one Windows PC

[Direct Settings tap tests](TAPS.md) measure recognizable app content and verify a scroll. See also the [4 GiB guest and indirect call cache trials](MEMORY.md), including the Windows peak working set for each boot.

17 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB installed · RTX 3080 · driver 32.0.16.2124 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50

**For this processor, try the 96 MiB L3 group first.** Both scheduling comparisons favored it on median launch time and scrolling. One individual drag had a longer stall and one Notes appearance went undetected in the first comparison. Lite preselects this group only on the tested processor model after checking topology. The native experiments still need more evidence.

## CPU scheduling within a running phone

Each comparison used the compact official emulator and the same phone, with 8 guest CPUs and 8 GiB of guest memory. A zero in the order allowed normal scheduling on all 16 physical cores. A one confined QEMU to 8 physical cores sharing 96 MiB L3, including both SMT threads per core. The original mask was restored after each round. Both runs used the Kingston NVMe.

| Run and cache | Processor placement | Apps detected | Appearance, s | Window updates/s | Gap, ms | Worst gap, ms | CPU cores during drag |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [01101001, 4 GiB](results/baseline-rechecked.json) | All eligible | 12/12 | 4.405 | 61.93 | 199.7 | 220.8 | 4.22 |
| Same run | Larger L3 | 11/12 | 3.210 | 75.63 | 116.6 | 331.9 | 4.55 |
| [1001, 5 GiB](results/repeat-five.json) | All eligible | 4/4 | 4.010 | 72.25 | 174.1 | 201.6 | 4.53 |
| Same run | Larger L3 | 4/4 | 3.260 | 78.24 | 133.6 | 155.0 | 2.98 |

- The first comparison began after initial setup and 100 seconds of settling. Background CPU use changed substantially. Settings, Calendar and Notes appeared in medians of 4.54, 4.54 and 4.35 seconds respectively on all cores, compared with 3.33, 3.26 and 3.12 seconds on the larger L3. We recalculated the active intervals from the same recorded frame log to exclude an idle gap. The two modes contributed 43 and 44 intervals.
- The second comparison reversed the starting order after a separate boot and 180 seconds of settling. It covered Settings and Calendar, 22 intervals per mode. Median times were 5.25 and 4.01 seconds on all cores and 3.26 and 3.23 seconds on the larger L3. No translation cache clears were recorded. This smaller test avoided an intermittent Notes detection issue. The two runs have different app mixes and background activity. Compare **within** each pair.
- The observed differences across pairs were 8–22% more window updates per second and 19–27% less time to detect a launch. These ranges describe the two observations. They are neither confidence intervals nor predictions for another PC.

## Separate boots

These runs kept the larger L3 group from launch except for the four-core test. Stock uses the verified upstream binary with debug data removed. The [native build](../../native/README.md) can enable the branch and graphics experiments separately. Graphics combines the metadata cache and 512 retained pipelines. All used standard driver features.

| Engine, translation cache | Settings, s | Calendar, s | Notes, s | Detected | Window updates/s | Gap, ms | Cache clears before → after | Peak working set, MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Native, both changes, 4 GiB](results/both-local.json) | 3.42 | 3.32 | 3.74 | 9/9 | 84.16 | 201.9 | 0 → 1 | — |
| [Stock, 4 GiB](results/stock-local.json) | 2.90 | 3.29 | 4.06 | 7/9 | 81.83 | 88.6 | 0 → 0 | 16,189 |
| [Stock, 5 GiB](results/stock-five.json) | 2.95 | 2.90 | 2.85 | 7/9 | 93.65 | 96.0 | 0 → 0 | 16,322 |
| [Stock, four cores, 2 GiB](results/four-core.json) | 3.29 | 3.34 | 3.41 | 9/9 | 86.73 | 110.7 | 2 → 2 | 12,855 |
| [Native, branches, 5 GiB](results/cpu-five.json) | 2.99 | 2.89 | — | 6/6 | 91.74 | 109.7 | 0 → 0 | 15,474 |
| [Native, graphics, 5 GiB](results/graphics-five.json) | 3.23 | 3.22 | — | 6/6 | 95.10 | 79.9 | 0 → 0 | 15,539 |

The native combined test recorded a 663 ms stall. A full cache can cause work to repeat, but the counters cannot tie that particular stall to a clear. The 4 and 5 GiB stock tests had only one detected Notes appearance each. Private memory at the end of those tests was 9,314 and 10,335 MiB respectively. The 5 GiB trials used a fixed test size, occasionally just above the more conservative Automatic recommendation. Peak working set is the Windows process high-water mark, including shared pages.

The restricted run used four physical cores and eight threads on the 32 MiB L3 group, four guest CPUs and a 2 GiB translation cache. It took 59 seconds to report setup complete on restart, versus about 29–31 seconds in the first three unrestricted-capacity restarts. This simulates a CPU and cache limit. The same fast processor, RAM, GPU, SSD and driver remained in use. The 16 GB and 32 GB laptop targets still need physical tests.

The first graphics warm-up failed the motion check. A screenshot showed a Calendar notification permission prompt over Settings. We declined notifications and reran the harness in the same session after a five-second wait. That phone had already settled for 180 seconds and had an extra partial warm-up. Search and Siri optimization was still visible in Settings. We cannot isolate the effect of graphics caching from these differences.

## Does a faster SSD help?

All runs above used the Kingston NVMe. [StorageProbe.ps1](StorageProbe.ps1) used a 256 MiB temporary file per drive with Windows software buffering disabled. These are short, single-request read tests. They include drive caching and other host activity.

| Drive | Sequential MiB/s | 4 KiB median, µs | 4 KiB p95, µs |
| --- | ---: | ---: | ---: |
| Samsung 9100 PRO 4 TB, NVMe | 5,630.6 | 62.4 | 84.4 |
| Kingston SNV2S1000G, NVMe | 2,350.1 | 87.5 | 110.1 |
| WD WDS100T2B0A, SATA | 451.6 | 124.5 | 137.6 |

The fastest drive had insufficient reliable free space for another real phone. During the second CPU crossover, median accumulated guest read time per app launch was 0.06 ms on all cores and 1.00 ms on the larger cache group. Corresponding write times were 12.26 and 5.46 ms. The launches took seconds. Those guest counters cannot measure all host-side file activity, Windows paging or first-boot storage costs.

We then copied the shut-down phone from the Kingston to the WD, verified its logical contents with SHA-256, booted the copy first and the original second. Both used the stock engine, 5 GiB translation cache, 8 guest CPUs, the larger L3 group and the same two apps. Each reported six appearances and no cache clears. Boot time here means the first successful setup-status poll after restart.

| Drive | Boot, s | Appearance, s | CPU time per launch, s | Guest reads per launch, ms | Window updates/s | Gap, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [WD SATA](results/sata-five.json) | 22.8 | 3.00 | 7.88 | 0.054 | 94.64 | 114.8 |
| [Kingston NVMe](results/nvme-five.json) | 33.2 | 4.23 | 11.84 | 0.884 | 80.82 | 126.5 |

The faster drive in the synthetic test had a slower phone run. The emulator also spent about 50% more CPU time per launch during that run. The WD copy had just been verified, its image was fully allocated and the original used sparse storage. File caching, background work and fixed run order all affect this pair. One run each cannot establish a drive ranking. Moving a working phone to another SSD solely for smoother scrolling has little support here. Leave room for Windows paging and image growth.

## How to read the numbers

Follow the [benchmark instructions](README.md). Each separate-boot row uses a warm-up and three recorded rounds with 12 seconds of dragging in Settings per round. The initial native test used a 160-second settle after a short startup delay. The others used 180 seconds before the first warm-up attempt. The phone was reused, so caches, OS activity and temperatures could differ. These are individual boots, with no significance test. The native builds can also differ in compiler optimizations. Use matched source builds, an all-switches-off control and alternating boot orders before attributing gains to a patch.

- **Appearance** is the median time for the sampled display to differ by more than 30% after an app launch request. Apps are terminated before reopening. This is a visual heuristic. Successful requests sometimes failed to cross the threshold within 45 seconds. Missing readings count against detection and are excluded from medians. No measured termination reported an error.
- **Window updates** are the median of the active-drag mean rates reported by the renderer. We drop the first active interval to avoid charging the previous still screen to the drag. This excludes initial input latency. The gap column gives the median of each drag’s largest reported window gap. At this duration the interval-maximum p95 in the JSON is the largest of roughly 10–11 reports. Physical display frame times require separate instrumentation.
- **Input** advances one step per completed QMP request followed by a 12 ms wait. Median move counts in the two scheduling comparisons ranged from 899 to 914 per drag. Host CPU usage is QEMU process CPU seconds divided by wall time while dragging. More frames can require more CPU time.
- The JSON files contain aggregate counters and per-round timings. We recomputed the summaries from the recorded rows after adding per-app medians. The four-core and subsequent trials also reject QMP command errors. The original firmware, machine state, identifiers, raw logs and screenshots stay private.
