# The long gap on the way back to the top

**Across eight 12-second drags from the top of Settings, all 88 scheduled returns to the starting finger position overlapped a presentation gap of at least 50 ms.** None of the 96 turns at the other end did. This happens with both memory lookup modes and both CPU placements. It gives us a reliable place to investigate a pause.

17 December 2026 · Ryzen 9 9950X3D · 64 GB installed · RTX 3080 · Windows 11 x64 · iPhone 16 · iOS 27.0.1 · 860 × 1864 · Standard graphics · 4 GiB phone · 2 GiB code cache · eight application CPUs and the SEP

## Same movements, different starting positions

The [individual drags](fixed-tlb.csv) follow the tap tests on the first control and experimental boots. Both used the [same developer binary](../tcg/FIXED.md#reproduce). Control uses dynamic tables. Direct uses the embedded tables and the shorter memory lookup. Windows could use all 32 hardware threads. The large group restricted the process to eight physical cores with 96 MiB of shared L3.

Each row covers two 12-second drags. Rates and percentiles are means of the two per-drag values. The longest interval is the maximum. Gap counts are totals. The first eight rows use 500 ms in each direction.

| Start | Lookup | CPU placement | Window updates/s | p95 ms | p99 ms | Longest ms | Gaps ≥50 ms | At a turn |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Inset | Control | Windows | 68.6 | 33.35 | 65.90 | 76.2 | 43 | 25 |
| Inset | Direct | Windows | 62.3 | 39.63 | 68.62 | 79.4 | 62 | 22 |
| Inset | Control | Large | 78.4 | 25.24 | 33.74 | 91.2 | 4 | 1 |
| Inset | Direct | Large | 80.1 | 25.07 | 33.61 | 43.3 | 0 | 0 |
| Top | Control | Windows | 89.7 | 18.09 | 80.06 | 137.3 | 31 | 22 |
| Top | Direct | Windows | 88.9 | 17.57 | 93.36 | 140.3 | 31 | 22 |
| Top | Control | Large | 96.3 | 16.90 | 64.87 | 183.4 | 26 | 22 |
| Top | Direct | Large | 96.5 | 16.73 | 68.95 | 121.8 | 28 | 22 |
| Top, 480 ms | Control | Large | 97.8 | 16.54 | 53.95 | 121.8 | 23 | 17 |
| Top, 480 ms | Direct | Large | 98.4 | 16.55 | 64.65 | 87.9 | 26 | 20 |

The direct lookup had no consistent advantage. With large-cache placement, inset scrolling had zero long intervals for 24 seconds in one boot. The top-of-list problem remained. Under normal Windows scheduling, the same change increased the inset gap count by 19. Neither a higher mean rate nor a lower p95 guarantees smooth movement.

## Testing the timing of the turns

At 75 moves per second, a 500 ms leg spans 37.5 scheduled moves. Only the returns to the starting position fall on whole move slots. We repeated the top test with 480 ms legs, exactly 36 scheduled moves per leg. Both ends now align with the input schedule. Of 48 returns, 37 still crossed a long interval. None of the 48 turns at the other end did. The slightly faster gesture also changes the speed of the scroll. This is a diagnostic and does not replace the main test.

The [274 long intervals](fixed-tlb-gaps.csv) include 116 from the eight main top-of-list drags. Their median length was 78.49 ms. Across all 20 drags, 20,323 ms out of 20,375 ms of long intervals elapsed between the return of one Vulkan presentation call and the start of the next. That leaves substantial time to investigate guest updates, resource waits and graphics work before presentation. The trace cannot distinguish an intentionally unchanged frame from an unwanted pause. It also cannot establish what a monitor displayed.

All 20 drags together produced 20,230 complete presentation calls. The script sent all 18,000 scheduled moves. Acceptance of each event inside iOS was not measured. Both boots reported two code cache flushes at the start and end of each drag series. The table excludes incomplete boundary intervals. The largest first-call delay was 192.8 ms in a 480 ms test. The largest tail was 74.2 ms.

## Reproduce the comparison

Follow the [frame instructions](README.md). After app launch testing, use `--settle 0 --apps 0 --seconds 12 --clocked --jit --arena --frames` for each series. Clear the L3 checkbox before boot. Use this order on each boot, with a new output path for each series.

1. `--position inset --order 0110 --leg-ms 500 --warmup`
2. `--position top --order 1001 --leg-ms 500`
3. `--position top --order 11 --leg-ms 480`

Count turns strictly after each gap start and up to and including its end. A 12-second drag has 11 interior returns and 12 opposite turns at 500 ms. At 480 ms it has 12 of each. Only the finger position is scheduled. The list could bounce or stop moving earlier.

The [follow-up timing study](FLOW.md) tracked the host display path from the display request through presentation. Most of the delay preceded the display request. Compare the two directions with the same content visible. Keep both list positions in the benchmark and never count duplicate frames as smoother motion.
