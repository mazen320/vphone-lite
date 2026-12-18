# Orbit on Windows with Lite Preview 6 and upstream 0.5.50

**Both versions scored 20/20 on all 12 measured rounds.** At the game's 120 Hz setting, Lite averaged 119.50 Vulkan presentation calls per second and upstream averaged 119.28. Lite's 99th-percentile interval was about 4% shorter in each pair of boots. The longest single interval was worse on Lite at 24.34 ms, compared with 21.39 ms upstream.

This is a small pacing difference in one lightweight Core Animation game. Both versions exceeded the 8.33 ms budget for 120 Hz. Presentation calls can repeat an image. These results cannot establish 120 distinct frames per second, touch-to-screen latency or performance in a 3D game.

## Three measured rounds per boot

Each row covers about 72 seconds. The percentile columns give the median of three round percentiles, in milliseconds. The worst, first and tail columns show the largest value across the three rounds.

| Boot | Runtime | Calls | Calls/s | p50 | p95 | p99 | Worst gap | First | Tail |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Upstream | 8,584 | 119.22 | 8.348 | 9.965 | 11.289 | 21.388 | 48.813 | 4.442 |
| 2 | Lite | 8,604 | 119.50 | 8.352 | 9.661 | 10.784 | 19.797 | 50.507 | 9.097 |
| 3 | Lite | 8,604 | 119.50 | 8.335 | 9.763 | 10.885 | 24.341 | 52.007 | 0.895 |
| 4 | Upstream | 8,592 | 119.33 | 8.360 | 10.120 | 11.335 | 21.352 | 50.455 | 7.744 |

Compare boot 2 with 1, then 3 with 4. Lite's p95 fell by 3.05% and 3.53%. Its p99 fell by 4.47% and 3.97%. The two pairs used the same physical PC. Three rounds within a boot share guest state and cache history. The sample is too small to predict the size of the difference on another machine.

- **During play**, neither version had a complete presentation interval of 50 ms or longer. The guest HUD showed 120.0 callbacks per second, a 10 ms p95 and zero callback gaps over 50 ms after every round, including warm-ups.
- **At the boundaries**, two measured Lite rounds and one upstream round waited at least 50 ms for the first complete call to start. The clock starts just before sending the first tap. A call may show idle content and the last game frame may arrive after the host stops timing.
- **Memory use** peaked at 8,461, 8,379, 8,328 and 8,486 MiB of resident emulator memory through the last check on each boot, respectively. These readings exclude other processes. The translation cache flushed once between checks on boots 2 and 4. The counters cannot locate the flush within a specific round. Testing under physical 16 GB memory pressure remains open.

## Same PC, reversed boot order

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz monitor · Kingston NVMe · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics

We used the original executable and launcher script from [vphone-windows 0.5.50](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.50) and the public [Lite Preview 6](https://github.com/mazen320/vphone-lite/releases/tag/v0.2.0-preview.6) launcher with its verified, stripped 0.5.50 runtime. The order was upstream, Lite, Lite, upstream. Both used a 4 GiB guest, 2 GiB translation cache and eight application CPUs plus SEP. We set `-Mem 4G` and `VPHONE_TB_SIZE=2048` on upstream to match Lite's smaller memory profile. We used the same dedicated phone and installed build of Orbit for every boot.

The control could run on all 32 hardware threads. Lite selected the 16 threads sharing 96 MiB of L3, its default placement on this CPU. See [executable sizes, placement and JIT counters](windows-boots.csv). The original and Lite programs have different packaging and CPU placement. The comparison cannot isolate either effect. No experimental translator, CPU profiler or branch counters were active. Both used the same [Vulkan timing layer](../../frames/README.md) and renderer statistics.

We waited about two minutes from process start before the first verification. The first control initially reported a locked phone when opening Orbit. We unlocked it and confirmed the game was visible before testing. We confirmed each new boot showed Orbit at its initial 60 Hz setting and tapped the app's rate control once before the warm-up. This requests 120 Hz in the app. It does not change the emulator's display mode.

On each boot the [runner](README.md#replay-a-round-from-windows) sent the start tap and 13 switches in each of four 24-second rounds. Run it with `--frames --toggle-rate` for round zero and `--frames` for rounds one through three, choosing a fresh output path each time. Check the HUD after each round. The [round table](windows-rounds.csv) retains warm-ups with `warmup=1`. The main results use only rounds one through three.

## Recheck the numbers

Filter the round table to `warmup=0`. For each runtime, divide total `calls` by total `elapsed_s` for an approximate rate. The elapsed time is rounded to milliseconds inside the input routine. The presentation timer brackets that routine. Each pair of complete consecutive calls contributes one start-to-start interval. We never join calls across rounds.

`first_ms` is the time from the start of the window to the first complete call's start. `tail_ms` goes from the final complete call's start to the window end and includes the call itself. Both are separate from the percentiles, maximum gap and `gaps_50ms`. See [the timing code](../../phone/presents.py) and [the separate CPU profiling rounds](../../phone/EDGES.md#does-the-same-pattern-appear-during-a-game).
