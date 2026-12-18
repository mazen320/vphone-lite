# Do sleeping CPUs take too long to wake?

**In six pauses of 68–84 ms, no application CPU accumulated more than 1.94 ms from first wake signal to completed wait.** Every long swipe from the top paused. All six shorter swipes that reached the same return time stayed below 50 ms. A short polling loop before going to sleep would consume CPU time with little measured delay to recover. We kept the existing wait behavior.

The [earlier CPU samples](EXECUTION.md) often landed in Windows code. This experiment measures one possible contributor, the time to resume an idle CPU after a wake signal, including reacquisition of QEMU's global lock. It cannot explain all the sampled Windows code.

## During the worst interval

The table covers the longest interval between host presentation calls near the return of each 42% swipe from the top. The total across CPUs can include overlapping waits. The maximum per CPU selects the largest sum for any one of the eight application CPUs. Each early kick arrived within 25 µs of entering the wait. The last column sums the delays from those early kicks to return across all eight CPUs.

| Trial | Gap (ms) | Completed waits | Longest wake (µs) | Max per CPU (ms) | Early kicks | Early delay (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 67.954 | 842 | 142 | 1.349 | 113 | 0.606 |
| 2 | 78.417 | 876 | 318 | 1.219 | 175 | 0.893 |
| 3 | 78.723 | 1,171 | 111 | 1.414 | 271 | 1.568 |
| 4 | 78.641 | 857 | 132 | 0.922 | 157 | 0.944 |
| 5 | 76.971 | 808 | 162 | 0.862 | 125 | 0.613 |
| 6 | 84.364 | 1,003 | 202 | 1.936 | 248 | 2.900 |

All 5,557 completed waits in these gaps had a matching kick. The six longest intervals between first encodes followed the same pattern, each within 0.1 ms of the corresponding presentation gap. See the [36 individual trials](wakes.csv).

## Fixed windows around the scheduled return

For a fair comparison between pauses and short intervals, the last three columns use the same 120 ms window on every gesture, from 80 ms before the scheduled return to 40 ms after. We sent all 3,168 moves.

| Start | Distance | Hold (ms) | Median worst gap (ms) | Gaps ≥50 ms | Completed waits | Longest wake (µs) | Wakes ≥1 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 34% | 0 | 15.66 | 0/6 | 14,606 | 226 | 0 |
| Top | 34% | 160 | 15.86 | 0/6 | 15,907 | 1,375 | 1 |
| Top | 42% | 0 | 78.53 | 6/6 | 9,908 | 318 | 0 |
| Inset | 34% | 0 | 34.02 | 0/6 | 11,251 | 209 | 0 |
| Inset | 34% | 160 | 35.02 | 0/6 | 12,082 | 239 | 0 |
| Inset | 42% | 0 | 34.13 | 0/6 | 11,907 | 378 | 0 |

The [native timer](../../native/wake-time.patch) samples the Windows performance counter at wait entry, on the first successful attempt to record a kick before broadcast, and when the condition wait returns with the lock held. Concurrent kickers race to record once per wait. A kick may coincide with a return it did not cause. The [reader](wakes.py) assigns the whole delay to the window in which the wait finishes. A later return is outside the count even if the wait began inside the window. Missing kicks count as unmatched. The reader excludes SEP and rejects overwritten records. The benchmark exports aggregate timings without absolute clock values.

## Repeat the test

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

Build the [developer pair](../../native/README.md) with `LITE_BUILD_WAKE_TIME=1` and `LITE_BUILD_STAGES=1`. With the wake option the native tests boot a four-CPU ARM fixture, check its arithmetic result, and verify a recorded wake on the computing CPU after it enters its wait loop. The timer reserves a 64 MiB ring area plus headers only when explicitly enabled at runtime. Keep it out of normal memory and speed comparisons.

Use the [4 GiB developer configuration](../phone/HEAD-TO-HEAD.md#repeat-the-comparison) with a 2 GiB code cache, eight application CPUs plus SEP, the 96 MiB L3 group, Standard graphics and the Vulkan layer. Enable version 3 markers and the wake probe before launching. The tested local engine SHA-256 was `85779e4dfcee150ffb881911349c777f93ea3a6c11e1ec14577cf16c16f98b5c`. Wait until setup is complete, at least 130 seconds after startup, then unlock the dedicated phone and use the helper checkout matching 0.5.50.

```powershell
$env:VPHONE_LITE_STAGES = '3'
$env:VPHONE_LITE_WAKE_TIME = '1'
# Launch the dedicated test phone after setting these variables.
python -B tests/frames/boundary.py --vm $phone --checkout $source --delay --wakes --stages --repeats 6 --out local-wakes.csv
```

This is one instrumented boot. The translation cache cleared once between the pre-test and post-test samples. We cannot locate that clear within the sequence or infer physical frame delivery from these calls.
