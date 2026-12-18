# Where display commands arrive during a stall

The next display command reached the host FIFO reader late in most long intervals. Across 127 presentation gaps of at least 50 ms, **8.614 of 10.335 seconds (83.3%)** passed between the start of the previous Vulkan queue call and the first complete display command observed within its gap. This includes the previous queue call's own duration. Earlier queued work, thread scheduling and guest frame production all remain possible contributors.

18 December 2026 · same four iOS boots and settings as [the bit-branch launch test](../phone/BITS.md) · 144 Hz Windows display · 860×1864 at 60 Hz advertised to iOS · private Compact engine · 4 GiB guest

## Compare the switch

All 16 measured Settings drags ran for 12 seconds each. Each sent 900 move commands. There were no skipped targets. A turn marks the scheduled reversal of a 500 ms leg. The guest can process that motion later. The p95 and p99 columns average the individual drags' percentiles. Worst is the largest observed interval.

| Start | Bit test | Gaps ≥50 ms | Crossing a turn | Mean p95 | Mean p99 | Worst |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Top | Off | 52 | 44 | 17.28 ms | 77.56 ms | 131.09 ms |
| Top | On | 51 | 44 | 18.14 ms | 79.88 ms | 145.28 ms |
| Inset | Off | 2 | 2 | 25.28 ms | 33.56 ms | 71.70 ms |
| Inset | On | 22 | 15 | 29.90 ms | 43.80 ms | 93.23 ms |

The change did not consistently improve either workload. The off runs had 54 gaps in 96 seconds and the on runs had 73. Background CPU load varied across boots. In particular, 16 of the 22 inset gaps with the switch on came from bit2 alone. The results support keeping the prototype disabled.

The [return timing analysis](TURNS.md#follow-up-with-display-command-timing) shows how the 88 long intervals at the top turns line up with incoming display commands.

## Split the long intervals

All 127 gaps have a first-command offset. Only 79 had exactly one of each marker in chronological order, making a full breakdown possible. The other 48 contained two command reads and one completed dependency check. Their shorter spans are left blank. No attempt was made to guess which frame each event belonged to.

| Interval in the 79 ordered gaps | Total | Share of 6.621 s |
| --- | ---: | ---: |
| Previous queue return to complete command read | 5,459.144 ms | 82.5% |
| Check and wait for dependencies | 1,063.527 ms | 16.1% |
| Advance FIFO and push stamp | 0.034 ms | <0.01% |
| Dispatch through entry into display presentation | 44.740 ms | 0.7% |
| Previous queue call and remaining work up to next queue call | 53.166 ms | 0.8% |

The longest single dependency interval was 56.098 ms. Descheduling can happen during that interval. The next useful split is between time before the guest publishes the display command, backlog ahead of that command in the reader and time until the reader runs. Optimizing only the final swapchain call would leave nearly all the measured time untouched.

## Reproduce

On each of the [four boots](../phone/BITS.md), after Notes, run [version 2 of the stage probe](STAGES.md) with `--order 11 --apps 0 --settle 0 --seconds 12 --leg-ms 500 --warmup --clocked --frames --stages` first at `--position top`, then `--position inset`. Each series starts with an unscored warm-up. On bit4, two initial top warm-ups failed with no window frame updates. The emulator was running with a hidden display window. We restored the test window, verified the return of frame updates, and restarted the warm-up. No measured drags were replaced.

Use [commands.csv](commands.csv) for per-drag counts, including zero-gap drags. Use [command-gaps.csv](command-gaps.csv) for the intervals. Divide the sum of `first_command_us` by the sum of `duration_us` for the all-gap share. For the four separate spans, restrict the denominator and numerators to rows with a nonempty `before_command_us`. Rounding individual spans leaves a 5 microsecond difference between their sum and the duration of the 79 gaps. These are host timestamps. A queue call does not prove a visible change on screen.
