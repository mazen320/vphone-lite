# Giving translation record memory back to Windows

**The emulator used 298 MiB less resident memory on average across two pairs of boots.** In the first pair the saving was 502 MiB. In the second it was 94 MiB and the peak working set rose by 65 MiB. Both configurations recorded 23 long presentation gaps. Keep the change experimental until it has been tested under real memory pressure.

We compared two settings of one developer binary on the same PC. Both modes already [trimmed generated code](RECLAIM.md). We changed only whether QEMU also [released translation records](../../native/trim-records.patch) on an existing full cache clear. It keeps the first 16 MiB of committed records available for immediate reuse and retains the address reservation. The [isolated allocator check](../tcg/CODE.md) exercises the clear and refill paths with fixed translating workloads.

## Four boots in order

All memory columns use MiB. Records and code describe allocations within the emulator. Do not add them to the process readings. Click a boot label for its reduced samples.

| Boot | Trim records | Mean records | Mean code | Mean resident | Mean private | Peak resident | Peak private |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [nr1v](results/trim-records-nr1v.csv) | Off | 964.4 | 1,512.5 | 7,665.5 | 5,031.7 | 8,513.4 | 5,906.5 |
| [nr2v](results/trim-records-nr2v.csv) | On | 629.4 | 1,439.0 | 7,163.7 | 4,470.7 | 8,112.9 | 5,256.6 |
| [nr3v](results/trim-records-nr3v.csv) | On | 659.9 | 1,530.9 | 7,408.9 | 4,782.8 | 8,356.4 | 5,643.4 |
| [nr4v](results/trim-records-nr4v.csv) | Off | 965.1 | 1,427.2 | 7,502.9 | 4,835.5 | 8,291.8 | 5,803.0 |

Each recording contains 49 samples over 240 seconds, at most 5.001 seconds apart. The means integrate between samples. The process peaks cover startup through the end of sampling. The working set includes shared pages. Private commitment measures the memory Windows has promised to the process, including pages that may no longer be resident.

- Translation record commitment fell by 320 MiB on average, about 33%. The two largest observed drops were 733 and 856.5 MiB on the two test boots. The latter reached the 16 MiB retained minimum and grew back to 749 MiB by the end. Neither control showed any drop in record commitment.
- Average private commitment fell by 307 MiB (6.2%). The reduction in the average working set was 3.9%. A reduction in the peak working set was inconsistent across pairs.
- Every boot [cleared its cache twice](results/trim-records-boots.csv) between the first check and the check after launches. The sampler reads the process counters before scanning the code and record allocations. A clear can occur between those readings, as the 10-second sample on nr3v illustrates. Five-second samples can also miss a clear and refill.

## App responsiveness

Each boot completed five [timed launches](results/trim-records-launches.csv) and five confirmed first scrolls after calibration and a separate warm-up. Content and first scroll measure seconds since pressing the Settings icon. Each [12-second drag](../frames/trim-records-drags.csv) sent 900 moves, for 7,200 total without skips. The last two columns count complete intervals of at least 50 ms between Vulkan presentation calls.

| Boot | Trim records | Median content | Slowest content | Median first scroll | Top gaps | Inset gaps |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| nr1v | Off | 5.021 | 8.195 | 5.825 | 11 | 1 |
| nr2v | On | 4.410 | 5.462 | 5.204 | 11 | 0 |
| nr3v | On | 5.840 | 9.446 | 6.634 | 12 | 0 |
| nr4v | Off | 6.526 | 8.483 | 7.326 | 11 | 0 |

Median launch time fell 12.2% in nr2v versus nr1v and 10.5% in nr3v versus nr4v. The slowest single launch and the longest complete frame gap (97.3 ms) were both on test boots. The time after the last presentation to the end of the drag also exceeded 50 ms on three top drags. These tails are separate from the complete intervals. This test cannot establish a general speedup or a reduction in stutter. The [direct upstream comparison](WINDOWS.md) uses different builds and memory settings. Do not combine the percentages.

## Conditions and exceptions

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · NVMe · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · 96 MiB L3 group · upstream 0.5.50

Two earlier control starts targeted a later recording window. One took an extra wake attempt and completed its workload. The other repeatedly timed out at display wake before any timed tap. The guest still answered a status request. Both shut down normally. We kept these attempts out of the comparison and restarted the series earlier to include the first cache clear.

During nr2v the Settings list changed during calibration. We restarted preparation on the same boot, before the warm-up and any timed trial. The last drag finished after the memory recording ended on this boot. The other three recordings covered both drags. The runner now allows up to three extra seconds for the calibration list to settle. All four phones shut down normally.

Host CPU use just before launch was 10.6%, 35.6%, 6.4% and 6.4% in order. System commit headroom fell as low as 3,196 MiB on nr2v. The Windows page read counter was unavailable. The different activity and timing make attribution difficult. A physical 16 GB PC still needs a sustained test including sleep, wake and reboot.

## Repeating the comparison

Use a dedicated test phone and a single instrumented [Compact developer build](../../native/README.md) with 256-byte translation records. Enable the [Vulkan timing layer](../frames/README.md) and version 3 stage timings. Set the switches before launching each new process.

```powershell
$env:VPHONE_TB_ARENA = '1'
$env:VPHONE_TB_RECYCLE = '0'
$env:VPHONE_LITE_LAZY_CODE = 'trim'
$env:VPHONE_LITE_TRIM_RECORDS = '0'  # Use 1 for the two middle boots
$env:VPHONE_LONG_TB = '3'
$env:VPHONE_LITE_SIDE_EXITS = '3'
$env:VPHONE_LITE_LINKED_EXITS = '0'
$env:VPHONE_LITE_PAGE_PC = '0'
$env:VPHONE_LITE_STAGES = '3'
```

Use 4 GiB of guest memory, eight application CPUs plus SEP, a 2 GiB code cache, Standard graphics and the same CPU placement throughout. Check the actual code capacity in `info jit`. When the phone is ready, start [memory recording](README.md#check-memory-on-a-16-gb-pc) in a separate terminal. The target start was 40 seconds after starting the process. The first sample can come later because of boot and validation time. Use different output paths for each boot and keep the originals private.

```powershell
python -B tests/phone/pressure.py --vm $phone --seconds 240 --code-mib 2048 --arena 2147115008 --out memory.csv
```

Start preparation for the [tap test](README.md#home-screen-tap-test) around 57 seconds after process start. Check the icon position on your phone first. The test calibrates against the actual Settings list and performs a separate warm-up before timing. Each of the next two commands prepares its starting position and measures one 12-second drag. Check the phone still responds and shut down normally after both measurements and the memory recording finish.

```powershell
python -B tests/phone/tap.py --vm $phone --checkout $source --app settings --icon .615 .699 --phases --order 00000 --settle 0 --out settings.json
python -B tests/phone/measure.py --vm $phone --checkout $source --order 0 --apps 0 --seconds 12 --clocked --frames --position top --jit --arena --settle 0 --out top.json
python -B tests/phone/measure.py --vm $phone --checkout $source --order 0 --apps 0 --seconds 12 --clocked --frames --position inset --jit --arena --settle 0 --out inset.json
```

To reproduce the memory comparison offline, run the following from the repository root. The four CSV files contain relative times and process measurements only.

```powershell
$p = 'tests/phone/results/trim-records'
python -B tests/phone/memory_report.py --pair "$p-nr1v.csv" "$p-nr2v.csv" --pair "$p-nr4v.csv" "$p-nr3v.csv"
```
