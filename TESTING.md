# How to evaluate vphone lite

## Windows packages

The [direct comparison](tests/phone/WINDOWS.md) tested the original upstream Windows executable and the stripped runtime from Preview 4 with their default CPU placement. It also covers a separate boot using Preview 5's Automatic memory policy with simulated memory readings on the same 64 GB PC.

[Preview 6 testing](tests/frames/BOUNDARY.md) covers a smaller phone on the same PC and 120 short drag trials across the release and developer engines. Automatic now pauses when the final memory readings fall below the estimate. We checked that decision with simulated readings. A physical 16 GB PC remains untested.

After a low-memory warning, the current source also keeps **Recheck and launch** paused if Windows cannot refresh either reading. [Memory policy tests](tests/ChecksTest.cs) simulate partial readings, lost readings and recovery with both limits at 9,728 MiB for the smaller profile. [Launcher checks](tests/Smoke.cs) verify the warning shown when both readings are missing. This change came after Preview 6.

The [Orbit comparison](tests/games/Orbit/WINDOWS.md) checks the Preview 6 and upstream runtimes with the same timed inputs across four boots. It includes warm-ups and the longest pauses at the start and end of each measured round.

## Latest developer comparisons

The [4 GiB developer comparison with upstream](tests/phone/HEAD-TO-HEAD.md) found a 17.6% median reduction in launch time across six comparisons on one 64 GB PC. All 60 first actions worked. Long gaps in Settings fell from 61 to 4 farther down the list and stayed at 24 at the top.

- [Direct conditional branches](tests/phone/DIRECT-EXITS.md) reduced median launch time by 7.0% in a four-boot developer comparison. Long gaps at the top of Settings rose from 23 to 27.
- [One hardware thread per core](tests/phone/SMT.md) cut median launch time by 0.8% across three apps. Both configurations recorded 25 long gaps at the top of Settings.
- The [Orbit window test](tests/games/Orbit/WINDOW.md) observed 119.0 changes/s on Lite Preview 6 and 103.2 upstream at the 120 Hz setting. CPU load varied. Both missed frame deadlines.
- [CPU wake delays](tests/frames/WAKES.md) accounted for at most 1.94 ms per application CPU in completed waits during six pauses of 68–84 ms.
- [CPU sampling during long swipes](tests/frames/EXECUTION.md) covers 36 gestures. The busiest virtual CPU accounted for 28.3% of sampled cycles on long returns from the top, compared with 22.1% on a shorter matched return.
- [CPU waits during a scroll pause](tests/frames/BARRIERS.md) accounted for at most 0.73 ms per application CPU in completed TLB barriers around four gaps of 61–80 ms.
- [Keeping registers live across memory accesses](tests/phone/KEEP-TEMPS.md) took 2.25% longer at the median across 36 launches. The first boot won every comparison, whichever setting it used.
- [Releasing translation records on a cache clear](tests/phone/TRIM-RECORDS.md) reduced average resident memory by 298 MiB across two pairs of boots. Both settings recorded 23 long gaps.
- [Smaller translation records in iOS](tests/phone/NARROW.md) reduced mean working set by 187 MiB across two pairs of boots. One launch opened the wrong app and one drag had 29 long gaps. This layout remains experimental.
- [Reduce Transparency in iOS](tests/frames/APPEARANCE.md) left the long return pause intact. On one shorter path the number of pauses rose from one to seven out of eight.
- [A high-resolution Windows timer](tests/frames/WAIT.md) reduced median callback lateness by 42%. All four long swipes from the top still paused on both boots.
- [Interrupt delivery during a pause](tests/frames/IRQ.md) traces the virtual timer and graphics interrupts through four long pauses.
- [Graphics register writes](tests/frames/STORES.md) measures how much of each pause occurred before QEMU received a write, and how long it waited on the global lock.
- [Display queue wakeups](tests/frames/FIFO.md) separates the time before the wake request from the time the reader takes to deliver a command. It also varies the return speed.
- [Same-page jumps on iOS](tests/phone/PAGE-PC.md) compares two ARM64 translation changes across eight boots, 120 launches and 32 scrolling trials.
- [CPU activity when scrolling](tests/frames/RETURN.md) compares long and short drags that reach the same finger position at the same time.
- [Register traffic](tests/phone/TRAFFIC.md) samples translated code during three parts of a launch.
- [Branch counts](tests/phone/EDGES.md) compare sampled predictions with counts of all eligible user-mode visits during app relaunches. A [follow-up on short branches](tests/phone/EDGES.md#nine-relaunch-cycles) counts how often they skip a single arithmetic operation.
- [Longer translations](tests/tcg/LONGER.md) covers two optional limits on ARM64 forward branches. The [iOS tests](tests/phone/EXITS.md) include a failed boot and a long stall.

- [App launches with direct bit branches](tests/phone/BITS.md) covers Settings, Calendar and Notes with the same translator build and one switch varied.
- [Display command timing](tests/frames/COMMANDS.md) breaks down gaps of at least 50 ms during 16 drags.
- [First encodes at 60 and 120 Hz](tests/frames/PACING.md) counts redraws and time between new-frame encodes. Physical display timing remains unmeasured.

## Hands-on validation

On 17 December 2026 we created an iPhone 16 with iOS 27.0.1 on one Windows 11 PC. The dedicated Ubuntu 26.04 WSL 2 builder started on an HDD and moved to an NVMe drive before restore. The first restore lost its virtual USB connection during sealing. The retry succeeded. The builder completed through step 5 with v0.5.43. Step 6 used the updated v0.5.50 tools and a fix for the upstream builder's implicit iPhone 16 model. A clean start-to-finish v0.5.50 build still needs testing.

The verified NTFS phone used 17,500,733,440 allocated bytes before first boot. The guest reported setup and migration complete in 686 seconds. We confirmed the Home Screen and Settings, launched apps, sent touch input, shut down normally and restarted this phone repeatedly. [Measurements and caveats](tests/phone/RESULTS.md) cover the official engine, experimental builds and a CPU-constrained run. A lower core count on this PC cannot establish compatibility on a separate 16 GB laptop.

The [4 GiB test](tests/phone/MEMORY.md) includes actual iOS resident memory observations. The [comparison tool](tests/phone/README.md#compare-separate-boots) runs offline on the published data. Use the [icon tap test](tests/phone/README.md#home-screen-tap-test) for Settings content and gesture confirmation.

Use the [memory recorder](tests/phone/README.md#check-memory-on-a-16-gb-pc) during ordinary phone use. The [three-app comparison](tests/phone/APPS.md), [launch profiles](tests/phone/PHASES.md), [frame timings](tests/frames/FLOW.md) and [code memory comparisons](tests/phone/RECLAIM.md) include reduced measurements for independent analysis.

## Automated checks

Run `.\build.ps1 -Test` in Windows PowerShell on an x64 development PC. For the real extractor test add `-Installer` and the path to the pinned v0.5.50 installer. The local test treats the installer as data. It never creates a WSL distribution.

| Area | Evidence | Remaining uncertainty |
| --- | --- | --- |
| Windows interface | [Window rendering](tests/Smoke.cs) at two widths, screen overflow, folder validation and error handling | Touch, screen reader navigation, high DPI and display scaling |
| Platform | [Host and phone checks](tests/ChecksTest.cs) and [isolated Vulkan probe](tests/VulkanTest.cs) | Other GPU families and sustained loads |
| Runtime | [Extractor tests](engine/tests/cli.rs), exact manifest comparison, rejection of changed files | Long-running compatibility and upstream updates |
| Maker | [Synthetic copies](maker/test_copy_phone.py), free-space limits, cancellation, hash verification and guarded publishing | Recovery across all setup steps and peak storage |
| Launch | Windows CI checks the launch arguments, compact QEMU machine type and two cache sizes without a guest. | Sound, lock and wake, multi-hour sessions, other hardware |

[Windows CI](.github/workflows/windows.yml) restricts steps that run upstream code to pushes and manual runs. To repeat the isolated cache comparison after verified extraction, use PowerShell 7.2+ and run `.\tests\CacheProbe.ps1 -Runtime '<verified runtime directory>'`. Each process pauses without booting a guest. Private bytes are a commitment measurement. Working set reports resident pages at that instant.

## Before a stable release

1. Build a fresh phone on a spare Windows 11 x64 machine. Record CPU, graphics driver, RAM, WSL version, free space per drive, bytes downloaded, elapsed time and minimum free space on each drive. Record the final builder and phone allocations separately.
2. Cancel during tool setup, restore and final copy on separate test runs. Confirm the chosen builder can resume, the destination stays empty until verification, and unrelated WSL distributions keep running.
3. Start the phone, confirm the Home Screen, test input, sound, lock and wake, shut down from the phone window, then start it again. Repeat on a second GPU family and with safe graphics. Record failures.
4. Use the same shut-down test phone state and PC for upstream and Lite. Compare original, automatic and 2 GiB cache settings in alternating order. Change only one factor each time. Never run two instances against one disk.
5. Collect at least five cold and five warm runs per setting. Report median time to a responsive Home Screen, peak private bytes and peak working set. For the same scrolling workload, report median and 95th-percentile frame time plus stall counts. Record failed runs and cache flushes. Include 16 GB and 32 GB hosts. Reject an automatic setting that frees memory but consistently worsens stalls.
6. Evaluate future CPU translator changes independently of packaging and cache settings. Check correctness and repeat the same measurements before claiming a speed improvement.

Keep all firmware, disk images, identities, screenshots of accounts and raw diagnostic logs private. Publish only the test method and sanitized results.
