# What triggers the pause when scrolling back?

The length of the swipe and where it started both mattered. From the top of Settings, **every return after a 42% or 50% screen excursion** in the distance test had a gap of at least 50 ms. At 34% there were none. All three distances ended at the same finger position. A shorter swipe is a diagnostic control. The original [scrolling comparison](../phone/WINDOWS.md) still stands.

18 December 2026 · One Windows 11 PC · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB phone · 2 GiB translation cache · 8 application CPUs plus SEP · 96 MiB L3 group

The [appearance comparison](APPEARANCE.md) repeats these swipes with the iOS Reduce Transparency setting on and off. All 16 long swipes from the top paused.

The [CPU measurements](RETURN.md) repeat the matched-delay comparison with eight trials per condition and count cycles on each application CPU thread.

## Move the turn by 80 ms

Earlier [repeating drags](TURNS.md) found a long gap near almost every return to the top. Here each trial starts from a reset list and measures only the first return. The finger starts 75% down the screen, moves up to 25% and heads down again at one screen per second. After the second turn it continues upward until 1.44 s. We moved that turn and kept the first leg identical.

| Second turn | Finger height from top | Long gap at the highest return Y | Long gap at 1 s | Start of worst gap |
| --- | ---: | ---: | ---: | ---: |
| 920 ms | 67% | 0/8 | 8/8 | 929–947 ms |
| 1000 ms | 75% | 8/8 | 8/8 | 933–944 ms |
| 1080 ms | 83% | 0/8 | 8/8 | 927–964 ms |

The table combines the top trials on two boots, four per condition on each. Ranges are rounded out to whole milliseconds. Only 1 of the 24 corresponding inset trials had a long gap in the window. At 920 ms the finger reversed before reaching the original Y. The pause still occurred afterwards. At 1080 ms the pause occurred before the turn. The input direction change alone does not explain the timing. One second is a fixed reference even when the path never returns to 75%.

In [separate position checks](boundary-holds.csv), we held each endpoint for 350 ms, then compared edges in the lower half of the list with the starting view. At the top the estimated shifts were −104 and −88 pixels for the early turn, +24 and +32 for the middle turn and +104 twice for the late turn. The matcher works on an eight-pixel grid, with match fractions as low as 0.47. These are rough estimates of the held positions. They cannot tell us whether the image froze during a timed run.

## Keep the endpoint and vary the distance

We kept the same speed and turned back at the original Y in every trial. The table gives the range of the worst gaps in the return window, in milliseconds, across four trials per cell. Each path continues for another 440 ms after returning.

| Outward distance | Return | Preview 6 top | Compact top | Preview 6 inset | Compact inset |
| --- | ---: | ---: | ---: | ---: | ---: |
| 34% | 680 ms | 13.9–19.7 | 15.8–20.1 | 33.0–44.5 | 34.2–42.5 |
| 42% | 840 ms | 70.1–80.1 | 70.1–81.4 | 31.7–34.9 | 31.0–42.7 |
| 50% | 1000 ms | 67.1–86.0 | 69.8–79.9 | 25.5–34.5 | 27.1–42.1 |

The pause moved earlier with the 42% swipe. In the 16 affected top trials the worst gap started 52–73 ms before the return. A fixed one-second timer cannot explain both groups.

## Match elapsed time from touch-down

On the Preview 6 boot we repeated the 34% and 42% trials and added a 160 ms stationary press to the short swipe. Both the delayed short and immediate long swipes now reached the return at 840 ms. The same move sequence was scheduled for both short swipes.

| From the top | Return | Worst gap range | Long gaps at the return |
| --- | ---: | ---: | ---: |
| 34% | 680 ms | 14.3–18.2 ms | 0/4 |
| 34% after a 160 ms hold | 840 ms | 14.1–16.1 ms | 0/4 |
| 42% | 840 ms | 70.0–77.5 ms | 4/4 |

None of the 12 inset trials crossed 50 ms in the window. Elapsed time since touch-down alone does not explain this result. Distance still varies together with time spent moving and how much content scrolls off screen. A stationary press could also change gesture recognition. The next experiment should check which views reappear during a long return and whether the guest spends more CPU time preparing them. This test cannot identify a particular view or prove a cause.

Across all 120 timed trials we recorded 11,904 moves with zero skipped targets. The largest difference between a requested turn time and the sampled peak was 1.008 ms. Keep the original long-swipe workload when evaluating a fix.

## Memory during this test

We simulated the Windows readings used to select the smaller phone in Preview 6 and rechecked the selected plan against the live PC. The emulator actually ran with 4 GiB of guest RAM and a 2 GiB translation cache. During a 350-second window, 71 samples five seconds apart showed at least 23,688 MiB of available RAM and 12,102 MiB of remaining commit, rounded to the nearest MiB. The emulator's peak working set since process start reached 8,495 MiB by the last sample. System page-read rates were unavailable. The window covered only part of testing. The translation cache had cleared twice by the end of the boot. A physical 16 GB PC under pressure still needs separate testing.

## Reproduce the measurements

Follow the [Windows presentation setup](README.md) with a single dedicated, unlocked test phone. Keep the emulator visible, enable statistics and leave the suggested large-cache CPU placement selected on this processor. Supply the test phone folder and the pinned [upstream checkout](../phone/README.md). Use fresh CSV paths. The script sends touches to the phone and opens Settings.

```powershell
$phone = 'F:\Example\Phone'
$source = '..\vphone-windows'
python -B tests/frames/boundary.py --vm $phone --checkout $source --out lengths.csv --distance
python -B tests/frames/boundary.py --vm $phone --checkout $source --out turns.csv
python -B tests/frames/boundary.py --vm $phone --checkout $source --out delays.csv --delay
```

- **Preview 6** used the packaged launcher’s launch method with the verified 0.5.50 runtime. The order was [distance](boundary-lite-lengths.csv), [turn](boundary-lite-turns.csv), then [delay](boundary-lite-delays.csv). The launcher ZIP does not contain the timing layer.
- **Compact** used the separate developer engine with [version 3 display instrumentation](STAGES.md). Use the second command with `--stages`, repeat with `--hold --repeats 2` and a new output path for held positions, then use the first command with `--stages`. See [turns](boundary-compact-turns.csv) and [distances](boundary-compact-lengths.csv). First-encode timestamps showed the same long-gap counts as queue timestamps in those trials. The instrumentation and order differ between boots. These runs test whether the pattern repeats across builds.
- Each series warms up separately. Before each trial a status-bar tap requests the top. Inset adds a 40% upward drag with a hold before release. Position names describe the requested setup. Per-trial screen captures would interfere with timing, so only the separate hold calibration uses temporary captures. Each condition runs four times in alternating order.
- The driver schedules 75 moves per second and skips missed targets. `peak_us` records the time just before sending the move with the largest Y on the return, relative to the start of the touch routine. It does not measure delivery inside iOS. The presentation clock starts just before entering that routine. `queue_peak_gap_us` brackets the peak, while `queue_nominal_gap_us` brackets the reference time using half-open intervals [start, end). The reference is 1 s for turns, or the scheduled return including any delay for the other series.
- `queue_worst_us` is the largest interval between starts of complete Vulkan presentation calls whose **earlier** start falls between 200 ms before and 160 ms after the reference. `queue_start_us` is that earlier start. Long means at least 50,000 µs. Host calls and first encodes cannot establish pixel changes, physical display rate or in-game responsiveness.
