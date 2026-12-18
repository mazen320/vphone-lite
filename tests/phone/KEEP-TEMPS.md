# Keeping x64 registers live during iOS memory accesses

**Leave this change off.** The median time to recognizable content rose by 2.25% across six app comparisons. All three apps were quicker on the first boot in each pair, regardless of whether the change was enabled. There is no repeatable launch win here.

We compared two settings of the same developer executable. The [experiment](../tcg/README.md#live-registers-across-memory-accesses) lets the Windows x64 translator keep two additional registers live during scalar loads and stores. It saves any live values when a memory lookup requires a helper call. The [earlier comparison with upstream](WINDOWS.md) used different executables and memory budgets. Its percentage cannot be combined with this one.

## Four boots in order

The table shows median seconds from a Home Screen tap to recognizable content, with three measured launches per app after a separate calibration and warm-up. We terminated the app before each launch. All 36 launches reached content and all 36 first interactions were confirmed. The actions were scrolling Settings, opening Calendar Search and opening the Notes menu.

| Boot | Keep registers | Settings | Calendar | Notes | CPU seconds to content | Peak resident MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| nr1k | Off | 4.106 | 2.757 | 3.065 | 88.84 | 8,448 |
| nr2k | On | 4.337 | 2.908 | 3.208 | 99.78 | 8,521 |
| nr3k | On | 4.263 | 2.762 | 3.140 | 92.38 | 8,451 |
| nr4k | Off | 4.270 | 2.984 | 3.305 | 108.06 | 8,463 |

For each app divide the median with the switch on by the median with it off. The first pair had ratios of 1.0563, 1.0548 and 1.0467. In the reverse order they were 0.9984, 0.9256 and 0.9501. The median of all six was 1.0225. The second Settings difference was just 7 ms. The [screen matcher](tap.py) targets 75 ms between samples.

Summing `cpu_s` over the `change` and `content` phases in the [launch records](results/keep-temps-launches.csv) gives 196.91 CPU seconds with the switch off and 192.16 on. The direction reversed between pairs. The last boot had the slowest individual launches of Settings (5.385 s) and Notes (4.732 s). CPU seconds include overlapping work across multiple threads.

Each boot [cleared its translation cache](results/keep-temps-boots.csv) once between the first reading and the end of the launches. The counters cannot identify the exact launch affected. Host CPU usage just before the four starts was 8.0%, 11.1%, 5.0% and 5.4%. The idle interval between the Settings and Calendar drivers on nr2k was about 81 seconds, compared with a few seconds normally. The timing of background work can vary. These four boots provide only two boot pairs on one PC.

## Scrolling in Settings

After the launches we made two [12-second drags](../frames/keep-temps-drags.csv) per boot. One started at the top, the other after moving the list up by 40% of the display height. All 7,200 scheduled moves were sent. All four phones shut down normally. Each row covers 24 seconds of input. The two p99 values are per-drag measurements in boot order.

| Start | Keep registers | Gaps ≥50 ms | p99 (ms) | Worst gap (ms) | Longest lead (ms) | Longest tail (ms) |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| Top | Off | 23 | 52.45, 45.88 | 79.37 | 18.33 | 71.05 |
| Top | On | 26 | 66.94, 77.98 | 254.66 | 5.01 | 73.21 |
| Inset | Off | 0 | 33.69, 30.94 | 40.98 | 4.68 | 27.67 |
| Inset | On | 0 | 30.90, 31.70 | 34.99 | 11.91 | 12.03 |

The [individual gaps](../frames/keep-temps-gaps.csv) are complete intervals between Vulkan presentation calls. The lead from touch-down to the first call and the tail from the final call to release are separate. These timings do not establish how often a new picture reached the monitor.

During nr3k two successive gaps lasted 254.658 and 123.794 ms. Across that entire drag, QEMU recorded one virtual disk read and 11 writes, with a total of 0.690 ms in the block counters. These counters cannot identify every possible source of a stall, such as host paging. The two unusually long intervals occurred on only one boot and do not establish a causal link to the register change.

## Isolated CPU checks

The [focused register test](../tcg/keep_temps.py) matched 242 output words per setting and observed both live registers in the generated load and store paths. The general ARM64 checks passed at translation cache sizes of 1, 64 and 3,072 MiB. Each process checked 112 memory results, 192 relinks, 288 indirect calls and 676 condition and exception results.

We also timed five synthetic workloads with the phone stopped. The [samples](../tcg/keep-temps.csv) cover two separate process affinity masks. The first allowed only logical processors 6 and 7 (mask 192). Its timings varied widely. For example, the control dispatch medians ranged from roughly 39 to 71 ms. We repeated the test allowing the same 16 logical processors as the phone (mask 65535). On that group all five median differences were within 1.1%. We would not use either configuration to predict a launch gain.

| Workload | Two threads allowed, off / on (ms) | Sixteen threads allowed, off / on (ms) | Faster with change on the larger group |
| --- | ---: | ---: | ---: |
| Guards | 15.310 / 15.343 | 11.988 / 11.984 | 4/8 |
| Pointers | 26.133 / 24.150 | 18.141 / 18.084 | 4/8 |
| Dispatch | 39.368 / 67.033 | 24.992 / 24.722 | 6/8 |
| Polymorphic | 136.452 / 161.445 | 63.975 / 63.651 | 5/8 |
| Mixed | 72.704 / 74.895 | 33.820 / 33.571 | 5/8 |

The [benchmark](../tcg/bench.py) uses one emulated Cortex-A76. Start it from a below-normal priority terminal with the chosen affinity and the developer libraries available. Each comparison alternates process order, using eight pairs of runs and three warm samples per run. Take the median of the three samples and then the median of the eight runs. The benchmark's `upstream` label here means the control settings of the same patched executable.

```powershell
python -B tests/tcg/bench.py $candidate --profile keep-temps --cache 64 --rounds 8 --samples 3 --passes 32768
```

## Repeating the test

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · GeForce RTX 3080 · Kingston NVMe · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

Use a [Compact developer engine](../../native/README.md) with the [live register patch](../../native/keep-temps.patch), version 3 [renderer markers and the Vulkan layer](../frames/README.md). Run a dedicated phone with 4 GiB of guest memory, eight application CPUs plus SEP, Standard graphics, a 2 GiB translation cache and a fixed CPU placement. This PC used the 16 hardware threads sharing 96 MiB of L3 cache. We checked the same executable at every start. Its local SHA-256 was `2aaca36183d83aca93b5a153d567605df4e394c3b797c4bff74d25daf84c61e4`.

```powershell
$env:VPHONE_LITE_KEEP_TEMPS = '0'  # Use 1 for the two middle boots
$env:VPHONE_LONG_TB = '3'
$env:VPHONE_TB_ARENA = '1'
$env:VPHONE_TB_RECYCLE = '0'
$env:VPHONE_LITE_SIDE_EXITS = '3'
$env:VPHONE_LITE_LINKED_EXITS = '0'
$env:VPHONE_LITE_PAGE_PC = '0'
$env:VPHONE_LITE_LAZY_CODE = '0'
$env:VPHONE_LITE_STAGES = '3'
```

Wait for setup, confirm the phone and [verify icon and button locations](README.md#home-screen-tap-test). The first translation cache sample was scheduled for 88 seconds after process start and the wake check for 110 seconds. Run the following with a new output prefix for each boot. Use the corresponding checkout of upstream 0.5.50 in `$source`. Keep original files local.

```powershell
$p = 'nr1k'
python -B tests/phone/tap.py --vm $phone --checkout $source --app settings --icon .615 .699 --phases --order 000 --settle 0 --out "$p-settings.json"
python -B tests/phone/tap.py --vm $phone --checkout $source --app calendar --icon .385 .356 --button .770 .086 --phases --order 000 --settle 0 --out "$p-calendar.json"
python -B tests/phone/tap.py --vm $phone --checkout $source --app notes --icon .385 .470 --button .902 .087 --phases --order 000 --settle 0 --out "$p-notes.json"
foreach ($pos in 'top','inset') {
    python -B tests/phone/measure.py --vm $phone --checkout $source --apps 0 --order 0 --seconds 12 --clocked --frames --position $pos --jit --arena --settle 0 --out "$p-$pos.json"
}
```

To reproduce the ratios offline from the repository root, put the control first in each pair.

```powershell
python -B tests/phone/launches.py tests/phone/results/keep-temps-launches.csv --pair nr1k nr2k --pair nr4k nr3k
```
