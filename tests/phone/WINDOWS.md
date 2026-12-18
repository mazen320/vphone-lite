# Direct Windows comparison with vphone-windows 0.5.50

On this Ryzen 9 9950X3D, Lite shortened time to recognizable app content by **19.3%** across six paired comparisons. All 60 relaunches and 60 first actions succeeded. The 30% reduction target remains open. During 48 seconds of scrolling away from the top of Settings, the number of Vulkan presentation intervals of at least 50 ms fell from **226 to 1**. At the top it barely changed, from **52 to 51**.

18 December 2026 · Windows 11 x64 · 64 GB RAM · RTX 3080 · 144 Hz desktop · Kingston NVMe · one emulated iPhone 16 · iOS 27.0.1 · 860×1864 at 60 Hz

## What differed

The control used the original application files from the [upstream Windows release](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.50), including the full QEMU executable and unmodified launch script. The comparison used the published [Preview 4](https://github.com/mazen320/vphone-lite/releases/tag/v0.2.0-preview.4) launcher’s `Runtime.StartPhone` method and its verified, stripped upstream executable. The developer engine and all experimental CPU patches were absent. Both used Standard graphics, 8 GiB guest RAM, eight application CPUs plus SEP and an 8 GiB translation cache.

Windows could schedule the control on all 32 hardware threads. Lite applied its default for this processor, keeping the emulator on the 16 hardware threads sharing 96 MiB of L3 cache. The masks were in effect before the warm-ups and stayed the same at each measurement check. The [boot reports](results/windows-boots.csv) include per-process placement, verified image sizes, JIT counters, memory and background load. Neither version cleared its translation cache during the four boots.

This compares the two default launch configurations on one PC. It cannot isolate the contribution of each difference. An [earlier placement-only experiment](APPS.md) found a similar improvement with identical executables. Other CPUs can have one shared cache or different Windows scheduling policies. The result does not establish a general Windows speedup.

## Relaunching from Home

Each row gives median seconds from icon press to recognizable content for five launches of each app. The last column counts successful first interactions, including scrolling Settings, opening Calendar Search and opening Notes More. Warm-ups and calibration were separate. See [all launch milestones and CPU counters](results/windows-launches.csv).

| Boot order | Runtime | Settings | Calendar | Notes | First actions |
| --- | --- | ---: | ---: | ---: | ---: |
| ref50a | Upstream | 5.245 | 3.514 | 3.813 | 15/15 |
| lite4a | Lite | 4.266 | 2.834 | 3.137 | 15/15 |
| lite4b | Lite | 4.187 | 2.833 | 3.139 | 15/15 |
| ref50b | Upstream | 5.241 | 3.591 | 3.889 | 15/15 |

Within each boot pair and app, divide the Lite median by the upstream median. The six ratios ranged from 0.789 to 0.823, with a median of **0.8068**. None reached 0.700. Over the 30 launches per runtime, total emulator CPU time from press through content fell from 405.34 to 308.36 CPU seconds. Sum `cpu_s` for the `change` and `content` rows to reproduce it. CPU seconds include simultaneous work on multiple threads.

The script terminated each app before tapping its icon. These are warm system relaunches after calibration. They do not measure installing an app, the first launch on a clean phone, or powering on iOS. On these four boots the first successful setup-status polls were roughly 34, 55, 38 and 36 seconds after process start. A ready service can precede a usable Home Screen.

## Scrolling Settings

Each row includes four 12-second drags at 75 scheduled moves per second. No moves were skipped across 14,400 targets. The p95 and p99 columns average the individual drags' percentiles. The longest complete interval and longest time to the first presentation call are separate. See [all measured drags](../frames/windows-drags.csv).

| Start | Runtime | Gaps ≥50 ms | Mean p95 | Mean p99 | Worst interval | Longest first wait |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Top | Upstream | 52 | 19.55 ms | 88.47 ms | 156.00 ms | 78.29 ms |
| Top | Lite | 51 | 16.93 ms | 69.60 ms | 110.60 ms | 172.57 ms |
| Inset | Upstream | 226 | 80.88 ms | 110.03 ms | 260.46 ms | 20.76 ms |
| Inset | Lite | 1 | 24.90 ms | 33.36 ms | 50.17 ms | 9.62 ms |

The top test still had frequent gaps at scheduled turns. Lite also had the longest initial wait in that test. In the inset test the first pair had 112 versus zero long intervals. The second pair had 114 versus one. Background work on the final upstream boot reached about 65% of system CPU during a two-second sample near the end of the inset series. That load could affect the last results. The first pair showed the same direction without a comparable spike.

These intervals measure starts of successive presentation calls. They exclude the incomplete intervals at the beginning and end, which are retained in the CSV. They cannot establish physical display cadence, distinct pixels or touch latency. See the [turn analysis](../frames/TURNS.md) and [separate 120 Hz experiment](../frames/PACING.md).

## Memory and the smaller guest

At the matched 8 GiB guest and 8 GiB cache settings, the four measured peaks were within 36 MiB of one another. Removing debug data saves space on disk. Memory use during this workload stayed close to upstream.

A separate trial used the Preview 5 package built at ef704a4. We gave the launcher's Automatic decision code **simulated** readings of 16 GiB total, 11,000 MiB available and 20,000 MiB free commit. It selected 4 GiB guest RAM and a 2 GiB cache and retained both when rechecking the live host. We passed the resulting plan to the launcher's normal start method, then verified the running VM. The emulator and real iOS ran on the same **64 GB PC** as before. No Windows memory limit was imposed.

| Boot | Guest / cache | Peak working set through sample window | JIT clears by end of testing |
| --- | --- | ---: | ---: |
| ref50a | 8 / 8 GiB | 15,700 MiB | 0 |
| lite4a | 8 / 8 GiB | 15,672 MiB | 0 |
| lite4b | 8 / 8 GiB | 15,696 MiB | 0 |
| ref50b | 8 / 8 GiB | 15,665 MiB | 0 |
| small5a | 4 / 2 GiB | 8,680 MiB | 2 |

The smaller configuration reached a later peak of 8,831 MiB through the final scrolling test. Both memory settings changed. The host also became very busy and the 320-second observation window covered different amounts of guest activity. The smaller configuration shows a feasible reduction on this host. It still needs physical 16 GB testing, longer sessions and checks for app reloads under pressure.

On small5a, all 15 scored relaunches and subsequent actions succeeded. Median seconds to content were 5.177 for Settings, 2.984 for Calendar and 3.136 for Notes. Two 12-second drags from the top had 27 long intervals. Two inset drags had none. These results are separate from the four-boot comparison.

Calendar needed two additional preparations on this boot. During the first warm-up, the host reached full CPU utilization. Calendar content took 9.418 seconds, and Search missed the confirmation deadline. A later visual check found Search open. We waited for the host to quiet down. The next warm-up failed to confirm content within 20 seconds. After closing Calendar before calibration, the warm-up passed and we ran all five measured attempts with unchanged deadlines. There were no scored attempts in either failed preparation. The smaller guest completed the remaining tests and shut down normally.

## Repeat on Windows

1. Use the same dedicated test VM, runtime version, machine, display settings and GPU driver throughout. Keep caches intact. Use the [timing layer](../frames/README.md) and enable `REIMS_VGPU_STATS=1` in both test processes. Leave CPU, cache and graphics overrides unset. Use an unrestricted shell.
2. Run upstream with `vphone.ps1 -VM` and the test folder. In Lite, choose Automatic memory and Standard graphics, leave the suggested CPU placement selected and enable the frame statistics checkbox. The 9950X3D is a special case for placement. Record what your processor actually uses. Run the four boots in the table order, shutting down normally between boots.
3. Confirm setup and migration, active CPU mask, guest memory, CPU count and JIT capacity. Start Settings testing around 180 seconds after emulator start. Run [the tap test](README.md#home-screen-tap-test) with `--phases --order 00000` separately for Settings, Calendar and Notes in that order. Settle only once. Check your phone's icon and button positions first. The all-zero order preserves each launcher's process affinity. The word `original` in the CSV means the harness made no CPU changes.
4. Next run [measure.py](README.md) with `--apps 0 --settle 0 --order 00 --seconds 12 --leg-ms 500 --warmup --clocked --frames` at `--position top` and then `--position inset`. Use [boot_state.py](README.md#confirm-which-emulator-ran) with the appropriate `--expect` after the final drag. Keep the phone visible. Check each result and shut down the test phone normally.
5. For the memory series, start [pressure.py](README.md#check-memory-on-a-16-gb-pc) with `--seconds 320` roughly two minutes after process start. These five-second samples cover a fixed window beginning before the first tap and ending during app testing. The process peak includes earlier memory use, up to the last sample. System page-read rates were unavailable. Separately, we sampled system busy time and subtracted emulator CPU time approximately every two seconds during testing. Background shares are estimates. The sampling windows include some preparation and shutdown time.
6. Export with [phases.py](phases.py) and [export.py](../frames/export.py). Keep source reports local. To check the paired ratios from the published reduced data, run the following at the repository root.

```powershell
python -B tests/phone/launches.py tests/phone/results/windows-launches.csv --pair ref50a lite4a --pair ref50b lite4b
```
