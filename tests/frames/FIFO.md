# Is the display reader late?

**The reader woke promptly on this PC.** On six long swipes from the top of Settings, the median worst gap between presentation calls lasted 80.3 ms. The first wake request for the display queue arrived 70.6 ms into the gap. The median delay from that request to a complete command read was **8.5 microseconds**. Polling more often in the host display reader would have little scope to recover those missing milliseconds.

18 December 2026 · Ryzen 9 9950X3D · Windows 11 x64 · 64 GB · RTX 3080 · NVMe SSD · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics

The [follow-up on graphics register writes](STORES.md) covers the time before these wake requests, including acquisition of the QEMU lock.

## Matched returns

The two 840 ms gestures return to the same finger position at the same time. One starts with a stationary 160 ms press, then moves up and down 34% of screen height. The other moves immediately over 42%. Each trial has another 440 ms of motion after the return. The [complete series](fifo-paired.csv) includes the original short swipe as a third control.

All times below are medians in milliseconds. Each row has six trials. For each trial we choose the worst complete interval between Vulkan presentation calls that starts between 200 ms before and 160 ms after the scheduled return. We count trials with an interval of at least 50 ms. The next columns measure the time from the start of that interval until the first observed event of each type. Dependency time starts when the reader has a complete display command.

| Start | Distance | Hold | ≥50 ms | Worst gap | Any queue wake request | Display wake request | Display read | Dependency time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 34% | 0 | 0/6 | 18.65 | 7.64 | 10.31 | 10.31 | 7.70 |
| Top | 34% | 160 | 0/6 | 17.98 | 4.98 | 8.10 | 8.10 | 7.90 |
| Top | 42% | 0 | 6/6 | 80.29 | 67.36 | 70.59 | 70.60 | 8.38 |
| Inset | 34% | 0 | 0/6 | 34.40 | 21.64 | 26.53 | 26.53 | 7.14 |
| Inset | 34% | 160 | 0/6 | 34.96 | 25.83 | 27.09 | 27.09 | 7.27 |
| Inset | 42% | 0 | 0/6 | 32.07 | 22.88 | 24.28 | 24.29 | 7.53 |

In all six long top intervals the reader had entered an empty-ring wait before the interval began. The longest time from the first display wake request to a full read was 12 µs. Indirect execution commands also arrived late, at a median 70.20 ms. All six had a long interval between first encodes of newly signalled frames. These observations narrow the [earlier command timings](COMMANDS.md). They do not identify when the guest wrote the shared memory or prove the physical GPU was idle.

Trial five's 77.96 ms pause occurred during a swipe with zero completed guest block reads, writes or flushes, including about 650 ms of settling. The other five included storage activity. A faster drive cannot be assumed to remove this delay. The counters omit Windows paging and unrelated host disk traffic.

## Change the return speed

We kept the same 480 ms outward movement over 48% of the screen. We varied only the return speed, then continued upward for 440 ms at one screen height per second. All times below are medians in milliseconds. The start column measures the offset of the worst interval from the scheduled return. A negative value means the gap began before the scheduled return. Rows include all six trials even if they had no long interval.

| Start | Return speed in screens/s | Return at | ≥50 ms | Worst gap | Gap start offset | Longest stretch without FIFO events |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 0.5 | 1440 | 6/6 | 76.79 | −150.18 | 63.51 |
| Top | 1 | 960 | 6/6 | 80.42 | −63.99 | 66.55 |
| Top | 2 | 720 | 2/6 | 25.64 | +35.46 | 12.37 |
| Inset | 0.5 | 1440 | 0/6 | 32.83 | +77.52 | 22.95 |
| Inset | 1 | 960 | 0/6 | 27.05 | −54.15 | 17.28 |
| Inset | 2 | 720 | 6/6 | 57.41 | +0.76 | 45.90 |

The [speed trials](fifo-speed.csv) show why a shorter or faster benchmark can be misleading. Slowing the return moved the pause earlier relative to the endpoint. At twice the speed, four of the six top trials had no long interval in the window. All six inset trials gained one or more. The same trials crossed the threshold on first encodes too. We sent all 3,996 move targets in this series and all 3,168 in the matched series.

Keep both positions and the original 12-second tests when evaluating a fix. Compare guest CPU work, timer delivery and waits in the interval **before** the graphics requests resume. Look for a position-dependent workload. The direction change alone cannot explain the [earlier shifted-turn test](BOUNDARY.md).

## Procedure and the incomplete series

The [test build](https://github.com/mazen320/vphone-lite/tree/3f515c5/tests/frames) used stage version 4 with the Vulkan timing layer and frame statistics enabled. The same developer executable ran all three series on one boot with 4 GiB guest RAM, a 2 GiB translation cache, 256-byte compact records, three forward exits and eight application CPUs plus SEP. Windows kept the process on the 16 hardware threads sharing 96 MiB of L3. The experimental PC, interrupt and linked-exit changes stayed off.

We waited two minutes from emulator start. The first [delayed series](fifo-delay.csv) stopped after 31 of 36 planned trials when the host reader could not get two identical copies of the entire ring. The 31 captured trials included 2,724 moves without a skip. All five completed 42% top trials had a long interval. So did one of the six delayed short inset trials. We retained these observations separately. The phone remained running.

We changed the host reader to freeze the end cursor and verify only slots in the requested range. It still rejects incomplete or overwritten events. We ran the entire delayed series again, then the speed series. Follow the [version 4 capture procedure](STAGES.md#time-the-command-reader-on-short-swipes) to repeat both. Each series opens Settings and includes one warm-up before timing. No launcher defaults changed.

The marker clock measures host events. The display may combine requests, reuse pixels or receive more updates than the monitor can show. Neither a complete command read nor a presentation call establishes a new visible frame. An interrupted trace writer may finish late. Keep unmatched sequences separate. The repeated trials describe one machine and one boot.
