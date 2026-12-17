# Measure Vulkan presentation intervals on Windows x64

Use this development tool with one visible test phone. It follows the [Khronos loader layer interface](https://github.com/KhronosGroup/Vulkan-Loader/blob/main/docs/LoaderLayerInterface.md) and adds timestamps around `vkQueuePresentKHR`. It does not inspect pixels. One process-local, named Windows shared memory buffer holds the last 16,384 calls. It records timestamps, the Vulkan result and a counter that changes when the swapchain changes. There is no permanent layer installation. The launcher ZIP does not include this code.

See the [touchscreen trace procedure](HID.md) to compare input delivery with long gaps on the same clock.

## Build and start

Use PowerShell 7 with Visual Studio x64 C++ tools. From the Lite repository root, in a new PowerShell window, run the following. Use the same Vulkan-Headers revision as CI.

```powershell
git clone --depth 1 --branch v1.4.335 https://github.com/KhronosGroup/Vulkan-Headers.git .build/vk-headers
if ((git -C .build/vk-headers rev-parse HEAD) -ne '2fa203425eb4af9dfc6b03f97ef72b0b5bcb8350') { throw 'Check headers' }
.\tests\frames\build.ps1
$env:VK_ADD_LAYER_PATH = (Resolve-Path .build\frames).Path
$env:VK_INSTANCE_LAYERS = 'VK_LAYER_VPHONE_lite_frames'
& 'F:\Example\VPhoneLite.exe'
```

Replace the example path with your local launcher. Use a dedicated, trusted test machine. Enable **Show frame rates in this launcher** and select Standard graphics. To compare scheduling modes, start with the L3 placement checkbox **cleared**. Close this PowerShell window once the phone has started. Future sessions started from Explorer will use normal driver settings. Avoid launching unrelated Vulkan applications from the profiling shell. Keep one window open at a fixed size throughout measurement.

## Time the phone

Use the optional [renderer stage probe](STAGES.md) to locate long gaps before and after host display entry. The standard presentation test works without it.

The [test phone instructions](../phone/README.md) explain the required checkout, what input the test sends and which data stays private. In a separate PowerShell window, from the Lite repository root, run the following with your own paths. Use `--order 000` for a single control. The example compares both placements on a supported processor.

```powershell
python -B tests/phone/test_presents.py
python -B tests/phone/measure.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --out .build/frames.json --apps 0 --order 0110 --clocked --position inset --frames --warmup --jit
```

- `--clocked` targets 75 touch moves per second. The script advances on elapsed time and skips missed slots. `--leg-ms 500` sets the duration of a single direction. The final release uses the last sent position. Without this switch the legacy gesture is preserved.
- `--position top` taps the Settings status bar before each drag. `inset` adds a short swipe and hold to move away from the list boundary. The default `resume` uses the current position. Check the actual screen before comparing trials. A different part of the list can change the workload substantially.
- `--frames` records one summary per drag in `scroll.presents`. The reader takes a counter snapshot before the press, then copies the buffer after release. The latest layer rejects multiple swapchains or a stream switch during a drag. An invalid, missing or overwritten trace fails the trial.

## Interpret the result

Export the summary and relative times separately. Choose generic filenames. Each CSV includes the filename stem as its run label. Match the two by run and round. A round without any 50 ms gaps appears only in the summary.

```powershell
python -B tests/frames/export.py .build/frames.json | Set-Content -Encoding ascii .build/summary.csv
python -B tests/frames/export.py --gaps .build/frames.json | Set-Content -Encoding ascii .build/gaps.csv
```

For a gap starting at `s` with duration `d`, check which scheduled turns `n × leg_ms` fall in `(s, s + d]`. The first turn has index 1. Even indices are returns toward the starting finger position. Relative times round to 0.001 ms, so a gap right on a boundary may differ from the unrounded count.

`interval_ms` reports the time between starts of successive presentation calls. Each distribution uses the nearest observed rank for p50, p95 and p99. `in_present_ms` measures the duration of the host call. `outside_present_ms` covers everything between its return and the next call. A long outside interval can include guest work, a wait for GPU resources, an intentionally still image or an input delay. No part of this trace proves when the monitor scanned out a frame.

`gaps_ms` lists the start, relative to the press, and duration of each interval of at least 50 ms. `long_at_turn` counts intervals that cross a scheduled gesture reversal. Overlap alone does not establish a cause. The first and last partial intervals are reported separately as `first_ms` and `tail_ms`. Compare them across runs, especially if input appears sluggish. A very slow first frame can be invisible to a steady-state percentile. Keep layer-enabled and uninstrumented tests distinct.
