# How much memory does iOS save with smaller translation records?

**On this 64 GB PC, the emulator used 187 MiB less physical memory on average** with 192-byte records. That is 2.3% of its working set. Both pairs improved. The peak working set recorded through the end of each four-minute window fell by an average of **217 MiB**. The smaller layout remains experimental. One swipe had 29 long pauses.

## Memory across four boots

All values after the record size are in MiB. The [49 samples per boot](results/narrow-memory.csv) span 240 seconds. We time-weight the working set and private commit by integrating between samples. The two window peaks are Windows process high-water marks since startup through the end of sampling. The last column includes the remaining launches and drags through the final reading. The Records column shows the committed part of the translation record allocation at the final reading. These columns overlap and should not be added.

| Boot | Bytes per record | Records | Mean working set | Mean private | Peak working set | Peak private | Final peak working set |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| nr1 | 256 | 940.50 | 8,208.6 | 5,558.0 | 8,471.0 | 6,109.9 | 8,477 |
| nr2 | 192 | 721.25 | 7,983.4 | 5,312.5 | 8,258.1 | 5,909.5 | 8,261 |
| nr3 | 192 | 701.75 | 7,899.3 | 5,327.0 | 8,154.7 | 5,903.3 | 8,164 |
| nr4 | 256 | 953.25 | 8,047.9 | 5,198.1 | 8,375.3 | 6,066.3 | 8,554 |

The mean working set fell by 225.2 MiB in the first pair and 148.5 MiB in the second. Mean private commit fell by 245.4 MiB in the first pair and **rose by 128.9 MiB** in the second. The peak private commit fell in both pairs, by 181.7 MiB on average. The timing of changes in private memory varied between boots. In nr4 it stayed below 4,800 MiB for much of the first two minutes.

These are emulator process readings. Background load and system commit headroom varied. The Windows page read counter was unavailable. We cannot infer paging behavior or certify a physical 16 GB machine from this run.

## App use and scrolling

The app columns show median seconds from the icon press to recognizable content in three relaunches. First actions are confirmed Settings scrolls and Calendar or Notes button responses. CPU seconds sum process CPU time to content over confirmed relaunches and exclude the actions. Each gap column counts complete intervals of at least 50 ms between Vulkan presentation calls over two 12-second drags.

| Boot | Bytes per record | Settings | Calendar | Notes | First actions | CPU seconds | Top gaps | Inset gaps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| nr1 | 256 | 4.594 | 3.155 | 3.218 | 9/9 | 98.64 | 24 | 3 |
| nr2 | 192 | 4.277 | 2.841 | 3.210 | 9/9 | 88.28 | 23 | 0 |
| nr3 | 192 | 4.337 | 2.836 | 3.210 | 9/9 | 96.48 | 23 | 30 |
| nr4 | 256 | 4.260 | 2.913 | 3.178 | 8/9 | 78.91 | 24 | 0 |

The smaller build completed 18 of 18 launches and first actions. The control completed 17 of 18. In nr4, Notes attempt 2 changed the screen but never matched Notes. The test stopped. Manual screen inspection showed Apple News, then the widget page on returning Home. We verified the normal Home Screen, recalibrated and warmed up before the third measured Notes attempt. We kept the miss in the [launch data](results/narrow-launches.csv) and joined the last attempt as nr4 Notes round 3. The cause of the wrong input remains unknown. The four-minute memory recording had already ended before the miss.

The last Notes median uses two successful launches. The nr4 CPU total covers eight successes. For comparing CPU time across builds, use the five complete app pairs only. Across these pairs the smaller build used 155.98 CPU seconds compared with 159.55 on the control, covering 15 launches per build. The median ratio of time to content was **0.9736**. Three of the five differences were about one 75 ms screen sample or less. Calendar improved in both pairs. Settings moved in opposite directions. The second Notes pair has no speed ratio because it includes the miss.

## Where scrolling stalled

Each row summarizes [four drags](../frames/narrow-drags.csv) covering 48 seconds of active movement. The p99 column shows the median of four per-drag percentiles. The worst gap, first wait and tail are maxima. The last two columns cover time before the first presentation and after the last one, outside the complete intervals.

| Start | Bytes per record | Gaps ≥50 ms | p99 ms | Worst gap ms | First wait ms | Tail ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 256 | 48 | 76.38 | 123.85 | 69.91 | 84.84 |
| Top | 192 | 46 | 68.24 | 99.17 | 63.64 | 72.01 |
| Inset | 256 | 3 | 34.24 | 68.74 | 10.17 | 13.43 |
| Inset | 192 | 30 | 33.64 | 112.70 | 8.42 | 9.89 |

No scheduled moves were skipped. In nr3 the second drag farther down the list contributed 29 of the 30 long gaps. They took 2,137 ms in total. Only 9.81 ms of that time was inside the presentation calls. The translation cache cleared once during the app phase on each boot and never during the measured drags. The record allocation stayed at the same committed size within each boot. We cannot attribute this cluster to the layout from one occurrence. See the [display queue investigation](../frames/FIFO.md) for a separate test at the top of the list. All four boots shut down normally.

## Separate check after the jump span correction

On a fifth boot the 192-byte build with the [jump span fix](../tcg/NARROW.md#direct-jump-reach) opened Settings and confirmed a scroll. We ran eight more 12-second drags farther down the list. This time we collected CPU and renderer timings together. We sent all 7,200 moves. There were **zero gaps of at least 50 ms**. The median per-drag p99 was 32.68 ms and the longest interval was 44.75 ms. The translation cache stayed intact through the drags. Shutdown was normal. This run had a shorter app workload and a different warm-up. The earlier cluster remains unexplained.

During the 96 scheduled seconds, the renderer recorded 7,703 first encodes and zero redraws. Of 7,695 complete first-encode intervals, 6,872 exceeded 8,334 µs and 1,198 lasted at least 16,667 µs. We missed the 120 Hz time budget on most intervals. These counters cannot confirm how many unique frames reached a monitor. Per-drag totals also include time waiting for the release reply, which added two presentation calls outside the scheduled windows.

Use the inset command below with `--order 00000000 --stages --activity` in place of `--order 00`. The [drag totals](../frames/narrow-check-drags.csv), [CPU activity](../frames/narrow-check-activity.csv) and [scheduled seconds](../frames/narrow-check-pacing.csv) come from the same recording.

## How we measured

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · NVMe · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz

We compared two local developer builds on the same phone. Both used Standard graphics, 4 GiB guest RAM, eight application CPUs plus SEP, a 2 GiB translation cache and the same 16 logical processors sharing 96 MiB of L3. Both allowed three forward branches. Page-relative PCs and the optional linked exits were off. The only intended difference was the [translation record format](../tcg/NARROW.md). Both executables preceded the separate jump span correction. This cache size selects the same direct jump path on either side of that change. Both builds used existing profile data, with mismatches on changed functions.

We booted in the order shown and paired nr1 with nr2, then nr4 with nr3. After each boot we took three [cache readings](results/narrow-boots.csv), before app testing, after app testing and after scrolling. We scheduled three measured relaunches after calibration and warm-up for each app, with the extra calibration and warm-up described above for nr4. This shorter memory experiment falls below the five launches per app in the [launch target](../../ROADMAP.md). It cannot establish a speed win. The [previous direct comparison](WINDOWS.md) measured 19.3% less time to content against upstream with Preview 4 and a different memory budget.

To repeat on a dedicated phone, follow the [phone test instructions](README.md). Start `pressure.py --seconds 240` about 75–80 seconds into each boot. At 120 seconds start `tap.py --phases --order 000 --settle 0` for Settings, Calendar and Notes in sequence, using the correct icons and controls for the phone. Run `measure.py --apps 0 --order 00 --position top --jit --arena --frames --clocked --seconds 12 --settle 0` and repeat with `--position inset`. Each drag starts with the position reset. We used the [version 3 renderer trace](../frames/STAGES.md) and Vulkan layer throughout.

## Check the published numbers

From the repository root, run the [launch comparison](launches.py) and use [memory_report.py](memory_report.py) to integrate the published samples. No phone is required.

```powershell
python -B tests/phone/launches.py tests/phone/results/narrow-launches.csv --pair nr1 nr2 --pair nr4 nr3
@'
import csv, sys
sys.path.insert(0, "tests/phone")
import memory_report as m

with open("tests/phone/results/narrow-memory.csv") as f:
    rows = list(csv.DictReader(f))

def samples(run):
    return [{k: float(r[k]) for k in m.FIELDS} for r in rows if r["run"] == run]

pairs = [(samples("nr1"), samples("nr2")), (samples("nr4"), samples("nr3"))]
print(m.compare(pairs))
'@ | python -B -
```
