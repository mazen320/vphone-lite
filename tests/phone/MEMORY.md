# iOS with less memory

17 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · driver 32.0.16.2124 · 144 Hz desktop · Kingston NVMe · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50

**Try the 4 GiB profile if Windows is short of memory.** In one boot per configuration with the same upstream emulator, the peak resident working set through the end of testing was 15,379 MiB with an 8 GiB phone and 4 GiB code cache, and 8,498 MiB with a 4 GiB phone and 2 GiB cache. Both settings changed. Background load varied too. This is evidence that the small profile can complete a short test, with no guarantee of a particular saving. If apps reload or scrolling becomes less smooth, use the explicit 8 GiB phone with a 2 GiB cache when Windows has enough free memory. Automatic can select the smaller phone again on a 16 GB PC.

## Exploratory boots

| Run | Engine | Guest / code cache, GiB | Ready, s | Peak resident, MiB | Median appearance, s | Window updates/s | p95, ms | Gaps ≥50 ms | Clears |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| four-mid | Upstream | 8 / 4 | 128.8 | 15,379 | 4.240 | 36.77 | 91.4 | 145 | 0 → 0 |
| records-small | Compact | 8 / 4 | 113.3 | 14,779 | 6.495 | 44.01 | 74.5 | 109 | 0 → 0 |
| lite-four-guest | Compact | 4 / 2 | 125.9 | 8,265 | 4.490 | 41.05 | 89.1 | 135 | 2 → 2 |
| stock-four-guest | Upstream | 4 / 2 | 80.2 | 8,498 | 4.745 | 42.64 | 87.3 | 123 | 1 → 2 |

The two 8 GiB trials shared the host with other work. During the Compact trial Windows had less than 1 GiB of commit headroom at one point and expanded the page file. Avoid drawing a speed conclusion from those runs. The [isolated allocation test](../tcg/README.md#translation-record-memory) holds the block count constant and measures a 16 MiB saving for 262,155 blocks. The test measures one allocation within QEMU.

| Run | Settings appearances, s | Calendar appearances, s |
| --- | --- | --- |
| four-mid | 4.47, 3.97 | 4.23, 4.25 |
| records-small | 5.59, 8.19 | 7.34, 5.65 |
| lite-four-guest | 5.15, 4.03 | 4.95, 3.78 |
| stock-four-guest | 4.99, 5.36 | 4.50, 4.04 |

## Does the indirect call cache help iOS?

We used the same [native build](../../native/README.md) for the next four boots. The 4 GiB phone, 2 GiB code cache and Compact translation records stayed the same. Only the experimental per-CPU lookup cache changed. We ran the first pair with the cache enabled then disabled. The second pair reversed that order.

| Run | Call cache | Ready, s | Peak resident, MiB | Median appearance, s | Window updates/s | p95, ms | Gaps ≥50 ms | Clears |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [dispatch-on](results/dispatch-on.json) | On | 90.7 | 8,189 | 3.820 | 43.45 | 84.7 | 132 | 1 → 2 |
| [dispatch-off](results/dispatch-off.json) | Off | 63.8 | 8,246 | 5.120 | 38.50 | 93.6 | 139 | 2 → 2 |
| [dispatch-off2](results/dispatch-off2.json) | Off | 90.7 | 8,297 | 4.350 | 43.73 | 83.3 | 126 | 1 → 2 |
| [dispatch-on2](results/dispatch-on2.json) | On | 64.5 | 8,216 | 3.540 | 46.05 | 82.0 | 128 | 1 → 2 |

**The cache merits more launch tests. It did little for long gaps.** The median of the four paired app time ratios was 0.8384, or 16.2% less time with the cache on. The first boot pair's median ratio was 0.7759 and the second's was 0.8384. Settings and Calendar both favored the cache in each pair. We detected all 16 measured launches. The comparison holds the native binary constant. Measuring the [30% launch target](../../ROADMAP.md) requires a separate upstream control and tests of recognizable app content on more devices.

| App | Pooled median off, s | Pooled median on, s | Median of paired time ratios |
| --- | ---: | ---: | ---: |
| Settings | 4.435 | 3.915 | 0.8493 |
| Calendar | 4.655 | 3.540 | 0.7649 |

The two control boots alone differed by 15% in combined median time. Background load, previous guest activity and translation cache clears could influence these short runs. Two boot pairs with two measured launches per app per boot are insufficient to isolate causality. Leave the call cache off by default pending repeated trials and concurrent code invalidation tests.

| Four drags per setting, 48 s total each | Cache off | Cache on |
| --- | ---: | ---: |
| Vulkan presentation calls | 1,935 | 2,107 |
| Mean p95 interval, ms | 88.44 | 83.34 |
| Mean p99 interval, ms | 103.43 | 100.29 |
| Gaps ≥50 ms | 265 | 260 |
| Gaps per minute of active dragging | 331.25 | 325.00 |
| Maximum first partial interval, ms | 55.64 | 28.81 |
| Maximum last partial interval, ms | 46.02 | 33.47 |
| Skipped moves out of 3,600 | 0 | 0 |

One pair had seven fewer long gaps with the cache. The other had two more. Of the 42.23 s inside all 525 long intervals across both arms, just 0.17 s elapsed within the presentation API. Most of each gap had already elapsed before the next call began. This directs profiling toward guest updates, translation, graphics submission and waiting for resources. The timings alone cannot determine which stage caused a gap.

[Recalculate the paired results](README.md#compare-separate-boots) from the linked numerical reports with Python. We checked that these reduced files produce exactly the same comparison as the original local reports. Across all eight boots in this report, we detected 32 measured launches, counted 7,891 presentation calls and missed none of the 14,400 input targets.

## How to repeat the measurements

1. Use a dedicated test phone with setup and data migration complete. Follow [the layer setup](../frames/README.md) and [phone test instructions](README.md). In these trials, the emulated phone and renderer ran on four physical cores with both SMT threads enabled in the 32 MiB L3 group. The process affinity mask was `0x00ff0000` on this particular PC. Choose the equivalent topology on your host. Verify four guest CPUs plus the SEP, Standard graphics, no extra ARM branch or shader switches, and the desired memory and translation capacity.
2. Time from emulator process start until the phone service reports setup and migration complete. This includes polling delay. The host remained in use and the guest kept its caches across reboots. For each separate boot, after readiness run the command below with a new filename. The harness leaves the inherited CPU allocation alone for order `00`. The initial `four-mid` run omitted `--arena`.
3. After the second measured round record the Windows process peak working set in MiB through that point, including shared resident pages. Shut down normally. Never boot two copies of the same phone together. A smaller working set alone cannot establish steady-state memory pressure, app retention or compatibility with a 16 GB PC.

```powershell
python -B tests/phone/measure.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --out .build/run.json --order 00 --settle 130 --apps 2 --warmup --seconds 12 --clocked --position inset --frames --jit --arena
```

Each boot included a separate warm-up followed by two measured rounds. Each round terminated and relaunched Settings and Calendar, reset the list, then ran a 12-second drag with reversals every half second. Appearance time uses the upstream screen-change proxy, from the launch request to a change in over 30% of sampled pixels. The displayed per-boot median combines the four measured times. JIT clears are cumulative counts after settling before warm-up and after the last round. Their difference cannot identify which gesture or launch overlapped a clear.

Window updates/s average the two renderer rates. The frame interval statistic averages the two nearest-rank p95 values. Counts include all intervals of at least 50 ms between successive Vulkan presentation calls during each drag. They exclude the partial intervals at press and release, reported separately in the [per-drag CSV](../frames/memory.csv). Physical display timing needs separate measurement.

### SHA-256 of the tested QEMU executables

- Upstream with debugging information stripped locally, `fac086ffb0f52e9773354997114ddb8c929d13ee5f571ffbbbc260b210d5cf31`
- Compact records, `2adb26fb832bcfef18b98261bfae23b2d81a6a99bc393c07ead3393c01aa780e`
- Compact with the call cache selectable, `cddd8b4ee21db38871a680a0a7bbdd7105e73dae85f72c83df4c80abcda1d5af`

The [public launcher](../../README.md) runs the first engine. The experimental executable is built locally. Source and build instructions are public. Local compiler paths and tool versions can change its digest.
