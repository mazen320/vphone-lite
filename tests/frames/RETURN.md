# CPU work near a scroll pause

**The long swipe paused in eight of eight trials from the top. The short swipe with the same return time paused in zero of eight.** In seven pairs the stalled swipe had less total activity across the eight virtual CPU threads during the return. Its busiest thread tended to have more activity. The host acknowledged the movement commands at about the same speed.

18 December 2026 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · Windows 11 x64 · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · Preview 6 · 4 GiB phone · 2 GiB translation cache · 96 MiB L3 group

The [follow-up with translation counters](BARRIERS.md) measures synchronization waits and generation of new code around the return.

## Matched return windows

We repeated the [first-return experiment](BOUNDARY.md) with CPU counters. The two 840 ms paths reach the same finger position at the same time after touch-down. The shorter one begins with a 160 ms stationary hold. The columns show medians across eight trials. Gap is the worst complete interval between Vulkan presentation calls in the broader return window from the original test. The CPU columns use a fixed interval from 80 ms before to 40 ms after the scheduled return, including on smooth swipes.

| Start | Distance | Hold | Median worst gap | Gaps ≥50 ms | All CPU threads, cycles/µs | Busiest, cycles/µs | Median move reply |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 34% | 0 ms | 17.4 ms | 0/8 | 10,812 | 3,737 | 746 µs |
| Top | 34% | 160 ms | 18.4 ms | 0/8 | 10,623 | 3,585 | 772 µs |
| Top | 42% | 0 ms | 75.3 ms | 8/8 | 9,260 | 3,815 | 744 µs |
| Inset | 34% | 0 ms | 32.9 ms | 0/8 | 9,033 | 3,727 | 735 µs |
| Inset | 34% | 160 ms | 31.5 ms | 0/8 | 8,863 | 3,732 | 767 µs |
| Inset | 42% | 0 ms | 33.2 ms | 0/8 | 8,882 | 3,684 | 782 µs |

Pair the [individual trials](return-activity.csv) by trial number and position. For the two 840 ms paths, divide each longer swipe's measurement by the delayed short swipe's result. The median of these top ratios was 0.870 for total cycles per microsecond, 1.049 for the busiest thread and 0.993 for median movement reply time. The inset ratios were 0.989, 1.017 and 1.057. These ratios are calculated within pairs before taking medians.

The returning content may involve a short period of less parallel work. The data alone cannot distinguish guest processing, waits, thread scheduling or different amounts of drawing. A reply confirms a command reached QEMU. It does not confirm iOS consumed that input or drew new pixels.

## Repeat the test

Use the [same setup as the delayed swipe](BOUNDARY.md#reproduce-the-measurements) with `--delay --activity --repeats 8`. The run began after two minutes of settling and before the [launch profiler](../phone/TRAFFIC.md) ran. No input targets were skipped across 4,224 moves.

The [activity probe](../phone/activity.py) samples the eight application CPU threads after each move. The SEP and host renderer threads are excluded. Each pair has to fit wholly inside the chosen window, including the command and counter readings. All 48 trials contained eight complete pairs in both windows, covering 106–108 ms per window. The busiest thread is chosen for each pair and may change between pairs. `control_` measures the preceding 120 ms, from −200 to −80 ms. `reference_` measures the return, from −80 to +40 ms. Counters vary with scheduling and clock speed. The earlier [whole-drag analysis](FLOW.md) grouped pairs by observed pauses instead.
