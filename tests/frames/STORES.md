# Do graphics register writes stall on the QEMU lock?

**The longest individual wait we measured was 57 µs.** All four long swipes from the top of Settings paused for 78–86 ms. Each pause included at least 65 ms without a new attempt to notify a graphics queue. Removing the measured lock wait would account for very little of that time.

The earlier [queue test](FIFO.md) showed that the display reader was already waiting for commands. We added [markers](stores.patch) where QEMU handles writes to the two graphics queue notification registers, before and after it acquires its global lock. This catches writes that might otherwise appear to arrive late in the renderer.

## All 24 trials

Each row summarizes four trials at the same start position. Compare the two rows returning at 840 ms. The shorter path holds still for 160 ms before moving. The three timing columns after the pause count show medians in milliseconds. The last column shows the single largest wait in microseconds.

| Start | Return time | Distance | Paused ≥50 ms | Worst gap | Longest time without an attempt | Display write starts | Maximum lock wait, µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 680 ms | 34% | 0/4 | 19.20 | 7.29 | 9.64 | 44 |
| Top | 840 ms | 34% | 0/4 | 24.88 | 10.02 | 13.13 | 56 |
| Top | 840 ms | 42% | 4/4 | 85.20 | 71.92 | 75.45 | 57 |
| Inset | 680 ms | 34% | 0/4 | 35.50 | 23.63 | 26.80 | 39 |
| Inset | 840 ms | 34% | 0/4 | 35.41 | 24.59 | 26.11 | 28 |
| Inset | 840 ms | 42% | 0/4 | 35.06 | 24.54 | 26.43 | 51 |

The [per-trial measurements](stores.csv) cover the worst complete interval between Vulkan presentation calls starting from 200 ms before to 160 ms after the scheduled return. The display write column shows how far into that interval QEMU began the write that woke the reader for the first display command. All 24 matches were unambiguous at microsecond resolution. We sent all 2,112 scheduled moves.

In the second long top trial an attempt started just 4 µs into the pause. The next attempt after its 5 µs follow-up arrived 71,689 µs later. Using only the first attempt would have hidden the delay. The longest quiet period includes both ends of the interval and counts attempts that returned to the CPU translator for recompilation. We do not assume the next write retried the same instruction.

For the four long top trials the sum of the waits for all overlapping writes was 94, 89, 3 and 86 µs respectively. This sum can count concurrent waits more than once. It includes marker overhead and host descheduling between measurements. A reported zero can be a wait below the rounding resolution. The probe cannot distinguish guest UI work, timer or interrupt delays, other locks or a virtual CPU waiting to run. The next comparison should time virtual timer deadlines, callbacks and guest acknowledgement against these quiet periods.

The [interrupt test](IRQ.md) follows the virtual timer and graphics interrupts through these quiet periods on another boot.

## Reproduction and limits

Use the [store measurement instructions](STAGES.md#measure-the-wait-for-the-qemu-lock) on a dedicated phone. The first attempt stopped before any trial when iOS locked after wake. We explicitly woke the phone, confirmed a stable unlocked state and collected the full series on the same boot. The runner now checks wake status. Shutdown completed normally.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache · 256-byte records · 96 MiB L3 group

The instrumented build includes the developer CPU changes, version 4 renderer and Vulkan timing layer. The compiler reported profile mismatches for changed functions. This single boot localizes a delay on one PC. It cannot establish a frame rate gain or physical display behavior.
