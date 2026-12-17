# Can iOS give Windows back unused translation memory?

**Returning unused code pages reduced the emulator’s average working set by 509 MiB across two matched pairs of short iOS sessions. The reduction in peak working set averaged 216 MiB.** The [allocator](../tcg/CODE.md) is available in developer builds. The public preview keeps the original engine.

17–18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50

## First 305 seconds of recording

Two pairs of boots used the same local x64 emulator. The control committed the full code cache at startup. The test mode committed it in regions and returned unused regions on a full clear. Both modes reserved 2,048 MiB and kept the same code capacity.

| Boot | Mode | Mean code commit | Mean process private | Mean working set | Peak working set |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | On demand and trim | 1,349 | 4,176 | 6,924 | 8,136 |
| 2 | Control | 2,048 | 4,837 | 7,378 | 8,307 |
| 3 | Control | 2,048 | 4,907 | 7,469 | 8,383 |
| 4 | On demand and trim | 1,330 | 4,118 | 6,906 | 8,121 |

Values in MiB. The [reduced samples](results/reclaim-memory.csv) use relative times from the start of each recording. We integrated between samples about five seconds apart and divided by the elapsed recording time. Peaks use Windows counters since process start through the final sample. They may be higher later. The [paired report](results/reclaim-memory.json) lists exact differences. Private memory includes code commitment. The working set measures physical memory resident for the process, including shared pages. The columns cannot be added together.

The mean working set fell by 454 MiB in the first pair and 563 MiB in the second. Across both pairs that’s a 6.9% reduction. The mean private commitment fell by 725 MiB (14.9%). Peak private commitment fell by 388 MiB on average. The largest observed code drops in the two test boots were 1,621 and 1,735 MiB. Memory started growing again after each clear. Neither the size of a single drop nor the mean saving describes the peak requirement.

## Did the phone still work?

All five boots using this binary completed their app and scrolling tests and shut down normally. The four matched boots detected all 16 measured app appearances with no reported termination errors. Each boot had a separate warm-up. The launch action here was an app launch request. The test records the first large screen change, which can be an animation or placeholder. Use [icon taps and recognizable content](PHASES.md) to check actual readiness.

| App | Control median | On demand and trim median | Median paired ratio |
| --- | ---: | ---: | ---: |
| Settings | 3.160 s | 2.945 s | 0.938 |
| Calendar | 3.050 s | 2.995 s | 0.995 |

The first two columns pool four attempts per mode. The ratio uses per-boot medians. Across four app and boot pairs the median ratio was 0.967, a 3.3% shorter time to a screen change. One Calendar attempt in the test mode took 4.80 s to settle despite changing at 2.79 s. The small sample and different background activity do not support a launch speed claim.

Each mode had four 12-second drags at each position. All 14,400 scheduled moves were sent. Across the matched boots, neither mode recorded a cache clear between the start and end checks of any measured series.

| Starting position | Control gaps ≥50 ms | Test gaps ≥50 ms | Control mean p95 | Test mean p95 |
| --- | ---: | ---: | ---: | ---: |
| [Away from top](results/reclaim-inset.json) | 1 | 2 | 25.1 ms | 24.6 ms |
| [Top](results/reclaim-top.json) | 49 | 50 | 17.1 ms | 17.4 ms |

These are intervals between host Vulkan presentation calls. The p95 columns average the per-drag percentiles. The change did not reduce long gaps. See [the timing study](../frames/FLOW.md) for the earlier work that can delay a display request.

## Test order and exceptions

- We first tried committing code on demand without releasing it on the earlier build in `c124a93`. The first sample was 284.375 MiB. Within 70 seconds the full usable 2,047.719 MiB was committed, and it stayed there through the 220-second recording. This separate pilot motivated the full-clear experiment.
- The subsequent local executable used the patches in `b000efa`, SHA-256 `d1551e026f8475603265bbfd1ac6af8432fd34a6ecc5849e6cc8ad4993694b8e`. Run order was `trim1`, `base1`, `base2`, `base3`, `trim2`. Pair `trim1` with `base2` and `base3` with `trim2`. Both controls and candidates ran the same binary. This isolates the allocation switch inside the test build. An upstream comparison requires a separate matched test.
- The `base1` recorder first checked the phone before its service was listening. The retry began about 28 seconds into the boot. We repeated the control so we could compare recordings from startup. The late run remains in the [per-launch](results/reclaim-launch.csv) and [per-drag](results/reclaim-drags.csv) tables. During its last two drags the sender skipped 11 scheduled moves and counted 56 long intervals. The next preflight observed 100% CPU and delayed starting another phone. We cannot establish the precise load during the gestures. We selected the replacement protocol before running the remaining three boots.
- The first service checks for the four matched recordings occurred roughly two to three seconds after emulator launch. The recorder then verified the process and both ports. Sample zero is the first completed check. Timing is approximate and the recorded windows include varying amounts of guest work. The setup status check reported ready at 41.2, 39.2, 40.7 and 57.9 seconds in matched order. It polls and does not time the first usable frame. The omitted control reported ready at 54.1 seconds.
- The host had 64 GB. System page-read counters were unavailable, so the data cannot establish an improvement in paging. The application tests ran after a settling period. The timing of a full clear can affect results. We did not isolate its stall cost. Keep the same startup memory budget until longer runs on physical 16 GB PCs confirm safe operation.

## Reproduction

Use the [native test instructions](../tcg/CODE.md) and [Vulkan timing setup](../frames/STAGES.md). In a fresh shell set `VPHONE_LITE_LAZY_CODE` to `0` for the control or `trim` for the experiment. Keep Compact, fixed TLB lookup off, Standard graphics, 860 × 1864 at 60 Hz, 4 GiB guest RAM, eight application CPUs plus SEP, and a 2 GiB code cache. Start under normal Windows scheduling. Use `pressure.py --code-mib 2048 --seconds 305` with the correct phone folder and a new CSV every time. Start it as soon as the phone services are listening. After migration and setup status are ready, run both [gesture series](README.md) in order.

```powershell
$common = @('--checkout', '.build/memory/source', '--vm', 'F:\TestPhone', '--order', '11', '--seconds', '12', '--leg-ms', '500', '--clocked', '--frames', '--stages', '--jit', '--arena')
python -B tests/phone/measure.py @common --apps 2 --position inset --settle 130 --warmup --out .build/trim1-inset.json
python -B tests/phone/measure.py @common --apps 0 --position top --settle 0 --out .build/trim1-top.json
```

Use fresh filenames for the next boot. Shut down normally after the last drag each time. From the folder with the private recordings, use the following pair order, adjusting the path to the tools.

```powershell
python -B tests/phone/memory_report.py --pair base2-memory.csv trim1-memory.csv --pair base3-memory.csv trim2-memory.csv
python -B tests/phone/compare.py --placement 1 --pair base2-inset.json trim1-inset.json --pair base3-inset.json trim2-inset.json
python -B tests/phone/compare.py --placement 1 --pair base2-top.json trim1-top.json --pair base3-top.json trim2-top.json
```
