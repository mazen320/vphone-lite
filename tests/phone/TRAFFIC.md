# Register traffic on the way to usable app content

**About 16% of the samples inside translated code landed on stores to the emulated general registers.** In the [earlier launch tests](GENERATION.md) making new translations occupied only a few milliseconds. This follow-up looks at execution of existing translations. Sample shares cannot predict how many milliseconds an optimization will save.

18 December 2026 · Ryzen 9 9950X3D · 64 GB · Windows 11 x64 · RTX 3080 · iPhone 16 · iOS 27.0.1 · Preview 6 with the verified 0.5.50 engine · 4 GiB phone · 2 GiB translation cache · 8 application CPUs plus SEP · 96 MiB L3 group

## Twelve relaunches

Each app had an unscored warm-up followed by four measured taps. All 12 reached recognizable content and responded to the next gesture. These trials used an intrusive profiler and are excluded from [launch time comparisons](WINDOWS.md). See [counts for every phase](results/traffic.csv). The table covers only the time from the first major screen change to the content match.

| App | Sample pairs | In translated code | Register stores | Register loads | Stores as a share of translated samples |
| --- | ---: | ---: | ---: | ---: | ---: |
| Settings | 19,516 | 3,103 | 502 | 61 | 16.18% |
| Calendar | 11,052 | 2,146 | 342 | 45 | 15.94% |
| Notes | 12,616 | 2,471 | 393 | 34 | 15.90% |
| All three | 43,184 | 7,720 | 1,237 | 140 | 16.02% |

For comparison, stores accounted for 594 of 3,628 translated samples from press to first change and 822 of 5,186 during the first interaction. The proportions were similar across phases. A longer translation can reduce register reloads and entry checks. It can still require writes to synchronize state at a conditional branch or before a potential fault. See the [longer block experiment](../tcg/LONGER.md).

## How to repeat

Set up a dedicated phone and the [Home Screen tap test](README.md#home-screen-tap-test). Use the packaged Lite engine, the separate Vulkan timing layer and the same checkout used for the benchmark helpers. Give each report a fresh path. Use the icon centers and buttons you verified on that phone. Run Settings, Calendar and Notes with `--order 0000 --phases --traffic`. Keep the original launch placement throughout. For this run we used the same boot after the [scroll activity trials](../frames/RETURN.md).

```powershell
python -B tests/phone/traffic.py settings.json calendar.json notes.json --out traffic.csv
```

[traffic.py](traffic.py) checks the executable digest and upstream profiling files. It takes the application CPU thread IDs from QMP and checks ownership against the running phone. It uses the pinned [Windows sampler](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/tools/profile-cpu.py) and [register access decoder](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/tools/register-traffic.py). Only reduced counts are recorded. The export omits warm-ups and keeps missing phases blank.

- Each thread is sampled in turn at a requested 1,500 samples per second **total**. The sampler briefly suspends the selected thread. It resumes the thread before decoding. Samples can land after the instruction that took the time.
- Count a pair only when both consecutive samples of that thread are within the phase. A gain of more than 100,000 cycles over the pair qualifies as busy. A thread can get work done between samples and be asleep when the second sample lands. Do not interpret the busy fraction as utilization.
- The sampler treats executable private memory outside loaded images as translated code. The decoder recognizes a subset of x86 instructions relative to the CPU environment. `gpr` covers offsets 0x40 through 0x13f, including the stack pointer. `before` covers negative offsets including the software TLB and interrupt check. `other_jit` includes unrecognized instructions. In the content phase that bucket accounts for 74.65% of the translated samples. The table is a partial view of the work.
