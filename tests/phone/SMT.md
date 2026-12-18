# Allowing one hardware thread per core for application CPUs

**Keep the launcher's current placement.** On one Preview 6 boot the median reduction in relaunch time across three apps was 0.8%. The two settings recorded the same 25 long presentation gaps at the top of Settings. The experiment took 120.30 CPU seconds to reach app content across 12 launches, compared with 119.47 for the control.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iOS 27.0.1 · iPhone 16 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache

## What changed

The process stayed on the 16 logical processors sharing 96 MiB of L3 cache. The control left all threads eligible to use that group. For the experiment we gave all eight application CPU threads one shared mask with the lower-numbered logical processor of each physical core. Windows could still move the threads among those eight logical processors. The SEP, renderer and other workers retained access to all 16, so they could still compete with guest CPUs for a physical core. This leaves simultaneous multithreading (SMT) enabled on the PC.

The [test driver](topology.py) verifies the processor groups, cache layout, thread IDs and ownership, checks the previous mask and restores it when the trial ends. On this host the change was from `0xffff` to `0x5555`. The [earlier per-core placement](../frames/RESULTS.md) let each application CPU use either sibling of one fixed physical core.

## App launches

Each app had an unscored warm-up and eight timed launches. All 24 reached recognizable content and confirmed the first interaction. The [records](results/smt-launches.csv) include every milestone and CPU interval. Each row shows median seconds from a Home Screen icon tap. The last column compares times to content.

| App | Control | One per core | First action, control | First action, one per core | Ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Settings | 4.2940 | 4.2595 | 5.0875 | 5.0540 | 0.9920 |
| Calendar | 2.9115 | 2.9100 | 5.0680 | 5.0325 | 0.9995 |
| Notes | 3.2465 | 3.1350 | 4.4215 | 4.3465 | 0.9657 |

Notes showed the largest change, about 112 ms. Both other differences were smaller than the 75 ms target sampling interval. The cache clear count remained at two from before the launches to the end of the inset drags. These are warm relaunches on one boot after the [execution profiler](../frames/EXECUTION.md) finished. The profiler was off throughout this comparison.

## Scrolling in Settings

We sent all 7,200 scheduled moves in eight [12-second drags](../frames/smt-drags.csv). Each row covers two drags in the indicated position. The first and last partial intervals are separate from the gaps between Vulkan presentation calls. These measurements do not establish how often a new image reached the monitor.

| Start | Allowed threads per core | Gaps ≥50 ms | p99 by drag (ms) | Worst gap (ms) | Longest lead (ms) | Longest tail (ms) |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| Top | Both | 25 | 53.897, 75.804 | 118.774 | 65.477 | 59.902 |
| Top | One | 25 | 77.602, 75.779 | 116.781 | 175.965 | 59.846 |
| Inset | Both | 0 | 32.956, 32.742 | 47.807 | 8.274 | 4.185 |
| Inset | One | 1 | 32.968, 32.630 | 69.517 | 14.841 | 11.916 |

The test configuration had a 175.965 ms wait between touch-down and the first presentation call on one drag. Both placements still paused repeatedly at the top. We verified the original placement again after the drags and shut down normally.

## Reproducing this comparison

Use the [dedicated phone and pinned checkout](README.md) with the Vulkan timing layer, the larger L3 group selected at launch and the [verified icon and control positions](README.md#home-screen-tap-test) for that phone. Keep the original output files private. We used this order with a separate calibration and warm-up per app.

```powershell
python -B tests/phone/tap.py --checkout $source --vm $phone --app settings --icon .615 .699 --phases --order 05505005 --settle 0 --out smt1-settings.json
python -B tests/phone/tap.py --checkout $source --vm $phone --app calendar --icon .385 .356 --button .770 .086 --phases --order 50050550 --settle 0 --out smt1-calendar.json
python -B tests/phone/tap.py --checkout $source --vm $phone --app notes --icon .385 .470 --button .902 .087 --phases --order 05505005 --settle 0 --out smt1-notes.json
python -B tests/phone/measure.py --checkout $source --vm $phone --apps 0 --order 0550 --seconds 12 --clocked --frames --position top --jit --settle 0 --out smt1-top.json
python -B tests/phone/measure.py --checkout $source --vm $phone --apps 0 --order 5005 --seconds 12 --clocked --frames --position inset --jit --settle 0 --out smt1-inset.json
```

Check the median ratios offline with the two placements on the same boot.

```powershell
python -B tests/phone/launches.py tests/phone/results/smt-launches.csv --pair smt1 smt1 --placement original vcpu_one_smt
```
