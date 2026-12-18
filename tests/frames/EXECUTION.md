# What runs during a long swipe?

**The busiest virtual CPU accounted for a median 28.3% of sampled application CPU cycles during the long return from the top.** It accounted for 22.1% on a shorter swipe scheduled to return at the same time. This increase appeared in four of six pairs. The inset path had an even higher share and usually stayed smooth. Concentrated work alone does not predict the pause.

## Comparing the same 120 ms of each gesture

We repeated six [Settings gestures](BOUNDARY.md) six times on one boot of Preview 6. We sent all 3,168 scheduled moves. The gap column gives the median worst interval between host Vulkan presentation calls near each return. The remaining columns use the fixed window from 80 ms before to 40 ms after the scheduled return. Peak share is the median of `return_peak_cycles / return_all_cycles`. The last three columns count samples from the busiest application CPU thread in each window, added across six trials. They are observations of where execution landed, not milliseconds or estimates of CPU utilization.

| Start | Distance | Hold (ms) | Gap (ms) | Gaps ≥50 ms | Peak share | Translated code | QEMU | Windows |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 34% | 0 | 17.55 | 0/6 | 22.5% | 59 | 27 | 42 |
| Top | 34% | 160 | 17.27 | 0/6 | 22.1% | 44 | 23 | 61 |
| Top | 42% | 0 | 81.54 | 5/6 | 28.3% | 50 | 29 | 48 |
| Inset | 34% | 0 | 38.85 | 0/6 | 26.7% | 63 | 16 | 48 |
| Inset | 34% | 160 | 42.04 | 0/6 | 27.6% | 57 | 20 | 50 |
| Inset | 42% | 0 | 42.67 | 1/6 | 29.7% | 60 | 20 | 47 |

One additional sample on the long top path fell below the cycle threshold. The first long swipe from the top had a gap of only 23.859 ms. The last long inset swipe had a 188.403 ms gap. Both are included in the [individual trials](execution.csv).

## Inside the observed pauses

Here we used only consecutive samples of a thread that fit wholly within the worst interval near the return. We picked the busiest thread again for this interval. It can differ from the busiest thread across the scheduled window.

- Across five top pauses of 77–91 ms the busiest threads yielded 74 observations. Of those, 31 were in translated code, 12 in QEMU, 30 in Windows and one below the activity threshold.
- The single inset pause yielded 34 observations on the busiest thread. Of those, 14 were in translated code, four in QEMU, ten in Windows and six below the threshold.

The significant Windows share warrants distinguishing waiting for other threads from actively running host services. The samples identify a module, not the reason the thread was there. A thread can accumulate cycles between samples and already be waiting at the endpoint. The [separate TLB measurements](BARRIERS.md) found little time in completed waits for other CPUs to invalidate address translations.

## Repeating this diagnostic

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache · 96 MiB L3 group

Use the [verified packaged Lite phone](../phone/README.md) and [Vulkan timing layer](README.md) with the pinned upstream 0.5.50 checkout. Start with the phone awake, setup and migration finished and at least two minutes since process start. Choose a fresh output path.

```powershell
python -B tests/frames/boundary.py --vm $phone --checkout $source --delay --execution --repeats 6 --out local-execution.csv
```

The [sampler](../phone/traffic.py) verifies the running Lite image, upstream tools and application CPU threads. It excludes SEP and the graphics workers. Like the [launch sampling test](../phone/TRAFFIC.md), it briefly suspends a thread to sample it. It requests 1,500 samples per second total across eight application CPUs in rotation. This affects timing. Keep these observations separate from unprofiled performance comparisons.

Each pair records a cycle delta and the second sample's coarse location. `idle` means a delta of 100,000 cycles or less, regardless of location. `translated` covers executable private pages outside loaded modules, `emulator` covers the QEMU executable and `system` covers ntdll, kernel32 and kernelbase. Remaining modules and unidentified locations are separate categories. No addresses or paths go into the CSV.

The `prior_` columns cover the preceding 120 ms, `return_` the scheduled return and `gap_` the observed worst interval. Each window uses only complete pairs. Very short gaps may have no samples. Check `sampled_threads` before interpreting zeros. All fixed windows included all eight threads.
