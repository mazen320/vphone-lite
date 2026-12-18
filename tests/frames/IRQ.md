# What happens to interrupts during a Settings pause?

**The virtual timer kept firing through all four long pauses.** The longest of the four included 69 ms without a graphics queue notification attempt. During that quiet period QEMU handled 106 timer callbacks. The latest callback missed its deadline by 1.48 ms of virtual time.

The [previous measurement](STORES.md) found that QEMU spent very little time waiting for its global lock at the graphics notification registers. We added a [separate probe](irq.patch) for the virtual timer on each application CPU and the shared graphics interrupt. The question was whether interrupts sat pending during that silence.

## Four gaps of at least 50 ms in 24 trials

We repeated the same six gestures four times on one boot. All 2,112 scheduled moves went through. Three long swipes starting at the top paused, as did one long swipe starting farther down. All four came from the 42% path returning at 840 ms. Neither 34% control produced a pause, including the one delayed to return at 840 ms.

| Trial and start | Gap (ms) | Quiet (ms) | Timer callbacks | Median late (µs) | Latest (µs) | Matched timer interrupts | Longest pending overlap (µs) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 inset | 81.47 | 69.43 | 106 | 161 | 1,482 | 89 | 257 |
| 2 top | 69.85 | 58.35 | 32 | 554 | 1,899 | 32 | 251 |
| 3 top | 81.36 | 68.66 | 48 | 615 | 1,908 | 47 | 154 |
| 4 top | 77.27 | 66.12 | 41 | 523 | 1,746 | 41 | 171 |

The last five columns cover only the quiet part of each gap. No new graphics interrupt was asserted during those four quiet periods. One earlier interrupt was accepted in the inset trial. We cannot time delivery for an interrupt that never arrived.

Across **all 24 fixed return windows**, the median of the per-window median callback errors was 354 µs. The maximum error was 2.53 ms. The longest observed pending overlaps were 466 µs for the timer and 428 µs for graphics. We saw no single interrupt wait that explains tens of milliseconds of silence. The cumulative effect of small delays and the time iOS spends processing an interrupt after accepting it remain open questions.

## Reading the data

Each trial has one [graphics write row](irq-stores.csv) and four [timing rows](irq.csv). Use one window per trial when counting moves and gaps. The windows overlap.

- `gap` covers the worst complete interval between Vulkan presentation calls selected around the scheduled return, from 200 ms before to 160 ms after it.
- `quiet` is the longest part of that gap without a new attempt to notify either graphics queue.
- `control` and `return` cover the fixed intervals [−200, −80) and [−80, +40) ms around the scheduled return. These windows include trials with and without a pause.

The callback error is the virtual clock reading at the callback minus the recorded timer deadline. We count callbacks with a recorded deadline. Reprogramming or canceling a timer can leave no callback. Intervals and pending times use the host performance counter. The two clocks measure different things.

For timer PPI 27 we match a rising edge to activation on the same CPU, canceling on deassertion. Graphics SPI 49 is pulsed and can activate on any application CPU. A matched wait needs both ends in the window and only one observed assertion pending. The overlap column also includes merged assertions and pending time across a window boundary, clipped to the window. An assertion before capture started is invisible. Each host callback schedules a separate graphics pulse. The dispatch overlap measures how long the observed queue stays busy. Dispatch times include only isolated callback and pulse pairs. Events lack a causal identifier, so a request already in flight at capture start can affect pairing. Empty maxima mean no eligible pairs.

The [Windows wait experiment](WAIT.md) tests whether reducing callback lateness changes pause frequency on two more boots.

## Reproduction

Follow the [interrupt measurement steps](STAGES.md#measure-virtual-timer-and-graphics-interrupts). The timing probes add work. This was one instrumented developer boot. Host activity varied and the first seven trials had higher aggregate CPU cycle rates. This experiment cannot establish a speedup or measure physical display timing.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache · 256-byte records · 96 MiB L3 group
