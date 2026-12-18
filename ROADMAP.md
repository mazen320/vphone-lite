# Faster iOS for everyday Windows PCs

The goal is a responsive, full iOS phone on hardware people already have. These are proposed pass criteria. We will publish results for each machine, including slow configurations and failed runs. The [test coverage](TESTING.md) and [latest frame data](tests/frames/RESULTS.md) describe what works today.

## Game testing

Aim for the ease and responsiveness of a well-configured Android emulator. Compare the same interaction on the same Windows PC. Where available, test equivalent native builds from the same game revision on both platforms. Track installation, time to a playable scene, touch-to-visible response, wrong or missed input, crashes, pause and resume, and consistent frame delivery. Record the guest and host architectures. A native x86 Android guest can [use hardware virtualization on x86](https://developer.android.com/studio/run/emulator-acceleration), while this iOS guest translates ARM64 instructions on x64.

Start with [Orbit and the local Unity runner](tests/games/README.md). Keep light native 2D, native 3D and web results separate. Next, measure a native Metal workload with repeatable draw calls and a real Unity iOS device export. Profile translation time, shader compilation, GPU submission waits and input handling separately. Test for 30 minutes on each hardware class before claiming sustained 60 Hz. Treat 120 Hz as a separate target that requires evidence of new frames reaching the display. Always retain the failed trials.

## What counts as success

| Goal | How to measure it | Evidence needed before a general claim |
| --- | --- | --- |
| Apps open 30% sooner | Measure from the same launch action to the first confirmed app frame. Track time until the app accepts input separately. | The median of matched Lite/upstream time ratios is at most 0.70. Confirm it on repeated boots, for a majority of tested apps and PCs. Report misses, worst cases and uncertainty. |
| Scrolling rarely pauses | During fixed, active 60 Hz gestures report p95, p99, worst interval, gaps of 50 ms or longer per minute and inputs missed. | Aim to halve long gaps on each affected machine and reach fewer than one per minute. Preserve output resolution, interaction accuracy and frame quality. Test top-of-list reversals and continuous scrolling separately. |
| Ordinary 16 GB PCs run reliably | Start, unlock, use several apps, switch between them, scroll, sleep, wake and restart. Track host RAM, Windows commit, paging, guest app reloads, shutdown and image integrity. | Repeat three boots and an hour of mixed use on each physical test PC. Require no emulator crash, forced reset, unusable system, lost input or memory-related launch failure. Cover both integrated and discrete graphics. |

The thresholds for stalls, repetitions and test duration are engineering targets. A fast developer PC limited to fewer cores can identify failures and cannot establish real 16 GB reliability. Preselect the hardware and workloads before the comparisons. Count each machine once. Recruit a mix of four- and six-core PCs, Intel and AMD processors, laptops and desktops. Report the actual fraction passing and avoid generalizing from one model.

## 1. Build the baseline and fit into memory

- Use the latest reviewed [upstream version](UPSTREAM.md) and the same iOS build, phone state, storage, driver, display refresh, power policy and background load. Record hardware, git revisions, engine hashes, app versions, guest RAM, cache size, CPU placement and graphics settings.
- First compare default launches, including the settings a new user actually receives. Then isolate one change at a time with the other settings matched. Alternate order across boots, including a return to the original control. Keep cold starts, warm launches, app switches and first-boot migration separate.
- Start with Settings, Calendar and Notes. Add a browser with local content, a larger app and graphics-heavy navigation. Use at least five measured launches per app per boot, with a separate warm-up. Never drop undetected launches from the failure count. A missed sample can hide a regression.
- Validate the smaller guest and the [compact x64 translation records](native/README.md#compact-translation-records) independently. The [page reclamation study](tests/phone/RECLAIM.md) found lower average memory use. Repeat it on 16 GB PCs and measure stalls during cache clears. Look for guest app eviction, extra translation cache clears and extra paging. Keep a fallback to the original engine. Test ordinary Windows use alongside the phone.
- Existing [screen-change timings](tests/phone/README.md) are a proxy. Confirm real icon taps, recognizable app content and the first successful input before claiming the launch target. Vulkan calls measure submission pacing. Validate displayed frames separately on representative PCs.

The [192-byte record experiment](tests/phone/NARROW.md) saved 187 MiB of working set on average across four iOS boots. Check the long scrolling pauses and repeat under normal use on a physical 16 GB machine before changing defaults.

## 2. Reduce CPU work on the launch path

In [120 measured launches across four boots](tests/phone/APPS.md), using the 96 MiB cache group cut time to recognizable content by a median 19.6% on one Ryzen. Nine of 20 Notes menu responses on that group were unconfirmed in the original comparison. After correcting a popover alignment issue the [separate Notes follow-up](tests/phone/APPS.md#follow-up-on-the-notes-misses) confirmed all 20 attempts across both groups. Keep placement optional. Changing the guest from eight to four application CPUs showed no consistent win. The [combined branch key](tests/tcg/packed/README.md) also failed to produce a consistent speedup.

The [three-boot launch study](tests/phone/PHASES.md) found that the interval from the first change to recognizable Settings content accounted for a median 76.8% of launch time. The direct memory lookup showed no consistent advantage. Profile work during that interval before promoting changes to generated code.

In the [same-page jump tests](tests/phone/PAGE-PC.md), five of the six paired differences with packed exits were within about one screen sample. Record frame timestamps as the display changes before deciding whether to enable the optimization. Check that measurement overhead stays low, then compare a wider set of apps.

1. Profile indirect jumps, function returns, memory translation and time spent executing translated code. Measure diagnostics in a separate run so profiling overhead cannot become a claimed speedup.
2. Test a small per-CPU cache for indirect calls with several common targets. Keep the one-target fast path. Verify code identity, CPU state, invalidations, memory protection and fallback on a miss. Reject it if extra generated code or cache clears undo the gain.
3. Measure repeated translation after cache clears. Compare total time lost to regeneration with the cost of keeping and invalidating older code. Prefer selective retention only when it lowers long pauses and stays within the 16 GB budget.
4. Prototype a [second translation tier](native/ARCHITECTURE.md) if the profile shows that a small number of repeated instruction paths dominate launch time. Compile new code quickly, then optimize only stable, frequently executed paths. Keep precise exceptions, self-modifying code, interrupts and multi-CPU memory ordering under differential tests.

## 3. Fix frame spikes at their source

The [virtual touchscreen trace](tests/frames/HID.md) recorded at least three touch position changes inside each of 370 long gaps. Prioritize guest image updates, virtual display requests and work before the next host frame. The [per-CPU timings](tests/phone/GENERATION.md) show little time generating new code on warm app relaunches. Measure execution of existing translations separately from cold compilation.

The [two-boot timing study](tests/frames/FLOW.md) placed 98.8% of long-gap time before the next host display request. Trace guest frame production and earlier GPU work during [the top-of-list turn](tests/frames/TURNS.md). A long gap overlapped every return to the starting finger position in the eight main top-of-list drags. Compare the opposite turn on the same clock.

In the [command reader test](tests/frames/FIFO.md), the median display wake request came 70.6 ms into an 80.3 ms gap. The reader then took 8.5 microseconds to reach the command. Compare guest scheduling, timer delivery and UI work before the wake. Repeat both the fixed and varied return speeds.

- Align guest updates, CPU waits, graphics requests, shader compilation, GPU work and presentation on one clock. For each long gap, identify the first stage that ran late. Separate intentional still frames and gesture boundaries.
- Measure lock contention on writes to the virtual graphics device and time waiting for the renderer. Keep synchronization intact until a trace shows a material delay and concurrency tests cover the proposed change.
- If pipeline compilation blocks input, prioritize pipelines needed by the current frame and defer speculative work until idle. Measure a cold shader cache and a warm cache. Check rendered output and input latency before promoting a change.
- Keep [repeatable drags](tests/frames/README.md) and add app-switch animations, keyboard input and sustained use. Report frame gaps even when average FPS improves.

## 4. Publish results people can verify

Ship a local comparison tool that records numerical summaries by default. Leave firmware, disk images, account data, raw screenshots, local paths and identifiers on the test PC. Keep experimental features selectable and reversible. A release must pass the [automated checks and real-phone tests](TESTING.md). Recheck new upstream revisions and retire patches when upstream matches or beats them.
