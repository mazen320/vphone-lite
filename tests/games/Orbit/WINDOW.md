# How much motion reaches the Orbit window?

**Lite Preview 6 averaged 119.0 observed changes per second and upstream 0.5.50 averaged 103.2** across four 120 Hz rounds each with fast window sampling. Lite led in both boot orders. The 60 Hz checks were close at 60.0 and 60.1. Every active round scored 20/20.

This is a promising result for one lightweight Core Animation game. We cannot attribute the full difference to Lite. Other host work varied, and in the second pair it occupied 14.6% and 20.5% of CPU capacity during upstream play versus 7.8% and 15.2% during Lite play. We did not measure this during the first pair. The test covers one 64 GB PC. It cannot establish performance in a 3D game or on a 16 GB PC.

**A steady 120 fps would need a new frame every 8.33 ms.** Even the best Lite round had a 12 ms 99th-percentile gap between changes. The longest gap in the four fast 120 Hz Lite rounds was 34 ms. A separate default-capture run had a much longer pause. These observations describe the game window before physical display, and sampling can miss changes.

## Paired rounds with faster sampling

Each row covers two 24-second rounds. Calls/s uses the total successful Vulkan calls divided by the sum of the rounded input durations. The last three columns show each round separately. The rate in the opening paragraph is the mean of the per-round rates for that setting with `capture=1ms` in the [round table](window-rounds.csv).

| Boot | Runtime | Aim, Hz | Calls/s | Observed changes/s | p99 gap, ms | Worst gap, ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Lite | 120 | 119.81 | 119.37, 119.67 | 12.00, 12.00 | 18.00, 16.00 |
| 2 | Upstream | 120 | 116.10 | 105.83, 103.12 | 18.00, 24.00 | 24.00, 34.00 |
| 3 | Upstream | 120 | 109.19 | 96.21, 107.83 | 20.02, 18.00 | 244.02, 36.00 |
| 4 | Lite | 120 | 119.58 | 119.58, 117.29 | 12.00, 16.00 | 18.00, 34.00 |
| 1 | Lite | 60 | 60.19 | 60.25, 59.79 | 20.02, 28.00 | 22.04, 43.98 |
| 2 | Upstream | 60 | 60.13 | 60.17, 60.00 | 22.00, 22.00 | 30.00, 28.00 |

In the first 120 Hz round of boot 2, the helper saw 2,866 samples but only 2,540 changes. Lowering the threshold to a single changed point left the count unchanged. Raising it to 16 changed points altered just one round in the whole study, reducing boot 3's first active count by two. This test cannot locate the point where a frame was repeated or lost.

The warm-ups on boots 3 and 4 each had two presentation intervals of at least 50 ms. Their worst intervals were 54.4 and 102.2 ms. In boot 3's first active round all three long gaps in window changes started within 7 ms of a long gap between Vulkan calls. The longest pair measured 244.0 and 242.3 ms. The three Vulkan calls at the start of these intervals took a combined 0.86 ms. Most of the delay came between calls.

## Why measure the window?

On boot 1 with the default Windows capture interval, the first active 120 Hz round had **119.88 Vulkan calls/s** and only **58.29 observed changes/s**. With a 1 ms minimum capture interval, the two 120 Hz rounds showed **119.37 and 119.67 changes/s**. Windows accepted the shorter interval. We changed the measurement without changing the emulator. The two controls without capture each made 119.33 calls/s. These comparisons explain why counting changes at the default sampling rate alone can be misleading.

One of the two default-capture 120 Hz rounds on Lite had a serious outlier. We kept it in the [round data](window-rounds.csv) as `on120b`.

- The guest reported 120.0 callbacks/s with no gap over 50 ms and a 20/20 score. Windows recorded three intervals of at least 50 ms between Vulkan calls. The longest was **272.759 ms**. The matching call itself lasted only 0.076 ms in the timing layer's ring buffer.
- Capture went **3.881 seconds** between observed changes. We cannot tell how much of that was a gap in capture itself. The helper now records the longest interval between any two samples, including repeated images. The earlier Lite rounds have an empty `win_sample_max_ms` field.
- At the boundaries, the longest active boot 1 delay from the start of input to the first presentation call was 50.583 ms. The longest delay to a captured change was 64.317 ms. The captured change could be unrelated to the input.

## Test conditions

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · Standard graphics · 860 × 1864 guest · 603 × 1307 capture · 33,276 sampled points

We used the [same two packages and 4 GiB profile](WINDOWS.md#same-pc-reversed-boot-order) as the earlier presentation test, with a 2 GiB translation cache, eight application CPUs plus SEP and the same Orbit device build. These are four new boots in the order Lite, upstream, upstream, Lite. Lite selected the CPU group with the larger shared cache. Upstream could run on all hardware threads. The rounds within a boot share cache and guest history.

We started with a 60 Hz hands-off warm-up on each boot. The completed warm-ups scored 10/20. On boot 2, the first unlock timed out. The first three hands-off attempts produced no usable capture samples during the round. The guest still completed a 10/20 round. We checked the desktop and test window, restored display activity and repeated the warm-up successfully. Those three rejected recordings have no timing rows. There was no persistent change to power settings.

On boot 1 we first ran eight active control rounds in the order shown in the CSV, with normal window capture for the outer four and no capture for the inner four. On boots 1 and 2 we requested a 1 ms minimum interval and ran **60, 120, 120, 60 Hz**. For the reverse order on boots 3 and 4 we went straight from the warm-up to two active 120 Hz rounds with the 1 ms request. Each active round sent the same 13 switches on absolute deadlines over 24 seconds. We checked the game rate and score against the final guest display. The CSV contains aggregate data only. The `call_` columns refer to the Vulkan layer. The `win_` columns refer to the captured window. `late_ms` is the maximum host scheduling delay before a switch.

The last two boots had additional timing checks outside the runner. We read Windows system times and the emulator's process times on each side of the input routine. `emulator_cpu_s` sums kernel and user CPU seconds for the process. `outside_cpu_pct` estimates the share of total processor capacity used by everything else, including capture. It subtracts idle and emulator time from total kernel plus user time, then divides by that total. Only the four active rounds on those boots have these readings. Changing host activity and different warm-up histories limit the comparison.

## Repeat a round

Follow the [dedicated Orbit test setup](README.md#replay-a-round-from-windows) with the switchable game build. Build the [Vulkan timing layer](../../frames/README.md#build-and-start) and launch the test phone with that layer active. Keep the display awake and a single visible phone window at a fixed size. From the repository root in a separate PowerShell window, use your local paths for the test phone and matching upstream checkout.

```powershell
.\tests\frames\build-window.ps1
$phone = 'F:\TestPhone'
$source = '.build/vphone-windows'
python -B tests/games/Orbit/play.py --vm $phone --checkout $source --frames --window --out .build/normal.json
```

- The [helper](../../frames/window_capture.cpp) requires x64 MSVC and the Windows 10.0.26100.0 SDK to build. Windows must support window capture with cursor exclusion and hardware D3D11. Leave any system capture border visible. Keep other input away from the phone and verify the final score and rate label after every round.
- Use `--frames` alone for the control. Add `--window` for the system default or `--window fast` to request a minimum update interval of 1 ms. The latter checks that Windows accepts the setting before starting the round. The requested minimum does not guarantee any particular sampling rate. Use a new result filename each time.
- Use `--toggle-rate` when switching the game's target, and `--hands-off` only for the warm-up. Do not combine window sampling and CPU census runs.

## What counts as a change

The helper checks the emulator process and the visible SDL window, excludes the cursor and samples only that window. It copies the central game area (15–85% across and 23–77% down) to a reusable staging texture. It reads every third pixel on each axis, comparing each point with the previous capture. A point counts if any red, green or blue component changes by at least 12 on a scale of 0–255. The main count requires four changed points. The table also includes thresholds of one and sixteen. Only timing and counts, including the grid size and window dimensions, leave the helper. The runner stores aggregate results locally. The launcher package excludes this probe.

The [analysis](../../frames/window_changes.py) uses the capture timestamp on the performance counter clock, with a baseline before the first tap. It rejects recordings with no samples during the run. We count changes between adjacent samples, including the transition to the first sample in the timed window. The game can move between samples or outside the measured area. The first and last partial intervals are separate from the gap counts and percentiles. Both streams report intervals of at least 50 ms as pairs of start offset and duration in milliseconds. Neither set of timestamps measures what reached a physical panel.
