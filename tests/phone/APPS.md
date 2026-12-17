# Four boots, three apps and 120 Home Screen launches

**Keep the CPU count unchanged.** Restricting the emulator to the larger L3 cache group helped apps appear sooner in 11 of 12 comparisons on this Ryzen. The median time ratio was 0.8038, or 19.6% less time. Only one comparison reached 0.70. The result excludes interaction time, and nine Notes menu checks failed on that placement.

Both arms used the same upstream engine with the same memory budget. These numbers cannot establish a 30% advantage for Lite over an upstream installation or predict results on a second PC.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · GeForce RTX 3080 · Kingston NVMe · iPhone 16 · iOS 27.0.1 · Preview 3 launcher · vphone-windows 0.5.50 · Vulkan timing layer v2

## What opened

All 120 measured taps reached recognizable content. After that, 109 of 120 first actions were confirmed. Cells show **seconds to content** under normal Windows scheduling and with the 96 MiB group selected, respectively. The medians have five trials each. A missed action remains in the count even when the app itself opened.

| Boot | Settings | Calendar | Notes | Actions confirmed, Windows / 96 MiB |
| --- | ---: | ---: | ---: | ---: |
| 8a · pilot | 5.093 / 4.186 | 3.459 / 2.761 | 3.590 / 3.057 | 15 / 15 |
| 4a | 6.801 / 4.265 | 3.361 / 2.691 | 5.019 / 5.782 | 15 / 14 |
| 4b | 5.627 / 4.268 | 4.051 / 3.518 | 3.891 / 3.140 | 13 / 10 |
| 8b | 5.438 / 4.272 | 4.493 / 3.442 | 4.198 / 3.442 | 15 / 12 |

The median placement ratios by app were 0.772 for Settings, 0.799 for Calendar and 0.836 for Notes. Excluding the entire pilot boot gives 0.801 across the other nine comparisons. The slowest single launch was Notes at 9.405 seconds on 4a with the 96 MiB group. See [all 360 milestones](results/cores.csv), including the blank response times, and [the measurement method](README.md#home-screen-tap-test).

### First action

| Action | Normal scheduling | 96 MiB group |
| --- | ---: | ---: |
| Settings scroll | 20 / 20 | 20 / 20 |
| Calendar Search | 18 / 20 | 20 / 20 |
| Notes More | 20 / 20 | 11 / 20 |

A miss means the requested visual response was unconfirmed within four seconds after finishing the action. It could reflect a late response, a tap before the content became interactive or a recognition failure. The original captures were temporary. Do not infer nine dropped taps from nine missed confirmations.

### Follow-up on the Notes misses

The original Notes detector allowed the entire popover to shift by four horizontal pixels. In a separate diagnostic after the scrolling tests we tried tapping immediately and after a 350 ms delay on the 96 MiB group. The detector missed eight responses in 11 attempts including the warm-up. A later local screen check found the menu open on all eight. Against an earlier reference, the same menu could settle up to nine pixels sideways. These late checks cannot establish when each menu opened.

The detector now allows a common horizontal shift of up to 16 pixels or 2% of width, whichever is smaller. The threshold remains 80% with the same four-second deadline. A synthetic test rejects moving the two halves of the menu to different positions. On [two fresh boots](results/menus.csv), the corrected test confirmed **20 of 20** immediate Notes taps. Four confirmations used a shift of more than four pixels. The largest was seven. The original 120-launch results above are unchanged.

| Application CPUs | Scheduling | Median Notes content, s | Median confirmed menu from icon press, s | Confirmed |
| --- | --- | ---: | ---: | ---: |
| 8 | Windows | 4.272 | 5.820 | 5 / 5 |
| 8 | 96 MiB L3 | 3.663 | 4.920 | 5 / 5 |
| 4 | Windows | 4.040 | 5.445 | 5 / 5 |
| 4 | 96 MiB L3 | 3.434 | 4.686 | 5 / 5 |

Both boots used the original engine with a 4 GiB guest and 2048 MiB translation cache. The Notes test started 130 seconds after readiness. Use [the tap test](README.md#calendar-and-notes) with `--phases` and orders 1001011001 for eight CPUs and 0110100110 for four. The two fresh boots used the same on-screen controls and normal shutdowns.

### Four versus eight virtual CPUs

| Four CPU time divided by eight CPU time | Normal scheduling | 96 MiB group |
| --- | ---: | ---: |
| 4a / 8a · median across apps | 1.3354 | 1.0189 |
| 4b / 8b · median across apps | 0.9269 | 0.9991 |
| Median of six app and boot ratios | 1.0032 | 1.0090 |

The direction changed between pairs. At the 96 MiB placement, the two Settings medians in the second pair differed by four milliseconds, much less than a single sampling interval. The harness samples at most once per 75 ms. Eight virtual CPUs on this processor say little about how a four-core laptop handles competing work.

## Limits of this run

- The first boot included app setup and a longer settling period. An early unlock timed out. Two unscored Notes warm-ups failed when the menu shifted three pixels. We fixed alignment using one horizontal offset for the whole menu and kept the 80% threshold.
- Calendar had one unstable calibration on 4a, two on 4b and three on 8b. One more unscored Search warm-up on 8b missed its deadline. A blinking cursor changed four of 39 reference edges. We extended preparation from four seconds to eight on 4b and used stable Search details on 8b. None of these changes extended the scored response deadline. Calibration and warm-up failures are separate from the 120 scored launches.
- Background load varied. During 4b and 8b we sampled host load and Windows memory about every two seconds. Both boots saw periods of 100% host CPU use. Minimum available RAM was 18,386 and 15,959 MiB, while minimum commit headroom was 647 and 543 MiB. These are independent minima across the observation windows, including preparation. Neither machine-wide counter identifies a cause of latency. All four boots ended with normal shutdowns.

## Interpreting the launch comparison

This test compares four and eight application CPUs on the same physical PC. The guest also has one SEP CPU. Keep the original 0.5.50 emulator, 4 GiB guest, 2048 MiB translation cache, phone, disk and driver fixed. Give Windows all 32 logical processors at boot. For each measured tap, leave that mask intact or temporarily restrict the entire emulator to the eight physical cores sharing 96 MiB of L3.

Use four boots in 8, 4, 4, 8 order. Within each boot run Settings, Calendar and Notes, with an unscored calibration and a warm-up for each app. For Settings and Notes use placement orders 0110100110, 1001011001, 0110100110 and 1001011001 across boots. Reverse each placement bit for Calendar. Before every measured tap return Home and terminate that app. OS and translator caches remain warm.

Pair the first eight with the first four and the second eight with the second four. Within each app and placement use the median cumulative time to recognizable content. Divide each four-CPU median by the matched eight-CPU median, then take the median of the six ratios at each placement. Report the two boot pairs separately, including any disagreement. Also compare placement within each boot. Count all missing content and responses, and exclude a pair from the content comparison if either side missed content. Treat the first boot as a pilot because of the longer preparation time. State results for the second pair on its own. No claim about performance on different computers follows from this one host.

## Recalculate from the reduced data

```powershell
$csv = 'tests/phone/results/cores.csv'
python -B tests/phone/launches.py $csv --pair cores8a cores4a --pair cores8b cores4b
python -B tests/phone/launches.py $csv --pair cores8a cores4a --pair cores8b cores4b --placement large_l3 large_l3
python -B tests/phone/launches.py $csv --pair cores8a cores8a --pair cores4a cores4a --pair cores4b cores4b --pair cores8b cores8b --placement original large_l3
```
