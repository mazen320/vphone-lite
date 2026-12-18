# Does translating through more branches help iOS?

**Keep the three-exit default.** With five exits, the median of six paired app time ratios was 1.0123, about 1.2% slower. All 36 measured relaunches reached recognizable content and responded to the next action. One additional five-exit boot stopped responding before calibration. A separate five-exit drag went over five seconds without another complete presentation near the end.

## What changed

18 December 2026 · Ryzen 9 9950X3D · 64 GB RAM · RTX 3080 · Windows 11 x64 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics

The [developer translator](../tcg/LONGER.md) can keep translating after a fourth or fifth eligible forward conditional branch. The original limit is three. We used the same local x64 build for every boot. The five-branch setting can fall back to a general lookup on the fourth or fifth exit. These runs predate the separate linked-exit experiment. The [direct upstream comparison](WINDOWS.md) used the public runtime, different memory budgets and different launch settings.

The phone used 4 GiB RAM, eight application CPUs plus SEP, a 2 GiB translation cache and 256-byte translation records. We confined the process to the 16 hardware threads sharing 96 MiB of L3. We measured the configured limit through `info jit` on each boot. The [cache readings](results/side-boots.csv) were taken outside timed intervals. The number of cache clears can change even before the measurement starts.

## Five boots, including one failure

The first five-exit boot (`side2`) passed its setup poll after about 45 seconds. At 119 seconds it still responded to the emulator monitor. The phone service timed out before Settings calibration. Repeated checks found no response to input and no clock update on the Home Screen. Pausing and resuming the VM did not restore interaction. The usual shutdown command worked. There was no crash report. We retained this failure and repeated the boot as `side2b`. These observations do not establish a cause.

On `side2b`, the phone service reported a locked screen when starting the gesture test after all nine launches. The next screen check showed Notes with the menu open. We restarted the gesture test on the same boot before it collected its first sample.

## Relaunches from Home

Each boot ran Settings, Calendar and Notes in order. We calibrated each app and ran a separate warm-up, then tapped its icon three times with the process terminated between attempts. The table shows median seconds until recognizable content, the number of confirmed first interactions and total emulator CPU seconds across all nine measured launches through the content match. CPU time adds up work on multiple threads. It can exceed elapsed time.

| Boot | Exits | Settings | Calendar | Notes | First actions | CPU seconds | Cache clears before → after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| side1 | 3 | 4.569 | 2.910 | 3.138 | 9/9 | 105.66 | 1 → 2 |
| side2b | 5 | 5.922 | 3.212 | 3.216 | 9/9 | 180.97 | 1 → 3 |
| side3 | 5 | 4.355 | 2.838 | 3.138 | 9/9 | 90.28 | 2 → 2 |
| side4 | 3 | 4.408 | 2.839 | 3.211 | 9/9 | 104.19 | 1 → 2 |

Every five-exit median was higher in the first pair and lower in the second. The second Calendar difference was only 1 ms. CPU work during Settings alone ranged from 35.48 to 99.33 seconds on the two five-exit boots. The cache and background conditions varied across boots. We cannot assign those changes to the translator. This small experiment used three taps per app to screen for regressions. Larger comparisons should use at least five per boot.

Recalculate the median of the six within-pair time ratios from [all measured milestones](results/side-launches.csv). The first argument of each pair is the three-exit control. The launch table excludes the boot that failed before calibration.

```powershell
python -B tests/phone/launches.py tests/phone/results/side-launches.csv --pair side1 side2b --pair side4 side3
```

## Scrolling

Each [12-second drag](../frames/side-drags.csv) sent 900 scheduled moves with 500 ms per direction change. The two start positions were measured separately, first at the top of Settings and then farther down the list. The timing layer counts successful Vulkan presentation calls. A complete gap is an interval of 50 ms or longer between two such call starts during the drag. The final interval from the last complete call start to release is reported separately. These measurements cannot establish distinct displayed frames or input latency.

| Boot | Exits | Long gaps, top / inset | Top p99 | Worst complete gap at top | Final interval at top |
| --- | ---: | ---: | ---: | ---: | ---: |
| side1 | 3 | 12 / 0 | 51.6 ms | 84.4 ms | 74.2 ms |
| side2b | 5 | 13 / 1 | 69.0 ms | 81.4 ms | 55.5 ms |
| side3 | 5 | 8 / 0 | 65.0 ms | 1,012.9 ms | **5,618.1 ms** |
| side4 | 3 | 11 / 0 | 48.1 ms | 78.8 ms | 55.5 ms |

**Eight gaps on side3 were a warning.** Only 432 complete presentation calls occurred during that drag. All 900 movement commands were sent. The final 5.62 seconds contained no further complete call. That period contributes nothing to the count of complete gaps or its p99. The next inset test resumed normally. The data do not distinguish a guest pause, a display fault, or another interruption.

In the [48 separate first-return trials](../frames/side-activity.csv), seven of the eight long swipes from the top had a gap of at least 50 ms. None of the 16 shorter swipes from the top and none of the 24 inset trials had one. No scheduled moves were skipped. See the [gesture definitions](../frames/RETURN.md). The data do not show a repeatable improvement at the top.

## Reproduction

Use the native build at [84179be](https://github.com/mazen320/vphone-lite/commit/84179be) with the Compact mode and the [phone tools](README.md) at [bb6929e](https://github.com/mazen320/vphone-lite/commit/bb6929e). Leave the branch and dispatch experiments off. Use `VPHONE_LONG_TB=3` and `VPHONE_LITE_SIDE_EXITS` equal to 3 or 5. Start with the same dedicated test phone and verify the mode and the process placement on every boot. Allow about two minutes from process start before the first cache reading. Run the three `tap.py` tests with `--phases --order 000 --settle 0`, then `boundary.py --delay --activity --repeats 2`. Run `measure.py --apps 0 --clocked --frames --order 0 --settle 0 --seconds 12 --leg-ms 500` at `--position top` and then `--position inset`. Read the cache counters again before a normal shutdown. Keep raw reports private.
