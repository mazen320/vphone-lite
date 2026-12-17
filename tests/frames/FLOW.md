# Where the long pauses start

**The largest delay came before the display code received another request.** Across 20 measured Settings drags, 386 intervals between Vulkan presentation calls lasted at least 50 ms. Of their combined 31.520 seconds, 31.147 seconds (98.8%) elapsed between the previous swapchain return and entry to the next host `present_frame`. Waiting for prior frames inside that function took at most 7 microseconds per long interval.

17 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50

## What changed with CPU placement

Each row combines four 12-second drags across two boots. Every drag delivered 900 move commands. The p95 column averages each drag's 95th percentile. Timings cover host presentation calls. A call can reuse an image and several calls can land within one display refresh.

| Start and leg duration | CPU placement | Gaps ≥50 ms | Gaps crossing a turn | Mean p95 | Worst gap |
| --- | --- | ---: | ---: | ---: | ---: |
| Away from top, 500 ms | Windows | 209 | 65 | 74.0 ms | 365.6 ms |
| Away from top, 500 ms | Whole process on 96 MiB L3 | 32 | 9 | 29.5 ms | 93.2 ms |
| Top, 500 ms | Windows | 49 | 41 | 21.9 ms | 169.2 ms |
| Top, 500 ms | Whole process on 96 MiB L3 | 53 | 44 | 16.9 ms | 117.4 ms |
| Top, 480 ms | Whole process on 96 MiB L3 | 43 | 32 | 16.7 ms | 149.7 ms |

Away from the top, restricting the whole process reduced the count by 84.7% on this PC. The two boots contributed 92 vs 1 and 117 vs 31. The latter series also included a translation cache clear. At the top, the worst interval improved but long gaps persisted. Changing the reversal from 37.5 to 36 scheduled moves per leg also left many gaps. There is no Windows control at 480 ms. These comparisons use the same instrumented engine in both arms. They do not measure the overall difference from upstream.

All 386 intervals contained one ordered sequence of nine display markers. The median time before the next request was 74.493 ms. In one interval that stage accounted for just 53.8%, so a single explanation would miss some of the delays. The next experiment should time guest frame production and earlier host GPU work, and check whether the UI actually changed near each turn. Intentional stillness, waiting for an event, translation, and rendering before the first marker remain possible.

## CPU activity during a pause

On boot two we sampled the eight application CPU threads after every move in the first ten drags. Nine drags had complete pairs of samples both inside and outside long intervals. The tenth had no long intervals and remains in the [activity data](flow-activity.csv).

For each qualifying drag, divide the rate inside long intervals by the rate outside, then take the median of the nine ratios. The sum of thread cycles per microsecond fell to **79.5%**. The busiest thread per sample pair reached **107.3%**. That thread can change between samples. The median command acknowledgement time was **100.2%** and the 95th percentile was **115.7%**. The slowest single reply took 9.148 ms. This is compatible with fewer threads doing useful work in parallel. It cannot distinguish guest computation, lock contention and emulator bookkeeping, or say when iOS acted on the input.

## Does restricting just the application CPUs help?

For the [24 Settings launches](../phone/results/locality.csv), placing only the eight application CPU threads on the 96 MiB group left other emulator threads under Windows scheduling. All 24 taps reached recognizable content and a confirmed scroll. Six attempts per row, seconds from press, medians rounded to the nearest millisecond.

| Boot | CPU placement | First change | Recognizable list | Confirmed scroll |
| --- | --- | ---: | ---: | ---: |
| 1 | Whole process | 0.914 | 4.375 | 5.171 |
| 1 | Application CPUs | 1.000 | 4.491 | 5.291 |
| 2 | Whole process | 0.879 | 4.184 | 4.977 |
| 2 | Application CPUs | 0.879 | 4.150 | 4.944 |

The result flipped direction between boots. The pooled median content times were 4.299 and 4.270 seconds. A 29.5 ms difference in a four-second launch is insufficient reason to change defaults.

The final 16 drags found 229 more long intervals. Of their combined 24.262 seconds, 24.012 seconds (99.0%) elapsed before the next display request. Away from the top, whole-process vs application-only placement gave 0 vs 2 long gaps on boot one and 85 vs 35 on boot two. The worst single gap in the application-only tests lasted 409.3 ms. The cache clear count stayed constant through those drags. At the top, the two placements gave 52 vs 55 gaps in total. This variation warrants more repetitions with simultaneous host load measurements.

## Repeat the test

Use the [stage build and capture instructions](STAGES.md) with the native patches at `783c2ea` and measurement tools at `3e85e38`. The local x64 test executable had SHA-256 `20e5a692f6c695b73c9739b3718157cf9ec6bf4c3b500f3e9849da9e1a44973f`. Compact records, fixed lookup off, Standard graphics, 860 × 1864, 60 Hz, 4 GiB guest, 8 application CPUs plus SEP and 2 GiB translation cache. Start with unrestricted Windows scheduling. Digit 0 restores that placement, 1 restricts the process and 4 restricts only the application CPU threads. Each series restores the incoming placement.

1. On boot one, run top `1001`, inset `0110`, then top `11` at 480 ms. On boot two, run inset `1001`, top `0110`, then top `11` at 480 ms. Add `--activity` to these three series on boot two only. Use 500 ms unless specified. Use `--settle 130 --warmup` for the first series on each boot and `--settle 0` after it.
2. On the same boots, follow the [tap protocol](../phone/PHASES.md) with a separate warm-up, `--phases --settle 0` and orders `144141141441` and `411414414114`.
3. Finish each boot with two more series of 500 ms drags and no activity sampling. Use inset `1441` then top `4114` on boot one and inset `4114` then top `1441` on boot two.

The [drag data](flow.csv) and [timing breakdowns](flow-gaps.csv) use `flow` for step 1 and `locality` for step 3. The label `even` means 480 ms starting at the top. Count gap-free drags from the drag data. Exclude warm-ups. To reproduce the time share, sum `before_request_us` for the `flow` rows, then divide by the sum of `duration_us` over those same rows.
