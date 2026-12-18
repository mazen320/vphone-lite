# Orbit

Orbit is an original, offline UIKit game for the dedicated vPhone test guest. It uses Core Animation layers and contains no downloaded assets, network code, sign-in, or telemetry. The best score lasts until the app closes.

## Play and compare runs

1. Tap **Aim 60 Hz** above the rings to request 120 Hz, or leave it at 60. Tap elsewhere to start. The white pearl at twelve o'clock starts on the outside ring.
2. Tap again to switch rings. Match the gold dot at the top for one point. A pink minus scores zero. A switch takes 160 ms and the nearer ring counts when the gate arrives.
3. After 20 gates in 24 foreground seconds the result stays on screen. Record it before tapping to replay.

For a repeatable baseline, tap once and leave the game alone. Expect **10/20**. The gate order repeats and scoring accounts for every crossing even if the guest stalls. Run a separate round with active tapping to check input. Keep the phone model, host settings and window size fixed. An app interruption pauses the round, so repeat interrupted measurements.

Between rounds the rate control clears the previous timing readout and preserves the best score. It requests a preferred rate of 60 or 120 Hz through [CADisplayLink](https://developer.apple.com/documentation/quartzcore/cadisplaylink). It samples [CACurrentMediaTime](https://developer.apple.com/documentation/quartzcore/cacurrentmediatime()) at each callback. **Link** divides the interval count by elapsed sample time. **p95** is the 95th percentile interval rounded up to a millisecond, capped at 2000+. **>50 ms** counts intervals over 50 ms. Sampling starts at the first callback and restarts after a foreground transition. The game retains aggregate values for the whole round. These numbers describe callback delivery inside the guest. Measuring displayed frames, host presentation or input latency requires separate instrumentation. Orbit does not exercise a 3D renderer.

## Standard device build

On a Mac with the Apple iOS SDK, open `Orbit.xcodeproj` in Xcode. Use the Orbit target and a generic iOS device destination (arm64, iOS 16 or later). Use your authorized development team's usual signing and provisioning process for any private test export. The bundle identifier is `app.vphonelite.orbit`. The app opts into [higher rate requests](https://developer.apple.com/documentation/quartzcore/optimizing-iphone-and-ipad-apps-to-support-promotion-displays) using `CADisableMinimumFrameDurationOnPhone` and a preferred frame rate range. The OS chooses the actual rate. The target compiles `Orbit.m` against UIKit and QuartzCore. It excludes the Windows declarations and host test. No signing material or built package belongs in this repository.

## Optional Windows LLVM check

If a Windows LLVM toolchain with host C linking support and `ld64.lld.exe` is already present, run this from the repository root with the actual tool directory.

~~~powershell
python -B tests/games/Orbit/build.py --llvm C:\path\to\llvm\bin
~~~

The script runs the host C tests, cross-compiles the app using a small handwritten set of public API declarations, checks the ARM64 executable and validates its archive under `.build/orbit/Orbit.ipa`. The link descriptions list only symbol names for this program and its compiler runtime. No SDK, framework binary or signing tool is included. This unsigned local artifact checks the build and packaging process only. Successful checks cannot establish launch compatibility or signing acceptance. The script never installs or launches the app.

The portable logic tests cover the untouched baseline, a perfect round, late taps, mid-transition reversals, time clamping and callback statistics. To run just these tests with a host C compiler from this directory, compile `test_logic.c` as C99 or later and run the resulting test program. Exit status zero means success.

## Replay a round from Windows

The [round runner](play.py) sends input only to a running dedicated test phone. Install the switchable Orbit device build there first. Use the tested 860 × 1864 portrait layout. Unlock the phone, leave Orbit ready to start or replay and keep the phone free of other input for the entire test. The runner verifies the phone session and requires confirmation that Orbit launched in front. Do not begin during an active round.

From the repository root, supply the matching upstream v0.5.50 checkout and a fresh local result filename for each round.

```powershell
python -B tests/games/Orbit/play.py --vm 'F:\TestPhone' --checkout .build/vphone-windows --out .build/run1.json --hands-off
python -B tests/games/Orbit/play.py --vm 'F:\TestPhone' --checkout .build/vphone-windows --out .build/run2.json
```

Read the score on screen before starting the next round. Expect 10/20 hands-off and 20/20 with active input. The active run sends 90 ms taps 510 ms after crossings where the next lane changes. A late command does not shift later deadlines. The runner stops if it has already missed the next crossing. `max_late_ms` measures how late the host began a scheduled tap. Delivery and drawing happen later. The JSON contains no screenshots, phone paths or automatic score claims.

- Add `--toggle-rate` to tap the rate control before the round. Check its label. This toggles the current selection, so the next invocation can start in either mode.
- Add `--frames` if the [Vulkan timing layer](../../frames/README.md) is active. It counts presentation calls in 24 host seconds from the first tap, including a separate leading and trailing interval. Submitted calls can repeat content.
- Add `--window` or `--window fast` alongside `--frames` for [window change counts](WINDOW.md). Only use a dedicated visible phone. The optional probe samples the game area in memory and outputs counts and times.
- Add `--census` only in a [developer census run](../../phone/EDGES.md). This briefly pauses the guest before and after the 24-second interval. The probe changes execution cost. Keep those runs out of speed comparisons.
