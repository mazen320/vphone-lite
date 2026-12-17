# Measure a real phone on Windows x64

Use a **dedicated, backed-up test phone**. This developer test sends guest input and terminates and opens Settings, Calendar and Notes. Finish setup first, save any work and leave the phone alone until the comparison finishes. The launcher ZIP does not run the test automatically.

1. Use a clean [vphone-windows v0.5.50 checkout](https://github.com/atomsprout/vphone-windows/tree/v0.5.50) for the measurement helpers. The script verifies the two Python files against that version.
2. Start the test phone with **Show frame rates in this launcher**, or set `REIMS_VGPU_STATS=1` in the process that starts it. Keep the phone window visible and its size constant. Keep other programs, driver settings, power mode and temperature comparable. Wait for first-boot setup to finish.
3. Run the commands below in PowerShell from the Lite repository root. Use your own checkout and test phone paths. Use a new JSON path per run. Allow several minutes.

```powershell
python -B tests/phone/test_measure.py -v
python -B tests/phone/measure.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --out .build/reference.json --order 000 --settle 180 --warmup
```

The script checks the registered Windows process, start time, folder and ports. It uses the local upstream client to sample when each app appears and settles. It drags in Settings for 12 seconds. The first reporting interval with guest and window activity can include the previous idle gap, so measurements start with the next interval. All subsequent stalls count. The JSON contains timings and aggregate counters. Screens sampled for app timing live only in a temporary folder during the test. Treat outputs as private until reviewed. A static screen or missing frames calls for inspection before using the result.

For a scheduling comparison on a processor with two unequal L3 groups, **uncheck Keep the phone on the CPU cores with more L3 cache before launching**. Allow Windows to use all cores. Run `python -B tests/phone/topology.py` and use `--order 01101001` in the measurement command. A zero preserves the launch mask, so `000` on a pinned phone remains pinned. A one temporarily restricts the emulator to the larger cache group, if it has at least eight fast physical cores and is a strict subset of the allowed mask. Normal exits and exceptions restore the mask. Forced termination may leave that one process restricted until the phone shuts down. Never apply a topology result to an untested processor family.

For a rendering or translator comparison use the same all-zero order across fresh boots, vary one launch setting at a time and alternate which build goes first. Keep cold and warmed runs separate. Count failed launches. The 95th percentile of the **largest gap in each reporting interval** is a stutter indicator, not a per-frame percentile. Guest and window FPS can differ. See [the frame log parser](../graphics/README.md).

Use `--warmup` to record the first pass separately and exclude it from the summary. Review `terminate_errors` before comparing launches. A failed termination could leave an app running. The scroll CPU metric reports host core equivalents over the drag interval.

The harness rejects failed QMP commands, including touch events and screen captures. The summary excludes launches with termination errors from timing medians but counts them among missing results. Compare the per-app counts and `scroll_events` across runs. The drag advances one step per completed input request plus a 12 ms sleep, so a slow response changes the number of steps sent. At the default duration the interval maximum's 95th percentile will usually equal the largest reported gap during that drag.

Use `--jit` to capture translated bytes, block count and cache flush count after settling and again at the end. QEMU walks all blocks, so the query can pause the guest. Compare flush-count changes over the same workload. A flush can have other causes besides memory pressure.

Add `--arena` with 64-bit Windows Python to measure committed translation records separately. The probe checks the test process's allocation sizes against the pinned engine's arena reservation and rejects ambiguous results. Keep the default separate arena enabled. The compact build also reports its record stride. The two sampling operations are sequential while the phone runs. A cleared cache may retain earlier committed chunks, so avoid inferring a record size by dividing committed memory by the current block count.

Use `--clocked --position inset` for repeatable timed drags. See [frame profiling](../frames/README.md) for touch timing, positioning, the optional Vulkan layer and `--frames`. Clocked drags skip missed moves and release at the last position. Retain the original gesture for comparison with older reports.

Two additional research modes require a test PC with two unequal cache groups, each with at least eight eligible cores. In `--order`, a 3 selects the smaller cache group. A 2 uses the larger group and assigns each of the eight application vCPU threads to a separate two-thread physical core. It checks the 8 + 1 CPU layout, excludes the SEP processor, verifies Windows thread ownership and restores the original masks after the round. Close the test phone if the harness is forcibly stopped. Neither option is part of the launcher.

Optional `REIMS_VGPU_WORK_COUNTS=1` can quantify work such as shader-cache reads. Collect those diagnostics separately. Enabling counters can change timing.

## Comparing storage

The harness reads QMP `query-blockstats` around each launch and drag. The `io` field contains byte counts, operation counts and accumulated request times across guest-facing block devices. Backing layers are excluded to avoid double-counting. The counters include background guest traffic. Overlapping operations can add up to more time than elapsed. They do not capture all host I/O, Windows paging or physical drive latency.

To compare local SSDs separately, pass existing writable test directories to `StorageProbe.ps1`. Run outside timed guest trials. It creates a unique 256 MiB file on each drive, writes pseudorandom data and requests deletion on close. Each pass uses unbuffered Windows reads with one request outstanding. It returns the median of three sequential passes with 1 MiB reads and the median and 95th percentile of 12,288 random 4 KiB reads. The drive's own cache can affect a short test. No administrator rights are needed for a writable local directory.

```powershell
.\tests\phone\StorageProbe.ps1 -Directory @('C:\Test', 'E:\Test', 'F:\Test')
```

Read [the first hardware results and caveats](RESULTS.md).
