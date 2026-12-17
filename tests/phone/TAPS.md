# Opening Settings from the Home Screen

The [follow-up with 36 additional taps](PHASES.md) measures CPU and presentation work between the first change and recognizable content.

17 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50

**Measure the app content as well as the transition.** A large screen change took about a second. The recognizable list of settings took several seconds. The delay between those two events is an important target for CPU and graphics profiling.

## Taps and scrolls

Each row gives medians in seconds from the first touch command for six measured launches on one boot. The [individual timings](results/taps.csv) include the separate warm-up as round zero. A scroll confirmation includes a scripted 400 ms movement, a 350 ms hold and the time to send input and read back the screen.

| Boot | CPU placement | Screen change | Settings content | Scroll confirmed |
| --- | --- | ---: | ---: | ---: |
| Pilot, upstream engine | Windows | 1.051 | 4.717 | 5.512 |
| Pilot, upstream engine | 96 MiB L3 | 1.031 | 3.930 | 4.722 |
| Native, compact records and call cache | Windows | 1.072 | 4.763 | 5.556 |
| Native, compact records and call cache | 96 MiB L3 | 1.026 | 4.090 | 4.883 |
| Standard, upstream engine | Windows | 1.127 | 4.694 | 5.487 |
| Standard, upstream engine | 96 MiB L3 | 1.045 | 3.898 | 4.691 |

All 36 measured taps reached recognizable Settings content and confirmed upward movement. All three boots shut down normally. Medians are rounded to the nearest millisecond, rounding half milliseconds up. The script uses floating-point rounding, so its displayed result may differ by 1 ms.

**Use Original and the larger L3 group on this processor.** On the standard boot this group reduced median time to Settings content by 16.9% and confirmed the scroll 0.80 seconds sooner. The change in placement also reduced content time by 16.7% in the pilot and 14.1% on the native boot. Every measured launch in the larger group reached recognizable content sooner than every measured launch under Windows scheduling in that same boot.

At the same CPU placement, the native build took **4.9% longer** to reach recognizable content on the larger L3 group and **1.5% longer** under Windows scheduling compared with the standard boot. The native comparison changes both translation record layout and call caching. A single pair of boots cannot tell us whether either change caused the difference. The [earlier four-core experiment](MEMORY.md) toggled only call caching in a single binary, used two apps, and timed a screen change from a launch request. Its improvement does not establish faster Home Screen taps.

The next profiling target is the interval between the transition and stable list content. Record CPU execution, graphics submission and the time spent waiting for the guest during that interval. A faster transition alone could leave the user staring at an empty screen for just as long.

## How to check

- Use the [Home Screen test](README.md#home-screen-tap-test) at [f7ff1ee](https://github.com/mazen320/vphone-lite/tree/f7ff1ee). Use your own icon position. The Settings icon on this dedicated 860 × 1864 test phone was centered near x = 0.615 and y = 0.699. The test returns Home and terminates Settings before each tap. The phone's caches can remain warm.
- We used the Preview 3 launcher, Standard graphics, the 4 GiB phone and a 2 GiB code cache. QMP reported eight guest application CPUs plus the SEP on every boot. The Windows mask allowed 32 hardware threads. The 96 MiB group used 16 threads on eight physical cores during each selected round. Frame statistics were enabled. The Vulkan timing layer was off. See the [executable digests](MEMORY.md#sha-256-of-the-tested-qemu-executables).
- The pilot used the upstream engine. The first unlock request early in boot timed out and succeeded on retry. An initial version of the test also failed to confirm content during warm-up. We inspected this test phone and revised calibration, including the scroll check to allow different travel distances. The completed pilot used order `011010010110` after this development work. Exclude this pilot from the engine comparison.
- For the next two boots we used the same final harness and order `100101101001`. Both started the benchmark after the phone service reported setup and migration complete, QMP verified memory, CPU count and translation capacity, and another 130 seconds elapsed. The native engine ran first. The upstream engine ran last. Wall time until the service reported readiness varied by boot.
- The test checks the Settings list against details from this device. The first screen change can include an animation. Recognition can trail the first useful frame, and the gesture check cannot establish the first instant of input readiness. The screen sampler adds work and does not measure physical display latency.

Compare the per-setting medians within each boot first. Neither the reduced guest profile nor an isolated CPU placement test represents all default upstream settings. One app, two fresh comparison boots and one physical machine cannot establish the [cross-device goal](../../ROADMAP.md).
