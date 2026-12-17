# How to evaluate vphone lite

## Automated checks

Run `.\build.ps1 -Test` in Windows PowerShell on an x64 development PC. For the real extractor test add `-Installer` and the path to the pinned v0.5.50 installer. The local test treats the installer as data. It never creates a WSL distribution.

| Area | Evidence | Remaining uncertainty |
| --- | --- | --- |
| Windows interface | [Window rendering](tests/Smoke.cs) at two widths, screen overflow, folder validation and error handling | Touch, screen reader navigation, high DPI and display scaling |
| Platform | [Host and phone checks](tests/ChecksTest.cs) and [isolated Vulkan probe](tests/VulkanTest.cs) | Real graphics rendering and driver behavior under load |
| Runtime | [Extractor tests](engine/tests/cli.rs), exact manifest comparison, rejection of changed files | Long-running compatibility and upstream updates |
| Maker | [Synthetic copies](maker/test_copy_phone.py), free-space limits, cancellation, hash verification and guarded publishing | Full Ubuntu installation, restore, peak storage and real transfer time |
| Launch | The Windows push workflow runs the official script with a recording executable and a synthetic folder. Separately it runs the compact QEMU binary, checks the phone machine type and compares two cache sizes without a guest. | Real guest boot, session controls and speed |

[Windows CI](.github/workflows/windows.yml) restricts steps that run upstream code to pushes and manual runs. To repeat the isolated cache comparison after verified extraction, use PowerShell 7.2+ and run `.\tests\CacheProbe.ps1 -Runtime '<verified runtime directory>'`. Each process pauses without booting a guest. Private bytes are a commitment measurement. Working set reports resident pages at that instant.

## Before a stable release

1. Build a fresh phone on a spare Windows 11 x64 machine. Record CPU, graphics driver, RAM, WSL version, free space per drive, bytes downloaded, elapsed time and minimum free space on each drive. Record the final builder and phone allocations separately.
2. Cancel during tool setup, restore and final copy on separate test runs. Confirm the chosen builder can resume, the destination stays empty until verification, and unrelated WSL distributions keep running.
3. Start the phone, confirm the Home Screen, test input, sound, lock and wake, shut down from the phone window, then start it again. Repeat on a second GPU family and with safe graphics. Record failures.
4. Use the same shut-down test phone state and PC for upstream and Lite. Compare original, automatic and 2 GiB cache settings in alternating order. Change only one factor each time. Never run two instances against one disk.
5. Collect at least five cold and five warm runs per setting. Report median time to a responsive Home Screen, peak private bytes and peak working set. For the same scrolling workload, report median and 95th-percentile frame time plus stall counts. Record failed runs and cache flushes. Include 16 GB and 32 GB hosts. Reject an automatic setting that frees memory but consistently worsens stalls.
6. Evaluate future CPU translator changes independently of packaging and cache settings. Check correctness and repeat the same measurements before claiming a speed improvement.

Keep all firmware, disk images, identities, screenshots of accounts and raw diagnostic logs private. Publish only the test method and sanitized results.
