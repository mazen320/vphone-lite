# Do relaunches repeat the same forward branches?

**About a quarter of eligible user-mode block visits during app relaunches left through existing side exits. During Orbit that share was 37–43%.** See the [full counts](#repeated-app-counts) and [game trials](#does-the-same-pattern-appear-during-a-game).

The first developer probe measures how often a conditional exit that dominated one workload is taken again during the next. It covers user-mode ARM64 execution across the guest, including background work. It does not estimate elapsed time saved.

18 December 2026 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · Windows 11 x64 · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache · 96 MiB L3 group · Compact developer builds with the three-exit default

## How the counts work

The [probe](../../native/edge-coverage.patch) samples approximately one in 1,024 eligible user-mode translation blocks at translation time. A selected block receives an entry counter and a counter for each eligible conditional exit, up to five. Ordinary unsampled blocks receive no extra generated instructions. Each virtual CPU has private counters. After pausing, the monitor sums them across the application CPUs, excluding SEP. It reports totals only. The implementation stores neither guest addresses nor instruction bytes in the counter table.

A candidate exit must be a forward conditional branch or fall-through that uses a direct jump on the same page. Calls, backward jumps, unchecked lookups and cross-page branches do not qualify. An entry count includes the other outcomes, including exceptions. With at least 32 entries and 95% taking one eligible exit, the probe predicts that exit for the next window. Each window scores the previous predictions before learning new ones.

- **Coverage** is the fraction of sampled entries in the next window that had a prediction.
- **Accuracy** is the fraction of those predicted entries taking the predicted exit.
- **Hit share** is successful predictions divided by all sampled entries in that window.
- **Concentration** matters. Divide `top` by `entries` to see how much one sampled block contributed.

Entry counts weight hot loops heavily. A large number of visits to a few blocks is weak evidence for other code. Use multiple independent boots to change the cohort. The measurements concern one branch at a time. They cannot establish a stable chain of several blocks, how much work spans a branch, or the share of total CPU time.

## Verify the probe before testing iOS

In MSYS2 CLANG64 build the [native pair](../../native/README.md) with `LITE_BUILD_EDGES=1`. The [standalone ARM64 test](../tcg/edge_guest.py) runs as part of that build. It starts with an EL1 handshake and executes 262,144 conditional guards in EL0, each visited 40 times in each of four windows. The second window repeats the first, the third reverses every branch and the fourth repeats the new direction. The test checks each guest checksum and expects 100%, 0% and 100% accuracy. A 1 GiB translation cache keeps all three paths for each guard resident. An earlier 256 MiB trial cleared the cache during the reversal and the probe rejected that comparison.

## Run the phone test

1. Use a dedicated [test phone](README.md) with the verified native build. Set `VPHONE_LITE_EDGE_COVERAGE=1` for this launch only. Select Compact and keep the ordinary three-exit setting. Confirm the process, phone, input positions and placement. The probe adds about 770 KiB per virtual CPU and some translation and execution work. Do not use this run for latency comparisons.
2. Run [tap.py](tap.py) with the usual arguments and `--order 0000 --edges`. It briefly pauses and resumes the guest after the warm-up and each complete cycle. A cycle includes going Home, terminating the app, tapping its icon, waiting for recognizable content and attempting the first action. It also includes idle time and checks between cycles. Run each app separately.
3. Use `python -B tests/phone/edges.py --cycles private.json --out aggregate.json` for one app. Four complete cycles give three overlapping comparisons. The first cycle supplies training for the second. A cleared translation cache invalidates both windows crossing that boundary. Unconfirmed content or input prevents scoring the series. Individual reports contain a local session tag. Keep them private.
4. For a different workload, capture three marks with `python -B tests/phone/edges.py --vm $vm --checkout $checkout --out start.json`, using fresh paths before, between and after two repeats. Score with `python -B tests/phone/edges.py --compare start.json train.json score.json`. The probe rejects stale marks, an exhausted 16,384-row table or a cache clear between these marks. Begin a fresh session if the table fills.

## What the samples got wrong

On two boots we ran four complete relaunch cycles per app after calibration and warm-up. All 24 measured cycles reached recognizable content and confirmed the first interaction. The first Settings calibration attempt on boot 1 stopped with insufficient detail before collecting data. A later screen check showed Wallet. We unlocked the phone, verified Settings and repeated calibration. We now check the frontmost app response before interacting with a calibration target.

**The samples are too concentrated for an overall performance estimate.** The table shows medians of three consecutive held-out windows per app and boot, calculated independently from the [reduced counters](results/edge-samples.csv). Hit share counts successful predictions per sampled entry. Largest block counts visits to a single sampled block as a fraction of all sampled visits. Forward includes all eligible forward exits, even ones with no prediction.

| Boot | App | Active sampled blocks | Accuracy | Hit share | Largest block | Forward |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Settings | 993 | 99.49% | 1.01% | 57.51% | 2.25% |
| 1 | Calendar | 1,148 | 99.96% | 2.55% | 22.43% | 23.39% |
| 1 | Notes | 1,090 | 99.97% | 2.53% | 20.71% | 27.72% |
| 2 | Settings | 1,120 | 98.82% | 58.16% | 48.89% | 60.67% |
| 2 | Calendar | 1,215 | 98.73% | 55.23% | 48.75% | 61.88% |
| 2 | Notes | 1,158 | 98.76% | 58.99% | 51.07% | 62.18% |

The cache cleared between Settings and Calendar on the first boot. The Calendar baseline changed accordingly. No comparison spans the clear. The two independently sampled boots are consistent with a few busy loops distorting the estimate. They do not identify which loops were selected. Even millions of visits to one block provide only one observation of its inclusion in the sample.

The two emulator processes peaked at 8,404 and 8,503 MiB resident through the last check before shutdown. In a five-minute subset of the second boot, minimum available Windows RAM was 23,084 MiB and minimum commit headroom was 7,200 MiB. The paging counter was unavailable. Both boots shut down normally. These are diagnostic runs on a 64 GB machine with ample physical memory.

## Count every eligible block

The [second probe](../../native/entry-census.patch) counts every eligible EL0 block visit in this instrumented execution. This removes the random selection of blocks. It adds host instructions to every counted block and can change cache occupancy, guest timing and scheduling. It does not identify hot blocks or measure predictability. The five counters per CPU occupy unused slots in the existing diagnostic array. They track visits and four distinct ways to leave the block.

- **Taken** is a terminal conditional branch to a higher address on the same page.
- **Fall-through** is the sequential path after a terminal conditional, including a loop exit.
- **Side** is a taken forward conditional deferred by the translator while it continued along the other path. These exits have direct jump slots.
- **Backward** is a terminal conditional branch to the same or a lower address.
- **Other** is the remainder. It includes indirect branches, calls, unconditional jumps, cross-page paths, exceptions and other endings.

The first three together count forward exits. The categories describe block visits. They do not count every ARM64 instruction or compare its cost.

Run `python -B tests/tcg/edge_guest.py $candidate --census` to check all categories. The four large windows each executed 20,971,560 visits with exactly 10,485,760 conditional exits. With the long-block setting back at three, a small loop exercised 80 backward exits, 40 fall-throughs and either 40 or zero taken side exits in each window. These counts and the guest checksums must agree.

Use the same build option and phone setup as above. Set `VPHONE_LITE_EDGE_COVERAGE=all` before launch. Replace `--edges` with `--census` and use `--order 000`. Export each app with the same `edges.py --cycles` command. Each complete cycle gets its own result. If the translation cache clears during the interval, the export flags the interval and resumes at the new baseline.

## Repeated app counts

The full counts were more consistent across boots than the sampled forward shares. We opened each app three times per boot after calibration and warm-up. All 18 relaunches reached recognizable content and responded to the next action. Neither boot cleared the translation cache during these windows.

The table gives median percentages of eligible user-mode block visits across three full cycles. We calculated each column separately, including the combined forward share. See the [18 individual cycles](results/edge-census.csv).

| Boot | App | Taken | Fall-through | Side | Backward | Other | Combined forward |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Settings | 1.62 | 12.50 | 25.80 | 12.21 | 48.08 | 39.87 |
| 2 | Settings | 1.58 | 12.47 | 25.39 | 12.83 | 47.69 | 39.81 |
| 1 | Calendar | 1.59 | 13.83 | 25.37 | 11.71 | 47.72 | 40.56 |
| 2 | Calendar | 1.63 | 13.84 | 25.31 | 11.51 | 47.62 | 40.82 |
| 1 | Notes | 1.57 | 13.82 | 26.54 | 12.16 | 45.91 | 41.93 |
| 2 | Notes | 1.57 | 13.77 | 26.37 | 12.56 | 45.77 | 41.72 |

A terminal taken branch to a higher address accounted for less than 2% of visits. Existing side exits accounted for about one in four. Before changing the block length again, measure the cost of leaving through these already linked exits, including register synchronization and the path into the next block. Compare against [the five-exit results](EXITS.md). The counts alone give no estimate of potential speedup.

## Does the same pattern appear during a game?

After the second full-count boot's app tests, we played five [Orbit rounds](../games/Orbit/README.md#replay-a-round-from-windows). We kept the guest display at 60 Hz and changed the app's requested rate. The first round was hands-off after the start tap. The four active rounds each sent 13 scheduled switches. We checked the HUD after each round. The process peaked at 8,427 MiB resident during this boot through the last check before shutdown.

| Input | Requested rate | Score | Eligible visits | Side | Combined forward | Presentation calls | p95 gap | Worst complete gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hands-off | 60 | 10/20 | 567 M | 37.30% | 49.00% | 1,440 | 18.09 ms | 22.97 ms |
| Active | 60 | 20/20 | 592 M | 37.16% | 48.95% | 1,439 | 18.28 ms | 23.41 ms |
| Active | 120 | 20/20 | 772 M | 42.74% | 53.42% | 2,869 | 9.78 ms | 15.05 ms |
| Active | 120 | 20/20 | 934 M | 39.01% | 49.71% | 2,868 | 9.88 ms | 21.35 ms |
| Active | 60 | 20/20 | 483 M | 39.42% | 50.56% | 1,438 | 18.38 ms | 28.38 ms |

The [individual results](../games/Orbit/visits.csv) cover 24 host seconds per round from just before the first tap. Add `--frames --census` when using the replay tool. The game reported 60.0 or 120.0 callbacks per second in each case and zero gaps over 50 ms. There were zero complete Vulkan presentation intervals of 50 ms or longer. On the hands-off round, the time to the first complete call start was 51.496 ms. That boundary is separate from the complete intervals.

Side exits represented a higher fraction of these visits than during the relaunch cycles. The counts include background execution across iOS. Orbit is a light Core Animation game. These diagnostic trials cannot establish 120 distinct frames per second, performance in 3D games or a speedup over another build. See [the earlier test without the CPU counters](../games/README.md#orbit).

## Counting short guards

Could we replace some conditional jumps with a conditional move? The [short guard probe](../../native/short-guard.patch) measures how often the translated code encounters one particular pattern. In a user-mode translation block, a `CBZ` or `CBNZ` branches forward eight bytes over a single immediate `ADD` or `SUB` that leaves flags unchanged. The branch source cannot be the zero register, and neither arithmetic operand may be the stack pointer. The branch must have a deferred exit and the translator must reach its destination naturally on the same page.

For each eligible block visit we count at most the first matching guard. The four counters distinguish a 32-bit or 64-bit comparison and whether the branch skipped the arithmetic or fell through. Earlier exits, faults before the pair and blocks without a match go in `other`. The arithmetic width can differ from the comparison width. The diagnostic adds counters without modifying the guest branch or reading extra guest instructions.

Build with `LITE_BUILD_EDGES=1` and set `VPHONE_LITE_EDGE_COVERAGE=short` and `VPHONE_LONG_TB=3` at launch. The [standalone test](../tcg/edge_guest.py) with `--short-guards` checks both paths of both branch widths, an excluded flag-setting add and a block with two guards. It checks the arithmetic result as well as visit counts.

On a dedicated phone, follow the [Home Screen tap procedure](README.md#home-screen-tap-test) with `--short-guards --order 000`. Use `python -B tests/phone/edges.py --cycles <private-report.json>` after each app. The test briefly pauses the phone outside the measured actions. Each count covers a complete cycle including returning Home, termination, launch, first action and background user-mode work. A translation cache clear excludes the affected interval. Keep these diagnostic runs separate from speed measurements.

### Nine relaunch cycles

**Fewer than one in a million eligible block visits matched.** In [nine full cycles](results/short-guards.csv) we saw 7,836 matching comparisons in 16,644,637,661 visits, or 0.47 per million. The branch skipped the arithmetic on 6,791 of those visits. Every match compared a 32-bit register. Even a large speedup on this exact instruction pattern is unlikely to move overall launch time enough to justify a special translation. We left the generated path unchanged outside the diagnostic.

| App | Cycles | Block visits | Arithmetic skipped | Arithmetic executed | Matches per million visits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Settings | 3 | 5,694,909,336 | 3,079 | 464 | 0.62 |
| Calendar | 3 | 5,827,100,149 | 1,923 | 316 | 0.38 |
| Notes | 3 | 5,122,628,176 | 1,789 | 265 | 0.40 |

18 December 2026 · One instrumented boot on the [4 GiB developer setup](HEAD-TO-HEAD.md#repeat-the-comparison), 2 GiB code cache, version 3 renderer markers, wake timing off. All nine actions responded. No measured interval crossed a cache clear. Use `--phases --short-guards --order 000 --settle 0` on the three tap commands in that procedure. The local executable SHA-256 was `7fa57cbda793090e58e6f5bfb69db2607f81665fb52b7ba7c3c2327d7839175c`. Visit counts do not measure elapsed time or the frequency of all conditional branches.
