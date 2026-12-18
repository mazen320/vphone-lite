# Test a game on vphone lite

Start an unlocked, dedicated test phone. Use only your own games or builds you have permission to run. Keep game files, saves, phone images and screenshots out of the public checkout.

## Native iOS

With the phone ready, press **Ctrl + I** and choose an unencrypted ARM64 iOS device IPA. App Store downloads and simulator builds are unsuitable. Follow the [upstream install guide](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/docs/guide/install-apps.md). Installation alone cannot establish game compatibility.

[Orbit](Orbit/README.md) is an original single-tap game with no external assets. It draws Core Animation layers. Use it to check native installation, input, scoring, refresh rate and pauses. Tap the rate control between rounds to request 60 or 120 Hz. A round lasts 24 seconds.

[Preview 6 and upstream](Orbit/WINDOWS.md) both scored 20/20 in all measured rounds. See the per-boot results for input, timing and the longest gaps.

## Unity Web in Safari

For a self-contained WebGL 2 build, open PowerShell in this repository. With 64-bit Python 3.11 or later, supply the directory containing the game loader and the folder of your running test phone.

~~~powershell
python -B tests/games/webgame.py 'D:\MyGame\Build' --vm 'F:\TestPhone'
~~~

1. The optional `--vm` checks the active phone, process, start time, ports, Lite executable and client before opening a local URL. The phone must already be unlocked. Without this option, enter the printed address in the phone's Safari. Leave the terminal open.
2. Tap **Start game**. Keep the phone awake. The loader can stay at **Starting Unity** for several minutes. Wait for the game itself and confirm that it responds to input. Test real actions such as a scored turn.
3. Close the page and press **Ctrl + C** in the terminal to stop serving. A new dynamic port creates a different browser origin. Use the same `--port` for repeat visits to the same game if it relies on local storage.

The script binds Windows loopback on an available port and serves the test page plus exactly four build assets with one common filename prefix. It supports plain, gzip and gzip-compressed `.unityweb` files. Brotli requires browser support over plain HTTP. There is no directory listing. Programs on this PC and guests with access to host loopback can request the files while it runs. Only serve trusted builds. This test page uses its own Unity configuration, a pixel ratio of 1, and no account integration, backend, streaming assets or cross-origin services. It does not modify the original build.

The terminal prints numerical JSON arrays starting with server elapsed seconds, an event name and guest page time in ms. `runtime` marks Unity's pre-run hook. `ready` means the loader promise resolved. Drawing the first game scene can take considerably longer.

- `window` adds elapsed ms, interval count, median, p95, maximum ms and the count at or above 50 ms. Divide interval count by elapsed seconds for browser callback rate. The page discards a partial window on a visibility change. Inspect for interruptions even if the browser misses a visibility event.
- `pointer` adds the time from the first pointer-down handler in a frame to the next animation callback. It excludes input delivery to the browser, GPU work and display latency.
- `no-webgl2`, `lost` and `error` report startup or rendering failures. A slow scene can still create a WebGL 2 context successfully.

## First Windows measurements

These earlier runs used Preview 5.

A Ryzen 9 9950X3D with 64 GB RAM, RTX 3080 and a 144 Hz monitor ran an iPhone 16 guest with iOS 27.0.1. The launcher used the original 0.5.50 translator, the larger L3 group, 8 GiB guest RAM, eight application CPUs plus SEP, a 2 GiB translation cache, standard graphics and the [Vulkan timing layer](../frames/README.md). The machine reported `860x1864@60` throughout. No change to the emulator display setting was needed for the higher app request.

### Orbit

The [Windows runner](Orbit/README.md#replay-a-round-from-windows) now automates these taps. See the [separate CPU profiling runs](../phone/EDGES.md#does-the-same-pattern-appear-during-a-game) for five more rounds on a 4 GiB guest.

For each active trial the host tapped to start and switched lanes 510 ms after each crossing where the next gold lane changed. Each tap lasted 90 ms. The on-screen score confirmed all 20 gates in each active round. Two earlier checks using a fixed 60 Hz build scored 10/20 hands-off and 20/20 with timed taps. The following active rounds used the same switchable build and the same boot, in order.

| Requested | Guest callback Hz | Guest p95 | Host calls in 24 s | Host p95 gap | Longest gap | Host gaps ≥50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 120 Hz | 120.0 | 10 ms | 2,876 | 9.754 ms | 14.773 ms | 0 |
| 60 Hz | 60.0 | 18 ms | 1,450 | 18.158 ms | 21.386 ms | 0 |
| 120 Hz | 120.0 | 10 ms | 2,866 | 9.672 ms | 14.954 ms | 0 |

The game also reported zero callback gaps over 50 ms. The host window starts just before the initial tap. The first presentation took 35–46 ms, separate from the intervals between calls. The two high-rate runs averaged 119.8 and 119.4 host calls/s. The guest measures callback frequency. The host measures calls to present. Neither measures unique images scanned out, and some intervals exceeded the 8.33 ms budget. These short runs establish no general 120 fps guarantee or improvement over stock.

### Private 3D Unity Web build

Two loads reached a rendered bowling lane with touch input, physics, collisions and scoring. Both startup attempts were interrupted, once by auto-lock and once by switching apps. We exclude these times from startup comparisons. One further throw was interrupted by the lock screen and excluded. All three uninterrupted throw samples are shown. The third used the final loader with pre-run reporting.

| Successful gesture | Host calls in 18 s | Calls/s | Median gap | p95 gap | Worst gap | p95 time inside present |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Straight | 39 | 2.17 | 369 ms | 672 ms | 2,689 ms | 0.738 ms |
| Curved | 50 | 2.78 | 336 ms | 525 ms | 556 ms | 0.642 ms |
| Straight on reload | 45 | 2.50 | 370 ms | 532 ms | 613 ms | 0.678 ms |

Browser pointer-to-next-callback samples were 334, 346 and 364 ms on the three gestures. The game is suitable for checking whether an interaction works. It runs much too slowly for judging game feel. A guest WebKit process occupied about one core during a sample after the first throw. Most elapsed time was outside the host presentation call. Separate guest CPU translation, WebAssembly, WebGL submission, shader work and GPU waits before attributing the delay to any one stage. A native iOS build of the same game is still needed for comparison. No game files or screenshots are included here.
