# Timing a real launch with the memory lookup on and off

**Keep the new lookup experimental.** With the larger cache group selected, Settings reached recognizable content in 4.464 seconds with direct lookups. It took 4.080 and 4.298 seconds with the feature off. Under ordinary Windows scheduling, whether the change looked faster depended on which control boot we used.

17 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50

## What a user would see

We tapped the Settings icon 12 times per boot, with a separate warm-up. All 36 measured taps reached the list and confirmed a scroll. These are medians in seconds from the first touch command, six attempts per cell. Values ending in half a millisecond round up. The [108 interval records](results/phases.csv) include the cumulative and per-phase numbers for each launch.

| Boot | CPU placement | First change | Recognizable list | Scroll confirmed |
| --- | --- | ---: | ---: | ---: |
| Control | Windows | 1.101 | 4.724 | 5.516 |
| Control | 96 MiB L3 | 1.038 | 4.080 | 4.874 |
| Direct | Windows | 1.164 | 5.038 | 5.832 |
| Direct | 96 MiB L3 | 1.121 | 4.464 | 5.259 |
| Control repeat | Windows | 1.112 | 5.733 | 6.525 |
| Control repeat | 96 MiB L3 | 1.014 | 4.298 | 5.092 |

With the larger cache group, the direct lookup took **9.4% longer** than the first control and **3.9% longer** than the second. With Windows scheduling, it took 6.6% longer than the first control and 12.1% less time than the second. A single before-and-after comparison would miss that reversal.

Host conditions changed during the repeat. Windows reported about 19,000 MiB of commit headroom shortly after boot and about 8,000 MiB during the taps. We retained the entire run. Control boot medians differed by 1.009 seconds on the full CPU mask. This is too much variation to attribute a small change to one instruction sequence.

Within each boot, selecting the larger L3 group shortened time to content by 13.6%, 11.4% and 25.0% respectively. CPU placement remains useful on this particular processor. No run here establishes the [30% goal](../../ROADMAP.md). The [standard engine comparison](TAPS.md) used a separate build and no Vulkan layer.

## Where launch time went

For each launch, divide the time from the first screen change to content by the time from the press to content. The median was **76.8%**. This is the interval to investigate first. Separate counter readings around that interval gave these medians.

| Boot | CPU placement | Elapsed s | All application CPU threads, CPU s | Average cores | Complete presentation calls | Inside calls, ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Control | Windows | 3.643 | 8.05 | 2.21 | 173.5 | 34.34 |
| Control | 96 MiB L3 | 3.074 | 6.97 | 2.21 | 181 | 25.38 |
| Direct | Windows | 3.903 | 8.33 | 2.15 | 168 | 34.86 |
| Direct | 96 MiB L3 | 3.334 | 7.43 | 2.23 | 184.5 | 26.00 |
| Control repeat | Windows | 4.569 | 11.91 | 2.38 | 155 | 47.55 |
| Control repeat | 96 MiB L3 | 3.441 | 10.04 | 2.17 | 170 | 39.72 |

Averages of about two active CPU cores do not establish how much work can run in parallel. The counters include guest background work and screen sampling. Work can migrate among threads, and the busiest thread can change. We need separate timings for translated execution, translation misses, waits and renderer work to find the limiting task.

The visual milestones use screen sample times. CPU and presentation readings follow detection. Each column is aggregated separately. A call that crosses a phase boundary can be excluded on both sides. A short time inside complete calls cannot rule out a graphics stall. The [20 timed drags](../frames/TURNS.md) show exactly where to look during scrolling.

## Reproduce

1. Build the [developer-only variant](../../native/README.md#memory-indexing) from [f34971c](https://github.com/mazen320/vphone-lite/tree/f34971c). Use the [same binary](../tcg/FIXED.md#reproduce) on each boot. The control has the same compact translation records and 96 KiB per CPU of extra table storage reserved even with the switch off. The [independent ARM tests](../tcg/FIXED.md) separate table capacity from instruction selection.
2. Select Compact with the additional indirect call cache, metadata and branch experiments off. Use 4 GiB guest RAM, eight application CPUs plus the SEP, a 2 GiB translation cache, Standard graphics, frame logging and [Vulkan timing layer version 2](../frames/README.md). Use the same 860 × 1864 phone. Leave all 32 host threads available at startup.
3. Use `VPHONE_LITE_FIXED_TLB=0`, then `1`, then `0`, restarting between runs. Verify `Lite TLB mode` in `info jit`, the CPU count, cache capacity and guest memory. We observed the setup and migration service reporting ready roughly 29, 39 and 51 seconds after process start. This is a polled service milestone.
4. After readiness, run the [instrumented tap test](README.md#where-the-launch-time-goes) with `--phases --settle 130 --order 011010010110`. Use your own icon location. A zero keeps the initial mask. A one temporarily selects the 16 threads of the larger cache group. The test terminates Settings between launches. OS caches can stay warm. Screen sampling, the scripted gesture and its 350 ms hold affect the results. The scroll confirmation measures a completed interaction.
5. Export the CSV with `python -B tests/phone/phases.py direct-control.json direct-on.json direct-repeat.json`. The filenames identify the three sessions. The second control repeated the launch test only. The first two boots also ran the same scrolling tests.

## Separate memory check

All three boots shut down normally. Before shutdown on each boot, the highest observed process working sets since launch were 8,256 MiB, 8,327 MiB and 8,306 MiB respectively. A working set includes shared pages. It cannot predict the experience on a PC with less memory.

After the last set of taps, we tested the [Windows memory recorder](README.md#check-memory-on-a-16-gb-pc) on the repeat boot. The 100-second smoke test collected 21 samples. Windows reported 64,580 MiB of visible RAM. Available physical memory fell from 24,482 to 18,701 MiB. System commit headroom fell from 8,896 to 1,897 MiB while the emulator's private committed memory went from 5,833 to 5,646 MiB. The system page-read counter was unavailable. We cannot quantify hard faults or attribute the slowdowns to paging.

During this separate check we started two rounds of `measure.py --apps 2 --order 00 --settle 0 --seconds 12 --clocked --position inset --frames --jit --arena`. Both rounds detected Settings and Calendar and reported no termination error. Window updates dropped from 38.18/s to 15.18/s and p95 presentation intervals rose from 90.79 to 224.71 ms. Each drag sent all 900 moves. The memory trace ended before the second drag finished. This workload uses launch requests and ordinary CPU placement. It is excluded from both the tap and the 20-drag comparisons.

This checks recording under load on one 64 GB desktop. The [hour-long tests on physical 16 GB PCs](../../ROADMAP.md) remain outstanding.
