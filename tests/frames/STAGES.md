# Finding a pause between frames

The [Vulkan layer](README.md) measures the start and end of each presentation call. This optional developer build adds nine markers in the host display path and optionally three more in the command reader. Both use the Windows performance counter. Compare markers inside each long gap to find which intervals warrant further profiling.

See the [two-boot Settings results](FLOW.md), [four-boot display command breakdown](COMMANDS.md) and [60 and 120 Hz measurements](PACING.md) for findings and limitations.

## Include display commands

Use the same build and drag procedure below. Set `$env:VPHONE_LITE_STAGES = '2'` before starting the emulator and export with `python -B tests/frames/pipeline.py --fifo run.json`. Version 1 remains available with the original commands. Each export requires a single version. Add `--fifo` to an activity export from a version 2 build too.

For each gap of at least 50 ms, the new columns split the old `before_request_us` interval into four parts.

| Interval | Time measured |
| --- | --- |
| `before_command_us` | Previous presentation return to the FIFO reader reaching a complete display command (opcodes 6–8) |
| `dependency_wait_us` | Checking the command's barriers through successful completion, including any descheduling |
| `stamp_publish_us` | Advancing the reader and pushing the stamp, which can block |
| `before_present_us` | From that push through dispatch to entry into the display presentation path |

The first command offset is relative to the previous queue call. Only a single ordered set of markers with matching counts gets a full timing breakdown. Missing, repeated or overlapping stages leave blank durations. Other queues can run concurrently. A late command could reflect guest work, scheduling or earlier queued work. A marker timestamp cannot identify a guest CPU bottleneck on its own.

## Separate first encodes from redraws

With a fresh test process set `$env:VPHONE_LITE_STAGES = '3'` before launch. Keep frame statistics enabled. Run the same `--clocked --frames --stages` drags without screenshots or captures. Export with `python -B tests/frames/pacing.py top.json inset.json`. Use the file name as a short run label. The version 3 report contains all version 2 markers and two extra counters. Run `pipeline.py --fifo` on the same version 3 recording to see timing within long gaps. Add `--activity` for CPU measurements if recorded. Keep versions in separate exports. The two extra counters are checked and omitted from the ordered command path.

- A **first encode** records a successful encode when the renderer increments its host presentation counter for a newly signalled frame.
- A **redraw** records another successful encode of an existing frame whose flag was already set. A missing source, rejected target or failed encode contributes neither marker. Offscreen encodes can contribute, so keep screendumps out of this test.

The export divides each drag into scheduled seconds. It counts signals, first encodes, redraws, commits and presentation calls. Complete intervals belong to the second containing their end, even if they cross a boundary. The per-second silence includes time before the first and after the last event, clipped to the bucket. Empty seconds have one second of silence. A 120 Hz budget is about 8,333.33 µs. The over-budget count allows timestamps rounded to 8,334 µs. Check the 16,667 and 50,000 µs counts too.

A new signal can reuse the same pixels. Several signals can coalesce before an encode. The host can also queue frames that never reach the screen. Treat each track as a separate measurement. Neither a high count nor a high refresh setting establishes 120 visually distinct frames per second.

## Time the command reader on short swipes

Build the stage probe below, then start a fresh dedicated test process with `$env:VPHONE_LITE_STAGES = '4'` and the separate Vulkan layer. Use the [phone test procedure](../phone/README.md) and keep the raw traces private. Substitute your own paths. Run these two sweeps separately after setup, using the same CPU placement throughout.

```powershell
python -B tests/frames/boundary.py --checkout $source --vm $phone --delay --repeats 6 --fifo .build/delay.jsonl --out .build/delay.csv
python -B tests/frames/boundary.py --checkout $source --vm $phone --speed --repeats 6 --fifo .build/speed.jsonl --out .build/speed.csv
python -B tests/frames/fifo.py .build/delay.jsonl
python -B tests/frames/fifo.py .build/speed.jsonl
```

The [delayed swipe](BOUNDARY.md) tests two distances with a matched return time. The speed test keeps the outward swipe at 48% of screen height over 480 ms. The return covers the same distance at 2, 1 or 0.5 screen heights per second. Each trial continues another 440 ms at one screen height per second. Both use 75 moves per second. Only the first return is measured. The output keeps the largest complete presentation interval that **starts** between 200 ms before and 160 ms after the scheduled return. The largest first-encode interval is selected independently.

Version 4 records FIFO slot numbers and timestamps in memory. It distinguishes a wake request at the graphics device, notification under the reader lock, time entering and returning from an empty-ring wait, display command reads, indirect execution command reads (55 and 67), other commands and dispatch returns. A guest can write shared bytes before signalling. Dispatch can return before GPU completion. The FIFO slot can differ from the command's stamp index.

- The exporter gives offsets in microseconds from the previous presentation call, except `start_us`, which is relative to gesture start. The `to_*` fields and `dependencies_us` are successive durations. The reader may already be waiting when the interval begins, giving a negative `waiting_from_us`.
- A wake breakdown requires consecutive empty, request, notify, resume and first display read events on the same channel. Ambiguous or clipped sequences give blank durations. A buffered command can arrive without a wake. `quiet_us` is the longest part of the interval without any observed FIFO event on any channel. It cannot establish that the GPU was idle.
- Block counters cover the entire gesture plus about 650 ms after release. `io_total_us` sums guest-facing block device read, write and flush times, including overlapping requests. Blank means unavailable. These counters do not cover host paging or all Windows disk activity.
- Use short trials. The 65,536 slots can fill in less than 12 seconds. Before a swipe the reader samples the write cursor. After release it freezes a new cursor, verifies the measured ranges twice, then checks every sequence stamp. Newer events outside those ranges can arrive while the reader copies. An interrupted producer can publish after capture, so interpret missing boundary pairs cautiously. An overwritten or inconsistent trace fails the trial.

## Measure the wait for the QEMU lock

The optional Windows x64 [store probe](stores.patch) captures writes overlapping the root and child FIFO notification registers in the vresearch101 machine. Use a local developer tree with the version 4 renderer. Before compiling QEMU, apply the patch to its source directory with `git apply --check` followed by `git apply`. Leave the patch out of release builds. Set both variables before starting the test engine. Enable the Vulkan timing layer as above.

```powershell
$env:VPHONE_LITE_STAGES = '4'
$env:VPHONE_LITE_STORES = '1'
# Start the dedicated test phone, verify setup and allow the system to settle.
python -B tests/frames/boundary.py --checkout $source --vm $phone --delay --repeats 4 --stores --fifo .build/stores.jsonl --out .build/returns.csv
python -B tests/frames/stores.py .build/stores.jsonl
```

The extra ring uses the same Windows performance counter and a separate mapping. It captures time, CPU index and phase without storing register contents. Markers surround I/O preparation, acquisition of QEMU's global lock and dispatch of the write. A request to recompile the current instruction exits the helper before lock acquisition. Count those requests separately and avoid inferring a retry from CPU identity.

The [exporter](stores.py) checks the complete per-CPU sequence and uses the worst presentation interval selected by [fifo.py](fifo.py). The longest measured lock wait is clipped to the interval. The display columns require an unambiguous wake and exactly one overlapping dispatch at the wake timestamp. A write can start before the previous presentation. Time between the two lock markers includes instrumentation and descheduling. A short wait here leaves work before the MMIO helper, other lock sites and the guest scheduler unmeasured. Keep the raw capture private.

## Measure virtual timer and graphics interrupts

Follow the store instructions above. Apply [irq.patch](irq.patch) to the same QEMU source tree before compiling the test engine. Keep both probes out of production builds. Set the following in the environment used to start the instrumented phone. Enable the Vulkan timing layer as above.

```powershell
$env:VPHONE_LITE_STAGES = '4'
$env:VPHONE_LITE_STORES = '1'
$env:VPHONE_LITE_IRQ = '1'
```

Once a dedicated test phone is ready, use fresh output paths.

```powershell
python -B tests/frames/boundary.py --checkout $source --vm $phone --delay --repeats 4 --stores --irq --activity --fifo .build/irq.jsonl --out .build/irq-returns.csv
python -B tests/frames/irq.py .build/irq.jsonl
python -B tests/frames/stores.py .build/irq.jsonl
```

The [interrupt report](IRQ.md) explains the four overlapping windows and how to count each gesture once. The ring rejects incomplete records and captures that span its full capacity. Keep the original timelines local.

## Make the test build

Use the [native build instructions](../../native/README.md). From MSYS2 CLANG64, give the script a new folder without spaces. It applies [the renderer hooks](renderer.patch) to the pinned reims-vgpu source and adds the [Windows recorder](stages.rs) to the candidate only.

```bash
LITE_BUILD_STAGES=1 LITE_BUILD_FIXED_TLB=1 bash native/build-pair.sh .build/stages
```

The fixed TLB build option matches the experimental binary used here. Leave the lookup disabled at runtime. The display recorder works independently of it.

Use the [local native packaging steps](../../native/README.md) to make a test launcher with the candidate. Start it in the [Vulkan profiling shell](README.md), after adding these process-only environment variables.

```powershell
$env:VPHONE_LITE_STAGES = '1'
$env:VPHONE_LITE_FIXED_TLB = '0'
```

Select **Compact**, **Standard** graphics and **Show frame rates in this launcher**. Leave any L3 selection off at launch when testing different CPU placements. Use a single display, keep it visible at a fixed size and use only a dedicated test phone. The default launcher contains neither the layer nor the recorder.

## Measure an active drag

Follow the [phone test instructions](../phone/README.md). Use a new output filename for every series. Prefer short gestures to avoid filling either circular buffer. The first example waits 130 seconds, does a separate warm-up and records four 12-second drags. The second measures away from the top on the same boot.

```powershell
$test = @('--checkout', '.build/stages/source', '--vm', 'F:\TestPhone', '--seconds', '12', '--apps', '0', '--clocked', '--frames', '--stages', '--jit', '--arena')
python -B tests/phone/measure.py @test --out .build/top.json --position top --order 1001 --settle 130 --warmup
python -B tests/phone/measure.py @test --out .build/inset.json --position inset --order 0110 --settle 0
python -B tests/frames/export.py .build/top.json .build/inset.json | Set-Content -Encoding ascii .build/drags.csv
python -B tests/frames/pipeline.py .build/top.json .build/inset.json | Set-Content -Encoding ascii .build/pipeline.csv
```

Keep the source JSON private. It includes relative event times and per-drag metadata. The CSV uses each filename stem as a run label. Review the reduced numbers before sharing. A zero-gap drag has no rows in the pipeline table. Use the drag summary to count all attempts.

## Reading one interval

For a gap of at least 50 ms, the interval starts at one Vulkan presentation call and stops just before the next call starts. Markers are timed in microseconds relative to the press. Each records a fixed stage number and time. No pixels, addresses, handles, input positions or guest identifiers are stored in the ring.

| CSV duration | Starts at | Ends at |
| --- | --- | --- |
| `previous_return_us` | Prior Vulkan call start | Return from the swapchain presentation routine |
| `before_request_us` | That return | Entry to the next host `present_frame`, before the display lock |
| `display_wait_us` | Entry to `present_frame` | After the display lock and wait for earlier frames |
| `frame_setup_us` | End of wait | Frame signal before merging it into the callback queue |
| `dispatch_us` | Signal | New-frame callback |
| `wake_us` | Callback | Window starts acquiring a swapchain image |
| `get_image_us` | Acquisition starts | Image acquired |
| `encode_us` | Image acquired | Draw encoded and the window command buffer committed |
| `schedule_us` | Window commit | Successful command buffer scheduling and image lookup |
| `to_queue_us` | Scheduling marker | Next Vulkan presentation call start |

The display may coalesce signals. New work can arrive before older work completes, and a window can redraw independently. The exporter fills the ten durations only when **every marker occurs once and in order**. Missing or ambiguous sequences retain their counts. The reader uses original ticks for counts and long-gap decisions. Relative microseconds can round a marker across a boundary, so those ambiguous splits are also withheld. The rounded durations may sum to one microsecond more or less than the gap.

These are observed intervals between events. There is no propagated frame identifier. A delay before `present_frame` can include guest application work, translated CPU execution, guest waits, earlier GPU command processing, host scheduling or an intentionally unchanged image. Frame arrival here means entry into the virtual display routine. It does not directly measure a guest application's draw start, display scanout or physical touch latency.

The recorder reserves a 1 MiB event array in a process-lifetime Windows mapping and publishes a sequence stamp after each timestamp. A stale, incomplete, mismatched or overwritten sample fails the test. The reader opens the mapping read-only. Nothing is installed globally. Close the profiling shell after launching the test phone.

## Check whether the guest CPU threads are running

Repeat the test separately with `--activity`. This calls Windows `QueryThreadCycleTime` on each application CPU thread after each clocked move. Sampling adds work to the sender. The test records the longest counter read and the time between sending a move and receiving a reply. A QMP reply confirms command processing on the host. It cannot establish when iOS consumed the input.

The report compares pairs of consecutive samples entirely inside one long presentation gap with pairs entirely outside long gaps. It excludes pairs that straddle boundaries and those outside the first and last complete presentation calls. Each rate divides the sum of counter differences by the sum of the covered sample durations. The busiest-thread rate uses the largest individual delta in each pair. It may select different threads over time. Rates reflect cycles charged to the host threads, including translation and emulator work. They cannot measure guest instructions, CPU frequency or elapsed CPU time. Compare the two groups within each drag. A group without qualifying pairs has no rate.

For a series captured with `--activity`, export the two sets of rates together. Each row covers one measured drag. A group with zero pairs has empty timing columns.

```powershell
python -B tests/frames/pipeline.py --activity .build/activity.json | Set-Content -Encoding ascii .build/activity.csv
```
