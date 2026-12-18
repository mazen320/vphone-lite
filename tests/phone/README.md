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

## Compare separate boots

For a side-by-side test, run the same measurement on each boot with `--order 00 --apps 2 --settle 130 --warmup --clocked --position inset --seconds 12 --frames`. Use the [development layer](../frames/README.md). Increase the number of zeros for longer runs. Use one PC and hold the phone state, CPU mask, guest CPU count, graphics, workload and background load as steady as possible. Change one setting at a time. Record the actual configuration separately. The reports alone cannot verify it.

Run this offline example on any PC from the repository root. It uses [four reduced reports](MEMORY.md). Replace each pair with your own control and candidate JSON files to analyze a different configuration. Keep the control first in each argument even when the candidate booted first.

```powershell
python -B tests/phone/test_compare.py -v
python -B tests/phone/compare.py --pair tests/phone/results/dispatch-off.json tests/phone/results/dispatch-on.json --pair tests/phone/results/dispatch-off2.json tests/phone/results/dispatch-on2.json
```

The tool checks the round count, timing layer, gesture, settling period, app order and warm-up policy. By default it requires an all-zero order so the harness leaves processor placement unchanged. For experiments in which every measured round on both engines uses the same explicit placement, add `--placement 1` for whole-process L3 or `--placement 4` for application CPU threads only. Mixed placements are rejected. Warm-up rounds are excluded. The two columns for each app pool all detected appearances in each arm. For the paired statistic, divide the candidate median for a given app and boot by its control median, then take the median across the resulting ratios. A ratio of 0.70 means 30% less time. A failed termination, missed appearance or zero control median excludes that app and pair from the ratio. Check exclusions and failure counts before interpreting any change.

Frame percentiles are means of per-drag percentiles. Long gaps per minute use the scheduled drag duration, excluding the rest between gestures. Inspect missed input targets and the first and last partial intervals separately. Both the live summary and the paired report flag the number of drags with `first_at_least_50ms` or `tail_at_least_50ms` and show the maximum duration at each boundary. A long period without a complete presentation at the end of a gesture can make the complete gap count look deceptively low. Review those drags before drawing a conclusion. The output contains aggregate numbers and fixed labels. Keep your source reports private until reviewed.

## Home Screen tap test

For separate instruction sampling on the packaged Lite engine, see [register traffic](TRAFFIC.md). Omit `--traffic` for latency comparisons.

For the optional CPU placement experiment, start with the whole CPU mask available and the launcher's larger L3 option off. Both `tap.py` and `measure.py` accept arm 4 on the tested asymmetric eight-core groups. A 4 restricts only the eight application CPU threads to the larger L3 group. The process mask stays intact, so the SEP and graphics threads can use either group. A 1 restricts the whole emulator to that group. Use `--order 1441` and repeat with `--order 4114`. The test checks each thread's owner, rejects existing thread restrictions and restores the original masks on normal exit and errors. Forced termination can leave a thread restricted until shutdown.

For the **one logical processor per core** experiment, leave the launcher's larger L3 option **on**. This requires one Windows processor group with two L3 caches of 96 and 32 MiB and eight two-thread cores per cache. The emulator must already be restricted to the 96 MiB group. Compare `--order 0550` and `--order 5005` in `tap.py` or `measure.py`. A zero leaves the original placement intact. A five (`vcpu_one_smt`) lets all eight application CPU threads share a mask containing the lower-numbered logical processor of each physical core in that group. The process, SEP and graphics workers retain their original placement. Original thread masks are restored on normal exit or exceptions. Forced termination may leave restrictions in place until shutdown. For separate recordings consisting entirely of fives, `compare.py` accepts `--placement 5`.

See [120 Settings, Calendar and Notes taps](APPS.md), [the first 36 measured Settings taps](TAPS.md) and [the follow-up with CPU and presentation timings](PHASES.md).

Use a dedicated unlocked test phone. Verify the center of the **Settings** icon on its first Home Screen. Supply that location as two fractions from 0 to 1, measured from the left edge and the top edge of the guest image. The tool taps the supplied location and drags within Settings. Keep other apps and alerts off the screen. Save your work before testing. The example prompts for your icon location to avoid assuming a particular layout.

```powershell
$x = Read-Host 'Settings icon center X divided by guest width'
$y = Read-Host 'Settings icon center Y divided by guest height'
python -B tests/phone/test_tap.py -v
python -B tests/phone/tap.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --icon $x $y --out .build/tap.json --settle 130 --order 00000
```

The test opens Settings through the phone service and records a reference for the top of the list in memory. It checks for stable high-contrast details, returns Home and terminates Settings. A separate warm-up verifies that a tap opens the expected screen and that the test gesture works. The measured rounds also return Home and terminate the app before every tap. A changed Home Screen or icon stops the run. A zero keeps normal scheduling and a one temporarily selects the larger eligible L3 group. All timings start at the first touch command.

- **change_s** measures the first sample in which more than 30% of pixels differ from Home. A transition can satisfy this test.
- **content_s** measures the first sample matching at least 80% of the reference's high-contrast details. This checks for recognizable Settings content. Before the warm-up, calibration requires at least a 95% match between two Settings samples one second apart. A changing list gets up to three more seconds of observation without new input. The timed trial keeps its original deadline. A different layout, alert or animation can affect detection.
- **scroll_confirmed_s** measures total time from the icon press until a sample confirms upward motion after one drag. The original match must fall below 40%. At least half the high-contrast points in the lower part of the list must appear at a common upward offset of roughly 8% to 50% of the screen height, with one grid row of tolerance. It includes the scripted 400 ms movement, 350 ms hold, release and communication overhead. This is a completed interaction. It cannot measure the earliest instant at which iOS could accept input.

The test holds the icon for 100 ms and samples at most once every 75 ms while looking for content. The screen capture itself costs time. It samples every eighth pixel along both axes, writes temporary local screen data during the run and retains only timing summaries in the report. It counts missed checks separately. An unrecognized Settings launch stops further taps. Verify that all requested rounds finished and inspect the misses before comparing the medians.

### Calendar and Notes

Finish the welcome screens before starting. Use a dedicated test phone with an empty local Notes list and a stable Calendar day view. Close any popover or search panel. Verify the Home Screen icon and the in-app control by hand. Supply both pairs of coordinates as fractions of the guest image. The examples use one test layout. Change them to match your phone.

```powershell
python -B tests/phone/tap.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --app calendar --icon .385 .356 --button .770 .086 --order 1001011001 --out .build/day.json
python -B tests/phone/tap.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --app notes --icon .385 .470 --button .902 .087 --order 0110100110 --out .build/list.json
```

Use Calendar Search and Notes More. When learning the control after a fresh boot, the test waits eight seconds for Search to settle and four for More. The first content check uses the top date row for Calendar to avoid moving timeline details. During Search calibration two frames half a second apart identify stable new edges, so a blinking cursor cannot decide the result. A third sample must match at least 90% of the stable reference. Notes uses the list and title. Both require at least 100 reference edges and the same 80% match as Settings. After content appears, the tool presses the chosen control once. It looks for at least 80% of the newly revealed detail within four seconds, using a minimum of 20 distinct new edges. A dimmed background alone cannot pass. The Notes menu can settle slightly to either side, so the matcher allows a common horizontal translation of up to 16 pixels or 2% of screen width, whichever is smaller. The same offset applies to every point. `menu_shift_px` records the displacement for a confirmed response.

`button_confirmed_s` includes the time since the Home Screen tap and the later 100 ms press. A missing confirmation counts as a miss even when the app opened. Compare each app with itself. Switching from scroll to menu changes the amount of work and the visible response. Keep unscored calibration failures separate from scored attempts.

### Where the launch time goes

For a separate profiling run, start the phone with the [Vulkan timing layer](../frames/README.md). Keep the window size unchanged. Pass the same options to the tap tool and add `--phases`. The tool validates the application and SEP CPU threads against the running emulator. It needs one Windows thread per guest CPU. This instrumentation is optional and stays outside the launcher.

```powershell
python -B tests/phone/test_phases.py
python -B tests/phone/tap.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --icon $x $y --out .build/control.json --settle 130 --order 011010010110 --phases
python -B tests/phone/phases.py .build/control.json | Set-Content -Encoding ascii .build/phases.csv
```

Use generic filenames such as `control.json` and `trial.json`. The CSV includes the filename stem as the run name. Review it before sharing. A complete run exports three rows per attempt and excludes the warm-up. Only the cumulative `from_press_s` column uses the time of the screen sample. It is blank for missed milestones. The remaining columns cover individual intervals from the press to the first change, from that change to recognizable content, and from content to confirmed motion. If a single sample satisfies both visual checks there is no distinct content interval. Missing intervals have blank metrics.

- `elapsed_s` measures time between counter readings. The first reading precedes the press. Subsequent readings follow image scoring. These durations can differ slightly from the differences between sample times.
- `vcpu_s` adds up CPU time across application CPU threads. Dividing by elapsed time gives `vcpu_cores`. The busiest fraction measures the most active thread over the whole interval. Work can move between threads. `cpu_s` includes all emulator threads, including screen capture. `sep_s` covers the separate SEP CPU. `other_cpu_s` includes all remaining work. Windows accounts for CPU time in steps and the readings are sequential. Any excess of thread time over process time appears as `cpu_skew_s`.
- Only complete presentation calls inside each interval count. Calls spanning a boundary can be missing on both sides. `first_ms` and `tail_ms` measure from the start of the interval to the first call start and from the last call start to the end. With zero calls both show the full interval. Count that delay once. With fewer than two calls there is no interval percentile. The time spent in these calls cannot measure GPU execution or displayed frames.

### Compare verified launches offline

When using `--phases`, give each file a short boot label and the app name, such as `first-settings.json`, `first-calendar.json`, and `first-notes.json`. Repeat with `second` for the next boot. Export all six files together with `phases.py`.

```powershell
$files = (Get-ChildItem .build/first-*.json,.build/second-*.json).FullName
python -B tests/phone/phases.py @files | Set-Content -Encoding ascii .build/launches.csv
python -B tests/phone/launches.py .build/launches.csv --pair first second
```

Use `--pair CONTROL CANDIDATE` again for each additional matched pair. The default selects original scheduling on both sides. Supply `--placement original large_l3` to compare placements. Use the same boot on both sides only for distinct placements. The tool requires the same number of attempts per matched app and rejects repeated comparison arms. It gives the median candidate/control time ratio across app and boot pairs. A missing content check excludes that app pair from the ratio. Read the attempt, content and action counts alongside the medians and worst content times. The files cannot verify that the hardware, image, settings or background work matched.

Add `--target-percent 30` to count how many app pairs reached content in at least 30% less time. Each pair must confirm content and the first action on **every attempt on both boots** to count as a hit. An incomplete pair stays in the denominator. This check uses the app medians, with a candidate time at most 0.70 times its control. It does not change the overall content ratio. Multiple apps on one PC still represent one PC.

### Measuring translation during an app launch

See [18 measured launches with translation and synchronization counters](GENERATION.md).

Build the [developer engine](../../native/README.md) with `LITE_BUILD_TRANSLATION_TIME=1`. Start that engine with `VPHONE_LITE_TRANSLATION_TIME=1` and the timing layer. Leave `VPHONE_EVENT_STATS` unset. Add `--phases --translations` to the tap command. On a stock engine, omit `--translations`.

```powershell
python -B tests/phone/test_translation.py
python -B tests/phone/phases.py --translations .build/dev-settings.json | Set-Content -Encoding ascii .build/generation.csv
```

The Windows x64 probe publishes counts and elapsed performance-counter ticks per virtual CPU. The reader verifies the process, counter frequency and stable per-CPU records. A completed call to `tb_gen_code_inner` counts once, including time waiting or descheduled inside that call. A call crossing an interval boundary counts at completion. Nonlocal exits do not increment the count. Concurrent work can overlap. The total across application CPUs can exceed wall time. The busiest individual CPU and the SEP are reported separately. These counters exclude time spent running the generated code and looking up existing blocks. Run controls without the probe for end-to-end comparisons.

The same mapping records application CPU time spent in the mode 2 TLB flush barrier after the local flush. `barrier_ms` sums elapsed time through the wait, any queued work, and scheduling a fallback when necessary. It excludes execution of that later fallback. `busiest_barrier_ms` is the largest per-CPU sum. `empty_polls` and `queued_polls` describe the queue immediately before the existing work drain. It can change before the drain locks it. The diagnostic observes every poll without changing synchronization. Interpret zero counts as no measured activity, and verify the barrier mode separately.

## Confirm which emulator ran

See [the same-PC Windows comparison](WINDOWS.md) for a complete example.

Use a fresh boot per arm when comparing the unmodified upstream runtime with the Lite package. Keep the same host, VM, graphics settings and instrumentation. Alternate the boot order. Run this check outside timed sections because hashing the executable and reading JIT statistics take time.

```powershell
python -B tests/phone/boot_state.py --vm 'F:\TestPhone' --checkout .build/vphone-windows --expect stock --out .build/stock-end.json
```

After shutting down that boot and running the Lite tests, use `--expect lite` and a new filename. The tool checks the original or stripped executable against the pins in the Rust engine, rechecks the live session, and reports guest memory, application CPUs, SEP, translation buffer size and actual CPU mask. It rejects multiple Windows processor groups. It describes the process at the time of the check. It cannot prove earlier scheduling, individual thread placement, launcher version or performance.

For both launches, keep the inherited process mask by using all zeros in `--order`. In the tap and scrolling exports, `original` means the test left the launcher's settings in place. The two process masks can differ. Review them in the boot reports. A mixed sequence like `0110` answers a separate question about changing CPU placement after boot.

## Check memory on a 16 GB PC

This test only observes the Windows host and the running emulator. It needs Python on Windows, a running phone and a writable output directory. It works with the normal launcher and needs no profiling layer, upstream checkout or administrator access. It sends no input, opens no apps and leaves the phone running. The CSV contains numbers only. Keep it local unless you choose to share it.

1. Start the phone. Replace the path below with the folder of that running phone. Choose a new CSV filename for every boot.
2. Run the command from the repository root. The default recording lasts an hour. Use `--seconds 30` first to check your setup.
3. Unlock, use Settings, Calendar and Notes, switch between apps, scroll, then sleep and wake the guest. Leave your ordinary desktop apps open. Keep Windows awake. Note dropped gestures, excessive slowdowns, reloads and any errors separately.
4. After recording, verify the phone still responds, shut it down normally and check the next boot. Repeat on three boots. Record the installed RAM, graphics adapter, phone profile, guest memory, CPU count and code cache size alongside the files.

```powershell
python -B tests/phone/pressure.py --vm 'F:\TestPhone' --out memory-1.csv
```

For a developer build with a known code buffer size, add `--code-mib 2048` (or the actual size in MiB). The recorder also measures the reserved, committed and executable parts of that Windows allocation. It checks allocation metadata every five seconds and fails if the buffer cannot be identified uniquely. Code commit is already included in process private memory. Avoid adding it to the total.

The recorder checks the phone folder, process identity, start time and both listening ports before sampling. It keeps a handle to that process. Early termination leaves an incomplete recording. Only the final row after the requested time has `complete=1`. This confirms the duration of the recording. Check for missing time and verify responsiveness separately.

Each sample is about five seconds apart. `visible_mib` is RAM visible to Windows after hardware reservations. `available_mib` shows the amount Windows can readily use. `headroom_mib` is the difference between the system commit limit and committed memory. `resident_mib` includes shared pages. `private_mib` is process private committed memory. Peak counters cover the emulator's entire lifetime, including startup before recording. These numbers measure different resources and cannot be added together.

`page_reads_s` is the Windows system-wide rate of disk reads used to resolve hard page faults. Blank means unavailable. Reads can come from other processes or memory-mapped files. The emulator's cumulative `faults` includes soft faults, which require no disk reads. Low available RAM, rising disk reads and pauses together warrant investigation. Keep incomplete sessions and unresponsive phones in the failure count.

### Compare two memory configurations

Record the same duration starting at the same point in each boot, with matching app and input workloads. Pair adjacent control and test runs. Put the control file first in each pair even if you booted the test configuration first. The [offline comparison](memory_report.py) needs no running phone.

```powershell
$pairs = @('--pair', 'control1.csv', 'test1.csv', '--pair', 'control2.csv', 'test2.csv')
python -B tests/phone/memory_report.py @pairs
python -B tests/phone/memory_report.py @pairs --samples | Set-Content -Encoding ascii reduced.csv
```

Use the first command for per-boot results and the mean difference across pairs. A positive difference means the test used less memory. Mean values assume a linear change between samples. Check the longest sampling interval before interpreting them. Peaks come from the process counters since start. The largest observed drop is a change between two samples and may miss intervening allocations. The second command exports only relative times and selected process and code memory figures. Keep the original files local. This tool rejects incomplete samples. Report unsuccessful boots separately.

## Comparing storage

The harness reads QMP `query-blockstats` around each launch and drag. The `io` field contains byte counts, operation counts and accumulated request times across guest-facing block devices. Backing layers are excluded to avoid double-counting. The counters include background guest traffic. Overlapping operations can add up to more time than elapsed. They do not capture all host I/O, Windows paging or physical drive latency.

To compare local SSDs separately, pass existing writable test directories to `StorageProbe.ps1`. Run outside timed guest trials. It creates a unique 256 MiB file on each drive, writes pseudorandom data and requests deletion on close. Each pass uses unbuffered Windows reads with one request outstanding. It returns the median of three sequential passes with 1 MiB reads and the median and 95th percentile of 12,288 random 4 KiB reads. The drive's own cache can affect a short test. No administrator rights are needed for a writable local directory.

```powershell
.\tests\phone\StorageProbe.ps1 -Directory @('C:\Test', 'E:\Test', 'F:\Test')
```

Read [the first hardware results and caveats](RESULTS.md).
