# How close is the smaller iOS phone to a 30% launch time reduction?

**The Lite developer build reached app content in 17.6% less time at the median than upstream 0.5.50.** It won all six app comparisons on one PC. None reached 30%. All 60 relaunches showed the expected content and responded to the first action.

Scrolling farther down Settings improved substantially. The top of the list still paused repeatedly. This is a developer result on a 64 GB desktop. It does not establish performance on a typical 16 GB PC, in a game or in the downloadable preview.

## Relaunches from the Home Screen

Each cell gives the median seconds from icon press to recognizable app content across five relaunches. We terminated the app before each attempt, after separate calibration and warm-up runs. The last two columns cover the sum of emulator CPU seconds to content for all 15 launches on that boot and the peak resident memory through the scrolling tests.

| Boot | Runtime | Settings | Calendar | Notes | CPU seconds | Peak MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| hn1 | Upstream | 4.338 | 3.511 | 3.738 | 225.38 | 8,659 |
| hn2 | Lite | 4.037 | 2.620 | 2.983 | 142.78 | 8,402 |
| hn3 | Lite | 4.263 | 2.856 | 3.083 | 160.55 | 8,459 |
| hn4 | Upstream | 5.855 | 3.361 | 3.596 | 241.53 | 8,690 |

For each app, divide the Lite median by the upstream median in the same pair. A 30% time reduction requires a ratio of 0.70 or lower. The median of the six ratios was **0.8239**. The [launch data](results/head-to-head-launches.csv) include every attempt.

| Time saved | Settings | Calendar | Notes | Median |
| --- | ---: | ---: | ---: | ---: |
| Upstream first, hn1 and hn2 | 6.9% | 25.4% | 20.2% | 20.2% |
| Lite first, hn3 and hn4 | 27.2% | 15.0% | 14.3% | 15.0% |

We also checked whether Settings scrolled, Calendar opened Search and Notes opened its menu. Using the same comparison on time from icon press to the first confirmed interaction, the median reduction was 16.9%. The slowest individual launch to content was 7.347 s on upstream and 5.937 s on Lite.

**Where did the time go?** Across 30 relaunches per configuration, emulator CPU time to content fell 35.0%, from 466.91 to 303.33 CPU seconds. Sum `cpu_s` for the `change` and `content` rows to reproduce it. Several threads can run at once. Total elapsed time from the taps to the first major screen change fell from 33.14 to 30.13 seconds. Most of the elapsed time saving came *after* that first change, with 92.76 seconds falling to 71.13 across all launches. These two phase totals use `elapsed_s` and include probe overhead.

## Scrolling in Settings

Each boot had one 12-second drag from the top followed by one starting farther down the list. The second test moved the list up by 40% of the screen height first. All 7,200 scheduled moves were sent. Each row combines two drags, one per boot for that configuration. See the [drag summaries](../frames/head-to-head-drags.csv) and [individual intervals of 50 ms or more](../frames/head-to-head-gaps.csv).

| Start | Runtime | Gaps ≥50 ms | p99 by drag, ms | Worst gap, ms | Longest lead, ms | Longest tail, ms |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| Top | Upstream | 24 | 84.656, 54.022 | 108.703 | 26.836 | 68.004 |
| Top | Lite | 24 | 55.014, 46.274 | 79.994 | 12.426 | 56.740 |
| Farther down | Upstream | 61 | 65.725, 78.527 | 90.191 | 8.778 | 67.845 |
| Farther down | Lite | 4 | 41.404, 33.255 | 84.424 | 5.548 | 21.809 |

- **At the top**, the total duration of long gaps fell 23.1%, from 2.084 to 1.601 seconds. Their frequency was unchanged. On Lite, 22 of the 24 crossed a scheduled reversal. The longest call to present took 0.516 ms in those two drags. The next investigation should focus on the work between calls around a [return to the top](../frames/EXECUTION.md).
- **Farther down**, long gaps fell from 20 to 4 in the first pair and 41 to 0 in the second. Lite still had one 84.424 ms gap in the first pair, longer than the corresponding upstream worst of 75.083 ms.

The intervals run between starts of successive host Vulkan presentation calls. The wait from press to first call and the time from last call to release appear separately as lead and tail. Every drag from the top had a tail longer than 50 ms. Repeated images are possible. The numbers cannot establish distinct frame rate or touch-to-display latency.

## Limits of this test

The [host samples](results/head-to-head-host.csv) cover script preparation, warm-ups and measurement. They use Windows CPU times and memory readings at roughly five-second intervals, excluding readings within six seconds of script start and one second of the end. Busy time includes the emulator. During Settings the median busy shares were 33.71%, 14.71%, 19.27% and 28.18% in boot order. During Calendar on hn3 one sample reached 76.51%. We retained every attempt. The two boot orders agree on the direction of the app results. The size of the improvement remains sensitive to load and scheduling.

The [boot samples](results/head-to-head-boots.csv) show one translation cache clear between the first check and the end of the app series on each boot, then no further clears during scrolling. They do not identify when in the series each clear happened. The final developer readings showed 821,618 and 1,035,571 direct branch sites. Upstream lacks those counters, so its corresponding fields are blank. All four boots shut down normally.

Peak working sets were 231–257 MiB smaller on Lite within the pairs. This PC still had at least 20,118 MiB of available physical memory across the recorded windows. A [test on a physical 16 GB PC](README.md#check-memory-on-a-16-gb-pc) remains outstanding.

## What changed between boots?

We compared two launch configurations as a user would run them on this particular processor. The [separate direct branch test](DIRECT-EXITS.md) holds placement and the executable fixed. These measurements overlap and their percentages cannot be combined.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · GeForce RTX 3080 · Kingston NVMe · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

- Both arms used the same phone on the same drive, Standard graphics, eight application CPUs plus SEP, 4 GiB guest memory and a 2 GiB code cache. Before every app series we checked the phone, executable, CPU count, memory, cache capacity and CPU placement. Each boot started a new emulator process. Both arms could reuse the guest's on-disk state.
- **Upstream** ran the [original Windows 0.5.50 package](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.50) with `vphone.ps1 -VM $phone -Mem 4G` and access to all 32 logical processors. The local executable SHA-256 was `5e59fb1be383a1c596e51391a0593ae057441d89fde0b7c0e1365d5322b80ffe`.
- **Lite** ran the [developer engine](../../native/README.md) through `Runtime.StartPhone` with Compact, the smaller guest, the 2 GiB cache and local CPU placement. On this PC the process ran on the 16 logical processors sharing 96 MiB of L3 cache. Both boots used the same locally built executable as the [direct conditional branch experiment](DIRECT-EXITS.md#repeating-the-test), SHA-256 `9f0cd4320fdbdcb64cddbdd5886355305543cab5615e5c9cb5211dc82968ce8c`. Packed exits and direct links are experimental and absent from Preview 6.

## Repeat the comparison

Use a dedicated test phone. The scripts terminate apps and send input. Prepare the [Vulkan timing layer](../frames/README.md) and apply the common settings to the processes launching the phone. Keep renderer stage markers disabled on both sides. The upstream launcher reads the cache setting from the environment. On Lite we also passed 2048 MiB to the launcher.

```powershell
$env:VK_ADD_LAYER_PATH = (Resolve-Path .build\frames).Path
$env:VK_INSTANCE_LAYERS = 'VK_LAYER_VPHONE_lite_frames'
$env:REIMS_VGPU_STATS = '1'
$env:VPHONE_TB_SIZE = '2048'
$env:VPHONE_FLAGS = '0'
$env:VPHONE_LITE_STAGES = '0'
```

Apply the following to the developer engine only.

```powershell
$env:VPHONE_LONG_TB = '3'
$env:VPHONE_TB_ARENA = '1'
$env:VPHONE_TB_RECYCLE = '0'
$env:VPHONE_LITE_LAZY_CODE = '0'
$env:VPHONE_LITE_KEEP_TEMPS = '0'
$env:VPHONE_LITE_SIDE_EXITS = '3'
$env:VPHONE_LITE_PAGE_PC = 'packed'
$env:VPHONE_LITE_DIRECT_EXITS = '1'
$env:VPHONE_LITE_LINKED_EXITS = '0'
$env:VPHONE_LITE_EDGE_COVERAGE = '0'
$env:VPHONE_LITE_FOLD_POLL = '0'
```

Run upstream, Lite, Lite, upstream. Start after a three-second system CPU sample at or below 23% with at least 13,824 MiB each of available RAM and free commit on this test PC. These were benchmark controls. Wait for setup and migration to finish. Schedule the first cache reading for 98 seconds after process start and check the display is awake and unlocked at 130 seconds. Follow the [Home Screen calibration instructions](README.md#home-screen-tap-test). The coordinates below are specific to this phone. Use a new local prefix for each boot, and point `$source` at the matching upstream checkout.

```powershell
$p = 'hn1'
python -B tests/phone/tap.py --vm $phone --checkout $source --app settings --icon .615 .699 --phases --order 00000 --settle 0 --out "$p-settings.json"
python -B tests/phone/tap.py --vm $phone --checkout $source --app calendar --icon .385 .356 --button .770 .086 --phases --order 00000 --settle 0 --out "$p-calendar.json"
python -B tests/phone/tap.py --vm $phone --checkout $source --app notes --icon .385 .470 --button .902 .087 --phases --order 00000 --settle 0 --out "$p-notes.json"
foreach ($pos in 'top','inset') {
    python -B tests/phone/measure.py --vm $phone --checkout $source --apps 0 --order 0 --seconds 12 --clocked --frames --position $pos --jit --settle 0 --out "$p-$pos.json"
}
```

Check that the phone is awake before each gesture and allow four seconds after the unlock request. Keep original reports private. To verify the launch ratios from the reduced CSV, run this at the repository root.

```powershell
python -B tests/phone/launches.py tests/phone/results/head-to-head-launches.csv --pair hn1 hn2 --pair hn4 hn3 --target-percent 30
```
