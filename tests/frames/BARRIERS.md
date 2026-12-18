# CPU waits and code generation during a scroll pause

**In four pauses lasting 61–80 ms, no application CPU recorded more than 0.73 ms in completed translation lookaside buffer (TLB) waits around the gap.** Two pauses had no completed code generation at all. These results give little reason to change the TLB synchronization path to address this specific pause.

On one instrumented iOS boot, we repeated six [Settings swipes](BOUNDARY.md) four times each. All 2,112 moves were sent. Only the 42% swipe from the top paused for at least 50 ms, on all four attempts. Shortening the path to 34% and adding a 160 ms hold kept the same return time and removed the pause on all four controls. These are host presentation call timings. No changes to gestures or frame generation are proposed for the launcher.

## Inside the four longest gaps

The readings just outside each gap span slightly more time than the pause itself. The two busiest CPU columns take a separate maximum over eight application CPUs. The busiest CPU can differ between columns.

| Trial | Gap (ms) | Sample span (ms) | Completed barriers | Busiest CPU waiting (ms) | Completed translations | Busiest CPU generating code (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 79.909 | 93.717 | 647 | 0.729 | 210 | 1.156 |
| 2 | 78.544 | 93.556 | 189 | 0.082 | 2 | 0.055 |
| 3 | 60.867 | 79.889 | 167 | 0.114 | 0 | 0 |
| 4 | 76.309 | 93.119 | 177 | 0.081 | 0 | 0 |

## Matched windows

The fixed return window also included the entire pause on all four long swipes from the top. All entries are medians across four trials in milliseconds. The gap column uses each trial's worst interval near the return. The CPU columns use the same scheduled windows for smooth and stalled trials.

| Start | Distance | Hold (ms) | Worst gap | Busiest wait before return window | Busiest wait in return window | Busiest code generation in return window |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 34% | 0 | 16.20 | 0.904 | 0.303 | 0.075 |
| Top | 34% | 160 | 15.16 | 0.336 | 0.399 | 0.057 |
| Top | 42% | 0 | 77.43 | 0.184 | 0.204 | 0.028 |
| Inset | 34% | 0 | 34.07 | 0.392 | 1.064 | 0.589 |
| Inset | 34% | 160 | 34.09 | 0.318 | 0.213 | 0.027 |
| Inset | 42% | 0 | 33.96 | 0.536 | 0.178 | 0.047 |

The first short swipe from the top recorded 35.635 ms of new code generation on its busiest CPU in the return window, yet its longest gap was 14.513 ms. The translation cache cleared once between the checks before and after the series. Its exact timing is unknown. No measured window recorded a barrier fallback. The longest snapshot took 251 µs. The phone shut down normally after the test.

The [earlier graphics measurements](IRQ.md) place most of the delay before the next graphics queue notification. A useful next comparison would identify how much of that time the busiest virtual CPU spends running existing guest code versus waiting in other host services.

## Measuring completed work

The [short swipe driver](boundary.py) samples [translation counters](../phone/translation.py) after each acknowledged movement. At the start of every trial it requires a working probe and evidence that an application CPU has completed a barrier since the phone started. It excludes the separate security processor from the application CPU totals.

The [trial data](barriers.csv) have three sets of measurements.

- `prior_` covers 200 to 80 ms before the scheduled return.
- `return_` covers 80 ms before to 40 ms after the scheduled return. The schedule is fixed independently of the observed gaps.
- `worst_` covers the longest complete interval between Vulkan presentation calls starting from 200 ms before to 160 ms after that return.

The last complete counter reading before and the first complete reading after each interval bracket it. At 75 movements per second those readings can include extra time on both sides. The columns ending in `read_start_us` and `read_end_us` give the outer boundaries relative to touch-down. By contrast, the [cycle measurements](RETURN.md) use only pairs of samples contained **inside** their fixed windows.

The [probe](../../native/translation-time.patch) accounts for a barrier or new translation when it finishes. It includes time waiting and time descheduled. Work that crosses a sample boundary can be charged in full or left out. A barrier tracks the mode 2 wait for other virtual CPUs to invalidate stale address translations. Its time excludes the initial local invalidation and the eventual execution of a deferred fallback. These counters do not cover every possible lock or time spent executing already translated code. Timings summed over CPUs can overlap.

## Repeating this test

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · GeForce RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

Use the [same Compact developer engine and settings as the register experiment](../phone/KEEP-TEMPS.md#repeating-the-test) with `VPHONE_LITE_KEEP_TEMPS=0`. Enable renderer markers version 3 and the [Vulkan timing layer](README.md). Before launching a separate phone session set the following in PowerShell.

```powershell
$env:VPHONE_LITE_TRANSLATION_TIME = '1'
$env:VPHONE_EVENT_STATS = '0'
```

Verify the [dedicated session](../phone/README.md) and wait for startup and data migration to finish. Use the pinned upstream checkout for the helpers. The short swipe test includes a warm-up, positions the Settings list before each swipe and alternates the order of conditions. This is an instrumented diagnostic run. Keep it separate from release comparisons.

```powershell
python -B tests/frames/boundary.py --vm $phone --checkout $source --delay --translations --stages --repeats 4 --out local-barriers.csv
```
