# Can Settings sustain 120 frames per second?

**No.** With 120 Hz advertised to iOS, the renderer encoded newly signalled frames **78.0 times per second** on average. The best second had 86. Of 3,741 intervals, 3,241 (86.6%) took longer than 8,334 microseconds. Changing the advertised refresh rate alone did not deliver stable 120 fps on this PC.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB RAM · GeForce RTX 3080 · 144 Hz desktop · emulated iPhone 16 · iOS 27.0.1 · private Compact engine

## Measured during Settings drags

We ran one boot per mode with two 12-second drags from the top of the list and two starting farther down. All 7,200 scheduled moves were sent. No second reached 120 first encodes in either mode. See the [per-second measurements](per-second.csv) and [per-drag presentation timings](encodes.csv).

| Guest mode | Start | First encodes | Mean per second | Range per second | Intervals ≥16.667 ms | Intervals ≥50 ms | Longest interval |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 60 Hz | Top | 2,044 | 85.2 | 57–90 | 119 | 28 | 110.683 ms |
| 60 Hz | Inset | 1,827 | 76.1 | 57–96 | 325 | 11 | 114.475 ms |
| 120 Hz | Top | 1,850 | 77.1 | 60–81 | 166 | 26 | 106.183 ms |
| 120 Hz | Inset | 1,895 | 79.0 | 72–86 | 332 | 1 | 51.184 ms |

The 60 Hz boot averaged 80.6 first encodes per second and had 39 intervals of at least 50 ms. The 120 Hz boot had 27, including 26 near the top. The lower count came mainly from the inset drags. [The timing of the pauses](TURNS.md#follow-up-with-display-command-timing) also depended on the direction of the gesture. With only one boot per setting, in that order, we cannot separate refresh mode from run-to-run variation.

A **first encode** is the renderer's first successful encode after a new frame signal. Total signals, first encodes, commits and presentation calls matched in each series. The renderer recorded zero redraws. Multiple signals can carry identical pixels. The counters can exceed 60 even in the 60 Hz mode. We did not measure physical scanout or the rate of distinct visible images.

The table uses the scheduled 12 seconds of each drag, including the time until the first encode. Divide the sum of `first_encode` by the number of seconds. Count intervals only between successive first encodes in the same drag. An interval crossing a second boundary belongs to the second in which it ends. Check `first_encode_silence_us` separately for silence at a drag boundary. The `updates_per_s` column in the drag file averages the renderer's periodic window statistics over a different time window.

## Repeat

1. Use the [build options from the bit-branch test](../phone/BITS.md) at a6c3bb7, including `LITE_BUILD_STAGES=1`. Keep the bit test off. Use the [Vulkan layer](README.md) and [version 3 recorder](STAGES.md) in the profiling shell. Set `VPHONE_LITE_STAGES=3`, `REIMS_VGPU_STATS=1` and `VPHONE_TB_SIZE=2048` for the test process.
2. Start the dedicated phone with the developer Compact executable, standard graphics, `-Mem 4G` and eight guest application CPUs plus SEP. Leave the normal toolbar on. Use 860×1864 at 60 Hz first. After shutdown, repeat with `-Extra @('-machine','gfx-modes=860x1864@120')` in the PowerShell invocation of the upstream script. Confirm `gfx-modes` on `/machine` with QMP `qom-get` on both boots. The override applies only to that launch.
3. Follow the [drag procedure](STAGES.md#measure-an-active-drag) with `--apps 0 --order 11 --seconds 12 --leg-ms 500 --clocked --frames --stages --warmup`. Run `--position top --settle 130`, then `--position inset --settle 0` per boot. The scored drags use the CPU group with 96 MiB of L3 cache. Keep the window visible and avoid screen captures during timing.
4. Run `python -B tests/frames/pacing.py hz60a-top.json hz60a-inset.json hz120a-top.json hz120a-inset.json`. Repeat with `tests/frames/export.py` for the per-drag report. Keep the source reports local.

## Separate visual checks

We restarted the 120 Hz test phone with its normal toolbar and confirmed the Home Screen in the guest output. After idle time iOS reported a locked device. Unlocking restored access. On another boot with `-NoBar` we watched the Windows window go from black to the Apple logo, lock screen and Home Screen. The service reported ready while the logo was still visible. The first mouse click did not visibly open Settings. A virtual touchscreen tap did, and swipes moved the list down to Apps and Developer.

We also used [Preview 4](https://github.com/mazen320/vphone-lite/releases/tag/v0.2.0-preview.4) with its original engine, standard graphics, 8 GiB guest, automatic 8 GiB cache and normal toolbar. The emulator's display output showed Home and the scrolled Settings list after touch input. We could inspect the Windows window directly only in the standalone test. All three visual checks were outside timed runs. They cannot establish the cause of an earlier black screen or verify every frame of the benchmarks.
