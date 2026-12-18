# Can skipping program-counter writes speed up iOS?

**Keep both modes experimental.** The packed version reduced the median paired time to content by 2.04% on one PC. Most differences were close to the screen sampling interval. The inline version increased time by 2.05%. Neither solved the repeated pauses on returning to the top of Settings.

Across eight boots, all 120 measured launches reached app content. We confirmed 119 first interactions. The phone shut down normally after every boot. Each comparison used a developer engine with one setting changed. The [earlier 19.3% reduction against upstream](WINDOWS.md) used a different setup. These percentages cannot be added together.

## Packed fallback

The [b6c7ea1 developer engine](https://github.com/mazen320/vphone-lite/tree/b6c7ea1/native) used `VPHONE_LITE_PAGE_PC=0` or `packed`. It moves the unlinked fallback out of generated code. In this version `info jit` counts cached blocks that contain at least one packed exit.

| Boot | Mode | Settings | Calendar | Notes | First actions | CPU seconds | Bytes/block | Peak MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| pk1 | Off | 4.339 | 2.838 | 3.140 | 15/15 | 152.31 | 529 | 8,508 |
| pk2 | Packed | 4.189 | 2.836 | 3.137 | 15/15 | 152.86 | 538 | 8,440 |
| pk3 | Packed | 4.267 | 2.835 | 3.139 | 15/15 | 160.78 | 532 | 8,474 |
| pk4 | Off | 4.343 | 2.909 | 3.214 | 15/15 | 160.36 | 520 | 8,505 |

All 60 launches and first actions succeeded. The median ratio was **0.9796**. Settings reached recognizable content 150 ms sooner in pair one and 76 ms sooner in pair two. Calendar and Notes differed by only 2–3 ms in the first pair and 74–75 ms in the second. The [screen matcher](tap.py) targets a 75 ms sampling interval. Five of the six differences were within about one sample. Treat the apparent gain as preliminary.

Total CPU time to content was almost unchanged at 312.67 seconds off and 313.64 seconds on. At the last reading, 897,048 out of 3,368,376 cached blocks on pk2 and 930,971 out of 3,450,052 on pk3 contained packed exits. Both controls reported zero. These are counts of generated blocks, independent of how frequently they ran. The buffer averaged more bytes per block in both modified boots despite the [smaller synthetic results](../tcg/ENTRY.md#packed-exits). Each boot cleared the cache once between the first and second readings.

| Position | Mode | Gaps ≥50 ms | Median p99 | Worst gap | Longest lead | Longest tail |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Top | Off | 51 | 61.02 ms | 120.28 ms | 182.55 ms | 59.63 ms |
| Top | Packed | 52 | 72.90 ms | 97.47 ms | 179.02 ms | 73.96 ms |
| Inset | Off | 0 | 32.97 ms | 45.36 ms | 18.37 ms | 20.84 ms |
| Inset | Packed | 0 | 33.24 ms | 49.69 ms | 5.98 ms | 33.28 ms |

No move targets were skipped. The worst complete gap at the top fell, while the count of long intervals and the median p99 increased. Both settings showed long waits for the first presentation. Farther down the list, neither setting produced a complete interval of 50 ms or more.

[Launch phases](results/packed-launches.csv) · [Cache readings](results/packed-boots.csv) · [Drags](../frames/packed-drags.csv)

```powershell
python -B tests/phone/launches.py tests/phone/results/packed-launches.csv --pair pk1 pk2 --pair pk4 pk3
```

## Inline fallback

When a jump has no link, the first implementation computes the full address in the translated block itself. The [4d34abb developer engine](https://github.com/mazen320/vphone-lite/tree/4d34abb/native) used `VPHONE_LITE_PAGE_PC=0` or `1`.

| Boot | Mode | Settings | Calendar | Notes | First actions | CPU seconds | Bytes/block | Peak MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| pc1 | Off | 4.385 | 2.839 | 3.442 | 15/15 | 158.92 | 522 | 8,367 |
| pc2 | Inline | 4.579 | 2.909 | 3.217 | 15/15 | 174.45 | 540 | 8,453 |
| pc3 | Inline | 4.419 | 2.839 | 3.211 | 14/15 | 165.73 | 542 | 8,468 |
| pc4 | Off | 4.339 | 2.836 | 3.140 | 15/15 | 154.34 | 520 | 8,499 |

All 60 launches reached content. The median ratio was **1.0205**. Five of six candidate medians were slower. The first measured Notes menu on pc3 went unconfirmed. The next four were confirmed. The observation cannot distinguish a missed input from a missed visual match. The translation cache cleared once between the first and second readings on each boot.

| Position | Mode | Gaps ≥50 ms | Median p99 | Worst gap | Longest lead | Longest tail |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Top | Off | 48 | 64.84 ms | 110.00 ms | 70.55 ms | 59.98 ms |
| Top | Inline | 50 | 75.12 ms | 119.34 ms | 173.38 ms | 62.18 ms |
| Inset | Off | 2 | 32.80 ms | 56.49 ms | 14.56 ms | 10.41 ms |
| Inset | Inline | 0 | 33.58 ms | 42.85 ms | 7.23 ms | 20.07 ms |

No move targets were skipped. Two fewer inset gaps coincided with two extra top gaps. The 173 ms lead on pc3 occurred before the first complete call started.

[Launch phases](results/page-launches.csv) · [Cache readings](results/page-boots.csv) · [Drags](../frames/page-drags.csv)

```powershell
python -B tests/phone/launches.py tests/phone/results/page-launches.csv --pair pc1 pc2 --pair pc4 pc3
```

## Where the pauses occurred

Across all 16 drags from the top, 170 of 203 long intervals crossed a scheduled change in direction. The [interval measurements](presents.py) put 15.08 seconds of these intervals between presentation calls and just 0.040 seconds inside them. The same number of drags farther down the list produced only two long intervals. This pattern points to work or waiting before the next call. The timings alone cannot distinguish CPU execution, guest scheduling or graphics work earlier in the pipeline. The [matched swipe tests](../frames/RETURN.md) narrow down when to profile.

## Method

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · NVMe SSD · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

We tested two [ways of skipping program-counter writes](../tcg/ENTRY.md) on linked, same-page ARM64 jumps. Each four-boot series used **one developer executable**, with the feature off, on, on, then off. Pair the second boot with the first and the third with the fourth. Compare settings only within their own series. These controls use the compact developer build. See the [separate upstream comparison](WINDOWS.md) for published Windows packages.

- Each boot used the same local phone, eight application CPUs plus SEP, 4 GiB guest RAM, 2 GiB translation cache, 256-byte records, Standard graphics and 16 host threads sharing 96 MiB of L3. We kept three forward exits. Experimental linked retries, branch counters, folded polls and the sampling profiler stayed off. We checked the executable digest, CPU placement and monitor settings on each boot.
- We allowed two minutes from emulator start, then tested Settings, Calendar and Notes in that order. Each had a calibration and an unscored warm-up. Five measured rounds per app started at the Home Screen after terminating the app. The tables give median seconds from a tap to recognizable content. We separately checked scrolling Settings, opening Calendar Search or showing the Notes menu. The CPU column sums process CPU seconds from tap to content across the 15 trials, including background work. It excludes the next action.
- For each app and boot pair we divided the candidate median by the control median. A ratio below one means less elapsed time. We report the median of the six ratios. There are only two independent boot pairs in each series. CPU activity and cache history varied between boots. Small differences can reflect background work.
- We then dragged the Settings list twice from the top and twice farther down. Each 12-second drag scheduled 900 moves with a direction change every 500 ms. Each setting therefore has 48 seconds per position. We measured complete start-to-start intervals between successful Vulkan presentation calls. We report the median of the four p99s and the largest complete interval. The leading and trailing portions of the timing window are separate. The counts cannot establish the number of distinct images shown.
- The final cache estimate divides used translation-buffer bytes by the block count at the last check. It includes alignment and other buffer costs. A different mix of blocks can change the estimate. Peak working set is the resident emulator process peak through the last measurement. The PC had 64 GB. Neither measure establishes reliability on 16 GB.

To repeat the experiment, use the monitored [Home Screen test](README.md#home-screen-tap-test) with `--phases --order 00000 --settle 0` after the initial two-minute wait. Use [the Vulkan timing layer](../frames/README.md) throughout. Keep the same CPU placement. For each position, run `measure.py` with `--frames --clocked --seconds 12 --apps 0 --order 00 --position top --jit --settle 0`, then replace `top` with `inset`. Supply the dedicated phone, upstream checkout and a new local output file to each invocation. In these tests the launcher kept the entire process in the larger cache group. The `original` scheduling label means the runner left that placement alone.
