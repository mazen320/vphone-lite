# Linking conditional branches directly between translated blocks

**Apps reached recognizable content 7.0% sooner at the median across six comparisons.** All three apps improved in both boot orders. The first pair showed a 12.0% reduction and the second 3.0%. The host was busier and more variable in the first pair. Top-of-list pauses persisted, with one gap of 262 ms on the new path. Keep the change experimental.

We changed one switch in the same developer engine on one PC. Both configurations already used [packed same-page exits](PAGE-PC.md). Normally a taken conditional branch inside a translated block jumps to a second jump. The [direct link](../tcg/README.md#direct-conditional-exits) lets eligible branches go straight to the next block after linking. An unlinked or invalidated branch still uses the fallback. Control and candidate keep the same interrupt and fault checks.

The [release comparison with upstream](WINDOWS.md) used different executables, an 8 GiB translation cache and different CPU placements. Its 19.3% result cannot be added to this one. Direct conditional links currently require a code address span of 2 GiB or less. The public Preview 6 build does not include this change.

## App relaunches

Each row gives median seconds from a Home Screen icon press to recognizable content for three launches per app, with a separate calibration and warm-up. We terminated the app before every launch. All 36 attempts reached content and confirmed the first action. The tests scrolled Settings, opened Calendar Search and opened the Notes menu. Peak resident memory includes startup.

| Boot | Direct | Settings | Calendar | Notes | CPU seconds through content | Peak resident MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| nr1j | Off | 5.255 | 3.135 | 3.360 | 108.98 | 8,479 |
| nr2j | On | 4.415 | 2.758 | 3.062 | 97.30 | 8,456 |
| nr3j | On | 4.040 | 2.683 | 3.061 | 91.48 | 8,391 |
| nr4j | Off | 4.256 | 2.759 | 3.155 | 99.06 | 8,401 |

Divide the median with the change enabled by the control median within each app and boot pair. The six ratios were 0.8402, 0.8797, 0.9113, 0.9492, 0.9725 and 0.9702. Their median was **0.9303**. In the quieter second pair, Calendar improved by 76 ms and Notes by 94 ms. The [screen matcher](tap.py) targets one measurement every 75 ms. The paired medians for the first action also improved in all six cases.

Total emulator CPU time to content fell by 9.3%, from 208.05 to 188.78 CPU seconds. Sum `cpu_s` for `change` and `content` in the [launch records](results/direct-exits-launches.csv) to reproduce it. In the second pair the total CPU saving came from Settings. Calendar and Notes both used slightly more CPU time with the change enabled.

The [translation cache readings](results/direct-exits-boots.csv) show one clear between the first check and the end of the launches on each boot, with no additional clear through the scrolling tests. At the final check the two modified boots had 922,037 and 944,306 direct branch sites in 626,075 and 616,918 cached blocks respectively. Both controls reported zero. These are counts of generated sites. We did not count how often each branch ran.

## How comparable were the boots?

We started sampling [system load and memory](results/direct-exits-host.csv) during Calendar on the first boot after seeing slower launches than in the [previous experiment](KEEP-TEMPS.md). The first Settings test has no samples. The first Calendar test has only three near the end. We kept all launches.

The samples are about five seconds apart. The busy percentage uses the changes in Windows system idle, user and kernel times. It includes QEMU and the test harness. Memory columns use Windows performance information. The table covers the script interval including preparation and warm-up. It omits the first six seconds and final second at the edges to avoid counting a reading spanning two tests.

- The first pair's Notes tests had median total CPU activity of 28.31% off and 16.70% on. In the second pair all six app tests had medians between 13.23% and 15.93%.
- The lowest recorded commit headroom was 3,503 MiB during Settings on nr2j. Free physical memory was still at least 16,956 MiB in that test. This 64 GB PC does not validate operation on physical 16 GB hardware.
- The same change winning in both orders supports more testing. With two pairs and varying load, the exact size of the benefit is uncertain. The [subsequent comparison with upstream](HEAD-TO-HEAD.md) used a matched 2 GiB cache and the same guest RAM.

## Scrolling in Settings

We sent all 7,200 scheduled moves across eight [12-second drags](../frames/direct-exits-drags.csv). Each table row covers two drags in boot order. The inset gesture began after moving the list up by 40% of the display height.

| Start | Direct | Gaps ≥50 ms | p99 by drag (ms) | Worst gap (ms) | Longest lead (ms) | Longest tail (ms) |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| Top | Off | 23 | 79.133, 46.501 | 156.715 | 26.696 | 64.247 |
| Top | On | 27 | 42.595, 69.673 | 261.836 | 28.117 | 51.537 |
| Inset | Off | 2 | 35.492, 33.226 | 57.849 | 9.759 | 11.147 |
| Inset | On | 0 | 33.256, 28.133 | 41.308 | 4.072 | 5.870 |

The [individual gaps](../frames/direct-exits-gaps.csv) count complete intervals between host Vulkan presentation calls. We report the wait until the first call and the time from the last call until release separately. These measurements do not establish physical display latency or the number of distinct images presented. The two long pauses on nr3j at 5.08 and 10.53 seconds lasted 135.690 and 261.836 ms. The experiment cannot identify their cause. All four boots shut down normally.

## Isolated branch costs

On this PC, the [ARM64 workload](../tcg/entry.py) showed both large gains and large regressions. We ran two series of six pairs, the first while a separate test phone was idle between measurements and the second with that phone shut down. A 64 MiB translation cache was used. Each pair alternated which configuration ran first. Only the direct conditional link switch changed. In both series the benchmark process could use the same 16 logical processors as the phone.

The table gives the median percentage change in elapsed time across 12 pairs per row from the [individual runs](../tcg/direct-branches.csv). Negative values mean less time with direct linking. The last column is the change in generated code buffer usage after both selectors ran.

| Guards | Pattern | Selector 0 | Selector 1 | Buffer usage |
| ---: | --- | ---: | ---: | ---: |
| 32 | Fixed | −23.72% | +0.18% | −4.19% |
| 256 | Fixed | −21.10% | −0.46% | −6.15% |
| 2,048 | Fixed | −33.39% | +19.53% | −6.46% |
| 32 | Alternating | −1.67% | −1.12% | −3.41% |
| 256 | Alternating | +63.88% | +63.36% | −5.12% |
| 2,048 | Alternating | −4.18% | −4.12% | −5.44% |

For a fixed pattern, selector 0 takes every eligible branch and selector 1 falls through. For the alternating pattern, each selector starts with half taken and half not taken, with every branch reversing direction on the following pass. Every fixed taken case improved in all 12 pairs. The 256-guard alternating case took longer for both selectors in all 12 pairs. These loops are sensitive to changes in generated code layout. Their gains or losses do not predict app launch times.

In [separate correctness checks](../tcg/README.md#direct-conditional-exits) the test verified 900 output words and relinking of five exit slots across rewritten code for each of four configurations. The interrupt test checked the program counter against a guest register at 64 stops and confirmed all 36 eligible blocks had direct exits. The standard memory, relinking, indirect call and condition and exception checks passed with 1, 64 and 3,072 MiB caches.

## Repeating the test

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · GeForce RTX 3080 · Kingston NVMe · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

Use a [Compact developer engine](../../native/README.md) with the [conditional link patch](../../native/direct-exits.patch), version 3 [renderer markers and the Vulkan layer](../frames/README.md). Run a dedicated phone with 4 GiB of guest memory, eight application CPUs plus SEP, Standard graphics, a 2 GiB translation cache and a fixed CPU placement. This PC used the 16 hardware threads sharing 96 MiB of L3 cache. We checked the same executable at every start. Its local SHA-256 was `9f0cd4320fdbdcb64cddbdd5886355305543cab5615e5c9cb5211dc82968ce8c`.

```powershell
$env:VPHONE_LITE_DIRECT_EXITS = '0'  # Use 1 for the two middle boots
$env:VPHONE_LITE_KEEP_TEMPS = '0'
$env:VPHONE_LONG_TB = '3'
$env:VPHONE_TB_ARENA = '1'
$env:VPHONE_TB_RECYCLE = '0'
$env:VPHONE_LITE_SIDE_EXITS = '3'
$env:VPHONE_LITE_LINKED_EXITS = '0'
$env:VPHONE_LITE_PAGE_PC = 'packed'
$env:VPHONE_LITE_LAZY_CODE = '0'
$env:VPHONE_LITE_STAGES = '3'
```

Wait for setup, confirm the phone and [verify icon and button locations](README.md#home-screen-tap-test). The first translation cache sample was scheduled for 88 seconds after process start and the wake check for 110 seconds. Run the following with a new output prefix for each boot. Use the corresponding checkout of upstream 0.5.50 in `$source`. Keep original files local.

```powershell
$p = 'nr1j'
python -B tests/phone/tap.py --vm $phone --checkout $source --app settings --icon .615 .699 --phases --order 000 --settle 0 --out "$p-settings.json"
python -B tests/phone/tap.py --vm $phone --checkout $source --app calendar --icon .385 .356 --button .770 .086 --phases --order 000 --settle 0 --out "$p-calendar.json"
python -B tests/phone/tap.py --vm $phone --checkout $source --app notes --icon .385 .470 --button .902 .087 --phases --order 000 --settle 0 --out "$p-notes.json"
foreach ($pos in 'top','inset') {
    python -B tests/phone/measure.py --vm $phone --checkout $source --apps 0 --order 0 --seconds 12 --clocked --frames --position $pos --jit --arena --settle 0 --out "$p-$pos.json"
}
```

To reproduce the ratios offline from the repository root, put the control first in each pair.

```powershell
python -B tests/phone/launches.py tests/phone/results/direct-exits-launches.csv --pair nr1j nr2j --pair nr4j nr3j
```
