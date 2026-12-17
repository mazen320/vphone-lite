# Did touch reports continue through a long frame gap?

The [turn experiment](TURNS.md) found a recurring pause when the finger returned toward its starting position. The [renderer markers](FLOW.md) put most of the delay before the host received its next display request. This diagnostic compares three points in that interval. It times the test's move commands, their QMP replies and QEMU's virtual USB touchscreen reports. A report shows that QEMU supplied a sample to the USB path. Only iOS can say when an app processed it.

## Collect one dedicated test session

**Keep the raw JSON and stderr file private.** The trace can record touch locations across the entire phone session. Use a dedicated test phone with no personal data. Avoid typing or tapping outside the experiment. The usual launcher log bundle includes stderr. Keep this session out of published bundles.

1. Follow the [phone procedure](../phone/README.md) and [frame layer setup](README.md). In the launcher's PowerShell window add the line below **before starting the launcher**. Start a fresh phone session with frame statistics enabled, then close that shell. QEMU reads this flag once. The stock 0.5.50 source includes the trace. No renderer stage build is required.

   ```powershell
   $env:VPHONE_TOUCH_TRACE = '1'
   ```

2. In a separate shell run one clocked series. Use your own checkout and dedicated test folder. Repeat with `--position inset` and a new output file on the same boot to compare starting positions. Keep this diagnostic separate from timing runs without stderr tracing. Writing every report can alter the result.

   ```powershell
   python -B tests/phone/measure.py --checkout .build/vphone-windows --vm 'F:\TestPhone' --out .build/top-private.json --apps 0 --order 00 --seconds 12 --leg-ms 500 --position top --warmup --clocked --frames --hid
   ```

3. After the release reports have reached disk, analyze the completed session before another boot replaces `qemu.err.log`. The reader only opens the named files. Its output excludes raw coordinates, absolute clocks, log text and filenames. Review any results before sharing.

   ```powershell
   python -B tests/frames/hid.py .build/top-private.json 'F:\TestPhone\qemu.err.log'
   ```

## Read the results

Each measured round lists sent moves, missed targets, held USB reports and position changes. Warm-up rounds are excluded. The press can generate an extra held report and releasing repeats the final position. QEMU can merge pending moves with the same button state (`hw/input/hid.c`, `hid_pointer_sync`). A difference in counts alone cannot establish input loss.

For each interval of at least 50 ms between Vulkan presentation calls, `turns` lists scheduled reversals. Even numbers are returns. A gap extending before the first held report or beyond release starts has `edge=true` and no event counts. For other gaps the reader counts events from the start up to, but excluding, the next call. Timestamps round to microseconds.

- `moves` and `replies` count command starts and acknowledgements separately. One command can straddle a boundary.
- `held_reports` counts pressed USB samples. `y_increases` and `y_decreases` compare each sample with the preceding held sample, including a predecessor before the gap. Both directions within a return gap show the USB stream reversed while no new presentation call started.
- `send_silence_us` and `hid_silence_us` measure the longest span without a send or held report, clipped at the gap boundaries. Ongoing sends and replies with a long USB silence warrant checking the HID queue and guest polling. Continued USB motion leaves gesture handling, intended stillness at a boundary, guest work and earlier host rendering as possible explanations.

## Clock and capture checks

`--hid` saves the private drag's QPC start and end converted to nanoseconds with the frame layer frequency. Move starts, acknowledgements and release are relative. The Windows branch of `hw/usb/dev-hid.c` records `CLOCK_MONOTONIC` at `usb_hid_pointer_poll`. The local clang64 winpthreads implementation scales QPC by its frequency when available. Other implementations or fallback clocks may differ. Earlier reports lack a clock anchor and cannot be aligned this way.

The reader checks the scripted center-line position before the press, the button sequence, a single release and clock agreement. It allows up to half a leg, capped at 250 ms, for the first press and for delivery after the release reply. A failed check invalidates the comparison. Never align by shifting the first USB sample to zero. The trace has no sequence numbers, so omitted lines cannot always be distinguished from a real silence. Retain the complete local capture. Add `--csv` to export relative per-gap measurements. For edge gaps, event counts are blank. A drag without long gaps has no CSV rows. Keep the JSON summary for drag counts.

## What happened on the test phone

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · original 0.5.50 engine · eight application CPUs · 4 GiB guest · 2 GiB translation cache.

**QEMU continued supplying changing touch positions throughout long presentation gaps.** In every one of [370 intervals of at least 50 ms](hid-gaps.csv), the virtual touchscreen delivered at least three position changes. The longest silence clipped to a gap was 21.383 ms. The longest presentation gap lasted 365.630 ms and contained 27 held reports, with 20 increases and seven decreases in Y. The quietest stretch inside it was 15.934 ms.

One warm-up preceded four 12-second drags at the top of Settings in order 0110 and four inset drags in order 1001. A zero used normal Windows scheduling and a one selected the 96 MiB L3 group. We scheduled 75 moves a second, reversing every 500 ms. The test sent 7,198 of 7,200 planned moves. The count of held USB samples before release also came to 7,198. Counts alone cannot map individual events to reports. None of the long gaps spanned the press or release boundaries.

| Start | Long gaps per drag in order | Median gap, ms | Median reports per gap | Longest silence inside a gap, ms | Gaps spanning scheduled returns / opposite turns |
| --- | --- | ---: | ---: | ---: | ---: |
| Top | 36, 10, 36, 56 | 60.510 | 5 | 21.369 | 19 / 10 |
| Inset | 51, 64, 68, 49 | 80.569 | 6 | 21.383 | 31 / 41 |

The top-of-list timing pattern in [the earlier study](TURNS.md) was less consistent here. Among top gaps covering a scheduled return, 18 of 19 showed motion in both directions. This run used a different engine configuration, background load and input tracing. It cannot isolate why the two runs differed. A presentation gap may include a period when the list has stopped visibly moving.

Next, compare changes in the guest image with virtual display requests on the same clock. These results argue against increasing the virtual touch polling rate as the first fix for this workload. They leave open when iOS handles input, whether the image changes, and where the next frame waits.

The Windows log interleaved 19 complete renderer statistics lines inside touch records during collection. The reader removes only a complete known statistics line and rejoins the two exact fragments. It rejects an incomplete suffix, an unrecognized interruption or an invalid reconstructed event. Reprocessing the same combined log reproduced both summaries. The reduced CSV contains only measurements relative to each drag, scheduling labels and scheduled turn indices. No absolute clock readings or touch coordinates are included.
